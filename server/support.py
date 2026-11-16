"""Support tickets: users write to the admins, admins answer from the dashboard."""
from __future__ import annotations

import threading
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

import accounts
import db
import mailer

router = APIRouter(prefix="/api/tickets")
CATEGORIES = {"general", "billing", "technical", "account", "feature"}
_recent: dict = {}


class NewTicket(BaseModel):
    subject: str
    message: str
    category: Optional[str] = "general"
    name: Optional[str] = ""
    email: Optional[str] = ""


class Reply(BaseModel):
    body: str


def _clean(s, n):
    return (s or "").strip()[:n]


def _bg(fn, *a):
    threading.Thread(target=fn, args=a, daemon=True).start()


@router.post("")
def create(body: NewTicket, request: Request):
    u = accounts.current_user(request)
    ip = request.client.host if request.client else "?"
    now = time.time()
    hits = [t for t in _recent.get(ip, []) if now - t < 3600]
    if len(hits) >= 6:
        raise HTTPException(429, "You've sent several tickets recently. Please wait a while before sending another.")
    subject, msg = _clean(body.subject, 140), _clean(body.message, 5000)
    if len(subject) < 3 or len(msg) < 10:
        raise HTTPException(400, "Please add a subject and describe the problem (at least a sentence).")
    if u:
        name, email = f"{u['first_name']} {u['last_name']}", u["email"]
    else:
        name, email = _clean(body.name, 80), _clean(body.email, 160).lower()
        if not name or not accounts.EMAIL_RE.match(email):
            raise HTTPException(400, "Please enter your name and a valid email so we can reply.")
    cat = body.category if body.category in CATEGORIES else "general"
    t = int(now)
    tid = db.x("INSERT INTO tickets(user_id,name,email,subject,category,status,created,updated,user_unread,admin_unread) VALUES(?,?,?,?,?,'open',?,?,0,1)",
               (u["id"] if u else None, name, email, subject, cat, t, t))
    db.x("INSERT INTO ticket_messages(ticket_id,author,author_name,body,created) VALUES(?,?,?,?,?)", (tid, "user", name, msg, t))
    _recent[ip] = hits + [now]
    db.notify("ticket", f"New ticket #{tid}: {subject}", f"{name} <{email}> · {cat}", f"/admin#tickets/{tid}", "info")
    return {"id": tid, "guest": u is None}


def _own(tid: int, u) -> dict:
    t = db.q("SELECT * FROM tickets WHERE id=? AND user_id=?", (tid, u["id"]), one=True)
    if not t:
        raise HTTPException(404, "Ticket not found")
    return t


@router.get("")
def mine(u=Depends(accounts.require_user)):
    return db.q("SELECT id,subject,category,status,created,updated,user_unread FROM tickets WHERE user_id=? ORDER BY updated DESC LIMIT 100", (u["id"],))


@router.get("/{tid}")
def thread(tid: int, u=Depends(accounts.require_user)):
    t = _own(tid, u)
    db.x("UPDATE tickets SET user_unread=0 WHERE id=?", (tid,))
    t["messages"] = db.q("SELECT author,author_name,body,created FROM ticket_messages WHERE ticket_id=? ORDER BY id", (tid,))
    return t


@router.post("/{tid}/reply")
def reply(tid: int, body: Reply, u=Depends(accounts.require_user)):
    t = _own(tid, u)
    msg = _clean(body.body, 5000)
    if len(msg) < 2:
        raise HTTPException(400, "Write a message first")
    now = int(time.time())
    db.x("INSERT INTO ticket_messages(ticket_id,author,author_name,body,created) VALUES(?,?,?,?,?)", (tid, "user", t["name"], msg, now))
    db.x("UPDATE tickets SET status='open', updated=?, admin_unread=1 WHERE id=?", (now, tid))
    db.notify("ticket", f"Reply on ticket #{tid}: {t['subject']}", f"{t['name']}: {msg[:140]}", f"/admin#tickets/{tid}")
    return {"ok": True}


@router.post("/{tid}/close")
def close(tid: int, u=Depends(accounts.require_user)):
    _own(tid, u)
    db.x("UPDATE tickets SET status='closed', updated=? WHERE id=?", (int(time.time()), tid))
    return {"ok": True}


def email_reply(t: dict, text: str):
    mailer.send(t["email"], f"Re: {t['subject']} [Musego support #{t['id']}]",
                f"Hi {t['name'].split(' ')[0] or 'there'},\n\n{text}\n\n— Musego support\n\n"
                f"You can also see this conversation in your account: /support")
