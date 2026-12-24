#!/usr/bin/env python3
"""Lumina Studio — Multi-Platform Auto-Scheduler & Publishing Microservice (`lumina-publishing`, port 8774).

Owns scheduled cross-platform publishing across YouTube Long, YouTube Shorts,
TikTok, and Instagram Reels with per-platform titles, hashtags, and status tracking.
"""

from __future__ import annotations

import os
import time
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Lumina Multi-Platform Publishing & Scheduler", version="1.0.0")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS scheduled_posts (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL DEFAULT 'org_personal',
    user_email TEXT NOT NULL DEFAULT '',
    production_id TEXT NOT NULL,
    production_title TEXT NOT NULL DEFAULT '',
    artifact_name TEXT NOT NULL DEFAULT 'final_story.mp4',
    platform TEXT NOT NULL DEFAULT 'youtube_shorts',
    post_title TEXT NOT NULL DEFAULT '',
    caption_hashtags TEXT NOT NULL DEFAULT '',
    scheduled_for TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_sched_posts_org ON scheduled_posts(org_id, scheduled_for ASC);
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


class SchedulePostReq(BaseModel):
    org_id: str = "org_personal"
    user_email: str = ""
    production_id: str
    production_title: str = ""
    artifact_name: str = "final_story.mp4"
    platform: str = "youtube_shorts"  # youtube_long | youtube_shorts | tiktok | instagram_reels
    post_title: str = ""
    caption_hashtags: str = ""
    scheduled_for: str = ""


@app.on_event("startup")
def _on_startup() -> None:
    _init_db()


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-publishing", "platforms": ["youtube_long", "youtube_shorts", "tiktok", "instagram_reels"]}


@app.get("/schedule")
def list_scheduled(org_id: str = "org_personal") -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        rows = c.execute("SELECT * FROM scheduled_posts WHERE org_id = %s ORDER BY scheduled_for ASC, created_at DESC", (oid,)).fetchall()
    return {"ok": True, "posts": [dict(r) for r in rows]}


@app.post("/schedule")
def create_scheduled(req: SchedulePostReq) -> dict[str, Any]:
    oid = str(req.org_id or "org_personal").strip().lower()
    _init_db()
    pid = f"pub_{int(time.time() * 1000)}"
    with _conn() as c:
        c.execute(
            """
            INSERT INTO scheduled_posts (id, org_id, user_email, production_id, production_title, artifact_name, platform, post_title, caption_hashtags, scheduled_for, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'scheduled')
            """,
            (pid, oid, req.user_email, req.production_id, req.production_title, req.artifact_name, req.platform, req.post_title or req.production_title, req.caption_hashtags, req.scheduled_for),
        )
    return list_scheduled(oid)


@app.post("/schedule/{post_id}/publish-now")
def publish_now(post_id: str) -> dict[str, Any]:
    _init_db()
    with _conn() as c:
        row = c.execute("UPDATE scheduled_posts SET status = 'published' WHERE id = %s RETURNING org_id", (post_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Scheduled post not found")
    return list_scheduled(row["org_id"])


@app.delete("/schedule/{post_id}")
def delete_scheduled(post_id: str) -> dict[str, Any]:
    _init_db()
    with _conn() as c:
        c.execute("DELETE FROM scheduled_posts WHERE id = %s", (post_id,))
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8774"))
    uvicorn.run(app, host="0.0.0.0", port=port)
