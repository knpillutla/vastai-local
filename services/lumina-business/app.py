#!/usr/bin/env python3
"""Lumina Business — Daily Promo & Auto-Content Engine for SMBs & Enterprises (`lumina-business`, port 8794)."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import tomllib
import uuid
from pathlib import Path
from typing import Any

import edge_tts
import psycopg
from psycopg.rows import dict_row
import requests
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel

app = FastAPI(title="Lumina Business — Daily Promo & Auto-Content Engine", version="1.0.0")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
DATA_DIR = Path(os.environ.get("BUSINESS_DATA_DIR", "/data/vast-stories/_business"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
WEB_DIR = Path(__file__).resolve().parent / "web"

VOICES: dict[str, str] = {
    "English": "en-US-GuyNeural",
    "Telugu": "te-IN-MohanNeural",
    "Hindi": "hi-IN-MadhurNeural",
    "Tamil": "ta-IN-ValluvarNeural",
    "Spanish": "es-MX-JorgeNeural",
    "French": "fr-FR-HenriNeural",
    "German": "de-DE-ConradNeural",
    "Japanese": "ja-JP-KeitaNeural",
}


def _get_gemini_key() -> str:
    k = os.environ.get("GEMINI_API_KEY", "").strip()
    if k:
        return k
    cfg = Path("/app/config.toml")
    if cfg.exists():
        try:
            d = tomllib.loads(cfg.read_text(encoding="utf-8"))
            return str(d.get("llm", {}).get("gemini_api_key") or d.get("gemini", {}).get("api_key") or d.get("api", {}).get("gemini_api_key") or "").strip()
        except Exception:
            pass
    return ""


def _conn() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def _init_db() -> None:
    if not DATABASE_URL:
        return
    with _conn() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS business_autopilot_profiles (
                id TEXT PRIMARY KEY,
                business_name TEXT NOT NULL,
                industry TEXT NOT NULL DEFAULT 'Local Retail & Food',
                website_url TEXT NOT NULL DEFAULT '',
                brand_color TEXT NOT NULL DEFAULT '#6366f1',
                cadence TEXT NOT NULL DEFAULT 'Mon / Wed / Fri',
                channels JSONB NOT NULL DEFAULT '["Instagram Reels","YouTube Shorts","LinkedIn"]'::jsonb,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS business_videos (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL DEFAULT 'daily_promo',
                business_name TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL,
                language TEXT NOT NULL DEFAULT 'English',
                script_text TEXT NOT NULL DEFAULT '',
                extra_pack JSONB NOT NULL DEFAULT '{}'::jsonb,
                output_file TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS idempotency_keys (
                scope_key TEXT PRIMARY KEY,
                status_code INTEGER NOT NULL,
                response_body TEXT NOT NULL,
                content_type TEXT NOT NULL DEFAULT 'application/json',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        c.commit()


@app.on_event("startup")
def startup() -> None:
    _init_db()


@app.middleware("http")
async def idempotency_middleware(request: Request, call_next):
    idem_key = (request.headers.get("idempotency-key") or "").strip()
    if request.method in ("POST", "PUT") and idem_key and DATABASE_URL:
        scope = f"business:{request.method}:{request.url.path}:{idem_key}"
        try:
            with _conn() as c:
                hit = c.execute("SELECT status_code, response_body, content_type FROM idempotency_keys WHERE scope_key=%s", (scope,)).fetchone()
            if hit:
                return Response(content=hit["response_body"], status_code=hit["status_code"], media_type=hit["content_type"], headers={"X-Idempotent-Replay": "true"})
        except Exception:
            pass
        resp = await call_next(request)
        body = b""
        async for chunk in resp.body_iterator:
            body += chunk
        if 200 <= resp.status_code < 300:
            try:
                with _conn() as c:
                    c.execute(
                        "INSERT INTO idempotency_keys (scope_key, status_code, response_body, content_type) VALUES (%s,%s,%s,%s) ON CONFLICT (scope_key) DO NOTHING",
                        (scope, resp.status_code, body.decode("utf-8", errors="replace"), resp.headers.get("content-type", "application/json")),
                    )
                    c.commit()
            except Exception:
                pass
        return Response(content=body, status_code=resp.status_code, media_type=resp.headers.get("content-type", "application/json"), headers={"X-Idempotent-Replay": "false"})
    return await call_next(request)


async def _tts(text: str, language: str, out_mp3: Path) -> None:
    voice = VOICES.get(language, "en-US-GuyNeural")
    await edge_tts.Communicate(text=text, voice=voice).save(str(out_mp3))


def _fetch_url_excerpt(url: str) -> str:
    if not url.strip():
        return ""
    try:
        r = requests.get(url.strip(), headers={"User-Agent": "Mozilla/5.0 LuminaBusinessBot/1.0"}, timeout=6)
        if r.ok:
            html = r.text[:60000]
            t = re.search(r"<title[^>]*>([^<]+)</title>", html, re.I)
            d = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)', html, re.I)
            return " — ".join(x.strip() for x in [t.group(1) if t else "", d.group(1) if d else ""] if x)
    except Exception:
        pass
    return ""


def _generate_promo_script(biz: str, offer: str, url_ctx: str, language: str) -> str:
    key = _get_gemini_key()
    if key:
        prompt = (
            f"Write an energetic, high-converting 45-word social promo video voiceover in {language} for '{biz}'. "
            f"Offer/Topic: {offer}. Website context: {url_ctx}. "
            f"Open with a 3-second hook and end with a clear call to action. Return ONLY spoken text."
        )
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={key}"
            r = requests.post(url, json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=25)
            if r.ok:
                out = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                if out:
                    return out
        except Exception:
            pass
    return f"Stop scrolling! {biz} has something special for you today: {offer}. Visit us now and don't miss out!"


def _generate_ai_visual_gemini(prompt: str, out_path: Path) -> Path | None:
    key = _get_gemini_key()
    if not key:
        return None
    for model in ("gemini-3.1-flash-image", "gemini-2.5-flash-image", "gemini-3-pro-image"):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
            r = requests.post(
                url,
                json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseModalities": ["IMAGE"]}},
                timeout=60,
            )
            if r.ok:
                parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                for part in parts:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        out_path.write_bytes(base64.b64decode(inline["data"]))
                        return out_path
        except Exception:
            continue
    return None


def _render_promo_mp4(img_path: Path | None, audio_path: Path, out_mp4: Path, vertical: bool = True) -> None:
    w, h = (720, 1280) if vertical else (1280, 720)
    if img_path and img_path.exists():
        vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},zoompan=z='min(zoom+0.001,1.14)':d=300:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={w}x{h}:fps=25,eq=contrast=1.09:saturation=1.15"
        cmd = ["ffmpeg", "-y", "-loop", "1", "-i", str(img_path), "-i", str(audio_path), "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", str(out_mp4)]
    else:
        cmd = ["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=#0f172a:s={w}x{h}:r=25", "-i", str(audio_path), "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out_mp4)]
    subprocess.run(cmd, capture_output=True, timeout=180)


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-business", "features": ["daily_promo", "memo_3in1_pack", "weekly_autopilot"]}


@app.get("/", response_class=HTMLResponse)
def business_ui() -> HTMLResponse:
    return HTMLResponse((WEB_DIR / "index.html").read_text(encoding="utf-8"))


@app.get("/manifest.json")
def pwa_manifest() -> FileResponse:
    return FileResponse(str(WEB_DIR / "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
def pwa_sw() -> FileResponse:
    return FileResponse(str(WEB_DIR / "sw.js"), media_type="application/javascript")


@app.get("/api/business/overview")
def overview() -> dict[str, Any]:
    with _conn() as c:
        prof = c.execute("SELECT * FROM business_autopilot_profiles ORDER BY updated_at DESC LIMIT 1").fetchone()
        vids = c.execute("SELECT * FROM business_videos ORDER BY created_at DESC LIMIT 20").fetchall()
    return {"ok": True, "profile": dict(prof) if prof else None, "videos": [dict(v) for v in vids]}


class AutopilotBody(BaseModel):
    business_name: str
    industry: str = "Local Business / Retail"
    website_url: str = ""
    brand_color: str = "#6366f1"
    cadence: str = "Mon / Wed / Fri"
    channels: list[str] = ["Instagram Reels", "YouTube Shorts", "LinkedIn"]


@app.post("/api/business/autopilot")
def save_autopilot(body: AutopilotBody) -> dict[str, Any]:
    with _conn() as c:
        c.execute(
            """
            INSERT INTO business_autopilot_profiles (id, business_name, industry, website_url, brand_color, cadence, channels, updated_at)
            VALUES ('default_biz', %s, %s, %s, %s, %s, %s::jsonb, NOW())
            ON CONFLICT (id) DO UPDATE SET
                business_name=EXCLUDED.business_name, industry=EXCLUDED.industry, website_url=EXCLUDED.website_url,
                brand_color=EXCLUDED.brand_color, cadence=EXCLUDED.cadence, channels=EXCLUDED.channels, updated_at=NOW()
            """,
            (body.business_name, body.industry, body.website_url, body.brand_color, body.cadence, json.dumps(body.channels)),
        )
        c.commit()
    return {"ok": True, "profile": body.model_dump()}


@app.post("/api/business/daily-promo")
async def daily_promo(
    business_name: str = Form("Acme Cafe"),
    offer_text: str = Form("20% Off All Weekend Specials — Freshly Made Daily!"),
    website_url: str = Form(""),
    language: str = Form("English"),
    photo: UploadFile | None = File(None),
) -> dict[str, Any]:
    vid_id = f"biz_{uuid.uuid4().hex[:10]}"
    vdir = DATA_DIR / vid_id
    vdir.mkdir(parents=True, exist_ok=True)
    img_p: Path | None = None
    if photo and photo.filename:
        img_p = vdir / f"promo{Path(photo.filename).suffix.lower() or '.jpg'}"
        img_p.write_bytes(await photo.read())
    else:
        img_p = _generate_ai_visual_gemini(
            f"Ultra-photorealistic commercial advertising hero shot for '{business_name}': {offer_text}. "
            f"Warm sunlit studio photography, rich depth of field bokeh, appetizing luxury commercial aesthetic, vertical 9:16 composition, zero text or watermarks.",
            vdir / "promo_art.png",
        )

    url_ctx = _fetch_url_excerpt(website_url)
    script = _generate_promo_script(business_name, offer_text, url_ctx, language)
    aud = vdir / "voice.mp3"
    await _tts(script, language, aud)
    out_mp4 = vdir / "daily_promo_9x16.mp4"
    _render_promo_mp4(img_p, aud, out_mp4, vertical=True)

    title = f"📣 {business_name} — Daily Promo"
    with _conn() as c:
        c.execute("INSERT INTO business_videos (id, kind, business_name, title, language, script_text, output_file) VALUES (%s,'daily_promo',%s,%s,%s,%s,%s)", (vid_id, business_name, title, language, script, out_mp4.name))
        c.commit()
    return {"ok": True, "id": vid_id, "title": title, "script_text": script, "video_url": f"/api/business/media/{vid_id}/{out_mp4.name}"}


@app.post("/api/business/memo-to-video")
async def memo_to_video(
    business_name: str = Form("Acme Corp"),
    memo_text: str = Form(""),
    source_url: str = Form(""),
    language: str = Form("English"),
    photo: UploadFile | None = File(None),
) -> dict[str, Any]:
    vid_id = f"biz_{uuid.uuid4().hex[:10]}"
    vdir = DATA_DIR / vid_id
    vdir.mkdir(parents=True, exist_ok=True)
    img_p: Path | None = None
    if photo and photo.filename:
        img_p = vdir / f"slide{Path(photo.filename).suffix.lower() or '.jpg'}"
        img_p.write_bytes(await photo.read())
    else:
        img_p = _generate_ai_visual_gemini(
            f"Sleek modern corporate executive briefing visual for '{business_name}': sunlit glass tech office, clean minimal presentation aesthetic, warm cinema lighting, zero text or watermarks.",
            vdir / "memo_art.png",
        )

    combined = "\n".join(x for x in [memo_text.strip(), _fetch_url_excerpt(source_url)] if x) or f"Weekly update from {business_name}."
    pack = {
        "external_promo": f"Exciting news from {business_name}! {combined[:160]} — try it today.",
        "internal_briefing": f"Team update for {business_name}: {combined[:240]} Let's crush this week!",
        "customer_faq": f"Quick answer from {business_name}: {combined[:200]}",
    }
    aud = vdir / "briefing.mp3"
    await _tts(pack["internal_briefing"], language, aud)
    out_mp4 = vdir / "team_briefing_16x9.mp4"
    _render_promo_mp4(img_p, aud, out_mp4, vertical=False)

    title = f"📄 {business_name} — 3-in-1 Briefing Pack"
    with _conn() as c:
        c.execute("INSERT INTO business_videos (id, kind, business_name, title, language, script_text, extra_pack, output_file) VALUES (%s,'memo_pack',%s,%s,%s,%s,%s::jsonb,%s)", (vid_id, business_name, title, language, pack["internal_briefing"], json.dumps(pack), out_mp4.name))
        c.commit()
    return {"ok": True, "id": vid_id, "title": title, "pack": pack, "video_url": f"/api/business/media/{vid_id}/{out_mp4.name}"}


@app.get("/api/business/media/{vid_id}/{filename}")
def get_media(vid_id: str, filename: str) -> FileResponse:
    safe_v = re.sub(r"[^a-zA-Z0-9_-]+", "", vid_id)
    safe_f = Path(filename).name
    target = (DATA_DIR / safe_v / safe_f).resolve()
    if not target.exists():
        raise HTTPException(status_code=404, detail="Media not found")
    return FileResponse(str(target), filename=safe_f)
