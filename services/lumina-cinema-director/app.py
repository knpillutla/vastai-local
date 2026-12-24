#!/usr/bin/env python3
"""Lumina Cinema Director — Pro Filmmaker & Influencer Suite (`lumina-cinema-director`, port 8792).

Features:
  - Screenplay/Script -> Shot List Breakdown (1A, 1B, 2A with Lens, Camera Move, Lighting, Blocking)
  - Art Department Lookbook Vault (Locked Characters, Backgrounds/Sets, Costumes, Props)
  - Shot Composition & Multi-Take Auditioning (Take 1/2/3 + Star Winning Take)
  - Real NLE Export: Final Cut Pro / DaVinci Resolve / Premiere Pro `.fcpxml` & CMX 3600 `.edl`
"""

from __future__ import annotations

import base64
import json
import os
import re
import tomllib
import uuid
import xml.sax.saxutils as saxutils
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
import requests
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

app = FastAPI(title="Lumina Cinema Director (Pro Filmmaker Suite)", version="1.0.0")


@app.middleware("http")
async def idempotency_middleware(request: Request, call_next):
    idem_key = (request.headers.get("idempotency-key") or "").strip()
    if request.method in ("POST", "PUT") and idem_key and DATABASE_URL:
        scope = f"cinema:{request.method}:{request.url.path}:{idem_key}"
        try:
            with _conn() as c:
                c.execute("CREATE TABLE IF NOT EXISTS idempotency_keys (scope_key TEXT PRIMARY KEY, status_code INTEGER NOT NULL, response_body TEXT NOT NULL, content_type TEXT NOT NULL DEFAULT 'application/json', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW());")
                hit = c.execute("SELECT status_code, response_body, content_type FROM idempotency_keys WHERE scope_key=%s", (scope,)).fetchone()
                c.commit()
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

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
DATA_DIR = Path(os.environ.get("CINEMA_DATA_DIR", "/data/vast-stories/_cinema_director"))
DATA_DIR.mkdir(parents=True, exist_ok=True)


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
            CREATE TABLE IF NOT EXISTS cinema_projects (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL DEFAULT 'org_personal',
                title TEXT NOT NULL,
                genre TEXT NOT NULL DEFAULT 'Sci-Fi Drama',
                logline TEXT NOT NULL DEFAULT '',
                aspect_ratio TEXT NOT NULL DEFAULT '2.39:1 Anamorphic',
                film_lut TEXT NOT NULL DEFAULT 'Kodak 2383 Cinema',
                script_text TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS cinema_art_assets (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES cinema_projects(id) ON DELETE CASCADE,
                kind TEXT NOT NULL DEFAULT 'background',
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                image_file TEXT NOT NULL DEFAULT '',
                locked BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS cinema_shots (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES cinema_projects(id) ON DELETE CASCADE,
                scene_num INTEGER NOT NULL DEFAULT 1,
                shot_code TEXT NOT NULL DEFAULT '1A',
                title TEXT NOT NULL DEFAULT '',
                lens TEXT NOT NULL DEFAULT '35mm Anamorphic',
                camera_move TEXT NOT NULL DEFAULT 'Slow Dolly In',
                lighting TEXT NOT NULL DEFAULT 'Golden Hour Practical',
                background_asset_id TEXT NOT NULL DEFAULT '',
                character_names TEXT NOT NULL DEFAULT '',
                duration_sec DOUBLE PRECISION NOT NULL DEFAULT 4.5,
                dialogue TEXT NOT NULL DEFAULT '',
                visual_prompt TEXT NOT NULL DEFAULT '',
                takes JSONB NOT NULL DEFAULT '[]'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        c.commit()


@app.on_event("startup")
def startup() -> None:
    _init_db()


def _generate_image_gemini(prompt: str, out_path: Path) -> bool:
    key = _get_gemini_key()
    if not key:
        return False
    for model in ("gemini-3.1-flash-image", "gemini-2.5-flash-image", "gemini-3-pro-image"):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
            r = requests.post(
                url,
                json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]}},
                timeout=60,
            )
            if r.ok:
                parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                for part in parts:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        out_path.write_bytes(base64.b64decode(inline["data"]))
                        return True
        except Exception:
            continue
    return False


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-cinema-director", "exports": ["fcpxml", "edl"]}


@app.get("/projects")
def list_projects(org_id: str = "org_personal") -> dict[str, Any]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM cinema_projects WHERE org_id=%s ORDER BY created_at DESC LIMIT 30", (org_id,)).fetchall()
    return {"ok": True, "projects": [dict(r) for r in rows]}


class CreateProjectBody(BaseModel):
    org_id: str = "org_personal"
    title: str = "Untitled Feature Film"
    genre: str = "Sci-Fi Thriller"
    logline: str = ""
    aspect_ratio: str = "2.39:1 Anamorphic"
    film_lut: str = "Kodak 2383 Cinema"
    script_text: str = ""


@app.post("/projects")
def create_project(body: CreateProjectBody) -> dict[str, Any]:
    pid = f"cin_{uuid.uuid4().hex[:8]}"
    with _conn() as c:
        c.execute(
            "INSERT INTO cinema_projects (id, org_id, title, genre, logline, aspect_ratio, film_lut, script_text) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (pid, body.org_id, body.title, body.genre, body.logline, body.aspect_ratio, body.film_lut, body.script_text),
        )
        c.commit()
        row = c.execute("SELECT * FROM cinema_projects WHERE id=%s", (pid,)).fetchone()
    return {"ok": True, "project": dict(row)}


@app.get("/projects/{project_id}")
def get_project(project_id: str) -> dict[str, Any]:
    with _conn() as c:
        proj = c.execute("SELECT * FROM cinema_projects WHERE id=%s", (project_id,)).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        art = c.execute("SELECT * FROM cinema_art_assets WHERE project_id=%s ORDER BY created_at DESC", (project_id,)).fetchall()
        shots = c.execute("SELECT * FROM cinema_shots WHERE project_id=%s ORDER BY scene_num ASC, shot_code ASC", (project_id,)).fetchall()
    return {"ok": True, "project": dict(proj), "art_assets": [dict(a) for a in art], "shots": [dict(s) for s in shots]}


class BreakdownBody(BaseModel):
    script_text: str
    shot_count: int = 6


@app.post("/projects/{project_id}/breakdown")
def breakdown_script(project_id: str, body: BreakdownBody) -> dict[str, Any]:
    with _conn() as c:
        proj = c.execute("SELECT * FROM cinema_projects WHERE id=%s", (project_id,)).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        c.execute("UPDATE cinema_projects SET script_text=%s WHERE id=%s", (body.script_text, project_id))
        c.commit()

    key = _get_gemini_key()
    n = max(3, min(16, int(body.shot_count or 6)))
    shots_data: list[dict[str, Any]] = []
    if key:
        prompt = (
            f"You are an Academy Award-winning Director & Cinematographer. "
            f"Film: '{proj['title']}' ({proj['genre']}, {proj['aspect_ratio']}, LUT: {proj['film_lut']}). "
            f"Break this screenplay/treatment into exactly {n} precise film shots (e.g. 1A, 1B, 1C, 2A...):\n\n{body.script_text}\n\n"
            f"Return STRICT JSON array of {n} objects, each with: "
            f"scene_num (int), shot_code (string like '1A'), title (string), lens (e.g. '24mm Wide', '35mm Anamorphic', '50mm Prime', '85mm Portrait'), "
            f"camera_move (e.g. 'Slow Dolly In', 'Steadicam Track', 'Locked-Off Tripod', 'Crane Reveal'), lighting (string), "
            f"character_names (comma-separated string), duration_sec (number 3.0..5.5), dialogue (string), "
            f"visual_prompt (rich cinematographic shot composition prompt with foreground, subject, background, zero text/watermarks)."
        )
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={key}"
            r = requests.post(url, json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.35}}, timeout=60)
            if r.ok:
                parsed = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                if isinstance(parsed, list):
                    shots_data = parsed
        except Exception:
            pass

    if not shots_data:
        lenses = ["24mm Wide", "35mm Anamorphic", "50mm Prime", "85mm Portrait"]
        moves = ["Slow Dolly In", "Steadicam Follow", "Locked-Off Tripod", "Gentle Crane Reveal"]
        for i in range(n):
            shots_data.append({
                "scene_num": (i // 3) + 1,
                "shot_code": f"{(i // 3) + 1}{chr(65 + (i % 3))}",
                "title": f"Shot {i + 1}",
                "lens": lenses[i % len(lenses)],
                "camera_move": moves[i % len(moves)],
                "lighting": "Cinematic motivated practical lighting",
                "character_names": "Lead Protagonist",
                "duration_sec": 4.5,
                "dialogue": "",
                "visual_prompt": f"{proj['title']} ({proj['genre']}): {body.script_text[:140]} — shot {i + 1}, {lenses[i % len(lenses)]}, {proj['film_lut']}, no text",
            })

    with _conn() as c:
        c.execute("DELETE FROM cinema_shots WHERE project_id=%s", (project_id,))
        for s in shots_data:
            sid = f"sh_{uuid.uuid4().hex[:8]}"
            c.execute(
                """
                INSERT INTO cinema_shots (id, project_id, scene_num, shot_code, title, lens, camera_move, lighting, character_names, duration_sec, dialogue, visual_prompt)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    sid, project_id, int(s.get("scene_num") or 1), str(s.get("shot_code") or "1A"),
                    str(s.get("title") or "Shot"), str(s.get("lens") or "35mm Anamorphic"),
                    str(s.get("camera_move") or "Slow Dolly In"), str(s.get("lighting") or "Natural Cinema"),
                    str(s.get("character_names") or ""), float(s.get("duration_sec") or 4.5),
                    str(s.get("dialogue") or ""), str(s.get("visual_prompt") or ""),
                ),
            )
        c.commit()
    return get_project(project_id)


@app.post("/projects/{project_id}/art")
async def add_art_asset(
    project_id: str,
    kind: str = Form("background"),
    name: str = Form("Main Set Plate"),
    description: str = Form(""),
    generate_ai: bool = Form(True),
    file: UploadFile | None = File(None),
) -> dict[str, Any]:
    aid = f"art_{uuid.uuid4().hex[:8]}"
    pdir = DATA_DIR / project_id
    pdir.mkdir(parents=True, exist_ok=True)
    img_file = ""
    if file and file.filename:
        ext = Path(file.filename).suffix.lower() or ".png"
        img_file = f"{aid}{ext}"
        (pdir / img_file).write_bytes(await file.read())
    elif generate_ai and description.strip():
        img_file = f"{aid}.png"
        ok = _generate_image_gemini(f"Film Art Department concept plate ({kind}): {name}. {description}. Photorealistic cinema production design, no text or watermarks.", pdir / img_file)
        if not ok:
            img_file = ""
    with _conn() as c:
        c.execute(
            "INSERT INTO cinema_art_assets (id, project_id, kind, name, description, image_file, locked) VALUES (%s,%s,%s,%s,%s,%s,TRUE)",
            (aid, project_id, kind, name, description, img_file),
        )
        c.commit()
    return get_project(project_id)


@app.post("/projects/{project_id}/shots/{shot_id}/take")
def generate_shot_take(project_id: str, shot_id: str) -> dict[str, Any]:
    with _conn() as c:
        proj = c.execute("SELECT * FROM cinema_projects WHERE id=%s", (project_id,)).fetchone()
        shot = c.execute("SELECT * FROM cinema_shots WHERE id=%s AND project_id=%s", (shot_id, project_id)).fetchone()
    if not proj or not shot:
        raise HTTPException(status_code=404, detail="Shot not found")
    takes = list(shot.get("takes") or [])
    t_num = len(takes) + 1
    pdir = DATA_DIR / project_id
    pdir.mkdir(parents=True, exist_ok=True)
    fname = f"{shot['shot_code']}_take{t_num}_{uuid.uuid4().hex[:4]}.png"
    full_prompt = (
        f"Cinema film frame ({proj['aspect_ratio']}, {proj['film_lut']}). "
        f"Lens: {shot['lens']}. Camera: {shot['camera_move']}. Lighting: {shot['lighting']}. "
        f"Composition: {shot['visual_prompt']}. Zero text or watermarks."
    )
    ok = _generate_image_gemini(full_prompt, pdir / fname)
    takes.append({
        "take_num": t_num,
        "image_url": f"/media/{project_id}/{fname}" if ok else "",
        "starred": len(takes) == 0,
        "status": "rendered" if ok else "prompt_locked",
    })
    with _conn() as c:
        c.execute("UPDATE cinema_shots SET takes=%s::jsonb WHERE id=%s", (json.dumps(takes), shot_id))
        c.commit()
    return {"ok": True, "shot_id": shot_id, "takes": takes}


@app.post("/projects/{project_id}/shots/{shot_id}/star/{take_num}")
def star_shot_take(project_id: str, shot_id: str, take_num: int) -> dict[str, Any]:
    with _conn() as c:
        shot = c.execute("SELECT takes FROM cinema_shots WHERE id=%s AND project_id=%s", (shot_id, project_id)).fetchone()
        if not shot:
            raise HTTPException(status_code=404, detail="Shot not found")
        takes = list(shot.get("takes") or [])
        for t in takes:
            t["starred"] = int(t.get("take_num", 0)) == take_num
        c.execute("UPDATE cinema_shots SET takes=%s::jsonb WHERE id=%s", (json.dumps(takes), shot_id))
        c.commit()
    return {"ok": True, "takes": takes}


@app.get("/projects/{project_id}/export/fcpxml")
def export_fcpxml(project_id: str) -> Response:
    data = get_project(project_id)
    proj = data["project"]
    shots = data["shots"]
    total_frames = sum(int(round(float(s.get("duration_sec") or 4.5) * 24)) for s in shots)
    clips_xml = []
    offset_f = 0
    for s in shots:
        dur_f = int(round(float(s.get("duration_sec") or 4.5) * 24))
        name = saxutils.escape(f"{s['shot_code']} - {s['title']} ({s['lens']})")
        note = saxutils.escape(f"{s['camera_move']} | {s['dialogue'] or s['visual_prompt'][:90]}")
        clips_xml.append(
            f'            <gap name="{name}" offset="{offset_f}/24s" duration="{dur_f}/24s" start="0s">\n'
            f'              <note>{note}</note>\n'
            f'            </gap>'
        )
        offset_f += dur_f
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE fcpxml>\n'
        '<fcpxml version="1.10">\n'
        '  <resources>\n'
        '    <format id="r1" name="FFVideoFormat1080p24" frameDuration="1/24s" width="1920" height="1080"/>\n'
        '  </resources>\n'
        '  <library>\n'
        f'    <event name="{saxutils.escape(proj["title"])}">\n'
        f'      <project name="{saxutils.escape(proj["title"])} - Master Cut">\n'
        f'        <sequence format="r1" duration="{total_frames}/24s">\n'
        '          <spine>\n'
        + "\n".join(clips_xml) + "\n"
        '          </spine>\n'
        '        </sequence>\n'
        '      </project>\n'
        '    </event>\n'
        '  </library>\n'
        '</fcpxml>\n'
    )
    return Response(content=xml, media_type="application/xml", headers={"Content-Disposition": f'attachment; filename="{project_id}.fcpxml"'})


@app.get("/projects/{project_id}/export/edl")
def export_edl(project_id: str) -> Response:
    data = get_project(project_id)
    proj = data["project"]
    shots = data["shots"]

    def _tc(sec: float) -> str:
        tot_f = int(round(sec * 24))
        ff = tot_f % 24
        ss = (tot_f // 24) % 60
        mm = (tot_f // 1440) % 60
        hh = tot_f // 86400
        return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"

    lines = [f"TITLE: {proj['title'].upper()}", "FCM: NON-DROP FRAME", ""]
    cur = 0.0
    for idx, s in enumerate(shots, start=1):
        dur = float(s.get("duration_sec") or 4.5)
        lines.append(f"{idx:03d}  AX       V     C        {_tc(0)} {_tc(dur)} {_tc(cur)} {_tc(cur + dur)}")
        lines.append(f"* FROM CLIP NAME: {s['shot_code']}_{s['title']} ({s['lens']} | {s['camera_move']})")
        cur += dur
    return Response(content="\n".join(lines) + "\n", media_type="text/plain", headers={"Content-Disposition": f'attachment; filename="{project_id}.edl"'})


@app.get("/media/{project_id}/{filename}")
def get_media(project_id: str, filename: str) -> FileResponse:
    safe_p = re.sub(r"[^a-zA-Z0-9_-]+", "", project_id)
    safe_f = Path(filename).name
    target = (DATA_DIR / safe_p / safe_f).resolve()
    if not target.exists():
        raise HTTPException(status_code=404, detail="Media not found")
    return FileResponse(str(target))
