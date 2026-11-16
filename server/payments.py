"""Checkout: Paystack (Nigeria, Ghana, South Africa, Kenya, Egypt, Ivory Coast, in local currency) and PayPal (everyone else). Falls back to TEST MODE per provider
when its keys aren't set, so the flow can be tried without charging anyone.

Env:  PAYSTACK_SECRET_KEY=sk_live_...        PAYPAL_CLIENT_ID=...  PAYPAL_SECRET=...  PAYPAL_ENV=live|sandbox
      MUSEGO_SITE_URL=https://yourdomain.com   (used for the payment return links)"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

import accounts
import db
import mailer
import pricing

router = APIRouter()


def paystack_key() -> str:
    return os.environ.get("PAYSTACK_SECRET_KEY", "")


def paypal_ready() -> bool:
    return bool(os.environ.get("PAYPAL_CLIENT_ID") and os.environ.get("PAYPAL_SECRET"))


def configured(provider: str) -> bool:
    return bool(paystack_key()) if provider == "paystack" else paypal_ready()


def site_url(request: Request) -> str:
    return (os.environ.get("MUSEGO_SITE_URL") or str(request.base_url)).rstrip("/")


def _http(url, data=None, headers=None, method=None):
    body = None
    h = dict(headers or {})
    h.setdefault("User-Agent", "Musego/1.0")
    if isinstance(data, (dict, list)):
        body = json.dumps(data).encode(); h.setdefault("Content-Type", "application/json")
    elif data is not None:
        body = data
    req = urllib.request.Request(url, data=body, headers=h, method=method or ("POST" if body is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("message") or "error"
        except Exception:
            detail = str(e)
        raise RuntimeError(f"{url.split('/')[2]}: {detail}")
    except Exception as e:  # noqa
        raise RuntimeError(f"Could not reach {url.split('/')[2]}: {e}")


# ----------------------------------------------------------------- pricing
@router.get("/api/pricing")
def get_pricing(request: Request, country: Optional[str] = None):
    u = accounts.current_user(request)
    q = pricing.quote(accounts.country_of(request, u, country))
    q["live"] = configured(q["provider"])
    return q


# ---------------------------------------------------------------- checkout
class Start(BaseModel):
    plan: str
    country: Optional[str] = None
    period: str = "month"


def _period(p) -> str:
    return "year" if p == "year" else "month"


def _amount(q, plan, period):
    """(minor units in the charge currency, USD cents) for a plan and billing period."""
    if period == "year":
        return q["yearly"][plan], int(round(db.PLANS[plan]["yearly"] * 100))
    return q["prices"][plan], db.PLANS[plan]["price"] * 100


def _new_payment(u, plan, q, period="month") -> dict:
    ref = "MSG-" + secrets.token_hex(6).upper()
    minor, usd = _amount(q, plan, period)
    db.x("INSERT INTO payments(reference,user_id,plan,provider,currency,amount_minor,usd_cents,status,created,period) VALUES(?,?,?,?,?,?,?,?,?,?)",
         (ref, u["id"], plan, q["provider"], q["currency"], minor, usd, "pending", int(time.time()), period))
    return {"reference": ref, "minor": minor}


@router.post("/api/checkout/start")
def start(body: Start, request: Request, u=Depends(accounts.require_user)):
    if body.plan not in ("creator", "studio"):
        raise HTTPException(400, "This plan can't be purchased online")
    if accounts.effective_plan(u) == body.plan and (u["plan_renews"] or 0) - time.time() > 5 * 86400:
        raise HTTPException(400, "You're already on this plan")
    q = pricing.quote(accounts.country_of(request, u, body.country))
    if not configured(q["provider"]):
        return {"test": True, "provider": q["provider"], "currency": q["currency"], "amount": _amount(q, body.plan, _period(body.period))[0]}
    period = _period(body.period)
    pay = _new_payment(u, body.plan, q, period)
    base = site_url(request)
    try:
        if q["provider"] == "paystack":
            r = _http("https://api.paystack.co/transaction/initialize", {
                "email": u["email"], "amount": pay["minor"], "currency": q["currency"], "reference": pay["reference"],
                "callback_url": f"{base}/checkout?provider=paystack&ref={pay['reference']}",
                "metadata": {"plan": body.plan, "period": period, "user_id": u["id"]}}, {"Authorization": f"Bearer {paystack_key()}"})
            return {"url": r["data"]["authorization_url"]}
        tok = _paypal_token()
        value = f"{pay['minor'] / 10 ** pricing.exp(q['currency']):.{pricing.exp(q['currency'])}f}"
        r = _http(_paypal_base() + "/v2/checkout/orders", {
            "intent": "CAPTURE",
            "purchase_units": [{"reference_id": pay["reference"], "custom_id": pay["reference"],
                                "description": f"Musego {db.PLANS[body.plan]['name']} plan ({'1 year' if period == 'year' else '30 days'})",
                                "amount": {"currency_code": q["currency"], "value": value}}],
            "payment_source": {"paypal": {"experience_context": {
                "brand_name": "Musego", "user_action": "PAY_NOW",
                "return_url": f"{base}/checkout?provider=paypal&ref={pay['reference']}",
                "cancel_url": f"{base}/checkout?plan={body.plan}&canceled=1"}}}},
            {"Authorization": f"Bearer {tok}", "PayPal-Request-Id": pay["reference"]})
        db.x("UPDATE payments SET provider_ref=? WHERE reference=?", (r["id"], pay["reference"]))
        link = next((l["href"] for l in r.get("links", []) if l["rel"] in ("payer-action", "approve")), None)
        if not link:
            raise RuntimeError("PayPal did not return an approval link")
        return {"url": link}
    except RuntimeError as e:
        db.x("UPDATE payments SET status='failed' WHERE reference=?", (pay["reference"],))
        db.notify("payment", "Checkout could not be started", str(e), "/admin#txns", "warn")
        raise HTTPException(502, "We couldn't reach the payment provider. Please try again in a moment.")


class TestPay(BaseModel):
    plan: str
    country: Optional[str] = None
    period: str = "month"


@router.post("/api/checkout/test")
def test_mode(body: TestPay, request: Request, u=Depends(accounts.require_user)):
    """Only works while the visitor's payment provider has no live keys. Never charges anyone."""
    if body.plan not in ("creator", "studio"):
        raise HTTPException(400, "This plan can't be purchased online")
    q = pricing.quote(accounts.country_of(request, u, body.country))
    if configured(q["provider"]):
        raise HTTPException(400, "Use the secure checkout")
    period = _period(body.period)
    minor, usd = _amount(q, body.plan, period)
    _finish(u["id"], body.plan, q["provider"] + "-test", q["currency"], minor, usd,
            "TEST-" + secrets.token_hex(4).upper(), "Test mode, no card charged", period)
    return {"ok": True, "plan": body.plan}


def _finish(uid, plan, provider, currency, minor, usd_cents, reference, note, period="month"):
    u = db.q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        return
    accounts.record_txn(u, plan, minor, "paid", provider, note, currency, usd_cents, reference)
    accounts.activate_plan(uid, plan, 365 if period == "year" else 30)
    sym = f"{minor / 10 ** pricing.exp(currency):,.{pricing.exp(currency)}f} {currency}"
    db.notify("payment", f"Payment: {u['first_name']} {u['last_name']} → {db.PLANS[plan]['name']}", f"{sym} via {provider}" + (" (yearly)" if period == "year" else ""), "/admin#txns", "success")


def _settle(ref: str, ok: bool, paid_minor: int, paid_cur: str, provider_ref: str = "") -> dict:
    """Idempotently mark a payment paid after the provider confirms it, and activate the plan."""
    p = db.q("SELECT * FROM payments WHERE reference=?", (ref,), one=True)
    if not p:
        raise HTTPException(404, "Unknown payment")
    if p["status"] == "paid":
        return {"ok": True, "plan": p["plan"], "already": True}
    if not ok:
        db.x("UPDATE payments SET status='failed' WHERE reference=?", (ref,))
        db.notify("payment", "Payment failed", f"{ref} ({p['provider']})", "/admin#txns", "warn")
        raise HTTPException(402, "The payment was not completed.")
    if paid_cur != p["currency"] or paid_minor < p["amount_minor"]:
        db.x("UPDATE payments SET status='mismatch' WHERE reference=?", (ref,))
        db.notify("payment", "Payment amount mismatch", f"{ref}: expected {p['amount_minor']} {p['currency']}, got {paid_minor} {paid_cur}", "/admin#txns", "danger")
        raise HTTPException(402, "The payment amount didn't match. Contact support with reference " + ref)
    db.x("UPDATE payments SET status='paid', provider_ref=COALESCE(?,provider_ref) WHERE reference=?", (provider_ref or None, ref))
    _finish(p["user_id"], p["plan"], p["provider"], p["currency"], p["amount_minor"], p["usd_cents"], ref,
            "Online payment" + (" (yearly)" if p["period"] == "year" else ""), p["period"])
    return {"ok": True, "plan": p["plan"], "period": p["period"]}


# ---------------------------------------------------------------- Paystack
@router.get("/api/payments/paystack/verify")
def paystack_verify(ref: str):
    if not paystack_key():
        raise HTTPException(400, "Paystack isn't configured")
    try:
        r = _http("https://api.paystack.co/transaction/verify/" + urllib.parse.quote(ref), headers={"Authorization": f"Bearer {paystack_key()}"})
    except RuntimeError:
        raise HTTPException(502, "Couldn't verify the payment yet. Refresh in a moment.")
    d = r.get("data", {})
    return _settle(ref, d.get("status") == "success", int(d.get("amount", 0)), d.get("currency", ""), str(d.get("id", "")))


@router.post("/api/webhooks/paystack")
async def paystack_hook(request: Request):
    raw = await request.body()
    sig = request.headers.get("x-paystack-signature", "")
    good = hmac.new(paystack_key().encode(), raw, hashlib.sha512).hexdigest() if paystack_key() else ""
    if not good or not hmac.compare_digest(good, sig):
        raise HTTPException(401, "bad signature")
    ev = json.loads(raw)
    if ev.get("event") == "charge.success":
        d = ev["data"]
        try:
            _settle(d.get("reference", ""), True, int(d.get("amount", 0)), d.get("currency", ""), str(d.get("id", "")))
        except HTTPException:
            pass
    return {"ok": True}


# ------------------------------------------------------------------ PayPal
def _paypal_base() -> str:
    return "https://api-m.paypal.com" if os.environ.get("PAYPAL_ENV", "sandbox") == "live" else "https://api-m.sandbox.paypal.com"


def _paypal_token() -> str:
    cred = base64.b64encode(f"{os.environ['PAYPAL_CLIENT_ID']}:{os.environ['PAYPAL_SECRET']}".encode()).decode()
    r = _http(_paypal_base() + "/v1/oauth2/token", b"grant_type=client_credentials",
              {"Authorization": f"Basic {cred}", "Content-Type": "application/x-www-form-urlencoded"})
    return r["access_token"]


@router.get("/api/payments/paypal/capture")
def paypal_capture(ref: str):
    if not paypal_ready():
        raise HTTPException(400, "PayPal isn't configured")
    p = db.q("SELECT * FROM payments WHERE reference=? AND provider='paypal'", (ref,), one=True)
    if not p or not p["provider_ref"]:
        raise HTTPException(404, "Unknown payment")
    if p["status"] == "paid":
        return {"ok": True, "plan": p["plan"], "already": True}
    try:
        r = _http(f"{_paypal_base()}/v2/checkout/orders/{p['provider_ref']}/capture", b"{}",
                  {"Authorization": f"Bearer {_paypal_token()}", "Content-Type": "application/json", "PayPal-Request-Id": "cap-" + ref})
    except RuntimeError:
        raise HTTPException(502, "Couldn't confirm the payment with PayPal. Refresh in a moment.")
    cap = (((r.get("purchase_units") or [{}])[0].get("payments") or {}).get("captures") or [{}])[0]
    amt = cap.get("amount", {})
    minor = int(round(float(amt.get("value", 0)) * 10 ** pricing.exp(amt.get("currency_code", "USD"))))
    return _settle(ref, r.get("status") == "COMPLETED" and cap.get("status") == "COMPLETED", minor, amt.get("currency_code", ""), cap.get("id", ""))
