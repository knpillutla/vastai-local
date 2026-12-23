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

import contextvars
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

STUDIO_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = STUDIO_DIR.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
WEB_DIR = STUDIO_DIR / "web"

sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(PROJECT_ROOT))
import prompt_loader  # noqa: E402
from studio import db as pg_db  # noqa: E402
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
_CURRENT_SESSION_ID: contextvars.ContextVar[str] = contextvars.ContextVar("_CURRENT_SESSION_ID", default="")


@app.middleware("http")
async def _session_cookie_middleware(request: Request, call_next):
    token = _CURRENT_SESSION_ID.set(request.cookies.get("lumina_session", ""))
    try:
        return await call_next(request)
    finally:
        _CURRENT_SESSION_ID.reset(token)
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
    # 1. PostgreSQL user_sessions (single source of truth for multi-user SaaS sessions)
    try:
        sid = _CURRENT_SESSION_ID.get("")
        if sid:
            sess = pg_db.get_session(sid)
            if sess:
                return {
                    "email": sess["user_email"],
                    "slug": sess["slug"],
                    "name": sess["name"] or sess["user_email"].split("@")[0].title(),
                    "plan": sess["plan"] or "Pro Creator",
                    "provider": sess["provider"] or "google",
                    "session_id": sess["session_id"],
                }
        latest = pg_db.get_latest_active_user()
        if latest:
            return latest
    except Exception:
        pass
    # 2. Fallback to local JSON only if PostgreSQL is offline or has no sessions yet
    db = _load_db()
    u = db.get("user")
    return u if isinstance(u, dict) and u.get("email") else None


def _get_user_root(user: dict[str, Any]) -> Path:
    root = STORIES_ROOT / "users" / _user_slug(str(user.get("email") or ""))
    root.mkdir(parents=True, exist_ok=True)
    return root


def _load_user_db(user: dict[str, Any]) -> dict[str, Any]:
    email = str(user.get("email") or "").strip().lower()
    # Read channels & published map directly from PostgreSQL when available
    try:
        if email and pg_db.init_db():
            pg_channels = pg_db.list_channels(email)
            pg_pub = pg_db.get_published_map(email)
            if pg_channels or pg_pub:
                return {"channels": pg_channels, "published": pg_pub}
            # One-time backfill from legacy user_db.json if Postgres has 0 channels for this user
            u_db_path = _get_user_root(user) / "cache" / "user_db.json"
            if u_db_path.exists():
                legacy = json.loads(u_db_path.read_text(encoding="utf-8"))
                ch_list = legacy.get("channels") if isinstance(legacy.get("channels"), list) else []
                if ch_list:
                    pg_db.upsert_user(email, _user_slug(email), str(user.get("name") or ""), str(user.get("plan") or "Pro Creator"), str(user.get("provider") or "google"))
                    pg_db.sync_channels(email, ch_list)
                    return {"channels": pg_db.list_channels(email), "published": pg_pub}
    except Exception:
        pass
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
    try:
        email = str(user.get("email") or "").strip().lower()
        if email:
            pg_db.upsert_user(email, _user_slug(email), str(user.get("name") or ""), str(user.get("plan") or "Pro Creator"), str(user.get("provider") or "google"))
            if isinstance(udb.get("channels"), list):
                pg_db.sync_channels(email, udb["channels"])
    except Exception:
        pass


def _require_user() -> tuple[dict[str, Any], Path]:
    user = _get_current_user()
    if not user:
        raise HTTPException(status_code=401, detail="Sign in with Google required to access Lumina Studio.")
    return user, _get_user_root(user)


_LAST_PG_DISK_SYNC: dict[str, float] = {}
_PG_SYNC_IN_FLIGHT: set[str] = set()
_STAGE_START_TS: dict[tuple[str, str], float] = {}
_SHOT_START_TS: dict[tuple[str, str, int], float] = {}


def _discover_productions(user: dict[str, Any], force_sync: bool = False) -> list[dict[str, Any]]:
    """Return productions directly from PostgreSQL (fast path ~15ms) while syncing disk changes asynchronously."""
    email = str(user.get("email") or "").strip().lower()
    now_ts = time.time()
    if email and not force_sync:
        try:
            pg_rows = pg_db.list_productions(email)
            if pg_rows:
                # Overlay live running status & elapsed time from _ACTIVE_JOBS immediately
                with _JOBS_LOCK:
                    running_by_dir = {
                        str(j.get("story_dir") or ""): j
                        for j in _ACTIVE_JOBS.values()
                        if j.get("status") == "running" and j.get("story_dir")
                    }
                for pr in pg_rows:
                    rj = running_by_dir.get(str(pr.get("folder") or ""))
                    if rj:
                        pr["status"] = "in_progress"
                        if rj.get("started_ts"):
                            pr["process_sec"] = max(0.0, round(now_ts - float(rj["started_ts"]), 1))
                        try:
                            eta_map = pg_db.get_stage_eta_averages(
                                str(pr.get("video_type") or "documentary"),
                                str((rj.get("user_inputs") or {}).get("studio_mode") or "prod"),
                                int(pr.get("runtime_sec") or 60),
                            )
                            if eta_map.get("total"):
                                pr["expected_process_sec"] = eta_map["total"]
                        except Exception:
                            pass
                # Trigger non-blocking background disk->Postgres sync at most once every 15s
                if now_ts - _LAST_PG_DISK_SYNC.get(email, 0.0) > 15.0 and email not in _PG_SYNC_IN_FLIGHT:
                    _PG_SYNC_IN_FLIGHT.add(email)
                    def _bg_sync():
                        try:
                            _discover_productions(user, force_sync=True)
                        finally:
                            _PG_SYNC_IN_FLIGHT.discard(email)
                    threading.Thread(target=_bg_sync, daemon=True).start()
                return pg_rows
        except Exception:
            pass

    _LAST_PG_DISK_SYNC[email] = now_ts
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
        running_job = next(
            (j for j in _ACTIVE_JOBS.values() if j.get("story_dir") == str(folder) and j.get("status") == "running"),
            None,
        )
        is_running = running_job is not None
        if is_running:
            status = "in_progress"
        elif final_mp4s:
            status = "completed"
        elif scene_mp4s:
            status = "partial"
        else:
            status = "draft"

        # Compute total video runtime (seconds) from storyboard shots/scenes or run_settings
        runtime_sec = 0
        for sc in scenes:
            if not isinstance(sc, dict):
                continue
            shots = sc.get("shots") if isinstance(sc.get("shots"), list) and sc.get("shots") else None
            if shots:
                runtime_sec += sum(int(float(sh.get("duration") or 0)) for sh in shots if isinstance(sh, dict))
            else:
                runtime_sec += int(float(sc.get("duration") or 0))
        if runtime_sec <= 0:
            try:
                runtime_sec = int(float(rs.get("total_duration") or 0))
            except Exception:
                runtime_sec = 0

        # Compute total end-to-end production processing time (seconds)
        process_sec = 0.0
        if is_running and running_job:
            started_ts = float(running_job.get("started_ts") or 0)
            if started_ts > 0:
                process_sec = max(0.0, round(time.time() - started_ts, 1))
        if process_sec <= 0 and (folder / "timings.json").exists():
            try:
                tdata = json.loads((folder / "timings.json").read_text(encoding="utf-8"))
                if isinstance(tdata, dict):
                    process_sec = float(tdata.get("total_elapsed_sec") or tdata.get("total_sec") or 0)
                    if process_sec <= 0 and isinstance(tdata.get("scenes"), list):
                        process_sec = sum(float(x.get("total_sec") or 0) for x in tdata["scenes"] if isinstance(x, dict))
            except Exception:
                pass
        if process_sec <= 0 and (folder / "artifact_timings.json").exists():
            try:
                at_data = json.loads((folder / "artifact_timings.json").read_text(encoding="utf-8"))
                if isinstance(at_data, dict):
                    process_sec = sum(float(v) for v in at_data.values() if isinstance(v, (int, float)) and v > 0)
            except Exception:
                pass
        if process_sec <= 0:
            try:
                mtimes = [
                    p.stat().st_mtime
                    for p in folder.iterdir()
                    if p.is_file() and not p.name.startswith(".") and p.name != "publish_status.json"
                ]
                if len(mtimes) >= 2:
                    span = max(mtimes) - min(mtimes)
                    if 5 <= span <= 86400:
                        process_sec = round(span, 1)
            except Exception:
                pass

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
                "rendered_scenes": min(
                    len(scenes) or 999,
                    len({
                        m.group(1)
                        for s in scene_mp4s
                        if not s.name.endswith("_pip.mp4")
                        and not re.search(r"_(telugu|hindi|english|tamil|kannada|malayalam|spanish|french|japanese)\.mp4$", s.name, re.I)
                        and (m := re.match(r"^scene_0*(\d+)_", s.name, re.I))
                    }),
                ),
                "map_count": len(map_mp4s),
                "final_files": [f.name for f in final_mp4s],
                "thumbnail_url": f"/api/media/{rel_id}/{thumb.name}" if thumb.exists() else None,
                "status": status,
                "runtime_sec": runtime_sec,
                "process_sec": round(process_sec, 1),
                "published": bool(pub_info.get("published", False)),
                "published_platforms": pub_info.get("platforms", []),
                "updated_at": datetime.fromtimestamp(mtime).isoformat(timespec="seconds"),
                "mtime": mtime,
            }
        )

    found.sort(key=lambda x: x["mtime"], reverse=True)

    # Mirror & index into PostgreSQL (single source of truth for metadata; media files remain on disk)
    try:
        email = str(user.get("email") or "").strip().lower()
        if email and pg_db.init_db():
            pg_db.upsert_user(email, _user_slug(email), str(user.get("name") or ""), str(user.get("plan") or "Pro Creator"), str(user.get("provider") or "google"))
            if isinstance(udb.get("channels"), list) and udb["channels"]:
                pg_db.sync_channels(email, udb["channels"])
            disk_ids = set()
            for item in found:
                disk_ids.add(item["id"])
                fdir = Path(item["folder"])
                rs_doc, sb_meta = {}, {}
                try:
                    if (fdir / "run_settings.json").exists():
                        rs_doc = json.loads((fdir / "run_settings.json").read_text(encoding="utf-8"))
                except Exception:
                    pass
                try:
                    if (fdir / "storyboard.json").exists():
                        sb_raw = json.loads((fdir / "storyboard.json").read_text(encoding="utf-8"))
                        sb_meta = {"title": sb_raw.get("title"), "hook": sb_raw.get("hook"), "scene_count": len(sb_raw.get("scenes") or [])}
                except Exception:
                    pass
                pg_db.upsert_production(email, item, run_settings=rs_doc, storyboard_meta=sb_meta)
                # Index media artifacts on disk
                at_map = {}
                try:
                    if (fdir / "artifact_timings.json").exists():
                        at_map = json.loads((fdir / "artifact_timings.json").read_text(encoding="utf-8"))
                except Exception:
                    pass
                arts: list[dict[str, Any]] = []
                for p in fdir.iterdir():
                    if not p.is_file() or p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".mp3", ".wav", ".mp4"):
                        continue
                    nm = p.name
                    kind = (
                        "final" if nm.startswith("final_story")
                        else "map" if nm.startswith("map_")
                        else "thumbnail" if nm.startswith("thumbnail")
                        else "keyframe" if "keyframe" in nm or "char_" in nm
                        else "narration" if nm.endswith(".mp3") and "narration" in nm
                        else "bgm" if nm.endswith(".mp3")
                        else "scene" if nm.startswith("scene_") and nm.endswith(".mp4")
                        else "other"
                    )
                    arts.append({
                        "filename": nm,
                        "kind": kind,
                        "storage_uri": str(p),
                        "size_bytes": p.stat().st_size,
                        "render_sec": at_map.get(nm),
                        "metadata": {},
                    })
                pg_db.sync_production_artifacts(email, item["id"], arts)
            # Prune stale DB records whose folders were removed externally
            pg_rows = pg_db.list_productions(email)
            for pr in pg_rows:
                if pr["id"] not in disk_ids:
                    pg_db.delete_production(email, pr["id"])
            return pg_db.list_productions(email)
    except Exception:
        pass

    return found


def _build_workflow_snapshot(folder: Path, user_root: Path, job: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compute live Stages -> Steps progress (completed, in_progress, not_started, skipped) with elapsed & expected times."""
    sb: dict[str, Any] = {}
    rs: dict[str, Any] = {}
    pg_prod: dict[str, Any] | None = None
    pg_artifacts_map: dict[str, dict[str, Any]] = {}
    if folder.exists():
        try:
            _cur_u = _get_current_user()
            _cur_em = str((_cur_u or {}).get("email") or "").strip().lower()
            _rel_key = folder.relative_to(user_root).as_posix() if user_root in folder.parents else folder.name
            if _cur_em:
                pg_prod = pg_db.get_production(_cur_em, _rel_key)
                if pg_prod and isinstance(pg_prod.get("run_settings"), dict):
                    rs = dict(pg_prod["run_settings"])
                for _pa in pg_db.list_artifacts(_cur_em, _rel_key):
                    pg_artifacts_map[str(_pa.get("filename") or "")] = _pa
        except Exception:
            pass
    if folder.exists() and (folder / "storyboard.json").exists():
        try:
            sb = json.loads((folder / "storyboard.json").read_text(encoding="utf-8"))
        except Exception:
            pass
    if not rs and folder.exists() and (folder / "run_settings.json").exists():
        try:
            rs = json.loads((folder / "run_settings.json").read_text(encoding="utf-8"))
        except Exception:
            pass

    vtype = str(rs.get("video_type") or (job or {}).get("video_type") or "skit")
    is_doc = vtype in ("documentary", "tour")
    is_music = vtype in {"music_video", "dance", "concert", "jam_session", "devotional", "psytrance"}
    scenes = sb.get("scenes") if isinstance(sb.get("scenes"), list) else []
    n_scenes = len(scenes) or 4
    job_running = bool(job and job.get("status") == "running")
    job_elapsed = round(time.time() - job["started_ts"], 1) if job and job.get("started_ts") else 0.0
    all_job_logs = (job.get("logs") or []) if job else []
    recent_logs_blob = "\n".join(all_job_logs[-30:])
    last_log = recent_logs_blob
    # Track the most recent active "Rendering Scene X/" across the full log buffer so 30+ polling lines never lose track
    active_render_scene_num: int | None = None
    if job_running:
        for ln in reversed(all_job_logs):
            m_rs = re.search(r"Rendering Scene (\d+)/", ln)
            if m_rs:
                active_render_scene_num = int(m_rs.group(1))
                break
            if any(k in ln for k in ("Assembling ", "=== Building ", "Auto-creating ")):
                break

    def _file_ok(p: Path) -> bool:
        return p.exists() and p.stat().st_size > 0

    sb_done = folder.exists() and _file_ok(folder / "storyboard.json")
    yt_done = folder.exists() and (_file_ok(folder / "youtube_packaging.txt") or any(folder.glob("youtube_packaging_*.txt")))
    suno_wanted = bool(rs.get("suno") or rs.get("suno_song") or rs.get("suno_bgm") or (job or {}).get("suno"))
    song_done = folder.exists() and _file_ok(folder / "song.mp3")
    bgm_done = folder.exists() and _file_ok(folder / "bgm.mp3")
    tts_mp3s = sorted(list(folder.glob("scene_*_narration*.mp3")) + list(folder.glob("scene_*_dialogue*.mp3"))) if folder.exists() else []
    char_sheets = list(folder.glob("char_*_sheet.png")) if folder.exists() else []
    n_envs = max(1, min(4, len(sb.get("environments") or []))) if isinstance(sb.get("environments"), list) and sb.get("environments") else 1
    gpu_queued_for = ""
    _job_logs = (job or {}).get("logs") or []
    if job_running and _job_logs:
        for _ln in reversed(_job_logs):
            if "GPU lock acquired" in _ln:
                break
            m_q = re.search(r"GPU busy with '([^']+)'", _ln)
            if m_q:
                gpu_queued_for = m_q.group(1).strip()
                break
    env_plates = list(folder.glob("env_*.png")) if folder.exists() else []
    keyframes = list(folder.glob("scene_*_keyframe.png")) if folder.exists() else []
    primary_keyframes = [p for p in keyframes if "_shot_" not in p.name]
    expected_primary_kfs = max(1, sum(1 for sc in scenes if not sc.get("continue_from_previous_frame")) if scenes else 1)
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
            "steps": (
                [
                    {
                        "name": "Suno Song / Instrumental BGM",
                        "status": _status(song_done or bgm_done, skipped=(not suno_wanted and not song_done and not bgm_done), active_hint="suno"),
                        "expected_sec": 65 if (suno_wanted or song_done or bgm_done) else 0,
                    },
                ]
                + (
                    [
                        {
                            "name": "Vocal & Beat Timestamp Scan (Gemini Audio)",
                            "status": _status(
                                bool((sb.get("suno_song") or {}).get("vocal_timeline")) or (song_done and (len(keyframes) > 0 or len(scene_mp4s) > 0 or final_done)),
                                skipped=not (vtype in ("concert", "music_video", "dance", "jam_session", "devotional") and (suno_wanted or song_done)),
                                active_hint="vocal scan",
                            ),
                            "expected_sec": 4 if (vtype in ("concert", "music_video", "dance", "jam_session", "devotional") and (suno_wanted or song_done)) else 0,
                        }
                    ]
                    if vtype in ("concert", "music_video", "dance", "jam_session", "devotional")
                    else []
                )
            ),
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
                            else (
                                "in_progress"
                                if job_running and any(k in last_log.lower() for k in ("edge-tts", "character voice lock", "studio tts", "gemini", "narration", "voiceover", "pre-generating", "synthesiz"))
                                else (
                                    "skipped"
                                    if (not job_running and (len(keyframes) > 0 or len(scene_mp4s) > 0 or final_done))
                                    or (len(scene_mp4s) > 0 or active_render_scene_num is not None or final_done)
                                    else "not_started"
                                )
                            )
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
                    "name": f"360° Environment Sets ({len(env_plates)}/{n_envs})",
                    "status": _status(len(env_plates) >= n_envs, skipped=is_doc or bool(rs.get("no_env_ref")), active_hint="environment"),
                    "expected_sec": 0 if is_doc else (12 * n_envs),
                },
                {
                    "name": f"Scene Keyframes ({len(primary_keyframes)}/{expected_primary_kfs} scenes • {len(keyframes)} imgs)",
                    "status": _status(len(primary_keyframes) >= expected_primary_kfs or len(scene_mp4s) > 0, active_hint="keyframe"),
                    "expected_sec": 15 * expected_primary_kfs,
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
                        else ("in_progress" if job_running and (active_render_scene_num == i or f"Scene {i}/" in last_log) else "not_started")
                    ),
                    "expected_sec": 120 if str(rs.get("resolution") or "1080p") == "1080p" else 65,
                }
                for i in range(1, n_scenes + 1)
            ]
            + (
                [
                    {
                        "name": f"Animated GPS Map Transitions ({len(map_mp4s)})",
                        "status": _status(len(map_mp4s) >= 2, skipped=(vtype != "tour"), active_hint="map transition"),
                        "expected_sec": 25 if vtype == "tour" else 0,
                    }
                ]
                if vtype == "tour"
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

    # Collect per-artifact actual render timings (seconds) from:
    # 1) artifact_timings.json (incremental persisted timings)
    # 2) timings.json (final summary timings)
    # 3) Live job logs ("-> MP4 done in 82.4s (scene_01_....mp4, ...)", "-> ... in 8.4s")
    # 4) File mtime delta fallback for already-rendered clips/images without a timing record
    artifact_timings: dict[str, float] = {}
    for _fn, _pa in pg_artifacts_map.items():
        if isinstance(_pa.get("render_sec"), (int, float)) and float(_pa["render_sec"]) > 0:
            artifact_timings[_fn] = round(float(_pa["render_sec"]), 1)
    if folder.exists():
        at_file = folder / "artifact_timings.json"
        if at_file.exists():
            try:
                raw_at = json.loads(at_file.read_text(encoding="utf-8"))
                if isinstance(raw_at, dict):
                    for k, v in raw_at.items():
                        if isinstance(v, (int, float)) and v > 0:
                            artifact_timings[str(k)] = round(float(v), 1)
            except Exception:
                pass
        tm_file = folder / "timings.json"
        if tm_file.exists():
            try:
                raw_tm = json.loads(tm_file.read_text(encoding="utf-8"))
                items_tm = raw_tm.get("scenes") if isinstance(raw_tm, dict) else (raw_tm if isinstance(raw_tm, list) else [])
                for item in items_tm or []:
                    if isinstance(item, dict) and item.get("file") and float(item.get("total_sec") or 0) > 0:
                        artifact_timings.setdefault(str(item["file"]), round(float(item["total_sec"]), 1))
            except Exception:
                pass
    for ln in all_job_logs:
        m_mp4 = re.search(r"MP4 done in\s+([\d.]+)s\s*\(([^,)\s]+\.mp4)", ln)
        if m_mp4:
            artifact_timings[m_mp4.group(2).strip()] = round(float(m_mp4.group(1)), 1)
            continue
        m_img = re.search(r"(scene_\d+_(?:end_)?keyframe\.png|char_\d+_[^\s,)]+\.png|env_\d+_[^\s,)]+\.png).*?([\d.]+)s", ln)
        if m_img:
            artifact_timings.setdefault(m_img.group(1).strip(), round(float(m_img.group(2)), 1))

    def _fill_mtime_deltas(files: list[Path], max_delta: float = 600.0) -> None:
        ordered = sorted([p for p in files if p.exists() and p.stat().st_size > 0], key=lambda p: p.stat().st_mtime)
        for idx_f in range(1, len(ordered)):
            fn = ordered[idx_f].name
            if fn not in artifact_timings:
                dt = ordered[idx_f].stat().st_mtime - ordered[idx_f - 1].stat().st_mtime
                if 1.0 <= dt <= max_delta:
                    artifact_timings[fn] = round(dt, 1)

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
        vis_pngs = [f for f in sorted(folder.glob("*.png")) if f.stat().st_size > 0 and not re.search(r"_var_\d+\.png$", f.name, re.I)]
        def _png_res_label(p: Path) -> tuple[str, str]:
            try:
                with p.open("rb") as fh:
                    hdr = fh.read(24)
                if len(hdr) >= 24 and hdr[:8] == b"\x89PNG\r\n\x1a\n":
                    w = int.from_bytes(hdr[16:20], "big")
                    h = int.from_bytes(hdr[20:24], "big")
                    hi = max(w, h)
                    lbl = "4K" if hi >= 3200 else ("1080p" if hi >= 1344 else ("720p" if hi >= 960 else f"{w}x{h}"))
                    return lbl, f"{w}x{h}"
            except Exception:
                pass
            return "", ""

        _default_img_model = str(rs.get("image_backend") or ("fal_zimage" if str(rs.get("studio_mode") or "").lower() == "test" else "gemini")).lower()
        if _default_img_model in ("auto", "gemini_flash", "gemini-3.1-flash-image"):
            _default_img_model = "gemini"
        elif _default_img_model == "fal_zimage":
            _default_img_model = "zimage"
        _default_edit_model = str(rs.get("edit_backend") or _default_img_model).lower()
        if _default_edit_model in ("auto", "gemini_flash"):
            _default_edit_model = "gemini"

        _fill_mtime_deltas([f for f in vis_pngs if f.name.startswith("scene_")], max_delta=180.0)
        for f in vis_pngs:
            _rlbl, _rdim = _png_res_label(f)
            _imodel = _default_edit_model if (f.name.startswith("scene_") and not is_doc) else _default_img_model
            stage_artifacts["visual_assets"].append({
                "name": f.name, "kind": "image", "url": f"/api/media/{rel_id}/{f.name}",
                "elapsed_sec": artifact_timings.get(f.name),
                "res_label": _rlbl,
                "res_dim": _rdim,
                "model_used": _imodel,
            })
        # Show base rendered 1080p scene clips + 1 primary PiP preview per scene (hide duplicate intermediate localized clips)
        _lang_re = re.compile(r"^scene_\d+_(?:english|telugu|hindi|tamil|kannada|malayalam|marathi|bengali|spanish|french|german|japanese|korean|arabic)\.mp4$", re.I)
        _pip_seen: set[str] = set()
        vid_mp4s: list[Path] = []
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
            vid_mp4s.append(f)
        _fill_mtime_deltas([f for f in vid_mp4s if not f.name.endswith("_pip.mp4")], max_delta=600.0)
        for f in vid_mp4s:
            stage_artifacts["video_render"].append({
                "name": f.name, "kind": "video", "url": f"/api/media/{rel_id}/{f.name}",
                "elapsed_sec": artifact_timings.get(f.name),
            })
        for f in sorted(list(folder.glob("map_*.mp4")) + list(folder.glob("scene_*_pip.mp4"))):
            if f.stat().st_size > 0:
                stage_artifacts["gps_maps"].append({"name": f.name, "kind": "video", "url": f"/api/media/{rel_id}/{f.name}"})
        raw_finals = [
            f for f in sorted(list(folder.glob("final_story*.mp4")) + list(folder.glob("final_short*.mp4")))
            if f.stat().st_size > 0 and ".thumbcover." not in f.name
        ]
        # In multi-language productions, hide duplicate generic final_story.mp4 / final_story_with_bgm.mp4
        # so each language shows ONLY its clean pair: narration-only + narration-with-BGM!
        has_lang_finals = any(
            re.match(r"^final_story_(?!with_bgm|1080p|4k|edited)[a-z]+(?:_with_bgm)?\.mp4$", f.name, re.I)
            for f in raw_finals
        )
        for f in raw_finals:
            if has_lang_finals and f.name in ("final_story.mp4", "final_story_with_bgm.mp4"):
                continue
            stage_artifacts["assembly"].append({"name": f.name, "kind": "video", "url": f"/api/media/{rel_id}/{f.name}"})

    # Compute per-stage actual elapsed seconds (from logs, artifact_timings, file spans, or live stage timer)
    stage_actual_sec: dict[str, float] = {}
    for ln in all_job_logs:
        m_sb = re.search(r"Storyboard generated in\s+([\d.]+)s", ln)
        if m_sb:
            stage_actual_sec["pre_production"] = round(float(m_sb.group(1)), 1)
        m_suno = re.search(r"Suno audio ready in\s+([\d.]+)s", ln)
        if m_suno:
            stage_actual_sec["audio_music"] = round(float(m_suno.group(1)), 1)

    if folder.exists():
        # Visual Assets actual time: sum of artifact_timings or mtime span
        vis_vals = [float(a["elapsed_sec"]) for a in stage_artifacts["visual_assets"] if isinstance(a.get("elapsed_sec"), (int, float)) and a["elapsed_sec"] > 0]
        if vis_vals:
            stage_actual_sec["visual_assets"] = round(sum(vis_vals), 1)
        elif stage_artifacts["visual_assets"]:
            v_mt = [p.stat().st_mtime for p in folder.glob("*.png") if p.stat().st_size > 0 and not re.search(r"_var_\d+\.png$", p.name, re.I)]
            if len(v_mt) >= 2 and 1 <= (max(v_mt) - min(v_mt)) <= 7200:
                stage_actual_sec["visual_assets"] = round(max(v_mt) - min(v_mt), 1)

        # Video Render actual time: sum of artifact_timings or mtime span
        vid_vals = [float(a["elapsed_sec"]) for a in stage_artifacts["video_render"] if isinstance(a.get("elapsed_sec"), (int, float)) and a["elapsed_sec"] > 0]
        if vid_vals:
            stage_actual_sec["video_render"] = round(sum(vid_vals), 1)
        elif stage_artifacts["video_render"]:
            m_mt = [p.stat().st_mtime for p in folder.glob("scene_*.mp4") if p.stat().st_size > 0]
            if len(m_mt) >= 2 and 1 <= (max(m_mt) - min(m_mt)) <= 14400:
                stage_actual_sec["video_render"] = round(max(m_mt) - min(m_mt), 1)

        # TTS actual time from narration mp3 mtime span
        if tts_mp3s:
            t_mt = [p.stat().st_mtime for p in tts_mp3s if p.exists()]
            if len(t_mt) >= 2 and 1 <= (max(t_mt) - min(t_mt)) <= 1800:
                stage_actual_sec["tts_narration"] = round(max(t_mt) - min(t_mt), 1)

        # Assembly actual time: SUM all base assembly steps (stitch + BGM mix + upscale), never overwrite with last clip!
        asm_sum = 0.0
        for ln in all_job_logs:
            for pat in (
                r"Stitched .*? in\s+([\d.]+)s",
                r"BGM mix done in\s+([\d.]+)s",
                r"Upscaled .*? in\s+([\d.]+)s",
                r"Muxed studio-quality audio .*? in\s+([\d.]+)s",
            ):
                m_asm = re.search(pat, ln)
                if m_asm:
                    asm_sum += float(m_asm.group(1))
        if asm_sum >= 1.0:
            stage_actual_sec["assembly"] = round(asm_sum, 1)
        elif stage_artifacts["assembly"] and scene_mp4s:
            base_finals = [
                folder / a["name"]
                for a in stage_artifacts["assembly"]
                if a["name"] in ("final_story.mp4", "final_story_with_bgm.mp4") and (folder / a["name"]).exists()
            ]
            if not base_finals:
                base_finals = [folder / a["name"] for a in stage_artifacts["assembly"] if (folder / a["name"]).exists()]
            if base_finals:
                fin_mt = max(p.stat().st_mtime for p in base_finals)
                sc_mt = max(p.stat().st_mtime for p in scene_mp4s if p.exists())
                if 1 <= (fin_mt - sc_mt) <= 3600:
                    stage_actual_sec["assembly"] = round(fin_mt - sc_mt, 1)

    # Add stage-level status, artifact count & live elapsed seconds for horizontal pipeline cards
    jid_key = str((job or {}).get("job_id") or rel_id or "")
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

        # Attach actual / live elapsed_sec for this stage tile
        st_id = sg["id"]
        el_sec = float(stage_actual_sec.get(st_id) or 0.0)
        if sg["status"] == "in_progress" and job_running:
            if st_id == "pre_production" and job_elapsed > 0:
                el_sec = job_elapsed
            elif jid_key:
                t_start = _STAGE_START_TS.setdefault((jid_key, st_id), time.time() - el_sec)
                el_sec = max(el_sec, round(time.time() - t_start, 1))
        sg["elapsed_sec"] = round(el_sec, 1)

    # Apply historical PostgreSQL averages (scaled by video_type + studio_mode + runtime) & persist completed samples
    target_rt_sec = 0
    for _sc in scenes:
        if isinstance(_sc, dict):
            _shs = _sc.get("shots") if isinstance(_sc.get("shots"), list) and _sc.get("shots") else None
            target_rt_sec += sum(int(float(x.get("duration") or 0)) for x in _shs if isinstance(x, dict)) if _shs else int(float(_sc.get("duration") or 0))
    if target_rt_sec <= 0:
        try:
            target_rt_sec = int(float(rs.get("total_duration") or (job or {}).get("user_inputs", {}).get("total_duration") or 60))
        except Exception:
            target_rt_sec = 60
    sm_mode = str(rs.get("studio_mode") or (job or {}).get("user_inputs", {}).get("studio_mode") or "prod")
    img_mod = str(rs.get("image_backend") or (job or {}).get("user_inputs", {}).get("image_backend") or ("fal_zimage" if sm_mode == "test" else "gemini"))
    vid_res = str(rs.get("resolution") or (job or {}).get("user_inputs", {}).get("resolution") or ("720p" if sm_mode == "test" else "1080p"))
    tts_mod = str(rs.get("tts_narrator") or (job or {}).get("user_inputs", {}).get("tts_narrator") or "gemini")
    stage_models = {
        "pre_production": "gemini-llm",
        "audio_music": "suno",
        "tts_narration": tts_mod,
        "visual_assets": img_mod,
        "video_render": f"ltx-2.5-{vid_res}",
        "assembly": "ffmpeg",
        "publish_channel": "youtube",
        "total": f"{img_mod}+ltx-2.5-{vid_res}",
    }
    expected_shots_total = sum(
        len(sc.get("shots")) if isinstance(sc.get("shots"), list) and sc.get("shots") else 1
        for sc in scenes if isinstance(sc, dict)
    ) or n_scenes
    _n_multi_scenes = sum(1 for sc in scenes if isinstance(sc, dict) and isinstance(sc.get("shots"), list) and len(sc["shots"]) > 1)
    _shot_mp4s_done = sum(1 for a in stage_artifacts["video_render"] if "_shot_" in a["name"])
    _stitched_mp4s_done = sum(1 for a in stage_artifacts["video_render"] if "_shot_" not in a["name"] and not a["name"].endswith("_pip.mp4"))
    _thumb_cnt = sum(1 for a in stage_artifacts["visual_assets"] if a["name"].startswith("thumbnail"))
    _kf_cnt = len(stage_artifacts["visual_assets"]) - _thumb_cnt
    stage_artifact_targets = {
        "pre_production": 2,
        "audio_music": 1 if suno_wanted else 0,
        "tts_narration": n_scenes * max(1, len([x for x in str(rs.get("language") or "English").split(",") if x.strip()])),
        "visual_assets": max(_kf_cnt + _thumb_cnt, expected_shots_total + (1 if thumb_done else 0)),
        "video_render": max(
            (expected_shots_total + _n_multi_scenes),
            len(stage_artifacts["video_render"]),
        ),
        "assembly": max(
            (2 * max(1, len([x for x in str(rs.get("language") or "English").split(",") if x.strip()])) + (1 if rs.get("create_short") else 0)),
            len(stage_artifacts["assembly"]),
        ),
        "publish_channel": max(2, len(stage_artifacts["publish_channel"])),
    }
    stage_breakdowns = {
        "visual_assets": f"{_kf_cnt} imgs + {_thumb_cnt} thumb" if _thumb_cnt else f"{_kf_cnt} imgs",
        "video_render": f"{_shot_mp4s_done}/{expected_shots_total} shots + {_stitched_mp4s_done}/{_n_multi_scenes} stitched" if _n_multi_scenes else f"{len(stage_artifacts['video_render'])}/{n_scenes} scenes",
    }
    for sg in stages:
        if sg["status"] == "completed":
            sg["expected_artifacts"] = int(sg.get("artifact_count") or 0)
        else:
            sg["expected_artifacts"] = max(int(sg.get("artifact_count") or 0), int(stage_artifact_targets.get(sg["id"], 0))) if sg["status"] != "skipped" else 0
        sg["artifact_breakdown"] = stage_breakdowns.get(sg["id"], "")
    try:
        hist_etas = pg_db.get_stage_eta_averages(
            vtype,
            sm_mode,
            target_rt_sec,
            stage_models=stage_models,
            stage_artifact_targets=stage_artifact_targets,
        )
        for sg in stages:
            if sg["status"] != "skipped" and hist_etas.get(sg["id"]):
                sg["expected_sec"] = hist_etas[sg["id"]]
            if rel_id and sg["status"] == "completed" and sg.get("elapsed_sec", 0) > 0:
                pg_db.record_stage_timing(
                    rel_id, vtype, sm_mode, sg["id"], target_rt_sec, float(sg["elapsed_sec"]),
                    model_name=stage_models.get(sg["id"], ""),
                    artifact_count=int(sg.get("artifact_count") or 0),
                )
        total_expected = sum(int(sg.get("expected_sec") or 0) for sg in stages if sg.get("status") != "skipped")
        if rel_id and final_done and sum(float(s.get("elapsed_sec") or 0) for s in stages) > 0:
            tot_actual = round(sum(float(s.get("elapsed_sec") or 0) for s in stages), 1)
            pg_db.record_stage_timing(
                rel_id, vtype, sm_mode, "total", target_rt_sec, tot_actual,
                model_name=stage_models["total"],
                artifact_count=expected_shots_total,
            )
    except Exception:
        pass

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
    _jrp = (job or {}).get("req_params") or {}
    _rs_val = lambda k, default="": rs.get(k) if (k in rs and rs.get(k) not in (None, "")) else _jrp.get(k, default)
    _eff_fmt = str(_rs_val("video_format") or sb.get("format") or "long")
    _eff_res = str(_rs_val("resolution") or sb.get("resolution") or "1080p")
    _eff_img = str(_rs_val("image_backend") or "auto")
    _eff_mode = str(_rs_val("studio_mode") or ("test" if (_eff_res == "720p" and _eff_img == "zimage") else "prod")).lower()
    _eff_langs = rs.get("languages") or ([rs.get("language")] if rs.get("language") else (_jrp.get("languages") or []))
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
        "user_inputs": {
            "theme": str(_rs_val("theme") or ""),
            "video_type": str(_rs_val("video_type") or vtype),
            "doc_mode": str(_rs_val("doc_mode") or ""),
            "webseries": str(_rs_val("webseries") or ""),
            "studio_mode": _eff_mode,
            "format": _eff_fmt,
            "resolution": _eff_res,
            "total_duration": _rs_val("total_duration", None),
            "deep_auto": bool(rs.get("deep_auto") if "deep_auto" in rs else _jrp.get("deep_auto")),
            "max_duration": int(_rs_val("max_duration", 1500) or 1500),
            "languages": _eff_langs,
            "style": str(_rs_val("style") or "realistic"),
            "image_backend": _eff_img,
            "edit_backend_image": str(_rs_val("edit_backend_image") or "gemini"),
            "suno": bool(rs.get("suno") or rs.get("suno_bgm") or rs.get("suno_song") or _jrp.get("suno")),
            "tts_narrator": str(_rs_val("tts_narrator") or ""),
            "tts_dialogue": rs.get("tts_dialogue") if "tts_dialogue" in rs else _jrp.get("tts_dialogue"),
            "static_camera": bool(rs.get("static_camera") if "static_camera" in rs else _jrp.get("static_camera", False)),
            "has_custom_script": bool(rs.get("custom_script_file") or _jrp.get("has_custom_script")),
            "polish_script": bool(rs.get("polish_script") if "polish_script" in rs else _jrp.get("polish_script", False)),
            "location": ", ".join(x for x in [_rs_val("city"), _rs_val("country"), _rs_val("region"), _rs_val("continent")] if x),
            "create_short": bool(rs.get("create_short") if "create_short" in rs else _jrp.get("create_short")),
        },
        "cast_sheets": cast_sheets,
        "environments": sb.get("environments") if isinstance(sb.get("environments"), list) else [],
        "gpu_queued_for": gpu_queued_for,
        "scenes_summary": [
            {
                "num": sc.get("scene_number"),
                "title": sc.get("title"),
                "duration": sc.get("duration"),
                "environment_id": sc.get("environment_id") or "",
                "camera_angle": sc.get("camera_angle") or "",
                "narration": sc.get("narration") or "",
                "prompt": sc.get("prompt") or "",
            }
            for sc in scenes
        ],
        "status": (job or {}).get("status") or ("completed" if final_done else "idle"),
        "progress_pct": pct,
        "elapsed_sec": (
            job_elapsed
            if job_running and job_elapsed > 0
            else round(
                max(
                    sum(float(s.get("elapsed_sec") or 0) for s in stages),
                    float((pg_prod or {}).get("process_sec") or 0),
                    job_elapsed,
                ),
                1,
            )
        ),
        "expected_total_sec": total_expected,
        "active_shot": (
            (lambda: (
                (lambda _vid_el, _vid_exp, _img_el, _img_exp: {
                    "video_elapsed_sec": _vid_el,
                    "video_expected_sec": _vid_exp,
                    "image_elapsed_sec": _img_el,
                    "image_expected_sec": _img_exp,
                })(
                    # Live video shot elapsed: scan reversed logs ONLY back to the latest shot/scene boundary so
                    # a newly started clip NEVER inherits the previous clip's final "[ 240.0s] status=running" time!
                    max(
                        next(
                            (
                                round(float(m.group(1)), 1)
                                for ln in (
                                    lambda _lines: (
                                        _lines[:next((i for i, l in enumerate(_lines) if any(b in l for b in ("MP4 done", "Rendering Scene", "Rendering Multi-Shot", "Submitted!"))), len(_lines))]
                                    )
                                )(list(reversed(all_job_logs[-20:])))
                                if (m := re.search(r"\[\s*([\d.]+)s\]\s*status=(?:running|queued)", ln))
                            ),
                            0.0,
                        ),
                        round(time.time() - _SHOT_START_TS.setdefault((jid_key, "video", len(scene_mp4s)), time.time()), 1) if job_running and active_render_scene_num is not None else 0.0,
                    ),
                    # Expected per-shot video time: median/max of recent shot timings in this run, or stage avg, or 75s
                    int(round(
                        max([float(v) for k, v in artifact_timings.items() if k.endswith(".mp4") and "_shot_" in k and 10 <= float(v) <= 240][-4:], default=0)
                        or (hist_etas.get("video_render", 0) / max(1, expected_shots_total))
                        or (75 if vid_res == "1080p" else 45)
                    )),
                    # Live image keyframe elapsed
                    round(time.time() - _SHOT_START_TS.setdefault((jid_key, "image", len(keyframes)), time.time()), 1) if job_running else 0.0,
                    # Expected per-image time
                    int(round(
                        max([float(v) for k, v in artifact_timings.items() if k.endswith(".png") and 1 <= float(v) <= 120][-4:], default=0)
                        or (6 if "fal" in img_mod else 12)
                    )),
                )
            ))()
        ),
        "stages": stages,
        "previews": previews,
        "logs": (job or {}).get("logs", [])[-60:],
        "error": (job or {}).get("error"),
        "error_message": (
            str((job or {}).get("error") or "").strip()
            or next(
                (
                    ln.strip()
                    for ln in reversed(all_job_logs)
                    if any(k in ln for k in ("RuntimeError:", "HTTP Error", "ValueError:", "URLError:", "CalledProcessError:", "Pre-Production aborted", "Error:"))
                ),
                "",
            )
            if (job and job.get("status") == "failed")
            else ""
        ),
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
    tts_narrator: str = "gemini"
    tts_dialogue: bool | None = None
    static_camera: bool = False
    custom_script: str = ""
    polish_script: bool = False
    studio_mode: str = "test"
    deep_auto: bool = False
    max_duration: int = 1500
    create_short: bool = True
    character_mode: str = "create"
    ref_character_ids: list[str] = Field(default_factory=list)
    image_backend: str = ""
    edit_backend_image: str = "gemini"
    map_style: str = "dark"
    map_overlay: str = "auto"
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


def _sync_running_worker_jobs(user: dict[str, Any]) -> None:
    """Re-hydrate any running jobs from lumina-story-worker into _ACTIVE_JOBS so UI restarts never lose live jobs."""
    if not STORY_WORKER_URL:
        return
    user_email = str(user.get("email") or "").lower()
    user_root = _get_user_root(user)
    try:
        with urllib.request.urlopen(f"{STORY_WORKER_URL}/jobs", timeout=3) as rw:
            wdata = json.loads(rw.read().decode("utf-8"))
    except Exception:
        return
    for wj in wdata.get("jobs") or []:
        if not isinstance(wj, dict):
            continue
        jid = str(wj.get("job_id") or "")
        if not jid:
            continue
        w_status = str(wj.get("status") or "")
        story_dir = str(wj.get("story_dir") or "")
        with _JOBS_LOCK:
            existing = _ACTIVE_JOBS.get(jid)
            if existing is not None:
                existing["status"] = w_status or existing.get("status", "running")
                if story_dir:
                    existing["story_dir"] = story_dir
                if isinstance(wj.get("logs"), list):
                    existing["logs"] = wj["logs"]
                continue
            if w_status != "running":
                continue
            # Only attach to this user if story_dir is under user_root or not yet created (Pre-Production)
            if story_dir:
                try:
                    sd_path = Path(story_dir).resolve()
                    if user_root.resolve() not in sd_path.parents and sd_path != user_root.resolve():
                        continue
                except Exception:
                    pass
            title = str(wj.get("title") or "")
            if not title and story_dir:
                sb_p = Path(story_dir) / "storyboard.json"
                if sb_p.exists():
                    try:
                        title = str(json.loads(sb_p.read_text(encoding="utf-8")).get("title") or "")
                    except Exception:
                        pass
                if not title:
                    title = Path(story_dir).name
            _ACTIVE_JOBS[jid] = {
                "job_id": jid,
                "user_email": user_email,
                "title": title or "Active Production",
                "video_type": str(wj.get("video_type") or "documentary"),
                "status": "running",
                "started_ts": float(wj.get("started_ts") or time.time()),
                "story_dir": story_dir,
                "logs": wj.get("logs") if isinstance(wj.get("logs"), list) else [],
                "user_inputs": wj.get("user_inputs") if isinstance(wj.get("user_inputs"), dict) else {},
            }
            try:
                pg_db.upsert_job(_ACTIVE_JOBS[jid])
            except Exception:
                pass
    # Also persist current status of all tracked jobs in Postgres
    try:
        with _JOBS_LOCK:
            snapshot_jobs = list(_ACTIVE_JOBS.values())
        for jb in snapshot_jobs:
            pg_db.upsert_job(jb)
    except Exception:
        pass


class CulturePresetUpsertReq(BaseModel):
    code: str
    label: str
    languages: list[str] = Field(default_factory=list)
    sort_order: int = 100
    payload: dict[str, Any] = Field(default_factory=dict)


def _presets_json_path() -> Path:
    return Path(__file__).resolve().parent / "presets" / "culture_presets.json"


@app.get("/api/presets")
def api_presets() -> dict[str, Any]:
    """Return culture & audience presets from PostgreSQL (auto-seeded from JSON, with JSON fallback)."""
    return pg_db.list_culture_presets(_presets_json_path())


@app.post("/api/presets")
def api_upsert_preset(req: CulturePresetUpsertReq) -> dict[str, Any]:
    ok = pg_db.upsert_culture_preset(
        code=req.code,
        label=req.label,
        languages=req.languages,
        payload=req.payload,
        sort_order=req.sort_order,
    )
    if not ok:
        raise HTTPException(status_code=500, detail="PostgreSQL unavailable or invalid preset code")
    return {"ok": True, "presets": pg_db.list_culture_presets(_presets_json_path())}


@app.delete("/api/presets/{code}")
def api_delete_preset(code: str) -> dict[str, Any]:
    ok = pg_db.delete_culture_preset(code)
    return {"ok": ok, "presets": pg_db.list_culture_presets(_presets_json_path())}


@app.post("/api/presets/reset")
def api_reset_presets() -> dict[str, Any]:
    return {"ok": True, "presets": pg_db.reset_culture_presets_from_json(_presets_json_path(), clear_existing=True)}


class UserPrefsReq(BaseModel):
    selected_cultures: list[str] = Field(default_factory=list)
    selected_languages: list[str] = Field(default_factory=list)


class OrganizationUpsertReq(BaseModel):
    id: str
    name: str
    org_type: str = "enterprise"
    plan: str = "enterprise"
    domain: str = ""
    sso_provider: str = "none"
    sso_config: dict[str, Any] = Field(default_factory=dict)
    default_role_code: str = "user"


class RoleUpsertReq(BaseModel):
    code: str
    name: str
    org_id: str | None = None
    max_cultures: int = 2
    max_languages: int = 3
    allowed_tabs: list[str] = Field(default_factory=list)
    can_manage_presets: bool = False
    can_manage_users: bool = False
    permissions: dict[str, list[str]] = Field(default_factory=dict)
    sort_order: int = 50


class AdminUserUpdateReq(BaseModel):
    role_code: str
    org_id: str | None = None
    selected_cultures: list[str] | None = None
    selected_languages: list[str] | None = None
    max_cultures_override: int | None = None
    max_languages_override: int | None = None


def _require_admin_user() -> dict[str, Any]:
    u = _get_current_user()
    if not u:
        raise HTTPException(status_code=401, detail="Not signed in")
    acc = pg_db.get_user_effective_access(str(u.get("email") or ""))
    if not acc.get("can_manage_users"):
        raise HTTPException(status_code=403, detail="Super Admin access required")
    return acc


@app.get("/api/me/access")
def api_me_access() -> dict[str, Any]:
    u = _get_current_user()
    if not u:
        raise HTTPException(status_code=401, detail="Not signed in")
    return pg_db.get_user_effective_access(str(u.get("email") or ""))


@app.post("/api/me/preferences")
def api_me_preferences(req: UserPrefsReq) -> dict[str, Any]:
    u = _get_current_user()
    if not u:
        raise HTTPException(status_code=401, detail="Not signed in")
    acc = pg_db.update_user_preferences(
        str(u.get("email") or ""),
        req.selected_cultures,
        req.selected_languages,
    )
    return {"ok": True, "access": acc}


@app.get("/api/admin/rbac")
def api_admin_rbac() -> dict[str, Any]:
    _require_admin_user()
    return {
        "organizations": pg_db.ensure_default_organizations(),
        "roles": pg_db.ensure_default_roles(),
        "users": pg_db.list_all_users_rbac(),
        "all_tabs": pg_db.ALL_STUDIO_TABS,
    }


@app.post("/api/admin/organizations")
def api_admin_upsert_org(req: OrganizationUpsertReq) -> dict[str, Any]:
    _require_admin_user()
    ok = pg_db.upsert_organization(
        org_id=req.id,
        name=req.name,
        org_type=req.org_type,
        plan=req.plan,
        domain=req.domain,
        sso_provider=req.sso_provider,
        sso_config=req.sso_config,
        default_role_code=req.default_role_code,
    )
    if not ok:
        raise HTTPException(status_code=400, detail="Invalid organization ID or DB unavailable")
    return {"ok": True, "organizations": pg_db.ensure_default_organizations()}


@app.delete("/api/admin/organizations/{org_id}")
def api_admin_delete_org(org_id: str) -> dict[str, Any]:
    _require_admin_user()
    ok = pg_db.delete_organization(org_id)
    return {"ok": ok, "organizations": pg_db.ensure_default_organizations()}


@app.post("/api/admin/roles")
def api_admin_upsert_role(req: RoleUpsertReq) -> dict[str, Any]:
    _require_admin_user()
    ok = pg_db.upsert_role(
        code=req.code,
        name=req.name,
        max_cultures=req.max_cultures,
        max_languages=req.max_languages,
        allowed_tabs=req.allowed_tabs,
        can_manage_presets=req.can_manage_presets,
        can_manage_users=req.can_manage_users,
        permissions=req.permissions,
        org_id=req.org_id,
        sort_order=req.sort_order,
    )
    if not ok:
        raise HTTPException(status_code=400, detail="Invalid role code or DB unavailable")
    return {"ok": True, "roles": pg_db.ensure_default_roles()}


@app.delete("/api/admin/roles/{code}")
def api_admin_delete_role(code: str) -> dict[str, Any]:
    _require_admin_user()
    ok = pg_db.delete_role(code)
    return {"ok": ok, "roles": pg_db.ensure_default_roles()}


@app.post("/api/admin/users/{email:path}")
def api_admin_update_user(email: str, req: AdminUserUpdateReq) -> dict[str, Any]:
    _require_admin_user()
    ok = pg_db.admin_update_user_rbac(
        email=email,
        role_code=req.role_code,
        org_id=req.org_id,
        selected_cultures=req.selected_cultures,
        selected_languages=req.selected_languages,
        max_cultures_override=req.max_cultures_override,
        max_languages_override=req.max_languages_override,
    )
    return {"ok": ok, "users": pg_db.list_all_users_rbac()}


class AskLuminaReq(BaseModel):
    message: str
    history: list[dict[str, str]] = Field(default_factory=list)
    view: str = "dashboard"
    production_id: str = ""
    include_visuals: bool = False


def _extract_contact_sheet_b64(folder: Path) -> tuple[str, str]:
    """Extract a compact 3x3 JPEG contact sheet (base64) from the production's final MP4 or keyframes."""
    import base64
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not folder.exists():
        return "", ""
    vid = None
    for cand in ("final_story_with_bgm.mp4", "final_story.mp4"):
        p = folder / cand
        if p.exists() and p.stat().st_size > 10_000:
            vid = p
            break
    if vid is None:
        mp4s = sorted(folder.glob("scene_*.mp4"))
        if mp4s:
            vid = mp4s[0]
    if vid is not None:
        try:
            pr = subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(vid)],
                timeout=8,
            ).decode().strip()
            dur = max(1.0, float(pr or 10.0))
            fps = max(0.05, min(2.0, 9.0 / dur))
            tmp_jpg = folder / ".ask_lumina_sheet.jpg"
            subprocess.run(
                [ffmpeg, "-y", "-nostdin", "-loglevel", "error", "-i", str(vid), "-vf", f"fps={fps:.4f},scale=360:-1,tile=3x3", "-frames:v", "1", "-q:v", "5", str(tmp_jpg)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
            )
            if tmp_jpg.exists() and tmp_jpg.stat().st_size > 1000:
                b64 = base64.b64encode(tmp_jpg.read_bytes()).decode("ascii")
                tmp_jpg.unlink(missing_ok=True)
                return b64, f"3x3 video contact sheet sampled evenly across {vid.name} ({dur:.1f}s)"
        except Exception:
            pass
    # Fallback before video render completes: stitch up to 4 scene keyframes into a 2x2 contact sheet!
    kfs = sorted(folder.glob("scene_*_keyframe*.png"))[:4]
    if kfs:
        try:
            tmp_jpg = folder / ".ask_lumina_kfs.jpg"
            cmd = [ffmpeg, "-y", "-nostdin", "-loglevel", "error"]
            for kf in kfs:
                cmd += ["-i", str(kf)]
            if len(kfs) == 1:
                cmd += ["-vf", "scale=640:-1", "-q:v", "5", str(tmp_jpg)]
            else:
                cols = 2
                rows = 1 if len(kfs) == 2 else 2
                fc = "".join(f"[{i}:v]scale=480:270:force_original_aspect_ratio=decrease,pad=480:270:(ow-iw)/2:(oh-ih)/2[v{i}];" for i in range(len(kfs)))
                fc += "".join(f"[v{i}]" for i in range(len(kfs))) + f"xstack=inputs={len(kfs)}:layout=0_0|480_0" + ("|0_270" if len(kfs) >= 3 else "") + ("|480_270" if len(kfs) >= 4 else "") + "[out]"
                cmd += ["-filter_complex", fc, "-map", "[out]", "-q:v", "5", str(tmp_jpg)]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
            if tmp_jpg.exists() and tmp_jpg.stat().st_size > 1000:
                b64 = base64.b64encode(tmp_jpg.read_bytes()).decode("ascii")
                tmp_jpg.unlink(missing_ok=True)
                return b64, f"visual grid of {len(kfs)} generated scene keyframes"
        except Exception:
            pass
    return "", ""


@app.post("/api/ask-lumina")
def api_ask_lumina(req: AskLuminaReq) -> dict[str, Any]:
    """Context-aware multimodal AI Producer, Visual Critic, Fact-Checker & Prompt Engineer powered by Gemini."""
    user = _get_current_user()
    if not user:
        raise HTTPException(status_code=401, detail="Not signed in")
    msg = (req.message or "").strip()
    if not msg:
        raise HTTPException(status_code=400, detail="Message is required")

    cfg = load_config(DEFAULT_CONFIG_PATH)
    gemini_key = str((cfg.get("llm") or {}).get("gemini_api_key") or os.getenv("GEMINI_API_KEY") or "").strip()
    if not gemini_key:
        raise HTTPException(status_code=503, detail="Gemini API key not configured in config.toml")

    # Build rich context from the current screen, library & active production
    ctx_parts = [f"Active Screen: {req.view}"]
    user_root = _get_user_root(user)
    try:
        em = str(user.get("email") or "").strip().lower()
        all_prods = pg_db.list_productions(em) if em else []
        if all_prods:
            prod_summary = [
                {
                    "id": p.get("rel_id"),
                    "title": p.get("title"),
                    "type": p.get("video_type"),
                    "status": p.get("status"),
                    "scenes": f"{p.get('rendered_scenes', 0)}/{p.get('scene_count', 0)}",
                    "runtime_sec": p.get("runtime_sec"),
                    "published": bool(p.get("published")),
                }
                for p in all_prods[:20]
            ]
            ctx_parts.append(f"User's Productions Library ({len(all_prods)} total): {json.dumps(prod_summary, ensure_ascii=False)}")
    except Exception:
        pass
    img_b64 = ""
    img_note = ""
    wants_visual = bool(req.include_visuals) or any(
        w in msg.lower() for w in ("evaluate", "review", "visual", "look", "frame", "video", "continuity", "lip sync", "quality", "critique", "inspect")
    )

    if req.production_id:
        folder = (user_root / req.production_id).resolve()
        if not str(folder).startswith(str(user_root.resolve())):
            folder = None
        if folder and folder.exists():
            ctx_parts.append(f"Active Production Folder: {folder.name}")
            rs_p = folder / "run_settings.json"
            if rs_p.exists():
                try:
                    rs = json.loads(rs_p.read_text(encoding="utf-8"))
                    ctx_parts.append(f"Run Settings: {json.dumps({k: rs.get(k) for k in ('video_type','doc_mode','style','language','languages','video_format','resolution','total_duration','static_camera','suno','suno_bgm','theme') if rs.get(k) is not None}, ensure_ascii=False)}")
                except Exception:
                    pass
            sb_p = folder / "storyboard.json"
            if sb_p.exists():
                try:
                    sb = json.loads(sb_p.read_text(encoding="utf-8"))
                    scenes_brief = [
                        {
                            "scene": sc.get("scene_number"),
                            "title": sc.get("title"),
                            "dur": sc.get("duration"),
                            "narration": sc.get("narration", ""),
                            "prompt": str(sc.get("prompt") or "")[:360],
                        }
                        for sc in (sb.get("scenes") or [])[:20]
                    ]
                    ctx_parts.append(f"Storyboard Title: {sb.get('title', '')}\nScenes ({len(sb.get('scenes') or [])}): {json.dumps(scenes_brief, ensure_ascii=False)}")
                except Exception:
                    pass
            # Probe final MP4 specs if present
            for cand in ("final_story_with_bgm.mp4", "final_story.mp4"):
                fp = folder / cand
                if fp.exists() and fp.stat().st_size > 10_000:
                    try:
                        pr = subprocess.check_output(
                            ["ffprobe", "-v", "error", "-show_entries", "format=duration,size:stream=codec_type,width,height,duration", "-of", "json", str(fp)],
                            timeout=6,
                        ).decode()
                        ctx_parts.append(f"Final MP4 ({cand}): {pr[:500]}")
                    except Exception:
                        pass
                    break
            if wants_visual:
                img_b64, img_note = _extract_contact_sheet_b64(folder)
                if img_note:
                    ctx_parts.append(f"Attached Visual Evidence: {img_note}")

    system_prompt = (
        "You are **Ask Lumina**, the built-in AI Film Producer, Visual Critic, Fact-Checker, and Prompt Engineer inside **Lumina Studio** "
        "(an enterprise AI Cinema SaaS powered by Gemini Flash Image, fal.ai Z-Image, LTX-2.5 1080p video + A2Vid lip-sync, Studio TTS, and Suno music).\n"
        "Your capabilities:\n"
        "1. **Evaluate Productions:** When a production & contact sheet are attached, give an honest, sharp director's critique (visual continuity, props, framing, factual accuracy, lip-sync/audio specs, and 2-3 concrete improvements).\n"
        "2. **Fact-Check Documentaries:** Verify real-world geography, history, landmarks, and statistics; flag any hallucinations or inaccuracies clearly.\n"
        "3. **Write Ready-to-Use Prompts & Scripts:** When a user asks for a prompt, script, lyrics, or YouTube title/hook, wrap the ready-to-paste prompt or script inside a clean fenced block (```prompt ... ``` or ```script ... ```) so the UI renders 1-click Copy / Use in Theme / Use as Script buttons!\n"
        "   - For **Reels**: prefer static smartphone-on-counter framing, mid-action blocking, explicit hero props, and natural everyday dialogue.\n"
        "   - For **Concerts**: never mention physical camera rigs like 'crane jib'; keep chorus on front-facing close-ups.\n"
        "   - For **Documentaries**: BBC/NatGeo pure observational cinematography (zero AI presenters), real verified facts, crisp natural daylight.\n"
        "4. **Answer App Questions:** Help users choose settings, understand stages, troubleshoot errors, or optimize GPU cost.\n"
        "Keep answers concise, structured with clear bullet points, and directly actionable.\n\n"
        "=== CURRENT WORKSPACE CONTEXT ===\n" + "\n".join(ctx_parts)
    )

    contents: list[dict[str, Any]] = []
    for h in (req.history or [])[-10:]:
        role = "model" if h.get("role") == "assistant" else "user"
        txt = str(h.get("text") or "").strip()
        if txt:
            contents.append({"role": role, "parts": [{"text": txt[:2500]}]})

    user_parts: list[dict[str, Any]] = [{"text": msg}]
    if img_b64:
        user_parts.append({"inline_data": {"mime_type": "image/jpeg", "data": img_b64}})
    contents.append({"role": "user", "parts": user_parts})

    body = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.6, "maxOutputTokens": 1800},
    }

    last_err = ""
    for model_name in ("gemini-2.5-flash", "gemini-flash-latest"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={gemini_key}"
        try:
            http_req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(http_req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            reply = data["candidates"][0]["content"]["parts"][0]["text"]
            return {
                "ok": True,
                "reply": reply,
                "model": model_name,
                "inspected_visuals": bool(img_b64),
                "visual_note": img_note,
            }
        except Exception as exc:
            last_err = str(exc)
    raise HTTPException(status_code=502, detail=f"Ask Lumina Gemini request failed: {last_err}")


@app.get("/api/dashboard")
def api_dashboard(request: Request, response: Response) -> dict[str, Any]:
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

    # Ensure active user session is tracked & touched in PostgreSQL
    try:
        em = str(user.get("email") or "").strip().lower()
        if em and pg_db.init_db():
            pg_db.upsert_user(em, _user_slug(em), str(user.get("name") or ""), str(user.get("plan") or "Pro Creator"), str(user.get("provider") or "google"))
            sid = request.cookies.get("lumina_session") or str(user.get("session_id") or "")
            if not sid:
                sid = uuid.uuid4().hex
                response.set_cookie(key="lumina_session", value=sid, httponly=True, samesite="lax", max_age=30 * 86400)
            sess = pg_db.get_session(sid)
            if not sess:
                ip = request.client.host if request.client else ""
                ua = request.headers.get("user-agent", "")
                pg_db.create_session(sid, em, provider=str(user.get("provider") or "google"), ip_address=ip, user_agent=ua)
    except Exception:
        pass

    _sync_running_worker_jobs(user)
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

    # Include recent running/failed jobs that aborted before creating a disk folder so they stay visible in the Productions list!
    existing_folders = {str(p.get("folder") or "") for p in prods}
    for jid, j in sorted(_ACTIVE_JOBS.items(), key=lambda kv: float(kv[1].get("started_ts") or 0), reverse=True):
        if str(j.get("user_email") or "").lower() != user_email:
            continue
        jst = str(j.get("status") or "").lower()
        if jst not in ("running", "failed"):
            continue
        jdir = str(j.get("story_dir") or "")
        if jdir and jdir in existing_folders:
            if jst == "failed":
                for p in prods:
                    if str(p.get("folder") or "") == jdir and p.get("status") != "completed":
                        p["status"] = "failed"
                        p["job_id"] = jid
            continue
        jlogs = j.get("logs") or []
        err_msg = str(j.get("error") or "").strip() or next(
            (ln.strip() for ln in reversed(jlogs) if any(k in ln for k in ("RuntimeError:", "HTTP Error", "Pre-Production aborted", "Error:"))),
            "",
        )
        ui_in = j.get("user_inputs") or {}
        prods.insert(
            0,
            {
                "id": f"__job__{jid}",
                "job_id": jid,
                "title": str(j.get("title") or ui_in.get("theme") or jid)[:70],
                "video_type": str(j.get("video_type") or ui_in.get("video_type") or "documentary"),
                "status": "failed" if jst == "failed" else "in_progress",
                "languages": [str(ui_in.get("language") or "English")],
                "scene_count": 0,
                "rendered_scenes": 0,
                "runtime_sec": int(ui_in.get("total_duration") or 0),
                "process_sec": round(max(0.0, float(j.get("ended_ts") or time.time()) - float(j.get("started_ts") or time.time())), 1),
                "published": False,
                "thumbnail_url": "",
                "folder": jdir,
                "error_message": err_msg,
            },
        )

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
    """Quick non-blocking check of Video GPU (RTX 5090 prod) and dedicated Image GPU (RTX 3090 image)."""
    def _probe(url: str, timeout: float = 2.0) -> dict[str, Any] | None:
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            return None

    sys.path.insert(0, str(PROJECT_ROOT / "api"))
    from test_api_client import discover_api_url

    video_online = False
    video_url: str | None = None
    video_details: dict[str, Any] | None = None
    err_msg = ""

    local_d = _probe("http://127.0.0.1:8080", timeout=1.2)
    if local_d is not None:
        video_online, video_url, video_details = True, "http://127.0.0.1:8080", local_d
    else:
        try:
            u = discover_api_url(str(DEFAULT_CONFIG_PATH), "prod", 8080)
            d = _probe(u, timeout=2.0)
            if d is not None:
                video_online, video_url, video_details = True, u, d
        except Exception as exc:
            err_msg = str(exc)

    img_online = False
    img_url: str | None = None
    img_details: dict[str, Any] | None = None
    try:
        iu = (os.environ.get("VAST_IMAGE_API_URL") or "").strip() or discover_api_url(str(DEFAULT_CONFIG_PATH), "image", 8080)
        if iu and iu.rstrip("/") != (video_url or "").rstrip("/"):
            id_data = _probe(iu.rstrip("/"), timeout=2.0)
            if id_data is not None:
                img_online, img_url, img_details = True, iu.rstrip("/"), id_data
    except Exception:
        pass

    return {
        "online": video_online,
        "url": video_url,
        "details": video_details,
        "topology": "split" if (video_online and img_online) else "single",
        "image_gpu": {"online": img_online, "url": img_url, "details": img_details},
        **({"error": err_msg} if (not video_online and err_msg) else {}),
    }


@app.get("/api/analytics/benchmarks")
def api_get_benchmarks() -> dict[str, Any]:
    """Return PostgreSQL historical MAX timing, artifact counts, and estimated cost per (type, mode, model, stage)."""
    gpu_hr_rate = 0.576
    try:
        st_path = PROJECT_ROOT / ".vast_instance_state.json"
        if st_path.exists():
            st_data = json.loads(st_path.read_text(encoding="utf-8"))
            items = st_data if isinstance(st_data, list) else list(st_data.values()) if isinstance(st_data, dict) else []
            for it in items:
                if isinstance(it, dict) and float(it.get("dph_total") or 0) > 0:
                    gpu_hr_rate = round(float(it["dph_total"]), 3)
                    break
    except Exception:
        pass

    unit_costs = {
        "gpu_hourly_usd": gpu_hr_rate,
        "fal_zimage_per_img_usd": 0.008,
        "gemini_flash_per_img_usd": 0.039,
        "gemini_pro_per_img_usd": 0.14,
        "gemini_llm_per_run_usd": 0.015,
        "gemini_tts_per_scene_usd": 0.004,
        "suno_per_track_usd": 0.04,
    }

    def _estimate_row_cost(stage_id: str, model_name: str, artifacts: int, sec: float) -> float:
        m = (model_name or "").lower()
        if stage_id == "pre_production":
            return unit_costs["gemini_llm_per_run_usd"]
        if stage_id == "audio_music":
            return round(unit_costs["suno_per_track_usd"] * max(1, artifacts), 4)
        if stage_id == "tts_narration":
            if "edge" in m:
                return 0.0
            return round(unit_costs["gemini_tts_per_scene_usd"] * max(1, artifacts), 4)
        if stage_id == "visual_assets":
            if "fal" in m:
                return round(unit_costs["fal_zimage_per_img_usd"] * max(1, artifacts), 4)
            if "gemini" in m:
                return round(unit_costs["gemini_flash_per_img_usd"] * max(1, artifacts), 4)
            return round((sec / 3600.0) * gpu_hr_rate, 4)
        if stage_id == "video_render":
            return round((sec / 3600.0) * gpu_hr_rate, 4)
        if stage_id in ("assembly", "publish_channel"):
            return 0.0
        if stage_id == "total":
            img_c = (unit_costs["fal_zimage_per_img_usd"] if "fal" in m else unit_costs["gemini_flash_per_img_usd"] if "gemini" in m else 0.0) * max(1, artifacts)
            gpu_c = (sec / 3600.0) * gpu_hr_rate * 0.78
            return round(img_c + gpu_c + unit_costs["gemini_llm_per_run_usd"] + unit_costs["suno_per_track_usd"], 4)
        return 0.0

    rows = pg_db.list_stage_benchmarks()
    for r in rows:
        r["est_cost_usd"] = round(_estimate_row_cost(r["stage_id"], r["model_name"], r["max_artifacts"], r["max_sec"]), 4)

    return {
        "ok": True,
        "gpu_hourly_usd": gpu_hr_rate,
        "unit_costs": unit_costs,
        "total_combinations": len(rows),
        "total_samples": sum(r["samples"] for r in rows),
        "rows": rows,
    }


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

    # 1b) PostgreSQL Metadata DB (Multi-User SaaS Single Source of Truth)
    t_pg = time.perf_counter()
    pg_health = pg_db.get_health_summary()
    services.append({
        "name": "PostgreSQL Metadata DB (SaaS Source of Truth)",
        "category": "Core Engine",
        "status": "healthy" if pg_health.get("online") else "down",
        "detail": f"{pg_health.get('detail')} • media={pg_health.get('storage_backend', 'local')}",
        "latency_ms": int((time.perf_counter() - t_pg) * 1000),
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
        ltx_warm = ", LTX-2.5 Warm 🔥" if det.get("ltx_daemon_warm") else ""
        services.append({
            "name": "Vast.ai Video GPU API (RTX 5090 — LTX-2.5)",
            "category": "GPU Inference",
            "status": "healthy",
            "detail": f"{gpu_st.get('url')} • workers={det.get('gpu_workers', 1)}, queue={det.get('queue_size', 0)}{ltx_warm}",
            "latency_ms": api_ms,
        })
    else:
        services.append({
            "name": "Vast.ai Video GPU API (RTX 5090 — LTX-2.5)",
            "category": "GPU Inference",
            "status": "down",
            "detail": str(gpu_st.get("error") or "Unreachable (run `vast.bat video provision`)"),
            "latency_ms": api_ms,
        })
    img_gpu = gpu_st.get("image_gpu") or {}
    if img_gpu.get("online"):
        idet = img_gpu.get("details") or {}
        cached_m = ", ".join(idet.get("cached_image_models") or []) or "ready"
        services.append({
            "name": "Vast.ai Image GPU API (RTX 3090 — Z-Image / FLUX)",
            "category": "GPU Inference",
            "status": "healthy",
            "detail": f"{img_gpu.get('url')} • Split-GPU cached: {cached_m}",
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
def api_auth_google(req: GoogleAuthReq, request: Request, response: Response) -> dict[str, Any]:
    db = _load_db()
    session_id = uuid.uuid4().hex
    db["user"] = {
        "name": req.name,
        "email": req.email,
        "picture": req.picture,
        "provider": req.provider,
        "plan": "Pro Creator",
        "session_id": session_id,
        "signed_in_at": datetime.now().isoformat(timespec="seconds"),
    }
    _save_db(db)
    try:
        em = req.email.strip().lower()
        pg_db.upsert_user(em, _user_slug(em), req.name, "Pro Creator", req.provider)
        ip = request.client.host if request.client else ""
        ua = request.headers.get("user-agent", "")
        pg_db.create_session(session_id, em, provider=req.provider, ip_address=ip, user_agent=ua)
    except Exception:
        pass
    response.set_cookie(
        key="lumina_session",
        value=session_id,
        httponly=True,
        samesite="lax",
        max_age=30 * 86400,
    )
    return {"ok": True, "user": db["user"], "session_id": session_id}


@app.post("/api/auth/signout")
def api_auth_signout(request: Request, response: Response) -> dict[str, Any]:
    db = _load_db()
    sid = request.cookies.get("lumina_session") or str((db.get("user") or {}).get("session_id") or "")
    if sid:
        try:
            pg_db.revoke_session(sid)
        except Exception:
            pass
    db["user"] = None
    _save_db(db)
    response.delete_cookie("lumina_session")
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

    # Prefer full youtube_packaging_<lang>.txt DESCRIPTION (case-insensitive; never overwrite a localized desc with base youtube_packaging.txt!)
    txt_cands = [folder / f"youtube_packaging_{lang_slug}.txt"]
    if not desc:
        txt_cands.append(folder / "youtube_packaging.txt")
    for txt_cand in txt_cands:
        if txt_cand.exists():
            try:
                raw_txt = txt_cand.read_text(encoding="utf-8")
                m_desc = re.search(r"DESCRIPTION:\s*\n(.*?)(?:\n\s*TAGS:|\n\s*HASHTAGS:|\n\s*PINNED COMMENT:|\Z)", raw_txt, re.S | re.I)
                if m_desc and m_desc.group(1).strip():
                    desc = m_desc.group(1).strip()
                    break
            except Exception:
                pass
    if hashtags and hashtags not in desc:
        desc = f"{desc}\n\n{hashtags}".strip()

    vtype = str(rs.get("video_type") or "documentary").lower()
    cat_id = "19" if vtype == "tour" else ("27" if vtype == "documentary" else ("10" if vtype in {"music_video", "dance", "concert", "jam_session", "psytrance", "devotional"} else "24"))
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


_OAUTH_PENDING: dict[str, dict[str, Any]] = {}


@app.post("/api/channels/{channel_id}/authorize")
def api_authorize_channel_oauth(channel_id: str, request: Request) -> dict[str, Any]:
    """Generate a Google OAuth consent URL using FastAPI's loopback callback on port 8765
    (works 100% inside Docker containers — opens directly in the user's host browser!)."""
    user, _ = _require_user()
    udb = _load_user_db(user)
    ch = next((c for c in (udb.get("channels") or []) if c.get("id") == channel_id), None)
    if not ch:
        raise HTTPException(status_code=404, detail="Channel not found")
    cred_dir = _get_credentials_dir(user)
    cred_file = cred_dir / f"{channel_id}_credentials.json"
    if not cred_file.exists():
        raise HTTPException(status_code=400, detail="Upload the YouTube OAuth client_secret.json credentials file first.")

    try:
        from google_auth_oauthlib.flow import Flow

        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
        base = str(request.base_url).rstrip("/")
        redirect_uri = f"{base}/api/channels/oauth/callback"
        flow = Flow.from_client_secrets_file(
            str(cred_file),
            scopes=YOUTUBE_UPLOAD_SCOPES,
            redirect_uri=redirect_uri,
        )
        auth_url, oauth_state = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
        )
        _OAUTH_PENDING[oauth_state] = {
            "channel_id": channel_id,
            "user": user,
            "cred_file": str(cred_file),
            "redirect_uri": redirect_uri,
            "code_verifier": getattr(flow, "code_verifier", None),
        }
        _OAUTH_STATUS[channel_id] = {"state": "pending", "error": ""}
        return {
            "ok": True,
            "state": "pending",
            "auth_url": auth_url,
            "message": "Opening Google Sign-In in a new browser tab. Click Allow to authorize your YouTube channel.",
        }
    except Exception as exc:
        _OAUTH_STATUS[channel_id] = {"state": "error", "error": str(exc)}
        raise HTTPException(status_code=500, detail=f"Could not initialize YouTube OAuth: {exc}") from exc


@app.get("/api/channels/oauth/callback", response_class=HTMLResponse)
def api_channel_oauth_callback(state: str = "", code: str = "", error: str = "") -> HTMLResponse:
    """Google OAuth loopback redirect endpoint — exchanges code for YouTube token and saves privately."""
    pending = _OAUTH_PENDING.pop(state, None) if state else None
    if error:
        if pending:
            _OAUTH_STATUS[pending["channel_id"]] = {"state": "error", "error": error}
        return HTMLResponse(
            f"<html><body style='font-family:sans-serif;padding:40px;text-align:center'><h2>YouTube Authorization Cancelled</h2><p>{error}</p><p>You can close this tab.</p></body></html>",
            status_code=400,
        )
    if not pending or not code:
        return HTMLResponse(
            "<html><body style='font-family:sans-serif;padding:40px;text-align:center'><h2>OAuth Session Expired</h2><p>Please close this tab and click Authorize YouTube again in Lumina Studio.</p></body></html>",
            status_code=400,
        )
    channel_id = pending["channel_id"]
    user = pending["user"]
    try:
        from google_auth_oauthlib.flow import Flow
        from googleapiclient.discovery import build

        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
        flow = Flow.from_client_secrets_file(
            pending["cred_file"],
            scopes=YOUTUBE_UPLOAD_SCOPES,
            redirect_uri=pending["redirect_uri"],
            state=state,
        )
        if pending.get("code_verifier"):
            flow.code_verifier = pending["code_verifier"]
        flow.fetch_token(code=code)
        creds = flow.credentials

        cred_dir = _get_credentials_dir(user)
        tok_path = cred_dir / f"{channel_id}_token.json"
        tok_path.write_text(creds.to_json(), encoding="utf-8")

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
        return HTMLResponse(
            "<html><body style='font-family:system-ui,sans-serif;background:#0f172a;color:#f8fafc;display:flex;align-items:center;justify-content:center;height:100vh;margin:0'>"
            "<div style='background:#1e293b;padding:36px 44px;border-radius:18px;border:1px solid #10b981;text-align:center;max-width:440px'>"
            "<div style='font-size:40px;margin-bottom:10px'>✅</div>"
            "<h2 style='margin:0 0 8px 0'>YouTube Channel Authorized!</h2>"
            "<p style='color:#94a3b8;font-size:14px;margin:0 0 18px 0'>Lumina Studio is now connected for Private-first publishing. You can close this tab.</p>"
            "<script>setTimeout(()=>window.close(), 1800);</script>"
            "</div></body></html>"
        )
    except Exception as exc:
        _OAUTH_STATUS[channel_id] = {"state": "error", "error": str(exc)}
        return HTMLResponse(
            f"<html><body style='font-family:sans-serif;padding:40px;text-align:center'><h2>YouTube OAuth Error</h2><pre style='color:#e11d48'>{exc}</pre></body></html>",
            status_code=500,
        )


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
    try:
        pg_db.delete_channel(str(user.get("email") or ""), channel_id)
    except Exception:
        pass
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
            if not child.is_dir() or child.name in ("cache", "reference_library", ".lumina_credentials", "_trash"):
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
        img_gpu = gpu_st.get("image_gpu") or {}
        api_url = (
            str(img_gpu["url"]).rstrip("/")
            if (img_gpu.get("online") and img_gpu.get("url"))
            else (str(gpu_st["url"]).rstrip("/") if (gpu_st.get("online") and gpu_st.get("url")) else "")
        )
        if not api_url:
            raise HTTPException(
                status_code=503,
                detail="Vast.ai GPU API is offline. Start an instance (`vast.bat image provision` or `vast.bat prod provision`) or switch model to Gemini.",
            )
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
    try:
        pg_db.set_production_published(str(user.get("email") or ""), prod_id, pub[prod_id]["published"], pub[prod_id]["platforms"])
    except Exception:
        pass
    return {"ok": True, "record": pub[prod_id]}


@app.post("/api/productions/{prod_id:path}/settings")
def api_update_production_settings(prod_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Update a production's settings in PostgreSQL (single source of truth) and mirror to run_settings.json."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")

    rs_path = folder / "run_settings.json"
    rs: dict[str, Any] = {}
    if rs_path.exists():
        try:
            rs = json.loads(rs_path.read_text(encoding="utf-8"))
        except Exception:
            rs = {}

    allowed_keys = {
        "image_backend",
        "edit_backend_image",
        "style",
        "resolution",
        "narrator",
        "tts_narrator",
        "suno",
        "suno_bgm",
        "suno_tags",
        "map_overlay",
        "map_style",
        "upscale",
        "studio_mode",
        "create_short",
        "video_format",
    }
    for k, v in (payload or {}).items():
        if k in allowed_keys:
            rs[k] = v

    rs_path.write_text(json.dumps(rs, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # Sync immediately to PostgreSQL
    try:
        email = str(user.get("email") or "").strip().lower()
        existing = pg_db.get_production(email, prod_id)
        if existing:
            prod_doc = {
                "id": prod_id,
                "folder": str(folder),
                "title": existing.get("title") or folder.name,
                "webseries": existing.get("webseries") or "",
                "video_type": existing.get("video_type") or rs.get("video_type") or "skit",
                "doc_mode": existing.get("doc_mode") or rs.get("doc_mode") or "",
                "style": str(rs.get("style") or existing.get("style") or "realistic"),
                "format": str(rs.get("video_format") or existing.get("format") or "short"),
                "resolution": str(rs.get("resolution") or existing.get("resolution") or "1080p"),
                "languages": existing.get("languages") or ["English"],
                "scene_count": existing.get("scene_count") or 0,
                "rendered_scenes": existing.get("rendered_scenes") or 0,
                "map_count": existing.get("map_count") or 0,
                "final_files": existing.get("final_files") or [],
                "thumbnail_url": existing.get("thumbnail_url"),
                "status": existing.get("status") or "draft",
                "runtime_sec": existing.get("runtime_sec") or 0,
                "process_sec": existing.get("process_sec") or 0,
                "published": bool(existing.get("published", False)),
                "published_platforms": existing.get("published_platforms") or [],
                "mtime": time.time(),
            }
            pg_db.upsert_production(email, prod_doc, run_settings=rs)
    except Exception:
        pass

    return {"ok": True, "settings": rs}


@app.post("/api/productions/{prod_id:path}/clear-stage")
def api_clear_stage_artifacts(prod_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Delete all generated artifacts for a specific stage so the user can switch models/settings and Resume cleanly."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")

    stage = str((payload or {}).get("stage") or "").strip().lower()
    patterns_by_stage: dict[str, list[str]] = {
        "visual_assets": ["scene_*_keyframe*.png", "env_*.png", "char_*.png", "thumbnail*.png"],
        "video_render": ["scene_*.mp4", "map_*.mp4", "final_story*.mp4", "short_*.mp4"],
        "tts_narration": ["scene_*_narration*.mp3", "scene_*_dialogue*.mp3"],
        "assembly": ["final_story*.mp4", "short_*.mp4"],
    }
    patterns = patterns_by_stage.get(stage)
    if not patterns:
        raise HTTPException(status_code=400, detail=f"Unsupported stage to clear: {stage}")

    deleted: list[str] = []
    for pat in patterns:
        for f in folder.glob(pat):
            if f.is_file():
                try:
                    f.unlink()
                    deleted.append(f.name)
                except Exception:
                    pass

    # Clean deleted entries from artifact_timings.json
    at_file = folder / "artifact_timings.json"
    if at_file.exists() and deleted:
        try:
            at_data = json.loads(at_file.read_text(encoding="utf-8"))
            if isinstance(at_data, dict):
                for nm in deleted:
                    at_data.pop(nm, None)
                at_file.write_text(json.dumps(at_data, indent=2) + "\n", encoding="utf-8")
        except Exception:
            pass

    # Refresh PostgreSQL index immediately
    try:
        _discover_productions(user)
    except Exception:
        pass

    return {"ok": True, "stage": stage, "deleted_count": len(deleted), "deleted": deleted}


@app.post("/api/productions/create")
def api_create_production(req: CreateProductionReq) -> dict[str, Any]:
    user, user_root = _require_user()
    job_id = f"job_{int(time.time() * 1000)}"
    cmd = [sys.executable, str(SCRIPTS_DIR / "create_story.py"), "--dest", str(user_root)]

    if req.webseries.strip():
        cmd += ["--webseries", req.webseries.strip()]
    else:
        cmd += ["--type", req.video_type]

    if req.video_type in ("documentary", "tour") and req.doc_mode:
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
    if req.deep_auto and req.video_type in ("documentary", "tour"):
        cmd += ["--deep-auto", "--max-duration", str(req.max_duration or 1500)]
    elif req.total_duration:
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
    if req.video_type in ("documentary", "tour"):
        cmd += ["--narrator", req.narrator, "--tts-narrator", req.tts_narrator, "--map-style", req.map_style, "--map-overlay", req.map_overlay]
    if req.tts_dialogue is True:
        cmd.append("--tts-dialogue")
    elif req.tts_dialogue is False:
        cmd.append("--no-tts-dialogue")
    if req.static_camera and req.video_type == "skit" and req.video_format == "short":
        cmd.append("--static-camera")
    custom_script_file_path = ""
    if (req.custom_script or "").strip():
        scripts_dir = user_root / "_scripts"
        scripts_dir.mkdir(parents=True, exist_ok=True)
        sf = scripts_dir / f"{job_id}_custom_script.txt"
        sf.write_text(req.custom_script.strip() + "\n", encoding="utf-8")
        custom_script_file_path = str(sf)
        cmd += ["--custom-script-file", custom_script_file_path]
        if req.polish_script:
            cmd.append("--polish-script")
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
            "req_params": {
                "theme": req.theme.strip(),
                "video_type": req.video_type,
                "doc_mode": req.doc_mode,
                "webseries": req.webseries.strip(),
                "studio_mode": str(req.studio_mode or "prod").strip().lower(),
                "video_format": req.video_format,
                "resolution": eff_res,
                "total_duration": req.total_duration,
                "deep_auto": bool(req.deep_auto),
                "max_duration": int(req.max_duration or 1500),
                "languages": list(req.languages or []),
                "style": req.style,
                "image_backend": eff_img_be or "auto",
                "edit_backend_image": req.edit_backend_image.strip() or "gemini",
                "suno": bool(req.suno or req.suno_bgm),
                "tts_narrator": req.tts_narrator,
                "tts_dialogue": req.tts_dialogue,
                "static_camera": bool(req.static_camera and req.video_type == "skit" and req.video_format == "short"),
                "has_custom_script": bool(custom_script_file_path),
                "polish_script": bool(req.polish_script and custom_script_file_path),
                "continent": req.continent.strip(),
                "region": req.region.strip(),
                "country": req.country.strip(),
                "city": req.city.strip(),
                "create_short": bool(req.video_format == "long" and req.create_short),
            },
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


_TRASH_RETENTION_DEFAULT_DAYS = 7


def _get_trash_retention_days() -> int:
    """Read `[studio].trash_retention_days` live from config.toml (e.g. 7 or 30; default 7)."""
    try:
        cfg = load_config(DEFAULT_CONFIG_PATH)
        val = int((cfg.get("studio") or {}).get("trash_retention_days", _TRASH_RETENTION_DEFAULT_DAYS))
        return max(1, val)
    except Exception:
        return _TRASH_RETENTION_DEFAULT_DAYS


def _get_trash_root(user_root: Path) -> Path:
    troot = user_root / "_trash"
    troot.mkdir(parents=True, exist_ok=True)
    return troot


def _folder_size_and_count(folder: Path) -> tuple[float, int]:
    total_bytes = 0
    count = 0
    try:
        for p in folder.rglob("*"):
            if p.is_file() and p.name != ".deleted_meta.json":
                count += 1
                try:
                    total_bytes += p.stat().st_size
                except Exception:
                    pass
    except Exception:
        pass
    return round(total_bytes / (1024 * 1024), 1), count


def _purge_expired_trash(user_root: Path) -> int:
    """Permanently remove any trashed production older than _TRASH_RETENTION_DAYS (7 days)."""
    troot = user_root / "_trash"
    if not troot.exists():
        return 0
    now_ts = time.time()
    cutoff = _get_trash_retention_days() * 86400
    purged = 0
    for item in list(troot.iterdir()):
        if not item.is_dir():
            continue
        meta_path = item / ".deleted_meta.json"
        del_ts = 0.0
        if meta_path.exists():
            try:
                del_ts = float(json.loads(meta_path.read_text(encoding="utf-8")).get("deleted_at") or 0.0)
            except Exception:
                del_ts = 0.0
        if del_ts <= 0:
            try:
                del_ts = item.stat().st_mtime
            except Exception:
                del_ts = now_ts
        if (now_ts - del_ts) >= cutoff:
            try:
                shutil.rmtree(item, ignore_errors=True)
                purged += 1
            except Exception:
                pass
    return purged


@app.delete("/api/productions/{prod_id:path}")
def api_delete_production(prod_id: str) -> dict[str, Any]:
    """Soft-delete a production by moving it into _trash/ for 7 days before automatic permanent purge."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    if folder.name in {"cache", "reference_library", ".lumina_credentials", "webseries", "series", "_trash"}:
        raise HTTPException(status_code=400, detail="Cannot delete protected studio folder.")

    # Stop any running job targeting this folder (both in local _ACTIVE_JOBS AND directly in lumina-story-worker!)
    stopped_jids: set[str] = set()
    with _JOBS_LOCK:
        for jid, job in list(_ACTIVE_JOBS.items()):
            if job.get("story_dir") == str(folder) and job.get("status") == "running":
                job["status"] = "stopped"
                stopped_jids.add(jid)
    if STORY_WORKER_URL:
        try:
            with urllib.request.urlopen(f"{STORY_WORKER_URL}/jobs", timeout=4) as rw:
                wj = json.loads(rw.read().decode("utf-8"))
            for j in (wj.get("jobs") or []):
                if j.get("status") == "running" and j.get("story_dir") and Path(str(j["story_dir"])).resolve() == folder:
                    stopped_jids.add(str(j["job_id"]))
        except Exception:
            pass
        for jid in stopped_jids:
            try:
                req = urllib.request.Request(f"{STORY_WORKER_URL}/jobs/{jid}/stop", method="POST")
                with urllib.request.urlopen(req, timeout=4):
                    pass
            except Exception:
                pass

    # Extract title & video_type metadata before moving to _trash/
    prod_title = folder.name
    prod_vtype = "documentary"
    sb_file = folder / "storyboard.json"
    if sb_file.exists():
        try:
            sb_data = json.loads(sb_file.read_text(encoding="utf-8"))
            prod_title = str(sb_data.get("title") or prod_title)
            prod_vtype = str(sb_data.get("video_type") or prod_vtype)
        except Exception:
            pass
    meta_file = folder / "production_meta.json"
    if meta_file.exists():
        try:
            pm = json.loads(meta_file.read_text(encoding="utf-8"))
            prod_title = str(pm.get("title") or prod_title)
            prod_vtype = str(pm.get("video_type") or prod_vtype)
        except Exception:
            pass

    troot = _get_trash_root(user_root)
    safe_slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", prod_id).strip("_") or folder.name
    trash_id = f"{safe_slug}__{int(time.time())}"
    trash_dest = troot / trash_id
    shutil.move(str(folder), str(trash_dest))

    now_ts = time.time()
    ret_days = _get_trash_retention_days()
    try:
        (trash_dest / ".deleted_meta.json").write_text(
            json.dumps(
                {
                    "trash_id": trash_id,
                    "original_rel_id": prod_id,
                    "title": prod_title,
                    "video_type": prod_vtype,
                    "deleted_at": now_ts,
                    "expires_at": now_ts + (ret_days * 86400),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass

    _purge_expired_trash(user_root)
    udb = _load_user_db(user)
    if isinstance(udb.get("published"), dict):
        udb["published"].pop(prod_id, None)
    _save_user_db(user, udb)
    try:
        pg_db.delete_production(str(user.get("email") or ""), prod_id)
    except Exception:
        pass
    return {"ok": True, "trashed": prod_id, "trash_id": trash_id, "retention_days": ret_days}


@app.get("/api/trash")
def api_list_trash() -> dict[str, Any]:
    """List soft-deleted productions in _trash/ after auto-purging any items older than configured retention days."""
    user, user_root = _require_user()
    ret_days = _get_trash_retention_days()
    purged = _purge_expired_trash(user_root)
    troot = user_root / "_trash"
    items: list[dict[str, Any]] = []
    now_ts = time.time()
    if troot.exists():
        for folder in sorted(troot.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not folder.is_dir():
                continue
            meta: dict[str, Any] = {}
            mp = folder / ".deleted_meta.json"
            if mp.exists():
                try:
                    meta = json.loads(mp.read_text(encoding="utf-8"))
                except Exception:
                    meta = {}
            deleted_at = float(meta.get("deleted_at") or folder.stat().st_mtime)
            expires_at = deleted_at + (ret_days * 86400)
            days_left = max(0, int((expires_at - now_ts + 86399) // 86400))
            size_mb, file_count = _folder_size_and_count(folder)
            items.append(
                {
                    "trash_id": folder.name,
                    "original_rel_id": str(meta.get("original_rel_id") or folder.name),
                    "title": str(meta.get("title") or folder.name),
                    "video_type": str(meta.get("video_type") or "documentary"),
                    "deleted_at": deleted_at,
                    "expires_at": expires_at,
                    "days_left": days_left,
                    "size_mb": size_mb,
                    "file_count": file_count,
                }
            )
    total_mb = round(sum(it["size_mb"] for it in items), 1)
    return {
        "items": items,
        "count": len(items),
        "total_mb": total_mb,
        "retention_days": ret_days,
        "auto_purged": purged,
    }


@app.post("/api/trash/{trash_id}/restore")
def api_restore_trash_item(trash_id: str) -> dict[str, Any]:
    """Restore a soft-deleted production from _trash/ back to active productions and re-sync Postgres."""
    user, user_root = _require_user()
    troot = _get_trash_root(user_root)
    src = (troot / Path(trash_id).name).resolve()
    if not src.exists() or not src.is_dir() or troot.resolve() not in src.parents:
        raise HTTPException(status_code=404, detail="Deleted item not found in Trash")
    mp = src / ".deleted_meta.json"
    orig_rel = src.name.split("__")[0]
    if mp.exists():
        try:
            meta = json.loads(mp.read_text(encoding="utf-8"))
            orig_rel = str(meta.get("original_rel_id") or orig_rel)
        except Exception:
            pass
    dest = (user_root / orig_rel).resolve()
    if user_root.resolve() not in dest.parents:
        dest = (user_root / Path(orig_rel).name).resolve()
    if dest.exists():
        dest = dest.parent / f"{dest.name}_restored_{int(time.time())}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if mp.exists():
        mp.unlink(missing_ok=True)
    shutil.move(str(src), str(dest))
    try:
        _discover_productions(user, force_sync=True)
    except Exception:
        pass
    return {"ok": True, "restored_id": dest.relative_to(user_root).as_posix()}


@app.delete("/api/trash/{trash_id}")
def api_purge_trash_item(trash_id: str) -> dict[str, Any]:
    """Permanently delete a single item from _trash/."""
    user, user_root = _require_user()
    troot = _get_trash_root(user_root)
    target = (troot / Path(trash_id).name).resolve()
    if not target.exists() or not target.is_dir() or troot.resolve() not in target.parents:
        raise HTTPException(status_code=404, detail="Deleted item not found in Trash")
    shutil.rmtree(target, ignore_errors=False)
    return {"ok": True, "purged": trash_id}


@app.delete("/api/trash")
def api_empty_trash() -> dict[str, Any]:
    """Permanently delete all items in the signed-in user's _trash/ folder."""
    user, user_root = _require_user()
    troot = user_root / "_trash"
    removed = 0
    if troot.exists():
        for item in list(troot.iterdir()):
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
                removed += 1
    return {"ok": True, "removed": removed}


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
    elif model_choice in {"tts-gemini", "tts-azure", "tts-edge", "tts-elevenlabs"}:
        extra_flags += ["--tts-narrator", model_choice.split("-", 1)[1]]
    elif model_choice == "gemini-female":
        extra_flags += ["--tts-narrator", "gemini", "--narrator", "female"]
    elif model_choice == "gemini-male":
        extra_flags += ["--tts-narrator", "gemini", "--narrator", "male"]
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
def api_stop_job(job_id: str, prod_id: str = "") -> dict[str, Any]:
    user, user_root = _require_user()
    pid = None
    target_dir = (user_root / prod_id).resolve() if prod_id else None
    with _JOBS_LOCK:
        job = _ACTIVE_JOBS.get(job_id)
        if job:
            if str(job.get("user_email") or "").lower() != str(user.get("email") or "").lower():
                raise HTTPException(status_code=403, detail="Forbidden")
            pid = job.get("pid")
            job["status"] = "stopped"
            if not target_dir and job.get("story_dir"):
                target_dir = Path(str(job["story_dir"])).resolve()
        if target_dir:
            for j in _ACTIVE_JOBS.values():
                if j.get("story_dir") and Path(str(j["story_dir"])).resolve() == target_dir:
                    j["status"] = "stopped"
    if target_dir and target_dir.exists():
        (target_dir / ".pending_gpu_job.json").unlink(missing_ok=True)
    if STORY_WORKER_URL:
        stop_ids: set[str] = {job_id}
        if target_dir:
            try:
                with urllib.request.urlopen(f"{STORY_WORKER_URL}/jobs", timeout=4) as rw:
                    wj = json.loads(rw.read().decode("utf-8"))
                for j in (wj.get("jobs") or []):
                    if j.get("status") == "running" and j.get("story_dir") and Path(str(j["story_dir"])).resolve() == target_dir:
                        stop_ids.add(str(j["job_id"]))
            except Exception:
                pass
        stopped_any = False
        for sid in stop_ids:
            try:
                req = urllib.request.Request(f"{STORY_WORKER_URL}/jobs/{sid}/stop", method="POST")
                with urllib.request.urlopen(req, timeout=5):
                    stopped_any = True
            except Exception:
                pass
        if not stopped_any and not job:
            return {"ok": True, "already_stopped": True}
        # Also cancel any active GPU render on Vast.ai if no other worker jobs are running
        try:
            with urllib.request.urlopen(f"{STORY_WORKER_URL}/health", timeout=3) as rh:
                wh = json.loads(rh.read().decode("utf-8"))
            if int(wh.get("active_jobs") or 0) == 0:
                gpu_st = api_gpu_status()
                if gpu_st.get("online") and gpu_st.get("url"):
                    c_req = urllib.request.Request(f"{str(gpu_st['url']).rstrip('/')}/gpu/cancel", method="POST")
                    with urllib.request.urlopen(c_req, timeout=4):
                        pass
        except Exception:
            pass
    elif pid:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, check=False)
            else:
                os.kill(int(pid), 9)
        except Exception:
            pass
    return {"ok": True}


@app.get("/api/workflow/job/{job_id}")
def api_workflow_by_job(job_id: str) -> dict[str, Any]:
    user, user_root = _require_user()
    _sync_running_worker_jobs(user)
    with _JOBS_LOCK:
        job = _ACTIVE_JOBS.get(job_id)
    if not job and STORY_WORKER_URL:
        try:
            with urllib.request.urlopen(f"{STORY_WORKER_URL}/jobs/{job_id}", timeout=3) as rw:
                wj = json.loads(rw.read().decode("utf-8"))
            if isinstance(wj, dict) and wj.get("job_id"):
                story_dir = str(wj.get("story_dir") or "")
                job = {
                    "job_id": job_id,
                    "user_email": str(user.get("email") or "").lower(),
                    "title": str(wj.get("title") or (Path(story_dir).name if story_dir else "Active Production")),
                    "video_type": str(wj.get("video_type") or "documentary"),
                    "status": str(wj.get("status") or "running"),
                    "started_ts": float(wj.get("started_ts") or time.time()),
                    "story_dir": story_dir,
                    "logs": wj.get("logs") if isinstance(wj.get("logs"), list) else [],
                    "user_inputs": wj.get("user_inputs") if isinstance(wj.get("user_inputs"), dict) else {},
                }
                with _JOBS_LOCK:
                    _ACTIVE_JOBS[job_id] = job
        except Exception:
            pass
    if not job:
        try:
            job = pg_db.get_job(job_id)
        except Exception:
            job = None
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
    if matched_job is None and STORY_WORKER_URL:
        try:
            with urllib.request.urlopen(f"{STORY_WORKER_URL}/jobs", timeout=3) as r_wj:
                wdata = json.loads(r_wj.read().decode("utf-8"))
            for wj in reversed(wdata.get("jobs") or []):
                if wj.get("story_dir") == str(folder) and wj.get("status") == "running":
                    matched_job = wj
                    break
        except Exception:
            pass
    return _build_workflow_snapshot(folder, user_root, job=matched_job)


@app.get("/api/timeline/{prod_id:path}")
def api_get_timeline(prod_id: str) -> dict[str, Any]:
    user, user_root = _require_user()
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

    sb_scenes = {int(s.get("scene_number") or 0): s for s in (sb.get("scenes") or []) if isinstance(s, dict)}
    cursor = 0.0
    for idx, clip_p in enumerate(ordered_clips):
        dur = _probe_media_duration(clip_p) or 5.0
        kind = "map" if clip_p.name.startswith("map_") else "scene"
        sc_m = re.match(r"scene_(\d+)", clip_p.name)
        sc_num = int(sc_m.group(1)) if sc_m else 0
        sc_meta = sb_scenes.get(sc_num) or {}
        thumb_url = ""
        if sc_num > 0:
            kf_cands = sorted(folder.glob(f"scene_{sc_num:02d}_keyframe*.png")) or sorted(folder.glob(f"scene_{sc_num:02d}_*.png"))
            if kf_cands:
                thumb_url = f"/api/media/{prod_id}/{kf_cands[0].name}"
        video_clips.append(
            {
                "id": f"clip_{idx}",
                "name": clip_p.name,
                "label": str(sc_meta.get("title") or clip_p.stem),
                "scene_num": sc_num,
                "kind": kind,
                "url": f"/api/media/{prod_id}/{clip_p.name}",
                "thumb_url": thumb_url,
                "filmstrip_url": f"/api/timeline-filmstrip/{prod_id}?clip={clip_p.name}",
                "start": round(cursor, 2),
                "duration": round(dur, 2),
                "trim_start": 0.0,
                "trim_end": round(dur, 2),
                "speed": 1.0,
                "volume": 1.0,
                "muted": False,
                "audio_offset_ms": 0,
                "overlay_text": "",
                "transition": "cut",
            }
        )
        cursor += dur

    audio_tracks = []
    seen_aud: set[str] = set()
    aud_globs = (
        list(folder.glob("bgm*.mp3"))
        + list(folder.glob("song*.mp3"))
        + list(folder.glob("suno*.mp3"))
        + list(folder.glob("scene_*_dialogue*.mp3"))
        + list(folder.glob("scene_*_narration*.mp3"))
    )
    for aud_p in sorted(aud_globs, key=lambda x: x.name):
        if aud_p.name in seen_aud or aud_p.stat().st_size <= 0:
            continue
        seen_aud.add(aud_p.name)
        low = aud_p.name.lower()
        akind = "bgm" if low.startswith("bgm") else ("song" if (low.startswith("song") or low.startswith("suno")) else ("dialogue" if "dialogue" in low else "narration"))
        audio_tracks.append(
            {
                "name": aud_p.name,
                "kind": akind,
                "url": f"/api/media/{prod_id}/{aud_p.name}",
                "duration": round(_probe_media_duration(aud_p), 2),
            }
        )

    finals = [
        {"name": f.name, "url": f"/api/media/{prod_id}/{f.name}?t={int(f.stat().st_mtime)}", "duration": round(_probe_media_duration(f), 2)}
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


@app.post("/api/timeline-upload/{prod_id:path}")
async def api_timeline_upload(prod_id: str, file: UploadFile = File(...), kind: str = Form("clip")) -> dict[str, Any]:
    """Upload a custom video clip (.mp4/.mov/.webm) or sound/BGM (.mp3/.wav) into a production's Timeline Studio."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    raw_name = Path(file.filename or "upload.mp4").name
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(raw_name).stem).strip("_") or f"custom_{int(time.time())}"
    ext = Path(raw_name).suffix.lower() or (".mp3" if kind == "audio" else ".mp4")
    prefix = "bgm_custom_" if kind == "audio" else "scene_99_custom_"
    dest = folder / f"{prefix}{safe_stem}_{int(time.time()) % 10000}{ext}"
    data = await file.read()
    dest.write_bytes(data)
    dur = round(_probe_media_duration(dest) or 5.0, 2)
    if kind == "audio":
        return {
            "ok": True,
            "kind": "bgm",
            "track": {
                "name": dest.name,
                "kind": "bgm",
                "url": f"/api/media/{prod_id}/{dest.name}",
                "duration": dur,
            },
        }
    return {
        "ok": True,
        "kind": "clip",
        "clip": {
            "id": f"clip_{int(time.time() * 1000)}",
            "name": dest.name,
            "label": safe_stem.replace("_", " ").title(),
            "scene_num": 99,
            "kind": "scene",
            "url": f"/api/media/{prod_id}/{dest.name}",
            "thumb_url": "",
            "filmstrip_url": f"/api/timeline-filmstrip/{prod_id}?clip={dest.name}",
            "start": 0.0,
            "duration": dur,
            "trim_start": 0.0,
            "trim_end": dur,
            "speed": 1.0,
            "volume": 1.0,
            "muted": False,
            "audio_offset_ms": 0,
            "overlay_text": "",
            "transition": "cut",
        },
    }


@app.get("/api/timeline-filmstrip/{prod_id:path}")
def api_timeline_filmstrip(prod_id: str, clip: str = ""):
    """Generate and cache a continuous 12-frame horizontal JPEG filmstrip for NLE timeline scrubbing."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    clip_p = (folder / Path(clip).name).resolve()
    if not clip_p.exists() or clip_p.parent != folder:
        raise HTTPException(status_code=404, detail="Clip not found")
    strip_p = folder / f".tl_strip_{clip_p.stem}.jpg"
    if not strip_p.exists() or strip_p.stat().st_size < 500:
        ff = _find_ffmpeg()
        if ff:
            dur = max(0.5, _probe_media_duration(clip_p) or 5.0)
            fps = max(0.2, 12.0 / dur)
            try:
                subprocess.run(
                    [
                        ff, "-y", "-nostdin", "-loglevel", "error",
                        "-i", str(clip_p),
                        "-vf", f"fps={fps:.4f},scale=-1:64,tile=12x1",
                        "-frames:v", "1", "-q:v", "6",
                        str(strip_p),
                    ],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                )
            except Exception:
                pass
    if strip_p.exists() and strip_p.stat().st_size > 200:
        return FileResponse(strip_p, media_type="image/jpeg")
    raise HTTPException(status_code=404, detail="Filmstrip unavailable")


@app.post("/api/timeline/{prod_id:path}/export")
def api_export_timeline(prod_id: str, req: TimelineExportReq) -> dict[str, Any]:
    user, user_root = _require_user()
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
            muted = bool(c.get("muted", False))
            vol = 0.0 if muted else max(0.0, min(2.0, float(c.get("volume", 1.0))))
            offset_ms = max(-1000, min(1000, int(round(float(c.get("audio_offset_ms", 0))))))
            overlay_txt = str(c.get("overlay_text") or "").strip()
            dur = max(0.2, t_end - t_start)
            out_dur = dur / spd
            out_seg = folder / f"_tl_seg_{idx:02d}.mp4"

            vf_parts = [f"setpts=(PTS-STARTPTS)/{spd:.4f}", "fps=24", "format=yuv420p"]
            if overlay_txt:
                safe_txt = overlay_txt.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
                vf_parts.append(
                    f"drawbox=x=0:y=ih-110:w=iw:h=84:color=black@0.55:t=fill,"
                    f"drawtext=text='{safe_txt}':fontcolor=white:fontsize=36:x=(w-text_w)/2:y=h-84"
                )
            vf = ",".join(vf_parts)

            af_parts = [f"aresample=48000:async=1:first_pts=0", "aformat=sample_rates=48000:channel_layouts=stereo", f"atempo={spd:.4f}", f"volume={vol:.3f}"]
            if offset_ms > 0:
                af_parts.append(f"adelay={offset_ms}|{offset_ms}")
            elif offset_ms < 0:
                af_parts.append(f"atrim=start={abs(offset_ms)/1000.0:.4f},asetpts=PTS-STARTPTS")
            af_parts.append(f"apad,atrim=0:{out_dur:.6f},asetpts=PTS-STARTPTS")
            af = ",".join(af_parts)

            subprocess.run(
                [
                    ff, "-y", "-nostdin", "-loglevel", "error",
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

        safe_name = re.sub(r"[^a-zA-Z0-9_.-]+", "_", req.output_name.strip() or "final_story_edited.mp4")
        if not safe_name.endswith(".mp4"):
            safe_name += ".mp4"
        out_path = folder / safe_name
        raw_out = folder / "_tl_stitched.mp4"

        # Frame-accurate A/V-locked filtergraph concat (zero AAC priming drift!)
        cmd_cat = [ff, "-y", "-nostdin", "-loglevel", "error"]
        for p in tmp_clips:
            cmd_cat += ["-i", str(p)]
        fc_parts = []
        cat_in = []
        for idx, p in enumerate(tmp_clips):
            cdur = _probe_media_duration(p) or 2.0
            fc_parts.append(f"[{idx}:v]fps=24,format=yuv420p,setpts=PTS-STARTPTS[v{idx}];")
            fc_parts.append(f"[{idx}:a]aresample=48000:async=1:first_pts=0,aformat=sample_rates=48000:channel_layouts=stereo,apad,atrim=0:{cdur:.6f},asetpts=PTS-STARTPTS[a{idx}];")
            cat_in.append(f"[v{idx}][a{idx}]")
        fc_cat = "".join(fc_parts) + "".join(cat_in) + f"concat=n={len(tmp_clips)}:v=1:a=1[vout][aout]"
        cmd_cat += [
            "-filter_complex", fc_cat, "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart",
            str(raw_out),
        ]
        subprocess.run(cmd_cat, check=True, capture_output=True)

        if req.bgm_file and (folder / req.bgm_file).exists():
            bgm_p = folder / req.bgm_file
            vid_dur = _probe_media_duration(raw_out) or 10.0
            fc = (
                f"[0:a]apad[a0];[1:a]volume={req.bgm_volume:.3f}[bgm];"
                "[a0][bgm]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
            )
            subprocess.run(
                [
                    ff, "-y", "-nostdin", "-loglevel", "error",
                    "-i", str(raw_out), "-stream_loop", "-1", "-i", str(bgm_p),
                    "-filter_complex", fc, "-map", "0:v:0", "-map", "[aout]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{vid_dur:.3f}", "-movflags", "+faststart",
                    str(out_path),
                ],
                check=True,
                capture_output=True,
            )
            raw_out.unlink(missing_ok=True)
        else:
            raw_out.replace(out_path)

        return {"ok": True, "file": out_path.name, "url": f"/api/media/{prod_id}/{out_path.name}?t={int(time.time())}"}
    finally:
        for p in tmp_clips:
            p.unlink(missing_ok=True)
        (folder / "_tl_concat.txt").unlink(missing_ok=True)


def _image_studio_dir(user_root: Path) -> Path:
    d = user_root / "image_studio"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_image_studio_gallery(user_root: Path) -> list[dict[str, Any]]:
    d = _image_studio_dir(user_root)
    idx_p = d / "gallery.json"
    items: list[dict[str, Any]] = []
    if idx_p.exists():
        try:
            raw = json.loads(idx_p.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                items = [it for it in raw if isinstance(it, dict) and (d / str(it.get("file") or "")).exists()]
        except Exception:
            items = []
    return items


def _save_image_studio_gallery(user_root: Path, items: list[dict[str, Any]]) -> None:
    d = _image_studio_dir(user_root)
    (d / "gallery.json").write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


_IMG_STUDIO_JOBS: dict[str, dict[str, Any]] = {}
_IMG_JOBS_LOCK = threading.Lock()


def _active_img_jobs_list() -> list[dict[str, Any]]:
    now = time.time()
    out: list[dict[str, Any]] = []
    with _IMG_JOBS_LOCK:
        for jid, j in list(_IMG_STUDIO_JOBS.items()):
            if j.get("status") == "running":
                item = dict(j)
                item["elapsed_sec"] = round(now - float(j.get("started_ts") or now), 1)
                out.append(item)
            elif now - float(j.get("finished_ts") or now) > 120:
                _IMG_STUDIO_JOBS.pop(jid, None)
    return out


def _recent_img_errors_list() -> list[dict[str, Any]]:
    now = time.time()
    out: list[dict[str, Any]] = []
    with _IMG_JOBS_LOCK:
        for j in _IMG_STUDIO_JOBS.values():
            if j.get("status") == "failed" and (now - float(j.get("finished_ts") or now)) <= 30:
                out.append({"job_id": j.get("job_id"), "error": j.get("error") or "Image generation failed"})
    return out


@app.get("/api/image-studio/list")
def api_image_studio_list() -> dict[str, Any]:
    _, user_root = _require_user()
    items = _load_image_studio_gallery(user_root)
    for it in items:
        it["url"] = f"/api/media/image_studio/{it['file']}"
    styles_path = PROJECT_ROOT / "prompts" / "common" / "styles.json"
    style_keys = ["realistic"]
    if styles_path.exists():
        try:
            st_data = json.loads(styles_path.read_text(encoding="utf-8"))
            for k in st_data.keys():
                if k != "default" and k not in style_keys:
                    style_keys.append(k)
        except Exception:
            pass
    return {"items": items, "styles": style_keys, "active_jobs": _active_img_jobs_list(), "recent_errors": _recent_img_errors_list()}


def _enhance_image_prompt_gemini(
    gemini_key: str,
    user_prompt: str,
    *,
    model: str,
    style: str,
    style_directive: str,
    aspect: str,
) -> str:
    """Use Gemini 2.5 Flash as a model-aware Prompt Director so casual user prompts
    (e.g. 'american man and woman in mid 20s having dosa') are automatically expanded
    with concrete visual appearance, spatial left/right blocking, lighting, and
    model-specific guardrails (preventing Z-Image token bleed or gender merging)."""
    if not gemini_key or not user_prompt.strip():
        return f"{user_prompt}. Visual style: {style_directive}, NO text or watermarks." if style_directive else user_prompt
    model_tips = {
        "zimage": (
            "Target model is Z-Image-Turbo (fast distilled diffusion). It suffers from cultural/location token bleed "
            "(e.g., words like 'Hyderabad' or 'dosa' can accidentally turn non-Indian people into Indian people) and "
            "can merge genders in multi-person scenes. You MUST explicitly describe each person's concrete visual "
            "appearance (skin tone, hair color/style, age, clothing) and exact left/right frame placement so EVERY "
            "subject matches the user's intent unambiguously."
        ),
        "flux": (
            "Target model is FLUX.2-klein-4B. Write vivid, natural photographic prose with concrete visual traits, "
            "spatial left/right subject placement, realistic skin/fabric textures, and natural ambient lighting."
        ),
        "gemini": (
            "Target model is Gemini Image Generation. Write a crisp, cohesive director-level visual description with "
            "authentic real-world details, exact subject traits, natural poses, and cinematic lighting."
        ),
        "qwen": (
            "Target model is Qwen Image. Write clear, structured visual description specifying each subject's exact "
            "appearance, outfit, pose, left/right placement, background, and lighting."
        ),
    }
    tip = model_tips.get(model, model_tips["zimage"])
    director_msg = (
        "You are an expert AI Photography & Art Prompt Director.\n"
        f"User's casual request: \"{user_prompt}\"\n"
        f"Selected Visual Style ({style}): {style_directive or style}\n"
        f"Aspect Ratio: {aspect}\n"
        f"Model Guidance: {tip}\n\n"
        "Rewrite the user's request into ONE crisp, rich, self-contained image generation prompt (2-4 sentences, max 95 words) "
        "tailored specifically to the target model and visual style. Preserve 100% of the user's intent, expand nationalities "
        "into concrete visual traits when helpful, place multiple people clearly (left/right), specify camera framing & lighting, "
        "and end with 'NO text or watermarks.'\n"
        "Return ONLY the final prompt string (no quotes, no markdown, no explanation)."
    )
    for model_name in ("gemini-flash-latest", "gemini-3.5-flash", "gemini-3.5-flash-lite"):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={gemini_key}"
            body = {
                "contents": [{"parts": [{"text": director_msg}]}],
                "generationConfig": {
                    "temperature": 0.4,
                    "maxOutputTokens": 2048,
                    "thinkingConfig": {"thinkingBudget": 0},
                },
            }
            req = urllib.request.Request(
                url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST"
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            out = " ".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip().strip('"')
            if len(out) >= 20:
                return out
        except Exception as exc:
            print(f"[Image Studio Director] {model_name} fallback: {exc}", flush=True)
    return f"{user_prompt}. Visual style: {style_directive}, NO text or watermarks." if style_directive else user_prompt


@app.post("/api/image-studio/generate")
def api_image_studio_generate(payload: dict[str, Any]) -> dict[str, Any]:
    """Asynchronously generate 1..4 standalone images in background (idempotent, survives navigation & Ctrl+F5)."""
    import random

    _, user_root = _require_user()
    prompt_raw = str(payload.get("prompt") or "").strip()
    if not prompt_raw:
        raise HTTPException(status_code=400, detail="Prompt is required.")
    style = str(payload.get("style") or "realistic").strip().lower()
    model = str(payload.get("model") or "zimage").strip().lower()
    aspect = str(payload.get("aspect") or "16:9").strip()
    count = max(1, min(4, int(payload.get("count") or 1)))
    seed_base = int(payload["seed"]) if str(payload.get("seed") or "").strip().isdigit() else random.randint(1000, 999999)

    dim_map = {
        "16:9": (1344, 768),
        "9:16": (768, 1344),
        "1:1": (1024, 1024),
        "4:3": (1152, 896),
    }
    width, height = dim_map.get(aspect, (1344, 768))

    style_directive = ""
    styles_path = PROJECT_ROOT / "prompts" / "common" / "styles.json"
    if styles_path.exists():
        try:
            st_data = json.loads(styles_path.read_text(encoding="utf-8"))
            entry = st_data.get(style) or st_data.get("default") or {}
            style_directive = str(entry.get("frame") or "").strip()
        except Exception:
            pass
    full_prompt = f"{prompt_raw}. Visual style: {style_directive}, NO text or watermarks." if style_directive else prompt_raw
    out_dir = _image_studio_dir(user_root)
    job_id = f"imgjob_{int(time.time() * 1000)}"
    job_rec = {
        "job_id": job_id,
        "status": "running",
        "prompt": prompt_raw,
        "style": style,
        "model": model,
        "aspect": aspect,
        "count": count,
        "done": 0,
        "started_ts": time.time(),
        "error": None,
    }
    with _IMG_JOBS_LOCK:
        _IMG_STUDIO_JOBS[job_id] = job_rec

    def _run_img_worker() -> None:
        try:
            sys.path.insert(0, str(SCRIPTS_DIR))
            import create_story as cs_mod  # noqa: E402

            gemini_key_enh, _ = cs_mod.get_llm_keys(str(DEFAULT_CONFIG_PATH))
            directed_prompt = _enhance_image_prompt_gemini(
                gemini_key_enh or "",
                prompt_raw,
                model=model,
                style=style,
                style_directive=style_directive,
                aspect=aspect,
            )

            if model == "gemini":
                gemini_key = gemini_key_enh
                if not gemini_key:
                    raise RuntimeError("Gemini API key not configured in config.toml.")
                vfmt = "short" if aspect == "9:16" else "long"
                for i in range(count):
                    t0 = time.perf_counter()
                    fname = f"img_{int(time.time() * 1000)}_{i + 1}_{style}.png"
                    dest = out_dir / fname
                    res_p = cs_mod.generate_scene_image_gemini(gemini_key, directed_prompt, dest, video_format=vfmt)
                    if not res_p or not dest.exists():
                        raise RuntimeError("Gemini image generation did not return an image.")
                    entry = {
                        "batch_id": job_id,
                        "file": fname, "url": f"/api/media/image_studio/{fname}",
                        "prompt": prompt_raw, "enhanced_prompt": directed_prompt,
                        "style": style, "model": "gemini",
                        "aspect": aspect, "width": width, "height": height,
                        "seed": seed_base + i, "elapsed_sec": round(time.perf_counter() - t0, 1),
                        "created_at": time.time(),
                    }
                    gal = [entry] + _load_image_studio_gallery(user_root)
                    _save_image_studio_gallery(user_root, gal[:200])
                    with _IMG_JOBS_LOCK:
                        _IMG_STUDIO_JOBS[job_id]["done"] = i + 1
            else:
                gpu_st = api_gpu_status()
                img_gpu = gpu_st.get("image_gpu") or {}
                api_url = (
                    str(img_gpu["url"]).rstrip("/")
                    if (img_gpu.get("online") and img_gpu.get("url"))
                    else (str(gpu_st["url"]).rstrip("/") if (gpu_st.get("online") and gpu_st.get("url")) else "")
                )
                if not api_url:
                    raise RuntimeError("Vast.ai GPU API is offline. Start an instance or switch model to Gemini.")
                be = model if model in {"zimage", "flux", "qwen"} else "zimage"
                for i in range(count):
                    t0 = time.perf_counter()
                    fname = f"img_{int(time.time() * 1000)}_{i + 1}_{style}.png"
                    dest = out_dir / fname
                    res_p = cs_mod.generate_image_vast_api(
                        api_url, be, directed_prompt, dest, width=width, height=height, seed=seed_base + i,
                    )
                    if not res_p or not dest.exists():
                        raise RuntimeError(f"Local GPU image generation ({be}) failed on {api_url}.")
                    entry = {
                        "batch_id": job_id,
                        "file": fname, "url": f"/api/media/image_studio/{fname}",
                        "prompt": prompt_raw, "enhanced_prompt": directed_prompt,
                        "style": style, "model": be,
                        "aspect": aspect, "width": width, "height": height,
                        "seed": seed_base + i, "elapsed_sec": round(time.perf_counter() - t0, 1),
                        "created_at": time.time(),
                    }
                    gal = [entry] + _load_image_studio_gallery(user_root)
                    _save_image_studio_gallery(user_root, gal[:200])
                    with _IMG_JOBS_LOCK:
                        _IMG_STUDIO_JOBS[job_id]["done"] = i + 1
            with _IMG_JOBS_LOCK:
                _IMG_STUDIO_JOBS[job_id]["status"] = "completed"
                _IMG_STUDIO_JOBS[job_id]["finished_ts"] = time.time()
        except Exception as exc:
            with _IMG_JOBS_LOCK:
                _IMG_STUDIO_JOBS[job_id]["status"] = "failed"
                _IMG_STUDIO_JOBS[job_id]["error"] = str(exc)
                _IMG_STUDIO_JOBS[job_id]["finished_ts"] = time.time()

    threading.Thread(target=_run_img_worker, daemon=True).start()
    return {"ok": True, "job_id": job_id, "status": "running", "active_jobs": _active_img_jobs_list()}


@app.delete("/api/image-studio/{filename}")
def api_image_studio_delete(filename: str) -> dict[str, Any]:
    _, user_root = _require_user()
    safe_name = Path(filename).name
    d = _image_studio_dir(user_root)
    target = (d / safe_name).resolve()
    if target.exists() and target.parent == d.resolve():
        target.unlink(missing_ok=True)
    gallery = [it for it in _load_image_studio_gallery(user_root) if it.get("file") != safe_name]
    _save_image_studio_gallery(user_root, gallery)
    return {"ok": True}


def _music_studio_dir(user_root: Path) -> Path:
    d = user_root / "music_studio"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_music_studio_gallery(user_root: Path) -> list[dict[str, Any]]:
    d = _music_studio_dir(user_root)
    idx_p = d / "gallery.json"
    items: list[dict[str, Any]] = []
    if idx_p.exists():
        try:
            raw = json.loads(idx_p.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                items = [it for it in raw if isinstance(it, dict) and (d / str(it.get("file") or "")).exists()]
        except Exception:
            items = []
    return items


def _save_music_studio_gallery(user_root: Path, items: list[dict[str, Any]]) -> None:
    d = _music_studio_dir(user_root)
    (d / "gallery.json").write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


@app.get("/api/music-studio/list")
def api_music_studio_list() -> dict[str, Any]:
    _, user_root = _require_user()
    items = _load_music_studio_gallery(user_root)
    for it in items:
        it["url"] = f"/api/media/music_studio/{it['file']}"
    return {"items": items}


@app.post("/api/music-studio/generate")
def api_music_studio_generate(payload: dict[str, Any]) -> dict[str, Any]:
    """Generate a standalone Suno/Sonic music track via MusicAPI.ai from prompt + world/genre style."""
    _, user_root = _require_user()
    prompt_raw = str(payload.get("prompt") or "").strip()
    if not prompt_raw:
        raise HTTPException(status_code=400, detail="Music prompt is required.")
    genre = str(payload.get("genre") or "cinematic").strip()
    genre_tags = str(payload.get("tags") or genre).strip()
    title = str(payload.get("title") or prompt_raw[:48]).strip()
    instrumental = bool(payload.get("instrumental", True))
    lyrics = str(payload.get("lyrics") or "").strip()
    language = str(payload.get("language") or "English").strip()

    cfg = _load_toml()
    music_cfg = cfg.get("music") or {}
    api_key = str(music_cfg.get("api_key") or os.environ.get("MUSICAPI_KEY") or "").strip()
    if not api_key:
        raise HTTPException(status_code=400, detail="MusicAPI.ai key not configured in config.toml [music].api_key.")
    base_url = str(music_cfg.get("api_base_url") or "https://api.musicapi.ai/api/v1").strip()
    mv = str(music_cfg.get("model") or "sonic-v4-5").strip()

    out_dir = _music_studio_dir(user_root)
    base_name = f"track_{int(time.time() * 1000)}"
    full_tags = f"{genre_tags}, {language} vocals" if (not instrumental and language) else genre_tags
    suno_prompt = lyrics if (not instrumental and lyrics) else f"{prompt_raw} ({full_tags})"

    sys.path.insert(0, str(SCRIPTS_DIR))
    import suno_music  # noqa: E402

    t0 = time.perf_counter()
    try:
        res = suno_music.generate_suno_track(
            api_key,
            prompt=suno_prompt,
            tags=full_tags,
            title=title,
            instrumental=instrumental,
            custom_mode=bool(lyrics) or instrumental,
            mv=mv,
            base_url=base_url,
            dest_dir=out_dir,
            base_name=base_name,
            timeout_sec=360,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Suno music generation failed: {exc}") from exc

    mp3_path = Path(str(res.get("audio_path") or (out_dir / f"{base_name}.mp3")))
    if not mp3_path.exists():
        cands = sorted(out_dir.glob(f"{base_name}*.mp3"))
        if cands:
            mp3_path = cands[0]
    if not mp3_path.exists():
        raise HTTPException(status_code=502, detail="Suno completed but no MP3 file was downloaded.")

    entry = {
        "file": mp3_path.name,
        "url": f"/api/media/music_studio/{mp3_path.name}",
        "title": title,
        "prompt": prompt_raw,
        "genre": genre,
        "tags": full_tags,
        "instrumental": instrumental,
        "language": language,
        "duration_sec": round(float(res.get("duration_sec") or 0.0), 1),
        "elapsed_sec": round(time.perf_counter() - t0, 1),
        "created_at": time.time(),
    }
    gallery = [entry] + _load_music_studio_gallery(user_root)
    _save_music_studio_gallery(user_root, gallery[:200])
    return {"ok": True, "created": entry, "items": gallery[:200]}


@app.delete("/api/music-studio/{filename}")
def api_music_studio_delete(filename: str) -> dict[str, Any]:
    _, user_root = _require_user()
    safe_name = Path(filename).name
    d = _music_studio_dir(user_root)
    target = (d / safe_name).resolve()
    if target.exists() and target.parent == d.resolve():
        target.unlink(missing_ok=True)
    gallery = [it for it in _load_music_studio_gallery(user_root) if it.get("file") != safe_name]
    _save_music_studio_gallery(user_root, gallery)
    return {"ok": True}


@app.post("/api/productions/{prod_id:path}/add-language")
def api_add_language_dub(prod_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Post-hoc 0-GPU documentary dubbing: translate narrations/hooks/packaging via Gemini,
    synthesize new-language TTS, replace old narration cleanly via FFmpeg, and produce `final_story_<lang>.mp4`."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    sb_path = folder / "storyboard.json"
    if not folder.exists() or user_root not in folder.parents or not sb_path.exists():
        raise HTTPException(status_code=404, detail="Production not found")

    raw_langs = payload.get("languages")
    new_langs: list[str] = []
    if isinstance(raw_langs, list):
        new_langs = [str(x).strip() for x in raw_langs if str(x).strip()]
    single_lang = str(payload.get("language") or "").strip()
    if single_lang and single_lang not in new_langs:
        new_langs.append(single_lang)
    if not new_langs:
        raise HTTPException(status_code=400, detail="Select at least one target language.")
    tts_engine = str(payload.get("tts_engine") or "gemini").strip().lower()
    if tts_engine not in {"gemini", "azure", "edge", "elevenlabs"}:
        tts_engine = "gemini"

    rs_path = folder / "run_settings.json"
    rs: dict[str, Any] = {}
    if rs_path.exists():
        try:
            rs = json.loads(rs_path.read_text(encoding="utf-8"))
        except Exception:
            rs = {}

    existing_langs: list[str] = []
    if isinstance(rs.get("languages"), list):
        existing_langs = [str(x).strip() for x in rs["languages"] if str(x).strip()]
    elif rs.get("language"):
        existing_langs = [x.strip() for x in str(rs["language"]).split(",") if x.strip()]
    if not existing_langs:
        existing_langs = ["English"]
    for nl in new_langs:
        if not any(x.lower() == nl.lower() for x in existing_langs):
            existing_langs.append(nl)

    rs["languages"] = existing_langs
    rs["language"] = ",".join(existing_langs)
    rs["tts_narrator"] = tts_engine
    try:
        rs_path.write_text(json.dumps(rs, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except Exception:
        pass

    job_id = _launch_resume_job(
        user,
        folder,
        extra_flags=[
            "--language",
            ",".join(existing_langs),
            "--tts-narrator",
            tts_engine,
            "--native-script",
        ],
        label=f"{folder.name} (+{', '.join(new_langs)} Dub)",
    )
    return {"ok": True, "job_id": job_id, "languages": existing_langs, "added": new_langs}


@app.get("/api/dubbing/{prod_id:path}")
def api_get_dubbing_workflow(prod_id: str) -> dict[str, Any]:
    """Refresh-proof Live-Workflow-style snapshot for Multi-Language Dubbing & Channel Distribution.
    Each language is a horizontal stage card with live status, steps, 2 clean cuts, thumbnail & live logs."""
    _, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")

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

    scenes = sb.get("scenes") if isinstance(sb.get("scenes"), list) else []
    n_scenes = len(scenes) or 4

    # Locate the latest matching job in memory OR directly inside lumina-story-worker (survives Ctrl+F5 & restarts!)
    job: dict[str, Any] | None = None
    with _JOBS_LOCK:
        cands = [
            dict(j) for j in _ACTIVE_JOBS.values()
            if j.get("story_dir") and Path(str(j["story_dir"])).resolve() == folder
        ]
    if cands:
        cands.sort(key=lambda x: float(x.get("started_ts") or 0), reverse=True)
        job = cands[0]
    if (not job or job.get("status") != "running") and STORY_WORKER_URL:
        try:
            with urllib.request.urlopen(f"{STORY_WORKER_URL}/jobs", timeout=4) as r_wj:
                wj_data = json.loads(r_wj.read().decode("utf-8"))
            w_cands = [
                j for j in (wj_data.get("jobs") or [])
                if j.get("story_dir") and Path(str(j["story_dir"])).resolve() == folder
            ]
            if w_cands:
                w_cands.sort(key=lambda x: float(x.get("started_ts") or 0), reverse=True)
                if not job or float(w_cands[0].get("started_ts") or 0) >= float(job.get("started_ts") or 0):
                    job = w_cands[0]
        except Exception:
            pass

    job_running = bool(job and job.get("status") == "running")
    job_logs = list((job or {}).get("logs") or [])
    recent_log = "\n".join(job_logs[-25:]).lower()
    job_elapsed = round(time.time() - float(job["started_ts"]), 1) if job and job.get("started_ts") else 0.0

    # Collect ordered language list from run_settings + any already-rendered final_story_<lang>.mp4
    lang_names: list[str] = []
    if isinstance(rs.get("languages"), list):
        lang_names = [str(x).strip() for x in rs["languages"] if str(x).strip()]
    elif rs.get("language"):
        lang_names = [x.strip() for x in str(rs["language"]).split(",") if x.strip()]
    for f in sorted(folder.glob("final_story_*.mp4")):
        if ".thumbcover." in f.name:
            continue
        m_l = re.match(r"^final_story_(?!with_bgm|1080p|4k|edited)([a-z]+)(?:_with_bgm)?\.mp4$", f.name, re.I)
        if m_l:
            ln = m_l.group(1).title()
            if not any(x.lower() == ln.lower() for x in lang_names):
                lang_names.append(ln)
    if not lang_names:
        lang_names = ["English"]

    # Build 1 stage card per language
    _file_ok = lambda p: p.exists() and p.stat().st_size > 0
    lang_stages: list[dict[str, Any]] = []
    first_incomplete_seen = False
    for idx_l, lname in enumerate(lang_names):
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", lname.lower()).strip("_") or f"lang_{idx_l + 1}"
        loc_ok = (idx_l == 0) or _file_ok(folder / f"localization_{slug}.json")
        tts_cnt = len([f for f in folder.glob(f"scene_*_narration_{slug}.mp3") if f.stat().st_size > 0])
        if idx_l == 0 and tts_cnt == 0:
            tts_cnt = len([f for f in folder.glob("scene_*_narration.mp3") if f.stat().st_size > 0])
        mix_cnt = len([f for f in folder.glob(f"scene_*_{slug}.mp4") if f.stat().st_size > 0])
        narr_mp4 = folder / f"final_story_{slug}.mp4"
        bgm_mp4 = folder / f"final_story_{slug}_with_bgm.mp4"
        if idx_l == 0 and not _file_ok(narr_mp4) and _file_ok(folder / "final_story.mp4"):
            narr_mp4 = folder / "final_story.mp4"
        if idx_l == 0 and not _file_ok(bgm_mp4) and _file_ok(folder / "final_story_with_bgm.mp4"):
            bgm_mp4 = folder / "final_story_with_bgm.mp4"

        cuts: list[dict[str, Any]] = []
        if _file_ok(narr_mp4):
            cuts.append({
                "name": narr_mp4.name,
                "label": "Narration Only",
                "url": f"/api/media/{prod_id}/{narr_mp4.name}",
                "preset": _build_publish_preset(folder, narr_mp4.name, sb, rs),
            })
        if _file_ok(bgm_mp4):
            cuts.append({
                "name": bgm_mp4.name,
                "label": "Narration + BGM",
                "url": f"/api/media/{prod_id}/{bgm_mp4.name}",
                "preset": _build_publish_preset(folder, bgm_mp4.name, sb, rs),
            })

        thumb_p = folder / f"thumbnail_{slug}.png"
        if not _file_ok(thumb_p) and idx_l == 0:
            thumb_p = folder / "thumbnail.png"
        thumb_url = f"/api/media/{prod_id}/{thumb_p.name}" if _file_ok(thumb_p) else None

        final_ok = len(cuts) > 0
        is_this_active = False
        if job_running and not final_ok:
            if f"-> {lname.lower()}" in recent_log or f"_{slug}." in recent_log or not first_incomplete_seen:
                is_this_active = True
            first_incomplete_seen = True

        st_status = "completed" if final_ok else ("in_progress" if is_this_active else "not_started")
        steps = [
            {"name": "Translate Script & Packaging", "status": "completed" if loc_ok else ("in_progress" if is_this_active else "not_started")},
            {"name": f"TTS Voiceovers ({min(tts_cnt, n_scenes)}/{n_scenes})", "status": "completed" if (final_ok or tts_cnt >= n_scenes) else ("in_progress" if (is_this_active and loc_ok) else "not_started")},
            {"name": f"Audio-Driven Mix & B-Roll ({min(mix_cnt, n_scenes)}/{n_scenes})", "status": "completed" if (final_ok or mix_cnt >= n_scenes) else ("in_progress" if (is_this_active and tts_cnt > 0) else "not_started")},
            {"name": "Final Cuts & BGM", "status": "completed" if final_ok else ("in_progress" if (is_this_active and mix_cnt >= n_scenes) else "not_started")},
        ]
        lang_stages.append({
            "language": lname,
            "slug": slug,
            "status": st_status,
            "artifact_count": len(cuts),
            "steps": steps,
            "cuts": cuts,
            "thumbnail_url": thumb_url,
        })

    done_cnt = sum(1 for x in lang_stages if x["status"] == "completed")
    overall_status = "running" if job_running else ("completed" if done_cnt == len(lang_stages) and done_cnt > 0 else ((job or {}).get("status") or "idle"))
    return {
        "production_id": prod_id,
        "title": str(sb.get("title") or folder.name),
        "video_type": str(rs.get("video_type") or "documentary"),
        "status": overall_status,
        "job_id": (job or {}).get("job_id"),
        "elapsed_sec": job_elapsed,
        "done_languages": done_cnt,
        "total_languages": len(lang_stages),
        "stages": lang_stages,
        "logs": job_logs[-80:],
        "error": (job or {}).get("error"),
    }


@app.post("/api/productions/{prod_id:path}/upscale-4k")
def api_upscale_4k(prod_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Local CPU FFmpeg 4K Lanczos + unsharp upscale ($0 GPU, ~15-25s) -> `<stem>_4k.mp4`."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    art_name = Path(str(payload.get("artifact") or "final_story_with_bgm.mp4")).name
    src = (folder / art_name).resolve()
    if not src.exists() or user_root not in src.parents:
        raise HTTPException(status_code=404, detail=f"Video artifact '{art_name}' not found")

    ff = _find_ffmpeg()
    if not ff:
        raise HTTPException(status_code=500, detail="FFmpeg not available in container")

    # Detect portrait vs landscape so 9:16 -> 2160x3840 and 16:9 -> 3840x2160
    target_w, target_h = 3840, 2160
    try:
        pr = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(src)],
            capture_output=True,
            text=True,
            check=False,
        )
        dims = (pr.stdout or "").strip().split("x")
        if len(dims) == 2 and int(dims[1]) > int(dims[0]):
            target_w, target_h = 2160, 3840
    except Exception:
        pass

    stem = src.stem[:-3] if src.stem.endswith("_4k") else src.stem
    dst = folder / f"{stem}_4k.mp4"
    t0 = time.perf_counter()
    vf = f"scale={target_w}:{target_h}:flags=lanczos,unsharp=5:5:0.45:3:3:0.0"
    res = subprocess.run(
        [
            ff, "-y", "-loglevel", "error",
            "-i", str(src),
            "-vf", vf,
            "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
            "-c:a", "copy", "-movflags", "+faststart",
            str(dst),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0 or not dst.exists() or dst.stat().st_size == 0:
        raise HTTPException(status_code=500, detail=f"4K upscale failed: {(res.stderr or '')[:300]}")
    elapsed = round(time.perf_counter() - t0, 1)
    return {
        "ok": True,
        "file": dst.name,
        "resolution": f"{target_w}x{target_h}",
        "elapsed_sec": elapsed,
        "url": f"/api/media/{prod_id}/{dst.name}",
    }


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


def _paused_instance_reaper_loop() -> None:
    """Background daemon: tracks paused (stopped/exited) Vast.ai instances and automatically
    DESTROYS any instance that stays paused continuously for > 8 hours (stops storage billing!)."""
    max_paused_sec = int(float(os.environ.get("VAST_PAUSED_DESTROY_HOURS", "8")) * 3600)
    tracker_path = PROJECT_ROOT / "paused_instances_watchdog.json"
    while True:
        try:
            cfg = load_config(DEFAULT_CONFIG_PATH)
            api_key = str((cfg.get("account") or {}).get("api_key") or "").strip()
            if api_key and api_key != "YOUR_VAST_AI_API_KEY":
                client = VastClient(api_key)
                instances = client.list_instances() or []
                now_ts = time.time()
                tracker: dict[str, float] = {}
                if tracker_path.exists():
                    try:
                        raw_t = json.loads(tracker_path.read_text(encoding="utf-8"))
                        if isinstance(raw_t, dict):
                            tracker = {str(k): float(v) for k, v in raw_t.items()}
                    except Exception:
                        tracker = {}
                live_ids: set[str] = set()
                for inst in instances:
                    iid = str(inst.get("id") or "")
                    if not iid:
                        continue
                    live_ids.add(iid)
                    st = str(inst.get("actual_status") or inst.get("cur_state") or "").lower()
                    if st in {"stopped", "exited", "paused"}:
                        first_seen = tracker.setdefault(iid, now_ts)
                        paused_for = now_ts - first_seen
                        if paused_for >= max_paused_sec:
                            try:
                                client.destroy_instance(int(iid))
                                print(
                                    f"[Paused Reaper] Auto-destroyed Vast.ai instance {iid} "
                                    f"(paused for {paused_for / 3600.0:.1f}h >= {max_paused_sec / 3600.0:.1f}h).",
                                    flush=True,
                                )
                                tracker.pop(iid, None)
                            except Exception as exc:
                                print(f"[Paused Reaper] Failed to destroy paused instance {iid}: {exc}", flush=True)
                    else:
                        tracker.pop(iid, None)
                # Drop stale IDs no longer present on Vast.ai
                tracker = {k: v for k, v in tracker.items() if k in live_ids}
                try:
                    tracker_path.write_text(json.dumps(tracker, indent=2) + "\n", encoding="utf-8")
                except Exception:
                    pass
        except Exception:
            pass
        time.sleep(600)


threading.Thread(target=_paused_instance_reaper_loop, name="vast-paused-reaper", daemon=True).start()

# ==============================================================================
# INTELLIGENT GPU FINOPS AUTOSCALER (Image + Video RTX 5090 Pools)
# ==============================================================================
try:
    from studio.autoscaler import GpuAutoscaler as _GpuAutoscaler  # type: ignore
except ImportError:
    from autoscaler import GpuAutoscaler as _GpuAutoscaler  # type: ignore

_AUTOSCALER = _GpuAutoscaler(
    repo_root=Path(__file__).resolve().parent.parent,
    config_path=DEFAULT_CONFIG_PATH,
    story_worker_url=STORY_WORKER_URL,
    load_config_fn=lambda: load_config(DEFAULT_CONFIG_PATH),
)
_AUTOSCALER.start()


@app.get("/api/autoscaler/status")
def api_autoscaler_status() -> dict[str, Any]:
    """Return live GPU FinOps Autoscaler state, pending artifact counts, spend, and auto-destroy countdowns."""
    return _AUTOSCALER.get_status()


@app.post("/api/autoscaler/action")
def api_autoscaler_action(payload: dict[str, Any]) -> dict[str, Any]:
    """Control GPU Autoscaler: action in ('pause', 'resume', 'cancel_destroy', 'force_check')."""
    action = str(payload.get("action") or "").strip().lower()
    role = str(payload.get("role") or "all").strip().lower()
    hold_min = int(payload.get("hold_minutes") or 30)
    return _AUTOSCALER.handle_action(action, role=role, hold_minutes=hold_min)


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("LUMINA_PORT", "8765"))
    print(f"Starting Lumina Studio on http://127.0.0.1:{port} ...")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
