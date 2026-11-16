"""SQLite storage for Musego: users, sessions, transactions, visits, usage, leads."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DATA = Path(os.environ.get("MUSEGO_DATA", Path(__file__).resolve().parent / "data"))
DATA.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA / "musego.db"

# Plan catalogue (single source of truth for pricing + limits)
PLANS = {
    "free":    {"name": "Free",    "price": 0,    "minutes": 10,   "wav": False, "clone": False, "best": False, "upload_mb": 300,
                "downloads": "Result downloads removed right after you download them or log out"},
    "creator": {"name": "Creator", "price": 5,    "minutes": 300,  "wav": True,  "clone": True,  "best": False, "upload_mb": 2048, "yearly_off": 15,
                "downloads": "Result downloads kept 3 days, originals kept 1 month"},
    "studio":  {"name": "Studio",  "price": 12,   "minutes": 1500, "wav": True,  "clone": True,  "best": True,  "upload_mb": 4096, "yearly_off": 20,
                "downloads": "Result downloads kept 3 days, originals kept 1 month"},
    "pro":     {"name": "Pro",     "price": None, "minutes": None, "wav": True,  "clone": True,  "best": True,  "upload_mb": None,   # custom
                "downloads": "Custom"},
}
PRO_UPLOAD_MB = int(os.environ.get("MUSEGO_PRO_UPLOAD_MB", "20480"))   # what "custom" means technically until an agreement says otherwise
for _k, _p in PLANS.items():
    if _p.get("yearly_off"):       # yearly = 12 months minus the discount
        _p["yearly"] = round(_p["price"] * 12 * (100 - _p["yearly_off"]) / 100, 2)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  first_name TEXT NOT NULL, last_name TEXT NOT NULL,
  phone_ext TEXT NOT NULL, phone TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE, pw_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'user',
  plan TEXT NOT NULL DEFAULT 'free',
  plan_status TEXT NOT NULL DEFAULT 'active',
  plan_renews INTEGER,
  custom_minutes INTEGER,
  status TEXT NOT NULL DEFAULT 'active',
  country TEXT, created INTEGER NOT NULL, last_login INTEGER
);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS transactions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, user_email TEXT, plan TEXT, amount_cents INTEGER NOT NULL DEFAULT 0,
  currency TEXT NOT NULL DEFAULT 'USD', status TEXT NOT NULL, provider TEXT, reference TEXT, note TEXT, created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS visits(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, vid TEXT, path TEXT, country TEXT, ref TEXT, user_id INTEGER, ua TEXT
);
CREATE INDEX IF NOT EXISTS ix_visits_ts ON visits(ts);
CREATE TABLE IF NOT EXISTS usage(owner TEXT NOT NULL, month TEXT NOT NULL, seconds REAL NOT NULL DEFAULT 0, PRIMARY KEY(owner, month));
CREATE TABLE IF NOT EXISTS payments(
  reference TEXT PRIMARY KEY, user_id INTEGER NOT NULL, plan TEXT NOT NULL, provider TEXT NOT NULL,
  currency TEXT NOT NULL, amount_minor INTEGER NOT NULL, usd_cents INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
  provider_ref TEXT, created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs(
  id TEXT PRIMARY KEY, owner TEXT NOT NULL, tool TEXT NOT NULL, status TEXT NOT NULL, opts TEXT, sources TEXT, ref TEXT,
  original_name TEXT, seconds REAL DEFAULT 0, results TEXT, notes TEXT, meta TEXT, message TEXT,
  created INTEGER NOT NULL, downloaded_at INTEGER, stems_deleted INTEGER NOT NULL DEFAULT 0,
  fp TEXT, dur REAL, preview INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_jobs_owner ON jobs(owner, created);
CREATE TABLE IF NOT EXISTS tickets(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT, email TEXT NOT NULL, subject TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT 'general', status TEXT NOT NULL DEFAULT 'open', created INTEGER NOT NULL, updated INTEGER NOT NULL,
  user_unread INTEGER NOT NULL DEFAULT 0, admin_unread INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS ticket_messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL, author TEXT NOT NULL, author_name TEXT, body TEXT NOT NULL, created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications(
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT, link TEXT, level TEXT NOT NULL DEFAULT 'info',
  is_read INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS leads(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, email TEXT, company TEXT, message TEXT, created INTEGER NOT NULL);
"""


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def q(sql, args=(), one=False):
    with conn() as c:
        cur = c.execute(sql, args)
        rows = cur.fetchall()
    rows = [dict(r) for r in rows]
    return (rows[0] if rows else None) if one else rows


def x(sql, args=()):
    """Execute a write; return lastrowid."""
    with conn() as c:
        return c.execute(sql, args).lastrowid


# ------------------------------------------------------------------ passwords
def hash_pw(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return salt.hex() + "$" + h.hex()


def check_pw(pw: str, stored: str) -> bool:
    try:
        salt, h = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000)
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


def init():
    with conn() as c:
        c.executescript(SCHEMA)
        cols = [r[1] for r in c.execute("PRAGMA table_info(transactions)")]
        if "usd_cents" not in cols:
            c.execute("ALTER TABLE transactions ADD COLUMN usd_cents INTEGER")
        uc = [r[1] for r in c.execute("PRAGMA table_info(users)")]
        if "avatar" not in uc:
            c.execute("ALTER TABLE users ADD COLUMN avatar INTEGER")
        pc = [r[1] for r in c.execute("PRAGMA table_info(payments)")]
        if "period" not in pc:
            c.execute("ALTER TABLE payments ADD COLUMN period TEXT NOT NULL DEFAULT 'month'")
        jc = [r[1] for r in c.execute("PRAGMA table_info(jobs)")]
        for col, ddl in (("fp", "TEXT"), ("dur", "REAL"), ("preview", "INTEGER NOT NULL DEFAULT 0")):
            if col not in jc:
                c.execute(f"ALTER TABLE jobs ADD COLUMN {col} {ddl}")
    if not q("SELECT id FROM users WHERE role='admin' LIMIT 1", one=True):
        email = os.environ.get("MUSEGO_ADMIN_EMAIL", "admin@musego.local").lower()
        pw = os.environ.get("MUSEGO_ADMIN_PASSWORD") or secrets.token_urlsafe(9)
        x("INSERT INTO users(first_name,last_name,phone_ext,phone,email,pw_hash,role,plan,created) VALUES(?,?,?,?,?,?,?,?,?)",
          ("Musego", "Admin", "+1", "0000000", email, hash_pw(pw), "admin", "pro", int(time.time())))
        print("\n" + "=" * 60 + f"\n  FIRST-RUN ADMIN ACCOUNT\n  email:    {email}\n  password: {pw}\n  (change it in Account → Password)\n" + "=" * 60 + "\n", flush=True)


# --------------------------------------------------------------------- usage
def month_key() -> str:
    return time.strftime("%Y-%m", time.gmtime())


def used_seconds(owner: str) -> float:
    r = q("SELECT seconds FROM usage WHERE owner=? AND month=?", (owner, month_key()), one=True)
    return r["seconds"] if r else 0.0


def add_usage(owner: str, seconds: float):
    x("INSERT INTO usage(owner,month,seconds) VALUES(?,?,?) ON CONFLICT(owner,month) DO UPDATE SET seconds=MAX(0,seconds+?)",
      (owner, month_key(), max(0, seconds), seconds))


# -------------------------------------------------------------- notifications
def notify(kind: str, title: str, body: str = "", link: str = "", level: str = "info"):
    """Admin-dashboard notification (never raises)."""
    try:
        x("INSERT INTO notifications(kind,title,body,link,level,created) VALUES(?,?,?,?,?,?)",
          (kind, title[:160], body[:600], link, level, int(time.time())))
    except Exception:
        pass
