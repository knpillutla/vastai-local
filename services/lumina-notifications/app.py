#!/usr/bin/env python3
"""Lumina Studio — Notifications & Alerting Microservice (`lumina-notifications`, port 8782).

Owns:
  - In-App Notification Bell feed (`notifications`)
  - Org Notification Channels (`notification_channels`: Slack Incoming Webhook, Email alert address)
  - Real-time dispatch for production completion, review approvals, spend cap alerts & GPU events
"""

from __future__ import annotations

import json
import os
import urllib.request
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="Lumina Notifications & Alerting Service", version="1.0.0")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS notifications (
    id BIGSERIAL PRIMARY KEY,
    org_id TEXT NOT NULL DEFAULT 'org_personal',
    user_email TEXT NOT NULL DEFAULT '',
    level TEXT NOT NULL DEFAULT 'info',
    category TEXT NOT NULL DEFAULT 'system',
    title TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_notif_org ON notifications(org_id, is_read, created_at DESC);

CREATE TABLE IF NOT EXISTS notification_channels (
    org_id TEXT PRIMARY KEY,
    slack_webhook_url TEXT NOT NULL DEFAULT '',
    alert_email TEXT NOT NULL DEFAULT '',
    notify_on_render BOOLEAN NOT NULL DEFAULT TRUE,
    notify_on_review BOOLEAN NOT NULL DEFAULT TRUE,
    notify_on_spend_cap BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


@contextmanager
def _conn():
    with psycopg.connect(DATABASE_URL, row_factory=dict_row, autocommit=True) as c:
        yield c


def _init_db() -> bool:
    if not DATABASE_URL:
        return False
    try:
        with _conn() as c:
            c.execute(_SCHEMA_SQL)
        return True
    except Exception:
        return False


class SendNotificationReq(BaseModel):
    org_id: str = "org_personal"
    user_email: str = ""
    level: str = "info"       # info | success | warn | error
    category: str = "system"  # render | review | billing | gpu | system
    title: str
    message: str = ""


class ChannelConfigReq(BaseModel):
    org_id: str = "org_personal"
    slack_webhook_url: str = ""
    alert_email: str = ""
    notify_on_render: bool = True
    notify_on_review: bool = True
    notify_on_spend_cap: bool = True


@app.on_event("startup")
def _on_startup() -> None:
    _init_db()


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-notifications", "channels": ["in_app", "slack_webhook", "email_ready"]}


@app.get("/notifications")
def list_notifications(org_id: str = "org_personal", limit: int = 30) -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        rows = c.execute("SELECT * FROM notifications WHERE org_id = %s ORDER BY created_at DESC LIMIT %s", (oid, min(100, max(1, limit)))).fetchall()
        unread = c.execute("SELECT COUNT(*) AS c FROM notifications WHERE org_id = %s AND is_read = FALSE", (oid,)).fetchone()
    return {"ok": True, "unread_count": int(unread["c"] or 0) if unread else 0, "items": [dict(r) for r in rows]}


@app.post("/notifications/send")
def send_notification(req: SendNotificationReq) -> dict[str, Any]:
    oid = str(req.org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        c.execute(
            "INSERT INTO notifications (org_id, user_email, level, category, title, message) VALUES (%s, %s, %s, %s, %s, %s)",
            (oid, req.user_email, req.level, req.category, req.title, req.message),
        )
        ch = c.execute("SELECT slack_webhook_url FROM notification_channels WHERE org_id = %s", (oid,)).fetchone()
    slack_url = str((ch or {}).get("slack_webhook_url") or "").strip()
    if slack_url.startswith("https://"):
        try:
            body = json.dumps({"text": f"*[Lumina • {req.category.upper()}]* {req.title}\n{req.message}"}).encode("utf-8")
            http_req = urllib.request.Request(slack_url, data=body, headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(http_req, timeout=4.0)
        except Exception:
            pass
    return {"ok": True}


@app.post("/notifications/mark-read")
def mark_all_read(org_id: str = "org_personal") -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        c.execute("UPDATE notifications SET is_read = TRUE WHERE org_id = %s", (oid,))
    return {"ok": True}


@app.get("/channels")
def get_channels(org_id: str = "org_personal") -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        c.execute("INSERT INTO notification_channels (org_id) VALUES (%s) ON CONFLICT (org_id) DO NOTHING", (oid,))
        row = c.execute("SELECT * FROM notification_channels WHERE org_id = %s", (oid,)).fetchone()
    return {"ok": True, "channels": dict(row) if row else {"org_id": oid}}


@app.put("/channels")
def update_channels(req: ChannelConfigReq) -> dict[str, Any]:
    oid = str(req.org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        c.execute(
            """
            INSERT INTO notification_channels (org_id, slack_webhook_url, alert_email, notify_on_render, notify_on_review, notify_on_spend_cap, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (org_id) DO UPDATE SET
                slack_webhook_url = EXCLUDED.slack_webhook_url,
                alert_email = EXCLUDED.alert_email,
                notify_on_render = EXCLUDED.notify_on_render,
                notify_on_review = EXCLUDED.notify_on_review,
                notify_on_spend_cap = EXCLUDED.notify_on_spend_cap,
                updated_at = NOW()
            """,
            (oid, req.slack_webhook_url.strip(), req.alert_email.strip(), req.notify_on_render, req.notify_on_review, req.notify_on_spend_cap),
        )
    return get_channels(oid)


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8782"))
    uvicorn.run(app, host="0.0.0.0", port=port)
