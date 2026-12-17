"""Keep a free Render server awake while an exam is open for online answers.

A free Render web service goes to sleep after 15 minutes without visitors, and its disk
is wiped when it wakes up again, so an open exam and its answers would be lost. While an
exam is open (opened in the last 2 days, or someone started it in the last 3 hours), this
visits the site's own public address every 10 minutes so it counts as a visitor. When no
exam is open, it does nothing and the server may sleep as usual.
"""
import logging
import os
import threading
import time

import requests

from db import connect

log = logging.getLogger(__name__)
EVERY_SECONDS = 600

BUSY_SQL = """SELECT 1 FROM exam_sessions s
              WHERE s.online_open = 1
                AND (COALESCE(s.opened_at, s.created_at) >= datetime('now', '-2 days')
                     OR EXISTS (SELECT 1 FROM submissions b WHERE b.session_id = s.id
                                AND b.started_at >= datetime('now', '-3 hours')))
              LIMIT 1"""


def exam_is_open(db_path: str) -> bool:
    conn = connect(db_path)
    try:
        return conn.execute(BUSY_SQL).fetchone() is not None
    finally:
        conn.close()


def start(app) -> bool:
    """Start the background visitor. Only on Render (RENDER_EXTERNAL_URL is set there)."""
    url = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
    if not url or app.config.get("TESTING") or app.config.get("KEEP_AWAKE") is False:
        return False
    path = app.config["DATABASE_PATH"]

    def loop():
        while True:
            time.sleep(EVERY_SECONDS)
            try:
                if exam_is_open(path):
                    requests.get(url + "/api/health", timeout=15)
            except Exception:  # noqa: BLE001 - never stop the loop
                log.exception("Keep-awake visit failed.")

    threading.Thread(target=loop, name="keep-awake", daemon=True).start()
    log.info("Keep-awake started for %s while an exam is open.", url)
    return True
