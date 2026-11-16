"""Tiny SMTP mailer. Configure with env vars (Gmail: use an App Password):
   SMTP_HOST=smtp.gmail.com SMTP_PORT=587 SMTP_USER=you@gmail.com SMTP_PASS=app-password SMTP_FROM=you@gmail.com
   ALERT_EMAIL=amiableprinceo@gmail.com   (where site-down alerts go)"""
from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage

ALERT_EMAIL = os.environ.get("ALERT_EMAIL", "amiableprinceo@gmail.com")


def configured() -> bool:
    return bool(os.environ.get("SMTP_HOST") and os.environ.get("SMTP_USER") and os.environ.get("SMTP_PASS"))


def send(to: str, subject: str, body: str) -> bool:
    """Send a plain-text email. Returns False (never raises) if SMTP isn't configured or the send fails."""
    if not configured():
        print(f"[mailer] SMTP not configured — would have emailed {to}: {subject}", flush=True)
        return False
    host, port = os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "587"))
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM") or os.environ["SMTP_USER"]
    msg["To"], msg["Subject"] = to, subject
    msg.set_content(body)
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=20, context=ssl.create_default_context()) as s:
                s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"]); s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as s:
                if os.environ.get("SMTP_TLS", "1") != "0":
                    s.starttls(context=ssl.create_default_context())
                s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"]); s.send_message(msg)
        return True
    except Exception as e:  # noqa
        print(f"[mailer] send failed: {e}", flush=True)
        return False
