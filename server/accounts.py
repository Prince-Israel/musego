"""Accounts, sessions, plans, checkout (test mode), visitor tracking, enquiries."""
from __future__ import annotations

import re
import secrets
import time
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

import db

router = APIRouter()
SESSION_DAYS = 30
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
attempts: dict = {}   # (ip,email) -> [timestamps]


# ---------------------------------------------------------------- helpers
def _set_cookie(resp: Response, request: Request, name, value, days, httponly=True):
    resp.set_cookie(name, value, max_age=days * 86400, httponly=httponly, samesite="lax",
                    secure=request.url.scheme == "https", path="/")


def visitor_id(request: Request, resp: Optional[Response] = None) -> str:
    vid = request.cookies.get("mvid")
    if not vid:
        vid = secrets.token_hex(8)
        if resp is not None:
            _set_cookie(resp, request, "mvid", vid, 365, httponly=False)
    return vid


def current_user(request: Request):
    tok = request.cookies.get("msess")
    if not tok:
        return None
    row = db.q("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>?",
               (tok, int(time.time())), one=True)
    if not row or row["status"] != "active":
        return None
    return row


def require_user(request: Request):
    u = current_user(request)
    if not u:
        raise HTTPException(401, "Please log in")
    return u


def require_admin(request: Request):
    u = require_user(request)
    if u["role"] != "admin":
        raise HTTPException(403, "Admins only")
    return u


def effective_plan(u) -> str:
    if not u:
        return "free"
    if u["plan"] == "free" or u["plan_status"] != "active":
        return "free"
    if u["plan_renews"] and u["plan_renews"] < time.time():
        return "free"          # lapsed: no auto-renewal in test mode
    return u["plan"]


def quota(request: Request, u, resp: Optional[Response] = None) -> dict:
    plan = effective_plan(u)
    p = db.PLANS[plan]
    limit = (u or {}).get("custom_minutes") or p["minutes"] if u else p["minutes"]
    owner = f"u:{u['id']}" if u else f"g:{visitor_id(request, resp)}"
    used = db.used_seconds(owner) / 60
    return {"plan": plan, "plan_name": p["name"], "limit_min": limit, "used_min": round(used, 2), "owner": owner,
            "wav": p["wav"], "clone": p["clone"], "best": p["best"], "guest": u is None,
            "upload_mb": p["upload_mb"] or db.PRO_UPLOAD_MB}


def public_user(u):
    return {k: u[k] for k in ("id", "first_name", "last_name", "phone_ext", "phone", "email", "role", "plan",
                              "plan_status", "plan_renews", "country", "created", "last_login", "avatar")} | {"effective_plan": effective_plan(u)}


def new_session(resp: Response, request: Request, uid: int):
    tok = secrets.token_urlsafe(32)
    db.x("INSERT INTO sessions(token,user_id,expires) VALUES(?,?,?)", (tok, uid, int(time.time()) + SESSION_DAYS * 86400))
    _set_cookie(resp, request, "msess", tok, SESSION_DAYS)
    db.x("UPDATE users SET last_login=? WHERE id=?", (int(time.time()), uid))


def validate_profile(d: dict, partial=False):
    out = {}
    for k in ("first_name", "last_name"):
        if k in d or not partial:
            v = (d.get(k) or "").strip()
            if not 1 <= len(v) <= 60:
                raise HTTPException(400, f"{k.replace('_', ' ').title()} is required")
            out[k] = v
    if "phone_ext" in d or not partial:
        v = (d.get("phone_ext") or "").strip().replace(" ", "")
        if not re.fullmatch(r"\+\d{1,4}", v):
            raise HTTPException(400, "Phone extension must look like +234")
        out["phone_ext"] = v
    if "phone" in d or not partial:
        v = re.sub(r"[\s\-()]", "", d.get("phone") or "")
        if not re.fullmatch(r"\d{4,15}", v):
            raise HTTPException(400, "Enter a valid phone number (digits only)")
        out["phone"] = v.lstrip("0") if len(v) > 6 and v.startswith("0") else v
    if "email" in d or not partial:
        v = (d.get("email") or "").strip().lower()
        if not EMAIL_RE.match(v) or len(v) > 160:
            raise HTTPException(400, "Enter a valid email address")
        out["email"] = v
    if d.get("country"):
        out["country"] = str(d["country"])[:2].upper()
    return out


def record_txn(user, plan, amount_cents, status, provider, note="", currency="USD", usd_cents=None, reference=None):
    return db.x("INSERT INTO transactions(user_id,user_email,plan,amount_cents,currency,usd_cents,status,provider,reference,note,created) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (user["id"] if user else None, user["email"] if user else None, plan, amount_cents, currency,
                 amount_cents if usd_cents is None and currency == "USD" else usd_cents, status, provider,
                 reference or "TXN-" + secrets.token_hex(5).upper(), note, int(time.time())))


def activate_plan(uid: int, plan: str, days: int = 30):
    """Start or extend a paid plan (extends from the current expiry if it's the same plan and still running)."""
    u = db.q("SELECT plan, plan_status, plan_renews FROM users WHERE id=?", (uid,), one=True)
    base = int(time.time())
    if u and u["plan"] == plan and u["plan_status"] == "active" and (u["plan_renews"] or 0) > base:
        base = u["plan_renews"]
    db.x("UPDATE users SET plan=?, plan_status='active', plan_renews=? WHERE id=?", (plan, base + days * 86400, uid))


# --------------------------------------------------------------- schemas
class Signup(BaseModel):
    first_name: str
    last_name: str
    phone_ext: str
    phone: str
    email: str
    password: str
    country: Optional[str] = None


class Login(BaseModel):
    email: str
    password: str


class Pw(BaseModel):
    current: str
    new: str


# ------------------------------------------------------------------ routes
@router.get("/api/plans")
def plans():
    return db.PLANS


@router.get("/api/me")
def me(request: Request, response: Response):
    u = current_user(request)
    unread = db.q("SELECT COUNT(*) n FROM tickets WHERE user_id=? AND user_unread=1", (u["id"],), one=True)["n"] if u else 0
    return {"user": public_user(u) if u else None, "support_unread": unread,
            "quota": {k: v for k, v in quota(request, u, response).items() if k != "owner"}}


@router.post("/api/auth/signup")
def signup(body: Signup, request: Request, response: Response):
    d = validate_profile(body.dict())
    if len(body.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters")
    if db.q("SELECT id FROM users WHERE email=?", (d["email"],), one=True):
        raise HTTPException(409, "An account with this email already exists")
    uid = db.x("INSERT INTO users(first_name,last_name,phone_ext,phone,email,pw_hash,country,created) VALUES(?,?,?,?,?,?,?,?)",
               (d["first_name"], d["last_name"], d["phone_ext"], d["phone"], d["email"], db.hash_pw(body.password),
                d.get("country"), int(time.time())))
    # carry guest usage over so signing up doesn't reset the free allowance
    vid = request.cookies.get("mvid")
    if vid:
        g = db.used_seconds(f"g:{vid}")
        if g:
            db.add_usage(f"u:{uid}", g)
    if vid:
        db.x("UPDATE jobs SET owner=? WHERE owner=?", (f"u:{uid}", f"g:{vid}"))
    db.notify("signup", f"New user: {d['first_name']} {d['last_name']}", d["email"], "/admin#users")
    new_session(response, request, uid)
    return {"ok": True}


@router.post("/api/auth/login")
def login(body: Login, request: Request, response: Response):
    key = (request.client.host if request.client else "?", body.email.lower())
    now = time.time()
    recent = [t for t in attempts.get(key, []) if now - t < 300]
    if len(recent) >= 6:
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.")
    u = db.q("SELECT * FROM users WHERE email=?", (body.email.strip().lower(),), one=True)
    if not u or not db.check_pw(body.password, u["pw_hash"]):
        attempts[key] = recent + [now]
        raise HTTPException(401, "Incorrect email or password")
    if u["status"] != "active":
        raise HTTPException(403, "This account is suspended. Contact support.")
    attempts.pop(key, None)
    new_session(response, request, u["id"])
    return {"ok": True, "role": u["role"]}


LOGOUT_HOOKS = []      # app.py registers: free-plan files are deleted on logout


@router.post("/api/auth/logout")
def logout(request: Request, response: Response):
    u = current_user(request)
    if u:
        for h in LOGOUT_HOOKS:
            try: h(u)
            except Exception: pass
    tok = request.cookies.get("msess")
    if tok:
        db.x("DELETE FROM sessions WHERE token=?", (tok,))
    response.delete_cookie("msess", path="/")
    return {"ok": True}


@router.post("/api/me/password")
def change_pw(body: Pw, u=Depends(require_user)):
    if not db.check_pw(body.current, u["pw_hash"]):
        raise HTTPException(400, "Current password is wrong")
    if len(body.new) < 8:
        raise HTTPException(400, "New password must be at least 8 characters")
    db.x("UPDATE users SET pw_hash=? WHERE id=?", (db.hash_pw(body.new), u["id"]))
    return {"ok": True}


class ProfileIn(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone_ext: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    country: Optional[str] = None
    current_password: Optional[str] = None


@router.put("/api/me/profile")
def update_profile(body: ProfileIn, u=Depends(require_user)):
    data = {k: v for k, v in body.dict().items() if v is not None and k != "current_password"}
    fields = validate_profile(data, partial=True)
    if "email" in fields and fields["email"] != u["email"]:
        if not body.current_password or not db.check_pw(body.current_password, u["pw_hash"]):
            raise HTTPException(400, "Enter your current password to change your email")
        if db.q("SELECT id FROM users WHERE email=? AND id!=?", (fields["email"], u["id"]), one=True):
            raise HTTPException(400, "That email is already used by another account")
    elif "email" in fields:
        fields.pop("email")
    if not fields:
        return {"ok": True}
    db.x("UPDATE users SET " + ",".join(f"{k}=?" for k in fields) + " WHERE id=?", (*fields.values(), u["id"]))
    return {"ok": True, "user": public_user(db.q("SELECT * FROM users WHERE id=?", (u["id"],), one=True))}


AVATARS = db.DATA / "avatars"


@router.post("/api/me/avatar")
async def set_avatar(file: UploadFile = File(...), u=Depends(require_user)):
    raw = await file.read(6 * 1024 * 1024 + 1)
    if len(raw) > 6 * 1024 * 1024:
        raise HTTPException(413, "Photo must be under 6 MB")
    try:
        import io
        from PIL import Image, ImageOps
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
        im = ImageOps.fit(im, (320, 320), Image.LANCZOS)            # centre-cropped square
        AVATARS.mkdir(parents=True, exist_ok=True)
        im.save(AVATARS / f"{u['id']}.jpg", "JPEG", quality=88, optimize=True)
    except Exception:
        raise HTTPException(400, "That file isn't a usable image. Use a JPG, PNG or WebP photo.")
    v = int(time.time())
    db.x("UPDATE users SET avatar=? WHERE id=?", (v, u["id"]))
    return {"ok": True, "avatar": v}


@router.delete("/api/me/avatar")
def remove_avatar(u=Depends(require_user)):
    try:
        (AVATARS / f"{u['id']}.jpg").unlink()
    except OSError:
        pass
    db.x("UPDATE users SET avatar=NULL WHERE id=?", (u["id"],))
    return {"ok": True}


@router.get("/api/me/avatar")
def get_avatar(u=Depends(require_user)):
    f = AVATARS / f"{u['id']}.jpg"
    if not u.get("avatar") or not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/api/me/transactions")
def my_txns(u=Depends(require_user)):
    return db.q("SELECT id,plan,amount_cents,currency,status,reference,created FROM transactions WHERE user_id=? ORDER BY id DESC", (u["id"],))


@router.post("/api/subscription/cancel")
def cancel(u=Depends(require_user)):
    if effective_plan(u) == "free":
        raise HTTPException(400, "You're on the free plan")
    record_txn(u, u["plan"], 0, "canceled", "user", "Subscription canceled by user")
    db.x("UPDATE users SET plan='free', plan_status='active', plan_renews=NULL WHERE id=?", (u["id"],))
    return {"ok": True}


class Track(BaseModel):
    path: str
    country: Optional[str] = None
    ref: Optional[str] = None


@router.post("/api/track")
def track(body: Track, request: Request, response: Response):
    ua = request.headers.get("user-agent", "")[:200]
    if re.search(r"bot|crawl|spider|headless", ua, re.I):
        return {"ok": True}
    u = current_user(request)
    country = (request.headers.get("cf-ipcountry") or body.country or "")[:2].upper() or None
    db.x("INSERT INTO visits(ts,vid,path,country,ref,user_id,ua) VALUES(?,?,?,?,?,?,?)",
         (int(time.time()), visitor_id(request, response), body.path[:120], country, (body.ref or "")[:120], u["id"] if u else None, ua))
    return {"ok": True}


class Lead(BaseModel):
    name: str
    email: str
    company: Optional[str] = ""
    message: Optional[str] = ""


@router.post("/api/contact")
def contact(body: Lead):
    if not EMAIL_RE.match(body.email.strip()) or not body.name.strip():
        raise HTTPException(400, "Name and a valid email are required")
    db.x("INSERT INTO leads(name,email,company,message,created) VALUES(?,?,?,?,?)",
         (body.name.strip()[:100], body.email.strip()[:160], (body.company or "")[:120], (body.message or "")[:2000], int(time.time())))
    db.notify("lead", f"Pro enquiry from {body.name.strip()[:60]}", body.email.strip()[:160], "/admin#leads")
    return {"ok": True}


def owner_of(request: Request, u=None, resp: Optional[Response] = None) -> str:
    u = u if u is not None else current_user(request)
    return f"u:{u['id']}" if u else f"g:{visitor_id(request, resp)}"


def country_of(request: Request, u=None, hint: Optional[str] = None) -> str:
    """Best guess at the visitor's country: CDN header, then the browser's geolocation, then their profile."""
    for v in (request.headers.get("cf-ipcountry"), request.headers.get("x-vercel-ip-country"), hint, (u or {}).get("country") if u else None):
        if v and len(v) == 2 and v.upper() not in ("XX", "T1"):
            return v.upper()
    return ""
