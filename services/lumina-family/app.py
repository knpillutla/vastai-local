#!/usr/bin/env python3
"""Lumina Family — Everyday Living Memories, Bedtime Stories, Old Photo Restoration & Video Greeting Cards (`lumina-family`, port 8793)."""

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

app = FastAPI(title="Lumina Family — Living Memories & Everyday AI", version="1.0.0")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
DATA_DIR = Path(os.environ.get("FAMILY_DATA_DIR", "/data/vast-stories/_family"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
WEB_DIR = Path(__file__).resolve().parent / "web"

VOICES: dict[str, str] = {
    "English": "en-US-AriaNeural",
    "Telugu": "te-IN-ShrutiNeural",
    "Hindi": "hi-IN-SwaraNeural",
    "Tamil": "ta-IN-PallaviNeural",
    "Kannada": "kn-IN-SapnaNeural",
    "Malayalam": "ml-IN-SobhanaNeural",
    "Spanish": "es-ES-ElviraNeural",
    "French": "fr-FR-DeniseNeural",
    "German": "de-DE-KatjaNeural",
    "Japanese": "ja-JP-NanamiNeural",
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
            CREATE TABLE IF NOT EXISTS family_memories (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                language TEXT NOT NULL DEFAULT 'English',
                story_text TEXT NOT NULL DEFAULT '',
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
        scope = f"family:{request.method}:{request.url.path}:{idem_key}"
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
    voice = VOICES.get(language, "en-US-AriaNeural")
    comm = edge_tts.Communicate(text=text, voice=voice)
    await comm.save(str(out_mp3))


def _write_story_gemini(child_name: str, theme: str, language: str) -> str:
    key = _get_gemini_key()
    if key:
        prompt = (
            f"Write a magical, soothing, heartwarming 90-word children's bedtime story in {language} "
            f"starring {child_name or 'a curious little dreamer'}. Theme/Moral: {theme}. "
            f"Return ONLY the spoken story text with no markdown or titles."
        )
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={key}"
            r = requests.post(url, json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=30)
            if r.ok:
                txt = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                if txt:
                    return txt
        except Exception:
            pass
    return f"Once upon a starry night, {child_name or 'little dreamer'} embarked on a gentle adventure about {theme}. With kindness and courage, every star in the sky smiled brightly. Goodnight, sweet dreams."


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


def _render_ken_burns_video(img_path: Path | None, audio_path: Path | None, out_mp4: Path, duration_sec: float = 10.0, warm_grade: bool = True) -> None:
    grade = ",eq=contrast=1.08:brightness=0.02:saturation=1.18,colorbalance=rs=0.05:gs=0.02:bs=-0.04" if warm_grade else ""
    vf = f"scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,zoompan=z='min(zoom+0.0008,1.12)':d={int(duration_sec*25)}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1280x720:fps=25{grade}"
    if img_path and img_path.exists():
        if audio_path and audio_path.exists():
            cmd = ["ffmpeg", "-y", "-loop", "1", "-i", str(img_path), "-i", str(audio_path), "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", str(out_mp4)]
        else:
            cmd = ["ffmpeg", "-y", "-loop", "1", "-i", str(img_path), "-vf", vf, "-t", str(duration_sec), "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(out_mp4)]
    else:
        # Warm starry gradient fallback when no photo uploaded
        if audio_path and audio_path.exists():
            cmd = ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=#1e1b4b:s=1280x720:r=25", "-i", str(audio_path), "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out_mp4)]
        else:
            cmd = ["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=#1e1b4b:s=1280x720:r=25:d={duration_sec}", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(out_mp4)]
    subprocess.run(cmd, capture_output=True, timeout=180)


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-family", "features": ["bedtime_story", "living_photo", "memory_movie", "greeting_card"]}


@app.get("/", response_class=HTMLResponse)
def family_app() -> HTMLResponse:
    return HTMLResponse((WEB_DIR / "index.html").read_text(encoding="utf-8"))


@app.get("/manifest.json")
def pwa_manifest() -> FileResponse:
    return FileResponse(str(WEB_DIR / "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
def pwa_sw() -> FileResponse:
    return FileResponse(str(WEB_DIR / "sw.js"), media_type="application/javascript")


@app.get("/api/family/memories")
def list_memories(limit: int = 24) -> dict[str, Any]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM family_memories ORDER BY created_at DESC LIMIT %s", (limit,)).fetchall()
    return {"ok": True, "memories": [dict(r) for r in rows]}


@app.post("/api/family/bedtime-story")
async def create_bedtime_story(
    child_name: str = Form("Maya"),
    theme: str = Form("A magical journey to the moon learning kindness"),
    language: str = Form("English"),
    photo: UploadFile | None = File(None),
) -> dict[str, Any]:
    mid = f"fam_{uuid.uuid4().hex[:10]}"
    mdir = DATA_DIR / mid
    mdir.mkdir(parents=True, exist_ok=True)
    img_p: Path | None = None
    if photo and photo.filename:
        img_p = mdir / f"child{Path(photo.filename).suffix.lower() or '.jpg'}"
        img_p.write_bytes(await photo.read())
    else:
        img_p = _generate_ai_visual_gemini(
            f"Heartwarming Pixar 3D animated children's storybook scene starring a joyful young child named {child_name}: {theme}. "
            f"Warm magical starry night glow, cozy dreamlike atmosphere, vibrant 8K cinema lighting, zero text or watermarks.",
            mdir / "story_art.png",
        )

    story = _write_story_gemini(child_name, theme, language)
    nar_mp3 = mdir / "narration.mp3"
    await _tts(story, language, nar_mp3)
    out_mp4 = mdir / "bedtime_story.mp4"
    _render_ken_burns_video(img_p, nar_mp3, out_mp4, duration_sec=18.0, warm_grade=True)

    title = f"🌙 {child_name}'s Bedtime Story"
    with _conn() as c:
        c.execute("INSERT INTO family_memories (id, kind, title, language, story_text, output_file) VALUES (%s,'bedtime_story',%s,%s,%s,%s)", (mid, title, language, story, out_mp4.name))
        c.commit()
    return {"ok": True, "id": mid, "title": title, "story_text": story, "video_url": f"/api/family/media/{mid}/{out_mp4.name}"}


@app.post("/api/family/living-photo")
async def create_living_photo(
    title: str = Form("Grandparents Living Memory"),
    photo: UploadFile = File(...),
    voice_memo: UploadFile | None = File(None),
) -> dict[str, Any]:
    mid = f"fam_{uuid.uuid4().hex[:10]}"
    mdir = DATA_DIR / mid
    mdir.mkdir(parents=True, exist_ok=True)
    img_p = mdir / f"old_photo{Path(photo.filename or 'photo.jpg').suffix.lower() or '.jpg'}"
    img_p.write_bytes(await photo.read())
    aud_p: Path | None = None
    if voice_memo and voice_memo.filename:
        aud_p = mdir / f"voice{Path(voice_memo.filename).suffix.lower() or '.mp3'}"
        aud_p.write_bytes(await voice_memo.read())

    out_mp4 = mdir / "living_memory.mp4"
    _render_ken_burns_video(img_p, aud_p, out_mp4, duration_sec=8.0, warm_grade=True)

    with _conn() as c:
        c.execute("INSERT INTO family_memories (id, kind, title, language, story_text, output_file) VALUES (%s,'living_photo',%s,'English','Restored & animated family heirloom photo',%s)", (mid, f"👴 {title}", out_mp4.name))
        c.commit()
    return {"ok": True, "id": mid, "title": f"👴 {title}", "video_url": f"/api/family/media/{mid}/{out_mp4.name}"}


@app.post("/api/family/greeting-card")
async def create_greeting_card(
    occasion: str = Form("Happy Birthday"),
    recipient: str = Form("Mom"),
    message: str = Form("Wishing you a joyful, healthy, and unforgettable year ahead!"),
    language: str = Form("English"),
    photo: UploadFile | None = File(None),
) -> dict[str, Any]:
    mid = f"fam_{uuid.uuid4().hex[:10]}"
    mdir = DATA_DIR / mid
    mdir.mkdir(parents=True, exist_ok=True)
    img_p: Path | None = None
    if photo and photo.filename:
        img_p = mdir / f"card{Path(photo.filename).suffix.lower() or '.jpg'}"
        img_p.write_bytes(await photo.read())
    else:
        img_p = _generate_ai_visual_gemini(
            f"Festive cinematic greeting card visual for {occasion} for {recipient}: warm golden bokeh lights, celebratory flowers and sparkles, joyful uplifting mood, zero text or watermarks.",
            mdir / "card_art.png",
        )

    spoken = f"{occasion}, {recipient}! {message}"
    aud_mp3 = mdir / "wish.mp3"
    await _tts(spoken, language, aud_mp3)
    out_mp4 = mdir / "greeting_card.mp4"
    _render_ken_burns_video(img_p, aud_mp3, out_mp4, duration_sec=10.0, warm_grade=True)

    title = f"🎂 {occasion}, {recipient}!"
    with _conn() as c:
        c.execute("INSERT INTO family_memories (id, kind, title, language, story_text, output_file) VALUES (%s,'greeting_card',%s,%s,%s,%s)", (mid, title, language, spoken, out_mp4.name))
        c.commit()
    return {"ok": True, "id": mid, "title": title, "video_url": f"/api/family/media/{mid}/{out_mp4.name}"}


@app.post("/api/family/memory-movie")
async def create_memory_movie(
    title: str = Form("Our Family Weekend"),
    photos: list[UploadFile] = File(...),
    bgm: UploadFile | None = File(None),
) -> dict[str, Any]:
    mid = f"fam_{uuid.uuid4().hex[:10]}"
    mdir = DATA_DIR / mid
    mdir.mkdir(parents=True, exist_ok=True)
    clips: list[Path] = []
    for idx, ph in enumerate(photos[:10], start=1):
        p = mdir / f"ph_{idx:02d}{Path(ph.filename or 'p.jpg').suffix.lower() or '.jpg'}"
        p.write_bytes(await ph.read())
        c_mp4 = mdir / f"clip_{idx:02d}.mp4"
        _render_ken_burns_video(p, None, c_mp4, duration_sec=3.5, warm_grade=True)
        if c_mp4.exists():
            clips.append(c_mp4)
    if not clips:
        raise HTTPException(status_code=400, detail="Please upload at least 1 photo.")

    concat_txt = mdir / "list.txt"
    concat_txt.write_text("\n".join(f"file '{c.as_posix()}'" for c in clips), encoding="utf-8")
    raw_mp4 = mdir / "movie_raw.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(raw_mp4)], capture_output=True, timeout=120)
    out_mp4 = mdir / "family_movie.mp4"
    if bgm and bgm.filename:
        b_p = mdir / f"bgm{Path(bgm.filename).suffix.lower() or '.mp3'}"
        b_p.write_bytes(await bgm.read())
        subprocess.run(["ffmpeg", "-y", "-i", str(raw_mp4), "-i", str(b_p), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-shortest", str(out_mp4)], capture_output=True, timeout=120)
    else:
        raw_mp4.replace(out_mp4)

    with _conn() as c:
        c.execute("INSERT INTO family_memories (id, kind, title, language, story_text, output_file) VALUES (%s,'memory_movie',%s,'English',%s,%s)", (mid, f"🎉 {title}", f"{len(clips)} family moments woven together", out_mp4.name))
        c.commit()
    return {"ok": True, "id": mid, "title": f"🎉 {title}", "video_url": f"/api/family/media/{mid}/{out_mp4.name}"}


@app.get("/api/family/media/{memory_id}/{filename}")
def get_media(memory_id: str, filename: str) -> FileResponse:
    safe_m = re.sub(r"[^a-zA-Z0-9_-]+", "", memory_id)
    safe_f = Path(filename).name
    target = (DATA_DIR / safe_m / safe_f).resolve()
    if not target.exists():
        raise HTTPException(status_code=404, detail="Media not found")
    return FileResponse(str(target), filename=safe_f)
