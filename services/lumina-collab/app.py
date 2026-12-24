#!/usr/bin/env python3
"""Lumina Studio — Collaboration, Approvals, API Keys, Webhooks & Audit Logs (`lumina-collab`, port 8775).

Owns:
  - Shareable Client Review Links (`review_links` + `review_comments` with timestamps & Approval status)
  - Scoped Public API Keys (`org_api_keys` — `lum_live_...`) for B2B / Zapier / n8n automation
  - Outbound Webhooks (`org_webhooks` — `production.completed`, `review.approved`, `billing.cap_alert`)
  - Immutable Enterprise Audit Logs (`audit_logs`)
"""

from __future__ import annotations

import hashlib
import os
import secrets
import time
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Lumina Collaboration, API Keys & Audit Service", version="1.0.0")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS review_links (
    token TEXT PRIMARY KEY,
    org_id TEXT NOT NULL DEFAULT 'org_personal',
    production_id TEXT NOT NULL,
    production_title TEXT NOT NULL DEFAULT '',
    artifact_name TEXT NOT NULL DEFAULT 'final_story.mp4',
    status TEXT NOT NULL DEFAULT 'pending_review',
    created_by TEXT NOT NULL DEFAULT '',
    approved_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    approved_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS review_comments (
    id BIGSERIAL PRIMARY KEY,
    review_token TEXT NOT NULL REFERENCES review_links(token) ON DELETE CASCADE,
    author TEXT NOT NULL DEFAULT 'Reviewer',
    timecode_sec DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    comment TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS org_api_keys (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL DEFAULT 'org_personal',
    name TEXT NOT NULL,
    key_prefix TEXT NOT NULL,
    key_hash TEXT NOT NULL,
    scopes TEXT NOT NULL DEFAULT 'productions:write,reviews:read',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS org_webhooks (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL DEFAULT 'org_personal',
    url TEXT NOT NULL,
    events TEXT NOT NULL DEFAULT 'production.completed,review.approved',
    secret TEXT NOT NULL DEFAULT '',
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id BIGSERIAL PRIMARY KEY,
    org_id TEXT NOT NULL DEFAULT 'org_personal',
    actor_email TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    resource TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_audit_org ON audit_logs(org_id, created_at DESC);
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


def _write_audit(org_id: str, actor: str, action: str, resource: str, detail: str = "") -> None:
    try:
        with _conn() as c:
            c.execute(
                "INSERT INTO audit_logs (org_id, actor_email, action, resource, detail) VALUES (%s, %s, %s, %s, %s)",
                (org_id, actor, action, resource, detail),
            )
    except Exception:
        pass


class CreateReviewReq(BaseModel):
    org_id: str = "org_personal"
    production_id: str
    production_title: str = ""
    artifact_name: str = "final_story.mp4"
    created_by: str = ""


class AddCommentReq(BaseModel):
    author: str = "Client Reviewer"
    timecode_sec: float = 0.0
    comment: str


class ApproveReviewReq(BaseModel):
    approved_by: str = "Creative Director"
    status: str = "approved"  # approved | changes_requested


class CreateApiKeyReq(BaseModel):
    org_id: str = "org_personal"
    name: str
    scopes: str = "productions:write,reviews:read"
    created_by: str = ""


class CreateWebhookReq(BaseModel):
    org_id: str = "org_personal"
    url: str
    events: str = "production.completed,review.approved"
    created_by: str = ""


class AuditEventReq(BaseModel):
    org_id: str = "org_personal"
    actor_email: str = ""
    action: str
    resource: str = ""
    detail: str = ""


@app.on_event("startup")
def _on_startup() -> None:
    _init_db()


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-collab", "features": ["reviews", "approvals", "api_keys", "webhooks", "audit_logs"]}


# --- Client Review Links & Approvals ---
@app.get("/reviews")
def list_reviews(org_id: str = "org_personal") -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        rows = c.execute(
            """
            SELECT r.*,
                   COALESCE((SELECT COUNT(*) FROM review_comments rc WHERE rc.review_token = r.token), 0) AS comment_count
            FROM review_links r
            WHERE r.org_id = %s
            ORDER BY r.created_at DESC
            """,
            (oid,),
        ).fetchall()
    return {"ok": True, "reviews": [dict(r) for r in rows]}


@app.post("/reviews")
def create_review(req: CreateReviewReq) -> dict[str, Any]:
    oid = str(req.org_id or "org_personal").strip().lower()
    _init_db()
    tok = f"rev_{secrets.token_urlsafe(10)}"
    with _conn() as c:
        c.execute(
            "INSERT INTO review_links (token, org_id, production_id, production_title, artifact_name, created_by) VALUES (%s, %s, %s, %s, %s, %s)",
            (tok, oid, req.production_id, req.production_title, req.artifact_name, req.created_by),
        )
    _write_audit(oid, req.created_by, "review.created", req.production_id, f"Shareable review link {tok}")
    return {"ok": True, "token": tok, "reviews": list_reviews(oid)["reviews"]}


@app.get("/reviews/{token}")
def get_review(token: str) -> dict[str, Any]:
    _init_db()
    with _conn() as c:
        row = c.execute("SELECT * FROM review_links WHERE token = %s", (token,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Review link not found")
        comments = c.execute("SELECT * FROM review_comments WHERE review_token = %s ORDER BY timecode_sec ASC, created_at ASC", (token,)).fetchall()
    return {"ok": True, "review": dict(row), "comments": [dict(x) for x in comments]}


@app.post("/reviews/{token}/comments")
def add_review_comment(token: str, req: AddCommentReq) -> dict[str, Any]:
    _init_db()
    with _conn() as c:
        c.execute(
            "INSERT INTO review_comments (review_token, author, timecode_sec, comment) VALUES (%s, %s, %s, %s)",
            (token, req.author, float(req.timecode_sec or 0.0), req.comment.strip()),
        )
    return get_review(token)


@app.post("/reviews/{token}/approve")
def approve_review(token: str, req: ApproveReviewReq) -> dict[str, Any]:
    _init_db()
    st = "changes_requested" if req.status == "changes_requested" else "approved"
    with _conn() as c:
        row = c.execute(
            "UPDATE review_links SET status = %s, approved_by = %s, approved_at = NOW() WHERE token = %s RETURNING org_id, production_id",
            (st, req.approved_by, token),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Review link not found")
    _write_audit(row["org_id"], req.approved_by, f"review.{st}", row["production_id"], f"Review {token} marked {st}")
    return get_review(token)


# --- Public API Keys ---
@app.get("/api-keys")
def list_api_keys(org_id: str = "org_personal") -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        rows = c.execute("SELECT id, org_id, name, key_prefix, scopes, created_by, created_at FROM org_api_keys WHERE org_id = %s ORDER BY created_at DESC", (oid,)).fetchall()
    return {"ok": True, "api_keys": [dict(r) for r in rows]}


@app.post("/api-keys")
def create_api_key(req: CreateApiKeyReq) -> dict[str, Any]:
    oid = str(req.org_id or "org_personal").strip().lower()
    _init_db()
    raw_key = f"lum_live_{secrets.token_hex(18)}"
    kid = f"key_{int(time.time() * 1000)}"
    khash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    with _conn() as c:
        c.execute(
            "INSERT INTO org_api_keys (id, org_id, name, key_prefix, key_hash, scopes, created_by) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (kid, oid, req.name.strip(), raw_key[:16] + "...", khash, req.scopes, req.created_by),
        )
    _write_audit(oid, req.created_by, "api_key.created", kid, f"Created API key '{req.name}'")
    return {"ok": True, "plain_key": raw_key, "api_keys": list_api_keys(oid)["api_keys"]}


@app.delete("/api-keys/{key_id}")
def delete_api_key(key_id: str) -> dict[str, Any]:
    _init_db()
    with _conn() as c:
        c.execute("DELETE FROM org_api_keys WHERE id = %s", (key_id,))
    return {"ok": True}


# --- Outbound Webhooks ---
@app.get("/webhooks")
def list_webhooks(org_id: str = "org_personal") -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        rows = c.execute("SELECT id, org_id, url, events, active, created_at FROM org_webhooks WHERE org_id = %s ORDER BY created_at DESC", (oid,)).fetchall()
    return {"ok": True, "webhooks": [dict(r) for r in rows]}


@app.post("/webhooks")
def create_webhook(req: CreateWebhookReq) -> dict[str, Any]:
    oid = str(req.org_id or "org_personal").strip().lower()
    _init_db()
    wid = f"wh_{int(time.time() * 1000)}"
    sec = f"whsec_{secrets.token_hex(12)}"
    with _conn() as c:
        c.execute(
            "INSERT INTO org_webhooks (id, org_id, url, events, secret) VALUES (%s, %s, %s, %s, %s)",
            (wid, oid, req.url.strip(), req.events, sec),
        )
    _write_audit(oid, req.created_by, "webhook.created", wid, req.url.strip())
    return {"ok": True, "secret": sec, "webhooks": list_webhooks(oid)["webhooks"]}


@app.delete("/webhooks/{wh_id}")
def delete_webhook(wh_id: str) -> dict[str, Any]:
    _init_db()
    with _conn() as c:
        c.execute("DELETE FROM org_webhooks WHERE id = %s", (wh_id,))
    return {"ok": True}


# --- Enterprise Audit Logs ---
@app.get("/audit")
def list_audit_logs(org_id: str = "org_personal", limit: int = 50) -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        rows = c.execute("SELECT * FROM audit_logs WHERE org_id = %s ORDER BY created_at DESC LIMIT %s", (oid, min(200, max(1, limit)))).fetchall()
    return {"ok": True, "logs": [dict(r) for r in rows]}


@app.post("/audit")
def record_audit(req: AuditEventReq) -> dict[str, Any]:
    _init_db()
    _write_audit(req.org_id, req.actor_email, req.action, req.resource, req.detail)
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8775"))
    uvicorn.run(app, host="0.0.0.0", port=port)
