#!/usr/bin/env python3
"""Lumina Studio — Brand Kit, Voice Cloning & SFX Library Microservice (`lumina-brand-voice`, port 8773).

Owns:
  - Org Brand Kits (logo watermark, position, intro/outro bumpers, colors, font)
  - Voice Cloning Registry (30s speaker reference audio per character/org)
  - Curated & Custom Sound Effects (SFX) Library for Timeline Studio
"""

from __future__ import annotations

import os
import re
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

app = FastAPI(title="Lumina Brand Kit, Voice Cloning & SFX Service", version="1.0.0")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
MEDIA_ROOT = Path(os.environ.get("BRAND_MEDIA_DIR", "/data/vast-stories/_brand_voice"))

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS org_brand_kits (
    org_id TEXT PRIMARY KEY,
    brand_name TEXT NOT NULL DEFAULT 'Lumina Studio',
    primary_color TEXT NOT NULL DEFAULT '#6366f1',
    accent_color TEXT NOT NULL DEFAULT '#10b981',
    font_family TEXT NOT NULL DEFAULT 'Inter',
    watermark_position TEXT NOT NULL DEFAULT 'top-right',
    watermark_opacity DOUBLE PRECISION NOT NULL DEFAULT 0.85,
    logo_filename TEXT NOT NULL DEFAULT '',
    intro_filename TEXT NOT NULL DEFAULT '',
    outro_filename TEXT NOT NULL DEFAULT '',
    auto_apply_export BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS cloned_voices (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL DEFAULT 'org_personal',
    user_email TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'English',
    gender TEXT NOT NULL DEFAULT 'neutral',
    character_tag TEXT NOT NULL DEFAULT '',
    sample_filename TEXT NOT NULL,
    duration_sec DOUBLE PRECISION NOT NULL DEFAULT 30.0,
    status TEXT NOT NULL DEFAULT 'ready',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS sfx_library (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL DEFAULT 'global',
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'cinematic',
    tags TEXT NOT NULL DEFAULT '',
    filename TEXT NOT NULL DEFAULT '',
    duration_sec DOUBLE PRECISION NOT NULL DEFAULT 2.0,
    is_builtin BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

_BUILTIN_SFX = [
    ("sfx_crowd_roar", "Arena Crowd Roar & Cheers", "concert", "crowd,cheering,concert,stadium", 4.0),
    ("sfx_whoosh_cut", "Cinematic Transition Whoosh", "transition", "whoosh,swoosh,cut,reel", 1.2),
    ("sfx_kitchen_sizzle", "Kitchen Pan Sizzle & Utensils", "foley", "kitchen,cooking,sizzle,home", 3.5),
    ("sfx_bass_drop", "Sub-Bass Impact Drop", "cinematic", "bass,boom,dramatic,reveal", 2.0),
    ("sfx_camera_shutter", "Camera Shutter & Pop", "ui", "shutter,pop,snap,reel", 0.6),
    ("sfx_rain_ambient", "Soft Rain & Window Ambience", "nature", "rain,weather,cozy,ambient", 6.0),
    ("sfx_applause_warm", "Warm Studio Applause", "concert", "applause,clap,live", 3.5),
    ("sfx_laugh_track", "Light Comedic Sting", "comedy", "laugh,comedy,skit,punchline", 1.8),
]


@contextmanager
def _conn():
    with psycopg.connect(DATABASE_URL, row_factory=dict_row, autocommit=True) as c:
        yield c


def _init_db() -> bool:
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    if not DATABASE_URL:
        return False
    try:
        with _conn() as c:
            c.execute(_SCHEMA_SQL)
            for sid, name, cat, tags, dur in _BUILTIN_SFX:
                c.execute(
                    """
                    INSERT INTO sfx_library (id, org_id, name, category, tags, filename, duration_sec, is_builtin)
                    VALUES (%s, 'global', %s, %s, %s, '', %s, TRUE)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (sid, name, cat, tags, dur),
                )
        return True
    except Exception:
        return False


class BrandKitReq(BaseModel):
    org_id: str = "org_personal"
    brand_name: str = "Lumina Studio"
    primary_color: str = "#6366f1"
    accent_color: str = "#10b981"
    font_family: str = "Inter"
    watermark_position: str = "top-right"
    watermark_opacity: float = 0.85
    auto_apply_export: bool = False


@app.on_event("startup")
def _on_startup() -> None:
    _init_db()


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-brand-voice", "media_root": str(MEDIA_ROOT)}


@app.get("/brand-kit")
def get_brand_kit(org_id: str = "org_personal") -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        c.execute("INSERT INTO org_brand_kits (org_id) VALUES (%s) ON CONFLICT (org_id) DO NOTHING", (oid,))
        row = c.execute("SELECT * FROM org_brand_kits WHERE org_id = %s", (oid,)).fetchone()
    out = dict(row) if row else {"org_id": oid}
    if out.get("logo_filename"):
        out["logo_url"] = f"/api/brand/file/{out['logo_filename']}"
    return {"ok": True, "brand_kit": out}


@app.put("/brand-kit")
def update_brand_kit(req: BrandKitReq) -> dict[str, Any]:
    oid = str(req.org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        c.execute(
            """
            INSERT INTO org_brand_kits (org_id, brand_name, primary_color, accent_color, font_family, watermark_position, watermark_opacity, auto_apply_export, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (org_id) DO UPDATE SET
                brand_name = EXCLUDED.brand_name,
                primary_color = EXCLUDED.primary_color,
                accent_color = EXCLUDED.accent_color,
                font_family = EXCLUDED.font_family,
                watermark_position = EXCLUDED.watermark_position,
                watermark_opacity = EXCLUDED.watermark_opacity,
                auto_apply_export = EXCLUDED.auto_apply_export,
                updated_at = NOW()
            """,
            (oid, req.brand_name, req.primary_color, req.accent_color, req.font_family, req.watermark_position, req.watermark_opacity, req.auto_apply_export),
        )
    return get_brand_kit(oid)


@app.post("/brand-kit/logo")
async def upload_brand_logo(org_id: str = Form("org_personal"), file: UploadFile = File(...)) -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    ext = Path(file.filename or "logo.png").suffix.lower() or ".png"
    safe = f"logo_{re.sub(r'[^a-z0-9_-]', '_', oid)}_{int(time.time())}{ext}"
    dest = MEDIA_ROOT / safe
    dest.write_bytes(await file.read())
    with _conn() as c:
        c.execute("INSERT INTO org_brand_kits (org_id, logo_filename) VALUES (%s, %s) ON CONFLICT (org_id) DO UPDATE SET logo_filename = EXCLUDED.logo_filename, updated_at = NOW()", (oid, safe))
    return get_brand_kit(oid)


@app.get("/voices")
def list_voices(org_id: str = "org_personal") -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        rows = c.execute("SELECT * FROM cloned_voices WHERE org_id = %s ORDER BY created_at DESC", (oid,)).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["sample_url"] = f"/api/brand/file/{d['sample_filename']}"
        items.append(d)
    return {"ok": True, "voices": items}


@app.post("/voices")
async def upload_voice_clone(
    org_id: str = Form("org_personal"),
    user_email: str = Form(""),
    name: str = Form(...),
    language: str = Form("English"),
    gender: str = Form("neutral"),
    character_tag: str = Form(""),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    vid = f"voice_{int(time.time() * 1000)}"
    ext = Path(file.filename or "sample.wav").suffix.lower() or ".wav"
    safe = f"{vid}_{re.sub(r'[^a-zA-Z0-9_-]', '_', name)[:30]}{ext}"
    (MEDIA_ROOT / safe).write_bytes(await file.read())
    with _conn() as c:
        c.execute(
            """
            INSERT INTO cloned_voices (id, org_id, user_email, name, language, gender, character_tag, sample_filename)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (vid, oid, user_email, name.strip(), language.strip(), gender.strip(), character_tag.strip(), safe),
        )
    return list_voices(oid)


@app.delete("/voices/{voice_id}")
def delete_voice(voice_id: str) -> dict[str, Any]:
    _init_db()
    with _conn() as c:
        c.execute("DELETE FROM cloned_voices WHERE id = %s", (voice_id,))
    return {"ok": True}


@app.get("/sfx")
def list_sfx(org_id: str = "org_personal") -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        rows = c.execute("SELECT * FROM sfx_library WHERE org_id IN ('global', %s) ORDER BY is_builtin DESC, created_at DESC", (oid,)).fetchall()
    return {"ok": True, "sfx": [dict(r) for r in rows]}


@app.get("/file/{filename}")
def serve_brand_file(filename: str):
    p = (MEDIA_ROOT / Path(filename).name).resolve()
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail="Asset not found")
    return FileResponse(str(p))


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8773"))
    uvicorn.run(app, host="0.0.0.0", port=port)
