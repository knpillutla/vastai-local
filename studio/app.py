#!/usr/bin/env python3
"""Lumina Studio — Local SaaS-grade AI Cinema & Documentary Production Backend (FastAPI).

Serves:
  - Sleek dark-cinema Web UI (`studio/web/index.html`) on http://localhost:8765
  - Dashboard KPIs (total productions, published counts, language breakdown, connected channels, in-progress jobs)
  - Minimal-click Production launcher wrapping `scripts/create_story.py` with live stage/step workflow tracking
  - CapCut-style Timeline Studio API (clip listing, audio/BGM tracks, trim/reorder/speed/volume/text export via local ffmpeg)
  - Google Sign-In / Sign-Up configuration & session persistence (ready for SaaS deployment + local workspace mode)
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

STUDIO_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = STUDIO_DIR.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
WEB_DIR = STUDIO_DIR / "web"

sys.path.insert(0, str(SCRIPTS_DIR))
import prompt_loader  # noqa: E402
from vast_client import DEFAULT_CONFIG_PATH, load_config  # noqa: E402


def _resolve_base_dir() -> Path:
    env_dir = os.environ.get("LUMINA_BASE_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    try:
        cfg = load_config(DEFAULT_CONFIG_PATH)
        cfg_dir = str((cfg.get("studio") or {}).get("base_dir") or "").strip()
        if cfg_dir:
            return Path(cfg_dir).expanduser().resolve()
    except Exception:
        pass
    return (Path.home() / "Downloads" / "vast-stories").resolve()


STORIES_ROOT = _resolve_base_dir()
DB_PATH = STORIES_ROOT / "cache" / "lumina_studio_db.json"

app = FastAPI(title="Lumina Studio", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Live in-memory job registry (keyed by job_id)
_JOBS_LOCK = threading.Lock()
_ACTIVE_JOBS: dict[str, dict[str, Any]] = {}


def _find_ffmpeg() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # type: ignore

        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and Path(p).exists():
            return p
    except Exception:
        pass
    return None


def _probe_media_duration(path: Path) -> float:
    if not path.exists() or path.stat().st_size == 0:
        return 0.0
    ff = _find_ffmpeg()
    if not ff:
        return 0.0
    try:
        proc = subprocess.run([ff, "-i", str(path)], capture_output=True, text=True, check=False)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
        if m:
            return round(int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)), 2)
    except Exception:
        pass
    return 0.0


def _load_db() -> dict[str, Any]:
    default_db: dict[str, Any] = {
        "user": None,
        "channels": [
            {"id": "yt-main", "platform": "youtube", "name": "Telugu Wits", "handle": "@TeluguWits", "language": "Telugu", "connected": True, "subscribers": 0},
            {"id": "ig-main", "platform": "instagram", "name": "Lumina Reels", "handle": "@luminastudio", "language": "English", "connected": False, "subscribers": 0},
            {"id": "fb-main", "platform": "facebook", "name": "Lumina Watch", "handle": "LuminaStudio", "language": "English", "connected": False, "subscribers": 0},
        ],
        "published": {},  # production_id -> {"published": True, "platforms": [...], "published_at": "..."}
        "job_history": [],
    }
    if not DB_PATH.exists():
        return default_db
    try:
        data = json.loads(DB_PATH.read_text(encoding="utf-8"))
        for k, v in default_db.items():
            data.setdefault(k, v)
        return data
    except Exception:
        return default_db


def _save_db(db: dict[str, Any]) -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    DB_PATH.write_text(json.dumps(db, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _load_studio_config() -> dict[str, Any]:
    try:
        cfg = load_config(DEFAULT_CONFIG_PATH)
        return cfg.get("studio") or {}
    except Exception:
        return {}


def _user_slug(email: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", (email or "").strip().lower()).strip("_") or "default_user"


def _get_current_user() -> dict[str, Any] | None:
    db = _load_db()
    u = db.get("user")
    return u if isinstance(u, dict) and u.get("email") else None


def _get_user_root(user: dict[str, Any]) -> Path:
    root = STORIES_ROOT / "users" / _user_slug(str(user.get("email") or ""))
    root.mkdir(parents=True, exist_ok=True)
    return root


def _load_user_db(user: dict[str, Any]) -> dict[str, Any]:
    u_db_path = _get_user_root(user) / "cache" / "user_db.json"
    default_udb: dict[str, Any] = {"channels": [], "published": {}}
    if not u_db_path.exists():
        return default_udb
    try:
        data = json.loads(u_db_path.read_text(encoding="utf-8"))
        for k, v in default_udb.items():
            data.setdefault(k, v)
        return data
    except Exception:
        return default_udb


def _save_user_db(user: dict[str, Any], udb: dict[str, Any]) -> None:
    u_db_path = _get_user_root(user) / "cache" / "user_db.json"
    u_db_path.parent.mkdir(parents=True, exist_ok=True)
    u_db_path.write_text(json.dumps(udb, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _require_user() -> tuple[dict[str, Any], Path]:
    user = _get_current_user()
    if not user:
        raise HTTPException(status_code=401, detail="Sign in with Google required to access Lumina Studio.")
    return user, _get_user_root(user)


def _discover_productions(user: dict[str, Any]) -> list[dict[str, Any]]:
    """Scan ONLY the signed-in user's isolated workspace (`Downloads/vast-stories/users/<user_slug>/`)."""
    user_root = _get_user_root(user)
    if not user_root.exists():
        return []
    udb = _load_user_db(user)
    pub_map = udb.get("published") or {}
    found: list[dict[str, Any]] = []

    candidates: list[tuple[Path, str]] = []
    for p in user_root.iterdir():
        if not p.is_dir() or p.name.startswith("_") or p.name == "cache":
            continue
        if p.name == "webseries":
            for series_dir in p.iterdir():
                if not series_dir.is_dir():
                    continue
                for ep_dir in series_dir.iterdir():
                    if ep_dir.is_dir() and (ep_dir / "storyboard.json").exists():
                        candidates.append((ep_dir, series_dir.name))
        elif (p / "storyboard.json").exists():
            candidates.append((p, ""))

    for folder, series_name in candidates:
        rel_id = folder.relative_to(user_root).as_posix()
        sb: dict[str, Any] = {}
        rs: dict[str, Any] = {}
        try:
            sb = json.loads((folder / "storyboard.json").read_text(encoding="utf-8"))
        except Exception:
            pass
        if (folder / "run_settings.json").exists():
            try:
                rs = json.loads((folder / "run_settings.json").read_text(encoding="utf-8"))
            except Exception:
                pass

        scenes = sb.get("scenes") if isinstance(sb.get("scenes"), list) else []
        raw_langs = str(rs.get("language") or "English").strip()
        languages = [x.strip() for x in raw_langs.split(",") if x.strip()] or ["English"]
        final_mp4s = sorted(folder.glob("final_story*.mp4"))
        scene_mp4s = sorted(folder.glob("scene_*.mp4"))
        map_mp4s = sorted(folder.glob("map_*.mp4"))
        thumb = folder / "thumbnail.png"
        if not thumb.exists():
            thumbs = sorted(folder.glob("thumbnail_*.png"))
            if thumbs:
                thumb = thumbs[0]
            elif (folder / "scene_01_keyframe.png").exists():
                thumb = folder / "scene_01_keyframe.png"

        # Determine production status
        is_running = any(
            j.get("story_dir") == str(folder) and j.get("status") == "running"
            for j in _ACTIVE_JOBS.values()
        )
        if is_running:
            status = "in_progress"
        elif final_mp4s:
            status = "completed"
        elif scene_mp4s:
            status = "partial"
        else:
            status = "draft"

        pub_info = pub_map.get(rel_id) or {}
        mtime = folder.stat().st_mtime
        if final_mp4s:
            mtime = max(mtime, max(f.stat().st_mtime for f in final_mp4s))

        found.append(
            {
                "id": rel_id,
                "folder": str(folder),
                "title": str(sb.get("title") or folder.name),
                "webseries": series_name or str(rs.get("webseries") or ""),
                "video_type": str(rs.get("video_type") or "skit"),
                "doc_mode": str(rs.get("doc_mode") or ""),
                "style": str(rs.get("style") or "realistic"),
                "format": str(sb.get("format") or rs.get("video_format") or "short"),
                "resolution": str(sb.get("resolution") or rs.get("resolution") or "1080p"),
                "languages": languages,
                "scene_count": len(scenes),
                "rendered_scenes": len([s for s in scene_mp4s if not s.name.endswith("_pip.mp4") and not re.search(r"_(telugu|hindi|english|tamil|kannada|malayalam|spanish|french|japanese)\.mp4$", s.name, re.I)]),
                "map_count": len(map_mp4s),
                "final_files": [f.name for f in final_mp4s],
                "thumbnail_url": f"/api/media/{rel_id}/{thumb.name}" if thumb.exists() else None,
                "status": status,
                "published": bool(pub_info.get("published", False)),
                "published_platforms": pub_info.get("platforms", []),
                "updated_at": datetime.fromtimestamp(mtime).isoformat(timespec="seconds"),
                "mtime": mtime,
            }
        )

    found.sort(key=lambda x: x["mtime"], reverse=True)
    return found


def _build_workflow_snapshot(folder: Path, user_root: Path, job: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compute live Stages -> Steps progress (completed, in_progress, not_started, skipped) with elapsed & expected times."""
    sb: dict[str, Any] = {}
    rs: dict[str, Any] = {}
    if folder.exists() and (folder / "storyboard.json").exists():
        try:
            sb = json.loads((folder / "storyboard.json").read_text(encoding="utf-8"))
        except Exception:
            pass
    if folder.exists() and (folder / "run_settings.json").exists():
        try:
            rs = json.loads((folder / "run_settings.json").read_text(encoding="utf-8"))
        except Exception:
            pass

    vtype = str(rs.get("video_type") or (job or {}).get("video_type") or "skit")
    is_doc = vtype == "documentary"
    is_music = vtype in {"music_video", "dance", "concert", "jam_session", "devotional", "psytrance"}
    scenes = sb.get("scenes") if isinstance(sb.get("scenes"), list) else []
    n_scenes = len(scenes) or 4
    job_running = bool(job and job.get("status") == "running")
    job_elapsed = round(time.time() - job["started_ts"], 1) if job and job.get("started_ts") else 0.0
    recent_logs_blob = "\n".join((job.get("logs") or [])[-30:]) if job else ""
    last_log = recent_logs_blob

    def _file_ok(p: Path) -> bool:
        return p.exists() and p.stat().st_size > 0

    sb_done = folder.exists() and _file_ok(folder / "storyboard.json")
    yt_done = folder.exists() and (_file_ok(folder / "youtube_packaging.txt") or any(folder.glob("youtube_packaging_*.txt")))
    suno_wanted = bool(rs.get("suno") or rs.get("suno_song") or rs.get("suno_bgm") or (job or {}).get("suno"))
    song_done = folder.exists() and _file_ok(folder / "song.mp3")
    bgm_done = folder.exists() and _file_ok(folder / "bgm.mp3")
    tts_mp3s = sorted(list(folder.glob("scene_*_narration*.mp3")) + list(folder.glob("scene_*_dialogue*.mp3"))) if folder.exists() else []
    char_sheets = list(folder.glob("char_*_sheet.png")) if folder.exists() else []
    env_plates = list(folder.glob("env_*.png")) if folder.exists() else []
    keyframes = list(folder.glob("scene_*_keyframe.png")) if folder.exists() else []
    thumb_done = folder.exists() and (_file_ok(folder / "thumbnail.png") or any(folder.glob("thumbnail_*.png")))
    scene_mp4s = [p for p in (folder.glob("scene_*.mp4") if folder.exists() else []) if p.stat().st_size > 0]
    map_mp4s = [
        p for p in (list(folder.glob("map_*.mp4")) + list(folder.glob("scene_*_pip.mp4")) if folder.exists() else [])
        if p.stat().st_size > 0
    ]
    final_done = folder.exists() and (_file_ok(folder / "final_story.mp4") or any(folder.glob("final_story_*.mp4")))
    loc_finals = [p for p in folder.glob("final_story_*.mp4") if p.stat().st_size > 0] if folder.exists() else []
    bgm_mix_done = folder.exists() and (any(folder.glob("final_story*with_bgm.mp4")) or len(loc_finals) > 0)

    def _status(done: bool, skipped: bool = False, active_hint: str = "") -> str:
        if skipped:
            return "skipped"
        if done:
            return "completed"
        if job_running and active_hint and active_hint.lower() in last_log.lower():
            return "in_progress"
        return "not_started"

    stages = [
        {
            "id": "pre_production",
            "title": "Pre-Production",
            "steps": [
                {"name": "Unique Theme & Script Storyboard", "status": "completed" if sb_done else ("in_progress" if job_running else "not_started"), "expected_sec": 12},
                {"name": "YouTube Packaging & Curiosity Hook", "status": _status(yt_done, active_hint="packaging"), "expected_sec": 3},
            ],
        },
        {
            "id": "audio_music",
            "title": "Suno / BGM",
            "steps": [
                {
                    "name": "Suno Song / Instrumental BGM",
                    "status": _status(song_done or bgm_done, skipped=(not suno_wanted and not song_done and not bgm_done), active_hint="suno"),
                    "expected_sec": 65 if (suno_wanted or song_done or bgm_done) else 0,
                },
            ],
        },
        {
            "id": "tts_narration",
            "title": "TTS / Voices",
            "steps": (
                [
                    {
                        "name": f"Scene {i} Voice",
                        "status": (
                            "completed"
                            if any(p.name.startswith(f"scene_{i:02d}_narration") or p.name.startswith(f"scene_{i:02d}_dialogue") for p in tts_mp3s)
                            else ("in_progress" if job_running and ("edge-tts" in last_log.lower() or "character voice lock" in last_log.lower()) else "not_started")
                        ),
                        "expected_sec": 2,
                    }
                    for i in range(1, n_scenes + 1)
                ]
                if (is_doc or bool(rs.get("tts_dialogue")) or bool(rs.get("webseries")) or vtype == "shortfilm" or len(tts_mp3s) > 0)
                else [{"name": "Studio Voiceover / Dialogue", "status": "skipped", "expected_sec": 0}]
            ),
        },
        {
            "id": "visual_assets",
            "title": "Visual Assets",
            "steps": [
                {
                    "name": "Character Turnaround Sheets",
                    "status": _status(len(char_sheets) > 0, skipped=is_doc or bool(rs.get("no_char_sheets")), active_hint="turnaround"),
                    "expected_sec": 0 if is_doc else 18,
                },
                {
                    "name": "Environment Set Plate",
                    "status": _status(len(env_plates) > 0, skipped=is_doc or bool(rs.get("no_env_ref")), active_hint="environment"),
                    "expected_sec": 0 if is_doc else 12,
                },
                {
                    "name": f"Scene Keyframes ({len(keyframes)}/{n_scenes if is_doc else 1})",
                    "status": _status(len(keyframes) >= (n_scenes if is_doc else 1), active_hint="keyframe"),
                    "expected_sec": 15 * (n_scenes if is_doc else 1),
                },
                {
                    "name": "Curiosity Question Thumbnail",
                    "status": _status(thumb_done, active_hint="thumbnail"),
                    "expected_sec": 3,
                },
            ],
        },
        {
            "id": "video_render",
            "title": "1080p Video Render",
            "steps": [
                {
                    "name": f"Scene {i}: {str(scenes[i - 1].get('title', f'Scene {i}')) if i - 1 < len(scenes) else f'Scene {i}'}",
                    "status": (
                        "completed"
                        if any(p.name.startswith(f"scene_{i:02d}_") and not re.search(r"_(telugu|hindi|english|tamil)\.mp4$", p.name) for p in scene_mp4s)
                        else ("in_progress" if job_running and f"Scene {i}/" in last_log else "not_started")
                    ),
                    "expected_sec": 120 if str(rs.get("resolution") or "1080p") == "1080p" else 65,
                }
                for i in range(1, n_scenes + 1)
            ]
            + (
                [
                    {
                        "name": f"Animated GPS Map Transitions ({len(map_mp4s)})",
                        "status": _status(len(map_mp4s) >= 2, skipped=not is_doc, active_hint="map transition"),
                        "expected_sec": 25 if is_doc else 0,
                    }
                ]
                if is_doc
                else []
            ),
        },
        {
            "id": "assembly",
            "title": "Assembly & Mix",
            "steps": [
                {"name": "Final Assembly & Cover Frame", "status": _status(final_done, active_hint="assembling"), "expected_sec": 12},
                {"name": "Continuous BGM & Multi-Language Cuts", "status": _status(bgm_mix_done, skipped=not (suno_wanted and not is_music), active_hint="mixing"), "expected_sec": 18},
            ],
        },
        {
            "id": "publish_channel",
            "title": "Publish Channel",
            "steps": [
                {"name": "Packaging, Tags & Maps Links", "status": _status(yt_done, active_hint="packaging"), "expected_sec": 3},
                {"name": "Curiosity Thumbnail(s) Ready", "status": _status(thumb_done, active_hint="thumbnail"), "expected_sec": 2},
                {"name": "Published to Connected Channel(s)", "status": "completed" if (rel_id_pre := (folder.relative_to(user_root).as_posix() if folder.exists() and user_root in folder.parents else "")) and bool((_load_user_db(_get_current_user() or {}).get("published") or {}).get(rel_id_pre, {}).get("published")) else "not_started", "expected_sec": 0},
            ],
        },
    ]

    # Auto-promote first not_started step to in_progress if job is actively running and none matched hint
    if job_running:
        has_in_prog = any(st["status"] == "in_progress" for sg in stages for st in sg["steps"])
        if not has_in_prog:
            for sg in stages:
                for st in sg["steps"]:
                    if st["status"] == "not_started":
                        st["status"] = "in_progress"
                        has_in_prog = True
                        break
                if has_in_prog:
                    break

    total_expected = sum(st["expected_sec"] for sg in stages for st in sg["steps"] if st["status"] != "skipped")
    done_expected = sum(st["expected_sec"] for sg in stages for st in sg["steps"] if st["status"] == "completed")
    pct = int(round((done_expected / max(1, total_expected)) * 100)) if total_expected > 0 else 0
    if final_done and not job_running:
        pct = 100

    rel_id = folder.relative_to(user_root).as_posix() if folder.exists() and user_root in folder.parents else ""
    previews = []
    if rel_id:
        for img_p in sorted(folder.glob("*.png")):
            if img_p.stat().st_size > 0:
                previews.append({"name": img_p.name, "kind": "image", "url": f"/api/media/{rel_id}/{img_p.name}"})
        for vid_p in sorted(folder.glob("final_story*.mp4")):
            if vid_p.stat().st_size > 0:
                previews.append({"name": vid_p.name, "kind": "video", "url": f"/api/media/{rel_id}/{vid_p.name}"})

    # Build structured artifacts per stage so clicking any horizontal stage card displays its exact outputs
    stage_artifacts: dict[str, list[dict[str, Any]]] = {
        "pre_production": [],
        "audio_music": [],
        "tts_narration": [],
        "visual_assets": [],
        "video_render": [],
        "gps_maps": [],
        "assembly": [],
        "publish_channel": [],
    }
    if rel_id and folder.exists():
        for f in sorted(folder.glob("*.json")):
            if f.name in ("storyboard.json", "run_settings.json"):
                stage_artifacts["pre_production"].append({"name": f.name, "kind": "json", "url": f"/api/media/{rel_id}/{f.name}"})
        for f in sorted(folder.glob("youtube_packaging*.txt")):
            stage_artifacts["publish_channel"].append({"name": f.name, "kind": "text", "url": f"/api/media/{rel_id}/{f.name}"})
        for f in sorted(folder.glob("thumbnail*.png")):
            if f.stat().st_size > 0:
                stage_artifacts["publish_channel"].append({"name": f.name, "kind": "image", "url": f"/api/media/{rel_id}/{f.name}"})
        for f in sorted(list(folder.glob("song*.mp3")) + list(folder.glob("bgm*.mp3"))):
            if f.stat().st_size > 0:
                stage_artifacts["audio_music"].append({"name": f.name, "kind": "audio", "url": f"/api/media/{rel_id}/{f.name}"})
        for f in sorted(list(folder.glob("scene_*_narration*.mp3")) + list(folder.glob("scene_*_dialogue*.mp3"))):
            if f.stat().st_size > 0:
                stage_artifacts["tts_narration"].append({"name": f.name, "kind": "audio", "url": f"/api/media/{rel_id}/{f.name}"})
        for f in sorted(folder.glob("*.png")):
            if f.stat().st_size > 0 and not re.search(r"_var_\d+\.png$", f.name, re.I):
                stage_artifacts["visual_assets"].append({"name": f.name, "kind": "image", "url": f"/api/media/{rel_id}/{f.name}"})
        # Show base rendered 1080p scene clips + 1 primary PiP preview per scene (hide duplicate intermediate localized clips)
        _lang_re = re.compile(r"^scene_\d+_(?:english|telugu|hindi|tamil|kannada|malayalam|marathi|bengali|spanish|french|german|japanese|korean|arabic)\.mp4$", re.I)
        _pip_seen: set[str] = set()
        for f in sorted(folder.glob("scene_*.mp4")):
            if f.stat().st_size <= 0:
                continue
            if _lang_re.match(f.name):
                continue
            if f.name.endswith("_pip.mp4"):
                m_s = re.match(r"^(scene_\d+)_", f.name, re.I)
                sk = m_s.group(1).lower() if m_s else f.name
                if sk in _pip_seen:
                    continue
                _pip_seen.add(sk)
            stage_artifacts["video_render"].append({"name": f.name, "kind": "video", "url": f"/api/media/{rel_id}/{f.name}"})
        for f in sorted(list(folder.glob("map_*.mp4")) + list(folder.glob("scene_*_pip.mp4"))):
            if f.stat().st_size > 0:
                stage_artifacts["gps_maps"].append({"name": f.name, "kind": "video", "url": f"/api/media/{rel_id}/{f.name}"})
        for f in sorted(list(folder.glob("final_story*.mp4")) + list(folder.glob("final_short*.mp4"))):
            if f.stat().st_size > 0:
                stage_artifacts["assembly"].append({"name": f.name, "kind": "video", "url": f"/api/media/{rel_id}/{f.name}"})

    # Add stage-level status & artifact count for horizontal pipeline cards
    for sg in stages:
        steps = sg["steps"]
        active_steps = [x for x in steps if x["status"] != "skipped"]
        if not active_steps:
            sg["status"] = "skipped"
        elif all(x["status"] == "completed" for x in active_steps):
            sg["status"] = "completed"
        elif any(x["status"] == "in_progress" for x in active_steps):
            sg["status"] = "in_progress"
        elif any(x["status"] == "completed" for x in active_steps):
            sg["status"] = "partial"
        else:
            sg["status"] = "not_started"
        sg["artifacts"] = stage_artifacts.get(sg["id"], [])
        sg["artifact_count"] = len(sg["artifacts"])
        sg["expected_sec"] = sum(x["expected_sec"] for x in active_steps)
        if sg["status"] == "not_started" and sg["artifact_count"] > 0:
            sg["status"] = "partial"

    u_cur = _get_current_user()
    pub_rec = ((_load_user_db(u_cur).get("published") or {}).get(rel_id) or {}) if u_cur and rel_id else {}
    final_names = [a["name"] for a in stage_artifacts["assembly"]]
    publish_presets = {
        fname: _build_publish_preset(folder, fname, sb, rs)
        for fname in final_names
    }
    cast_sheets: list[dict[str, Any]] = []
    sb_chars = sb.get("characters") if isinstance(sb.get("characters"), list) else []
    if rel_id and folder.exists() and sb_chars:
        ts_bust = int(time.time())
        for idx, ch in enumerate(sb_chars, start=1):
            if not isinstance(ch, dict):
                continue
            cname = str(ch.get("name") or f"Character {idx}").strip()
            cslug = re.sub(r"[^a-zA-Z0-9]+", "_", cname.lower()).strip("_") or f"char_{idx}"
            cdesc = str(ch.get("description") or ch.get("appearance") or "").strip()
            active_f = folder / f"char_{idx:02d}_{cslug}_sheet.png"
            if not active_f.exists():
                matches = sorted(folder.glob(f"char_{idx:02d}_*_sheet.png"))
                if matches:
                    active_f = matches[0]
            active_obj = (
                {"name": active_f.name, "url": f"/api/media/{rel_id}/{active_f.name}?t={int(active_f.stat().st_mtime)}"}
                if active_f.exists() and active_f.stat().st_size > 0
                else None
            )
            vars_list = []
            for v_num in (1, 2, 3):
                vf = folder / f"char_{idx:02d}_{cslug}_var_{v_num}.png"
                if vf.exists() and vf.stat().st_size > 0:
                    vars_list.append(
                        {"var_num": v_num, "name": vf.name, "url": f"/api/media/{rel_id}/{vf.name}?t={int(vf.stat().st_mtime) or ts_bust}"}
                    )
            cast_sheets.append(
                {
                    "index": idx,
                    "name": cname,
                    "slug": cslug,
                    "description": cdesc,
                    "active_sheet": active_obj,
                    "variations": vars_list,
                }
            )
    return {
        "job_id": (job or {}).get("job_id"),
        "production_id": rel_id,
        "title": str(sb.get("title") or (job or {}).get("title") or folder.name or "New Production"),
        "video_type": vtype,
        "setting": str(sb.get("setting") or ""),
        "thumbnail_hook": str(sb.get("thumbnail_hook") or ""),
        "final_artifacts": final_names,
        "publish_presets": publish_presets,
        "publish_records": pub_rec.get("deliveries") or [],
        "cast_sheets": cast_sheets,
        "scenes_summary": [
            {"num": sc.get("scene_number"), "title": sc.get("title"), "duration": sc.get("duration"), "narration": sc.get("narration") or "", "prompt": sc.get("prompt") or ""}
            for sc in scenes
        ],
        "status": (job or {}).get("status") or ("completed" if final_done else "idle"),
        "progress_pct": pct,
        "elapsed_sec": job_elapsed,
        "expected_total_sec": total_expected,
        "stages": stages,
        "previews": previews,
        "logs": (job or {}).get("logs", [])[-60:],
        "error": (job or {}).get("error"),
    }


class CreateProductionReq(BaseModel):
    video_type: str = "documentary"
    doc_mode: str = "auto"
    theme: str = ""
    webseries: str = ""
    languages: list[str] = Field(default_factory=lambda: ["English"])
    native_script: bool = True
    video_format: str = "long"
    resolution: str = "1080p"
    total_duration: int | None = 30
    style: str = "realistic"
    continent: str = ""
    region: str = ""
    country: str = ""
    city: str = ""
    days: int | None = None
    itinerary_type: str = ""
    suno: bool = True
    suno_bgm: bool = False
    suno_tags: str = ""
    narrator: str = "auto"
    tts_narrator: str = "edge"
    tts_dialogue: bool | None = None
    studio_mode: str = "test"
    create_short: bool = True
    character_mode: str = "create"
    ref_character_ids: list[str] = Field(default_factory=list)
    image_backend: str = ""
    edit_backend_image: str = "flux"
    map_style: str = "dark"
    map_overlay: str = "pip"
    upscale: str = "none"


class ChannelReq(BaseModel):
    platform: str
    name: str
    handle: str = ""
    language: str = "English"


class GoogleAuthReq(BaseModel):
    name: str
    email: str
    picture: str = ""
    provider: str = "google"


class TimelineExportReq(BaseModel):
    clips: list[dict[str, Any]]
    bgm_file: str = ""
    bgm_volume: float = 0.15
    narration_volume: float = 1.0
    resolution: str = "1080p"
    output_name: str = "final_story_edited.mp4"


STORY_WORKER_URL = os.environ.get("STORY_WORKER_URL", "").strip().rstrip("/")


def _run_production_thread(job_id: str, cmd: list[str]) -> None:
    if STORY_WORKER_URL:
        # Delegate execution to the independent `lumina-story-worker` Docker container
        try:
            args_only = cmd[2:] if len(cmd) >= 2 and str(cmd[1]).endswith("create_story.py") else cmd
            req_body = json.dumps({"job_id": job_id, "args": args_only}).encode("utf-8")
            req = urllib.request.Request(
                f"{STORY_WORKER_URL}/jobs/run",
                data=req_body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                resp.read()
            while True:
                time.sleep(1.5)
                with urllib.request.urlopen(f"{STORY_WORKER_URL}/jobs/{job_id}", timeout=10) as r2:
                    jdata = json.loads(r2.read().decode("utf-8"))
                with _JOBS_LOCK:
                    job = _ACTIVE_JOBS[job_id]
                    job["logs"] = jdata.get("logs") or job["logs"]
                    if jdata.get("story_dir"):
                        job["story_dir"] = jdata["story_dir"]
                    job["status"] = jdata.get("status") or job["status"]
                    job["returncode"] = jdata.get("returncode")
                    job["error"] = jdata.get("error")
                if jdata.get("status") in {"completed", "failed", "stopped"}:
                    break
        except Exception as exc:
            with _JOBS_LOCK:
                _ACTIVE_JOBS[job_id]["status"] = "failed"
                _ACTIVE_JOBS[job_id]["error"] = f"Story worker error: {exc}"
        return

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(PROJECT_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        with _JOBS_LOCK:
            _ACTIVE_JOBS[job_id]["pid"] = proc.pid
        assert proc.stdout is not None
        for line in proc.stdout:
            clean = line.rstrip()
            if not clean:
                continue
            with _JOBS_LOCK:
                job = _ACTIVE_JOBS[job_id]
                job["logs"].append(clean)
                if len(job["logs"]) > 400:
                    job["logs"] = job["logs"][-400:]
                # Detect created story folder from stdout ("Saved storyboard: C:\...\storyboard.json")
                m_sb = re.search(r"Saved storyboard:\s*(.+storyboard\.json)", clean)
                if m_sb:
                    job["story_dir"] = str(Path(m_sb.group(1).strip()).parent)
        rc = proc.wait()
        with _JOBS_LOCK:
            _ACTIVE_JOBS[job_id]["status"] = "completed" if rc == 0 else "failed"
            _ACTIVE_JOBS[job_id]["returncode"] = rc
            if rc != 0:
                _ACTIVE_JOBS[job_id]["error"] = f"Process exited with code {rc}"
    except Exception as exc:
        with _JOBS_LOCK:
            _ACTIVE_JOBS[job_id]["status"] = "failed"
            _ACTIVE_JOBS[job_id]["error"] = str(exc)


@app.get("/api/meta")
def api_meta() -> dict[str, Any]:
    studio_cfg = _load_studio_config()
    user = _get_current_user()
    series_set: set[str] = set()
    if user:
        uroot = _get_user_root(user)
        for s_folder in (uroot / "webseries", uroot / "series"):
            if s_folder.exists():
                for p in s_folder.iterdir():
                    if p.is_dir():
                        series_set.add(p.name)
        udb_m = _load_user_db(user)
        for it in udb_m.get("reference_library") or []:
            ws = str(it.get("webseries") or "").strip()
            if ws:
                series_set.add(ws)
    series_list = sorted(series_set)
    return {
        "studio_name": "Lumina Studio",
        "studio_mode": str(studio_cfg.get("mode") or "test").strip().lower() if str(studio_cfg.get("mode") or "test").strip().lower() in {"test", "prod"} else "test",
        "doc_modes": prompt_loader.list_doc_modes(),
        "itinerary_types": ["classic", "spiritual", "relaxation", "tranquil_escapes", "romantic", "adventure", "family", "budget", "luxury", "foodie", "solo"],
        "webseries": series_list,
        "google_client_id": str(studio_cfg.get("google_client_id") or ""),
        "styles": ["realistic", "anime", "3d_pixar", "mythological_realism", "psytrance_concert", "cyberpunk_scifi", "watercolor", "claymation", "cartoon", "noir"],
        "languages": ["English", "Telugu", "Hindi", "Tamil", "Kannada", "Malayalam", "Spanish", "French", "Japanese", "Korean", "German", "Arabic"],
    }


@app.get("/api/dashboard")
def api_dashboard() -> dict[str, Any]:
    user = _get_current_user()
    if not user:
        return {
            "auth_required": True,
            "user": None,
            "stats": {
                "total_productions": 0,
                "total_published": 0,
                "published_by_language": {},
                "total_by_language": {},
                "channels_by_platform": {"youtube": 0, "instagram": 0, "facebook": 0},
                "connected_channels_total": 0,
                "in_progress_count": 0,
            },
            "in_progress": [],
            "channels": [],
            "productions": [],
        }

    prods = _discover_productions(user)
    udb = _load_user_db(user)
    channels = udb.get("channels") or []
    user_email = str(user.get("email") or "").lower()

    total_published = sum(1 for p in prods if p["published"])
    by_lang: dict[str, int] = {}
    published_by_lang: dict[str, int] = {}
    for p in prods:
        for lg in p["languages"]:
            by_lang[lg] = by_lang.get(lg, 0) + 1
            if p["published"]:
                published_by_lang[lg] = published_by_lang.get(lg, 0) + 1

    ch_by_platform: dict[str, int] = {"youtube": 0, "instagram": 0, "facebook": 0}
    for ch in channels:
        if ch.get("connected"):
            plat = str(ch.get("platform") or "").lower()
            ch_by_platform[plat] = ch_by_platform.get(plat, 0) + 1

    in_progress = [
        {"job_id": jid, "title": j.get("title"), "video_type": j.get("video_type"), "elapsed_sec": round(time.time() - j["started_ts"], 1)}
        for jid, j in _ACTIVE_JOBS.items()
        if j.get("status") == "running" and str(j.get("user_email") or "").lower() == user_email
    ]

    return {
        "auth_required": False,
        "stats": {
            "total_productions": len(prods),
            "total_published": total_published,
            "published_by_language": published_by_lang,
            "total_by_language": by_lang,
            "channels_by_platform": ch_by_platform,
            "connected_channels_total": sum(ch_by_platform.values()),
            "in_progress_count": len(in_progress),
        },
        "in_progress": in_progress,
        "channels": channels,
        "productions": prods[:40],
        "user": user,
    }


@app.get("/api/gpu/status")
def api_gpu_status() -> dict[str, Any]:
    """Quick non-blocking check of local tunnel or Vast API health."""
    for candidate in ("http://127.0.0.1:8080",):
        try:
            with urllib.request.urlopen(f"{candidate}/health", timeout=1.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return {"online": True, "url": candidate, "details": data}
        except Exception:
            pass
    try:
        sys.path.insert(0, str(PROJECT_ROOT / "api"))
        from test_api_client import discover_api_url

        url = discover_api_url(str(DEFAULT_CONFIG_PATH), "prod", 8080)
        with urllib.request.urlopen(f"{url}/health", timeout=2.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return {"online": True, "url": url, "details": data}
    except Exception as exc:
        return {"online": False, "url": None, "error": str(exc)}


@app.get("/api/infra/status")
def api_infra_status() -> dict[str, Any]:
    """Comprehensive live infrastructure health: Vast.ai instances, GPU telemetry, local services & external APIs."""
    services: list[dict[str, Any]] = []
    instances_out: list[dict[str, Any]] = []
    gpu_info: dict[str, Any] = {"available": False}

    # 1) Local Lumina dependencies (ffmpeg + edge-tts)
    ff = _find_ffmpeg()
    services.append({
        "name": "Lumina Studio & Local FFmpeg",
        "category": "Core Engine",
        "status": "healthy" if ff else "degraded",
        "detail": f"FFmpeg ready ({Path(ff).name})" if ff else "FFmpeg not found",
        "latency_ms": 1,
    })

    if STORY_WORKER_URL:
        t_sw = time.perf_counter()
        try:
            with urllib.request.urlopen(f"{STORY_WORKER_URL}/health", timeout=3) as r_sw:
                sw_data = json.loads(r_sw.read().decode("utf-8"))
            services.append({
                "name": "Lumina Story Worker Container (create_story.py)",
                "category": "Core Engine",
                "status": "healthy",
                "detail": f"{STORY_WORKER_URL} • active_jobs={sw_data.get('active_jobs', 0)}",
                "latency_ms": int((time.perf_counter() - t_sw) * 1000),
            })
        except Exception as exc:
            services.append({
                "name": "Lumina Story Worker Container (create_story.py)",
                "category": "Core Engine",
                "status": "down",
                "detail": f"{STORY_WORKER_URL} unreachable ({exc})",
                "latency_ms": int((time.perf_counter() - t_sw) * 1000),
            })

    # 2) Vast.ai Cinema Video/Image API (direct public port or SSH tunnel)
    t0 = time.perf_counter()
    gpu_st = api_gpu_status()
    api_ms = int((time.perf_counter() - t0) * 1000)
    if gpu_st.get("online"):
        det = gpu_st.get("details") or {}
        services.append({
            "name": "Vast.ai Cinema API (LTX-2.5 / FLUX / Z-Image)",
            "category": "GPU Inference",
            "status": "healthy",
            "detail": f"{gpu_st.get('url')} • workers={det.get('gpu_workers', 1)}, queue={det.get('queue_size', 0)}",
            "latency_ms": api_ms,
        })
    else:
        services.append({
            "name": "Vast.ai Cinema API (LTX-2.5 / FLUX / Z-Image)",
            "category": "GPU Inference",
            "status": "down",
            "detail": str(gpu_st.get("error") or "Unreachable (start instance or SSH tunnel)"),
            "latency_ms": api_ms,
        })

    # 3) Load config & check external APIs + tracked Vast.ai instances
    cfg: dict[str, Any] = {}
    try:
        cfg = load_config(DEFAULT_CONFIG_PATH)
    except Exception:
        pass

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip() or str((cfg.get("llm") or {}).get("gemini_api_key") or "").strip()
    services.append({
        "name": "Google Gemini API (Storyboards & Monuments)",
        "category": "External API",
        "status": "healthy" if gemini_key else "down",
        "detail": "API key configured & ready" if gemini_key else "Missing gemini_api_key in config.toml",
        "latency_ms": 0,
    })

    music_key = os.environ.get("MUSIC_API_KEY", "").strip() or str((cfg.get("music") or {}).get("api_key") or "").strip()
    services.append({
        "name": "MusicAPI.ai (Suno Songs & BGM)",
        "category": "External API",
        "status": "healthy" if music_key else "down",
        "detail": f"Configured ({(cfg.get('music') or {}).get('model', 'sonic-v4-5')})" if music_key else "Missing [music].api_key in config.toml",
        "latency_ms": 0,
    })

    try:
        import edge_tts  # noqa: F401
        services.append({
            "name": "Microsoft Edge Neural TTS (Multi-Language VO)",
            "category": "Audio Engine",
            "status": "healthy",
            "detail": "edge-tts installed (15+ languages, free neural voices)",
            "latency_ms": 0,
        })
    except Exception:
        services.append({
            "name": "Microsoft Edge Neural TTS (Multi-Language VO)",
            "category": "Audio Engine",
            "status": "down",
            "detail": "edge-tts package not installed",
            "latency_ms": 0,
        })

    # Check Esri Map Tile server
    t_map = time.perf_counter()
    try:
        req_m = urllib.request.Request(
            "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/2/1/1",
            headers={"User-Agent": "LuminaStudio/1.0"},
        )
        with urllib.request.urlopen(req_m, timeout=3):
            pass
        services.append({
            "name": "Esri ArcGIS Map Tiles (GPS PiP Maps)",
            "category": "External API",
            "status": "healthy",
            "detail": "Watermark-free Dark & Street tiles online",
            "latency_ms": int((time.perf_counter() - t_map) * 1000),
        })
    except Exception as exc:
        services.append({
            "name": "Esri ArcGIS Map Tiles (GPS PiP Maps)",
            "category": "External API",
            "status": "degraded",
            "detail": f"Tile server unreachable ({exc})",
            "latency_ms": int((time.perf_counter() - t_map) * 1000),
        })

    # 4) Tracked Vast.ai Instances
    try:
        from vast_client import VastClient, get_state_path, load_state

        api_key = str((cfg.get("account") or {}).get("api_key") or "").strip()
        if api_key:
            state_path = get_state_path(cfg, str(DEFAULT_CONFIG_PATH))
            tracked = load_state(state_path)
            vc = VastClient(api_key, (cfg.get("account") or {}).get("api_base_url", "https://console.vast.ai/api/v0"))
            for item in tracked[-6:]:
                inst_id = int(item.get("id", 0))
                if not inst_id:
                    continue
                live = vc.get_instance(inst_id) or {}
                mapped_8080 = ((live.get("ports") or {}).get("8080/tcp") or [{}])[0].get("HostPort")
                instances_out.append({
                    "id": inst_id,
                    "env": item.get("env", "prod"),
                    "gpu_name": live.get("gpu_name") or item.get("gpu_name") or "GPU",
                    "status": live.get("actual_status") or live.get("cur_state") or "destroyed",
                    "public_ip": live.get("public_ipaddr") or "",
                    "api_port": mapped_8080 or "",
                    "dph_total": round(float(live.get("dph_total") or 0.0), 3),
                    "location": live.get("geolocation") or "",
                })
    except Exception:
        pass

    # 5) Live GPU telemetry via SSH (quick 4s timeout)
    try:
        ssh_cmd = [
            "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "vast-video-prod",
            "nvidia-smi --query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw --format=csv,noheader,nounits",
        ]
        res_gpu = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=6, stdin=subprocess.DEVNULL)
        if res_gpu.returncode == 0 and res_gpu.stdout.strip():
            parts = [x.strip() for x in res_gpu.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 6:
                gpu_info = {
                    "available": True,
                    "name": parts[0],
                    "util_pct": float(parts[1]),
                    "vram_used_mb": float(parts[2]),
                    "vram_total_mb": float(parts[3]),
                    "temp_c": float(parts[4]),
                    "power_w": float(parts[5]),
                }
    except Exception:
        pass

    overall = "operational"
    if any(s["status"] == "down" for s in services):
        overall = "degraded"

    return {
        "overall": overall,
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "services": services,
        "instances": instances_out,
        "gpu": gpu_info,
    }


@app.post("/api/infra/cancel-gpu")
def api_cancel_gpu() -> dict[str, Any]:
    _require_user()
    gpu_st = api_gpu_status()
    if not gpu_st.get("online") or not gpu_st.get("url"):
        return {"ok": False, "detail": "GPU API not reachable"}
    try:
        req = urllib.request.Request(f"{gpu_st['url']}/gpu/cancel", method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return {"ok": True, "response": resp.read().decode("utf-8", errors="replace")}
    except Exception as exc:
        return {"ok": False, "detail": str(exc)}


@app.post("/api/auth/google")
def api_auth_google(req: GoogleAuthReq) -> dict[str, Any]:
    db = _load_db()
    db["user"] = {
        "name": req.name,
        "email": req.email,
        "picture": req.picture,
        "provider": req.provider,
        "plan": "Pro Creator",
        "signed_in_at": datetime.now().isoformat(timespec="seconds"),
    }
    _save_db(db)
    return {"ok": True, "user": db["user"]}


@app.post("/api/auth/signout")
def api_auth_signout() -> dict[str, Any]:
    db = _load_db()
    db["user"] = None
    _save_db(db)
    return {"ok": True}


_OAUTH_STATUS: dict[str, dict[str, Any]] = {}

_LANG_BCP47: dict[str, str] = {
    "english": "en",
    "telugu": "te",
    "hindi": "hi",
    "tamil": "ta",
    "kannada": "kn",
    "malayalam": "ml",
    "marathi": "mr",
    "bengali": "bn",
    "spanish": "es",
    "french": "fr",
    "german": "de",
    "japanese": "ja",
    "korean": "ko",
    "arabic": "ar",
    "portuguese": "pt",
    "italian": "it",
}

YOUTUBE_UPLOAD_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def _lang_to_bcp47(lang: str) -> str:
    return _LANG_BCP47.get(str(lang or "English").strip().lower(), "en")


def _get_credentials_dir(user: dict[str, Any]) -> Path:
    d = _get_user_root(user) / ".lumina_credentials"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _build_publish_preset(folder: Path, artifact_name: str, sb: dict[str, Any], rs: dict[str, Any]) -> dict[str, Any]:
    """Auto-populate YouTube title, description (incl. Maps links), tags, language, privacy=private, and AI disclosure."""
    low = artifact_name.lower()
    detected_lang = ""
    for lname in _LANG_BCP47:
        if f"_{lname}" in low:
            detected_lang = lname.title()
            break
    if not detected_lang:
        langs = rs.get("languages") or [rs.get("language") or "English"]
        detected_lang = str(langs[0] if isinstance(langs, list) and langs else "English").strip() or "English"

    lang_slug = re.sub(r"[^a-zA-Z0-9]+", "_", detected_lang.lower()).strip("_")
    pkg: dict[str, Any] = {}
    loc_file = folder / f"localization_{lang_slug}.json"
    if loc_file.exists():
        try:
            loc_data = json.loads(loc_file.read_text(encoding="utf-8"))
            if isinstance(loc_data.get("youtube_packaging"), dict):
                pkg = loc_data["youtube_packaging"]
        except Exception:
            pass
    if not pkg and isinstance(sb.get("youtube_packaging"), dict):
        pkg = sb["youtube_packaging"]

    title = str(pkg.get("title") or sb.get("title") or folder.name).strip()[:100]
    tags_raw = pkg.get("tags") or []
    tags = [str(t).strip() for t in tags_raw if str(t).strip()]
    hashtags = " ".join(str(h).strip() for h in (pkg.get("hashtags") or []) if str(h).strip())
    desc = str(pkg.get("description") or "").strip()

    # Prefer full youtube_packaging_<lang>.txt or youtube_packaging.txt DESCRIPTION (contains Google Maps itinerary links!)
    for txt_cand in (folder / f"youtube_packaging_{lang_slug}.txt", folder / "youtube_packaging.txt"):
        if txt_cand.exists():
            try:
                raw_txt = txt_cand.read_text(encoding="utf-8")
                m_desc = re.search(r"DESCRIPTION:\s*\n(.*?)(?:\n\s*TAGS:|\n\s*HASHTAGS:|\n\s*PINNED COMMENT:|\Z)", raw_txt, re.S)
                if m_desc and m_desc.group(1).strip():
                    desc = m_desc.group(1).strip()
                    break
            except Exception:
                pass
    if hashtags and hashtags not in desc:
        desc = f"{desc}\n\n{hashtags}".strip()

    vtype = str(rs.get("video_type") or "documentary").lower()
    cat_id = "27" if vtype == "documentary" else ("10" if vtype in {"music_video", "dance", "concert", "jam_session", "psytrance", "devotional"} else "24")
    return {
        "language": detected_lang,
        "language_code": _lang_to_bcp47(detected_lang),
        "title": title,
        "description": desc[:5000],
        "tags": tags,
        "privacy_status": "private",
        "contains_synthetic_media": True,
        "made_for_kids": False,
        "category_id": cat_id,
    }


def _upload_to_youtube(
    user: dict[str, Any],
    channel_id: str,
    video_path: Path,
    *,
    title: str,
    description: str,
    tags: list[str],
    language: str,
    privacy_status: str = "private",
    contains_synthetic_media: bool = True,
    made_for_kids: bool = False,
    category_id: str = "27",
    thumbnail_path: Path | None = None,
) -> dict[str, Any]:
    """Upload a video directly to YouTube via Data API v3 (defaults to Private + AI/Synthetic Media disclosure)."""
    from google.auth.transport.requests import Request as GAuthRequest
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    cred_dir = _get_credentials_dir(user)
    tok_path = cred_dir / f"{channel_id}_token.json"
    if not tok_path.exists():
        raise HTTPException(
            status_code=400,
            detail="YouTube channel is not authorized yet. Go to Channels, upload your client_secret.json, and click 'Authorize OAuth'.",
        )
    creds = Credentials.from_authorized_user_file(str(tok_path), YOUTUBE_UPLOAD_SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(GAuthRequest())
        tok_path.write_text(creds.to_json(), encoding="utf-8")

    youtube = build("youtube", "v3", credentials=creds)
    lang_code = _lang_to_bcp47(language)
    body = {
        "snippet": {
            "title": (title or video_path.stem)[:100],
            "description": (description or "")[:5000],
            "tags": [t.strip() for t in tags if t.strip()][:30],
            "categoryId": str(category_id or "27"),
            "defaultLanguage": lang_code,
            "defaultAudioLanguage": lang_code,
        },
        "status": {
            "privacyStatus": privacy_status if privacy_status in {"private", "unlisted", "public"} else "private",
            "selfDeclaredMadeForKids": bool(made_for_kids),
            "containsSyntheticMedia": bool(contains_synthetic_media),
        },
    }
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=4 * 1024 * 1024, resumable=True)
    req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()

    video_id = str(resp.get("id") or "")
    thumb_uploaded = False
    if video_id and thumbnail_path and thumbnail_path.exists():
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/png"),
            ).execute()
            thumb_uploaded = True
        except Exception:
            pass
    return {
        "video_id": video_id,
        "video_url": f"https://youtu.be/{video_id}" if video_id else "",
        "studio_url": f"https://studio.youtube.com/video/{video_id}/edit" if video_id else "",
        "thumbnail_uploaded": thumb_uploaded,
    }


@app.post("/api/channels")
def api_add_channel(req: ChannelReq) -> dict[str, Any]:
    user, _ = _require_user()
    udb = _load_user_db(user)
    ch = {
        "id": f"{req.platform.lower()}-{int(time.time())}",
        "platform": req.platform.lower(),
        "name": req.name,
        "handle": req.handle,
        "language": req.language,
        "connected": True,
        "has_credentials": False,
        "credentials_filename": "",
        "oauth_authorized": False,
        "subscribers": 0,
    }
    udb.setdefault("channels", []).append(ch)
    _save_user_db(user, udb)
    return {"ok": True, "channel": ch}


@app.post("/api/channels/{channel_id}/credentials")
async def api_upload_channel_credentials(channel_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    """Upload OAuth client_secret.json (YouTube) or platform API credentials JSON for a channel."""
    user, _ = _require_user()
    udb = _load_user_db(user)
    raw = await file.read()
    try:
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("Credentials file must be a JSON object.")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid JSON credentials file: {exc}")

    cred_dir = _get_credentials_dir(user)
    dest = cred_dir / f"{channel_id}_credentials.json"
    dest.write_bytes(raw)
    # Remove any stale token when credentials are replaced
    (cred_dir / f"{channel_id}_token.json").unlink(missing_ok=True)

    target_ch = None
    for c in udb.get("channels") or []:
        if c.get("id") == channel_id:
            c["has_credentials"] = True
            c["credentials_filename"] = file.filename or "credentials.json"
            c["oauth_authorized"] = False
            target_ch = c
            break
    if not target_ch:
        raise HTTPException(status_code=404, detail="Channel not found")
    _save_user_db(user, udb)
    return {"ok": True, "channel": target_ch}


@app.post("/api/channels/{channel_id}/authorize")
def api_authorize_channel_oauth(channel_id: str) -> dict[str, Any]:
    """Launch Google OAuth consent flow in the local browser for a YouTube channel."""
    user, _ = _require_user()
    udb = _load_user_db(user)
    ch = next((c for c in (udb.get("channels") or []) if c.get("id") == channel_id), None)
    if not ch:
        raise HTTPException(status_code=404, detail="Channel not found")
    cred_dir = _get_credentials_dir(user)
    cred_file = cred_dir / f"{channel_id}_credentials.json"
    if not cred_file.exists():
        raise HTTPException(status_code=400, detail="Upload the YouTube OAuth client_secret.json credentials file first.")

    _OAUTH_STATUS[channel_id] = {"state": "pending", "error": ""}

    def _run_oauth() -> None:
        try:
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build

            flow = InstalledAppFlow.from_client_secrets_file(str(cred_file), YOUTUBE_UPLOAD_SCOPES)
            creds = flow.run_local_server(port=0, open_browser=True)
            tok_path = cred_dir / f"{channel_id}_token.json"
            tok_path.write_text(creds.to_json(), encoding="utf-8")

            # Fetch real channel title/handle if available
            yt_title, yt_handle = "", ""
            try:
                yt = build("youtube", "v3", credentials=creds)
                me = yt.channels().list(part="snippet", mine=True).execute()
                items = me.get("items") or []
                if items:
                    sn = items[0].get("snippet") or {}
                    yt_title = str(sn.get("title") or "")
                    yt_handle = str(sn.get("customUrl") or "")
            except Exception:
                pass

            udb_now = _load_user_db(user)
            for c_item in udb_now.get("channels") or []:
                if c_item.get("id") == channel_id:
                    c_item["oauth_authorized"] = True
                    c_item["connected"] = True
                    if yt_title and not c_item.get("name"):
                        c_item["name"] = yt_title
                    if yt_handle and not c_item.get("handle"):
                        c_item["handle"] = yt_handle
                    break
            _save_user_db(user, udb_now)
            _OAUTH_STATUS[channel_id] = {"state": "authorized", "error": ""}
        except Exception as exc:
            _OAUTH_STATUS[channel_id] = {"state": "error", "error": str(exc)}

    threading.Thread(target=_run_oauth, daemon=True).start()
    return {"ok": True, "state": "pending", "message": "Google OAuth browser window opened. Complete sign-in to connect your YouTube channel."}


@app.get("/api/channels/{channel_id}/auth-status")
def api_channel_auth_status(channel_id: str) -> dict[str, Any]:
    user, _ = _require_user()
    cred_dir = _get_credentials_dir(user)
    st = _OAUTH_STATUS.get(channel_id) or {}
    return {
        "has_credentials": (cred_dir / f"{channel_id}_credentials.json").exists(),
        "oauth_authorized": (cred_dir / f"{channel_id}_token.json").exists(),
        "state": st.get("state") or ("authorized" if (cred_dir / f"{channel_id}_token.json").exists() else "idle"),
        "error": st.get("error") or "",
    }


@app.delete("/api/channels/{channel_id}")
def api_delete_channel(channel_id: str) -> dict[str, Any]:
    user, _ = _require_user()
    udb = _load_user_db(user)
    udb["channels"] = [c for c in (udb.get("channels") or []) if c.get("id") != channel_id]
    _save_user_db(user, udb)
    cred_dir = _get_credentials_dir(user)
    (cred_dir / f"{channel_id}_credentials.json").unlink(missing_ok=True)
    (cred_dir / f"{channel_id}_token.json").unlink(missing_ok=True)
    return {"ok": True}


@app.post("/api/channels/{channel_id}/toggle")
def api_toggle_channel(channel_id: str) -> dict[str, Any]:
    user, _ = _require_user()
    udb = _load_user_db(user)
    for c in udb.get("channels") or []:
        if c.get("id") == channel_id:
            c["connected"] = not bool(c.get("connected", True))
            break
    _save_user_db(user, udb)
    return {"ok": True}


# ============================================================================
# REFERENCE LIBRARY (Reusable Cast & Character Assets + Tags + Upload)
# ============================================================================
def _get_ref_lib_dir(user: dict[str, Any]) -> Path:
    d = _get_user_root(user) / "reference_library"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sync_reference_library(user: dict[str, Any], user_root: Path, udb: dict[str, Any]) -> list[dict[str, Any]]:
    """Auto-index any generated char_*_sheet.png from user productions & webseries into reference_library."""
    items: list[dict[str, Any]] = list(udb.get("reference_library") or [])
    known_sources = {str(it.get("source_rel") or "") for it in items if it.get("source_rel")}
    ref_dir = _get_ref_lib_dir(user)
    changed = False

    # Scan production folders & webseries asset folders for char_*_sheet.png
    scan_dirs: list[tuple[Path, str]] = []
    if user_root.exists():
        for child in user_root.iterdir():
            if not child.is_dir() or child.name in ("cache", "reference_library", ".lumina_credentials"):
                continue
            if child.name in ("webseries", "series"):
                for s_dir in child.iterdir():
                    if s_dir.is_dir():
                        if (s_dir / "assets").is_dir():
                            scan_dirs.append((s_dir / "assets", s_dir.name))
                        for ep_dir in s_dir.iterdir():
                            if ep_dir.is_dir() and ep_dir.name != "assets":
                                scan_dirs.append((ep_dir, s_dir.name))
            else:
                scan_dirs.append((child, ""))

    for folder, series_hint in scan_dirs:
        sb: dict[str, Any] = {}
        rs: dict[str, Any] = {}
        if (folder / "storyboard.json").exists():
            try:
                sb = json.loads((folder / "storyboard.json").read_text(encoding="utf-8"))
            except Exception:
                pass
        if (folder / "run_settings.json").exists():
            try:
                rs = json.loads((folder / "run_settings.json").read_text(encoding="utf-8"))
            except Exception:
                pass
        chars = sb.get("characters") if isinstance(sb.get("characters"), list) else []
        webseries_name = str(rs.get("webseries") or series_hint or "").strip()
        vtype = str(rs.get("video_type") or "").strip()
        style = str(rs.get("style") or "").strip()

        for img in sorted(folder.glob("char_*_sheet.png")):
            if img.stat().st_size < 200:
                continue
            rel_src = img.relative_to(user_root).as_posix()
            if rel_src in known_sources:
                continue
            # Derive character name & metadata
            m_num = re.search(r"char_0*(\d+)_(.+)_sheet\.png$", img.name, re.I)
            raw_slug = m_num.group(2) if m_num else img.stem
            char_name = raw_slug.replace("_", " ").strip().title()
            char_desc = ""
            if m_num:
                idx = int(m_num.group(1)) - 1
                if 0 <= idx < len(chars) and isinstance(chars[idx], dict):
                    char_name = str(chars[idx].get("name") or char_name).strip()
                    char_desc = str(chars[idx].get("description") or chars[idx].get("appearance") or "").strip()

            tags: list[str] = []
            for t in (webseries_name, vtype, style):
                if t and t.lower() not in [x.lower() for x in tags]:
                    tags.append(t)
            blob = f"{char_name} {char_desc}".lower()
            if any(w in blob for w in ("woman", "female", "wife", "girl", "saree", "kurti")):
                tags.append("female")
            elif any(w in blob for w in ("man", "male", "husband", "boy", "kurta", "beard")):
                tags.append("male")

            item_id = f"ref_{int(time.time() * 1000)}_{len(items)}"
            dest_fname = f"{item_id}_{re.sub(r'[^a-zA-Z0-9._-]+', '_', img.name)}"
            try:
                shutil.copy2(img, ref_dir / dest_fname)
            except Exception:
                continue
            items.append(
                {
                    "id": item_id,
                    "name": char_name,
                    "webseries": webseries_name,
                    "tags": tags,
                    "description": char_desc[:280],
                    "filename": dest_fname,
                    "image_url": f"/api/reference-library/file/{dest_fname}",
                    "abs_path": str((ref_dir / dest_fname).resolve()),
                    "source_rel": rel_src,
                    "source": "auto",
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                }
            )
            known_sources.add(rel_src)
            changed = True

    # Filter out items whose underlying file no longer exists
    valid_items = [it for it in items if (ref_dir / str(it.get("filename") or "")).exists()]
    if changed or len(valid_items) != len(items):
        udb["reference_library"] = valid_items
        _save_user_db(user, udb)
    return valid_items


@app.get("/api/reference-library")
def api_list_reference_library() -> dict[str, Any]:
    user, user_root = _require_user()
    udb = _load_user_db(user)
    items = _sync_reference_library(user, user_root, udb)
    all_series = sorted({str(it.get("webseries") or "").strip() for it in items if str(it.get("webseries") or "").strip()})
    all_tags = sorted({str(t).strip() for it in items for t in (it.get("tags") or []) if str(t).strip()})
    return {"items": items, "webseries": all_series, "all_tags": all_tags}


@app.post("/api/reference-library/upload")
async def api_upload_reference_character(
    file: UploadFile = File(...),
    name: str = "",
    webseries: str = "",
    tags: str = "",
    description: str = "",
) -> dict[str, Any]:
    """Upload a character reference image with name, webseries, tags & description."""
    user, _ = _require_user()
    udb = _load_user_db(user)
    raw = await file.read()
    if not raw or len(raw) < 100:
        raise HTTPException(status_code=400, detail="Uploaded image file is empty.")
    ext = Path(file.filename or "char.png").suffix.lower()
    if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
        ext = ".png"
    clean_name = (name or Path(file.filename or "Character").stem).strip()
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", clean_name.lower()).strip("_") or "char"
    item_id = f"ref_{int(time.time() * 1000)}"
    dest_fname = f"{item_id}_{slug}{ext}"
    ref_dir = _get_ref_lib_dir(user)
    dest_path = ref_dir / dest_fname
    dest_path.write_bytes(raw)

    tag_list = [t.strip() for t in (tags or "").split(",") if t.strip()]
    ws = (webseries or "").strip()
    if ws and ws.lower() not in [t.lower() for t in tag_list]:
        tag_list.insert(0, ws)

    item = {
        "id": item_id,
        "name": clean_name,
        "webseries": ws,
        "tags": tag_list,
        "description": (description or "").strip()[:280],
        "filename": dest_fname,
        "image_url": f"/api/reference-library/file/{dest_fname}",
        "abs_path": str(dest_path.resolve()),
        "source_rel": "",
        "source": "upload",
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    udb.setdefault("reference_library", []).insert(0, item)
    _save_user_db(user, udb)
    return {"ok": True, "item": item}


@app.patch("/api/reference-library/{item_id}")
def api_update_reference_character(item_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    udb = _load_user_db(user)
    target = None
    for it in udb.get("reference_library") or []:
        if it.get("id") == item_id:
            if "name" in payload and str(payload["name"]).strip():
                it["name"] = str(payload["name"]).strip()
            if "webseries" in payload:
                it["webseries"] = str(payload["webseries"] or "").strip()
            if "description" in payload:
                it["description"] = str(payload["description"] or "").strip()[:280]
            if "tags" in payload:
                raw_t = payload["tags"]
                it["tags"] = [t.strip() for t in (raw_t.split(",") if isinstance(raw_t, str) else raw_t) if str(t).strip()]
            target = it
            break
    if not target:
        raise HTTPException(status_code=404, detail="Reference character not found")
    _save_user_db(user, udb)
    return {"ok": True, "item": target}


@app.delete("/api/reference-library/{item_id}")
def api_delete_reference_character(item_id: str) -> dict[str, Any]:
    user, _ = _require_user()
    udb = _load_user_db(user)
    ref_dir = _get_ref_lib_dir(user)
    kept = []
    for it in udb.get("reference_library") or []:
        if it.get("id") == item_id:
            fname = str(it.get("filename") or "")
            if fname:
                (ref_dir / fname).unlink(missing_ok=True)
        else:
            kept.append(it)
    udb["reference_library"] = kept
    _save_user_db(user, udb)
    return {"ok": True}


@app.get("/api/reference-library/file/{filename}")
def api_serve_reference_file(filename: str) -> FileResponse:
    user, _ = _require_user()
    ref_dir = _get_ref_lib_dir(user)
    target = (ref_dir / Path(filename).name).resolve()
    if ref_dir not in target.parents or not target.exists():
        raise HTTPException(status_code=404, detail="Reference image not found")
    return FileResponse(target)


@app.post("/api/productions/{prod_id:path}/cast/generate-variations")
def api_generate_cast_variations(prod_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate 3 distinct character turnaround sheet variations (default: Z-Image on Vast.ai GPU)
    so the user can audition & choose their favorite look before generating keyframes/videos."""
    import base64
    import random

    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")

    char_index = int(payload.get("char_index") or 1)
    char_name = str(payload.get("char_name") or f"Character {char_index}").strip()
    char_desc = str(payload.get("description") or "").strip()
    model = str(payload.get("model") or "zimage").strip().lower()
    tweak = str(payload.get("tweak") or "").strip()
    count = max(1, min(3, int(payload.get("count") or 3)))
    cslug = re.sub(r"[^a-zA-Z0-9]+", "_", char_name.lower()).strip("_") or f"char_{char_index}"

    sb: dict[str, Any] = {}
    rs: dict[str, Any] = {}
    if (folder / "storyboard.json").exists():
        try:
            sb = json.loads((folder / "storyboard.json").read_text(encoding="utf-8"))
        except Exception:
            pass
    if (folder / "run_settings.json").exists():
        try:
            rs = json.loads((folder / "run_settings.json").read_text(encoding="utf-8"))
        except Exception:
            pass
    style = str(rs.get("style") or sb.get("style") or "realistic").strip()
    style_desc = "photorealistic cinematic film still, natural skin texture, sharp focus" if style == "realistic" else f"{style} style"

    prompt = (
        f"Clean professional character turnaround sheet of {char_name}: {char_desc}. "
        + (f"{tweak}. " if tweak else "")
        + f"3-view studio reference sheet (front full-body, 3/4 portrait, side profile) on a plain neutral light-gray studio backdrop, "
        f"even soft studio lighting, plain everyday neutral clothing, consistent face and proportions across all 3 views, {style_desc}."
    )

    generated: list[dict[str, Any]] = []
    if model == "gemini":
        cfg = load_config(DEFAULT_CONFIG_PATH)
        gemini_key = os.environ.get("GEMINI_API_KEY", "").strip() or str((cfg.get("llm") or {}).get("gemini_api_key") or "").strip()
        if not gemini_key:
            raise HTTPException(status_code=400, detail="Gemini API key not configured in config.toml.")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-image:generateContent?key={gemini_key}"
        for v_num in range(1, count + 1):
            v_prompt = f"{prompt} Casting variation {v_num}: distinct natural facial features and subtle expression."
            body = {
                "contents": [{"parts": [{"text": v_prompt}]}],
                "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "16:9"}},
            }
            req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=90) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for part in (data.get("candidates") or [{}])[0].get("content", {}).get("parts", []):
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data"):
                    dest = folder / f"char_{char_index:02d}_{cslug}_var_{v_num}.png"
                    dest.write_bytes(base64.b64decode(inline["data"]))
                    generated.append({"var_num": v_num, "name": dest.name, "url": f"/api/media/{prod_id}/{dest.name}?t={int(time.time())}"})
                    break
    else:
        gpu_st = api_gpu_status()
        if not gpu_st.get("online") or not gpu_st.get("url"):
            raise HTTPException(
                status_code=503,
                detail="Vast.ai GPU API is offline. Start an instance (`vast.bat prod provision`) or switch model to Gemini.",
            )
        api_url = str(gpu_st["url"]).rstrip("/")
        for v_num in range(1, count + 1):
            seed = random.randint(1000, 999999)
            body = {
                "model": model if model in {"zimage", "flux", "qwen"} else "zimage",
                "prompt": prompt,
                "width": 1344,
                "height": 768,
                "seed": seed,
            }
            req = urllib.request.Request(
                f"{api_url}/images/generate",
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=120) as resp:
                img_bytes = resp.read()
            if img_bytes and len(img_bytes) > 500:
                dest = folder / f"char_{char_index:02d}_{cslug}_var_{v_num}.png"
                dest.write_bytes(img_bytes)
                generated.append({"var_num": v_num, "name": dest.name, "url": f"/api/media/{prod_id}/{dest.name}?t={int(time.time())}"})

    if not generated:
        raise HTTPException(status_code=500, detail="No variations were generated.")
    return {"ok": True, "variations": generated}


@app.post("/api/productions/{prod_id:path}/cast/select-variation")
def api_select_cast_variation(prod_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Promote one of the 3 audition variations to the active char_XX_<slug>_sheet.png and sync to Reference Library."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")

    char_index = int(payload.get("char_index") or 1)
    char_name = str(payload.get("char_name") or f"Character {char_index}").strip()
    var_fname = Path(str(payload.get("variation_filename") or "")).name
    cslug = re.sub(r"[^a-zA-Z0-9]+", "_", char_name.lower()).strip("_") or f"char_{char_index}"

    src = (folder / var_fname).resolve()
    if folder not in src.parents or not src.exists():
        raise HTTPException(status_code=404, detail=f"Variation not found: {var_fname}")

    active_dest = folder / f"char_{char_index:02d}_{cslug}_sheet.png"
    shutil.copy2(src, active_dest)

    # If this production belongs to a webseries, also update its shared series/assets/ cast sheet
    if (folder / "run_settings.json").exists():
        try:
            rs = json.loads((folder / "run_settings.json").read_text(encoding="utf-8"))
            ws = str(rs.get("webseries") or "").strip()
            if ws:
                ws_slug = re.sub(r"[^a-zA-Z0-9]+", "_", ws.lower()).strip("_")
                for s_base in (user_root / "series" / ws_slug / "assets", user_root / "webseries" / ws_slug / "assets"):
                    if s_base.parent.exists():
                        s_base.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, s_base / active_dest.name)
        except Exception:
            pass

    # Sync/refresh into Reference Library so the selected actor is immediately reusable
    udb = _load_user_db(user)
    rel_src = active_dest.relative_to(user_root).as_posix()
    ref_dir = _get_ref_lib_dir(user)
    updated_existing = False
    for it in udb.get("reference_library") or []:
        if it.get("source_rel") == rel_src:
            shutil.copy2(active_dest, ref_dir / str(it["filename"]))
            updated_existing = True
            break
    if not updated_existing:
        _sync_reference_library(user, user_root, udb)
    else:
        _save_user_db(user, udb)

    return {
        "ok": True,
        "active_sheet": {"name": active_dest.name, "url": f"/api/media/{prod_id}/{active_dest.name}?t={int(time.time())}"},
    }


@app.post("/api/productions/{prod_id:path}/publish-artifact")
def api_publish_artifact(prod_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Publish a specific final artifact (e.g. final_story_telugu_with_bgm.mp4) to selected channel(s).

    For OAuth-authorized YouTube channels, uploads via YouTube Data API v3 as PRIVATE first with
    title, description, tags, AI/synthetic media disclosure (containsSyntheticMedia), and language set.
    """
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")

    udb = _load_user_db(user)
    artifact = str(payload.get("artifact") or "").strip()
    channel_ids = payload.get("channel_ids") or []
    if not artifact or not channel_ids:
        raise HTTPException(status_code=400, detail="Select both an artifact and at least one channel.")
    video_path = (folder / artifact).resolve()
    if not video_path.exists() or folder not in video_path.parents:
        raise HTTPException(status_code=404, detail=f"Artifact not found: {artifact}")

    title = str(payload.get("title") or folder.name).strip()
    description = str(payload.get("description") or "").strip()
    raw_tags = payload.get("tags") or []
    if isinstance(raw_tags, str):
        tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
    else:
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]
    language = str(payload.get("language") or "English").strip()
    privacy_status = str(payload.get("privacy_status") or "private").strip().lower()
    if privacy_status not in {"private", "unlisted", "public"}:
        privacy_status = "private"
    contains_synthetic_media = bool(payload.get("contains_synthetic_media", True))
    made_for_kids = bool(payload.get("made_for_kids", False))
    category_id = str(payload.get("category_id") or "27").strip()

    lang_slug = re.sub(r"[^a-zA-Z0-9]+", "_", language.lower()).strip("_")
    thumb_path = folder / f"thumbnail_{lang_slug}.png"
    if not thumb_path.exists():
        thumb_path = folder / "thumbnail.png"

    ch_map = {c["id"]: c for c in (udb.get("channels") or [])}
    pub = udb.setdefault("published", {})
    rec = pub.setdefault(prod_id, {"published": True, "platforms": [], "deliveries": []})
    rec["published"] = True
    rec["published_at"] = datetime.now().isoformat(timespec="seconds")

    results: list[dict[str, Any]] = []
    for cid in channel_ids:
        ch = ch_map.get(cid)
        if not ch:
            continue
        upload_meta: dict[str, Any] = {}
        upload_mode = "queued"
        if ch["platform"] == "youtube":
            tok_file = _get_credentials_dir(user) / f"{cid}_token.json"
            if tok_file.exists():
                upload_meta = _upload_to_youtube(
                    user,
                    cid,
                    video_path,
                    title=title,
                    description=description,
                    tags=tags,
                    language=language,
                    privacy_status=privacy_status,
                    contains_synthetic_media=contains_synthetic_media,
                    made_for_kids=made_for_kids,
                    category_id=category_id,
                    thumbnail_path=thumb_path if thumb_path.exists() else None,
                )
                upload_mode = "youtube_api"
            else:
                raise HTTPException(
                    status_code=400,
                    detail=f"YouTube channel '{ch['name']}' needs OAuth authorization first. Go to Channels -> upload client_secret.json -> Authorize OAuth.",
                )

        if ch["platform"] not in rec["platforms"]:
            rec["platforms"].append(ch["platform"])
        delivery = {
            "artifact": artifact,
            "channel_id": cid,
            "channel_name": ch["name"],
            "platform": ch["platform"],
            "language": language or ch.get("language", "English"),
            "privacy_status": privacy_status,
            "contains_synthetic_media": contains_synthetic_media,
            "title": title,
            "upload_mode": upload_mode,
            "video_id": upload_meta.get("video_id", ""),
            "video_url": upload_meta.get("video_url", ""),
            "studio_url": upload_meta.get("studio_url", ""),
            "published_at": datetime.now().isoformat(timespec="seconds"),
        }
        rec["deliveries"].append(delivery)
        results.append(delivery)

    _save_user_db(user, udb)
    return {"ok": True, "record": rec, "deliveries": results}


@app.post("/api/productions/{prod_id:path}/publish")
def api_toggle_publish(prod_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    udb = _load_user_db(user)
    pub = udb.setdefault("published", {})
    pub[prod_id] = {
        "published": bool(payload.get("published", True)),
        "platforms": payload.get("platforms", ["youtube"]),
        "published_at": datetime.now().isoformat(timespec="seconds"),
    }
    _save_user_db(user, udb)
    return {"ok": True, "record": pub[prod_id]}


@app.post("/api/productions/create")
def api_create_production(req: CreateProductionReq) -> dict[str, Any]:
    user, user_root = _require_user()
    job_id = f"job_{int(time.time() * 1000)}"
    cmd = [sys.executable, str(SCRIPTS_DIR / "create_story.py"), "--dest", str(user_root)]

    if req.webseries.strip():
        cmd += ["--webseries", req.webseries.strip()]
    else:
        cmd += ["--type", req.video_type]

    if req.video_type == "documentary" and req.doc_mode:
        cmd += ["--doc-mode", req.doc_mode]
    if req.theme.strip():
        cmd += ["--theme", req.theme.strip()]
    if req.languages:
        cmd += ["--language", ",".join(req.languages)]
    if req.native_script:
        cmd.append("--native-script")
    eff_res = req.resolution
    eff_img_be = req.image_backend.strip()
    if str(req.studio_mode or "prod").strip().lower() == "test":
        if not eff_img_be:
            eff_img_be = "zimage"
        if eff_res == "1080p":
            eff_res = "720p"
    cmd += ["--format", req.video_format, "--resolution", eff_res]
    if req.total_duration:
        cmd += ["--total-duration", str(req.total_duration)]
    if req.style:
        cmd += ["--style", req.style]
    if req.continent.strip():
        cmd += ["--continent", req.continent.strip()]
    if req.region.strip():
        cmd += ["--region", req.region.strip()]
    if req.country.strip():
        cmd += ["--country", req.country.strip()]
    if req.city.strip():
        cmd += ["--city", req.city.strip()]
    if req.days:
        cmd += ["--days", str(req.days)]
    if req.itinerary_type.strip():
        cmd += ["--itinerary-type", req.itinerary_type.strip()]
    if req.suno:
        cmd.append("--suno")
    elif req.suno_bgm:
        cmd.append("--suno-bgm")
    if req.suno_tags.strip():
        cmd += ["--suno-tags", req.suno_tags.strip()]
    if req.video_type == "documentary":
        cmd += ["--narrator", req.narrator, "--tts-narrator", req.tts_narrator, "--map-style", req.map_style, "--map-overlay", req.map_overlay]
    if req.tts_dialogue is True:
        cmd.append("--tts-dialogue")
    elif req.tts_dialogue is False:
        cmd.append("--no-tts-dialogue")
    if req.character_mode == "reuse" and req.ref_character_ids:
        udb_ref = _load_user_db(user)
        ref_items = _sync_reference_library(user, user_root, udb_ref)
        ref_map = {it["id"]: it for it in ref_items}
        ref_dir = _get_ref_lib_dir(user)
        for cid in req.ref_character_ids:
            it = ref_map.get(cid)
            if not it:
                continue
            fpath = Path(it.get("abs_path") or (ref_dir / str(it.get("filename") or "")))
            if fpath.exists():
                cmd += ["--char", f"{it['name']}={fpath}"]
    if eff_img_be:
        cmd += ["--image-backend", eff_img_be]
    if req.edit_backend_image.strip():
        cmd += ["--edit-backend-image", req.edit_backend_image.strip()]
    if req.upscale and req.upscale != "none":
        cmd += ["--upscale", req.upscale]
    if req.video_format == "long" and req.create_short:
        cmd.append("--create-short")

    with _JOBS_LOCK:
        _ACTIVE_JOBS[job_id] = {
            "job_id": job_id,
            "user_email": str(user.get("email") or "").lower(),
            "title": req.theme.strip()[:52] or req.webseries.strip() or f"{req.video_type.title()} ({req.doc_mode})",
            "video_type": req.video_type,
            "suno": req.suno or req.suno_bgm,
            "cmd": cmd,
            "status": "running",
            "started_ts": time.time(),
            "story_dir": "",
            "logs": [f"Launched Lumina Studio job {job_id}"],
            "error": None,
        }

    t = threading.Thread(target=_run_production_thread, args=(job_id, cmd), daemon=True)
    t.start()
    return {"ok": True, "job_id": job_id}


def _launch_resume_job(user: dict[str, Any], folder: Path, extra_flags: list[str] | None = None, label: str = "") -> str:
    job_id = f"job_{int(time.time() * 1000)}"
    cmd = [sys.executable, str(SCRIPTS_DIR / "create_story.py"), "--resume", str(folder)]
    if extra_flags:
        cmd.extend(extra_flags)
    with _JOBS_LOCK:
        _ACTIVE_JOBS[job_id] = {
            "job_id": job_id,
            "user_email": str(user.get("email") or "").lower(),
            "title": label or folder.name,
            "video_type": "resume",
            "suno": False,
            "cmd": cmd,
            "status": "running",
            "started_ts": time.time(),
            "story_dir": str(folder),
            "logs": [f"Running idempotent resume on {folder.name} {' '.join(extra_flags or [])}".strip()],
            "error": None,
        }
    threading.Thread(target=_run_production_thread, args=(job_id, cmd), daemon=True).start()
    return job_id


@app.post("/api/productions/{prod_id:path}/resume")
def api_resume_production(prod_id: str) -> dict[str, Any]:
    """Resume an existing production idempotently from any incomplete or failed step."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    return {"ok": True, "job_id": _launch_resume_job(user, folder)}


@app.post("/api/productions/{prod_id:path}/restart")
def api_restart_production(prod_id: str) -> dict[str, Any]:
    """Clear rendered MP4s & final cuts for a production and re-run cleanly from storyboard."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    for mp4_f in folder.glob("*.mp4"):
        mp4_f.unlink(missing_ok=True)
    return {"ok": True, "job_id": _launch_resume_job(user, folder, label=f"Restart: {folder.name}")}


@app.post("/api/productions/{prod_id:path}/reassemble")
def api_reassemble_final(prod_id: str) -> dict[str, Any]:
    """Delete ONLY final_story*.mp4 and run idempotent --resume to recreate final assembly + BGM + localizations."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    for fin in list(folder.glob("final_story*.mp4")) + list(folder.glob("final_short*.mp4")):
        fin.unlink(missing_ok=True)
    return {"ok": True, "job_id": _launch_resume_job(user, folder, label=f"Reassemble: {folder.name}")}


@app.delete("/api/productions/{prod_id:path}")
def api_delete_production(prod_id: str) -> dict[str, Any]:
    """Permanently delete a production folder and all its artifacts for the signed-in user."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    if folder.name in {"cache", "reference_library", ".lumina_credentials", "webseries", "series"}:
        raise HTTPException(status_code=400, detail="Cannot delete protected studio folder.")

    # Stop any running job targeting this folder
    with _JOBS_LOCK:
        for jid, job in list(_ACTIVE_JOBS.items()):
            if job.get("story_dir") == str(folder) and job.get("status") == "running":
                job["status"] = "stopped"
                if STORY_WORKER_URL:
                    try:
                        req = urllib.request.Request(f"{STORY_WORKER_URL}/jobs/{jid}/stop", method="POST")
                        with urllib.request.urlopen(req, timeout=4):
                            pass
                    except Exception:
                        pass

    shutil.rmtree(folder, ignore_errors=False)
    udb = _load_user_db(user)
    if isinstance(udb.get("published"), dict):
        udb["published"].pop(prod_id, None)
    _save_user_db(user, udb)
    return {"ok": True, "deleted": prod_id}


@app.post("/api/productions/{prod_id:path}/regenerate-artifact")
def api_regenerate_artifact(prod_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Delete ONE specific artifact (image, mp4, map, bgm, or narration mp3) and optionally regenerate it
    with a chosen model, chain mode, and prompt/motion tweak."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    filename = Path(str(payload.get("filename") or "")).name
    model_choice = str(payload.get("model") or "").strip().lower()
    tweak = str(payload.get("tweak") or "").strip()
    chain_mode = str(payload.get("chain_mode") or "").strip().lower()
    delete_only = bool(payload.get("delete_only", False))
    if not filename:
        raise HTTPException(status_code=400, detail="Missing artifact filename")
    target = (folder / filename).resolve()
    if folder not in target.parents or not target.exists():
        raise HTTPException(status_code=404, detail=f"Artifact not found: {filename}")
    target.unlink(missing_ok=True)

    # Clear stale final_story*.mp4 when any video/audio/thumbnail changes
    if filename.endswith((".mp4", ".mp3")) or filename.startswith("thumbnail"):
        for fin in folder.glob("final_story*.mp4"):
            fin.unlink(missing_ok=True)

    if delete_only:
        return {"ok": True, "deleted": filename}

    # Apply optional user prompt/motion tweak directly to that scene in storyboard.json
    if tweak and (folder / "storyboard.json").exists():
        m_sc = re.search(r"scene_(\d+)", filename)
        if m_sc:
            sc_num = int(m_sc.group(1))
            try:
                sb_path = folder / "storyboard.json"
                sb = json.loads(sb_path.read_text(encoding="utf-8"))
                for sc in sb.get("scenes") or []:
                    if int(sc.get("scene_number", -1)) == sc_num:
                        field = "keyframe_prompt" if filename.endswith(".png") else "prompt"
                        base_p = str(sc.get(field) or "").strip()
                        if tweak not in base_p:
                            sc[field] = f"{base_p.rstrip('.')} {tweak}.".strip()
                        break
                sb_path.write_text(json.dumps(sb, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            except Exception:
                pass

    # Map clicked model pill / dropdown -> exact CLI override flags
    extra_flags: list[str] = []
    if model_choice in ("gemini", "flux", "zimage", "qwen", "openai"):
        extra_flags += ["--image-backend", model_choice]
        if model_choice in ("flux", "qwen", "gemini", "openai"):
            extra_flags += ["--edit-backend-image", model_choice]
    elif model_choice == "ltx-1080p":
        extra_flags += ["--model", "ltx-2.5", "--resolution", "1080p"]
    elif model_choice == "ltx-720p":
        extra_flags += ["--model", "ltx-2.5", "--resolution", "720p"]
    elif model_choice in ("sonic-v4-5", "sonic-v5"):
        extra_flags += ["--suno-model", model_choice, "--fresh-bgm"]
    elif model_choice == "edge-female":
        extra_flags += ["--tts-narrator", "edge", "--narrator", "female"]
    elif model_choice == "edge-male":
        extra_flags += ["--tts-narrator", "edge", "--narrator", "male"]
    elif model_choice in ("dark", "voyager"):
        extra_flags += ["--map-style", model_choice]

    if chain_mode == "on":
        extra_flags.append("--chain-frames")
    elif chain_mode == "off":
        extra_flags.append("--no-chain-frames")

    lbl = f"Regen {filename}" + (f" ({model_choice})" if model_choice else "")
    return {"ok": True, "job_id": _launch_resume_job(user, folder, extra_flags=extra_flags, label=lbl)}


@app.post("/api/workflow/job/{job_id}/stop")
def api_stop_job(job_id: str) -> dict[str, Any]:
    user, _ = _require_user()
    with _JOBS_LOCK:
        job = _ACTIVE_JOBS.get(job_id)
        if not job or str(job.get("user_email") or "").lower() != str(user.get("email") or "").lower():
            raise HTTPException(status_code=404, detail="Job not found")
        pid = job.get("pid")
        job["status"] = "stopped"
    if STORY_WORKER_URL:
        try:
            req = urllib.request.Request(f"{STORY_WORKER_URL}/jobs/{job_id}/stop", method="POST")
            with urllib.request.urlopen(req, timeout=5):
                pass
        except Exception:
            pass
    elif pid:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, check=False)
            else:
                os.kill(int(pid), 15)
        except Exception:
            pass
    return {"ok": True}


@app.get("/api/workflow/job/{job_id}")
def api_workflow_by_job(job_id: str) -> dict[str, Any]:
    user, user_root = _require_user()
    with _JOBS_LOCK:
        job = _ACTIVE_JOBS.get(job_id)
    if not job or str(job.get("user_email") or "").lower() != str(user.get("email") or "").lower():
        raise HTTPException(status_code=404, detail="Job not found")
    folder = Path(job["story_dir"]) if job.get("story_dir") else Path("__pending__")
    return _build_workflow_snapshot(folder, user_root, job=job)


@app.get("/api/workflow/production/{prod_id:path}")
def api_workflow_by_production(prod_id: str) -> dict[str, Any]:
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    matched_job = next((j for j in _ACTIVE_JOBS.values() if j.get("story_dir") == str(folder)), None)
    return _build_workflow_snapshot(folder, user_root, job=matched_job)


@app.get("/api/timeline/{prod_id:path}")
def api_get_timeline(prod_id: str) -> dict[str, Any]:
    _, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")

    sb: dict[str, Any] = {}
    if (folder / "storyboard.json").exists():
        sb = json.loads((folder / "storyboard.json").read_text(encoding="utf-8"))

    video_clips: list[dict[str, Any]] = []
    # Interleave maps & scenes if map clips exist
    scene_mp4s = sorted(
        p for p in folder.glob("scene_*.mp4")
        if p.stat().st_size > 0 and not re.search(r"_(telugu|hindi|english|tamil|spanish|french|japanese)\.mp4$", p.name)
    )
    map_mp4s = sorted(p for p in folder.glob("map_*.mp4") if p.stat().st_size > 0)
    ordered_clips: list[Path] = []
    for idx, sc_p in enumerate(scene_mp4s):
        if idx < len(map_mp4s):
            ordered_clips.append(map_mp4s[idx])
        ordered_clips.append(sc_p)

    cursor = 0.0
    for idx, clip_p in enumerate(ordered_clips):
        dur = _probe_media_duration(clip_p) or 5.0
        kind = "map" if clip_p.name.startswith("map_") else "scene"
        video_clips.append(
            {
                "id": f"clip_{idx}",
                "name": clip_p.name,
                "kind": kind,
                "url": f"/api/media/{prod_id}/{clip_p.name}",
                "start": round(cursor, 2),
                "duration": dur,
                "trim_start": 0.0,
                "trim_end": dur,
                "speed": 1.0,
                "volume": 1.0,
                "transition": "cut",
            }
        )
        cursor += dur

    audio_tracks = []
    for aud_p in sorted(list(folder.glob("bgm*.mp3")) + list(folder.glob("song*.mp3")) + list(folder.glob("scene_*_narration*.mp3"))):
        if aud_p.stat().st_size > 0:
            audio_tracks.append(
                {
                    "name": aud_p.name,
                    "kind": "bgm" if aud_p.name.startswith("bgm") else ("song" if aud_p.name.startswith("song") else "narration"),
                    "url": f"/api/media/{prod_id}/{aud_p.name}",
                    "duration": _probe_media_duration(aud_p),
                }
            )

    finals = [
        {"name": f.name, "url": f"/api/media/{prod_id}/{f.name}", "duration": _probe_media_duration(f)}
        for f in sorted(folder.glob("final_story*.mp4"))
        if f.stat().st_size > 0
    ]

    return {
        "id": prod_id,
        "title": str(sb.get("title") or folder.name),
        "format": str(sb.get("format") or "short"),
        "thumbnail_hook": str(sb.get("thumbnail_hook") or ""),
        "clips": video_clips,
        "audio_tracks": audio_tracks,
        "finals": finals,
        "total_duration": round(cursor, 2),
    }


@app.post("/api/timeline/{prod_id:path}/export")
def api_export_timeline(prod_id: str, req: TimelineExportReq) -> dict[str, Any]:
    _, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    ff = _find_ffmpeg()
    if not ff:
        raise HTTPException(status_code=500, detail="Local ffmpeg not found")
    if not req.clips:
        raise HTTPException(status_code=400, detail="No clips on timeline")

    tmp_clips: list[Path] = []
    try:
        for idx, c in enumerate(req.clips):
            src = folder / str(c["name"])
            if not src.exists():
                continue
            t_start = max(0.0, float(c.get("trim_start", 0.0)))
            t_end = float(c.get("trim_end", c.get("duration", 5.0)))
            spd = max(0.5, min(2.0, float(c.get("speed", 1.0))))
            vol = max(0.0, min(2.0, float(c.get("volume", 1.0))))
            dur = max(0.2, t_end - t_start)
            out_seg = folder / f"_tl_seg_{idx:02d}.mp4"
            vf = f"setpts=PTS/{spd:.3f}"
            af = f"atempo={spd:.3f},volume={vol:.3f}"
            subprocess.run(
                [
                    ff, "-y", "-loglevel", "error",
                    "-ss", f"{t_start:.3f}", "-i", str(src), "-t", f"{dur:.3f}",
                    "-vf", vf, "-af", af,
                    "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                    str(out_seg),
                ],
                check=True,
                capture_output=True,
            )
            tmp_clips.append(out_seg)

        if not tmp_clips:
            raise HTTPException(status_code=400, detail="No valid clips to export")

        concat_txt = folder / "_tl_concat.txt"
        concat_txt.write_text("\n".join(f"file '{p.resolve().as_posix()}'" for p in tmp_clips) + "\n", encoding="utf-8")
        safe_name = re.sub(r"[^a-zA-Z0-9_.-]+", "_", req.output_name.strip() or "final_story_edited.mp4")
        if not safe_name.endswith(".mp4"):
            safe_name += ".mp4"
        out_path = folder / safe_name
        raw_out = folder / "_tl_stitched.mp4"
        subprocess.run(
            [ff, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(raw_out)],
            check=True,
            capture_output=True,
        )

        if req.bgm_file and (folder / req.bgm_file).exists():
            bgm_p = folder / req.bgm_file
            fc = (
                f"[1:a]volume={req.bgm_volume:.3f}[bgm];"
                "[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
            )
            subprocess.run(
                [
                    ff, "-y", "-loglevel", "error",
                    "-i", str(raw_out), "-stream_loop", "-1", "-i", str(bgm_p),
                    "-filter_complex", fc, "-map", "0:v:0", "-map", "[aout]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
                    str(out_path),
                ],
                check=True,
                capture_output=True,
            )
            raw_out.unlink(missing_ok=True)
        else:
            raw_out.replace(out_path)

        return {"ok": True, "file": out_path.name, "url": f"/api/media/{prod_id}/{out_path.name}"}
    finally:
        for p in tmp_clips:
            p.unlink(missing_ok=True)
        (folder / "_tl_concat.txt").unlink(missing_ok=True)


@app.get("/api/media/{file_path:path}")
def api_media(file_path: str) -> FileResponse:
    _, user_root = _require_user()
    full = (user_root / file_path).resolve()
    if not full.exists() or not full.is_file() or user_root not in full.parents:
        raise HTTPException(status_code=404, detail="Media file not found")
    return FileResponse(full)


if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    idx = WEB_DIR / "index.html"
    if not idx.exists():
        return HTMLResponse("<h1>Lumina Studio UI not found</h1>", status_code=404)
    return HTMLResponse(idx.read_text(encoding="utf-8"))


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("LUMINA_PORT", "8765"))
    print(f"Starting Lumina Studio on http://127.0.0.1:{port} ...")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
