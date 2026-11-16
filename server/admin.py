"""Admin API: analytics, users/admins, subscriptions, transactions, enquiries."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import accounts
import db
import pricing
import support

router = APIRouter(prefix="/api/admin", dependencies=[Depends(accounts.require_admin)])
DAY = 86400
ROLES = {"user", "admin"}
PLAN_STATUS = {"active", "canceled", "past_due"}
TXN_STATUS = {"paid", "pending", "failed", "refunded", "canceled"}


def _like(s):
    return f"%{s.strip()}%"


# --------------------------------------------------------------- analytics
@router.get("/stats")
def stats(days: int = 30):
    days = max(7, min(days, 90))
    now = int(time.time())
    today0 = now - now % DAY
    since = today0 - (days - 1) * DAY

    def one(sql, a=()):
        r = db.q(sql, a, one=True)
        return list(r.values())[0] if r else 0

    series = {r["d"]: r for r in db.q(
        "SELECT strftime('%Y-%m-%d',ts,'unixepoch') d, COUNT(*) views, COUNT(DISTINCT vid) uniques FROM visits WHERE ts>=? GROUP BY d", (since,))}
    signups = {r["d"]: r["n"] for r in db.q(
        "SELECT strftime('%Y-%m-%d',created,'unixepoch') d, COUNT(*) n FROM users WHERE created>=? GROUP BY d", (since,))}
    revenue = {r["d"]: r["c"] for r in db.q(
        "SELECT strftime('%Y-%m-%d',created,'unixepoch') d, SUM(COALESCE(usd_cents,amount_cents)) c FROM transactions WHERE status='paid' AND created>=? GROUP BY d", (since,))}
    daily = []
    for i in range(days):
        d = datetime.fromtimestamp(since + i * DAY, timezone.utc).strftime("%Y-%m-%d")
        s = series.get(d, {})
        daily.append({"date": d, "views": s.get("views", 0), "uniques": s.get("uniques", 0),
                      "signups": signups.get(d, 0), "revenue": (revenue.get(d) or 0) / 100})

    paid_users = db.q("SELECT plan, COUNT(*) n FROM users WHERE plan!='free' AND plan_status='active' AND role!='admin' GROUP BY plan")
    mrr = sum((db.PLANS[r["plan"]]["price"] or 0) * r["n"] for r in paid_users)
    return {
        "totals": {
            "users": one("SELECT COUNT(*) FROM users"),
            "admins": one("SELECT COUNT(*) FROM users WHERE role='admin'"),
            "paid_users": sum(r["n"] for r in paid_users),
            "mrr": mrr,
            "revenue": (one("SELECT COALESCE(SUM(COALESCE(usd_cents,amount_cents)),0) FROM transactions WHERE status='paid'")) / 100,
            "refunded": (one("SELECT COALESCE(SUM(COALESCE(usd_cents,amount_cents)),0) FROM transactions WHERE status='refunded'")) / 100,
            "views_today": one("SELECT COUNT(*) FROM visits WHERE ts>=?", (today0,)),
            "visitors_today": one("SELECT COUNT(DISTINCT vid) FROM visits WHERE ts>=?", (today0,)),
            "views_7d": one("SELECT COUNT(*) FROM visits WHERE ts>=?", (today0 - 6 * DAY,)),
            "visitors_7d": one("SELECT COUNT(DISTINCT vid) FROM visits WHERE ts>=?", (today0 - 6 * DAY,)),
            "visitors_period": one("SELECT COUNT(DISTINCT vid) FROM visits WHERE ts>=?", (since,)),
            "guest_visitors_period": one("SELECT COUNT(DISTINCT vid) FROM visits WHERE ts>=? AND user_id IS NULL", (since,)),
            "leads": one("SELECT COUNT(*) FROM leads"),
        },
        "daily": daily,
        "top_pages": db.q("SELECT path, COUNT(*) views, COUNT(DISTINCT vid) uniques FROM visits WHERE ts>=? GROUP BY path ORDER BY views DESC LIMIT 8", (since,)),
        "top_countries": db.q("SELECT COALESCE(country,'??') country, COUNT(DISTINCT vid) visitors FROM visits WHERE ts>=? GROUP BY country ORDER BY visitors DESC LIMIT 8", (since,)),
        "top_referrers": db.q("SELECT ref, COUNT(*) n FROM visits WHERE ts>=? AND ref!='' GROUP BY ref ORDER BY n DESC LIMIT 6", (since,)),
        "plans": db.q("SELECT plan, COUNT(*) n FROM users GROUP BY plan"),
        "recent_signups": db.q("SELECT id,first_name,last_name,email,plan,created FROM users ORDER BY id DESC LIMIT 6"),
    }


# -------------------------------------------------------------------- users
@router.get("/users")
def users(q: str = "", role: str = "", plan: str = "", status: str = "", page: int = 1, per: int = 25):
    where, args = ["1=1"], []
    if q.strip():
        where.append("(first_name||' '||last_name LIKE ? OR email LIKE ? OR (phone_ext||phone) LIKE ?)")
        args += [_like(q)] * 3
    for col, val in (("role", role), ("plan", plan), ("status", status)):
        if val:
            where.append(f"{col}=?"); args.append(val)
    w = " AND ".join(where)
    total = db.q(f"SELECT COUNT(*) n FROM users WHERE {w}", args, one=True)["n"]
    per = max(5, min(per, 100)); page = max(1, page)
    rows = db.q(f"SELECT id,first_name,last_name,phone_ext,phone,email,role,plan,plan_status,plan_renews,custom_minutes,status,country,created,last_login "
                f"FROM users WHERE {w} ORDER BY id DESC LIMIT ? OFFSET ?", args + [per, (page - 1) * per])
    for r in rows:
        r["used_min"] = round(db.used_seconds(f"u:{r['id']}") / 60, 1)
    return {"total": total, "page": page, "per": per, "rows": rows}


class UserIn(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone_ext: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    country: Optional[str] = None
    role: Optional[str] = None
    plan: Optional[str] = None
    plan_status: Optional[str] = None
    status: Optional[str] = None
    plan_renews: Optional[int] = None       # unix ts; 0 clears
    custom_minutes: Optional[int] = None    # 0 clears
    password: Optional[str] = None


def _admins_left_excluding(uid):
    return db.q("SELECT COUNT(*) n FROM users WHERE role='admin' AND status='active' AND id!=?", (uid,), one=True)["n"]


def _apply(uid, body: UserIn, me):
    cur = db.q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not cur:
        raise HTTPException(404, "User not found")
    data = body.dict(exclude_none=True)
    fields = accounts.validate_profile({k: data[k] for k in ("first_name", "last_name", "phone_ext", "phone", "email", "country") if k in data}, partial=True)
    if "role" in data:
        if data["role"] not in ROLES: raise HTTPException(400, "Bad role")
        fields["role"] = data["role"]
    if "plan" in data:
        if data["plan"] not in db.PLANS: raise HTTPException(400, "Bad plan")
        fields["plan"] = data["plan"]
    if "plan_status" in data:
        if data["plan_status"] not in PLAN_STATUS: raise HTTPException(400, "Bad plan status")
        fields["plan_status"] = data["plan_status"]
    if "status" in data:
        if data["status"] not in ("active", "suspended"): raise HTTPException(400, "Bad status")
        fields["status"] = data["status"]
    if "plan_renews" in data:
        fields["plan_renews"] = data["plan_renews"] or None
    if "custom_minutes" in data:
        fields["custom_minutes"] = data["custom_minutes"] or None
    if data.get("password"):
        if len(data["password"]) < 8: raise HTTPException(400, "Password must be at least 8 characters")
        fields["pw_hash"] = db.hash_pw(data["password"])
    if uid == me["id"] and (fields.get("role", "admin") != "admin" or fields.get("status", "active") != "active"):
        raise HTTPException(400, "You can't demote or suspend your own account")
    losing_admin = cur["role"] == "admin" and (fields.get("role", "admin") != "admin" or fields.get("status", "active") != "active")
    if losing_admin and _admins_left_excluding(uid) == 0:
        raise HTTPException(400, "At least one active admin must remain")
    if fields.get("email") and db.q("SELECT id FROM users WHERE email=? AND id!=?", (fields["email"], uid), one=True):
        raise HTTPException(409, "Email already in use")
    if not fields:
        return
    db.x(f"UPDATE users SET {', '.join(k + '=?' for k in fields)} WHERE id=?", list(fields.values()) + [uid])
    if fields.get("status") == "suspended" or "pw_hash" in fields or fields.get("role") == "user":
        db.x("DELETE FROM sessions WHERE user_id=?", (uid,))


class NewUser(UserIn):
    password: str = ""


@router.post("/users")
def create_user(body: NewUser, me=Depends(accounts.require_admin)):
    d = accounts.validate_profile(body.dict())
    if len(body.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters")
    if db.q("SELECT id FROM users WHERE email=?", (d["email"],), one=True):
        raise HTTPException(409, "Email already in use")
    role = body.role if body.role in ROLES else "user"
    plan = body.plan if body.plan in db.PLANS else "free"
    uid = db.x("INSERT INTO users(first_name,last_name,phone_ext,phone,email,pw_hash,role,plan,country,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
               (d["first_name"], d["last_name"], d["phone_ext"], d["phone"], d["email"], db.hash_pw(body.password), role, plan, d.get("country"), int(time.time())))
    return {"id": uid}


@router.patch("/users/{uid}")
def update_user(uid: int, body: UserIn, me=Depends(accounts.require_admin)):
    _apply(uid, body, me)
    return {"ok": True}


@router.delete("/users/{uid}")
def delete_user(uid: int, me=Depends(accounts.require_admin)):
    u = db.q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u: raise HTTPException(404, "User not found")
    if uid == me["id"]: raise HTTPException(400, "You can't delete your own account")
    if u["role"] == "admin" and _admins_left_excluding(uid) == 0: raise HTTPException(400, "At least one active admin must remain")
    db.x("DELETE FROM sessions WHERE user_id=?", (uid,))
    db.x("UPDATE transactions SET user_id=NULL WHERE user_id=?", (uid,))   # keep financial history
    db.x("DELETE FROM usage WHERE owner=?", (f"u:{uid}",))
    db.x("DELETE FROM users WHERE id=?", (uid,))
    return {"ok": True}


# ------------------------------------------------------------ subscriptions
class Sub(BaseModel):
    action: str                    # set | renew | cancel
    plan: Optional[str] = None
    days: int = 30
    charge: bool = False           # also record a paid transaction


@router.post("/users/{uid}/subscription")
def subscription(uid: int, body: Sub):
    u = db.q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u: raise HTTPException(404, "User not found")
    now = int(time.time())
    if body.action == "cancel":
        accounts.record_txn(u, u["plan"], 0, "canceled", "admin", "Subscription canceled by admin")
        db.x("UPDATE users SET plan='free', plan_status='active', plan_renews=NULL WHERE id=?", (uid,))
    elif body.action in ("set", "renew"):
        plan = body.plan if body.action == "set" else u["plan"]
        if plan not in db.PLANS: raise HTTPException(400, "Bad plan")
        days = max(1, min(body.days, 3650))
        base = max(now, u["plan_renews"] or 0) if body.action == "renew" else now
        renews = None if plan == "free" else base + days * DAY
        db.x("UPDATE users SET plan=?, plan_status='active', plan_renews=? WHERE id=?", (plan, renews, uid))
        price = db.PLANS[plan]["price"]
        if body.charge and price:
            accounts.record_txn(u, plan, price * 100, "paid", "admin", f"Recorded by admin ({body.action})")
    else:
        raise HTTPException(400, "Unknown action")
    return {"ok": True}


# ------------------------------------------------------------- transactions
@router.get("/transactions")
def transactions(q: str = "", status: str = "", page: int = 1, per: int = 25):
    where, args = ["1=1"], []
    if q.strip():
        where.append("(t.user_email LIKE ? OR t.reference LIKE ? OR t.note LIKE ?)"); args += [_like(q)] * 3
    if status:
        where.append("t.status=?"); args.append(status)
    w = " AND ".join(where); per = max(5, min(per, 100)); page = max(1, page)
    total = db.q(f"SELECT COUNT(*) n FROM transactions t WHERE {w}", args, one=True)["n"]
    sums = db.q(f"SELECT COALESCE(SUM(CASE WHEN status='paid' THEN COALESCE(usd_cents,amount_cents) END),0) paid, COALESCE(SUM(CASE WHEN status='refunded' THEN COALESCE(usd_cents,amount_cents) END),0) refunded FROM transactions t WHERE {w}", args, one=True)
    rows = db.q(f"SELECT t.*, u.first_name, u.last_name FROM transactions t LEFT JOIN users u ON u.id=t.user_id WHERE {w} ORDER BY t.id DESC LIMIT ? OFFSET ?", args + [per, (page - 1) * per])
    return {"total": total, "rows": rows, "paid_cents": sums["paid"], "refunded_cents": sums["refunded"]}


class TxnIn(BaseModel):
    user_id: Optional[int] = None
    plan: Optional[str] = None
    amount: Optional[float] = None
    status: Optional[str] = None
    note: Optional[str] = None


@router.post("/transactions")
def add_txn(body: TxnIn):
    u = db.q("SELECT * FROM users WHERE id=?", (body.user_id,), one=True)
    if not u: raise HTTPException(404, "User not found")
    st = body.status or "paid"
    if st not in TXN_STATUS: raise HTTPException(400, "Bad status")
    if body.plan and body.plan not in db.PLANS: raise HTTPException(400, "Bad plan")
    return {"id": accounts.record_txn(u, body.plan or u["plan"], int(round((body.amount or 0) * 100)), st, "admin", body.note or "Manual entry")}


@router.patch("/transactions/{tid}")
def edit_txn(tid: int, body: TxnIn):
    if not db.q("SELECT id FROM transactions WHERE id=?", (tid,), one=True): raise HTTPException(404, "Not found")
    f = {}
    if body.status:
        if body.status not in TXN_STATUS: raise HTTPException(400, "Bad status")
        f["status"] = body.status
    if body.amount is not None:
        cur = (db.q("SELECT currency FROM transactions WHERE id=?", (tid,), one=True) or {}).get("currency", "USD")
        f["amount_cents"] = int(round(body.amount * 10 ** pricing.exp(cur)))
        f["usd_cents"] = pricing.to_usd_cents(f["amount_cents"], cur)
    if body.note is not None: f["note"] = body.note[:300]
    if f:
        db.x(f"UPDATE transactions SET {', '.join(k + '=?' for k in f)} WHERE id=?", list(f.values()) + [tid])
    return {"ok": True}


@router.delete("/transactions/{tid}")
def del_txn(tid: int):
    db.x("DELETE FROM transactions WHERE id=?", (tid,))
    return {"ok": True}


@router.get("/leads")
def leads():
    return db.q("SELECT * FROM leads ORDER BY id DESC LIMIT 200")


# ------------------------------------------------------------------ tickets
class AdminReply(BaseModel):
    body: str
    status: Optional[str] = "answered"


class TicketPatch(BaseModel):
    status: str


TICKET_STATUS = {"open", "answered", "closed"}


@router.get("/tickets")
def tickets(status: str = "", q: str = "", page: int = 1, per: int = 25):
    where, args = ["1=1"], []
    if status in TICKET_STATUS:
        where.append("status=?"); args.append(status)
    if q.strip():
        where.append("(subject LIKE ? OR email LIKE ? OR name LIKE ?)"); args += [_like(q)] * 3
    w = " AND ".join(where)
    total = db.q(f"SELECT COUNT(*) n FROM tickets WHERE {w}", args, one=True)["n"]
    rows = db.q(f"SELECT * FROM tickets WHERE {w} ORDER BY admin_unread DESC, updated DESC LIMIT ? OFFSET ?", args + [per, (max(page, 1) - 1) * per])
    counts = {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM tickets GROUP BY status")}
    return {"rows": rows, "total": total, "per": per, "counts": counts}


@router.get("/tickets/{tid}")
def ticket(tid: int):
    t = db.q("SELECT * FROM tickets WHERE id=?", (tid,), one=True)
    if not t:
        raise HTTPException(404, "Not found")
    db.x("UPDATE tickets SET admin_unread=0 WHERE id=?", (tid,))
    t["messages"] = db.q("SELECT author,author_name,body,created FROM ticket_messages WHERE ticket_id=? ORDER BY id", (tid,))
    return t


@router.post("/tickets/{tid}/reply")
def ticket_reply(tid: int, body: AdminReply, me=Depends(accounts.require_admin)):
    t = db.q("SELECT * FROM tickets WHERE id=?", (tid,), one=True)
    if not t:
        raise HTTPException(404, "Not found")
    text = body.body.strip()[:5000]
    if not text:
        raise HTTPException(400, "Write a reply first")
    st = body.status if body.status in TICKET_STATUS else "answered"
    now = int(time.time())
    db.x("INSERT INTO ticket_messages(ticket_id,author,author_name,body,created) VALUES(?,?,?,?,?)",
         (tid, "admin", f"{me['first_name']} (Musego)", text, now))
    db.x("UPDATE tickets SET status=?, updated=?, user_unread=1, admin_unread=0 WHERE id=?", (st, now, tid))
    support._bg(support.email_reply, t, text)
    return {"ok": True}


@router.patch("/tickets/{tid}")
def ticket_status(tid: int, body: TicketPatch):
    if body.status not in TICKET_STATUS:
        raise HTTPException(400, "Bad status")
    db.x("UPDATE tickets SET status=?, updated=? WHERE id=?", (body.status, int(time.time()), tid))
    return {"ok": True}


@router.delete("/tickets/{tid}")
def ticket_delete(tid: int):
    db.x("DELETE FROM ticket_messages WHERE ticket_id=?", (tid,))
    db.x("DELETE FROM tickets WHERE id=?", (tid,))
    return {"ok": True}


# ----------------------------------------------------------- notifications
@router.get("/notifications")
def notifications(unread: int = 0, limit: int = 100):
    rows = db.q(f"SELECT * FROM notifications {'WHERE is_read=0' if unread else ''} ORDER BY id DESC LIMIT ?", (min(limit, 300),))
    n = db.q("SELECT COUNT(*) n FROM notifications WHERE is_read=0", one=True)["n"]
    t = db.q("SELECT COUNT(*) n FROM tickets WHERE admin_unread=1 AND status!='closed'", one=True)["n"]
    return {"rows": rows, "unread": n, "tickets_waiting": t}


class ReadIn(BaseModel):
    ids: Optional[list] = None


@router.post("/notifications/read")
def notifications_read(body: ReadIn):
    if body.ids:
        for i in body.ids:
            db.x("UPDATE notifications SET is_read=1 WHERE id=?", (int(i),))
    else:
        db.x("UPDATE notifications SET is_read=1 WHERE is_read=0")
    return {"ok": True}


@router.delete("/notifications")
def notifications_clear():
    db.x("DELETE FROM notifications WHERE is_read=1")
    return {"ok": True}
