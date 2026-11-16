"""Uptime watchdog. Run it as its own process (run.sh does this):  python watchdog.py

Checks /api/health every minute. If the site has been unreachable for DOWN_AFTER seconds (default 5 minutes)
it emails ALERT_EMAIL (default amiableprinceo@gmail.com), and emails again when the site is back.
It also leaves a notification for the admin dashboard.

Needs SMTP settings to actually send email (see mailer.py). For Gmail create an App Password.
NOTE: this runs on the same machine as the site, so it can't tell you if the whole machine or its internet
connection is down. For that, also add a free external monitor (UptimeRobot, Better Stack) pointed at /api/health."""
from __future__ import annotations

import json
import os
import time
import urllib.request

import db
import mailer

SITE = os.environ.get("SITE_URL", "http://127.0.0.1:8000").rstrip("/")
EVERY = int(os.environ.get("CHECK_EVERY", "60"))
DOWN_AFTER = int(os.environ.get("DOWN_AFTER", "300"))
REMIND = int(os.environ.get("REMIND_EVERY", "3600"))
PUBLIC = os.environ.get("MUSEGO_SITE_URL", SITE)


def healthy() -> bool:
    try:
        with urllib.request.urlopen(SITE + "/api/health", timeout=10) as r:
            return r.status == 200 and json.loads(r.read()).get("ok") is True
    except Exception:
        return False


def fmt(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 3600}h {sec % 3600 // 60}m" if sec >= 3600 else f"{sec // 60}m {sec % 60}s"


def run(once=False):
    down_since, alerted_at = None, None
    print(f"[watchdog] watching {SITE} every {EVERY}s; alert after {DOWN_AFTER}s to {mailer.ALERT_EMAIL}"
          f"{'' if mailer.configured() else '  (SMTP not configured: emails will NOT send)'}", flush=True)
    while True:
        now = time.time()
        if healthy():
            if down_since is not None:
                dur = now - down_since
                if alerted_at:
                    mailer.send(mailer.ALERT_EMAIL, f"[Musego] Site is back up (down {fmt(dur)})",
                                f"{PUBLIC} is responding again.\nIt was unreachable for about {fmt(dur)}, from "
                                f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(down_since))}.")
                if dur >= 60:
                    db.notify("uptime", f"Site recovered after {fmt(dur)} down", f"Down since {time.strftime('%H:%M:%S', time.localtime(down_since))}", "", "success")
                print(f"[watchdog] recovered after {fmt(dur)}", flush=True)
            down_since = alerted_at = None
        else:
            if down_since is None:
                down_since = now
                print("[watchdog] health check failed, watching…", flush=True)
            if now - down_since >= DOWN_AFTER and (alerted_at is None or now - alerted_at >= REMIND):
                first = alerted_at is None
                sent = mailer.send(mailer.ALERT_EMAIL, f"[Musego] SITE DOWN for {fmt(now - down_since)}",
                                   f"{PUBLIC} has not answered its health check for {fmt(now - down_since)} "
                                   f"(since {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(down_since))}).\n\n"
                                   f"Check that the server process and the machine are running. This is an automatic alert from the Musego watchdog.")
                db.notify("uptime", f"SITE DOWN for {fmt(now - down_since)}", "Alert email " + ("sent" if sent else "NOT sent (SMTP not configured)"), "", "danger")
                alerted_at = now
                print(f"[watchdog] ALERT {'sent' if sent else 'not sent'} (down {fmt(now - down_since)})", flush=True)
        if once:
            return down_since, alerted_at
        time.sleep(EVERY)


if __name__ == "__main__":
    run()
