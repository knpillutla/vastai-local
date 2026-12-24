#!/usr/bin/env python3
"""Lumina Studio — Personal Digital Twin Avatars & Bulk CSV Personalized Videos (`lumina-personalization`, port 8787)."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

app = FastAPI(title="Lumina Personalization & Digital Twin Service", version="1.0.0")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
DATA_DIR = Path(os.environ.get("PERSONALIZATION_DATA_DIR", "/data/vast-stories/_personalization"))
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _conn() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def _init_db() -> None:
    if not DATABASE_URL:
        return
    with _conn() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS personal_avatars (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL DEFAULT 'org_personal',
                name TEXT NOT NULL,
                role_label TEXT NOT NULL DEFAULT 'Founder / Presenter',
                language TEXT NOT NULL DEFAULT 'English',
                source_video_path TEXT NOT NULL DEFAULT '',
                portrait_path TEXT NOT NULL DEFAULT '',
                voice_sample_path TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'ready',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS personalization_campaigns (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL DEFAULT 'org_personal',
                name TEXT NOT NULL,
                avatar_id TEXT NOT NULL DEFAULT '',
                script_template TEXT NOT NULL,
                total_rows INTEGER NOT NULL DEFAULT 0,
                rows_preview JSONB NOT NULL DEFAULT '[]'::jsonb,
                status TEXT NOT NULL DEFAULT 'queued',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        c.commit()


@app.on_event("startup")
def startup() -> None:
    _init_db()


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-personalization"}


@app.get("/overview")
def overview(org_id: str = "org_personal") -> dict[str, Any]:
    with _conn() as c:
        avatars = c.execute("SELECT * FROM personal_avatars WHERE org_id = %s ORDER BY created_at DESC LIMIT 50", (org_id,)).fetchall()
        campaigns = c.execute("SELECT * FROM personalization_campaigns WHERE org_id = %s ORDER BY created_at DESC LIMIT 30", (org_id,)).fetchall()
    return {"ok": True, "avatars": [dict(a) for a in avatars], "campaigns": [dict(x) for x in campaigns]}


@app.post("/avatars/train")
async def train_avatar(
    file: UploadFile = File(...),
    org_id: str = Form("org_personal"),
    name: str = Form("My Digital Twin"),
    role_label: str = Form("Presenter / Teacher"),
    language: str = Form("English"),
) -> dict[str, Any]:
    aid = f"avt_{uuid.uuid4().hex[:10]}"
    adir = DATA_DIR / aid
    adir.mkdir(parents=True, exist_ok=True)
    ext = Path(file.filename or "twin.mp4").suffix.lower() or ".mp4"
    src_path = adir / f"source{ext}"
    with src_path.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    portrait = adir / "portrait.png"
    voice_mp3 = adir / "voice_sample.mp3"
    if ext in {".jpg", ".jpeg", ".png", ".webp"}:
        shutil.copy2(src_path, portrait)
    else:
        subprocess.run(["ffmpeg", "-y", "-i", str(src_path), "-ss", "00:00:01", "-vframes", "1", str(portrait)], capture_output=True, timeout=30)
        subprocess.run(["ffmpeg", "-y", "-i", str(src_path), "-vn", "-ac", "1", "-ar", "24000", "-t", "30", str(voice_mp3)], capture_output=True, timeout=30)

    with _conn() as c:
        c.execute(
            """
            INSERT INTO personal_avatars (id, org_id, name, role_label, language, source_video_path, portrait_path, voice_sample_path, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'ready')
            """,
            (aid, org_id, name.strip() or "My Digital Twin", role_label, language, str(src_path), str(portrait) if portrait.exists() else "", str(voice_mp3) if voice_mp3.exists() else ""),
        )
        c.commit()
        row = c.execute("SELECT * FROM personal_avatars WHERE id = %s", (aid,)).fetchone()
    return {"ok": True, "avatar": dict(row)}


@app.get("/avatars/{avatar_id}/portrait")
def get_avatar_portrait(avatar_id: str) -> FileResponse:
    with _conn() as c:
        row = c.execute("SELECT portrait_path FROM personal_avatars WHERE id = %s", (avatar_id,)).fetchone()
    if not row or not row["portrait_path"] or not Path(row["portrait_path"]).exists():
        raise HTTPException(status_code=404, detail="Portrait not found")
    return FileResponse(row["portrait_path"])


class CsvCampaignBody(BaseModel):
    org_id: str = "org_personal"
    name: str = "Personalized Outreach Batch"
    avatar_id: str = ""
    script_template: str = "Hi {{name}}, welcome to {{company}}! We prepared a custom {{offer}} just for your team."
    csv_text: str = "name,company,offer\nAarav,Acme AI,Enterprise Demo\nSophia,Nova Labs,Annual Credit Pack"


@app.post("/campaigns/csv")
def create_csv_campaign(body: CsvCampaignBody) -> dict[str, Any]:
    cid = f"cmp_{uuid.uuid4().hex[:10]}"
    reader = csv.DictReader(io.StringIO(body.csv_text.strip()))
    rendered_rows: list[dict[str, Any]] = []
    for idx, r in enumerate(reader, start=1):
        clean_r = {str(k or "").strip().lower(): str(v or "").strip() for k, v in r.items()}
        rendered = body.script_template
        for k, v in clean_r.items():
            rendered = re.sub(r"\{\{\s*" + re.escape(k) + r"\s*\}\}", v, rendered, flags=re.IGNORECASE)
        rendered_rows.append({"row": idx, "vars": clean_r, "rendered_script": rendered, "status": "queued"})
        if idx >= 500:
            break
    if not rendered_rows:
        raise HTTPException(status_code=400, detail="CSV must include a header row and at least 1 data row.")

    with _conn() as c:
        c.execute(
            """
            INSERT INTO personalization_campaigns (id, org_id, name, avatar_id, script_template, total_rows, rows_preview, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, 'queued')
            """,
            (cid, body.org_id, body.name, body.avatar_id, body.script_template, len(rendered_rows), json.dumps(rendered_rows[:25])),
        )
        c.commit()
        row = c.execute("SELECT * FROM personalization_campaigns WHERE id = %s", (cid,)).fetchone()
    return {"ok": True, "campaign": dict(row)}
