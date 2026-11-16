"""Geo-based pricing: country -> currency, FX conversion, and which payment provider to use.

Nigeria pays in NGN through Paystack. Everyone else pays through PayPal. PayPal can only *charge*
a fixed list of currencies, so for any other country we show the local-currency equivalent for
reference but charge in USD (the card/PayPal wallet then converts at the payer's bank rate)."""
from __future__ import annotations

import json
import math
import os
import threading
import time
import urllib.request

import db

# approximate units of currency per 1 USD; refreshed from a public FX feed when reachable
RATES = {
    "USD": 1, "NGN": 1550, "EUR": 0.92, "GBP": 0.79, "AUD": 1.52, "CAD": 1.37, "JPY": 150, "CHF": 0.88, "CNY": 7.2,
    "HKD": 7.8, "SGD": 1.34, "NZD": 1.65, "SEK": 10.6, "NOK": 10.7, "DKK": 6.9, "PLN": 4.0, "CZK": 23.0, "HUF": 360,
    "ILS": 3.7, "MXN": 17.2, "BRL": 5.0, "MYR": 4.7, "PHP": 56, "THB": 35.5, "TWD": 31.5,
    "GHS": 15.5, "KES": 129, "ZAR": 18.5, "EGP": 49, "MAD": 10, "TZS": 2600, "UGX": 3700, "XOF": 600, "XAF": 600,
    "INR": 83, "PKR": 280, "BDT": 118, "LKR": 300, "IDR": 15800, "VND": 25000, "KRW": 1350, "TRY": 33, "AED": 3.67,
    "SAR": 3.75, "QAR": 3.64, "KWD": 0.31, "ARS": 900, "CLP": 950, "COP": 4000, "PEN": 3.75, "UAH": 40, "RUB": 92,
    "RON": 4.6, "BGN": 1.8,
}
PAYPAL_CUR = {"AUD", "BRL", "CAD", "CNY", "CZK", "DKK", "EUR", "HKD", "HUF", "ILS", "JPY", "MYR", "MXN", "TWD", "NZD",
              "NOK", "PHP", "PLN", "GBP", "SGD", "SEK", "CHF", "THB", "USD"}
ZERO_DEC = {"JPY", "HUF", "TWD", "KRW", "VND", "CLP", "UGX", "XAF", "IDR"}

_EUR = "AT BE CY EE FI FR DE GR IE IT LV LT LU MT NL PT SK SI ES HR".split()
COUNTRY_CUR = {c: "EUR" for c in _EUR}
COUNTRY_CUR.update({
    "US": "USD", "NG": "NGN", "GB": "GBP", "AU": "AUD", "CA": "CAD", "JP": "JPY", "CH": "CHF", "CN": "CNY", "HK": "HKD",
    "SG": "SGD", "NZ": "NZD", "SE": "SEK", "NO": "NOK", "DK": "DKK", "PL": "PLN", "CZ": "CZK", "HU": "HUF", "IL": "ILS",
    "MX": "MXN", "BR": "BRL", "MY": "MYR", "PH": "PHP", "TH": "THB", "TW": "TWD", "GH": "GHS", "KE": "KES", "ZA": "ZAR",
    "EG": "EGP", "MA": "MAD", "TZ": "TZS", "UG": "UGX", "SN": "XOF", "CI": "XOF", "BJ": "XOF", "TG": "XOF", "ML": "XOF",
    "BF": "XOF", "NE": "XOF", "CM": "XAF", "GA": "XAF", "TD": "XAF", "CG": "XAF", "IN": "INR", "PK": "PKR", "BD": "BDT",
    "LK": "LKR", "ID": "IDR", "VN": "VND", "KR": "KRW", "TR": "TRY", "AE": "AED", "SA": "SAR", "QA": "QAR", "KW": "KWD",
    "AR": "ARS", "CL": "CLP", "CO": "COP", "PE": "PEN", "UA": "UAH", "RU": "RUB", "RO": "RON", "BG": "BGN",
})
_last_refresh = [0.0]


def refresh_rates():
    """Pull live FX once a day (public endpoint, no key, nothing about users is sent)."""
    try:
        with urllib.request.urlopen("https://open.er-api.com/v6/latest/USD", timeout=6) as r:
            d = json.loads(r.read())
        if d.get("result") == "success":
            for k, v in d["rates"].items():
                if k in RATES and v:
                    RATES[k] = float(v)
            _last_refresh[0] = time.time()
    except Exception:
        pass


def start_refresh_loop():
    def loop():
        while True:
            refresh_rates()
            time.sleep(24 * 3600)
    threading.Thread(target=loop, daemon=True).start()


def exp(cur: str) -> int:
    return 0 if cur in ZERO_DEC else 2


def to_minor(usd: float, cur: str, ex=None) -> int:
    """USD amount -> a tidy price in `cur`, in minor units (kobo, cents, ...)."""
    e = exp(cur) if ex is None else ex
    v = usd * RATES.get(cur, 1)
    if cur != "USD" and v > 0:
        step = 10 ** (math.floor(math.log10(v)) - 1) / 2
        step = max(step, 1 if (cur in ZERO_DEC and ex is None) else 0.01)
        v = round(v / step) * step
    return int(round(v * (10 ** e)))


def to_usd_cents(minor: int, cur: str, ex=None) -> int:
    return int(round(minor / (10 ** (exp(cur) if ex is None else ex)) / RATES.get(cur, 1) * 100))


# Paystack markets and the currency each one pays in. Paystack amounts are always in 1/100 units.
PAYSTACK_CUR = {"NG": "NGN", "GH": "GHS", "ZA": "ZAR", "KE": "KES", "EG": "EGP", "CI": "XOF"}


def paystack_cur(country: str):
    """Currency Paystack will charge for this country, or None. Only currencies enabled on YOUR Paystack
    account work, so list them in PAYSTACK_CURRENCIES (default: NGN only)."""
    enabled = {c.strip().upper() for c in os.environ.get("PAYSTACK_CURRENCIES", "NGN").split(",")}
    cur = PAYSTACK_CUR.get((country or "").upper())
    return cur if cur in enabled else None


def provider_for(country: str) -> str:
    return "paystack" if paystack_cur(country) else "paypal"


def quote(country: str) -> dict:
    country = (country or "").upper()[:2]
    local = COUNTRY_CUR.get(country, "USD")
    prov = provider_for(country)
    charge = paystack_cur(country) if prov == "paystack" else (local if local in PAYPAL_CUR else "USD")
    plans = {k: p["price"] for k, p in db.PLANS.items() if p["price"]}
    yearly = {k: p["yearly"] for k, p in db.PLANS.items() if p.get("yearly")}
    ex = 2 if prov == "paystack" else exp(charge)
    out = {"country": country or None, "provider": prov, "currency": charge, "exp": ex,
           "prices": {k: to_minor(v, charge, ex) for k, v in plans.items()},
           "yearly": {k: to_minor(v, charge, ex) for k, v in yearly.items()},
           "yearly_off": {k: p["yearly_off"] for k, p in db.PLANS.items() if p.get("yearly_off")}}
    if local != charge:                      # reference price in the visitor's own currency
        out["display"] = {"currency": local, "exp": exp(local), "prices": {k: to_minor(v, local) for k, v in plans.items()},
                              "yearly": {k: to_minor(v, local) for k, v in yearly.items()}}
    return out
