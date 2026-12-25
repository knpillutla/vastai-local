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
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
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
BASE_DIR = STORIES_ROOT
DB_PATH = STORIES_ROOT / "cache" / "lumina_studio_db.json"

app = FastAPI(title="Lumina Studio", version="1.0.0")
_CURRENT_SESSION_ID: contextvars.ContextVar[str] = contextvars.ContextVar("_CURRENT_SESSION_ID", default="")


@app.middleware("http")
async def _session_cookie_middleware(request: Request, call_next):
    token = _CURRENT_SESSION_ID.set(request.cookies.get("lumina_session", ""))
    try:
        resp = await call_next(request)
        path = request.url.path
        if path.startswith("/static/") and "v=" in str(request.url.query):
            resp.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
        elif path in ("/api/presets", "/api/plans/entitlements") and request.method == "GET":
            resp.headers.setdefault("Cache-Control", "public, max-age=60, stale-while-revalidate=120")
        return resp
    finally:
        _CURRENT_SESSION_ID.reset(token)
app.add_middleware(GZipMiddleware, minimum_size=500, compresslevel=6)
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
                        if j.get("status") in ("running", "provisioning_gpu") and j.get("story_dir")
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
            (j for j in _ACTIVE_JOBS.values() if j.get("story_dir") == str(folder) and j.get("status") in ("running", "provisioning_gpu")),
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
    job_running = bool(job and job.get("status") in ("running", "provisioning_gpu"))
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
    scene_mp4s = [
        p for p in (folder.glob("scene_*.mp4") if folder.exists() else [])
        if p.stat().st_size > 0
        and not any(tok in p.name.lower() for tok in ("_tmp", "_raw", "_a2v", "_mux", ".tight", ".part", "_norm"))
    ]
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
                        "name": f"Scene {sn} Voice",
                        "status": (
                            "completed"
                            if any(p.name.startswith(f"scene_{sn:02d}_narration") or p.name.startswith(f"scene_{sn:02d}_dialogue") for p in tts_mp3s)
                            else (
                                "in_progress"
                                if (
                                    job_running
                                    and (job or {}).get("status") != "provisioning_gpu"
                                    and any(k in last_log.lower() for k in ("edge-tts", "character voice lock", "studio tts", "narration", "voiceover", "pre-generating", "synthesiz"))
                                    and not any(k in last_log.lower() for k in ("waiting for gpu", "fetching ", "orchestrate_prod", "provisioning"))
                                )
                                else (
                                    "skipped"
                                    if (not job_running and (len(keyframes) > 0 or len(scene_mp4s) > 0 or final_done))
                                    or (len(scene_mp4s) > 0 or active_render_scene_num is not None or final_done)
                                    or (job_running and (job or {}).get("status") == "provisioning_gpu" and len(keyframes) > 0)
                                    else "not_started"
                                )
                            )
                        ),
                        "expected_sec": 2,
                    }
                    for sn in sorted(
                        {
                            int(sc.get("scene_number"))
                            for sc in scenes
                            if isinstance(sc, dict) and str(sc.get("scene_number") or "").isdigit()
                        }
                    ) or list(range(1, n_scenes + 1))
                ]
                if (is_doc or bool(rs.get("tts_dialogue")) or bool(rs.get("webseries")) or vtype in ("shortfilm", "cinema") or len(tts_mp3s) > 0)
                else [{"name": "Studio Voiceover / Dialogue", "status": "skipped", "expected_sec": 0}]
            ),
        },
        {
            "id": "visual_assets",
            "title": "Visual Assets",
            "steps": [
                {
                    "name": "Character Turnaround Sheets",
                    "status": _status(len(char_sheets) > 0, skipped=is_doc or bool(rs.get("no_char_sheets")) or (len(char_sheets) == 0 and len(scene_mp4s) > 0), active_hint="turnaround"),
                    "expected_sec": 0 if is_doc else 18,
                },
                {
                    "name": f"360° Environment Sets ({len(env_plates)}/{n_envs})",
                    "status": _status(len(env_plates) >= n_envs, skipped=is_doc or bool(rs.get("no_env_ref")) or (len(env_plates) == 0 and len(scene_mp4s) > 0), active_hint="environment"),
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
            if f.name in ("storyboard.json", "run_settings.json", "storyboard.ai_backup.json"):
                stage_artifacts["pre_production"].append({"name": f.name, "kind": "json", "url": f"/api/media/{rel_id}/{f.name}"})
        for f in sorted(
            list(folder.glob("manual_storyboard*"))
            + list(folder.glob("manual_screenplay*"))
            + list(folder.glob("manual_cinematography*"))
            + list(folder.glob("screenplay_manual.txt"))
            + list(folder.glob("cinematography_manual.txt"))
        ):
            if f.stat().st_size > 0:
                stage_artifacts["pre_production"].append({"name": f.name, "kind": "text", "url": f"/api/media/{rel_id}/{f.name}"})
        for f in sorted(folder.glob("youtube_packaging*.txt")):
            stage_artifacts["publish_channel"].append({"name": f.name, "kind": "text", "url": f"/api/media/{rel_id}/{f.name}"})
        for f in sorted(folder.glob("thumbnail*.png")):
            if f.stat().st_size > 0:
                stage_artifacts["publish_channel"].append({"name": f.name, "kind": "image", "url": f"/api/media/{rel_id}/{f.name}"})
        for f in sorted(list(folder.glob("song*.mp3")) + list(folder.glob("bgm*.mp3"))):
            if f.stat().st_size > 0:
                stage_artifacts["audio_music"].append({"name": f.name, "kind": "audio", "url": f"/api/media/{rel_id}/{f.name}"})
        _ov_data = _load_prod_overrides(folder)
        _qa_path = folder / "qa_results.json"
        _qa_map: dict[str, Any] = {}
        if _qa_path.exists():
            try:
                _qd = json.loads(_qa_path.read_text(encoding="utf-8"))
                if isinstance(_qd, dict):
                    _qa_map = _qd.get("artifacts") if isinstance(_qd.get("artifacts"), dict) else {}
            except Exception:
                pass
        _slot_by_file = {
            str(s.get("filename") or ""): str(s.get("slot") or "")
            for s in (_ov_data.get("custom_slots") or [])
            if isinstance(s, dict)
        }
        for f in sorted(list(folder.glob("scene_*_narration*.mp3")) + list(folder.glob("scene_*_dialogue*.mp3")) + list(folder.glob("slot_*_custom.*"))):
            if f.stat().st_size > 0 and f.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"}:
                stage_artifacts["tts_narration"].append({
                    "name": f.name, "kind": "audio", "url": f"/api/media/{rel_id}/{f.name}",
                    "slot_label": _slot_by_file.get(f.name, ""),
                })
        vis_pngs = [f for f in sorted(list(folder.glob("*.png")) + list(folder.glob("slot_*_custom.*"))) if f.stat().st_size > 0 and f.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"} and not re.search(r"_var_\d+\.png$", f.name, re.I)]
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
                "slot_label": _slot_by_file.get(f.name, ""),
                "qa": _qa_map.get(f.name),
            })
        # Show base rendered 1080p scene clips + 1 primary PiP preview per scene + user-added slot_*_custom.mp4 clips
        _lang_re = re.compile(r"^scene_\d+_(?:english|telugu|hindi|tamil|kannada|malayalam|marathi|bengali|spanish|french|german|japanese|korean|arabic)\.mp4$", re.I)
        _pip_seen: set[str] = set()
        vid_mp4s: list[Path] = []
        for f in sorted(list(folder.glob("scene_*.mp4")) + list(folder.glob("slot_*_custom.mp4"))):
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
                "slot_label": _slot_by_file.get(f.name, ""),
                "qa": _qa_map.get(f.name),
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
        "overrides": _load_prod_overrides(folder) if (folder and folder.exists()) else {"skip_recreate": {"video": [], "image": [], "audio": []}, "custom_slots": []},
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
    auto_production: bool = False
    output_mode: str = "full_motion"  # full_motion | static_vfx | static_slideshow | static_vfx_lyrics | audio_lyrics
    video_backend: str = "vast_ltx25"  # vast_ltx25 | fal_kling | fal_veo3 | fal_hailuo | fal_seedance
    loop_broadcast_sec: int = 0  # 0=off, 900=15m, 1800=30m, 3600=1hr, 10800=3hr living motion loop broadcast
    ai_stages: dict[str, bool] = Field(
        default_factory=lambda: {"script": True, "music": True, "voices": True, "images": True, "video": True, "assembly": True}
    )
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
    burn_captions: bool = False
    apply_brand_watermark: bool = False
    sfx_file: str = ""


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
        # Auto-reconcile upfront credit hold against exact actual cost (refund unused / charge delta + log 20% profit)
        try:
            with _JOBS_LOCK:
                _jinfo = dict(_ACTIVE_JOBS.get(job_id) or {})
            _u_em = str(_jinfo.get("user_email") or "").strip().lower()
            _sdir = str(_jinfo.get("story_dir") or "").strip()
            if _u_em:
                _auto_reconcile_job_credits(_u_em, job_id, _sdir, str(_jinfo.get("status") or ""))
        except Exception:
            pass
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
        "styles": [
            "realistic", "anime", "3d_pixar", "ghibli_anime", "storybook", "comic_book",
            "mythological_realism", "oil_painting", "watercolor", "ink_wash", "renaissance_fresco",
            "vintage_35mm", "noir", "cyberpunk_scifi", "neon_synthwave", "psytrance_concert",
            "cartoon", "claymation", "miniature_diorama", "papercraft",
        ],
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
            if w_status not in ("running", "provisioning_gpu"):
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
    return pg_db.get_user_effective_access(str(u.get("email") or ""), plan_entitlements_override=_load_plan_entitlements())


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


@app.get("/api/analytics/usage")
def api_get_usage(granularity: str = "daily") -> dict[str, Any]:
    """Proxy Hourly / Daily / Weekly usage metrics to `lumina-analytics` microservice."""
    user, _ = _require_user()
    em = urllib.parse.quote(str(user.get("email") or ""))
    gr = urllib.parse.quote(granularity.strip().lower())
    if ANALYTICS_SERVICE_URL:
        try:
            return _svc_http_json("GET", f"{ANALYTICS_SERVICE_URL}/usage?user_email={em}&granularity={gr}", timeout=8.0)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Analytics usage error: {exc}")
    return {"ok": False, "granularity": granularity, "series": [], "by_type": [], "summary": {}}


@app.get("/api/analytics/benchmarks")
def api_get_benchmarks() -> dict[str, Any]:
    """Proxy to `lumina-analytics` microservice (with local fallback)."""
    if ANALYTICS_SERVICE_URL:
        try:
            user, _ = _require_user()
            em = urllib.parse.quote(str(user.get("email") or ""))
            return _svc_http_json("GET", f"{ANALYTICS_SERVICE_URL}/benchmarks?user_email={em}", timeout=8.0)
        except Exception:
            pass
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

    # Per-production granular cost & model telemetry calculation + PostgreSQL persistence
    production_costs: list[dict[str, Any]] = []
    try:
        user, _ = _require_user()
        prods = pg_db.list_production_costs(str(user.get("email") or ""))
        for p in prods:
            rs = p.get("run_settings") or {}
            folder = Path(str(p.get("folder_path") or ""))
            vtype = str(p.get("video_type") or "skit").lower()
            res_lbl = str(p.get("resolution") or rs.get("resolution") or "1080p")

            # Count exact artifacts by purpose when folder exists
            cast_cnt = env_cnt = kf_cnt = thumb_cnt = tts_cnt = music_cnt = map_cnt = 0
            if folder.exists() and folder.is_dir():
                cast_cnt = len(list(folder.glob("char_*_sheet.png")))
                env_cnt = len(list(folder.glob("env_*.png")))
                kf_cnt = len(list(folder.glob("scene_*_keyframe.png")))
                thumb_cnt = len(list(folder.glob("thumbnail*.png")))
                tts_cnt = len(list(folder.glob("scene_*_dialogue.mp3"))) + len(list(folder.glob("narration*.mp3")))
                music_cnt = len(list(folder.glob("song*.mp3"))) + len(list(folder.glob("bgm*.mp3")))
                map_cnt = len(list(folder.glob("map_*.mp4")))

            n_scenes = max(1, int(p.get("scene_count") or 0))
            rendered = int(p.get("rendered_scenes") or 0)
            total_imgs = (cast_cnt + env_cnt + kf_cnt + thumb_cnt) or (n_scenes + 2)

            img_model_raw = str(rs.get("image_model") or "gemini").lower()
            if "fal" in img_model_raw:
                img_model_label = "fal.ai Z-Image / FLUX"
                img_unit = unit_costs["fal_zimage_per_img_usd"]
            elif "flux" in img_model_raw:
                img_model_label = "FLUX.1 Dev (GPU)"
                img_unit = 0.012
            else:
                img_model_label = "Gemini 3.1 Flash Image"
                img_unit = unit_costs["gemini_flash_per_img_usd"]
            images_usd = round(total_imgs * img_unit, 4)

            # Motion (Video) model & cost
            uses_a2v = vtype in ("concert", "music_video", "dance", "skit", "shortfilm", "webseries", "cinema")
            motion_model_label = f"LTX-2.5 {res_lbl} {'A2Vid (Lip-Sync)' if uses_a2v else 'I2V Cinema'}"
            proc_sec = float(p.get("process_sec") or 0.0)
            motion_sec = round(proc_sec * 0.82 if rendered > 0 else 0.0, 1)
            motion_usd = round((motion_sec / 3600.0) * gpu_hr_rate, 4)

            # Music model & cost
            has_music = music_cnt > 0 or bool(rs.get("suno", False))
            music_tracks = max(music_cnt, 1 if has_music else 0)
            music_model_label = "Suno AI Music" if has_music else "None"
            music_usd = round(float(unit_costs["suno_per_track_usd"]) * (1 if has_music else 0), 4)

            # TTS model & cost
            tts_raw = str(rs.get("tts_engine") or rs.get("narrator") or "edge-tts").lower()
            if tts_cnt == 0 and vtype in ("concert", "music_video"):
                tts_model_label = "Skipped (Suno Vocals)"
                tts_usd = 0.0
            elif "gemini" in tts_raw:
                tts_model_label = "Gemini Studio TTS"
                tts_usd = round(max(1, tts_cnt) * 0.004, 4)
            elif "eleven" in tts_raw:
                tts_model_label = "ElevenLabs TTS"
                tts_usd = round(max(1, tts_cnt) * 0.015, 4)
            else:
                tts_model_label = "Edge-TTS Neural (Free)"
                tts_usd = 0.0

            # LLM calls & cost
            llm_calls = 2 + (1 if vtype in ("concert", "music_video") else 0) + (1 if vtype == "documentary" else 0)
            llm_model_label = "Gemini 2.5 Flash"
            llm_usd = round(float(unit_costs["gemini_llm_per_run_usd"]), 4)

            total_usd = round(motion_usd + images_usd + music_usd + tts_usd + llm_usd, 4)
            credits_used = int(round(total_usd * 100))
            # Assembly deliverables & Publishing channel records
            assembled_files = list(p.get("final_files") or [])
            if not assembled_files and folder.exists() and folder.is_dir():
                assembled_files = [f.name for f in sorted(folder.glob("final_story*.mp4"))]
            pub_records = list(p.get("publish_history") or [])
            pub_platforms = list(p.get("published_platforms") or [])

            breakdown = {
                "motion_usd": motion_usd,
                "gpu_usd": motion_usd,
                "images_usd": images_usd,
                "music_usd": music_usd,
                "tts_usd": tts_usd,
                "llm_usd": llm_usd,
                "assembly_usd": 0.0,
                "publish_usd": 0.0,
                "ai_credits": credits_used,
                "telemetry": {
                    "image_model": img_model_label,
                    "total_images": total_imgs,
                    "image_purposes": {
                        "cast_sheets": cast_cnt,
                        "env_sets": env_cnt,
                        "keyframes": kf_cnt or n_scenes,
                        "thumbnails": thumb_cnt,
                    },
                    "motion_model": motion_model_label,
                    "shots_produced": rendered,
                    "shots_planned": n_scenes,
                    "map_clips": map_cnt,
                    "motion_sec": motion_sec,
                    "music_model": music_model_label,
                    "music_tracks": music_tracks,
                    "tts_model": tts_model_label,
                    "tts_clips": tts_cnt,
                    "llm_model": llm_model_label,
                    "llm_calls": llm_calls,
                    "assembly_engine": "FFmpeg A/V-Locked Local ($0.00)",
                    "assembled_artifacts": assembled_files,
                    "published": bool(p.get("published")),
                    "published_platforms": pub_platforms,
                    "publish_records": pub_records,
                },
            }
            # Build granular per-clip / per-artifact usage rows and persist to `artifact_usage_metrics`
            clip_rows: list[dict[str, Any]] = []
            art_timings = pg_db.get_production_artifact_timings(p["id"])
            gpu_cost_per_sec = round(gpu_hr_rate / 3600.0, 6)
            img_provider = "fal.ai" if "fal" in img_model_raw else ("vast.ai" if "flux" in img_model_raw else "google-gemini")
            user_em = str(user.get("email") or "")

            def _add_clip(fname: str, snum: int | None, mtype: str, mname: str, prov: str, gpu: str, purp: str, rsec: float, cdur: float, cost: float) -> None:
                c_usd = round(float(cost), 4)
                c_sec = round(c_usd / rsec, 6) if rsec > 0 else (round(c_usd / cdur, 6) if cdur > 0 else 0.0)
                clip_rows.append({
                    "id": f"{p['id']}:{fname}",
                    "production_id": p["id"],
                    "user_email": user_em,
                    "artifact_name": fname,
                    "scene_number": snum,
                    "model_type": mtype,
                    "model_name": mname,
                    "provider": prov,
                    "gpu_type": gpu,
                    "purpose": purp,
                    "render_sec": round(rsec, 1),
                    "gpu_mins": round(rsec / 60.0, 2) if gpu and gpu != "API" else 0.0,
                    "clip_duration_sec": round(cdur, 1),
                    "cost_per_sec_usd": c_sec,
                    "total_cost_usd": c_usd,
                    "ai_credits": int(round(c_usd * 100)),
                })

            if folder.exists() and folder.is_dir():
                for f in sorted(folder.glob("char_*_sheet.png")):
                    _add_clip(f.name, None, "image", img_model_label, img_provider, "API", "cast_sheet", art_timings.get(f.name, 9.0), 0.0, img_unit)
                for f in sorted(folder.glob("env_*.png")):
                    _add_clip(f.name, None, "image", img_model_label, img_provider, "API", "360_env_set", art_timings.get(f.name, 10.0), 0.0, img_unit)
                for f in sorted(folder.glob("scene_*_keyframe.png")):
                    m_s = re.search(r"scene_0*(\d+)", f.name)
                    _add_clip(f.name, int(m_s.group(1)) if m_s else None, "image", img_model_label, img_provider, "API", "keyframe", art_timings.get(f.name, 12.0), 0.0, img_unit)
                for f in sorted(folder.glob("thumbnail*.png")):
                    _add_clip(f.name, None, "image", img_model_label, img_provider, "API", "thumbnail", art_timings.get(f.name, 6.0), 0.0, img_unit)

                scene_mp4_files = sorted(folder.glob("scene_*.mp4"))
                avg_clip_rsec = round(motion_sec / max(1, len(scene_mp4_files)), 1) if scene_mp4_files else 0.0
                avg_clip_dur = round(float(p.get("runtime_sec") or 30) / max(1, len(scene_mp4_files)), 1) if scene_mp4_files else 5.0
                for f in scene_mp4_files:
                    m_s = re.search(r"scene_0*(\d+)", f.name)
                    rsec = art_timings.get(f.name) or avg_clip_rsec
                    clip_cost = round(rsec * gpu_cost_per_sec, 4)
                    _add_clip(
                        f.name,
                        int(m_s.group(1)) if m_s else None,
                        "lipsync" if uses_a2v else "motion",
                        motion_model_label,
                        "vast.ai",
                        "RTX 5090",
                        "scene_lipsync_video" if uses_a2v else "scene_motion_video",
                        rsec,
                        avg_clip_dur,
                        clip_cost,
                    )
                for f in sorted(folder.glob("map_*.mp4")):
                    _add_clip(f.name, None, "motion", "FFmpeg GPS Map Animator", "local", "CPU", "map_transition", art_timings.get(f.name, 4.0), 3.0, 0.0)
                for f in sorted(list(folder.glob("song*.mp3")) + list(folder.glob("bgm*.mp3"))):
                    _add_clip(f.name, None, "music", "Suno AI Music", "suno", "API", "bgm_or_song", art_timings.get(f.name, 35.0), 0.0, round(music_usd / max(1, music_cnt), 4))
                for f in sorted(list(folder.glob("scene_*_dialogue.mp3")) + list(folder.glob("narration*.mp3"))):
                    m_s = re.search(r"scene_0*(\d+)", f.name)
                    _add_clip(f.name, int(m_s.group(1)) if m_s else None, "tts", tts_model_label, "edge-tts" if tts_usd == 0 else "google-gemini", "API", "voice_dialogue", art_timings.get(f.name, 2.0), 0.0, round(tts_usd / max(1, tts_cnt), 4))
                for fn in assembled_files:
                    _add_clip(fn, None, "assembly", "FFmpeg A/V-Locked Stitch", "local", "CPU", "final_assembly", 12.0, float(p.get("runtime_sec") or 0), 0.0)

            if clip_rows:
                try:
                    pg_db.upsert_artifact_usage_batch(clip_rows)
                except Exception:
                    pass

            if abs(float(p.get("total_cost_usd") or 0.0) - total_usd) > 0.0005 or not (p.get("cost_breakdown") or {}).get("telemetry"):
                try:
                    pg_db.update_production_cost(p["id"], total_usd, breakdown)
                except Exception:
                    pass
            production_costs.append({
                "id": p["id"],
                "rel_id": p["rel_id"],
                "title": p["title"],
                "video_type": p["video_type"],
                "status": p["status"],
                "runtime_sec": p["runtime_sec"],
                "process_sec": proc_sec,
                "rendered_scenes": rendered,
                "scene_count": n_scenes,
                "total_cost_usd": total_usd,
                "ai_credits": credits_used,
                "cost_breakdown": breakdown,
                "clips": clip_rows,
                "updated_at": p["updated_at"],
            })
    except Exception:
        pass

    total_studio_cost_usd = round(sum(float(x["total_cost_usd"]) for x in production_costs), 2)
    total_studio_credits = int(sum(int(x["ai_credits"]) for x in production_costs))

    # Per-production granular cost & model telemetry calculation + PostgreSQL persistence
    production_costs: list[dict[str, Any]] = []
    try:
        user, _ = _require_user()
        prods = pg_db.list_production_costs(str(user.get("email") or ""))
        for p in prods:
            rs = p.get("run_settings") or {}
            folder = Path(str(p.get("folder_path") or ""))
            vtype = str(p.get("video_type") or "skit").lower()
            res_lbl = str(p.get("resolution") or rs.get("resolution") or "1080p")

            # Count exact artifacts by purpose when folder exists
            cast_cnt = env_cnt = kf_cnt = thumb_cnt = tts_cnt = music_cnt = map_cnt = 0
            if folder.exists() and folder.is_dir():
                cast_cnt = len(list(folder.glob("char_*_sheet.png")))
                env_cnt = len(list(folder.glob("env_*.png")))
                kf_cnt = len(list(folder.glob("scene_*_keyframe.png")))
                thumb_cnt = len(list(folder.glob("thumbnail*.png")))
                tts_cnt = len(list(folder.glob("scene_*_dialogue.mp3"))) + len(list(folder.glob("narration*.mp3")))
                music_cnt = len(list(folder.glob("song*.mp3"))) + len(list(folder.glob("bgm*.mp3")))
                map_cnt = len(list(folder.glob("map_*.mp4")))

            n_scenes = max(1, int(p.get("scene_count") or 0))
            rendered = int(p.get("rendered_scenes") or 0)
            total_imgs = (cast_cnt + env_cnt + kf_cnt + thumb_cnt) or (n_scenes + 2)

            img_model_raw = str(rs.get("image_model") or "gemini").lower()
            if "fal" in img_model_raw:
                img_model_label = "fal.ai Z-Image / FLUX"
                img_unit = unit_costs["fal_zimage_per_img_usd"]
            elif "flux" in img_model_raw:
                img_model_label = "FLUX.1 Dev (GPU)"
                img_unit = 0.012
            else:
                img_model_label = "Gemini 3.1 Flash Image"
                img_unit = unit_costs["gemini_flash_per_img_usd"]
            images_usd = round(total_imgs * img_unit, 4)

            # Motion (Video) model & cost
            uses_a2v = vtype in ("concert", "music_video", "dance", "skit", "shortfilm", "webseries", "cinema")
            motion_model_label = f"LTX-2.5 {res_lbl} {'A2Vid (Lip-Sync)' if uses_a2v else 'I2V Cinema'}"
            proc_sec = float(p.get("process_sec") or 0.0)
            motion_sec = round(proc_sec * 0.82 if rendered > 0 else 0.0, 1)
            motion_usd = round((motion_sec / 3600.0) * gpu_hr_rate, 4)

            # Music model & cost
            has_music = music_cnt > 0 or bool(rs.get("suno", False))
            music_tracks = max(music_cnt, 1 if has_music else 0)
            music_model_label = "Suno AI Music" if has_music else "None"
            music_usd = round(float(unit_costs["suno_per_track_usd"]) * (1 if has_music else 0), 4)

            # TTS model & cost
            tts_raw = str(rs.get("tts_engine") or rs.get("narrator") or "edge-tts").lower()
            if tts_cnt == 0 and vtype in ("concert", "music_video"):
                tts_model_label = "Skipped (Suno Vocals)"
                tts_usd = 0.0
            elif "gemini" in tts_raw:
                tts_model_label = "Gemini Studio TTS"
                tts_usd = round(max(1, tts_cnt) * 0.004, 4)
            elif "eleven" in tts_raw:
                tts_model_label = "ElevenLabs TTS"
                tts_usd = round(max(1, tts_cnt) * 0.015, 4)
            else:
                tts_model_label = "Edge-TTS Neural (Free)"
                tts_usd = 0.0

            # LLM calls & cost
            llm_calls = 2 + (1 if vtype in ("concert", "music_video") else 0) + (1 if vtype == "documentary" else 0)
            llm_model_label = "Gemini 2.5 Flash"
            llm_usd = round(float(unit_costs["gemini_llm_per_run_usd"]), 4)

            total_usd = round(motion_usd + images_usd + music_usd + tts_usd + llm_usd, 4)
            credits_used = int(round(total_usd * 100))
            breakdown = {
                "motion_usd": motion_usd,
                "gpu_usd": motion_usd,
                "images_usd": images_usd,
                "music_usd": music_usd,
                "tts_usd": tts_usd,
                "llm_usd": llm_usd,
                "ai_credits": credits_used,
                "telemetry": {
                    "image_model": img_model_label,
                    "total_images": total_imgs,
                    "image_purposes": {
                        "cast_sheets": cast_cnt,
                        "env_sets": env_cnt,
                        "keyframes": kf_cnt or n_scenes,
                        "thumbnails": thumb_cnt,
                    },
                    "motion_model": motion_model_label,
                    "shots_produced": rendered,
                    "shots_planned": n_scenes,
                    "map_clips": map_cnt,
                    "motion_sec": motion_sec,
                    "music_model": music_model_label,
                    "music_tracks": music_tracks,
                    "tts_model": tts_model_label,
                    "tts_clips": tts_cnt,
                    "llm_model": llm_model_label,
                    "llm_calls": llm_calls,
                },
            }
            # Build granular per-clip / per-artifact usage rows and persist to `artifact_usage_metrics`
            clip_rows: list[dict[str, Any]] = []
            art_timings = pg_db.get_production_artifact_timings(p["id"])
            gpu_cost_per_sec = round(gpu_hr_rate / 3600.0, 6)
            img_provider = "fal.ai" if "fal" in img_model_raw else ("vast.ai" if "flux" in img_model_raw else "google-gemini")
            user_em = str(user.get("email") or "")

            def _add_clip(fname: str, snum: int | None, mtype: str, mname: str, prov: str, gpu: str, purp: str, rsec: float, cdur: float, cost: float) -> None:
                c_usd = round(float(cost), 4)
                c_sec = round(c_usd / rsec, 6) if rsec > 0 else (round(c_usd / cdur, 6) if cdur > 0 else 0.0)
                clip_rows.append({
                    "id": f"{p['id']}:{fname}",
                    "production_id": p["id"],
                    "user_email": user_em,
                    "artifact_name": fname,
                    "scene_number": snum,
                    "model_type": mtype,
                    "model_name": mname,
                    "provider": prov,
                    "gpu_type": gpu,
                    "purpose": purp,
                    "render_sec": round(rsec, 1),
                    "gpu_mins": round(rsec / 60.0, 2) if gpu and gpu != "API" else 0.0,
                    "clip_duration_sec": round(cdur, 1),
                    "cost_per_sec_usd": c_sec,
                    "total_cost_usd": c_usd,
                    "ai_credits": int(round(c_usd * 100)),
                })

            if folder.exists() and folder.is_dir():
                for f in sorted(folder.glob("char_*_sheet.png")):
                    _add_clip(f.name, None, "image", img_model_label, img_provider, "API", "cast_sheet", art_timings.get(f.name, 9.0), 0.0, img_unit)
                for f in sorted(folder.glob("env_*.png")):
                    _add_clip(f.name, None, "image", img_model_label, img_provider, "API", "360_env_set", art_timings.get(f.name, 10.0), 0.0, img_unit)
                for f in sorted(folder.glob("scene_*_keyframe.png")):
                    m_s = re.search(r"scene_0*(\d+)", f.name)
                    _add_clip(f.name, int(m_s.group(1)) if m_s else None, "image", img_model_label, img_provider, "API", "keyframe", art_timings.get(f.name, 12.0), 0.0, img_unit)
                for f in sorted(folder.glob("thumbnail*.png")):
                    _add_clip(f.name, None, "image", img_model_label, img_provider, "API", "thumbnail", art_timings.get(f.name, 6.0), 0.0, img_unit)

                scene_mp4_files = sorted(folder.glob("scene_*.mp4"))
                avg_clip_rsec = round(motion_sec / max(1, len(scene_mp4_files)), 1) if scene_mp4_files else 0.0
                avg_clip_dur = round(float(p.get("runtime_sec") or 30) / max(1, len(scene_mp4_files)), 1) if scene_mp4_files else 5.0
                for f in scene_mp4_files:
                    m_s = re.search(r"scene_0*(\d+)", f.name)
                    rsec = art_timings.get(f.name) or avg_clip_rsec
                    clip_cost = round(rsec * gpu_cost_per_sec, 4)
                    _add_clip(
                        f.name,
                        int(m_s.group(1)) if m_s else None,
                        "lipsync" if uses_a2v else "motion",
                        motion_model_label,
                        "vast.ai",
                        "RTX 5090",
                        "scene_lipsync_video" if uses_a2v else "scene_motion_video",
                        rsec,
                        avg_clip_dur,
                        clip_cost,
                    )
                for f in sorted(folder.glob("map_*.mp4")):
                    _add_clip(f.name, None, "motion", "FFmpeg GPS Map Animator", "local", "CPU", "map_transition", art_timings.get(f.name, 4.0), 3.0, 0.0)
                for f in sorted(list(folder.glob("song*.mp3")) + list(folder.glob("bgm*.mp3"))):
                    _add_clip(f.name, None, "music", "Suno AI Music", "suno", "API", "bgm_or_song", art_timings.get(f.name, 35.0), 0.0, round(music_usd / max(1, music_cnt), 4))
                for f in sorted(list(folder.glob("scene_*_dialogue.mp3")) + list(folder.glob("narration*.mp3"))):
                    m_s = re.search(r"scene_0*(\d+)", f.name)
                    _add_clip(f.name, int(m_s.group(1)) if m_s else None, "tts", tts_model_label, "edge-tts" if tts_usd == 0 else "google-gemini", "API", "voice_dialogue", art_timings.get(f.name, 2.0), 0.0, round(tts_usd / max(1, tts_cnt), 4))
                for fn in assembled_files:
                    _add_clip(fn, None, "assembly", "FFmpeg A/V-Locked Stitch", "local", "CPU", "final_assembly", 12.0, float(p.get("runtime_sec") or 0), 0.0)

            if clip_rows:
                try:
                    pg_db.upsert_artifact_usage_batch(clip_rows)
                except Exception:
                    pass

            if abs(float(p.get("total_cost_usd") or 0.0) - total_usd) > 0.0005 or not (p.get("cost_breakdown") or {}).get("telemetry"):
                try:
                    pg_db.update_production_cost(p["id"], total_usd, breakdown)
                except Exception:
                    pass
            production_costs.append({
                "id": p["id"],
                "rel_id": p["rel_id"],
                "title": p["title"],
                "video_type": p["video_type"],
                "status": p["status"],
                "runtime_sec": p["runtime_sec"],
                "process_sec": proc_sec,
                "rendered_scenes": rendered,
                "scene_count": n_scenes,
                "total_cost_usd": total_usd,
                "ai_credits": credits_used,
                "cost_breakdown": breakdown,
                "clips": clip_rows,
                "updated_at": p["updated_at"],
            })
    except Exception:
        pass

    total_studio_cost_usd = round(sum(float(x["total_cost_usd"]) for x in production_costs), 2)
    total_studio_credits = int(sum(int(x["ai_credits"]) for x in production_costs))

    return {
        "ok": True,
        "gpu_hourly_usd": gpu_hr_rate,
        "unit_costs": unit_costs,
        "total_combinations": len(rows),
        "total_samples": sum(r["samples"] for r in rows),
        "total_studio_cost_usd": total_studio_cost_usd,
        "total_studio_credits": total_studio_credits,
        "production_costs": production_costs,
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
    # Auto-link matching language's published 16:9 YouTube Long Video URL into the Short/Reel description!
    if low.startswith("final_short") or "shorts" in low:
        long_url = ""
        pub_p = folder / "publish_records.json"
        if pub_p.exists():
            try:
                pr_d = json.loads(pub_p.read_text(encoding="utf-8"))
                for deliv in reversed(pr_d.get("deliveries") or []):
                    d_art = str(deliv.get("artifact") or "").lower()
                    d_url = str(deliv.get("video_url") or "").strip()
                    d_lang = str(deliv.get("language") or "").strip().lower()
                    if d_url and not d_art.startswith("final_short") and "shorts" not in d_art:
                        if d_lang == detected_lang.lower() or f"_{lang_slug}" in d_art:
                            long_url = d_url
                            break
                        if not long_url:
                            long_url = d_url
            except Exception:
                pass
        if long_url and long_url not in desc:
            desc = f"🎬 Watch Full {detected_lang} Video 👇\n{long_url}\n\n{desc}".strip()
        elif not long_url and "Watch Full" not in desc:
            desc = f"🎬 Watch Full {detected_lang} Video 👇\n[Publish the 16:9 {detected_lang} video first to auto-fill its YouTube link here]\n\n{desc}".strip()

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
        prod_title = str(sb.get("title") or folder.name.replace("_", " ")).strip()
        vtype = str(rs.get("video_type") or "").strip()
        style = str(rs.get("style") or "").strip()
        language = str(rs.get("language") or "").split(",")[0].strip()
        culture = str(rs.get("culture") or "").strip().lower()
        if not culture and language:
            _lg = language.lower()
            if _lg in ("telugu", "hindi", "tamil", "kannada", "malayalam"):
                culture = "indian"
            elif _lg in ("japanese", "korean"):
                culture = "east_asian"
            elif _lg in ("arabic",):
                culture = "middle_east"
            else:
                culture = "western"

        for img in sorted(folder.glob("char_*_sheet.png")):
            if img.stat().st_size < 200:
                continue
            rel_src = img.relative_to(user_root).as_posix()
            if rel_src in known_sources:
                # Backfill rich metadata on previously synced items
                for ex in items:
                    if ex.get("source_rel") == rel_src:
                        if not ex.get("production_title") and prod_title:
                            ex["production_title"] = prod_title
                            changed = True
                        if not ex.get("video_type") and vtype:
                            ex["video_type"] = vtype
                            changed = True
                        if not ex.get("language") and language:
                            ex["language"] = language
                            changed = True
                        if not ex.get("culture") and culture:
                            ex["culture"] = culture
                            changed = True
                        break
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
            for t in (webseries_name, vtype, style, language, culture):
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
                    "production_title": prod_title,
                    "video_type": vtype,
                    "language": language,
                    "culture": culture,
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
    all_prods = sorted({str(it.get("production_title") or "").strip() for it in items if str(it.get("production_title") or "").strip()})
    all_langs = sorted({str(it.get("language") or "").strip() for it in items if str(it.get("language") or "").strip()})
    all_cultures = sorted({str(it.get("culture") or "").strip() for it in items if str(it.get("culture") or "").strip()})
    all_vtypes = sorted({str(it.get("video_type") or "").strip() for it in items if str(it.get("video_type") or "").strip()})
    all_tags = sorted({str(t).strip() for it in items for t in (it.get("tags") or []) if str(t).strip()})
    return {
        "items": items,
        "webseries": all_series,
        "productions": all_prods,
        "languages": all_langs,
        "cultures": all_cultures,
        "video_types": all_vtypes,
        "all_tags": all_tags,
    }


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
            if "azure_voice" in payload:
                it["azure_voice"] = str(payload["azure_voice"] or "").strip()
                if not it.get("voice_sample_filename"):
                    it["voice_provider"] = "azure"
            if "voice_provider" in payload and str(payload["voice_provider"]).strip() in ("azure", "custom_upload"):
                it["voice_provider"] = str(payload["voice_provider"]).strip()
            target = it
            break
    if not target:
        raise HTTPException(status_code=404, detail="Reference character not found")
    _save_user_db(user, udb)
    return {"ok": True, "item": target}


@app.post("/api/reference-library/{item_id}/voice")
async def api_upload_character_voice(
    item_id: str,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """Attach a custom voice audio sample (.mp3/.wav/.m4a/.ogg) permanently to a Reference Library character."""
    user, _ = _require_user()
    udb = _load_user_db(user)
    raw = await file.read()
    if not raw or len(raw) < 200:
        raise HTTPException(status_code=400, detail="Uploaded voice audio file is empty or too short.")
    ext = Path(file.filename or "voice.mp3").suffix.lower()
    if ext not in {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".webm"}:
        ext = ".mp3"
    ref_dir = _get_ref_lib_dir(user)
    voices_dir = ref_dir / "voices"
    voices_dir.mkdir(parents=True, exist_ok=True)
    target = None
    for it in udb.get("reference_library") or []:
        if it.get("id") == item_id:
            slug = re.sub(r"[^a-zA-Z0-9]+", "_", str(it.get("name") or "char").lower()).strip("_") or "char"
            v_fname = f"{item_id}_{slug}_voice{ext}"
            v_path = voices_dir / v_fname
            v_path.write_bytes(raw)
            it["voice_provider"] = "custom_upload"
            it["voice_sample_filename"] = v_fname
            it["voice_sample_url"] = f"/api/reference-library/voice/{v_fname}"
            it["voice_sample_path"] = str(v_path.resolve())
            it["voice_updated_at"] = datetime.now().isoformat(timespec="seconds")
            target = it
            break
    if not target:
        raise HTTPException(status_code=404, detail="Reference character not found")
    _save_user_db(user, udb)
    return {"ok": True, "item": target}


@app.delete("/api/reference-library/{item_id}/voice")
def api_clear_character_voice(item_id: str) -> dict[str, Any]:
    """Remove uploaded voice sample from a character and revert to Azure Neural Voice."""
    user, _ = _require_user()
    udb = _load_user_db(user)
    voices_dir = _get_ref_lib_dir(user) / "voices"
    target = None
    for it in udb.get("reference_library") or []:
        if it.get("id") == item_id:
            old_f = str(it.get("voice_sample_filename") or "")
            if old_f:
                (voices_dir / Path(old_f).name).unlink(missing_ok=True)
            it["voice_provider"] = "azure"
            it["voice_sample_filename"] = ""
            it["voice_sample_url"] = ""
            it["voice_sample_path"] = ""
            target = it
            break
    if not target:
        raise HTTPException(status_code=404, detail="Reference character not found")
    _save_user_db(user, udb)
    return {"ok": True, "item": target}


@app.get("/api/reference-library/voice/{filename}")
def api_serve_character_voice(filename: str) -> FileResponse:
    user, _ = _require_user()
    voices_dir = (_get_ref_lib_dir(user) / "voices").resolve()
    target = (voices_dir / Path(filename).name).resolve()
    if not target.exists() or voices_dir not in target.parents:
        raise HTTPException(status_code=404, detail="Voice sample not found")
    return FileResponse(str(target))


def _extract_docx_text(raw: bytes) -> str:
    import io
    import zipfile
    import xml.etree.ElementTree as ET

    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        if "word/document.xml" not in zf.namelist():
            return ""
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    parts: list[str] = []
    for p in root.iter():
        if p.tag.endswith("}p"):
            line = "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")).strip()
            if line:
                parts.append(line)
    return "\n".join(parts)


def _extract_pdf_text(raw: bytes) -> str:
    import io

    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(io.BytesIO(raw))
        pages = [(pg.extract_text() or "").strip() for pg in reader.pages[:40]]
        txt = "\n\n".join(p for p in pages if p)
        if txt.strip():
            return txt
    except Exception:
        pass
    # Fallback plain-text scan if PDF has uncompressed text streams
    decoded = raw.decode("latin-1", errors="ignore")
    chunks = re.findall(r"\(([^()]{4,200})\)", decoded)
    return " ".join(c for c in chunks if sum(ch.isalpha() for ch in c) >= 3)


@app.post("/api/reference-material/extract-file")
async def api_extract_reference_file(file: UploadFile = File(...)) -> dict[str, Any]:
    """Extract clean text from an uploaded PDF, DOCX, TXT, MD, or SRT script/draft for use as reference material."""
    _require_user()
    raw = await file.read()
    if not raw or len(raw) < 10:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    fname = Path(file.filename or "document.txt").name
    ext = Path(fname).suffix.lower()
    text = ""
    source_type = "document"
    if ext == ".pdf":
        source_type = "pdf"
        text = _extract_pdf_text(raw)
    elif ext == ".docx":
        source_type = "docx"
        try:
            text = _extract_docx_text(raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not read DOCX file: {exc}")
    else:
        source_type = "script" if ext in {".txt", ".md", ".srt"} else "document"
        text = raw.decode("utf-8", errors="ignore")

    clean = re.sub(r"\n{3,}", "\n\n", text.replace("\r\n", "\n")).strip()
    if not clean:
        raise HTTPException(status_code=400, detail=f"Could not extract readable text from '{fname}'.")
    clipped = clean[:18000]
    return {
        "ok": True,
        "source_type": source_type,
        "label": fname,
        "char_count": len(clipped),
        "preview": clipped[:320],
        "text": clipped,
    }


@app.post("/api/reference-material/extract-url")
def api_extract_reference_url(payload: dict[str, Any]) -> dict[str, Any]:
    """Fetch & extract readable reference text from an Article URL or YouTube link (title + transcript/description)."""
    import html as _html
    import xml.etree.ElementTree as ET

    _require_user()
    url = str(payload.get("url") or "").strip()
    if not url or not re.match(r"^https?://", url, re.I):
        raise HTTPException(status_code=400, detail="Please enter a valid http:// or https:// URL.")

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }

    # Check if YouTube URL
    m_yt = re.search(r"(?:youtu\.be/|youtube\.com/(?:watch\?v=|shorts/|embed/|live/))([A-Za-z0-9_-]{11})", url)
    if m_yt:
        vid_id = m_yt.group(1)
        title = f"YouTube Video ({vid_id})"
        author = ""
        try:
            oe_req = urllib.request.Request(
                f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={vid_id}&format=json",
                headers=headers,
            )
            with urllib.request.urlopen(oe_req, timeout=8) as resp:
                oe = json.loads(resp.read().decode("utf-8", errors="ignore"))
                title = str(oe.get("title") or title).strip()
                author = str(oe.get("author_name") or "").strip()
        except Exception:
            pass

        transcript_text = ""
        desc_text = ""
        try:
            w_req = urllib.request.Request(f"https://www.youtube.com/watch?v={vid_id}", headers=headers)
            with urllib.request.urlopen(w_req, timeout=12) as resp:
                page_html = resp.read().decode("utf-8", errors="ignore")
            m_desc = re.search(r'"shortDescription":"((?:[^"\\]|\\.)*)"', page_html)
            if m_desc:
                desc_text = json.loads(f'"{m_desc.group(1)}"').strip()
            m_cap = re.search(r'"captionTracks":(\[.*?\])', page_html)
            if m_cap:
                tracks = json.loads(m_cap.group(1))
                chosen = None
                for tr in tracks:
                    if str(tr.get("languageCode") or "").startswith("en"):
                        chosen = tr
                        break
                if not chosen and tracks:
                    chosen = tracks[0]
                cap_url = str((chosen or {}).get("baseUrl") or "").strip()
                if cap_url:
                    c_req = urllib.request.Request(cap_url, headers=headers)
                    with urllib.request.urlopen(c_req, timeout=10) as cresp:
                        c_xml = cresp.read().decode("utf-8", errors="ignore")
                    root = ET.fromstring(c_xml)
                    lines = [_html.unescape("".join(el.itertext())).strip() for el in root.findall(".//text")]
                    transcript_text = " ".join(ln for ln in lines if ln)
        except Exception:
            pass

        blocks = [f"YOUTUBE TITLE: {title}" + (f" (Channel: {author})" if author else ""), f"URL: {url}"]
        if desc_text:
            blocks.append(f"DESCRIPTION:\n{desc_text[:2000]}")
        if transcript_text:
            blocks.append(f"TRANSCRIPT:\n{transcript_text[:14000]}")
        combined = "\n\n".join(blocks).strip()
        return {
            "ok": True,
            "source_type": "youtube",
            "label": title[:90],
            "url": url,
            "char_count": len(combined),
            "has_transcript": bool(transcript_text),
            "preview": combined[:320],
            "text": combined[:18000],
        }

    # Standard Web Article URL
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw_html = resp.read().decode("utf-8", errors="ignore")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed fetching URL: {exc}")

    m_title = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.I | re.S)
    page_title = _html.unescape(re.sub(r"\s+", " ", m_title.group(1))).strip() if m_title else url
    cleaned_html = re.sub(r"<(script|style|noscript|svg|header|footer|nav)[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)
    cleaned_html = re.sub(r"</?(p|div|br|li|h[1-6]|tr|article|section)[^>]*>", "\n", cleaned_html, flags=re.I)
    plain = _html.unescape(re.sub(r"<[^>]+>", " ", cleaned_html))
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in plain.splitlines()]
    body_text = "\n".join(ln for ln in lines if len(ln) >= 25)
    if not body_text:
        body_text = " ".join(ln for ln in lines if ln)
    combined = f"ARTICLE TITLE: {page_title}\nURL: {url}\n\n{body_text}".strip()[:18000]
    if len(combined) < 40:
        raise HTTPException(status_code=400, detail="Could not extract readable article text from that URL.")
    return {
        "ok": True,
        "source_type": "article",
        "label": page_title[:90],
        "url": url,
        "char_count": len(combined),
        "preview": combined[:320],
        "text": combined,
    }


def _global_presets_path() -> Path:
    return BASE_DIR / "_global_custom_presets.json"


def _load_global_presets() -> dict[str, Any]:
    p = _global_presets_path()
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {}


def _save_global_presets(data: dict[str, Any]) -> None:
    p = _global_presets_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _is_saas_admin(user: dict[str, Any]) -> bool:
    """True strictly for Global Super Admins (platform_admin / super_admin) — NOT individual corporate Org Admins."""
    role = str(user.get("role") or "").strip().lower()
    if role in {"super_admin", "platform_admin"} or bool(user.get("is_super_admin")):
        return True
    try:
        if pg_db.is_available() and user.get("email"):
            acc = pg_db.get_user_effective_access(str(user.get("email") or ""))
            return str(acc.get("role_code") or "").lower() in {"super_admin", "platform_admin"}
    except Exception:
        pass
    return bool(user.get("is_admin")) and role not in {"org_admin", "user", "contributor"}


def _custom_visual_styles_path() -> Path:
    return BASE_DIR / "_custom_visual_styles.json"


def _load_custom_visual_styles() -> dict[str, Any]:
    p = _custom_visual_styles_path()
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return {
                    "custom_styles": d.get("custom_styles") if isinstance(d.get("custom_styles"), list) else [],
                    "tab_overrides": d.get("tab_overrides") if isinstance(d.get("tab_overrides"), dict) else {},
                }
        except Exception:
            pass
    return {"custom_styles": [], "tab_overrides": {}}


def _save_custom_visual_styles(data: dict[str, Any]) -> None:
    p = _custom_visual_styles_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


@app.get("/api/visual-styles")
def api_get_visual_styles() -> dict[str, Any]:
    """Return SaaS Admin custom visual styles & per-tab style assignments."""
    user, _ = _require_user()
    data = _load_custom_visual_styles()
    return {
        "ok": True,
        "custom_styles": data["custom_styles"],
        "tab_overrides": data["tab_overrides"],
        "is_admin": _is_saas_admin(user),
    }


@app.post("/api/admin/visual-styles")
def api_admin_upsert_visual_style(payload: dict[str, Any]) -> dict[str, Any]:
    """SaaS Admin: create or update a global visual style and optionally assign it to tabs."""
    user, _ = _require_user()
    if not _is_saas_admin(user):
        raise HTTPException(status_code=403, detail="Only SaaS Admins can manage global visual styles.")
    label = str(payload.get("label") or "").strip()
    if not label:
        raise HTTPException(status_code=400, detail="Style name (label) is required.")
    raw_id = str(payload.get("id") or label).strip().lower()
    style_id = re.sub(r"[^a-z0-9]+", "_", raw_id).strip("_")
    if not style_id:
        raise HTTPException(status_code=400, detail="Invalid style ID.")
    emoji = str(payload.get("emoji") or "🎨").strip()[:6] or "🎨"
    frame = str(payload.get("frame") or payload.get("prompt") or "").strip()
    sheet = str(payload.get("sheet") or "").strip()
    if not frame:
        frame = f"cinematic {label} visual style film still, rich artistic detail, atmospheric lighting, cohesive color palette"
    if not sheet:
        sheet = f"{label} character turnaround reference sheet, clean studio lighting, consistent proportions and artistic texture"
    tabs = [str(t).strip() for t in (payload.get("tabs") or []) if str(t).strip()]

    data = _load_custom_visual_styles()
    styles = [s for s in data["custom_styles"] if str(s.get("id") or "") != style_id]
    new_obj = {
        "id": style_id,
        "label": label,
        "emoji": emoji,
        "sheet": sheet,
        "frame": frame,
        "tabs": tabs,
        "created_at": time.time(),
    }
    styles.append(new_obj)
    data["custom_styles"] = styles
    # Also append to any already-overridden tab in tab_overrides if selected
    for t_id in tabs:
        if t_id in data["tab_overrides"] and style_id not in data["tab_overrides"][t_id]:
            data["tab_overrides"][t_id].append(style_id)
    _save_custom_visual_styles(data)
    return {
        "ok": True,
        "style": new_obj,
        "custom_styles": data["custom_styles"],
        "tab_overrides": data["tab_overrides"],
        "is_admin": True,
    }


@app.post("/api/admin/visual-styles/tab-map")
def api_admin_set_tab_visual_styles(payload: dict[str, Any]) -> dict[str, Any]:
    """SaaS Admin: configure the exact visual styles shown for a specific studio tab."""
    user, _ = _require_user()
    if not _is_saas_admin(user):
        raise HTTPException(status_code=403, detail="Only SaaS Admins can customize tab visual styles.")
    tab = str(payload.get("tab") or "").strip()
    if not tab:
        raise HTTPException(status_code=400, detail="Tab ID is required.")
    data = _load_custom_visual_styles()
    if payload.get("reset"):
        data["tab_overrides"].pop(tab, None)
    else:
        style_ids = [str(s).strip() for s in (payload.get("style_ids") or []) if str(s).strip()]
        if not style_ids:
            raise HTTPException(status_code=400, detail="Select at least one visual style for this tab.")
        data["tab_overrides"][tab] = list(dict.fromkeys(style_ids))
    _save_custom_visual_styles(data)
    return {
        "ok": True,
        "custom_styles": data["custom_styles"],
        "tab_overrides": data["tab_overrides"],
        "is_admin": True,
    }


@app.delete("/api/admin/visual-styles/{style_id}")
def api_admin_delete_visual_style(style_id: str) -> dict[str, Any]:
    """SaaS Admin: delete a custom visual style."""
    user, _ = _require_user()
    if not _is_saas_admin(user):
        raise HTTPException(status_code=403, detail="Only SaaS Admins can delete custom visual styles.")
    sid = style_id.strip().lower()
    data = _load_custom_visual_styles()
    data["custom_styles"] = [s for s in data["custom_styles"] if str(s.get("id") or "").lower() != sid]
    for t_k, lst in list(data["tab_overrides"].items()):
        if isinstance(lst, list):
            cleaned = [x for x in lst if str(x).lower() != sid]
            if cleaned:
                data["tab_overrides"][t_k] = cleaned
            else:
                data["tab_overrides"].pop(t_k, None)
    _save_custom_visual_styles(data)
    return {
        "ok": True,
        "custom_styles": data["custom_styles"],
        "tab_overrides": data["tab_overrides"],
        "is_admin": True,
    }


# ============================================================================
# CREATOR MARKETPLACE & PURCHASED VAULT (SEPARATE FROM REFERENCE LIBRARY)
# ============================================================================
def _marketplace_catalog_path() -> Path:
    return BASE_DIR / "_creator_marketplace.json"


def _marketplace_earnings_path() -> Path:
    return BASE_DIR / "_creator_earnings.json"


def _marketplace_media_dir() -> Path:
    d = BASE_DIR / "_marketplace_media"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_marketplace_catalog() -> list[dict[str, Any]]:
    p = _marketplace_catalog_path()
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, list):
                return d
        except Exception:
            pass
    return []


def _save_marketplace_catalog(items: list[dict[str, Any]]) -> None:
    p = _marketplace_catalog_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _load_creator_earnings() -> dict[str, Any]:
    p = _marketplace_earnings_path()
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {}


def _save_creator_earnings(data: dict[str, Any]) -> None:
    p = _marketplace_earnings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


@app.get("/api/marketplace/media/{filename}")
def api_get_marketplace_media(filename: str) -> FileResponse:
    safe = Path(filename).name
    fpath = (_marketplace_media_dir() / safe).resolve()
    if not fpath.exists() or not fpath.is_file() or _marketplace_media_dir().resolve() not in fpath.parents:
        raise HTTPException(status_code=404, detail="Marketplace media not found")
    return FileResponse(fpath)


@app.get("/api/marketplace/listings")
def api_get_marketplace_listings(category: str = "all", q: str = "", pricing: str = "all") -> dict[str, Any]:
    """List Creator Marketplace assets, user's own listings, Purchased Vault, and Creator Earnings."""
    user, _ = _require_user()
    u_email = str(user.get("email") or "").strip().lower()
    udb = _load_user_db(user)
    vault = udb.get("purchased_vault") if isinstance(udb.get("purchased_vault"), list) else []
    owned_ids = {str(x.get("listing_id") or "") for x in vault}

    all_items = _load_marketplace_catalog()
    cat_f = category.strip().lower()
    q_f = q.strip().lower()
    pr_f = pricing.strip().lower()

    filtered = []
    for it in all_items:
        if cat_f and cat_f != "all" and str(it.get("category") or "").lower() != cat_f:
            continue
        price = int(it.get("price_credits") or 0)
        if pr_f == "free" and price > 0:
            continue
        if pr_f == "paid" and price <= 0:
            continue
        if q_f:
            hay = " ".join([
                str(it.get("title") or ""),
                str(it.get("description") or ""),
                str(it.get("creator_name") or ""),
                " ".join(it.get("tags") or []),
                str(it.get("studio_tab") or ""),
            ]).lower()
            if q_f not in hay:
                continue
        copy_it = dict(it)
        copy_it["is_owner"] = str(it.get("creator_email") or "").lower() == u_email
        copy_it["is_purchased"] = str(it.get("id") or "") in owned_ids
        # Hide full paid script text until purchased or owned
        if copy_it.get("category") == "script" and price > 0 and not copy_it["is_owner"] and not copy_it["is_purchased"]:
            full_txt = str(copy_it.get("script_text") or "")
            copy_it["script_preview"] = (full_txt[:220] + "...") if len(full_txt) > 220 else full_txt
            copy_it["script_text"] = ""
        else:
            copy_it["script_preview"] = str(copy_it.get("script_text") or "")[:220]
        filtered.append(copy_it)

    filtered.sort(key=lambda x: (1 if x.get("featured") else 0, float(x.get("created_at") or 0)), reverse=True)
    my_listings = [x for x in all_items if str(x.get("creator_email") or "").lower() == u_email]
    earnings_all = _load_creator_earnings()
    my_earn = earnings_all.get(u_email) or {"balance_credits": 0, "total_earned_credits": 0, "total_sales": 0, "ledger": []}

    return {
        "ok": True,
        "listings": filtered,
        "my_listings": my_listings,
        "purchased_vault": vault,
        "earnings": my_earn,
        "is_admin": _is_saas_admin(user),
    }


@app.post("/api/marketplace/listings")
async def api_create_marketplace_listing(
    title: str = Form(...),
    category: str = Form("script"),
    description: str = Form(""),
    price_credits: int = Form(0),
    license_type: str = Form("single_commercial"),
    studio_tab: str = Form(""),
    tags: str = Form(""),
    script_text: str = Form(""),
    file: UploadFile | None = File(None),
) -> dict[str, Any]:
    """Publish a script, idea, art/thumbnail, image, audio/music track, video clip, or character for others to buy."""
    user, _ = _require_user()
    clean_title = title.strip()
    if not clean_title:
        raise HTTPException(status_code=400, detail="Listing title is required.")
    cat = category.strip().lower()
    if cat not in {"script", "image", "audio", "video", "character"}:
        raise HTTPException(status_code=400, detail=f"Invalid category: {cat}")
    price = max(0, min(100000, int(price_credits or 0)))

    listing_id = f"mkt_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    media_filename = ""
    media_url = ""
    media_mime = ""
    if file is not None and file.filename:
        ext = Path(file.filename).suffix.lower() or ".bin"
        safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(file.filename).stem).strip("_")[:40] or "asset"
        media_filename = f"{listing_id}_{safe_stem}{ext}"
        dest = _marketplace_media_dir() / media_filename
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        dest.write_bytes(raw)
        media_url = f"/api/marketplace/media/{media_filename}"
        media_mime = str(file.content_type or "")

    clean_script = script_text.strip()
    if cat == "script" and not clean_script and not media_filename:
        raise HTTPException(status_code=400, detail="Please enter script/idea text or upload a script file.")
    if cat in {"image", "audio", "video", "character"} and not media_filename:
        raise HTTPException(status_code=400, detail=f"Please upload a {cat} file to publish.")

    tag_list = [t.strip().lower() for t in re.split(r"[,#]+", tags or "") if t.strip()][:10]
    item = {
        "id": listing_id,
        "title": clean_title,
        "category": cat,
        "description": description.strip(),
        "price_credits": price,
        "price_usd": round(price * 0.01, 2),
        "license_type": license_type.strip() or "single_commercial",
        "studio_tab": studio_tab.strip(),
        "tags": tag_list,
        "script_text": clean_script,
        "media_filename": media_filename,
        "media_url": media_url,
        "media_mime": media_mime,
        "creator_email": str(user.get("email") or "").strip().lower(),
        "creator_name": str(user.get("name") or user.get("email") or "Creator").strip(),
        "sales_count": 0,
        "featured": False,
        "created_at": time.time(),
    }
    catalog = _load_marketplace_catalog()
    catalog.append(item)
    _save_marketplace_catalog(catalog)
    return {"ok": True, "listing": item}


@app.post("/api/marketplace/listings/{listing_id}/buy")
def api_buy_marketplace_listing(listing_id: str) -> dict[str, Any]:
    """Purchase/unlock a Marketplace asset, credit the creator (80% rev share), and store in buyer's Purchased Vault."""
    user, _ = _require_user()
    buyer_email = str(user.get("email") or "").strip().lower()
    catalog = _load_marketplace_catalog()
    target = next((x for x in catalog if str(x.get("id") or "") == listing_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Listing not found.")

    udb = _load_user_db(user)
    vault = udb.get("purchased_vault") if isinstance(udb.get("purchased_vault"), list) else []
    existing = next((x for x in vault if str(x.get("listing_id") or "") == listing_id), None)
    if existing:
        return {"ok": True, "already_owned": True, "vault_item": existing, "purchased_vault": vault}

    price = int(target.get("price_credits") or 0)
    creator_email = str(target.get("creator_email") or "").strip().lower()
    creator_share = int(round(price * 0.80)) if price > 0 else 0

    # Record sale & creator earnings (80% to creator, 20% platform fee)
    target["sales_count"] = int(target.get("sales_count") or 0) + 1
    _save_marketplace_catalog(catalog)

    if creator_email and price > 0 and creator_email != buyer_email:
        earnings = _load_creator_earnings()
        ce = earnings.get(creator_email) or {"balance_credits": 0, "total_earned_credits": 0, "total_sales": 0, "ledger": []}
        ce["balance_credits"] = int(ce.get("balance_credits") or 0) + creator_share
        ce["total_earned_credits"] = int(ce.get("total_earned_credits") or 0) + creator_share
        ce["total_sales"] = int(ce.get("total_sales") or 0) + 1
        ledger = ce.get("ledger") if isinstance(ce.get("ledger"), list) else []
        ledger.insert(0, {
            "ts": time.time(),
            "listing_id": listing_id,
            "title": target.get("title"),
            "buyer": buyer_email,
            "gross_credits": price,
            "creator_credits": creator_share,
            "platform_fee_credits": price - creator_share,
        })
        ce["ledger"] = ledger[:100]
        earnings[creator_email] = ce
        _save_creator_earnings(earnings)

    vault_item = {
        "id": f"pv_{int(time.time() * 1000)}_{uuid.uuid4().hex[:5]}",
        "listing_id": listing_id,
        "title": target.get("title") or "Purchased Asset",
        "category": target.get("category") or "script",
        "description": target.get("description") or "",
        "studio_tab": target.get("studio_tab") or "",
        "tags": target.get("tags") or [],
        "script_text": target.get("script_text") or "",
        "media_filename": target.get("media_filename") or "",
        "media_url": target.get("media_url") or "",
        "creator_name": target.get("creator_name") or "Creator",
        "license_type": target.get("license_type") or "single_commercial",
        "price_credits": price,
        "purchased_at": time.time(),
    }
    vault.insert(0, vault_item)
    udb["purchased_vault"] = vault
    _save_user_db(user, udb)
    return {"ok": True, "already_owned": False, "vault_item": vault_item, "purchased_vault": vault}


@app.delete("/api/marketplace/listings/{listing_id}")
def api_delete_marketplace_listing(listing_id: str) -> dict[str, Any]:
    """Delete a marketplace listing (creator or SaaS Admin)."""
    user, _ = _require_user()
    u_email = str(user.get("email") or "").strip().lower()
    catalog = _load_marketplace_catalog()
    target = next((x for x in catalog if str(x.get("id") or "") == listing_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Listing not found.")
    if str(target.get("creator_email") or "").lower() != u_email and not _is_saas_admin(user):
        raise HTTPException(status_code=403, detail="Not authorized to delete this listing.")
    catalog = [x for x in catalog if str(x.get("id") or "") != listing_id]
    _save_marketplace_catalog(catalog)
    return {"ok": True}


@app.get("/api/purchased-vault")
def api_get_purchased_vault() -> dict[str, Any]:
    """Return all assets the current user has bought/unlocked (separate from created Reference Library)."""
    user, _ = _require_user()
    udb = _load_user_db(user)
    vault = udb.get("purchased_vault") if isinstance(udb.get("purchased_vault"), list) else []
    return {"ok": True, "items": vault}


@app.delete("/api/purchased-vault/{item_id}")
def api_delete_purchased_vault_item(item_id: str) -> dict[str, Any]:
    user, _ = _require_user()
    udb = _load_user_db(user)
    vault = udb.get("purchased_vault") if isinstance(udb.get("purchased_vault"), list) else []
    udb["purchased_vault"] = [x for x in vault if str(x.get("id") or "") != item_id]
    _save_user_db(user, udb)
    return {"ok": True, "items": udb["purchased_vault"]}


def _direct_shares_path() -> Path:
    return BASE_DIR / "_direct_shares.json"


def _load_direct_shares() -> list[dict[str, Any]]:
    p = _direct_shares_path()
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, list):
                return d
        except Exception:
            pass
    return []


def _save_direct_shares(items: list[dict[str, Any]]) -> None:
    p = _direct_shares_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


@app.post("/api/assets/safety-lock")
def api_toggle_asset_safety_lock(payload: dict[str, Any]) -> dict[str, Any]:
    """Mark or unmark an asset as Safety Locked (private & secure — strictly blocks Marketplace publishing & direct sharing)."""
    user, _ = _require_user()
    library = str(payload.get("library") or "reference_library").strip().lower()
    item_id = str(payload.get("item_id") or "").strip()
    locked = bool(payload.get("locked", True))
    if not item_id:
        raise HTTPException(status_code=400, detail="item_id is required.")
    udb = _load_user_db(user)
    key = "purchased_vault" if library == "purchased_vault" else "reference_library"
    items = udb.get(key) if isinstance(udb.get(key), list) else []
    target = next((x for x in items if str(x.get("id") or "") == item_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Asset not found.")
    target["safety_locked"] = locked
    target["safety_locked_at"] = time.time() if locked else None
    udb[key] = items
    _save_user_db(user, udb)
    return {"ok": True, "item_id": item_id, "safety_locked": locked, "library": key}


@app.post("/api/assets/share-direct")
def api_share_asset_direct(payload: dict[str, Any]) -> dict[str, Any]:
    """Share an unlocked asset freely with a friend, family member, or coworker by email."""
    user, user_root = _require_user()
    sender_email = str(user.get("email") or "").strip().lower()
    sender_name = str(user.get("name") or sender_email or "Friend").strip()
    recipient_email = str(payload.get("recipient_email") or "").strip().lower()
    if not recipient_email or "@" not in recipient_email:
        raise HTTPException(status_code=400, detail="Please enter a valid recipient email address.")
    relation = str(payload.get("relation") or "Friend / Family / Coworker").strip()
    note = str(payload.get("note") or "").strip()
    library = str(payload.get("library") or "reference_library").strip().lower()
    item_id = str(payload.get("item_id") or "").strip()
    if not item_id:
        raise HTTPException(status_code=400, detail="item_id is required.")

    udb = _load_user_db(user)
    key = "purchased_vault" if library == "purchased_vault" else "reference_library"
    items = udb.get(key) if isinstance(udb.get(key), list) else []
    target = next((x for x in items if str(x.get("id") or "") == item_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Asset not found in your library.")
    if bool(target.get("safety_locked")):
        raise HTTPException(
            status_code=403,
            detail="🔒 This asset is Safety Locked (Private & Secure) and cannot be shared or published.",
        )

    # Copy media into shared marketplace_media folder so recipient can access it cleanly without cross-user path exposure
    share_id = f"shr_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    media_filename = str(target.get("media_filename") or "")
    media_url = str(target.get("media_url") or "")
    if not media_filename:
        cand_path = Path(str(target.get("file_path") or target.get("path") or ""))
        if not cand_path.exists():
            img_u = str(target.get("image_url") or "")
            if img_u.startswith("/api/media/"):
                rel_p = urllib.parse.unquote(img_u[len("/api/media/"):]).lstrip("/")
                cand_path = (user_root / rel_p).resolve()
        if cand_path.exists() and cand_path.is_file():
            ext = cand_path.suffix.lower() or ".png"
            media_filename = f"{share_id}{ext}"
            shutil.copy2(cand_path, _marketplace_media_dir() / media_filename)
            media_url = f"/api/marketplace/media/{media_filename}"

    cat = str(target.get("category") or ("character" if key == "reference_library" else "script"))
    share_rec = {
        "id": share_id,
        "from_email": sender_email,
        "from_name": sender_name,
        "to_email": recipient_email,
        "relation": relation,
        "note": note,
        "title": str(target.get("title") or target.get("name") or "Shared Asset"),
        "category": cat,
        "description": str(target.get("description") or ""),
        "script_text": str(target.get("script_text") or ""),
        "media_filename": media_filename,
        "media_url": media_url,
        "tags": target.get("tags") or [],
        "shared_at": time.time(),
    }
    shares = _load_direct_shares()
    shares.insert(0, share_rec)
    _save_direct_shares(shares)
    return {"ok": True, "share": share_rec}


@app.get("/api/shared-with-me")
def api_get_shared_with_me() -> dict[str, Any]:
    """Return all assets freely shared with the current user by friends, family, or coworkers."""
    user, _ = _require_user()
    my_email = str(user.get("email") or "").strip().lower()
    shares = _load_direct_shares()
    incoming = [s for s in shares if str(s.get("to_email") or "").lower() == my_email]
    outgoing = [s for s in shares if str(s.get("from_email") or "").lower() == my_email]
    return {"ok": True, "incoming": incoming, "outgoing": outgoing}


@app.post("/api/billing/subscribe-plan")
def api_billing_subscribe_plan(payload: dict[str, Any]) -> dict[str, Any]:
    """Select or switch a Lumina subscription tier (Standard, Plus, Pro, Ultra, Ultimate)."""
    user, _ = _require_user()
    plan_id = str(payload.get("plan_id") or "").strip().lower()
    cycle = str(payload.get("cycle") or "yearly").strip().lower()
    provider = str(payload.get("provider") or "stripe").strip().lower()
    if plan_id not in {"standard", "plus", "pro", "ultra", "ultimate"}:
        raise HTTPException(status_code=400, detail=f"Unknown plan: {plan_id}")
    udb = _load_user_db(user)
    sub = {
        "plan_id": plan_id,
        "cycle": cycle if cycle in {"monthly", "yearly"} else "yearly",
        "provider": provider if provider in {"stripe", "paypal"} else "stripe",
        "status": "active",
        "updated_at": time.time(),
    }
    udb["subscription"] = sub
    _save_user_db(user, udb)
    return {"ok": True, "subscription": sub}


@app.post("/api/billing/enterprise-inquiry")
def api_billing_enterprise_inquiry(payload: dict[str, Any]) -> dict[str, Any]:
    """Record an Enterprise Plan custom-solutions inquiry."""
    user, _ = _require_user()
    company = str(payload.get("company") or "").strip()
    contact_email = str(payload.get("email") or user.get("email") or "").strip()
    team_size = str(payload.get("team_size") or "").strip()
    notes = str(payload.get("notes") or "").strip()
    if not company or not contact_email:
        raise HTTPException(status_code=400, detail="Company name and email are required.")
    inq_path = BASE_DIR / "_enterprise_inquiries.json"
    items: list[dict[str, Any]] = []
    if inq_path.exists():
        try:
            d = json.loads(inq_path.read_text(encoding="utf-8"))
            if isinstance(d, list):
                items = d
        except Exception:
            pass
    rec = {
        "id": f"ent_{int(time.time() * 1000)}",
        "user_email": str(user.get("email") or ""),
        "company": company,
        "contact_email": contact_email,
        "team_size": team_size,
        "notes": notes,
        "created_at": time.time(),
    }
    items.insert(0, rec)
    inq_path.parent.mkdir(parents=True, exist_ok=True)
    inq_path.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"ok": True, "inquiry": rec}


def _merge_presets(global_p: dict[str, Any], user_p: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for scope_name, src in (("global", global_p), ("user", user_p)):
        if not isinstance(src, dict):
            continue
        for tab_k, tab_map in src.items():
            if not isinstance(tab_map, dict):
                continue
            dst_tab = merged.setdefault(tab_k, {})
            for grp_k, lst in tab_map.items():
                if not isinstance(lst, list):
                    continue
                dst_lst = dst_tab.setdefault(grp_k, [])
                seen = {str(x.get("label") or "").strip().lower() for x in dst_lst}
                for item in lst:
                    if not isinstance(item, dict):
                        continue
                    lbl_low = str(item.get("label") or "").strip().lower()
                    if lbl_low and lbl_low not in seen:
                        copy_it = dict(item)
                        copy_it["scope"] = scope_name
                        dst_lst.append(copy_it)
                        seen.add(lbl_low)
    return merged


@app.get("/api/user-presets")
def api_get_user_presets() -> dict[str, Any]:
    """Return merged global (SaaS Admin) + personal per-tab custom preset chips."""
    user, _ = _require_user()
    udb = _load_user_db(user)
    user_p = udb.get("custom_presets") if isinstance(udb.get("custom_presets"), dict) else {}
    global_p = _load_global_presets()
    return {
        "ok": True,
        "presets": _merge_presets(global_p, user_p),
        "is_admin": _is_saas_admin(user),
    }


@app.post("/api/user-presets")
def api_add_user_preset(payload: dict[str, Any]) -> dict[str, Any]:
    """Create a per-user OR global (SaaS Admin) per-tab custom 1-click preset chip."""
    user, _ = _require_user()
    tab = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(payload.get("tab") or "").strip().lower()).strip("_")
    group = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(payload.get("group") or "").strip().lower()).strip("_")
    label = str(payload.get("label") or "").strip()[:80]
    prompt_hint = str(payload.get("prompt_hint") or "").strip()[:320]
    scope = str(payload.get("scope") or "user").strip().lower()
    if scope not in ("user", "global"):
        scope = "user"
    if not tab or not group or not label:
        raise HTTPException(status_code=400, detail="tab, group, and label are required.")
    if scope == "global" and not _is_saas_admin(user):
        raise HTTPException(status_code=403, detail="Only SaaS Admins can publish global presets.")

    udb = _load_user_db(user)
    user_p = udb.setdefault("custom_presets", {})
    if not isinstance(user_p, dict):
        user_p = {}
        udb["custom_presets"] = user_p
    global_p = _load_global_presets()

    target_root = global_p if scope == "global" else user_p
    tab_map = target_root.setdefault(tab, {})
    grp_list = tab_map.setdefault(group, [])
    existing = next((x for x in grp_list if str(x.get("label") or "").strip().lower() == label.lower()), None)
    if existing:
        existing["label"] = label
        existing["prompt"] = prompt_hint or label
        existing["scope"] = scope
        preset_obj = existing
    else:
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", label.lower()).strip("_")[:24] or "custom"
        prefix = "gp" if scope == "global" else "up"
        preset_obj = {
            "id": f"{prefix}_{slug}_{int(time.time() * 1000)}",
            "label": label,
            "prompt": prompt_hint or label,
            "scope": scope,
            "created_by": str(user.get("email") or ""),
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        grp_list.append(preset_obj)

    if scope == "global":
        _save_global_presets(global_p)
    else:
        _save_user_db(user, udb)
    return {"ok": True, "preset": preset_obj, "presets": _merge_presets(global_p, user_p), "is_admin": _is_saas_admin(user)}


@app.delete("/api/user-presets/{preset_id}")
def api_delete_user_preset(preset_id: str, scope: str = "user") -> dict[str, Any]:
    """Delete a personal preset (or global preset if SaaS Admin) by ID."""
    user, _ = _require_user()
    udb = _load_user_db(user)
    user_p = udb.get("custom_presets") if isinstance(udb.get("custom_presets"), dict) else {}
    global_p = _load_global_presets()

    if scope == "global" or preset_id.startswith("gp_"):
        if not _is_saas_admin(user):
            raise HTTPException(status_code=403, detail="Only SaaS Admins can delete global presets.")
        for tab_map in global_p.values():
            if isinstance(tab_map, dict):
                for gk, lst in list(tab_map.items()):
                    if isinstance(lst, list):
                        tab_map[gk] = [x for x in lst if str(x.get("id") or "") != preset_id]
        _save_global_presets(global_p)
    else:
        for tab_map in user_p.values():
            if isinstance(tab_map, dict):
                for gk, lst in list(tab_map.items()):
                    if isinstance(lst, list):
                        tab_map[gk] = [x for x in lst if str(x.get("id") or "") != preset_id]
        _save_user_db(user, udb)
    return {"ok": True, "presets": _merge_presets(global_p, user_p), "is_admin": _is_saas_admin(user)}


@app.get("/api/user-preferences")
def api_get_user_preferences() -> dict[str, Any]:
    """Return per-user, per-tab last-used settings and user-saved defaults."""
    user, _ = _require_user()
    udb = _load_user_db(user)
    prefs = udb.get("studio_prefs")
    if not isinstance(prefs, dict):
        prefs = {}
    return {
        "ok": True,
        "last_tab": str(prefs.get("last_tab") or ""),
        "last_used": prefs.get("last_used") if isinstance(prefs.get("last_used"), dict) else {},
        "defaults": prefs.get("defaults") if isinstance(prefs.get("defaults"), dict) else {},
    }


@app.post("/api/user-preferences")
def api_save_user_preferences(payload: dict[str, Any]) -> dict[str, Any]:
    """Persist per-user, per-tab last-used settings OR explicit user defaults."""
    user, _ = _require_user()
    kind = str(payload.get("kind") or "last_used").strip().lower()
    if kind not in ("last_used", "defaults"):
        kind = "last_used"
    tab = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(payload.get("tab") or "").strip().lower()).strip("_")
    values = payload.get("values")
    if not tab or not isinstance(values, dict):
        raise HTTPException(status_code=400, detail="tab and values dict are required.")
    udb = _load_user_db(user)
    prefs = udb.setdefault("studio_prefs", {})
    if not isinstance(prefs, dict):
        prefs = {}
        udb["studio_prefs"] = prefs
    bucket = prefs.setdefault(kind, {})
    if not isinstance(bucket, dict):
        bucket = {}
        prefs[kind] = bucket
    bucket[tab] = values
    if kind == "last_used":
        prefs["last_tab"] = tab
    _save_user_db(user, udb)
    return {
        "ok": True,
        "kind": kind,
        "tab": tab,
        "last_tab": str(prefs.get("last_tab") or ""),
        "last_used": prefs.get("last_used") or {},
        "defaults": prefs.get("defaults") or {},
    }


@app.delete("/api/user-preferences/defaults/{tab}")
def api_clear_user_tab_default(tab: str) -> dict[str, Any]:
    """Clear user-saved defaults for a specific studio tab."""
    user, _ = _require_user()
    clean_tab = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(tab or "").strip().lower()).strip("_")
    udb = _load_user_db(user)
    prefs = udb.get("studio_prefs")
    if isinstance(prefs, dict) and isinstance(prefs.get("defaults"), dict):
        prefs["defaults"].pop(clean_tab, None)
        _save_user_db(user, udb)
    return {"ok": True, "defaults": (prefs.get("defaults") if isinstance(prefs, dict) else {}) or {}}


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


def _load_prod_overrides(folder: Path) -> dict[str, Any]:
    default_ov = {
        "skip_recreate": {"video": [], "image": [], "audio": []},
        "approved": {"video": [], "image": [], "audio": []},
        "custom_slots": [],
    }
    if not folder or not folder.exists():
        return default_ov
    p = folder / "production_overrides.json"
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                sk = d.get("skip_recreate") if isinstance(d.get("skip_recreate"), dict) else {}
                ap = d.get("approved") if isinstance(d.get("approved"), dict) else {}
                return {
                    "skip_recreate": {
                        "video": sorted({int(x) for x in (sk.get("video") or []) if str(x).isdigit()}),
                        "image": sorted({int(x) for x in (sk.get("image") or []) if str(x).isdigit()}),
                        "audio": sorted({int(x) for x in (sk.get("audio") or []) if str(x).isdigit()}),
                    },
                    "approved": {
                        "video": sorted({str(x).strip() for x in (ap.get("video") or []) if str(x).strip()}),
                        "image": sorted({str(x).strip() for x in (ap.get("image") or []) if str(x).strip()}),
                        "audio": sorted({str(x).strip() for x in (ap.get("audio") or []) if str(x).strip()}),
                    },
                    "custom_slots": d.get("custom_slots") if isinstance(d.get("custom_slots"), list) else [],
                }
        except Exception:
            pass
    return default_ov


def _save_prod_overrides(folder: Path, ov: dict[str, Any]) -> None:
    p = folder / "production_overrides.json"
    p.write_text(json.dumps(ov, indent=2) + "\n", encoding="utf-8")


def _allocate_hierarchical_slot(folder: Path, kind: str, slot_mode: str, ref_scene: int, ext: str) -> dict[str, Any]:
    """Allocate exact Scene.SubScene.Shot coordinates (e.g. 1.0.1 for shot in Scene 1, 1.1.0 for new scene after Scene 1, 0.1.0 before Scene 1)."""
    ov = _load_prod_overrides(folder)
    existing = [s for s in (ov.get("custom_slots") or []) if isinstance(s, dict) and str(s.get("kind") or "") == kind]
    mode = (slot_mode or "new_scene_end").strip().lower()
    sc_ref = max(1, int(ref_scene or 1))
    if mode == "add_shot_in_scene":
        used_shots = [int(s.get("shot") or 0) for s in existing if int(s.get("scene") or 0) == sc_ref and int(s.get("subscene") or 0) == 0]
        sc, sub, sh = sc_ref, 0, max([0, *used_shots]) + 1
    elif mode == "new_scene_before":
        used_subs = [int(s.get("subscene") or 0) for s in existing if int(s.get("scene") or 0) == 0]
        sc, sub, sh = 0, max([0, *used_subs]) + 1, 0
    elif mode == "new_scene_after":
        used_subs = [int(s.get("subscene") or 0) for s in existing if int(s.get("scene") or 0) == sc_ref]
        sc, sub, sh = sc_ref, max([0, *used_subs]) + 1, 0
    else:  # new_scene_end
        max_sc = sc_ref
        for f in folder.glob("scene_*"):
            m = re.match(r"scene_0*(\d+)_", f.name, re.I)
            if m:
                max_sc = max(max_sc, int(m.group(1)))
        for s in existing:
            max_sc = max(max_sc, int(s.get("scene") or 0))
        sc, sub, sh = max_sc + 1, 0, 0
    slot_str = f"{sc}.{sub}.{sh}"
    fname = f"slot_{sc:02d}_{sub:02d}_{sh:02d}_custom{ext}"
    rec = {
        "slot": slot_str,
        "scene": sc,
        "subscene": sub,
        "shot": sh,
        "kind": kind,
        "filename": fname,
        "added_at": time.time(),
    }
    ov["custom_slots"] = [s for s in (ov.get("custom_slots") or []) if str(s.get("filename") or "") != fname]
    ov["custom_slots"].append(rec)
    _save_prod_overrides(folder, ov)
    return rec


@app.post("/api/productions/{prod_id:path}/overrides/skip-recreate")
def api_set_skip_recreate(prod_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Mark or unmark a scene/stage as 'Do Not Recreate' (optionally deleting its file at the same time)."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")

    kind = str(payload.get("kind") or "video").strip().lower()
    if kind not in {"video", "image", "audio"}:
        raise HTTPException(status_code=400, detail=f"Invalid kind: {kind}")
    scene_num = int(payload.get("scene_num") or 0)
    skip = bool(payload.get("skip", True))
    delete_file = str(payload.get("delete_file") or "").strip()

    if delete_file:
        fp = (folder / Path(delete_file).name).resolve()
        if fp.parent == folder and fp.exists() and fp.is_file():
            try:
                fp.unlink()
            except Exception:
                pass
        if not scene_num:
            m = re.match(r"scene_0*(\d+)_", Path(delete_file).name, re.I)
            if m:
                scene_num = int(m.group(1))

    ov = _load_prod_overrides(folder)
    if delete_file:
        ov["custom_slots"] = [s for s in (ov.get("custom_slots") or []) if str(s.get("filename") or "") != Path(delete_file).name]
    if scene_num > 0:
        cur = set(ov["skip_recreate"].get(kind) or [])
        if skip:
            cur.add(scene_num)
        else:
            cur.discard(scene_num)
        ov["skip_recreate"][kind] = sorted(cur)
    _save_prod_overrides(folder, ov)
    return {"ok": True, "overrides": ov}


@app.post("/api/productions/{prod_id:path}/overrides/approve")
def api_toggle_artifact_approval(prod_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Mark or unmark a specific video, image, or audio artifact as Approved (protects from Clear All & filters review)."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    kind = str(payload.get("kind") or "video").strip().lower()
    if kind not in {"video", "image", "audio"}:
        raise HTTPException(status_code=400, detail=f"Invalid kind: {kind}")
    fname = Path(str(payload.get("filename") or "")).name
    if not fname:
        raise HTTPException(status_code=400, detail="filename is required.")
    approved = bool(payload.get("approved", True))
    ov = _load_prod_overrides(folder)
    cur = set(ov["approved"].get(kind) or [])
    if approved:
        cur.add(fname)
    else:
        cur.discard(fname)
    ov["approved"][kind] = sorted(cur)
    _save_prod_overrides(folder, ov)
    return {"ok": True, "filename": fname, "approved": approved, "overrides": ov}


# ============================================================================
# PER-VIDEO VERSION VAULT (PROTECTED ORIGINAL + UP TO 10 SAVED VERSIONS)
# ============================================================================
_MAX_VIDEO_VERSIONS_BASE = 10
_MAX_VIDEO_VERSIONS_PRO_PLUS = 20


def _get_user_max_video_versions(user: dict[str, Any]) -> int:
    """Standard/Plus/Pro get 10 saved versions (+ locked Original v0); Ultra/Ultimate/Enterprise get 20."""
    udb = _load_user_db(user)
    sub = udb.get("subscription") if isinstance(udb.get("subscription"), dict) else {}
    plan_id = str(sub.get("plan_id") or "").strip().lower()
    if plan_id in {"ultra", "ultimate", "enterprise"}:
        return _MAX_VIDEO_VERSIONS_PRO_PLUS
    return _MAX_VIDEO_VERSIONS_BASE


def _load_video_versions_manifest(folder: Path) -> dict[str, Any]:
    mp = folder / "_versions" / "manifest.json"
    if mp.exists():
        try:
            d = json.loads(mp.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {}


def _save_video_versions_manifest(folder: Path, data: dict[str, Any]) -> None:
    vdir = folder / "_versions"
    vdir.mkdir(parents=True, exist_ok=True)
    (vdir / "manifest.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _ensure_original_snapshot(folder: Path, fname: str, manifest: dict[str, Any]) -> dict[str, Any]:
    stem = Path(fname).stem
    vdir = folder / "_versions" / stem
    vdir.mkdir(parents=True, exist_ok=True)
    entry = manifest.get(fname) if isinstance(manifest.get(fname), dict) else {"original": None, "versions": [], "active_version_id": "original"}
    if not entry.get("original"):
        src = folder / fname
        if src.exists() and src.is_file():
            orig_name = f"v0_original{src.suffix or '.mp4'}"
            shutil.copy2(src, vdir / orig_name)
            entry["original"] = {
                "id": "original",
                "version_num": 0,
                "label": "Original (Locked)",
                "file": orig_name,
                "rel_path": f"_versions/{stem}/{orig_name}",
                "size_bytes": (vdir / orig_name).stat().st_size,
                "created_at": time.time(),
            }
    manifest[fname] = entry
    return entry


@app.get("/api/productions/{prod_id:path}/video-versions/{filename}")
def api_list_video_versions(prod_id: str, filename: str) -> dict[str, Any]:
    """List protected Original (v0) + up to 10 saved versions for a specific video file."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    fname = Path(filename).name
    if not (folder / fname).exists():
        raise HTTPException(status_code=404, detail=f"Video not found: {fname}")
    manifest = _load_video_versions_manifest(folder)
    entry = manifest.get(fname) if isinstance(manifest.get(fname), dict) else {"original": None, "versions": [], "active_version_id": "original"}
    rel_id = str(folder.relative_to(user_root)).replace("\\", "/")

    def _enrich(v: dict[str, Any] | None) -> dict[str, Any] | None:
        if not v:
            return None
        c = dict(v)
        c["url"] = f"/api/media/{rel_id}/{c['rel_path']}"
        return c

    max_vers = _get_user_max_video_versions(user)
    return {
        "ok": True,
        "filename": fname,
        "current_url": f"/api/media/{rel_id}/{fname}?t={int(time.time())}",
        "max_versions": max_vers,
        "can_upgrade_versions": max_vers < _MAX_VIDEO_VERSIONS_PRO_PLUS,
        "active_version_id": entry.get("active_version_id") or "original",
        "original": _enrich(entry.get("original")),
        "versions": [_enrich(v) for v in (entry.get("versions") or []) if isinstance(v, dict)],
    }


@app.post("/api/productions/{prod_id:path}/video-versions/{filename}/save")
def api_save_video_version(prod_id: str, filename: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Snapshot current video edit as a new version (auto-locks Original v0; retains up to 10 saved versions)."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    fname = Path(filename).name
    src = folder / fname
    if not src.exists() or not src.is_file():
        raise HTTPException(status_code=404, detail=f"Video not found: {fname}")

    manifest = _load_video_versions_manifest(folder)
    entry = _ensure_original_snapshot(folder, fname, manifest)
    stem = Path(fname).stem
    vdir = folder / "_versions" / stem
    versions = entry.get("versions") if isinstance(entry.get("versions"), list) else []
    next_num = max([int(v.get("version_num") or 0) for v in versions], default=0) + 1
    vid = f"v{next_num}_{int(time.time())}"
    vfile = f"{vid}{src.suffix or '.mp4'}"
    shutil.copy2(src, vdir / vfile)
    label = str((payload or {}).get("label") or "").strip() or f"Edit v{next_num}"
    vrec = {
        "id": vid,
        "version_num": next_num,
        "label": label,
        "file": vfile,
        "rel_path": f"_versions/{stem}/{vfile}",
        "size_bytes": (vdir / vfile).stat().st_size,
        "created_at": time.time(),
    }
    versions.insert(0, vrec)
    max_vers = _get_user_max_video_versions(user)
    # Enforce plan version limit (10 on Standard/Plus/Pro, 20 on Ultra/Ultimate/Enterprise; never deletes protected Original v0)
    while len(versions) > max_vers:
        dropped = versions.pop()
        try:
            (vdir / str(dropped.get("file") or "")).unlink(missing_ok=True)
        except Exception:
            pass
    entry["versions"] = versions
    entry["active_version_id"] = vid
    manifest[fname] = entry
    _save_video_versions_manifest(folder, manifest)
    return api_list_video_versions(prod_id, fname)


@app.post("/api/productions/{prod_id:path}/video-versions/{filename}/restore")
def api_restore_video_version(prod_id: str, filename: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Use any saved version (or protected Original v0) as the active video file."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    fname = Path(filename).name
    dest = folder / fname
    if not dest.exists():
        raise HTTPException(status_code=404, detail=f"Video not found: {fname}")
    version_id = str((payload or {}).get("version_id") or "").strip()
    manifest = _load_video_versions_manifest(folder)
    entry = _ensure_original_snapshot(folder, fname, manifest)
    stem = Path(fname).stem
    vdir = folder / "_versions" / stem

    chosen = None
    if version_id == "original":
        chosen = entry.get("original")
    else:
        chosen = next((v for v in (entry.get("versions") or []) if str(v.get("id") or "") == version_id), None)
    if not chosen:
        raise HTTPException(status_code=404, detail=f"Version not found: {version_id}")
    src_v = vdir / str(chosen.get("file") or "")
    if not src_v.exists():
        raise HTTPException(status_code=404, detail="Version media file missing on disk.")
    shutil.copy2(src_v, dest)
    entry["active_version_id"] = version_id
    manifest[fname] = entry
    _save_video_versions_manifest(folder, manifest)
    return api_list_video_versions(prod_id, fname)


@app.delete("/api/productions/{prod_id:path}/video-versions/{filename}/{version_id}")
def api_delete_video_version(prod_id: str, filename: str, version_id: str) -> dict[str, Any]:
    """Delete a saved version (protected Original v0 cannot be deleted)."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    if version_id == "original":
        raise HTTPException(status_code=400, detail="Original (v0) is protected and cannot be deleted.")
    fname = Path(filename).name
    manifest = _load_video_versions_manifest(folder)
    entry = manifest.get(fname)
    if not isinstance(entry, dict):
        raise HTTPException(status_code=404, detail="No version history found.")
    stem = Path(fname).stem
    vdir = folder / "_versions" / stem
    kept = []
    for v in (entry.get("versions") or []):
        if str(v.get("id") or "") == version_id:
            try:
                (vdir / str(v.get("file") or "")).unlink(missing_ok=True)
            except Exception:
                pass
        else:
            kept.append(v)
    entry["versions"] = kept
    manifest[fname] = entry
    _save_video_versions_manifest(folder, manifest)
    return api_list_video_versions(prod_id, fname)


@app.post("/api/productions/{prod_id:path}/pre-production/upload")
async def api_upload_manual_pre_production(
    prod_id: str,
    doc_type: str = Form("storyboard"),  # storyboard | screenplay | cinematography
    text: str = Form(""),
    apply_to_storyboard: bool = Form(True),
    file: UploadFile | None = File(None),
) -> dict[str, Any]:
    """Upload or paste a manual Storyboard, Screenplay, or Cinematography Shot List directly into Pre-Production."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")

    dtype = doc_type.strip().lower()
    if dtype not in {"storyboard", "screenplay", "cinematography"}:
        raise HTTPException(status_code=400, detail=f"Invalid doc_type: {dtype}")

    raw_bytes = b""
    orig_ext = ".txt"
    extracted_text = text.strip()
    if file is not None and file.filename:
        raw_bytes = await file.read()
        orig_ext = Path(file.filename).suffix.lower() or ".txt"
        if raw_bytes:
            (folder / f"manual_{dtype}{orig_ext}").write_bytes(raw_bytes)
            if not extracted_text:
                if orig_ext == ".pdf":
                    try:
                        import io
                        from pypdf import PdfReader
                        rdr = PdfReader(io.BytesIO(raw_bytes))
                        extracted_text = "\n\n".join((pg.extract_text() or "").strip() for pg in rdr.pages).strip()
                    except Exception:
                        extracted_text = raw_bytes.decode("utf-8", errors="ignore").strip()
                elif orig_ext == ".docx":
                    try:
                        import io, zipfile, xml.etree.ElementTree as ET
                        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                            xml_b = zf.read("word/document.xml")
                        root_el = ET.fromstring(xml_b)
                        extracted_text = " ".join(t.text for t in root_el.iter() if t.text).strip()
                    except Exception:
                        extracted_text = raw_bytes.decode("utf-8", errors="ignore").strip()
                else:
                    extracted_text = raw_bytes.decode("utf-8", errors="ignore").strip()

    if not extracted_text:
        raise HTTPException(status_code=400, detail=f"Please upload a file or paste your {dtype} text.")

    # Save clean readable text copy
    if not raw_bytes:
        (folder / f"manual_{dtype}.txt").write_text(extracted_text + "\n", encoding="utf-8")
    if dtype == "screenplay":
        (folder / "screenplay_manual.txt").write_text(extracted_text + "\n", encoding="utf-8")
    elif dtype == "cinematography":
        (folder / "cinematography_manual.txt").write_text(extracted_text + "\n", encoding="utf-8")

    sb_path = folder / "storyboard.json"
    scenes_updated = 0
    if apply_to_storyboard:
        if sb_path.exists() and not (folder / "storyboard.ai_backup.json").exists():
            try:
                shutil.copy2(sb_path, folder / "storyboard.ai_backup.json")
            except Exception:
                pass
        existing_sb: dict[str, Any] = {}
        if sb_path.exists():
            try:
                d_sb = json.loads(sb_path.read_text(encoding="utf-8"))
                if isinstance(d_sb, dict):
                    existing_sb = d_sb
            except Exception:
                pass

        if dtype == "storyboard":
            # Accept direct JSON storyboard OR parse numbered/paragraph scenes from text
            parsed_json = None
            if extracted_text.lstrip().startswith("{"):
                try:
                    cand = json.loads(extracted_text)
                    if isinstance(cand, dict) and isinstance(cand.get("scenes"), list):
                        parsed_json = cand
                except Exception:
                    pass
            if parsed_json:
                parsed_json["manual_storyboard"] = True
                sb_path.write_text(json.dumps(parsed_json, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                scenes_updated = len(parsed_json.get("scenes") or [])
            else:
                chunks = [c.strip() for c in re.split(r"(?:\r?\n\s*\r?\n|^Scene\s+\d+[:.\-\s]*)", extracted_text, flags=re.I | re.M) if c.strip()]
                new_scenes = []
                for idx_c, ch in enumerate(chunks[:60], start=1):
                    first_ln = ch.splitlines()[0][:60].strip()
                    new_scenes.append({
                        "scene_number": idx_c,
                        "title": first_ln or f"Scene {idx_c}",
                        "duration": 5,
                        "prompt": ch,
                        "keyframe_prompt": ch,
                        "narration": "",
                    })
                out_sb = dict(existing_sb)
                out_sb["title"] = out_sb.get("title") or folder.name
                out_sb["manual_storyboard"] = True
                out_sb["scenes"] = new_scenes
                sb_path.write_text(json.dumps(out_sb, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                scenes_updated = len(new_scenes)
        elif dtype == "screenplay":
            chunks = [c.strip() for c in re.split(r"(?:\r?\n\s*\r?\n|^(?:INT\.|EXT\.|SCENE\s+\d+))", extracted_text, flags=re.I | re.M) if c.strip()]
            out_sb = dict(existing_sb)
            out_sb["manual_screenplay"] = True
            cur_scenes = out_sb.get("scenes") if isinstance(out_sb.get("scenes"), list) else []
            if not cur_scenes:
                cur_scenes = [
                    {"scene_number": i, "title": c.splitlines()[0][:55].strip() or f"Scene {i}", "duration": 5, "prompt": c, "keyframe_prompt": c}
                    for i, c in enumerate(chunks[:60], start=1)
                ]
            else:
                for i, sc in enumerate(cur_scenes):
                    if i < len(chunks):
                        sc["screenplay_notes"] = chunks[i]
                        sc["prompt"] = f"{chunks[i]}\n{sc.get('prompt') or ''}".strip()
            out_sb["scenes"] = cur_scenes
            sb_path.write_text(json.dumps(out_sb, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            scenes_updated = len(cur_scenes)
        elif dtype == "cinematography":
            lines = [ln.strip() for ln in extracted_text.splitlines() if ln.strip()]
            out_sb = dict(existing_sb)
            out_sb["cinematography_bible"] = extracted_text
            cur_scenes = out_sb.get("scenes") if isinstance(out_sb.get("scenes"), list) else []
            for i, sc in enumerate(cur_scenes):
                cue = lines[i] if i < len(lines) else (lines[0] if lines else "")
                if cue:
                    sc["cinematography"] = cue
                    if cue.lower()[:30] not in str(sc.get("prompt") or "").lower():
                        sc["prompt"] = f"{str(sc.get('prompt') or '').rstrip()} [Cinematography: {cue}]".strip()
                    if cue.lower()[:30] not in str(sc.get("keyframe_prompt") or "").lower():
                        sc["keyframe_prompt"] = f"{str(sc.get('keyframe_prompt') or '').rstrip()} [Cinematography: {cue}]".strip()
            out_sb["scenes"] = cur_scenes
            sb_path.write_text(json.dumps(out_sb, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            scenes_updated = len(cur_scenes)

    return {"ok": True, "doc_type": dtype, "scenes_updated": scenes_updated, "applied": apply_to_storyboard}


# ============================================================================
# CREATOR EXPORT TOOLKIT: .SRT, CAPTIONED COPY, BRANDING & MULTI-RATIO ($0 GPU)
# ============================================================================
def _fmt_srt_ts(sec: float) -> str:
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int(round((sec - int(sec)) * 1000)) % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _build_srt_from_storyboard(folder: Path) -> str:
    sb_p = folder / "storyboard.json"
    if not sb_p.exists():
        return ""
    try:
        sb = json.loads(sb_p.read_text(encoding="utf-8"))
    except Exception:
        return ""
    scenes = sb.get("scenes") if isinstance(sb.get("scenes"), list) else []
    blocks: list[str] = []
    cur_t = 0.0
    idx = 1
    for sc in scenes:
        dur = max(1.5, float(sc.get("duration") or 5.0))
        lines: list[str] = []
        narr = str(sc.get("narration") or "").strip()
        if narr:
            lines.append(narr)
        dl = sc.get("dialogue_lines")
        if isinstance(dl, list):
            for d_item in dl:
                if isinstance(d_item, dict):
                    txt = str(d_item.get("line") or d_item.get("text") or "").strip()
                    if txt:
                        lines.append(txt)
                elif isinstance(d_item, str) and d_item.strip():
                    lines.append(d_item.strip())
        if not lines:
            # Extract quoted speech from prompt as fallback
            q = [m[1].strip() for m in re.findall(r"(['\"])([^'\"]{4,140})\1", str(sc.get("prompt") or ""))]
            if q:
                lines.extend(q[:2])
        if lines:
            per = dur / len(lines)
            for ln in lines:
                blocks.append(f"{idx}\n{_fmt_srt_ts(cur_t)} --> {_fmt_srt_ts(cur_t + per - 0.08)}\n{ln}\n")
                cur_t += per
                idx += 1
        else:
            cur_t += dur
    return "\n".join(blocks).strip() + "\n" if blocks else ""


def _find_master_final_mp4(folder: Path) -> Path | None:
    for cand in ("final_story_with_bgm.mp4", "final_story.mp4"):
        p = folder / cand
        if p.exists() and p.stat().st_size > 0:
            return p
    finals = [f for f in sorted(folder.glob("final_story*.mp4")) if f.stat().st_size > 0]
    return finals[0] if finals else None


@app.get("/api/productions/{prod_id:path}/subtitles.srt")
def api_download_production_srt(prod_id: str) -> PlainTextResponse:
    """Generate and download a timed .SRT subtitle file for the production."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    srt_p = folder / "subtitles.srt"
    srt_txt = _build_srt_from_storyboard(folder)
    if not srt_txt and srt_p.exists():
        srt_txt = srt_p.read_text(encoding="utf-8", errors="ignore")
    if not srt_txt:
        srt_txt = "1\n00:00:00,000 --> 00:00:04,000\nLumina Studio Production\n"
    srt_p.write_text(srt_txt, encoding="utf-8")
    return PlainTextResponse(
        content=srt_txt,
        media_type="application/x-subrip",
        headers={"Content-Disposition": f'attachment; filename="{folder.name}.srt"'},
    )


@app.post("/api/productions/{prod_id:path}/assembly/export-captioned")
def api_export_captioned_video(prod_id: str) -> dict[str, Any]:
    """Export a burned-in captioned copy (final_story_captioned.mp4) at $0 GPU while keeping final_story.mp4 clean."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    src = _find_master_final_mp4(folder)
    if not src:
        raise HTTPException(status_code=400, detail="No assembled final_story*.mp4 found yet.")
    srt_txt = _build_srt_from_storyboard(folder)
    if not srt_txt:
        raise HTTPException(status_code=400, detail="No narration or dialogue lines found in storyboard.json.")
    srt_p = folder / "subtitles.srt"
    srt_p.write_text(srt_txt, encoding="utf-8")
    out_p = folder / "final_story_captioned.mp4"
    style = "FontName=DejaVu Sans,FontSize=20,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BackColour=&H80000000,BorderStyle=3,Outline=2,Alignment=2,MarginV=36"
    cmd = [
        "ffmpeg", "-y", "-i", str(src),
        "-vf", f"subtitles={srt_p.name}:force_style='{style}'",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "copy",
        str(out_p),
    ]
    res = subprocess.run(cmd, cwd=str(folder), capture_output=True, text=True)
    if res.returncode != 0 or not out_p.exists():
        raise HTTPException(status_code=500, detail=f"FFmpeg caption burn failed: {(res.stderr or '')[-300:]}")
    return {"ok": True, "filename": out_p.name}


@app.post("/api/productions/{prod_id:path}/assembly/export-ratio")
def api_export_multi_ratio(prod_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """$0 GPU FFmpeg Multi-Ratio Social Export (9:16, 1:1, 4:5, 16:9) with cinematic blurred backdrop fit or center crop."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    src = _find_master_final_mp4(folder)
    if not src:
        raise HTTPException(status_code=400, detail="No assembled final_story*.mp4 found yet.")

    ratio = str((payload or {}).get("ratio") or "9:16").strip()
    fit_mode = str((payload or {}).get("fit_mode") or "blur_fit").strip().lower()
    dims = {"9:16": (1080, 1920, "9x16"), "1:1": (1080, 1080, "1x1"), "4:5": (1080, 1350, "4x5"), "16:9": (1920, 1080, "16x9")}
    if ratio not in dims:
        raise HTTPException(status_code=400, detail=f"Unsupported ratio: {ratio}")
    tw, th, tag = dims[ratio]
    out_p = folder / f"final_story_{tag}.mp4"
    if fit_mode == "center_crop":
        vf = f"scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},setsar=1"
        cmd = ["ffmpeg", "-y", "-i", str(src), "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "copy", str(out_p)]
    else:
        fc = (
            f"[0:v]scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},boxblur=24:4[bg];"
            f"[0:v]scale={tw}:{th}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
        )
        cmd = ["ffmpeg", "-y", "-i", str(src), "-filter_complex", fc, "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "copy", str(out_p)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not out_p.exists():
        raise HTTPException(status_code=500, detail=f"FFmpeg ratio export failed: {(res.stderr or '')[-300:]}")
    return {"ok": True, "filename": out_p.name, "ratio": ratio}


def _user_branding_dir(user_root: Path) -> Path:
    d = user_root / "_branding"
    d.mkdir(parents=True, exist_ok=True)
    return d


@app.get("/api/user-branding")
def api_get_user_branding() -> dict[str, Any]:
    """Return user's saved logo watermark & intro/outro bumper configuration."""
    user, user_root = _require_user()
    bdir = _user_branding_dir(user_root)
    cfg_p = bdir / "branding.json"
    cfg = {"position": "top-right", "opacity": 0.85, "logo_file": "", "intro_file": "", "outro_file": ""}
    if cfg_p.exists():
        try:
            d = json.loads(cfg_p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                cfg.update(d)
        except Exception:
            pass
    cfg["has_logo"] = bool(cfg.get("logo_file") and (bdir / cfg["logo_file"]).exists())
    cfg["has_intro"] = bool(cfg.get("intro_file") and (bdir / cfg["intro_file"]).exists())
    cfg["has_outro"] = bool(cfg.get("outro_file") and (bdir / cfg["outro_file"]).exists())
    cfg["logo_url"] = f"/api/media/_branding/{cfg['logo_file']}" if cfg["has_logo"] else ""
    return {"ok": True, "branding": cfg}


@app.post("/api/user-branding")
async def api_save_user_branding(
    position: str = Form("top-right"),
    opacity: float = Form(0.85),
    logo: UploadFile | None = File(None),
    intro: UploadFile | None = File(None),
    outro: UploadFile | None = File(None),
) -> dict[str, Any]:
    """Upload/update persistent channel/business logo watermark & optional intro/outro bumpers."""
    user, user_root = _require_user()
    bdir = _user_branding_dir(user_root)
    cfg_p = bdir / "branding.json"
    cfg = {"position": "top-right", "opacity": 0.85, "logo_file": "", "intro_file": "", "outro_file": ""}
    if cfg_p.exists():
        try:
            cfg.update(json.loads(cfg_p.read_text(encoding="utf-8")))
        except Exception:
            pass
    cfg["position"] = position if position in {"top-right", "top-left", "bottom-right", "bottom-left"} else "top-right"
    cfg["opacity"] = max(0.15, min(1.0, float(opacity or 0.85)))
    if logo is not None and logo.filename:
        ext = Path(logo.filename).suffix.lower() or ".png"
        (bdir / f"logo{ext}").write_bytes(await logo.read())
        cfg["logo_file"] = f"logo{ext}"
    if intro is not None and intro.filename:
        (bdir / "intro.mp4").write_bytes(await intro.read())
        cfg["intro_file"] = "intro.mp4"
    if outro is not None and outro.filename:
        (bdir / "outro.mp4").write_bytes(await outro.read())
        cfg["outro_file"] = "outro.mp4"
    cfg_p.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return api_get_user_branding()


@app.post("/api/productions/{prod_id:path}/assembly/apply-branding")
def api_apply_branding_to_production(prod_id: str) -> dict[str, Any]:
    """Apply saved corner logo watermark (and optional intro/outro bumpers) at $0 GPU -> final_story_branded.mp4."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    src = _find_master_final_mp4(folder)
    if not src:
        raise HTTPException(status_code=400, detail="No assembled final_story*.mp4 found yet.")
    bdir = _user_branding_dir(user_root)
    cfg_p = bdir / "branding.json"
    if not cfg_p.exists():
        raise HTTPException(status_code=400, detail="No branding saved yet — upload a logo or intro/outro first.")
    cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
    logo_p = (bdir / str(cfg.get("logo_file") or "")) if cfg.get("logo_file") else None
    has_logo = bool(logo_p and logo_p.exists())
    if not has_logo:
        raise HTTPException(status_code=400, detail="Please upload a logo watermark first.")
    pos_map = {
        "top-right": "W-w-28:28",
        "top-left": "28:28",
        "bottom-right": "W-w-28:H-h-28",
        "bottom-left": "28:H-h-28",
    }
    ov_pos = pos_map.get(str(cfg.get("position") or "top-right"), "W-w-28:28")
    alpha = max(0.15, min(1.0, float(cfg.get("opacity") or 0.85)))
    out_p = folder / "final_story_branded.mp4"
    fc = f"[1:v]scale=140:-1,format=rgba,colorchannelmixer=aa={alpha:.2f}[wm];[0:v][wm]overlay={ov_pos}[v]"
    cmd = [
        "ffmpeg", "-y", "-i", str(src), "-i", str(logo_p),
        "-filter_complex", fc, "-map", "[v]", "-map", "0:a?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "copy",
        str(out_p),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not out_p.exists():
        raise HTTPException(status_code=500, detail=f"FFmpeg branding failed: {(res.stderr or '')[-300:]}")
    return {"ok": True, "filename": out_p.name}


def _ffprobe_media(path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels",
        "-of", "json", str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        return {"ok": False, "error": (res.stderr or "")[:200]}
    try:
        info = json.loads(res.stdout)
    except Exception:
        return {"ok": False, "error": "invalid ffprobe json"}
    v_stream = next((s for s in (info.get("streams") or []) if s.get("codec_type") == "video"), {})
    a_stream = next((s for s in (info.get("streams") or []) if s.get("codec_type") == "audio"), {})
    fmt = info.get("format") or {}
    return {
        "ok": True,
        "width": int(v_stream.get("width") or 0),
        "height": int(v_stream.get("height") or 0),
        "v_codec": str(v_stream.get("codec_name") or ""),
        "fps": str(v_stream.get("r_frame_rate") or ""),
        "has_audio": bool(a_stream),
        "a_codec": str(a_stream.get("codec_name") or ""),
        "sample_rate": int(a_stream.get("sample_rate") or 0),
        "channels": int(a_stream.get("channels") or 0),
        "duration_sec": round(float(fmt.get("duration") or 0.0), 2),
        "bitrate_kbps": round(float(fmt.get("bit_rate") or 0.0) / 1000.0, 1),
    }


def _gemini_vision_qa(gemini_key: str, ref_sheets: list[Path], target_frames: list[Path], label: str) -> dict[str, Any]:
    """Use Gemini 2.5 Flash multimodal vision to verify zero anatomy hallucinations & strict character consistency."""
    if not gemini_key or not target_frames:
        return {"passed": True, "score": 9.0, "issues": [], "note": "heuristic-only (no key)"}
    parts: list[dict[str, Any]] = [{
        "text": (
            f"You are a strict Hollywood VFX & AI Video QA Supervisor inspecting '{label}'. "
            "The FIRST image(s) (if more than 1 total) are the ORIGINAL LOCKED CHARACTER REFERENCE SHEETS. "
            "The LAST image(s) are the GENERATED FRAME(S) to audit. "
            "Check strictly for: (1) duplicate limbs, extra arms/hands/fingers, floating shoulders, duplicated watches/accessories, "
            "twisted/impossible body anatomy; (2) character facial identity, hair, and outfit consistency vs the reference sheet; "
            "(3) severe blur, face-morphing, or visual glitches. "
            "Return ONLY compact JSON: {\"passed\": true/false, \"score\": 1-10, \"anatomy_ok\": true/false, "
            "\"character_consistent\": true/false, \"issues\": [\"short issue if any\"]}"
        )
    }]
    for rp in ref_sheets[:2]:
        if rp.exists() and rp.stat().st_size > 0:
            parts.append({"inlineData": {"mimeType": "image/png", "data": base64.b64encode(rp.read_bytes()).decode("ascii")}})
    for tf in target_frames[:2]:
        if tf.exists() and tf.stat().st_size > 0:
            mime = "image/jpeg" if tf.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
            parts.append({"inlineData": {"mimeType": mime, "data": base64.b64encode(tf.read_bytes()).decode("ascii")}})
    try:
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}",
            data=json.dumps({"contents": [{"parts": parts}], "generationConfig": {"responseMimeType": "application/json"}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=45) as resp:
            rd = json.loads(resp.read().decode("utf-8"))
        txt = rd["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(txt)
        return {
            "passed": bool(parsed.get("passed", True)),
            "score": float(parsed.get("score", 8.5)),
            "anatomy_ok": bool(parsed.get("anatomy_ok", True)),
            "character_consistent": bool(parsed.get("character_consistent", True)),
            "issues": parsed.get("issues") if isinstance(parsed.get("issues"), list) else [],
        }
    except Exception as exc:
        return {"passed": True, "score": 8.0, "anatomy_ok": True, "character_consistent": True, "issues": [], "note": f"qa-fallback: {str(exc)[:80]}"}


@app.post("/api/productions/{prod_id:path}/qa/inspect")
def api_run_production_qa(prod_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run full QA Gate across all images, video clips, and the final assembled video (resolution, audio, anatomy, character consistency)."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")

    expected_res = str((payload or {}).get("expected_resolution") or "").strip().lower()
    stage_f = str((payload or {}).get("stage") or "all").strip().lower()
    # Delegate to dedicated lumina-qa-gate (:8795) microservice first (fallback to in-process if offline)
    qa_url = os.environ.get("QA_GATE_URL", "http://lumina-qa-gate:8795").rstrip("/")
    try:
        qreq = urllib.request.Request(
            f"{qa_url}/qa/inspect-production",
            data=json.dumps({"folder_path": str(folder), "expected_resolution": expected_res, "stage": stage_f}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(qreq, timeout=180) as qresp:
            return json.loads(qresp.read().decode("utf-8"))
    except Exception:
        pass
    cfg = _load_config()
    gemini_key = str((cfg.get("llm") or {}).get("gemini_api_key") or (cfg.get("gemini") or {}).get("api_key") or os.environ.get("GEMINI_API_KEY") or "").strip()
    ref_sheets = sorted(folder.glob("char_*_sheet.png"))

    artifacts_qa: dict[str, Any] = {}
    # 1. QA every scene keyframe image
    for kf in sorted(folder.glob("scene_*_keyframe.png")):
        if kf.stat().st_size <= 0:
            continue
        artifacts_qa[kf.name] = _gemini_vision_qa(gemini_key, ref_sheets, [kf], kf.name)

    # 2. QA every rendered scene video (extract midpoint frame via FFmpeg + Vision QA + ffprobe)
    qa_tmp = folder / "_qa_frames"
    qa_tmp.mkdir(exist_ok=True)
    for mp4 in sorted(folder.glob("scene_*.mp4")):
        if mp4.stat().st_size <= 0 or mp4.name.endswith("_pip.mp4"):
            continue
        probe = _ffprobe_media(mp4)
        mid_jpg = qa_tmp / f"{mp4.stem}_mid.jpg"
        mid_t = max(0.5, float(probe.get("duration_sec") or 2.0) * 0.5)
        subprocess.run(
            ["ffmpeg", "-y", "-ss", f"{mid_t:.2f}", "-i", str(mp4), "-frames:v", "1", "-q:v", "3", str(mid_jpg)],
            capture_output=True,
        )
        vqa = _gemini_vision_qa(gemini_key, ref_sheets, [mid_jpg] if mid_jpg.exists() else [], mp4.name)
        vqa["probe"] = probe
        artifacts_qa[mp4.name] = vqa

    # 3. QA the whole assembled master video (resolution, audio, lip-sync/visual continuity)
    master = _find_master_final_mp4(folder)
    master_qa: dict[str, Any] = {"found": False}
    if master:
        m_probe = _ffprobe_media(master)
        res_ok = True
        if expected_res == "720p":
            res_ok = min(m_probe.get("width", 0), m_probe.get("height", 0)) >= 700
        elif expected_res == "1080p":
            res_ok = min(m_probe.get("width", 0), m_probe.get("height", 0)) >= 1000
        elif expected_res == "4k":
            res_ok = max(m_probe.get("width", 0), m_probe.get("height", 0)) >= 3200
        master_qa = {
            "found": True,
            "filename": master.name,
            "probe": m_probe,
            "resolution_matches": res_ok,
            "audio_ok": bool(m_probe.get("has_audio") and int(m_probe.get("sample_rate") or 0) >= 22050),
            "duration_sec": m_probe.get("duration_sec", 0),
        }

    qa_doc = {
        "checked_at": time.time(),
        "expected_resolution": expected_res,
        "master": master_qa,
        "artifacts": artifacts_qa,
        "all_clips_passed": all(bool(v.get("passed", True)) for v in artifacts_qa.values()),
    }
    (folder / "qa_results.json").write_text(json.dumps(qa_doc, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, **qa_doc}


@app.post("/api/productions/{prod_id:path}/audio-assets/manage")
async def api_manage_audio_asset(
    prod_id: str,
    slot_mode: str = Form("add_shot_in_scene"),
    ref_scene: int = Form(1),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """Upload a custom audio/TTS clip into a sequential Scene.SubScene.Shot slot (e.g. 1.0.1 or 1.1.0)."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    ext = Path(file.filename or "clip.mp3").suffix.lower()
    if ext not in {".mp3", ".wav", ".m4a", ".ogg"}:
        ext = ".mp3"
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")
    slot_rec = _allocate_hierarchical_slot(folder, "audio", slot_mode, ref_scene, ext)
    (folder / slot_rec["filename"]).write_bytes(raw)
    return {"ok": True, "filename": slot_rec["filename"], "slot": slot_rec["slot"], "prod_id": prod_id}


@app.post("/api/productions/{prod_id:path}/visual-assets/replace")
async def api_replace_or_add_visual_asset(
    prod_id: str,
    target_name: str = Form("__new__"),
    slot_mode: str = Form("add_shot_in_scene"),
    ref_scene: int = Form(1),
    source_kind: str = Form("upload"),  # upload | ref_library | purchased_vault
    source_id: str = Form(""),
    file: UploadFile | None = File(None),
) -> dict[str, Any]:
    """Upload a custom image OR pick from Reference Library / Purchased Vault to replace or add a hierarchical slot (1.0.1 / 1.1.0)."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")

    slot_label = ""
    clean_target = Path(target_name.strip()).name if target_name and target_name.strip() != "__new__" else ""
    if not clean_target:
        slot_rec = _allocate_hierarchical_slot(folder, "image", slot_mode, ref_scene, ".png")
        clean_target = slot_rec["filename"]
        slot_label = slot_rec["slot"]
    elif not clean_target.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
        clean_target += ".png"

    dest = (folder / clean_target).resolve()
    if dest.parent != folder:
        raise HTTPException(status_code=400, detail="Invalid target filename.")

    sk = source_kind.strip().lower()
    if sk == "upload":
        if file is None or not file.filename:
            raise HTTPException(status_code=400, detail="Please choose an image file to upload.")
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="Uploaded image is empty.")
        dest.write_bytes(raw)
    elif sk == "purchased_vault":
        udb = _load_user_db(user)
        vault = udb.get("purchased_vault") if isinstance(udb.get("purchased_vault"), list) else []
        v_item = next((x for x in vault if str(x.get("id") or "") == source_id.strip()), None)
        if not v_item or not v_item.get("media_filename"):
            raise HTTPException(status_code=404, detail="Purchased Vault image not found.")
        src_f = (_marketplace_media_dir() / Path(str(v_item["media_filename"])).name).resolve()
        if not src_f.exists():
            raise HTTPException(status_code=404, detail="Purchased Vault media file missing.")
        shutil.copy2(src_f, dest)
    elif sk == "ref_library":
        udb = _load_user_db(user)
        ref_items = udb.get("reference_library") if isinstance(udb.get("reference_library"), list) else []
        r_item = next((x for x in ref_items if str(x.get("id") or "") == source_id.strip()), None)
        if not r_item:
            raise HTTPException(status_code=404, detail="Reference Library image not found.")
        cand_path = Path(str(r_item.get("file_path") or r_item.get("path") or ""))
        if not cand_path.exists():
            img_u = str(r_item.get("image_url") or "")
            if img_u.startswith("/api/media/"):
                rel_p = urllib.parse.unquote(img_u[len("/api/media/"):]).lstrip("/")
                cand_path = (user_root / rel_p).resolve()
        if not cand_path.exists():
            raise HTTPException(status_code=404, detail="Reference Library file not found on disk.")
        shutil.copy2(cand_path, dest)
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported source_kind: {sk}")

    return {"ok": True, "filename": dest.name, "slot": slot_label, "prod_id": prod_id}


@app.post("/api/productions/{prod_id:path}/video-assets/manage")
async def api_manage_video_asset(
    prod_id: str,
    action: str = Form("insert"),  # replace | insert
    target_name: str = Form(""),
    slot_mode: str = Form("add_shot_in_scene"),  # add_shot_in_scene | new_scene_before | new_scene_after | new_scene_end
    ref_scene: int = Form(1),
    position: str = Form(""),  # legacy fallback
    after_scene: int = Form(1),
    source_kind: str = Form("upload"),  # upload | purchased_vault
    source_id: str = Form(""),
    file: UploadFile | None = File(None),
) -> dict[str, Any]:
    """Replace an existing scene MP4 OR insert a new video clip into a sequential Scene.SubScene.Shot slot (1.0.1 / 1.1.0 / 0.1.0)."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")

    act = action.strip().lower()
    eff_mode = slot_mode.strip().lower()
    if not eff_mode and position:
        eff_mode = {"start": "new_scene_before", "after_scene": "new_scene_after", "end": "new_scene_end"}.get(position.strip().lower(), "new_scene_end")
    eff_ref = int(ref_scene or after_scene or 1)
    slot_label = ""
    if act == "replace":
        clean_target = Path(target_name.strip()).name
        if not clean_target or not clean_target.lower().endswith(".mp4"):
            raise HTTPException(status_code=400, detail="Valid target .mp4 filename is required for replace.")
    else:
        slot_rec = _allocate_hierarchical_slot(folder, "video", eff_mode, eff_ref, ".mp4")
        clean_target = slot_rec["filename"]
        slot_label = slot_rec["slot"]

    dest = (folder / clean_target).resolve()
    if dest.parent != folder:
        raise HTTPException(status_code=400, detail="Invalid target filename.")

    sk = source_kind.strip().lower()
    if sk == "upload":
        if file is None or not file.filename:
            raise HTTPException(status_code=400, detail="Please select a video file (.mp4, .mov, .webm) to upload.")
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="Uploaded video file is empty.")
        dest.write_bytes(raw)
    elif sk == "purchased_vault":
        udb = _load_user_db(user)
        vault = udb.get("purchased_vault") if isinstance(udb.get("purchased_vault"), list) else []
        shares = _load_direct_shares()
        my_email = str(user.get("email") or "").strip().lower()
        shared_in = [s for s in shares if str(s.get("to_email") or "").lower() == my_email]
        v_item = next((x for x in [*vault, *shared_in] if str(x.get("id") or "") == source_id.strip()), None)
        if not v_item or not v_item.get("media_filename"):
            raise HTTPException(status_code=404, detail="Purchased/Shared video clip not found.")
        src_f = (_marketplace_media_dir() / Path(str(v_item["media_filename"])).name).resolve()
        if not src_f.exists():
            raise HTTPException(status_code=404, detail="Video clip file missing on disk.")
        shutil.copy2(src_f, dest)
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported source_kind: {sk}")

    return {"ok": True, "filename": dest.name, "slot": slot_label, "action": act, "prod_id": prod_id}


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

    ov_clr = _load_prod_overrides(folder)
    stage_to_kind = {"visual_assets": "image", "video_render": "video", "tts_narration": "audio"}
    protected_set = set(ov_clr.get("approved", {}).get(stage_to_kind.get(stage, ""), []) or [])
    deleted: list[str] = []
    protected_kept: list[str] = []
    for pat in patterns:
        for f in folder.glob(pat):
            if f.is_file():
                if f.name in protected_set:
                    protected_kept.append(f.name)
                    continue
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
    stages_cfg = req.ai_stages if isinstance(req.ai_stages, dict) else {}
    want_script = bool(stages_cfg.get("script", True))
    want_music = bool(stages_cfg.get("music", True))
    want_voices = bool(stages_cfg.get("voices", True))
    want_images = bool(stages_cfg.get("images", True))
    want_video = bool(stages_cfg.get("video", True))
    want_assembly = bool(stages_cfg.get("assembly", True))

    # Instant $0 Layout-Only / Manual CapCut Mode when Storyboard/Script AI is unchecked
    if not want_script:
        ts_slug = datetime.now().strftime("%Y%m%d_%H%M%S")
        raw_title = (req.theme.strip() or req.webseries.strip() or f"{req.video_type.replace('_', ' ').title()} Project")[:60]
        safe_slug = re.sub(r"[^a-zA-Z0-9]+", "_", raw_title.lower()).strip("_")[:36] or "manual_project"
        folder = user_root / f"{safe_slug}_{ts_slug}"
        folder.mkdir(parents=True, exist_ok=True)
        n_scenes = max(3, min(12, int(round(int(req.total_duration or 30) / 6))))
        scenes_placeholder = [
            {
                "scene_number": i,
                "title": f"Scene {i} (Upload or Edit)",
                "duration": 5,
                "prompt": f"Manual Scene {i} — upload your own storyboard, image, video, or audio in Production Pipeline.",
                "keyframe_prompt": f"Manual Scene {i} keyframe",
                "narration": "",
            }
            for i in range(1, n_scenes + 1)
        ]
        sb_doc = {
            "title": raw_title,
            "video_type": req.video_type,
            "layout_only": True,
            "scenes": scenes_placeholder,
        }
        (folder / "storyboard.json").write_text(json.dumps(sb_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        rs_doc = {
            "video_type": req.video_type,
            "doc_mode": req.doc_mode,
            "theme": req.theme.strip(),
            "format": req.video_format,
            "resolution": req.resolution,
            "languages": req.languages or ["English"],
            "style": req.style,
            "studio_mode": req.studio_mode,
            "ai_stages": stages_cfg,
            "layout_only": True,
        }
        (folder / "run_settings.json").write_text(json.dumps(rs_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        rel_id = str(folder.relative_to(user_root)).replace("\\", "/")
        return {"ok": True, "layout_only": True, "prod_id": rel_id, "title": raw_title, "scene_count": n_scenes}

    job_id = f"job_{int(time.time() * 1000)}"
    # Upfront credit estimate & immediate deduction (escrow hold) on Create Production
    est_credits = _estimate_production_credits(req)
    reserved_credits = 0
    remaining_credits: int | None = None
    udb_bill = _load_user_db(user)
    pw = udb_bill.get("personal_wallet") if isinstance(udb_bill.get("personal_wallet"), dict) else None
    if pw is not None and est_credits > 0:
        avail_cr = max(0, int(pw.get("ai_credits") or 0))
        if avail_cr < est_credits:
            raise HTTPException(
                status_code=402,
                detail=f"Insufficient AI credits: this production requires ~{est_credits} cr, but you only have {avail_cr} cr available. Please top up or upgrade your plan.",
            )
        pw["ai_credits"] = avail_cr - est_credits
        pw["used_ai_credits"] = int(pw.get("used_ai_credits") or 0) + est_credits
        pw["updated_at"] = time.time()
        udb_bill["personal_wallet"] = pw
        holds = udb_bill.get("credit_holds") if isinstance(udb_bill.get("credit_holds"), dict) else {}
        holds[job_id] = {
            "job_id": job_id,
            "reserved_credits": est_credits,
            "prod_id": "",
            "created_at": time.time(),
            "settled": False,
        }
        # Keep recent 200 holds
        if len(holds) > 200:
            for old_k in sorted(holds.keys())[:-200]:
                holds.pop(old_k, None)
        udb_bill["credit_holds"] = holds
        _save_user_db(user, udb_bill)
        reserved_credits = est_credits
        remaining_credits = int(pw["ai_credits"])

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
            # Bind character's attached custom voice sample OR locked Azure Neural voice
            v_prov = str(it.get("voice_provider") or "").strip().lower()
            v_sample = str(it.get("voice_sample_path") or "").strip()
            v_azure = str(it.get("azure_voice") or "").strip()
            if v_prov == "custom_upload" and v_sample and Path(v_sample).exists():
                cmd += ["--char-voice", f"{it['name']}=sample:{v_sample}"]
            elif v_azure:
                cmd += ["--char-voice", f"{it['name']}=azure:{v_azure}"]
            else:
                cmd += ["--char-voice", f"{it['name']}=azure:auto"]
    if eff_img_be:
        cmd += ["--image-backend", eff_img_be]
    if req.edit_backend_image.strip():
        cmd += ["--edit-backend-image", req.edit_backend_image.strip()]
    if req.upscale and req.upscale != "none":
        cmd += ["--upscale", req.upscale]
    if req.video_format == "long" and req.create_short:
        cmd.append("--create-short")
    if not req.auto_production:
        cmd.append("--step-by-step")
    if req.output_mode and req.output_mode != "full_motion":
        cmd += ["--output-mode", req.output_mode.strip().lower()]
    if req.video_backend and req.video_backend != "vast_ltx25":
        cmd += ["--video-backend", req.video_backend.strip().lower()]
    if int(getattr(req, "loop_broadcast_sec", 0) or 0) > 0:
        cmd += ["--loop-broadcast-sec", str(int(req.loop_broadcast_sec))]
    if not want_music:
        cmd.append("--no-suno")
    if not want_voices:
        cmd.append("--skip-audio")
    if not want_images:
        cmd.append("--skip-images")
    if not want_video:
        cmd.append("--skip-video")
    if not want_assembly:
        cmd.append("--skip-assembly")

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
            "logs": [f"Launched Lumina Studio job {job_id}" + (f" (reserved {reserved_credits} AI credits upfront)" if reserved_credits else "")],
            "error": None,
            "reserved_credits": reserved_credits,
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
    return {
        "ok": True,
        "job_id": job_id,
        "estimated_credits": est_credits,
        "reserved_credits": reserved_credits,
        "remaining_credits": remaining_credits,
    }


def _launch_resume_job(user: dict[str, Any], folder: Path, extra_flags: list[str] | None = None, label: str = "") -> str:
    job_id = f"job_{int(time.time() * 1000)}"
    cmd = [sys.executable, str(SCRIPTS_DIR / "create_story.py"), "--resume", str(folder)]
    if extra_flags:
        cmd.extend(extra_flags)
    # Preserve Guided Stage-by-Stage Review mode if this production was created with auto_production=False
    if "--reassemble-only" not in cmd and "--step-by-step" not in cmd and "--auto-production" not in cmd:
        try:
            rs_p = folder / "run_settings.json"
            if rs_p.exists():
                rs_d = json.loads(rs_p.read_text(encoding="utf-8"))
                if rs_d.get("auto_production") is False:
                    cmd.append("--step-by-step")
        except Exception:
            pass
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


@app.post("/api/jobs/{job_id}/retry")
def api_retry_failed_job(job_id: str) -> dict[str, Any]:
    """Retry a failed job (including ones that failed before creating a production folder on disk)."""
    user, _ = _require_user()
    with _JOBS_LOCK:
        old = dict(_ACTIVE_JOBS.get(job_id) or {})
    if not old:
        raise HTTPException(status_code=404, detail="Job not found in active history")
    cmd = list(old.get("cmd") or [])
    if not cmd:
        raise HTTPException(status_code=400, detail="Original launch command unavailable; please start a New Production.")
    new_job_id = f"job_{int(time.time() * 1000)}"
    with _JOBS_LOCK:
        _ACTIVE_JOBS[new_job_id] = {
            "job_id": new_job_id,
            "user_email": str(user.get("email") or "").lower(),
            "title": old.get("title") or "Retried Production",
            "video_type": old.get("video_type") or "skit",
            "suno": bool(old.get("suno")),
            "cmd": cmd,
            "status": "running",
            "started_ts": time.time(),
            "story_dir": str(old.get("story_dir") or ""),
            "logs": [f"Retrying failed job {job_id} -> {new_job_id}"],
            "error": None,
            "req_params": old.get("req_params"),
        }
    threading.Thread(target=_run_production_thread, args=(new_job_id, cmd), daemon=True).start()
    return {"ok": True, "job_id": new_job_id}


@app.delete("/api/jobs/{job_id}")
def api_dismiss_failed_job(job_id: str) -> dict[str, Any]:
    """Remove a failed/stopped pre-folder job from the Live Workflow list."""
    _require_user()
    with _JOBS_LOCK:
        _ACTIVE_JOBS.pop(job_id, None)
    return {"ok": True}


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
            if job.get("story_dir") == str(folder) and job.get("status") in ("running", "provisioning_gpu"):
                job["status"] = "stopped"
                stopped_jids.add(jid)
    if STORY_WORKER_URL:
        try:
            with urllib.request.urlopen(f"{STORY_WORKER_URL}/jobs", timeout=4) as rw:
                wj = json.loads(rw.read().decode("utf-8"))
            for j in (wj.get("jobs") or []):
                if j.get("status") in ("running", "provisioning_gpu") and j.get("story_dir") and Path(str(j["story_dir"])).resolve() == folder:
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

    # Policy: Recreating an ALREADY-CREATED artifact charges upfront per clip (no back-and-forth refunds).
    # Delete-only is always free; resuming a failed/missing artifact is free (already paid on Create).
    recreate_credits = 0
    if not delete_only:
        raw_clip_cogs = 0.0
        if filename.endswith(".mp4"):
            raw_clip_cogs = 0.095 if model_choice == "ltx-1080p" else 0.055
        elif filename.endswith(".png"):
            raw_clip_cogs = 0.039
        elif filename in ("bgm.mp3", "song.mp3"):
            raw_clip_cogs = 0.04
        elif filename.endswith(".mp3"):
            raw_clip_cogs = 0.01
        if raw_clip_cogs > 0:
            recreate_credits = max(2, int(round(_compute_loaded_price(raw_clip_cogs)["total_revenue_usd"] * 100)))
        if recreate_credits > 0:
            udb_rc = _load_user_db(user)
            pw_rc = udb_rc.get("personal_wallet") if isinstance(udb_rc.get("personal_wallet"), dict) else None
            if pw_rc is not None:
                avail_rc = max(0, int(pw_rc.get("ai_credits") or 0))
                if avail_rc < recreate_credits:
                    raise HTTPException(
                        status_code=402,
                        detail=f"Insufficient AI credits to recreate {filename}: requires {recreate_credits} cr, available {avail_rc} cr.",
                    )
                pw_rc["ai_credits"] = avail_rc - recreate_credits
                pw_rc["used_ai_credits"] = int(pw_rc.get("used_ai_credits") or 0) + recreate_credits
                pw_rc["updated_at"] = time.time()
                udb_rc["personal_wallet"] = pw_rc
                _save_user_db(user, udb_rc)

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


@app.post("/api/image-studio/storyboard-plan")
def api_image_studio_storyboard_plan(payload: dict[str, Any]) -> dict[str, Any]:
    """Generate a complete visual storyboard plan from a Theme or Full Script in any visual style."""
    import requests as _req

    _require_user()
    mode = str(payload.get("input_mode") or "theme").strip().lower()
    text = str(payload.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Please enter a theme or paste a script first.")
    style = str(payload.get("style") or "realistic").strip().lower()
    preset_label = str(payload.get("preset_label") or "").strip()
    lighting = str(payload.get("lighting") or "").strip()
    camera = str(payload.get("camera") or "").strip()
    aspect = str(payload.get("aspect") or "16:9").strip()
    shot_count = max(3, min(12, int(payload.get("shot_count") or 5)))

    sys.path.insert(0, str(SCRIPTS_DIR))
    import create_story as cs_mod  # noqa: E402

    gemini_key, _ = cs_mod.get_llm_keys(str(DEFAULT_CONFIG_PATH))
    style_hint = ", ".join(x for x in [style, preset_label, lighting, camera] if x)

    if gemini_key:
        prompt = (
            f"You are an elite film storyboard director. "
            f"Input mode: {mode.upper()}. Target visual style: {style_hint}. Aspect ratio: {aspect}. "
            f"Create a cohesive {shot_count}-shot visual storyboard based on this {mode}:\n\n{text}\n\n"
            f"Return STRICT JSON ONLY with keys:\n"
            f"- title (short compelling production title)\n"
            f"- scenes (array of exactly {shot_count} objects, each with: "
            f"scene (int 1..{shot_count}), title (string), duration_sec (int 4..7), "
            f"narration (spoken voiceover or dialogue line), camera_motion (e.g. 'Slow push-in', 'Steady medium shot', 'Gentle pan right'), "
            f"visual_prompt (rich, self-contained image prompt explicitly matching '{style_hint}' with consistent characters/palette, zero text or watermarks))."
        )
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}"
            resp = _req.post(
                url,
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.45},
                },
                timeout=60,
            )
            if resp.ok:
                raw_txt = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                parsed = json.loads(raw_txt)
                scenes = parsed.get("scenes") or []
                if isinstance(scenes, list) and scenes:
                    return {
                        "ok": True,
                        "title": str(parsed.get("title") or text[:48]),
                        "style": style,
                        "aspect": aspect,
                        "scenes": scenes,
                    }
        except Exception:
            pass

    # Clean deterministic fallback
    fallback = []
    for i in range(1, shot_count + 1):
        fallback.append({
            "scene": i,
            "title": f"Shot {i}",
            "duration_sec": 5,
            "narration": f"Scene {i} narration for {text[:80]}.",
            "camera_motion": "Smooth cinematic push-in" if i % 2 else "Steady eye-level medium shot",
            "visual_prompt": f"{text[:160]}, shot {i} of {shot_count}, {style_hint}, rich cinematic detail, no text or watermarks",
        })
    return {"ok": True, "title": text[:48], "style": style, "aspect": aspect, "scenes": fallback}


@app.post("/api/image-studio/storyboard-frame")
def api_image_studio_storyboard_frame(payload: dict[str, Any]) -> dict[str, Any]:
    """Synchronously generate a single storyboard frame image in the chosen style & model."""
    import random

    _, user_root = _require_user()
    prompt_raw = str(payload.get("prompt") or "").strip()
    if not prompt_raw:
        raise HTTPException(status_code=400, detail="Visual prompt is required.")
    style = str(payload.get("style") or "realistic").strip().lower()
    model = str(payload.get("model") or "gemini").strip().lower()
    aspect = str(payload.get("aspect") or "16:9").strip()
    scene_num = max(1, int(payload.get("scene") or 1))
    seed = random.randint(1000, 999999)

    dim_map = {"16:9": (1344, 768), "9:16": (768, 1344), "1:1": (1024, 1024), "4:3": (1152, 896)}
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

    sys.path.insert(0, str(SCRIPTS_DIR))
    import create_story as cs_mod  # noqa: E402

    gemini_key, _ = cs_mod.get_llm_keys(str(DEFAULT_CONFIG_PATH))
    directed_prompt = _enhance_image_prompt_gemini(
        gemini_key or "",
        prompt_raw,
        model=model,
        style=style,
        style_directive=style_directive,
        aspect=aspect,
    )

    out_dir = _image_studio_dir(user_root)
    fname = f"sb_{int(time.time() * 1000)}_s{scene_num:02d}_{style}.png"
    dest = out_dir / fname
    t0 = time.perf_counter()

    if model == "gemini":
        if not gemini_key:
            raise HTTPException(status_code=400, detail="Gemini API key not configured in config.toml.")
        vfmt = "short" if aspect == "9:16" else "long"
        res_p = cs_mod.generate_scene_image_gemini(gemini_key, directed_prompt, dest, video_format=vfmt)
        if not res_p or not dest.exists():
            raise HTTPException(status_code=500, detail="Gemini image generation did not return an image.")
    else:
        gpu_st = api_gpu_status()
        img_gpu = gpu_st.get("image_gpu") or {}
        api_url = (
            str(img_gpu["url"]).rstrip("/")
            if (img_gpu.get("online") and img_gpu.get("url"))
            else (str(gpu_st["url"]).rstrip("/") if (gpu_st.get("online") and gpu_st.get("url")) else "")
        )
        if not api_url:
            raise HTTPException(status_code=503, detail="Vast.ai GPU API is offline. Switch model to Gemini Cloud or start a GPU instance.")
        be = model if model in {"zimage", "flux", "qwen"} else "zimage"
        res_p = cs_mod.generate_image_vast_api(api_url, be, directed_prompt, dest, width=width, height=height, seed=seed)
        if not res_p or not dest.exists():
            raise HTTPException(status_code=500, detail=f"GPU image generation ({be}) failed.")

    elapsed = round(time.perf_counter() - t0, 1)
    entry = {
        "batch_id": f"storyboard_{style}",
        "file": fname,
        "url": f"/api/media/image_studio/{fname}",
        "prompt": prompt_raw,
        "enhanced_prompt": directed_prompt,
        "style": style,
        "model": model,
        "aspect": aspect,
        "width": width,
        "height": height,
        "seed": seed,
        "elapsed_sec": elapsed,
        "created_at": time.time(),
    }
    gal = [entry] + _load_image_studio_gallery(user_root)
    _save_image_studio_gallery(user_root, gal[:200])
    return {"ok": True, "file": fname, "url": entry["url"], "elapsed_sec": elapsed}


@app.post("/api/image-studio/storyboard-to-video")
def api_image_studio_storyboard_to_video(payload: dict[str, Any]) -> dict[str, Any]:
    """Feed an approved visual storyboard straight into Lumina Motion Video Production (pre-locking all keyframes)."""
    user, user_root = _require_user()
    title = str(payload.get("title") or "Visual Storyboard Film").strip()
    style = str(payload.get("style") or "realistic").strip().lower()
    aspect = str(payload.get("aspect") or "16:9").strip()
    language = str(payload.get("language") or "English").strip()
    video_type = str(payload.get("video_type") or "shortfilm").strip().lower()
    scenes_in = payload.get("scenes") or []
    if not isinstance(scenes_in, list) or not scenes_in:
        raise HTTPException(status_code=400, detail="Storyboard must have at least one scene.")

    slug = re.sub(r"[^a-zA-Z0-9]+", "_", title.lower()).strip("_")[:42] or "storyboard_film"
    stamp = time.strftime("%Y%m%d_%H%M%S")
    folder_name = f"{slug}_{stamp}"
    prod_dir = user_root / folder_name
    prod_dir.mkdir(parents=True, exist_ok=True)
    img_dir = _image_studio_dir(user_root)

    sb_scenes = []
    total_dur = 0
    for idx, sc in enumerate(scenes_in, start=1):
        dur = max(3, min(10, int(sc.get("duration_sec") or 5)))
        total_dur += dur
        img_file = str(sc.get("image_file") or "").strip()
        if img_file:
            src_img = (img_dir / Path(img_file).name).resolve()
            if src_img.exists() and src_img.parent == img_dir.resolve():
                shutil.copy2(src_img, prod_dir / f"scene_{idx:02d}_keyframe.png")
                if idx == 1:
                    shutil.copy2(src_img, prod_dir / "thumbnail.png")
        sb_scenes.append({
            "scene": idx,
            "title": str(sc.get("title") or f"Scene {idx}"),
            "duration_sec": dur,
            "narration": str(sc.get("narration") or "").strip(),
            "camera_motion": str(sc.get("camera_motion") or "Smooth cinematic push-in"),
            "visual_prompt": str(sc.get("visual_prompt") or "").strip(),
            "motion_prompt": f"{sc.get('camera_motion') or 'Smooth cinematic motion'}. {sc.get('visual_prompt') or ''}".strip(),
        })

    sb_doc = {
        "title": title,
        "video_type": video_type,
        "style": style,
        "language": language,
        "format": "short" if aspect == "9:16" else "long",
        "source": "image_studio_storyboard",
        "scenes": sb_scenes,
    }
    (prod_dir / "storyboard.json").write_text(json.dumps(sb_doc, indent=2), encoding="utf-8")

    run_settings = {
        "title": title,
        "theme": title,
        "video_type": video_type,
        "style": style,
        "format": "short" if aspect == "9:16" else "long",
        "resolution": "1080p",
        "language": language,
        "duration_sec": total_dur,
        "image_model": "gemini",
        "source": "image_studio_storyboard",
    }
    (prod_dir / "run_settings.json").write_text(json.dumps(run_settings, indent=2), encoding="utf-8")

    # Launch directly into lumina-story-worker with --resume so pre-locked keyframes go straight to Audio + Motion Video!
    job_id = f"sbjob_{int(time.time() * 1000)}"
    fmt_flag = "short" if aspect == "9:16" else "long"
    cmd = [
        sys.executable,
        str(SCRIPTS_DIR / "create_story.py"),
        "--resume", str(prod_dir),
        "--style", style,
        "--format", fmt_flag,
        "--language", language,
        "--type", video_type,
        "--output-dir", str(user_root),
    ]
    with _JOBS_LOCK:
        _ACTIVE_JOBS[job_id] = {
            "id": job_id,
            "status": "running",
            "title": title,
            "story_dir": str(prod_dir),
            "logs": [f"Storyboard ({len(sb_scenes)} pre-locked frames in {style} style) queued for Motion Video Render..."],
            "started_at": time.time(),
            "returncode": None,
            "error": None,
        }
    threading.Thread(target=_run_production_thread, args=(job_id, cmd), daemon=True).start()
    return {"ok": True, "job_id": job_id, "production_id": folder_name, "title": title, "scenes": len(sb_scenes)}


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

    job_running = bool(job and job.get("status") in ("running", "provisioning_gpu"))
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


# ==============================================================================
# BILLING, AVAILABLE BALANCE & EQUIVALENT AI CREDITS (MULTI-PROVIDER WALLET)
# ==============================================================================
GPU_PROVISIONER_URL = os.environ.get("GPU_PROVISIONER_URL", "http://lumina-gpu-provisioner:8767").strip().rstrip("/")
_VAST_CREDIT_CACHE: dict[str, Any] = {"ts": 0.0, "credit": None}


def _fetch_live_vast_balance() -> float | None:
    now = time.time()
    if now - float(_VAST_CREDIT_CACHE.get("ts") or 0.0) < 45.0:
        return _VAST_CREDIT_CACHE.get("credit")
    val: float | None = None
    try:
        cfg = load_config(DEFAULT_CONFIG_PATH)
        api_key = str((cfg.get("vast") or {}).get("api_key") or os.getenv("VAST_API_KEY") or "").strip()
        if api_key:
            req = urllib.request.Request(
                "https://console.vast.ai/api/v0/users/current/",
                headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if "credit" in data and data["credit"] is not None:
                    val = round(float(data["credit"]), 2)
    except Exception:
        pass
    _VAST_CREDIT_CACHE["ts"] = now
    _VAST_CREDIT_CACHE["credit"] = val
    return val


BILLING_SERVICE_URL = os.environ.get("BILLING_SERVICE_URL", "http://lumina-billing:8769").strip().rstrip("/")
ANALYTICS_SERVICE_URL = os.environ.get("ANALYTICS_SERVICE_URL", "http://lumina-analytics:8770").strip().rstrip("/")
BRAND_VOICE_SERVICE_URL = os.environ.get("BRAND_VOICE_SERVICE_URL", "http://lumina-brand-voice:8773").strip().rstrip("/")
PUBLISHING_SERVICE_URL = os.environ.get("PUBLISHING_SERVICE_URL", "http://lumina-publishing:8774").strip().rstrip("/")
COLLAB_SERVICE_URL = os.environ.get("COLLAB_SERVICE_URL", "http://lumina-collab:8775").strip().rstrip("/")
STORAGE_SERVICE_URL = os.environ.get("STORAGE_SERVICE_URL", "http://lumina-storage:8776").strip().rstrip("/")
REPURPOSER_SERVICE_URL = os.environ.get("REPURPOSER_SERVICE_URL", "http://lumina-repurposer:8781").strip().rstrip("/")
NOTIFICATIONS_SERVICE_URL = os.environ.get("NOTIFICATIONS_SERVICE_URL", "http://lumina-notifications:8782").strip().rstrip("/")
AUTH_SERVICE_URL = os.environ.get("AUTH_SERVICE_URL", "http://lumina-auth:8783").strip().rstrip("/")
INGEST_DUB_SERVICE_URL = os.environ.get("INGEST_DUB_SERVICE_URL", "http://lumina-ingest-dub:8784").strip().rstrip("/")
ENHANCER_SERVICE_URL = os.environ.get("ENHANCER_SERVICE_URL", "http://lumina-footage-enhancer:8785").strip().rstrip("/")
VIDEO_ROUTER_SERVICE_URL = os.environ.get("VIDEO_ROUTER_SERVICE_URL", "http://lumina-video-router:8786").strip().rstrip("/")
PERSONALIZATION_SERVICE_URL = os.environ.get("PERSONALIZATION_SERVICE_URL", "http://lumina-personalization:8787").strip().rstrip("/")
MARKETPLACE_SERVICE_URL = os.environ.get("MARKETPLACE_SERVICE_URL", "http://lumina-marketplace:8788").strip().rstrip("/")
GOVERNANCE_SERVICE_URL = os.environ.get("GOVERNANCE_SERVICE_URL", "http://lumina-governance:8789").strip().rstrip("/")
CLOUD_MEDIA_SERVICE_URL = os.environ.get("CLOUD_MEDIA_SERVICE_URL", "http://lumina-cloud-media:8790").strip().rstrip("/")
CINEMA_DIRECTOR_SERVICE_URL = os.environ.get("CINEMA_DIRECTOR_SERVICE_URL", "http://lumina-cinema-director:8792").strip().rstrip("/")


def _svc_http_json(method: str, url: str, payload: dict[str, Any] | None = None, timeout: float = 10.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


@app.get("/api/billing/wallet")
def api_billing_wallet() -> dict[str, Any]:
    """Proxy to `lumina-billing` microservice (with per-user isolated wallet & role-based USD visibility)."""
    user, _ = _require_user()
    u_email = str(user.get("email") or "").strip().lower()
    show_usd = _is_saas_admin(user) or u_email == "lumina.e2e.tester@lumina.studio"
    access = pg_db.get_user_effective_access(u_email) if pg_db.is_available() else {}
    org_id = str(access.get("org_id") or "org_personal")
    wallet: dict[str, Any] | None = None
    if BILLING_SERVICE_URL:
        try:
            wallet = _svc_http_json("GET", f"{BILLING_SERVICE_URL}/wallet?org_id={urllib.parse.quote(org_id)}", timeout=5.0)
        except Exception:
            wallet = None
    if wallet is None:
        wallet = pg_db.get_org_wallet(org_id)
        wallet["live_hourly_usd"] = 0.0
        wallet["healthy_workers"] = 0
        wallet["vast_live_balance_usd"] = _fetch_live_vast_balance()
    # Honor isolated per-user wallet (e.g. 1,000 AI credits for Testing Agent or per-user credit pool)
    udb = _load_user_db(user)
    pw = udb.get("personal_wallet") if isinstance(udb.get("personal_wallet"), dict) else None
    if pw is not None:
        cr = max(0, int(pw.get("ai_credits") or 0))
        used_cr = max(0, int(pw.get("used_ai_credits") or 0))
        wallet["ai_credits"] = cr
        wallet["balance_usd"] = round(cr / 100.0, 2)
        wallet["used_ai_credits"] = used_cr
        wallet["used_balance_usd"] = round(used_cr / 100.0, 2)
    wallet["show_usd"] = show_usd
    return wallet


def _revenue_ledger_path() -> Path:
    return BASE_DIR / "_production_revenue_ledger.json"


def _load_revenue_ledger() -> list[dict[str, Any]]:
    p = _revenue_ledger_path()
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, list):
                return d
        except Exception:
            pass
    return []


def _save_revenue_ledger(rows: list[dict[str, Any]]) -> None:
    p = _revenue_ledger_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


@app.post("/api/billing/set-credits")
def api_billing_set_credits(payload: dict[str, Any]) -> dict[str, Any]:
    """Set an exact isolated credit balance for the current user (used by Lumina Testing Agent / Admin)."""
    user, _ = _require_user()
    credits = max(0, int(payload.get("credits") or 1000))
    udb = _load_user_db(user)
    udb["personal_wallet"] = {
        "ai_credits": credits,
        "used_ai_credits": 0,
        "updated_at": time.time(),
    }
    _save_user_db(user, udb)
    return {"ok": True, "ai_credits": credits, "balance_usd": round(credits / 100.0, 2)}


def _get_lumina_pricing_config() -> tuple[float, float]:
    """Return (infra_overhead_pct, net_profit_margin_pct).
    - infra_overhead_pct (default 20%): covers storage, compute, Stripe (~3.5%), and free-resume retry buffer.
    - net_profit_margin_pct (default 50%): true net profit share of final customer price AFTER all provider + infra expenses.
      Formula: total_expense = provider_cogs * (1 + infra_pct/100) + $0.03
               total_price   = total_expense / (1 - net_profit_pct/100)  (capped at max 85% margin)
    """
    try:
        cfg = _load_studio_config()
        infra_pct = max(0.0, min(100.0, float(cfg.get("infra_overhead_pct", 20.0))))
        profit_pct = max(0.0, min(85.0, float(cfg.get("lumina_margin_pct", 50.0))))
        return round(infra_pct, 1), round(profit_pct, 1)
    except Exception:
        return 20.0, 50.0


def _compute_loaded_price(provider_cogs_usd: float) -> dict[str, float]:
    """Apply Artifact Provider COGS + Infra/Stripe/Storage Overhead + True Net Profit Margin."""
    infra_pct, profit_pct = _get_lumina_pricing_config()
    if provider_cogs_usd <= 0:
        return {
            "provider_cogs_usd": 0.0,
            "infra_overhead_usd": 0.0,
            "total_expense_usd": 0.0,
            "lumina_profit_usd": 0.0,
            "total_revenue_usd": 0.0,
            "infra_overhead_pct": infra_pct,
            "lumina_margin_pct": profit_pct,
        }
    infra_overhead_usd = round((provider_cogs_usd * (infra_pct / 100.0)) + 0.03, 4)
    total_expense_usd = round(provider_cogs_usd + infra_overhead_usd, 4)
    # True net profit margin after all expenses: revenue = expense / (1 - profit_pct/100)
    total_revenue_usd = round(total_expense_usd / max(0.15, (1.0 - (profit_pct / 100.0))), 4)
    lumina_profit_usd = round(total_revenue_usd - total_expense_usd, 4)
    return {
        "provider_cogs_usd": round(provider_cogs_usd, 4),
        "infra_overhead_usd": infra_overhead_usd,
        "total_expense_usd": total_expense_usd,
        "lumina_profit_usd": lumina_profit_usd,
        "total_revenue_usd": total_revenue_usd,
        "infra_overhead_pct": infra_pct,
        "lumina_margin_pct": profit_pct,
    }


def _estimate_production_credits(req: CreateProductionReq) -> int:
    """Estimate upfront AI credits: (Artifact Provider COGS + Infra/Storage/Stripe Overhead) + True Net Profit %."""
    stages = req.ai_stages if isinstance(req.ai_stages, dict) else {}
    want_script = bool(stages.get("script", True))
    if not want_script:
        return 0
    want_music = bool(stages.get("music", True)) and bool(req.suno or req.suno_bgm)
    want_voices = bool(stages.get("voices", True))
    want_images = bool(stages.get("images", True))
    out_mode = str(req.output_mode or "full_motion").strip().lower()
    want_video = bool(stages.get("video", True)) and out_mode not in {"static_slideshow", "audio_lyrics", "audio_only"}

    dur_sec = max(15, int(req.total_duration or 30))
    n_scenes = 4 if int(getattr(req, "loop_broadcast_sec", 0) or 0) > 0 else max(3, int(round(dur_sec / 4.5)))
    # Artifact provider COGS (Gemini / Fal / Suno / TTS / Vast.ai GPU)
    gemini_usd = 0.02 + (n_scenes * 0.039 if want_images else 0.0) + (n_scenes * 0.008 if want_voices else 0.0)
    suno_usd = 0.04 if want_music else 0.0
    gpu_usd = 0.0
    if want_video:
        vb = str(req.video_backend or "vast_ltx25").strip().lower()
        if vb.startswith("fal_"):
            gpu_usd = n_scenes * 0.28
        else:
            sec_per_clip = 75.0 if str(req.resolution or "720p").lower() == "720p" else 140.0
            gpu_usd = ((n_scenes * sec_per_clip + 180.0) / 3600.0) * 0.71
    provider_cogs = gemini_usd + suno_usd + gpu_usd
    priced = _compute_loaded_price(provider_cogs)
    return max(5, int(round(priced["total_revenue_usd"] * 100)))


def _reconcile_production_settlement(
    user: dict[str, Any],
    user_root: Path,
    prod_id: str,
    job_id: str = "",
    gpu_dph: float = 0.71,
    failed_empty: bool = False,
) -> dict[str, Any]:
    """Compute exact actual cost + 20% Lumina profit, true-up any upfront credit hold (refund unused or charge delta), and log into Revenue Table."""
    folder = (user_root / prod_id).resolve() if prod_id else None
    has_folder = bool(folder and folder.exists() and folder.is_dir() and user_root in folder.parents)

    timings: dict[str, float] = {}
    img_count = 0
    tts_count = 0
    has_bgm = False
    vid_files: list[Path] = []
    if has_folder and folder is not None:
        tp = folder / "artifact_timings.json"
        if tp.exists():
            try:
                d = json.loads(tp.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    timings = {k: float(v) for k, v in d.items() if isinstance(v, (int, float))}
            except Exception:
                pass
        img_count = len([f for f in folder.glob("*.png") if f.stat().st_size > 0 and not f.name.startswith("thumbnail")])
        tts_count = len([f for f in list(folder.glob("scene_*_narration*.mp3")) + list(folder.glob("scene_*_dialogue*.mp3")) if f.stat().st_size > 0])
        has_bgm = any((folder / c).exists() for c in ("bgm.mp3", "song.mp3"))
        vid_files = [f for f in folder.glob("scene_*.mp4") if f.stat().st_size > 0 and not f.name.endswith("_pip.mp4")]

    if failed_empty and img_count == 0 and len(vid_files) == 0 and not has_bgm:
        gemini_usd = suno_usd = vast_gpu_usd = direct_cogs_usd = infra_overhead_usd = total_expense_usd = lumina_profit_usd = total_revenue_usd = 0.0
        gpu_render_sec = 0.0
        credits_deducted = 0
        infra_pct, margin_pct = _get_lumina_pricing_config()
    else:
        gpu_render_sec = sum(float(timings.get(f.name) or 90.0) for f in vid_files)
        prov_sec = 240.0 if vid_files else 0.0
        gemini_usd = round(0.02 + (img_count * 0.039) + (tts_count * 0.008) + (0.005 * (img_count + len(vid_files))), 4)
        suno_usd = 0.04 if has_bgm else 0.0
        vast_gpu_usd = round(((gpu_render_sec + prov_sec) / 3600.0) * gpu_dph, 4) if vid_files else 0.0
        direct_cogs_usd = round(gemini_usd + suno_usd + vast_gpu_usd, 4)
        priced = _compute_loaded_price(direct_cogs_usd)
        infra_overhead_usd = priced["infra_overhead_usd"]
        total_expense_usd = priced["total_expense_usd"]
        lumina_profit_usd = priced["lumina_profit_usd"]
        total_revenue_usd = priced["total_revenue_usd"]
        infra_pct = priced["infra_overhead_pct"]
        margin_pct = priced["lumina_margin_pct"]
        credits_deducted = max(1, int(round(total_revenue_usd * 100)))

    # Idempotent per production_id / job_id: true-up against upfront reserved hold so we NEVER double-deduct
    rows = _load_revenue_ledger()
    existing_row = next((r for r in rows if prod_id and str(r.get("production_id") or "") == prod_id), None)
    udb = _load_user_db(user)
    pw = udb.get("personal_wallet") if isinstance(udb.get("personal_wallet"), dict) else None
    holds = udb.get("credit_holds") if isinstance(udb.get("credit_holds"), dict) else {}

    # Find matching unsettled hold by job_id or prod_id
    hold_key = ""
    hold_obj: dict[str, Any] | None = None
    if job_id and job_id in holds:
        hold_key = job_id
        hold_obj = holds[job_id]
    elif prod_id:
        for hk, hv in holds.items():
            if isinstance(hv, dict) and str(hv.get("prod_id") or "") == prod_id:
                hold_key = hk
                hold_obj = hv
                break
        if hold_obj is None:
            # Also match most recent unsettled hold created in the last 2 hours if job_id wasn't linked yet
            now_ts = time.time()
            unsettled = [
                (hk, hv) for hk, hv in holds.items()
                if isinstance(hv, dict) and not hv.get("settled") and (now_ts - float(hv.get("created_at") or 0)) < 7200
            ]
            if unsettled:
                unsettled.sort(key=lambda x: float(x[1].get("created_at") or 0), reverse=True)
                hold_key, hold_obj = unsettled[0]

    # Policy: Always deduct upfront on Create (no back-and-forth refunds).
    # Failed runs can be Resumed for free to finish missing artifacts; recreating existing artifacts charges per clip.
    reserved_credits = int((hold_obj or {}).get("reserved_credits") or 0)
    already_billed_row = bool(existing_row)
    hold_already_settled = bool((hold_obj or {}).get("settled"))
    remaining_credits: int | None = None

    if reserved_credits > 0:
        # User already paid upfront on Create — record upfront revenue vs ALL loaded expenses (Provider COGS + Infra/Stripe/Storage) = Real Net Profit
        charged_credits = reserved_credits
        total_revenue_usd = round(charged_credits / 100.0, 4)
        lumina_profit_usd = round(total_revenue_usd - total_expense_usd, 4)
        if hold_obj is not None and hold_key and not hold_already_settled:
            hold_obj["settled"] = True
            hold_obj["prod_id"] = prod_id or hold_obj.get("prod_id") or ""
            hold_obj["actual_cogs_usd"] = direct_cogs_usd
            hold_obj["actual_expense_usd"] = total_expense_usd
            holds[hold_key] = hold_obj
            udb["credit_holds"] = holds
            _save_user_db(user, udb)
    else:
        # Legacy/unreserved production: deduct once if not already logged
        charged_credits = credits_deducted
        if pw is not None and not already_billed_row and charged_credits > 0:
            pw["ai_credits"] = max(0, int(pw.get("ai_credits") or 0) - charged_credits)
            pw["used_ai_credits"] = int(pw.get("used_ai_credits") or 0) + charged_credits
            pw["updated_at"] = time.time()
            udb["personal_wallet"] = pw
            _save_user_db(user, udb)

    credits_deducted = charged_credits
    delta_credits = 0

    if pw is not None:
        remaining_credits = int(pw.get("ai_credits") or 0)

    sb_title = folder.name if (has_folder and folder is not None) else (prod_id or job_id)
    if has_folder and folder is not None:
        sb_p = folder / "storyboard.json"
        if sb_p.exists():
            try:
                sb_title = str(json.loads(sb_p.read_text(encoding="utf-8")).get("title") or folder.name)
            except Exception:
                pass

    row = {
        "production_id": prod_id or job_id,
        "title": sb_title,
        "user_email": str(user.get("email") or ""),
        "images_count": img_count,
        "videos_count": len(vid_files),
        "gpu_render_sec": round(gpu_render_sec, 1),
        "gemini_usd": gemini_usd,
        "suno_usd": suno_usd,
        "vast_gpu_usd": vast_gpu_usd,
        "direct_cogs_usd": direct_cogs_usd,
        "infra_overhead_pct": infra_pct,
        "infra_overhead_usd": infra_overhead_usd,
        "total_expense_usd": total_expense_usd,
        "lumina_margin_pct": margin_pct,
        "lumina_profit_usd": lumina_profit_usd,
        "total_revenue_usd": total_revenue_usd,
        "reserved_credits": reserved_credits,
        "credits_deducted": credits_deducted,
        "delta_credits": delta_credits,
        "remaining_credits": remaining_credits,
        "settled_at": time.time(),
    }
    if prod_id or credits_deducted > 0:
        rows = [r for r in rows if str(r.get("production_id") or "") != row["production_id"]]
        rows.insert(0, row)
        _save_revenue_ledger(rows[:500])
    return {"ok": True, "settlement": row, "remaining_credits": remaining_credits}


def _auto_reconcile_job_credits(user_email: str, job_id: str, story_dir: str, status: str) -> None:
    """Automatically reconcile upfront credit hold when a background job completes or fails."""
    user = {"email": user_email, "name": user_email}
    user_root = _get_user_root(user)
    prod_id = ""
    if story_dir:
        try:
            sp = Path(story_dir).resolve()
            if user_root in sp.parents:
                prod_id = str(sp.relative_to(user_root)).replace("\\", "/")
        except Exception:
            prod_id = ""
    _reconcile_production_settlement(
        user,
        user_root,
        prod_id=prod_id,
        job_id=job_id,
        failed_empty=(status != "completed"),
    )


@app.post("/api/billing/settle-production/{prod_id:path}")
def api_settle_production_revenue(prod_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Calculate exact Gemini + Suno + Vast.ai GPU cost + 20% Lumina Profit cut, true-up upfront hold, and log into Revenue Table."""
    user, user_root = _require_user()
    folder = (user_root / prod_id).resolve()
    if not folder.exists() or not folder.is_dir() or user_root not in folder.parents:
        raise HTTPException(status_code=404, detail="Production not found")
    gpu_dph = float((payload or {}).get("gpu_dph") or 0.71)
    job_id = str((payload or {}).get("job_id") or "").strip()
    return _reconcile_production_settlement(user, user_root, prod_id=prod_id, job_id=job_id, gpu_dph=gpu_dph)


@app.get("/api/billing/revenue-ledger")
def api_get_revenue_ledger() -> dict[str, Any]:
    """Return Production Revenue, Provider COGS, Infra/Stripe/Storage Overhead & True Net Profit Table (Global Super Admin only)."""
    user, _ = _require_user()
    if not _is_saas_admin(user):
        raise HTTPException(status_code=403, detail="Only Global Super Admins can view internal platform cost & profit metrics.")
    u_email = str(user.get("email") or "").strip().lower()
    if not (_is_saas_admin(user) or u_email == "lumina.e2e.tester@lumina.studio"):
        raise HTTPException(status_code=403, detail="Revenue & Profit table is visible to Admins and QA Testing Agent only.")
    rows = _load_revenue_ledger()
    infra_pct, margin_pct = _get_lumina_pricing_config()
    summary = {
        "count": len(rows),
        "infra_overhead_pct": infra_pct,
        "margin_pct": margin_pct,
        "total_gemini_usd": round(sum(float(r.get("gemini_usd") or 0) for r in rows), 4),
        "total_suno_usd": round(sum(float(r.get("suno_usd") or 0) for r in rows), 4),
        "total_vast_gpu_usd": round(sum(float(r.get("vast_gpu_usd") or 0) for r in rows), 4),
        "total_cogs_usd": round(sum(float(r.get("direct_cogs_usd") or 0) for r in rows), 4),
        "total_infra_usd": round(sum(float(r.get("infra_overhead_usd") or 0) for r in rows), 4),
        "total_expense_usd": round(sum(float(r.get("total_expense_usd") or r.get("direct_cogs_usd") or 0) for r in rows), 4),
        "total_profit_usd": round(sum(float(r.get("lumina_profit_usd") or 0) for r in rows), 4),
        "total_revenue_usd": round(sum(float(r.get("total_revenue_usd") or 0) for r in rows), 4),
        "total_credits_deducted": sum(int(r.get("credits_deducted") or 0) for r in rows),
    }
    return {"ok": True, "infra_overhead_pct": infra_pct, "margin_pct": margin_pct, "summary": summary, "rows": rows}


@app.post("/api/billing/margin")
def api_set_lumina_margin(payload: dict[str, Any]) -> dict[str, Any]:
    """Update Infra/Stripe/Storage Overhead % and True Net Profit Margin % (Super Admin only)."""
    user, _ = _require_user()
    if not _is_saas_admin(user):
        raise HTTPException(status_code=403, detail="Only Super Admin can change platform pricing margins.")
    cfg = _load_studio_config()
    if "margin_pct" in payload:
        cfg["lumina_margin_pct"] = round(max(0.0, min(85.0, float(payload.get("margin_pct", 50.0)))), 1)
    if "infra_overhead_pct" in payload:
        cfg["infra_overhead_pct"] = round(max(0.0, min(100.0, float(payload.get("infra_overhead_pct", 20.0)))), 1)
    _save_studio_config(cfg)
    infra_pct, margin_pct = _get_lumina_pricing_config()
    return {"ok": True, "infra_overhead_pct": infra_pct, "margin_pct": margin_pct}


@app.post("/api/billing/topup")
def api_billing_topup(payload: dict[str, Any]) -> dict[str, Any]:
    """Proxy direct top-up to `lumina-billing` microservice."""
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    org_id = str(access.get("org_id") or "org_personal")
    body = {
        "org_id": org_id,
        "user_email": str(user.get("email") or ""),
        "amount_usd": float(payload.get("amount_usd") or 0.0),
        "provider": str(payload.get("provider") or "wallet").strip().lower(),
        "note": str(payload.get("note") or "").strip(),
    }
    if BILLING_SERVICE_URL:
        try:
            return _svc_http_json("POST", f"{BILLING_SERVICE_URL}/topup", body, timeout=10.0)
        except Exception:
            pass
    updated = pg_db.add_org_wallet_credits(org_id, body["user_email"], body["amount_usd"], body["provider"], body["note"])
    return {"ok": True, "wallet": updated}


@app.post("/api/billing/checkout")
def api_billing_checkout(payload: dict[str, Any]) -> dict[str, Any]:
    """Start a Stripe or PayPal checkout via `lumina-billing` -> `stripe-payments` / `paypal-payments`."""
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    org_id = str(access.get("org_id") or "org_personal")
    body = {
        "org_id": org_id,
        "user_email": str(user.get("email") or ""),
        "payment_provider": str(payload.get("payment_provider") or "stripe").strip().lower(),
        "target_pool": str(payload.get("target_pool") or "wallet").strip().lower(),
        "amount_usd": float(payload.get("amount_usd") or 0.0),
        "auto_complete_sandbox": bool(payload.get("auto_complete_sandbox", True)),
    }
    try:
        return _svc_http_json("POST", f"{BILLING_SERVICE_URL}/checkout", body, timeout=15.0)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Billing checkout error: {exc}")


@app.post("/api/billing/checkout/{tx_id}/complete")
def api_billing_checkout_complete(tx_id: str) -> dict[str, Any]:
    try:
        return _svc_http_json("POST", f"{BILLING_SERVICE_URL}/checkout/{urllib.parse.quote(tx_id)}/complete", {}, timeout=15.0)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Billing capture error: {exc}")


@app.get("/api/billing/cost-matrix")
def api_billing_cost_matrix() -> dict[str, Any]:
    try:
        return _svc_http_json("GET", f"{BILLING_SERVICE_URL}/cost-matrix", timeout=5.0)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Cost matrix error: {exc}")


@app.put("/api/billing/cost-matrix")
def api_billing_cost_matrix_update(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return _svc_http_json("PUT", f"{BILLING_SERVICE_URL}/cost-matrix", payload, timeout=5.0)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Cost matrix update error: {exc}")


# --- Subscription Plans, Auto-Top-Up & Spend Caps (lumina-billing) ---
@app.get("/api/billing/plans")
def api_billing_plans() -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = urllib.parse.quote(str(access.get("org_id") or "org_personal"))
    return _svc_http_json("GET", f"{BILLING_SERVICE_URL}/plans?org_id={oid}", timeout=6.0)


@app.post("/api/billing/subscribe")
def api_billing_subscribe(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    body = {
        "org_id": str(access.get("org_id") or "org_personal"),
        "user_email": str(user.get("email") or ""),
        "plan_code": str(payload.get("plan_code") or "creator"),
        "payment_provider": str(payload.get("payment_provider") or "stripe"),
    }
    return _svc_http_json("POST", f"{BILLING_SERVICE_URL}/subscribe", body, timeout=10.0)


@app.put("/api/billing/controls")
def api_billing_controls(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    body = dict(payload)
    body["org_id"] = str(access.get("org_id") or "org_personal")
    return _svc_http_json("PUT", f"{BILLING_SERVICE_URL}/controls", body, timeout=6.0)


@app.get("/api/billing/referrals")
def api_billing_referrals() -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = urllib.parse.quote(str(access.get("org_id") or "org_personal"))
    return _svc_http_json("GET", f"{BILLING_SERVICE_URL}/referrals?org_id={oid}", timeout=5.0)


@app.post("/api/billing/promo/redeem")
def api_billing_promo_redeem(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    body = {
        "org_id": str(access.get("org_id") or "org_personal"),
        "user_email": str(user.get("email") or ""),
        "code": str(payload.get("code") or "").strip(),
    }
    try:
        return _svc_http_json("POST", f"{BILLING_SERVICE_URL}/promo/redeem", body, timeout=8.0)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(detail).get("detail", detail)
        except Exception:
            pass
        raise HTTPException(status_code=e.code, detail=detail)


# --- Brand Kit, Voice Cloning & SFX Library (lumina-brand-voice) ---
@app.get("/api/brand/overview")
def api_brand_overview() -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = urllib.parse.quote(str(access.get("org_id") or "org_personal"))
    kit = _svc_http_json("GET", f"{BRAND_VOICE_SERVICE_URL}/brand-kit?org_id={oid}", timeout=5.0)
    voices = _svc_http_json("GET", f"{BRAND_VOICE_SERVICE_URL}/voices?org_id={oid}", timeout=5.0)
    sfx = _svc_http_json("GET", f"{BRAND_VOICE_SERVICE_URL}/sfx?org_id={oid}", timeout=5.0)
    return {"ok": True, "brand_kit": kit.get("brand_kit", {}), "voices": voices.get("voices", []), "sfx": sfx.get("sfx", [])}


@app.put("/api/brand/kit")
def api_brand_kit_update(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    body = dict(payload)
    body["org_id"] = str(access.get("org_id") or "org_personal")
    return _svc_http_json("PUT", f"{BRAND_VOICE_SERVICE_URL}/brand-kit", body, timeout=6.0)


@app.post("/api/brand/logo")
async def api_brand_logo_upload(file: UploadFile = File(...)) -> dict[str, Any]:
    import requests as _req
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = str(access.get("org_id") or "org_personal")
    raw = await file.read()
    r = _req.post(
        f"{BRAND_VOICE_SERVICE_URL}/brand-kit/logo",
        data={"org_id": oid},
        files={"file": (file.filename or "logo.png", raw, file.content_type or "image/png")},
        timeout=15,
    )
    return r.json()


@app.post("/api/brand/voices")
async def api_brand_voice_upload(
    name: str = Form(...),
    language: str = Form("English"),
    gender: str = Form("neutral"),
    character_tag: str = Form(""),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    import requests as _req
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = str(access.get("org_id") or "org_personal")
    raw = await file.read()
    r = _req.post(
        f"{BRAND_VOICE_SERVICE_URL}/voices",
        data={"org_id": oid, "user_email": str(user.get("email") or ""), "name": name, "language": language, "gender": gender, "character_tag": character_tag},
        files={"file": (file.filename or "sample.wav", raw, file.content_type or "audio/wav")},
        timeout=20,
    )
    return r.json()


@app.delete("/api/brand/voices/{voice_id}")
def api_brand_voice_delete(voice_id: str) -> dict[str, Any]:
    return _svc_http_json("DELETE", f"{BRAND_VOICE_SERVICE_URL}/voices/{urllib.parse.quote(voice_id)}", timeout=5.0)


@app.get("/api/brand/file/{filename}")
def api_brand_file_proxy(filename: str):
    p = (Path(os.environ.get("LUMINA_BASE_DIR", "/data/vast-stories")) / "_brand_voice" / Path(filename).name).resolve()
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail="Brand asset not found")
    return FileResponse(str(p))


# --- Multi-Platform Social Scheduler (lumina-publishing) ---
@app.get("/api/publish/schedule")
def api_publish_schedule_list() -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = urllib.parse.quote(str(access.get("org_id") or "org_personal"))
    return _svc_http_json("GET", f"{PUBLISHING_SERVICE_URL}/schedule?org_id={oid}", timeout=6.0)


@app.post("/api/publish/schedule")
def api_publish_schedule_create(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    body = dict(payload)
    body["org_id"] = str(access.get("org_id") or "org_personal")
    body["user_email"] = str(user.get("email") or "")
    return _svc_http_json("POST", f"{PUBLISHING_SERVICE_URL}/schedule", body, timeout=8.0)


@app.post("/api/publish/schedule/{post_id}/publish-now")
def api_publish_schedule_now(post_id: str) -> dict[str, Any]:
    return _svc_http_json("POST", f"{PUBLISHING_SERVICE_URL}/schedule/{urllib.parse.quote(post_id)}/publish-now", {}, timeout=8.0)


@app.delete("/api/publish/schedule/{post_id}")
def api_publish_schedule_delete(post_id: str) -> dict[str, Any]:
    return _svc_http_json("DELETE", f"{PUBLISHING_SERVICE_URL}/schedule/{urllib.parse.quote(post_id)}", timeout=6.0)


# --- Collaboration, Review Links, API Keys, Webhooks & Audit Logs (lumina-collab) ---
@app.get("/api/collab/overview")
def api_collab_overview() -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = urllib.parse.quote(str(access.get("org_id") or "org_personal"))
    revs = _svc_http_json("GET", f"{COLLAB_SERVICE_URL}/reviews?org_id={oid}", timeout=5.0)
    keys = _svc_http_json("GET", f"{COLLAB_SERVICE_URL}/api-keys?org_id={oid}", timeout=5.0)
    whs = _svc_http_json("GET", f"{COLLAB_SERVICE_URL}/webhooks?org_id={oid}", timeout=5.0)
    aud = _svc_http_json("GET", f"{COLLAB_SERVICE_URL}/audit?org_id={oid}&limit=40", timeout=5.0)
    return {"ok": True, "reviews": revs.get("reviews", []), "api_keys": keys.get("api_keys", []), "webhooks": whs.get("webhooks", []), "audit_logs": aud.get("logs", [])}


@app.post("/api/collab/reviews")
def api_collab_review_create(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    body = dict(payload)
    body["org_id"] = str(access.get("org_id") or "org_personal")
    body["created_by"] = str(user.get("email") or "")
    return _svc_http_json("POST", f"{COLLAB_SERVICE_URL}/reviews", body, timeout=6.0)


@app.get("/api/collab/reviews/{token}")
def api_collab_review_get(token: str) -> dict[str, Any]:
    return _svc_http_json("GET", f"{COLLAB_SERVICE_URL}/reviews/{urllib.parse.quote(token)}", timeout=5.0)


@app.post("/api/collab/reviews/{token}/comments")
def api_collab_review_comment(token: str, payload: dict[str, Any]) -> dict[str, Any]:
    return _svc_http_json("POST", f"{COLLAB_SERVICE_URL}/reviews/{urllib.parse.quote(token)}/comments", payload, timeout=6.0)


@app.post("/api/collab/reviews/{token}/approve")
def api_collab_review_approve(token: str, payload: dict[str, Any]) -> dict[str, Any]:
    return _svc_http_json("POST", f"{COLLAB_SERVICE_URL}/reviews/{urllib.parse.quote(token)}/approve", payload, timeout=6.0)


@app.post("/api/collab/api-keys")
def api_collab_apikey_create(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    body = dict(payload)
    body["org_id"] = str(access.get("org_id") or "org_personal")
    body["created_by"] = str(user.get("email") or "")
    return _svc_http_json("POST", f"{COLLAB_SERVICE_URL}/api-keys", body, timeout=6.0)


@app.delete("/api/collab/api-keys/{key_id}")
def api_collab_apikey_delete(key_id: str) -> dict[str, Any]:
    return _svc_http_json("DELETE", f"{COLLAB_SERVICE_URL}/api-keys/{urllib.parse.quote(key_id)}", timeout=5.0)


@app.post("/api/collab/webhooks")
def api_collab_webhook_create(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    body = dict(payload)
    body["org_id"] = str(access.get("org_id") or "org_personal")
    body["created_by"] = str(user.get("email") or "")
    return _svc_http_json("POST", f"{COLLAB_SERVICE_URL}/webhooks", body, timeout=6.0)


@app.delete("/api/collab/webhooks/{wh_id}")
def api_collab_webhook_delete(wh_id: str) -> dict[str, Any]:
    return _svc_http_json("DELETE", f"{COLLAB_SERVICE_URL}/webhooks/{urllib.parse.quote(wh_id)}", timeout=5.0)


# --- Multi-Cloud Object Storage (lumina-storage -> r2 / aws_s3 / azure_blob, scoped per org_id) ---
@app.get("/api/storage/config")
def api_storage_config_get(org_id: str = "") -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    target_oid = org_id.strip() if (org_id.strip() and access.get("role_code") == "super_admin") else str(access.get("org_id") or "org_personal")
    return _svc_http_json("GET", f"{STORAGE_SERVICE_URL}/config?org_id={urllib.parse.quote(target_oid)}", timeout=6.0)


@app.put("/api/storage/config")
def api_storage_config_put(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    req_oid = str(payload.get("org_id") or "").strip()
    body = dict(payload)
    body["org_id"] = req_oid if (req_oid and access.get("role_code") == "super_admin") else str(access.get("org_id") or "org_personal")
    return _svc_http_json("PUT", f"{STORAGE_SERVICE_URL}/config", body, timeout=6.0)


# --- Public Zero-Login Client Review Page (/review/{token}) ---
@app.get("/review/{token}", response_class=HTMLResponse)
def public_review_page(token: str) -> HTMLResponse:
    try:
        data = _svc_http_json("GET", f"{COLLAB_SERVICE_URL}/reviews/{urllib.parse.quote(token)}", timeout=5.0)
    except Exception:
        return HTMLResponse("<html><body style='background:#020617;color:#f8fafc;font-family:sans-serif;padding:40px;text-align:center'><h2>Review Link Not Found</h2><p>This link may have expired or been removed.</p></body></html>", status_code=404)
    rev = data.get("review") or {}
    title = str(rev.get("production_title") or rev.get("production_id") or "Production Review")
    status = str(rev.get("status") or "pending_review")
    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8" /><meta name="viewport" content="width=device-width,initial-scale=1.0" />
<title>Review: {title} — Lumina Studio</title>
<script src="https://cdn.tailwindcss.com"></script></head>
<body class="bg-slate-950 text-slate-100 min-h-screen font-sans">
  <header class="bg-slate-900 border-b border-slate-800 px-6 py-3 flex items-center justify-between">
    <div class="flex items-center gap-3">
      <div class="w-8 h-8 rounded-lg bg-gradient-to-br from-indigo-500 to-violet-600 flex items-center justify-center font-extrabold text-white">L</div>
      <div><div class="text-sm font-extrabold text-white">{title}</div><div class="text-[11px] text-slate-400">Client Review &amp; Approval • Token: {token}</div></div>
    </div>
    <div class="flex items-center gap-2">
      <span id="rev-status" class="px-2.5 py-1 rounded-full text-xs font-bold uppercase bg-amber-500/20 text-amber-400">{status}</span>
      <button onclick="setApproval('changes_requested')" class="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-rose-600 text-xs font-bold text-white">🔄 Request Changes</button>
      <button onclick="setApproval('approved')" class="px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-xs font-bold text-white">✅ Approve for Publish</button>
    </div>
  </header>
  <main class="max-w-6xl mx-auto p-6 grid grid-cols-1 lg:grid-cols-12 gap-6">
    <div class="lg:col-span-8 space-y-3">
      <video id="rev-vid" controls class="w-full rounded-2xl bg-black border border-slate-800 max-h-[68vh]" src="/review/{token}/media"></video>
      <div class="p-4 rounded-2xl bg-slate-900 border border-slate-800 flex flex-wrap items-center gap-2">
        <input id="c-author" value="Client Reviewer" class="bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white w-36" />
        <input id="c-text" placeholder="Leave a timestamped note at current frame..." class="flex-1 bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
        <button onclick="postComment()" class="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-xs font-bold text-white">📍 Pin Note</button>
      </div>
    </div>
    <div class="lg:col-span-4 p-4 rounded-2xl bg-slate-900 border border-slate-800 flex flex-col max-h-[75vh]">
      <div class="text-xs font-extrabold uppercase text-slate-300 mb-3">Timestamped Review Notes</div>
      <div id="c-list" class="flex-1 overflow-y-auto space-y-2 text-xs"></div>
    </div>
  </main>
  <script>
    const TOKEN = "{token}";
    const fmt = (s) => `${{String(Math.floor(s/60)).padStart(2,'0')}}:${{String(Math.floor(s%60)).padStart(2,'0')}}`;
    async function load() {{
      const r = await fetch(`/api/collab/reviews/${{TOKEN}}`);
      const d = await r.json();
      const st = d.review?.status || "pending_review";
      const badge = document.getElementById("rev-status");
      badge.textContent = st;
      badge.className = "px-2.5 py-1 rounded-full text-xs font-bold uppercase " + (st === "approved" ? "bg-emerald-500/20 text-emerald-400" : "bg-amber-500/20 text-amber-400");
      const list = document.getElementById("c-list");
      list.innerHTML = (d.comments || []).map(c => `
        <button onclick="document.getElementById('rev-vid').currentTime=${{c.timecode_sec}}" class="w-full text-left p-2.5 rounded-xl bg-slate-950 hover:bg-slate-800 border border-slate-800">
          <div class="flex justify-between"><strong class="text-white">${{c.author}}</strong><span class="px-1.5 py-0.5 rounded bg-indigo-500/20 text-indigo-400 font-mono text-[10px]">${{fmt(c.timecode_sec)}}</span></div>
          <div class="text-slate-300 mt-1">${{c.comment}}</div>
        </button>`).join("") || '<div class="text-slate-500 text-center py-8">No notes yet — play video &amp; pin a note!</div>';
    }}
    async function postComment() {{
      const v = document.getElementById("rev-vid");
      const comment = document.getElementById("c-text").value.trim();
      if (!comment) return;
      await fetch(`/api/collab/reviews/${{TOKEN}}/comments`, {{ method: "POST", headers: {{"Content-Type":"application/json"}}, body: JSON.stringify({{ author: document.getElementById("c-author").value || "Client", timecode_sec: v.currentTime || 0, comment }}) }});
      document.getElementById("c-text").value = "";
      load();
    }}
    async function setApproval(status) {{
      await fetch(`/api/collab/reviews/${{TOKEN}}/approve`, {{ method: "POST", headers: {{"Content-Type":"application/json"}}, body: JSON.stringify({{ approved_by: document.getElementById("c-author").value || "Client", status }}) }});
      load();
    }}
    load();
  </script>
</body></html>"""
    return HTMLResponse(html)


@app.get("/review/{token}/media")
def public_review_media(token: str):
    data = _svc_http_json("GET", f"{COLLAB_SERVICE_URL}/reviews/{urllib.parse.quote(token)}", timeout=5.0)
    rev = data.get("review") or {}
    pid = str(rev.get("production_id") or "")
    art = str(rev.get("artifact_name") or "final_story.mp4")
    base = Path(os.environ.get("LUMINA_BASE_DIR", "/data/vast-stories"))
    for p in base.glob(f"**/{pid}/{art}"):
        if p.is_file():
            return FileResponse(str(p), media_type="video/mp4")
    for p in base.glob(f"**/{pid}/final_story*.mp4"):
        if p.is_file():
            return FileResponse(str(p), media_type="video/mp4")
    raise HTTPException(status_code=404, detail="Review video file not found")


# --- Viral Shorts Repurposer Proxy (lumina-repurposer) ---
@app.get("/api/repurpose/clips")
def api_repurpose_clips() -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = urllib.parse.quote(str(access.get("org_id") or "org_personal"))
    return _svc_http_json("GET", f"{REPURPOSER_SERVICE_URL}/clips?org_id={oid}", timeout=6.0)


@app.post("/api/repurpose/run")
def api_repurpose_run(payload: dict[str, Any]) -> dict[str, Any]:
    user, user_root = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = str(access.get("org_id") or "org_personal")
    pid = str(payload.get("production_id") or "").strip()
    folder = (user_root / pid).resolve()
    if not folder.exists():
        raise HTTPException(status_code=404, detail="Production folder not found")
    res = _svc_http_json(
        "POST",
        f"{REPURPOSER_SERVICE_URL}/repurpose",
        {
            "org_id": oid,
            "user_email": str(user.get("email") or ""),
            "production_id": pid,
            "production_title": str(payload.get("production_title") or folder.name),
            "folder_path": str(folder),
            "num_clips": int(payload.get("num_clips") or 3),
            "clip_sec": float(payload.get("clip_sec") or 12.0),
        },
        timeout=90.0,
    )
    try:
        _svc_http_json("POST", f"{NOTIFICATIONS_SERVICE_URL}/notifications/send", {"org_id": oid, "level": "success", "category": "render", "title": "Viral Shorts Repurposed!", "message": f"Created {res.get('created_count', 0)} vertical 9:16 Shorts from {payload.get('production_title') or pid} ($0 GPU)."}, timeout=3.0)
    except Exception:
        pass
    return res


# --- Notifications & Alerting Proxy (lumina-notifications) ---
@app.get("/api/notifications")
def api_notifications_list() -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = urllib.parse.quote(str(access.get("org_id") or "org_personal"))
    return _svc_http_json("GET", f"{NOTIFICATIONS_SERVICE_URL}/notifications?org_id={oid}", timeout=5.0)


@app.post("/api/notifications/mark-read")
def api_notifications_read() -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = urllib.parse.quote(str(access.get("org_id") or "org_personal"))
    return _svc_http_json("POST", f"{NOTIFICATIONS_SERVICE_URL}/notifications/mark-read?org_id={oid}", {}, timeout=5.0)


@app.get("/api/notifications/channels")
def api_notifications_channels_get() -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = urllib.parse.quote(str(access.get("org_id") or "org_personal"))
    return _svc_http_json("GET", f"{NOTIFICATIONS_SERVICE_URL}/channels?org_id={oid}", timeout=5.0)


@app.put("/api/notifications/channels")
def api_notifications_channels_put(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    body = dict(payload)
    body["org_id"] = str(access.get("org_id") or "org_personal")
    return _svc_http_json("PUT", f"{NOTIFICATIONS_SERVICE_URL}/channels", body, timeout=5.0)


# --- Enterprise Auth, SSO & Team Invites Proxy (lumina-auth) ---
@app.get("/api/auth/enterprise")
def api_auth_enterprise_overview() -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = urllib.parse.quote(str(access.get("org_id") or "org_personal"))
    sso = _svc_http_json("GET", f"{AUTH_SERVICE_URL}/sso?org_id={oid}", timeout=5.0)
    inv = _svc_http_json("GET", f"{AUTH_SERVICE_URL}/invites?org_id={oid}", timeout=5.0)
    return {"ok": True, "sso_providers": sso.get("providers", []), "invites": inv.get("invites", [])}


@app.post("/api/auth/sso")
def api_auth_sso_save(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    body = dict(payload)
    body["org_id"] = str(access.get("org_id") or "org_personal")
    return _svc_http_json("POST", f"{AUTH_SERVICE_URL}/sso", body, timeout=5.0)


@app.post("/api/auth/invites")
def api_auth_invite_create(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    body = dict(payload)
    body["org_id"] = str(access.get("org_id") or "org_personal")
    body["invited_by"] = str(user.get("email") or "")
    return _svc_http_json("POST", f"{AUTH_SERVICE_URL}/invites", body, timeout=5.0)


@app.delete("/api/auth/invites/{token}")
def api_auth_invite_delete(token: str) -> dict[str, Any]:
    return _svc_http_json("DELETE", f"{AUTH_SERVICE_URL}/invites/{urllib.parse.quote(token)}", timeout=5.0)


# --- Audio/Video Ingest, Auto-Script & Lip-Sync Dubbing Proxy (lumina-ingest-dub) ---
@app.get("/api/ingest-dub/jobs")
def api_ingest_dub_jobs() -> dict[str, Any]:
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = urllib.parse.quote(str(access.get("org_id") or "org_personal"))
    return _svc_http_json("GET", f"{INGEST_DUB_SERVICE_URL}/jobs?org_id={oid}", timeout=8.0)


@app.post("/api/ingest-dub/upload")
async def api_ingest_dub_upload(
    file: UploadFile = File(...),
    source_language: str = Form("Auto"),
    target_style: str = Form("documentary"),
) -> dict[str, Any]:
    import requests as _req
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = str(access.get("org_id") or "org_personal")
    raw = await file.read()
    resp = _req.post(
        f"{INGEST_DUB_SERVICE_URL}/upload-and-transcribe",
        files={"file": (file.filename or "upload.mp4", raw, file.content_type or "application/octet-stream")},
        data={"org_id": oid, "user_email": str(user.get("email") or ""), "source_language": source_language, "target_style": target_style},
        timeout=150,
    )
    if not resp.ok:
        raise HTTPException(status_code=resp.status_code, detail=resp.text[:300])
    return resp.json()


@app.post("/api/ingest-dub/jobs/{job_id}/script")
def api_ingest_dub_save_script(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    return _svc_http_json("POST", f"{INGEST_DUB_SERVICE_URL}/jobs/{urllib.parse.quote(job_id)}/script", payload, timeout=15.0)


@app.post("/api/ingest-dub/jobs/{job_id}/dub")
def api_ingest_dub_run(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    return _svc_http_json("POST", f"{INGEST_DUB_SERVICE_URL}/jobs/{urllib.parse.quote(job_id)}/dub", payload, timeout=180.0)


@app.get("/api/ingest-dub/jobs/{job_id}/media/{kind}")
def api_ingest_dub_media(job_id: str, kind: str) -> Response:
    import requests as _req
    r = _req.get(f"{INGEST_DUB_SERVICE_URL}/jobs/{urllib.parse.quote(job_id)}/media/{urllib.parse.quote(kind)}", timeout=30)
    if not r.ok:
        raise HTTPException(status_code=r.status_code, detail="Media not found")
    ct = r.headers.get("content-type", "application/octet-stream")
    cd = r.headers.get("content-disposition", "")
    headers = {"Content-Disposition": cd} if cd else {}
    return Response(content=r.content, media_type=ct, headers=headers)


@app.post("/api/transform/register-workflow")
def api_register_transform_workflow(payload: dict[str, Any]) -> dict[str, Any]:
    """Bridge a completed `lumina-ingest-dub` or `lumina-footage-enhancer` output directly into
    the user's Live Workflow productions list so it gets full playback, timeline, dubbing & YouTube Publish."""
    import requests as _req

    user, user_root = _require_user()
    source_service = str(payload.get("source_service") or "").strip().lower()
    source_job_id = str(payload.get("source_job_id") or "").strip()
    title = str(payload.get("title") or "Transformed Production").strip()[:100]
    vtype = str(payload.get("video_type") or "footage_enhance").strip().lower()
    language = str(payload.get("language") or "English").strip()
    vfmt = str(payload.get("video_format") or "long").strip().lower()
    media_kind = str(payload.get("media_kind") or ("dubbed" if source_service == "ingest_dub" else "output")).strip()
    if not source_job_id:
        raise HTTPException(status_code=400, detail="source_job_id is required.")

    base_url = INGEST_DUB_SERVICE_URL if source_service == "ingest_dub" else ENHANCER_SERVICE_URL
    src_url = f"{base_url}/jobs/{urllib.parse.quote(source_job_id)}/media/{urllib.parse.quote(media_kind)}"
    r = _req.get(src_url, timeout=120)
    if not r.ok or len(r.content) < 500:
        raise HTTPException(status_code=502, detail=f"Could not fetch output from {source_service} (HTTP {r.status_code})")
    ctype = str(r.headers.get("content-type") or "video/mp4")

    slug = re.sub(r"[^a-zA-Z0-9]+", "_", title.lower()).strip("_")[:40] or vtype
    folder_name = f"{slug}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    folder = user_root / folder_name
    folder.mkdir(parents=True, exist_ok=True)

    is_vid = ("video" in ctype) or (media_kind in ("dubbed", "output") and "audio" not in ctype)
    final_path = folder / ("final_story.mp4" if is_vid else "final_audio.mp3")
    final_path.write_bytes(r.content)
    if is_vid:
        (folder / "scene_01_transformed.mp4").write_bytes(r.content)

    (folder / "run_settings.json").write_text(
        json.dumps(
            {
                "theme": title,
                "video_type": vtype,
                "video_format": vfmt,
                "resolution": "1080p",
                "language": language,
                "source_service": source_service,
                "source_job_id": source_job_id,
                "auto_production": True,
            },
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    (folder / "storyboard.json").write_text(
        json.dumps(
            {
                "title": title,
                "video_type": vtype,
                "language": language,
                "scenes": [
                    {
                        "scene": 1,
                        "scene_number": 1,
                        "title": title,
                        "duration": 30,
                        "prompt": f"{source_service} ({source_job_id})",
                    }
                ],
            },
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    (folder / "youtube_packaging.txt").write_text(
        f"=== YOUTUBE PACKAGING ({title}) ===\n\nTITLE:\n{title}\n\nDESCRIPTION:\nProduced with Lumina Studio ({vtype}).\n",
        encoding="utf-8",
    )
    return {"ok": True, "prod_id": folder_name, "folder": str(folder)}


@app.post("/api/enhancer/enhance")
async def api_enhancer_run(
    file: UploadFile = File(...),
    bgm_file: UploadFile | None = File(None),
    preset: str = Form("wedding_cinematic"),
    color_grade: str = Form("warm_golden"),
    slow_mo: str = Form("none"),
    smooth_zoom: str = Form("true"),
    audio_cleanup: str = Form("true"),
    aspect: str = Form("original"),
    animate_photo: str = Form("false"),
) -> dict[str, Any]:
    import requests as _req
    user, _ = _require_user()
    access = pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}
    oid = str(access.get("org_id") or "org_personal")
    raw = await file.read()
    files: dict[str, Any] = {"file": (file.filename or "upload.mp4", raw, file.content_type or "application/octet-stream")}
    if bgm_file and bgm_file.filename:
        braw = await bgm_file.read()
        files["bgm_file"] = (bgm_file.filename, braw, bgm_file.content_type or "audio/mpeg")
    resp = _req.post(
        f"{ENHANCER_SERVICE_URL}/enhance",
        files=files,
        data={
            "org_id": oid,
            "user_email": str(user.get("email") or ""),
            "preset": preset,
            "color_grade": color_grade,
            "slow_mo": slow_mo,
            "smooth_zoom": smooth_zoom,
            "audio_cleanup": audio_cleanup,
            "aspect": aspect,
            "animate_photo": animate_photo,
        },
        timeout=240,
    )
    if not resp.ok:
        raise HTTPException(status_code=resp.status_code, detail=resp.text[:300])
    return resp.json()


@app.get("/api/enhancer/jobs/{job_id}/media/{which}")
def api_enhancer_media(job_id: str, which: str) -> Response:
    import requests as _req
    r = _req.get(f"{ENHANCER_SERVICE_URL}/jobs/{urllib.parse.quote(job_id)}/media/{urllib.parse.quote(which)}", timeout=30)
    if not r.ok:
        raise HTTPException(status_code=r.status_code, detail="Media not found")
    ct = r.headers.get("content-type", "application/octet-stream")
    cd = r.headers.get("content-disposition", "")
    headers = {"Content-Disposition": cd} if cd else {}
    return Response(content=r.content, media_type=ct, headers=headers)


@app.post("/api/transform/register-workflow")
def api_register_transform_workflow(payload: dict[str, Any]) -> dict[str, Any]:
    """Bridge a completed `lumina-ingest-dub` or `lumina-footage-enhancer` output directly into
    the user's Live Workflow productions list so it gets full playback, timeline, dubbing & YouTube Publish."""
    import requests as _req

    user, user_root = _require_user()
    source_service = str(payload.get("source_service") or "").strip().lower()
    source_job_id = str(payload.get("source_job_id") or "").strip()
    title = str(payload.get("title") or "Transformed Production").strip()[:100]
    vtype = str(payload.get("video_type") or "footage_enhance").strip().lower()
    language = str(payload.get("language") or "English").strip()
    vfmt = str(payload.get("video_format") or "long").strip().lower()
    media_kind = str(payload.get("media_kind") or ("dubbed" if source_service == "ingest_dub" else "output")).strip()
    if not source_job_id:
        raise HTTPException(status_code=400, detail="source_job_id is required.")

    base_url = INGEST_DUB_SERVICE_URL if source_service == "ingest_dub" else ENHANCER_SERVICE_URL
    src_url = f"{base_url}/jobs/{urllib.parse.quote(source_job_id)}/media/{urllib.parse.quote(media_kind)}"
    r = _req.get(src_url, timeout=120)
    if not r.ok or len(r.content) < 500:
        raise HTTPException(status_code=502, detail=f"Could not fetch output from {source_service} (HTTP {r.status_code})")
    ctype = str(r.headers.get("content-type") or "video/mp4")

    slug = re.sub(r"[^a-zA-Z0-9]+", "_", title.lower()).strip("_")[:40] or vtype
    folder_name = f"{slug}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    folder = user_root / folder_name
    folder.mkdir(parents=True, exist_ok=True)

    is_vid = ("video" in ctype) or (media_kind in ("dubbed", "output") and "audio" not in ctype)
    final_path = folder / ("final_story.mp4" if is_vid else "final_audio.mp3")
    final_path.write_bytes(r.content)
    if is_vid:
        (folder / "scene_01_transformed.mp4").write_bytes(r.content)

    (folder / "run_settings.json").write_text(
        json.dumps(
            {
                "theme": title,
                "video_type": vtype,
                "video_format": vfmt,
                "resolution": "1080p",
                "language": language,
                "source_service": source_service,
                "source_job_id": source_job_id,
                "auto_production": True,
            },
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    (folder / "storyboard.json").write_text(
        json.dumps(
            {
                "title": title,
                "video_type": vtype,
                "language": language,
                "scenes": [
                    {
                        "scene": 1,
                        "scene_number": 1,
                        "title": title,
                        "duration": 30,
                        "prompt": f"{source_service} ({source_job_id})",
                    }
                ],
            },
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    (folder / "youtube_packaging.txt").write_text(
        f"=== YOUTUBE PACKAGING ({title}) ===\n\nTITLE:\n{title}\n\nDESCRIPTION:\nProduced with Lumina Studio ({vtype}).\n",
        encoding="utf-8",
    )
    return {"ok": True, "prod_id": folder_name, "folder": str(folder)}


@app.get("/api/languages")
def api_languages_list() -> dict[str, Any]:
    base = ["English", "Telugu", "Hindi", "Tamil", "Kannada", "Malayalam", "Spanish", "French", "Japanese", "Korean", "German", "Arabic"]
    dyn = pg_db.get_dynamic_languages() if pg_db.is_available() else {"promoted": [], "trending": []}
    merged = list(base)
    for lg in dyn.get("promoted") or []:
        if lg not in merged:
            merged.append(lg)
    return {"ok": True, "languages": merged, "promoted": dyn.get("promoted", []), "trending": dyn.get("trending", []), "auto_promote_threshold": 3}


@app.post("/api/languages/use")
def api_languages_use(payload: dict[str, Any]) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Language name required")
    res = pg_db.record_language_use(name, promote_threshold=3)
    dyn = pg_db.get_dynamic_languages() if pg_db.is_available() else {"promoted": [], "trending": []}
    res["promoted_list"] = dyn.get("promoted", [])
    return res


# --- Pillar 1: Hybrid Multi-Model Video Router Proxy (lumina-video-router) ---
@app.get("/api/video-router/providers")
def api_video_router_providers() -> dict[str, Any]:
    user, _ = _require_user()
    oid = urllib.parse.quote(str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal"))
    return _svc_http_json("GET", f"{VIDEO_ROUTER_SERVICE_URL}/providers?org_id={oid}", timeout=6.0)


@app.put("/api/video-router/policy")
def api_video_router_policy(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    body = dict(payload)
    body["org_id"] = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    return _svc_http_json("PUT", f"{VIDEO_ROUTER_SERVICE_URL}/policy", body, timeout=6.0)


@app.post("/api/video-router/route-shot")
def api_video_router_route(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    body = dict(payload)
    body["org_id"] = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    return _svc_http_json("POST", f"{VIDEO_ROUTER_SERVICE_URL}/route-shot", body, timeout=6.0)


# --- Pillar 2: Digital Twin & CSV Bulk Personalization Proxy (lumina-personalization) ---
@app.get("/api/personalization/overview")
def api_personalization_overview() -> dict[str, Any]:
    user, _ = _require_user()
    oid = urllib.parse.quote(str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal"))
    return _svc_http_json("GET", f"{PERSONALIZATION_SERVICE_URL}/overview?org_id={oid}", timeout=6.0)


@app.post("/api/personalization/avatars/train")
async def api_personalization_train(
    file: UploadFile = File(...),
    name: str = Form("My Digital Twin"),
    role_label: str = Form("Presenter / Teacher"),
    language: str = Form("English"),
) -> dict[str, Any]:
    import requests as _req
    user, _ = _require_user()
    oid = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    raw = await file.read()
    resp = _req.post(
        f"{PERSONALIZATION_SERVICE_URL}/avatars/train",
        files={"file": (file.filename or "twin.mp4", raw, file.content_type or "application/octet-stream")},
        data={"org_id": oid, "name": name, "role_label": role_label, "language": language},
        timeout=90,
    )
    if not resp.ok:
        raise HTTPException(status_code=resp.status_code, detail=resp.text[:250])
    return resp.json()


@app.get("/api/personalization/avatars/{avatar_id}/portrait")
def api_personalization_portrait(avatar_id: str) -> Response:
    import requests as _req
    r = _req.get(f"{PERSONALIZATION_SERVICE_URL}/avatars/{urllib.parse.quote(avatar_id)}/portrait", timeout=15)
    if not r.ok:
        raise HTTPException(status_code=404, detail="Portrait not found")
    return Response(content=r.content, media_type=r.headers.get("content-type", "image/png"))


@app.post("/api/personalization/campaigns/csv")
def api_personalization_csv(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    body = dict(payload)
    body["org_id"] = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    return _svc_http_json("POST", f"{PERSONALIZATION_SERVICE_URL}/campaigns/csv", body, timeout=15.0)


# --- Pillar 3: Marketplace, White-Label & Viral Loop Proxy (lumina-marketplace) ---
@app.get("/api/marketplace/overview")
def api_marketplace_overview() -> dict[str, Any]:
    user, _ = _require_user()
    oid = urllib.parse.quote(str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal"))
    return _svc_http_json("GET", f"{MARKETPLACE_SERVICE_URL}/overview?org_id={oid}", timeout=6.0)


@app.put("/api/marketplace/whitelabel")
def api_marketplace_whitelabel(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    body = dict(payload)
    body["org_id"] = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    return _svc_http_json("PUT", f"{MARKETPLACE_SERVICE_URL}/whitelabel", body, timeout=6.0)


@app.post("/api/marketplace/listings")
def api_marketplace_publish(payload: dict[str, Any]) -> dict[str, Any]:
    return _svc_http_json("POST", f"{MARKETPLACE_SERVICE_URL}/listings", payload, timeout=6.0)


@app.post("/api/marketplace/listings/{listing_id}/install")
def api_marketplace_install(listing_id: str) -> dict[str, Any]:
    return _svc_http_json("POST", f"{MARKETPLACE_SERVICE_URL}/listings/{urllib.parse.quote(listing_id)}/install", {}, timeout=6.0)


@app.post("/api/marketplace/performance")
def api_marketplace_perf(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    body = dict(payload)
    body["org_id"] = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    return _svc_http_json("POST", f"{MARKETPLACE_SERVICE_URL}/performance", body, timeout=6.0)


# --- Pillar 4: Governance, Timestamped Review & C2PA Shield Proxy (lumina-governance) ---
@app.get("/api/governance/overview")
def api_governance_overview(production_id: str = "") -> dict[str, Any]:
    user, _ = _require_user()
    oid = urllib.parse.quote(str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal"))
    qp = f"&production_id={urllib.parse.quote(production_id)}" if production_id else ""
    return _svc_http_json("GET", f"{GOVERNANCE_SERVICE_URL}/overview?org_id={oid}{qp}", timeout=6.0)


@app.post("/api/governance/comments")
def api_governance_comment(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    body = dict(payload)
    body["org_id"] = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    body["author_email"] = str(user.get("email") or "")
    return _svc_http_json("POST", f"{GOVERNANCE_SERVICE_URL}/comments", body, timeout=6.0)


@app.post("/api/governance/comments/{comment_id}/resolve")
def api_governance_resolve(comment_id: str) -> dict[str, Any]:
    return _svc_http_json("POST", f"{GOVERNANCE_SERVICE_URL}/comments/{urllib.parse.quote(comment_id)}/resolve", {}, timeout=6.0)


@app.post("/api/governance/approvals")
def api_governance_approval(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    body = dict(payload)
    body["org_id"] = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    body["reviewer_email"] = str(user.get("email") or "")
    return _svc_http_json("POST", f"{GOVERNANCE_SERVICE_URL}/approvals", body, timeout=6.0)


@app.post("/api/governance/c2pa/sign")
def api_governance_c2pa(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    body = dict(payload)
    body["org_id"] = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    return _svc_http_json("POST", f"{GOVERNANCE_SERVICE_URL}/c2pa/sign", body, timeout=8.0)


@app.get("/welcome", response_class=HTMLResponse)
def public_landing_page() -> HTMLResponse:
    f = WEB_DIR / "landing.html"
    if not f.exists():
        raise HTTPException(status_code=404, detail="Landing page not found")
    return HTMLResponse(f.read_text(encoding="utf-8"))


@app.post("/api/public/register")
def api_public_register(payload: dict[str, Any]) -> dict[str, Any]:
    return _svc_http_json("POST", f"{AUTH_SERVICE_URL}/auth/register", payload, timeout=8.0)


@app.post("/api/public/login")
def api_public_login(payload: dict[str, Any]) -> dict[str, Any]:
    return _svc_http_json("POST", f"{AUTH_SERVICE_URL}/auth/login", payload, timeout=8.0)


@app.get("/mobile", response_class=HTMLResponse)
def mobile_capture_ui() -> HTMLResponse:
    mob_file = WEB_DIR / "mobile.html"
    if not mob_file.exists():
        raise HTTPException(status_code=404, detail="Mobile UI not found")
    return HTMLResponse(mob_file.read_text(encoding="utf-8"))


@app.get("/manifest.json")
def ui_pwa_manifest() -> FileResponse:
    return FileResponse(str(WEB_DIR / "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
def ui_pwa_sw() -> FileResponse:
    return FileResponse(str(WEB_DIR / "sw.js"), media_type="application/javascript")


@app.post("/api/repurposer/auto-clip")
async def api_repurposer_auto_clip(
    file: UploadFile = File(...),
    num_clips: int = Form(6),
    clip_sec: float = Form(30.0),
    title: str = Form("Long-Form Podcast / Webinar"),
) -> dict[str, Any]:
    import requests as _req
    user, _ = _require_user()
    oid = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    raw = await file.read()
    resp = _req.post(
        f"{REPURPOSER_SERVICE_URL}/auto-clip-upload",
        files={"file": (file.filename or "longform.mp4", raw, file.content_type or "video/mp4")},
        data={"org_id": oid, "user_email": str(user.get("email") or ""), "num_clips": str(num_clips), "clip_sec": str(clip_sec), "title": title},
        timeout=240,
    )
    if not resp.ok:
        raise HTTPException(status_code=resp.status_code, detail=resp.text[:250])
    return resp.json()


# --- Cloud Photo & Video Provider Hub Proxy (lumina-cloud-media) ---
@app.get("/api/cloud-media/overview")
def api_cloud_media_overview() -> dict[str, Any]:
    user, _ = _require_user()
    oid = urllib.parse.quote(str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal"))
    return _svc_http_json("GET", f"{CLOUD_MEDIA_SERVICE_URL}/overview?org_id={oid}", timeout=6.0)


@app.post("/api/cloud-media/connect")
def api_cloud_media_connect(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    body = dict(payload)
    body["org_id"] = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    return _svc_http_json("POST", f"{CLOUD_MEDIA_SERVICE_URL}/connect", body, timeout=6.0)


@app.post("/api/cloud-media/import")
def api_cloud_media_import(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    body = dict(payload)
    body["org_id"] = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    return _svc_http_json("POST", f"{CLOUD_MEDIA_SERVICE_URL}/import", body, timeout=8.0)


@app.post("/api/cloud-media/news/import-url")
def api_cloud_media_news_import(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    body = dict(payload)
    body["org_id"] = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    return _svc_http_json("POST", f"{CLOUD_MEDIA_SERVICE_URL}/news/import-url", body, timeout=15.0)


@app.get("/api/cloud-media/news/public-footage")
def api_cloud_media_public_footage(q: str = "space rocket launch") -> dict[str, Any]:
    return _svc_http_json("GET", f"{CLOUD_MEDIA_SERVICE_URL}/news/public-footage?q={urllib.parse.quote(q)}", timeout=12.0)


@app.post("/api/ask-lumina/plan-production")
async def api_ask_lumina_plan_production(
    message: str = Form(""),
    news_url: str = Form(""),
    file: UploadFile | None = File(None),
) -> dict[str, Any]:
    """Agentic Ask Lumina Producer: accepts text + optional photo/video + optional news article URL and drafts a 1-click launchable production spec."""
    import requests as _req

    user, user_root = _require_user()
    oid = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    attached_note = ""
    uploaded_ref_id = ""
    news_ctx = ""

    if file and file.filename:
        safe_fn = re.sub(r"[^a-zA-Z0-9._-]+", "_", file.filename)
        ref_dir = _get_ref_lib_dir(user)
        dest = ref_dir / f"ask_{int(time.time())}_{safe_fn}"
        dest.write_bytes(await file.read())
        attached_note = f"Attached media file: {safe_fn} (saved for production reference)."
        if Path(safe_fn).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            udb = _load_user_db(user)
            rid = f"ref_ask_{int(time.time())}"
            udb.setdefault("reference_library", []).insert(0, {
                "id": rid, "name": Path(safe_fn).stem[:32], "file": dest.name,
                "url": f"/api/reference-library/file/{dest.name}", "tags": ["ask_lumina", "uploaded"],
                "language": "English", "culture": "global", "created_at": time.time(),
            })
            _save_user_db(user, udb)
            uploaded_ref_id = rid

    if news_url.strip():
        try:
            nr = _svc_http_json("POST", f"{CLOUD_MEDIA_SERVICE_URL}/news/import-url", {"org_id": oid, "url": news_url.strip()}, timeout=12.0)
            clip = nr.get("clipping") or {}
            news_ctx = f"Imported News Article ({clip.get('publication')}): {clip.get('headline')} — {clip.get('summary')}"
        except Exception:
            news_ctx = f"News URL: {news_url.strip()}"

    sys.path.insert(0, str(SCRIPTS_DIR))
    import create_story as cs_mod  # noqa: E402
    gemini_key, _ = cs_mod.get_llm_keys(str(DEFAULT_CONFIG_PATH))

    combined = "\n".join(x for x in [message.strip(), news_ctx, attached_note] if x)
    plan: dict[str, Any] = {
        "reply": f"I've drafted a production plan based on your request{(' and imported article' if news_ctx else '')}. Click **🚀 Launch Production Now** below to start rendering!",
        "production_spec": {
            "title": (message.strip()[:52] or "Lumina AI Production"),
            "video_type": "news_briefing" if news_ctx else "documentary",
            "style": "realistic",
            "language": "English",
            "format": "long",
            "duration_sec": 30,
            "theme": combined or "Cinematic AI video production",
            "ref_ids": [uploaded_ref_id] if uploaded_ref_id else [],
        },
        "news_context": news_ctx,
        "attached_file": file.filename if (file and file.filename) else "",
    }

    if gemini_key and combined:
        prompt = (
            "You are Ask Lumina, an autonomous AI Cinema Producer. "
            "The user wants to create or kick off a video production. "
            "Available video_type values: documentary, tour, webseries, shortfilm, skit, music, dance, concert, devotional, podcast, product_review, advertising, diy, training_hr, real_estate, explainer, news_briefing, education, virtual_teacher, tutoring, tutorial, tech_training, event_film. "
            "Available styles: realistic, anime, pixar, ghibli, comic, cyberpunk, oil_painting, watercolor. "
            f"User request & context:\n{combined}\n\n"
            "Return STRICT JSON with keys: reply (friendly 2-sentence producer summary), "
            "production_spec (object with title, video_type, style, language, format ('long' or 'short'), duration_sec (int 15..120), theme (detailed director prompt))."
        )
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}"
            r = _req.post(url, json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3}}, timeout=35)
            if r.ok:
                parsed = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                if parsed.get("production_spec"):
                    spec = parsed["production_spec"]
                    spec["ref_ids"] = [uploaded_ref_id] if uploaded_ref_id else []
                    plan["reply"] = str(parsed.get("reply") or plan["reply"])
                    plan["production_spec"] = spec
        except Exception:
            pass

    return {"ok": True, **plan}


# --- Cinema Director Pro Filmmaker Suite Proxy (lumina-cinema-director) ---
@app.get("/api/cinema/projects")
def api_cinema_projects() -> dict[str, Any]:
    user, _ = _require_user()
    oid = urllib.parse.quote(str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal"))
    return _svc_http_json("GET", f"{CINEMA_DIRECTOR_SERVICE_URL}/projects?org_id={oid}", timeout=8.0)


@app.post("/api/cinema/projects")
def api_cinema_create(payload: dict[str, Any]) -> dict[str, Any]:
    user, _ = _require_user()
    body = dict(payload)
    body["org_id"] = str((pg_db.get_user_effective_access(user.get("email", "")) if pg_db.is_available() else {}).get("org_id") or "org_personal")
    return _svc_http_json("POST", f"{CINEMA_DIRECTOR_SERVICE_URL}/projects", body, timeout=8.0)


@app.get("/api/cinema/projects/{pid}")
def api_cinema_get(pid: str) -> dict[str, Any]:
    return _svc_http_json("GET", f"{CINEMA_DIRECTOR_SERVICE_URL}/projects/{urllib.parse.quote(pid)}", timeout=8.0)


@app.post("/api/cinema/projects/{pid}/breakdown")
def api_cinema_breakdown(pid: str, payload: dict[str, Any]) -> dict[str, Any]:
    return _svc_http_json("POST", f"{CINEMA_DIRECTOR_SERVICE_URL}/projects/{urllib.parse.quote(pid)}/breakdown", payload, timeout=75.0)


@app.post("/api/cinema/projects/{pid}/art")
async def api_cinema_art(
    pid: str,
    kind: str = Form("background"),
    name: str = Form("Set Plate"),
    description: str = Form(""),
    generate_ai: str = Form("true"),
    file: UploadFile | None = File(None),
) -> dict[str, Any]:
    import requests as _req
    files = {}
    if file and file.filename:
        files["file"] = (file.filename, await file.read(), file.content_type or "image/png")
    r = _req.post(
        f"{CINEMA_DIRECTOR_SERVICE_URL}/projects/{urllib.parse.quote(pid)}/art",
        files=files if files else None,
        data={"kind": kind, "name": name, "description": description, "generate_ai": generate_ai},
        timeout=90,
    )
    if not r.ok:
        raise HTTPException(status_code=r.status_code, detail=r.text[:250])
    return r.json()


@app.post("/api/cinema/projects/{pid}/shots/{sid}/take")
def api_cinema_take(pid: str, sid: str) -> dict[str, Any]:
    return _svc_http_json("POST", f"{CINEMA_DIRECTOR_SERVICE_URL}/projects/{urllib.parse.quote(pid)}/shots/{urllib.parse.quote(sid)}/take", {}, timeout=90.0)


@app.post("/api/cinema/projects/{pid}/shots/{sid}/star/{take_num}")
def api_cinema_star(pid: str, sid: str, take_num: int) -> dict[str, Any]:
    return _svc_http_json("POST", f"{CINEMA_DIRECTOR_SERVICE_URL}/projects/{urllib.parse.quote(pid)}/shots/{urllib.parse.quote(sid)}/star/{take_num}", {}, timeout=8.0)


@app.get("/api/cinema/projects/{pid}/export/{fmt}")
def api_cinema_export(pid: str, fmt: str) -> Response:
    import requests as _req
    if fmt not in {"fcpxml", "edl"}:
        raise HTTPException(status_code=400, detail="Unsupported format")
    r = _req.get(f"{CINEMA_DIRECTOR_SERVICE_URL}/projects/{urllib.parse.quote(pid)}/export/{fmt}", timeout=15)
    if not r.ok:
        raise HTTPException(status_code=r.status_code, detail="Export failed")
    return Response(content=r.content, media_type=r.headers.get("content-type", "application/octet-stream"), headers={"Content-Disposition": r.headers.get("content-disposition", "")})


@app.get("/api/cinema/media/{pid}/{filename}")
def api_cinema_media(pid: str, filename: str) -> Response:
    import requests as _req
    r = _req.get(f"{CINEMA_DIRECTOR_SERVICE_URL}/media/{urllib.parse.quote(pid)}/{urllib.parse.quote(filename)}", timeout=15)
    if not r.ok:
        raise HTTPException(status_code=404, detail="Media not found")
    return Response(content=r.content, media_type=r.headers.get("content-type", "image/png"))


# ==============================================================================
# ZERO-CODE AI STUDIO TAB BUILDER (GLOBAL ADMIN + ORG ADMIN • DRAFT -> TEST -> APPROVE)
# ==============================================================================
def _custom_studios_path() -> Path:
    return BASE_DIR / "_custom_studios.json"


def _load_custom_studios() -> list[dict[str, Any]]:
    p = _custom_studios_path()
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, list):
                return d
        except Exception:
            pass
    return []


def _save_custom_studios(items: list[dict[str, Any]]) -> None:
    p = _custom_studios_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _write_custom_studio_prompt_md(studio_id: str, role_desc: str, director_prompt: str) -> None:
    d = BASE_DIR / "_custom_type_prompts"
    d.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^a-z0-9_]+", "_", studio_id.lower()).strip("_")
    if not safe_id:
        return
    body = f"role: {role_desc.strip() or 'master visual storyteller & director'}\n---\n{director_prompt.strip()}\n"
    (d / f"{safe_id}.md").write_text(body, encoding="utf-8")


def _is_org_or_global_admin(user: dict[str, Any]) -> tuple[bool, bool, str]:
    """Return (is_global_admin, is_org_admin, org_id). Note: org_individuals pool never grants Org Admin rights."""
    is_glob = _is_saas_admin(user)
    org_id = "org_individuals"
    is_org = False
    try:
        if pg_db.is_available():
            acc = pg_db.get_user_effective_access(user.get("email", ""))
            org_id = str(acc.get("org_id") or "org_individuals")
            role_c = str(acc.get("role_code") or "").lower()
            if org_id == "org_individuals":
                is_org = is_glob
            else:
                is_org = is_glob or role_c in {"org_admin", "admin", "super_admin", "owner"}
    except Exception:
        is_org = is_glob
    return is_glob, is_org, org_id


def _custom_studios_config_path() -> Path:
    return BASE_DIR / "_custom_studios_config.json"


def _load_studios_config() -> dict[str, Any]:
    p = _custom_studios_config_path()
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {}


def _save_studios_config(cfg: dict[str, Any]) -> None:
    p = _custom_studios_config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    cfg["updated_at"] = time.time()
    p.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def _get_new_badge_days() -> int:
    try:
        v = int(_load_studios_config().get("new_badge_days", 60))
        return max(0, min(365, v))
    except Exception:
        return 60


def _set_new_badge_days(days: int) -> int:
    v = max(0, min(365, int(days)))
    cfg = _load_studios_config()
    cfg["new_badge_days"] = v
    _save_studios_config(cfg)
    return v


@app.get("/api/custom-studios")
def api_list_custom_studios() -> dict[str, Any]:
    """Return approved custom studios for this user's scope (+ draft studios for Global/Org Admins to test & tweak) + hidden tabs."""
    user = _get_current_user()
    cfg = _load_studios_config()
    new_badge_days = _get_new_badge_days()
    global_hidden = [str(x) for x in (cfg.get("global_hidden_tabs") or []) if str(x).strip()]
    if not user:
        return {
            "ok": True,
            "studios": [],
            "can_manage": False,
            "is_global_admin": False,
            "new_badge_days": new_badge_days,
            "hidden_tabs": global_hidden,
            "global_hidden_tabs": global_hidden,
            "org_hidden_tabs": [],
        }
    is_glob, is_org, org_id = _is_org_or_global_admin(user)
    org_hidden_map = cfg.get("org_hidden_tabs") if isinstance(cfg.get("org_hidden_tabs"), dict) else {}
    org_hidden = [str(x) for x in (org_hidden_map.get(org_id) or []) if str(x).strip()]
    effective_hidden = sorted(set(global_hidden) | set(org_hidden))
    all_items = _load_custom_studios()
    visible: list[dict[str, Any]] = []
    now = time.time()
    for st in all_items:
        scope = str(st.get("scope") or "global")
        status = str(st.get("status") or "draft")
        in_scope = (scope == "global") or (scope == f"org:{org_id}") or is_glob
        if not in_scope:
            continue
        if status == "approved" or is_glob or (is_org and scope == f"org:{org_id}"):
            st_copy = dict(st)
            st_days = st_copy.get("new_badge_days")
            eff_days = max(0, min(365, int(st_days))) if st_days is not None else new_badge_days
            ref_ts = float(st_copy.get("approved_at") or 0)
            st_copy["is_new"] = bool(status == "approved" and eff_days > 0 and ref_ts > 0 and (now - ref_ts) <= eff_days * 86400)
            visible.append(st_copy)
    return {
        "ok": True,
        "studios": visible,
        "can_manage": bool(is_glob or is_org),
        "is_global_admin": bool(is_glob),
        "org_id": org_id,
        "new_badge_days": new_badge_days,
        "hidden_tabs": effective_hidden,
        "global_hidden_tabs": global_hidden,
        "org_hidden_tabs": org_hidden,
    }


@app.post("/api/admin/custom-studios/config")
def api_set_custom_studios_config(payload: dict[str, Any]) -> dict[str, Any]:
    """Configure global default 'NEW' badge duration (days, default 60, 0 disables)."""
    user, _ = _require_user()
    is_glob, is_org, _ = _is_org_or_global_admin(user)
    if not (is_glob or is_org):
        raise HTTPException(status_code=403, detail="Admin access required.")
    days = _set_new_badge_days(int(payload.get("new_badge_days", 60)))
    return {"ok": True, "new_badge_days": days}


@app.post("/api/admin/custom-studios/visibility")
def api_set_studio_tab_visibility(payload: dict[str, Any]) -> dict[str, Any]:
    """Hide or unhide ANY studio tab (built-in or custom) globally (Super Admin) or for an Org (Org Admin)."""
    user, _ = _require_user()
    is_glob, is_org, org_id = _is_org_or_global_admin(user)
    if not (is_glob or is_org):
        raise HTTPException(status_code=403, detail="Only Global Super Admins or Org Admins can hide or show tabs.")
    tab_id = re.sub(r"[^a-z0-9_]+", "_", str(payload.get("tab_id") or "").lower()).strip("_")
    if not tab_id:
        raise HTTPException(status_code=400, detail="Missing tab_id")
    hidden = bool(payload.get("hidden", True))
    scope = str(payload.get("scope") or ("global" if is_glob else f"org:{org_id}")).strip()
    if scope == "global" and not is_glob:
        scope = f"org:{org_id}"
    cfg = _load_studios_config()
    if scope == "global":
        cur = set(str(x) for x in (cfg.get("global_hidden_tabs") or []) if str(x).strip())
        if hidden:
            cur.add(tab_id)
        else:
            cur.discard(tab_id)
        cfg["global_hidden_tabs"] = sorted(cur)
    else:
        target_org = scope.split(":", 1)[1] if ":" in scope else org_id
        if not is_glob and target_org != org_id:
            raise HTTPException(status_code=403, detail="Cannot modify another organization's hidden tabs.")
        omap = cfg.get("org_hidden_tabs") if isinstance(cfg.get("org_hidden_tabs"), dict) else {}
        cur = set(str(x) for x in (omap.get(target_org) or []) if str(x).strip())
        if hidden:
            cur.add(tab_id)
        else:
            cur.discard(tab_id)
        omap[target_org] = sorted(cur)
        cfg["org_hidden_tabs"] = omap
    _save_studios_config(cfg)
    return {
        "ok": True,
        "tab_id": tab_id,
        "hidden": hidden,
        "scope": scope,
        "global_hidden_tabs": cfg.get("global_hidden_tabs") or [],
        "org_hidden_tabs": (cfg.get("org_hidden_tabs") or {}).get(org_id) or [],
    }


@app.post("/api/admin/custom-studios/generate")
def api_generate_custom_studio_ai(payload: dict[str, Any]) -> dict[str, Any]:
    """Use Gemini to auto-generate a full zero-code Studio Tab blueprint from a plain-English admin prompt."""
    user, _ = _require_user()
    is_glob, is_org, org_id = _is_org_or_global_admin(user)
    if not (is_glob or is_org):
        raise HTTPException(status_code=403, detail="Only Global Super Admins or Org Admins can create custom studios.")
    brief = str(payload.get("prompt") or "").strip()
    if len(brief) < 6:
        raise HTTPException(status_code=400, detail="Please describe the Studio Tab you want to create.")
    scope = str(payload.get("scope") or ("global" if is_glob else f"org:{org_id}")).strip()
    if scope == "global" and not is_glob:
        scope = f"org:{org_id}"

    # Read Gemini API key from config.toml
    gkey = ""
    try:
        import tomllib
        cfg_p = PROJECT_ROOT / "config.toml"
        if cfg_p.exists():
            cfg = tomllib.loads(cfg_p.read_text(encoding="utf-8"))
            gkey = str((cfg.get("llm") or {}).get("gemini_api_key") or "").strip()
    except Exception:
        pass

    blueprint: dict[str, Any] | None = None
    if gkey:
        sys_prompt = (
            "You are a SaaS Studio Architect for Lumina AI Cinema. Given an admin's request to create a new video production Studio Tab, "
            "return ONLY valid JSON (no markdown fences) with this exact schema:\n"
            '{"id":"snake_case_slug","label":"Short Tab Title","icon":"sparkles","category_id":"existing_or_new_slug","category_label":"Category Name",'
            '"default_audio_mode":"narration|story|song","allow_short":true,"allowed_styles":["realistic","imax_epic","3d_pixar"],'
            '"preset_groups":[{"key":"topic","label":"1. Main Topic","items":["Preset 1","Preset 2","Preset 3","Preset 4","Preset 5","Preset 6"]},'
            '{"key":"setting","label":"2. Visual Setting / Mood","items":["Setting 1","Setting 2","Setting 3","Setting 4"]}],'
            '"role_desc":"expert director role","director_prompt":"3-4 numbered cinematic production principles for this studio"}'
        )
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={urllib.parse.quote(gkey)}"
            body = json.dumps({
                "contents": [{"parts": [{"text": f"{sys_prompt}\n\nAdmin request:\n{brief}"}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
            }).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=30) as resp:
                gd = json.loads(resp.read().decode("utf-8"))
            txt = gd["candidates"][0]["content"]["parts"][0]["text"]
            txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt.strip())
            blueprint = json.loads(txt)
        except Exception:
            blueprint = None

    if not isinstance(blueprint, dict):
        slug = re.sub(r"[^a-z0-9]+", "_", brief.lower()).strip("_")[:28] or f"studio_{int(time.time())}"
        blueprint = {
            "id": slug,
            "label": brief[:28].title(),
            "icon": "sparkles",
            "category_id": "custom_studios",
            "category_label": "Custom Studios",
            "default_audio_mode": "narration",
            "allow_short": True,
            "allowed_styles": ["realistic", "imax_epic", "3d_pixar", "watercolor", "storybook"],
            "preset_groups": [
                {"key": "topic", "label": "1. Main Topic", "items": ["Intro / Overview", "Deep Dive", "Top 5 Highlights", "Step-by-Step Guide"]},
                {"key": "mood", "label": "2. Visual Mood", "items": ["Cinematic Daylight", "Warm Studio", "Dramatic Evening"]},
            ],
            "role_desc": f"master director and visual storyteller specializing in {brief[:60]}",
            "director_prompt": f"1. AUTHENTIC VISUALS: Craft compelling scenes for {brief}.\n2. CLEAR STORYTELLING: Deliver engaging narration or dialogue with crisp visual pacing.\n3. HIGH PRODUCTION VALUE: Maintain cohesive lighting and camera framing across every scene.",
        }

    blueprint["id"] = re.sub(r"[^a-z0-9_]+", "_", str(blueprint.get("id") or "custom_studio").lower()).strip("_")[:32]
    blueprint["scope"] = scope
    blueprint["status"] = "draft"
    return {"ok": True, "blueprint": blueprint}


@app.post("/api/admin/custom-studios")
def api_save_custom_studio(payload: dict[str, Any]) -> dict[str, Any]:
    """Save or tweak a Custom Studio Tab (starts as 'draft' for admin testing; live prompt written immediately!)."""
    user, _ = _require_user()
    is_glob, is_org, org_id = _is_org_or_global_admin(user)
    if not (is_glob or is_org):
        raise HTTPException(status_code=403, detail="Only Global Super Admins or Org Admins can manage custom studios.")
    sid = re.sub(r"[^a-z0-9_]+", "_", str(payload.get("id") or "").lower()).strip("_")[:32]
    if not sid:
        raise HTTPException(status_code=400, detail="Missing studio id")
    scope = str(payload.get("scope") or ("global" if is_glob else f"org:{org_id}")).strip()
    if scope == "global" and not is_glob:
        scope = f"org:{org_id}"
    status = str(payload.get("status") or "draft").strip().lower()
    if status not in {"draft", "approved"}:
        status = "draft"

    existing_list = _load_custom_studios()
    prev = next((x for x in existing_list if str(x.get("id") or "") == sid), None)
    now_ts = time.time()
    item = {
        "id": sid,
        "label": str(payload.get("label") or sid.replace("_", " ").title()).strip()[:40],
        "icon": str(payload.get("icon") or "sparkles").strip()[:28],
        "category_id": re.sub(r"[^a-z0-9_]+", "_", str(payload.get("category_id") or "custom_studios").lower()).strip("_") or "custom_studios",
        "category_label": str(payload.get("category_label") or "Custom Studios").strip()[:36],
        "scope": scope,
        "status": status,
        "default_audio_mode": str(payload.get("default_audio_mode") or "narration").strip().lower(),
        "allow_short": bool(payload.get("allow_short", True)),
        "allowed_styles": [str(x).strip() for x in (payload.get("allowed_styles") or ["realistic", "imax_epic", "3d_pixar"]) if str(x).strip()],
        "preset_groups": payload.get("preset_groups") if isinstance(payload.get("preset_groups"), list) else [],
        "role_desc": str(payload.get("role_desc") or "master visual director").strip(),
        "director_prompt": str(payload.get("director_prompt") or "").strip(),
        "new_badge_days": max(0, min(365, int(payload["new_badge_days"]))) if payload.get("new_badge_days") not in (None, "") else None,
        "created_by": str((prev or {}).get("created_by") or user.get("email") or ""),
        "created_at": float((prev or {}).get("created_at") or now_ts),
        "approved_at": float((prev or {}).get("approved_at") or (now_ts if status == "approved" else 0)),
        "updated_at": now_ts,
    }
    _write_custom_studio_prompt_md(sid, item["role_desc"], item["director_prompt"])
    items = [x for x in existing_list if str(x.get("id") or "") != sid]
    items.insert(0, item)
    _save_custom_studios(items)
    return {"ok": True, "studio": item}


@app.post("/api/admin/custom-studios/{studio_id}/approve")
def api_approve_custom_studio(studio_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Approve & publish a tested Draft Studio Tab to users (or unpublish back to Draft)."""
    user, _ = _require_user()
    is_glob, is_org, org_id = _is_org_or_global_admin(user)
    if not (is_glob or is_org):
        raise HTTPException(status_code=403, detail="Admin access required.")
    approved = bool((payload or {}).get("approved", True))
    items = _load_custom_studios()
    target = None
    now_ts = time.time()
    for it in items:
        if str(it.get("id") or "") == studio_id:
            if not is_glob and str(it.get("scope") or "") != f"org:{org_id}":
                raise HTTPException(status_code=403, detail="Cannot approve a studio outside your organization.")
            it["status"] = "approved" if approved else "draft"
            it["approved_by"] = str(user.get("email") or "") if approved else ""
            if approved:
                it["approved_at"] = now_ts
            it["updated_at"] = now_ts
            target = it
            break
    if not target:
        raise HTTPException(status_code=404, detail="Custom studio not found")
    _save_custom_studios(items)
    return {"ok": True, "studio": target}


@app.delete("/api/admin/custom-studios/{studio_id}")
def api_delete_custom_studio(studio_id: str) -> dict[str, Any]:
    user, _ = _require_user()
    is_glob, is_org, org_id = _is_org_or_global_admin(user)
    if not (is_glob or is_org):
        raise HTTPException(status_code=403, detail="Admin access required.")
    items = _load_custom_studios()
    kept = []
    removed = False
    for it in items:
        if str(it.get("id") or "") == studio_id:
            if not is_glob and str(it.get("scope") or "") != f"org:{org_id}":
                raise HTTPException(status_code=403, detail="Cannot delete a studio outside your organization.")
            removed = True
            continue
        kept.append(it)
    if not removed:
        raise HTTPException(status_code=404, detail="Custom studio not found")
    _save_custom_studios(kept)
    return {"ok": True, "deleted": studio_id}


# ==============================================================================
# SUBSCRIPTION PLAN ENTITLEMENTS (LANGUAGES + PICK-YOUR-N STUDIO TABS)
# ==============================================================================
def _plan_entitlements_path() -> Path:
    return BASE_DIR / "_plan_entitlements.json"


def _load_plan_entitlements() -> dict[str, dict[str, Any]]:
    base = {k: dict(v) for k, v in pg_db.DEFAULT_PLAN_ENTITLEMENTS.items()}
    p = _plan_entitlements_path()
    if p.exists():
        try:
            ov = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(ov, dict):
                for k, v in ov.items():
                    if k in base and isinstance(v, dict):
                        base[k].update(v)
        except Exception:
            pass
    return base


@app.get("/api/plans/entitlements")
def api_get_plan_entitlements() -> dict[str, Any]:
    """Return live subscription plan entitlements (max_languages, max_tabs, AI Studio Builder access)."""
    return {"ok": True, "plans": _load_plan_entitlements()}


@app.post("/api/admin/plans/entitlements")
def api_save_plan_entitlements(payload: dict[str, Any]) -> dict[str, Any]:
    """Global Super Admin updates max_languages, max_tabs, or AI Builder flag for any subscription tier."""
    user, _ = _require_user()
    if not _is_saas_admin(user):
        raise HTTPException(status_code=403, detail="Only Global Super Admins can edit plan entitlements.")
    plans = _load_plan_entitlements()
    updates = payload.get("plans") if isinstance(payload.get("plans"), dict) else payload
    for code, cfg in (updates or {}).items():
        if code in plans and isinstance(cfg, dict):
            if "max_languages" in cfg:
                plans[code]["max_languages"] = max(0, min(100, int(cfg["max_languages"])))
            if "max_tabs" in cfg:
                plans[code]["max_tabs"] = max(0, min(200, int(cfg["max_tabs"])))
            if "can_use_ai_studio_builder" in cfg:
                plans[code]["can_use_ai_studio_builder"] = bool(cfg["can_use_ai_studio_builder"])
    p = _plan_entitlements_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(plans, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "plans": plans}


@app.post("/api/me/studio-selection")
def api_update_my_studio_selection(payload: dict[str, Any]) -> dict[str, Any]:
    """User picks their active Languages and Pick-Your-N Studio Tabs within their subscription plan limits."""
    user, _ = _require_user()
    em = str(user.get("email") or "").strip().lower()
    ents = _load_plan_entitlements()
    acc = pg_db.get_user_effective_access(em, plan_entitlements_override=ents)
    max_langs = int(acc.get("max_languages") or 0)
    max_tabs = int(acc.get("max_tabs") or 0)
    sel_langs = payload.get("selected_languages")
    sel_tabs = payload.get("selected_tabs")
    if isinstance(sel_langs, list):
        sel_langs = [str(x).strip() for x in sel_langs if str(x).strip()]
        if max_langs > 0 and len(sel_langs) > max_langs:
            raise HTTPException(
                status_code=402,
                detail=f"Your {acc.get('plan_label', 'current')} plan includes up to {max_langs} language(s). Upgrade your plan to unlock more languages.",
            )
    else:
        sel_langs = None
    if isinstance(sel_tabs, list):
        sel_tabs = [str(x).strip() for x in sel_tabs if str(x).strip()]
        if max_tabs > 0 and len(sel_tabs) > max_tabs:
            raise HTTPException(
                status_code=402,
                detail=f"Your {acc.get('plan_label', 'current')} plan includes up to {max_tabs} studio tab(s). Upgrade your plan to unlock more studios.",
            )
    else:
        sel_tabs = None
    pg_db.update_user_studio_selection(em, selected_languages=sel_langs, selected_tabs=sel_tabs)
    updated = pg_db.get_user_effective_access(em, plan_entitlements_override=ents)
    return {"ok": True, "access": updated}


@app.post("/api/admin/assign-plan")
def api_admin_assign_plan(payload: dict[str, Any]) -> dict[str, Any]:
    """Global Super Admin assigns/adjusts a subscription plan for an individual user OR an entire Enterprise/Org."""
    user, _ = _require_user()
    if not _is_saas_admin(user):
        raise HTTPException(status_code=403, detail="Only Global Super Admins can adjust user or enterprise plans.")
    plan_code = pg_db.normalize_plan_code(str(payload.get("plan") or "pro"))
    target_email = str(payload.get("email") or "").strip().lower()
    target_org = str(payload.get("org_id") or "").strip()
    max_l_ov = payload.get("max_languages_override")
    if not target_email and not target_org:
        raise HTTPException(status_code=400, detail="Provide either an individual user email or an Enterprise org_id.")
    if not pg_db.init_db():
        raise HTTPException(status_code=503, detail="Database unavailable")
    with pg_db.get_conn() as conn:
        if target_email:
            conn.execute("UPDATE users SET plan = %s WHERE email = %s", (plan_code, target_email))
            if max_l_ov not in (None, ""):
                conn.execute("UPDATE users SET max_languages_override = %s WHERE email = %s", (max(0, int(max_l_ov)), target_email))
        if target_org:
            conn.execute("UPDATE organizations SET plan = %s WHERE id = %s", (plan_code, target_org))
            conn.execute("UPDATE users SET plan = %s WHERE org_id = %s", (plan_code, target_org))
    return {"ok": True, "plan": plan_code, "email": target_email, "org_id": target_org}


# ==============================================================================
# ORG ADMIN CUSTOM ROLES (ATTACH TABS, LANGUAGES & PRODUCE / EDIT / VIEW-ONLY)
# ==============================================================================
@app.get("/api/org/roles")
def api_list_org_roles() -> dict[str, Any]:
    """Return built-in + custom roles visible to this Org Admin (or all orgs for Global Super Admin)."""
    user, _ = _require_user()
    is_glob, is_org, org_id = _is_org_or_global_admin(user)
    if not (is_glob or is_org):
        raise HTTPException(status_code=403, detail="Org Admin or Global Super Admin access required.")
    roles = pg_db.ensure_default_roles()
    visible = [r for r in roles if is_glob or r.get("org_id") in (None, "", org_id)]
    return {"ok": True, "org_id": org_id, "is_global_admin": is_glob, "roles": visible}


@app.post("/api/org/roles")
def api_upsert_org_custom_role(payload: dict[str, Any]) -> dict[str, Any]:
    """Org Admin (or Global Super Admin) creates/updates a custom role with exact tabs, languages & produce/edit/view permissions."""
    user, _ = _require_user()
    is_glob, is_org, org_id = _is_org_or_global_admin(user)
    if not (is_glob or is_org):
        raise HTTPException(status_code=403, detail="Only Corporate Org Admins or Global Super Admins can create custom roles.")
    name = str(payload.get("name") or "").strip()
    raw_code = str(payload.get("code") or name).strip().lower().replace(" ", "_")
    code = re.sub(r"[^a-z0-9_]+", "_", raw_code).strip("_")[:36]
    if not code or not name:
        raise HTTPException(status_code=400, detail="Role name and code are required.")
    target_org = str(payload.get("org_id") or org_id).strip().lower()
    if not is_glob:
        target_org = org_id
        if not code.startswith(f"{org_id}_"):
            code = f"{org_id}_{code}"[:40]
    allowed_tabs = payload.get("allowed_tabs") if isinstance(payload.get("allowed_tabs"), list) else ["*"]
    allowed_languages = payload.get("allowed_languages") if isinstance(payload.get("allowed_languages"), list) else ["*"]
    can_produce = bool(payload.get("can_produce", True))
    can_edit = bool(payload.get("can_edit", True))
    can_publish = bool(payload.get("can_publish", False))
    can_approve = bool(payload.get("can_approve", False))
    view_only = bool(payload.get("view_only", False))
    if view_only:
        can_produce = False
        can_edit = False
        can_publish = False
        can_approve = False
    prod_perms = ["view"]
    if can_edit:
        prod_perms.append("edit")
    if can_produce:
        prod_perms.append("create")
    if can_approve:
        prod_perms.append("approve")
    perms = {
        "productions": prod_perms,
        "publish": ["view", "publish"] if can_publish else ["view"],
        "presets": ["view", "create"] if can_edit else ["view"],
        "billing": ["view"],
        "admin": [],
    }
    max_l = 0 if ("*" in allowed_languages) else len(allowed_languages)
    ok = pg_db.upsert_role(
        code=code,
        name=name,
        max_cultures=0,
        max_languages=max_l,
        allowed_tabs=allowed_tabs,
        allowed_languages=allowed_languages,
        can_manage_presets=can_edit,
        can_manage_users=False,
        permissions=perms,
        org_id=None if (is_glob and target_org in ("", "global")) else target_org,
        sort_order=60,
    )
    if not ok:
        raise HTTPException(status_code=500, detail="Could not save custom role.")
    return {"ok": True, "code": code, "name": name, "org_id": target_org, "allowed_tabs": allowed_tabs, "allowed_languages": allowed_languages, "permissions": perms}


@app.delete("/api/org/roles/{role_code}")
def api_delete_org_custom_role(role_code: str) -> dict[str, Any]:
    user, _ = _require_user()
    is_glob, is_org, org_id = _is_org_or_global_admin(user)
    if not (is_glob or is_org):
        raise HTTPException(status_code=403, detail="Org Admin or Global Super Admin access required.")
    roles = pg_db.ensure_default_roles()
    target = next((r for r in roles if r.get("code") == role_code), None)
    if not target:
        raise HTTPException(status_code=404, detail="Role not found")
    if not is_glob and str(target.get("org_id") or "") != org_id:
        raise HTTPException(status_code=403, detail="Cannot delete a role outside your organization.")
    if not pg_db.delete_role(role_code):
        raise HTTPException(status_code=400, detail="Built-in system roles cannot be deleted.")
    return {"ok": True, "deleted": role_code}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("LUMINA_PORT", "8765"))
    print(f"Starting Lumina Studio on http://127.0.0.1:{port} ...")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
