#!/usr/bin/env python3
"""Lumina Studio — Analytics, FinOps Metering & ETA Benchmarks Microservice (`lumina-analytics`, port 8770).

Owns:
  - Per-clip / per-artifact usage metering (`artifact_usage_metrics`)
  - Stage ETA benchmarks (`stage_timing_history`)
  - Per-production cost rollups & end-to-end run telemetry (Images, Motion/Lipsync, Music, TTS, LLM, Assembly, Publishing)
  - Event ingestion endpoint (`POST /events/usage`) for workers & GPU provisioners
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from contextlib import contextmanager
from datetime import timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="Lumina Analytics & Metering Service", version="1.0.0")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
GPU_PROVISIONER_URL = os.environ.get("GPU_PROVISIONER_URL", "http://lumina-gpu-provisioner:8767").strip().rstrip("/")

UNIT_COSTS = {
    "fal_zimage_per_img_usd": 0.008,
    "gemini_flash_per_img_usd": 0.039,
    "gemini_llm_per_run_usd": 0.015,
    "suno_per_track_usd": 0.050,
}

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS artifact_usage_metrics (
    id TEXT PRIMARY KEY,
    production_id TEXT NOT NULL,
    user_email TEXT NOT NULL DEFAULT '',
    artifact_name TEXT NOT NULL,
    scene_number INTEGER,
    model_type TEXT NOT NULL DEFAULT 'motion',
    model_name TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    gpu_type TEXT NOT NULL DEFAULT '',
    purpose TEXT NOT NULL DEFAULT '',
    render_sec DOUBLE PRECISION NOT NULL DEFAULT 0,
    gpu_mins DOUBLE PRECISION NOT NULL DEFAULT 0,
    clip_duration_sec DOUBLE PRECISION NOT NULL DEFAULT 0,
    cost_per_sec_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
    total_cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
    ai_credits INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_artifact_usage_prod ON artifact_usage_metrics(production_id, model_type, scene_number);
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


def _live_gpu_rate() -> float:
    if GPU_PROVISIONER_URL:
        try:
            with urllib.request.urlopen(f"{GPU_PROVISIONER_URL}/workers", timeout=2.5) as resp:
                wd = json.loads(resp.read().decode("utf-8"))
                ws = wd.get("workers") or []
                if ws:
                    avg = sum(float(w.get("hourly_usd") or 0.576) for w in ws) / len(ws)
                    if avg > 0:
                        return round(avg, 3)
        except Exception:
            pass
    return 0.576


class UsageEventReq(BaseModel):
    production_id: str
    user_email: str = ""
    artifact_name: str
    scene_number: int | None = None
    model_type: str = "motion"
    model_name: str = ""
    provider: str = ""
    gpu_type: str = ""
    purpose: str = ""
    render_sec: float = 0.0
    clip_duration_sec: float = 0.0
    total_cost_usd: float = 0.0


@app.on_event("startup")
def _on_startup() -> None:
    _init_db()


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-analytics", "db_configured": bool(DATABASE_URL)}


@app.post("/events/usage")
def ingest_usage_event(ev: UsageEventReq) -> dict[str, Any]:
    if not _init_db():
        return {"ok": False, "detail": "DB unavailable"}
    rid = f"{ev.production_id}:{ev.artifact_name}"
    gpu_mins = round(ev.render_sec / 60.0, 3) if ev.gpu_type and ev.gpu_type != "API" else 0.0
    c_sec = round(ev.total_cost_usd / ev.render_sec, 6) if ev.render_sec > 0 else 0.0
    credits = int(round(ev.total_cost_usd * 100))
    with _conn() as c:
        c.execute(
            """
            INSERT INTO artifact_usage_metrics (
                id, production_id, user_email, artifact_name, scene_number,
                model_type, model_name, provider, gpu_type, purpose,
                render_sec, gpu_mins, clip_duration_sec, cost_per_sec_usd,
                total_cost_usd, ai_credits, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (id) DO UPDATE SET
                render_sec = EXCLUDED.render_sec,
                gpu_mins = EXCLUDED.gpu_mins,
                cost_per_sec_usd = EXCLUDED.cost_per_sec_usd,
                total_cost_usd = EXCLUDED.total_cost_usd,
                ai_credits = EXCLUDED.ai_credits,
                updated_at = NOW()
            """,
            (
                rid, ev.production_id, ev.user_email, ev.artifact_name, ev.scene_number,
                ev.model_type, ev.model_name, ev.provider, ev.gpu_type, ev.purpose,
                round(ev.render_sec, 2), gpu_mins, round(ev.clip_duration_sec, 2),
                c_sec, round(ev.total_cost_usd, 4), credits,
            ),
        )
    return {"ok": True, "id": rid, "ai_credits": credits}


@app.get("/usage")
def get_usage(user_email: str = "", granularity: str = "daily") -> dict[str, Any]:
    """Return Hourly (24h), Daily (14d), or Weekly (8w) usage & AI credit spend from PostgreSQL."""
    gran = granularity.strip().lower()
    if gran not in ("hourly", "daily", "weekly"):
        gran = "daily"
    if not _init_db():
        return {"ok": False, "granularity": gran, "series": [], "by_type": [], "summary": {}}

    trunc_unit = "hour" if gran == "hourly" else ("week" if gran == "weekly" else "day")
    lookback = "24 hours" if gran == "hourly" else ("56 days" if gran == "weekly" else "14 days")
    em = user_email.strip().lower()

    with _conn() as c:
        # Query artifact_usage_metrics first; fall back to productions if artifact rows are sparse
        bucket_rows = c.execute(
            f"""
            SELECT date_trunc('{trunc_unit}', updated_at) AS bucket,
                   COUNT(*) AS artifacts,
                   COALESCE(SUM(gpu_mins), 0) AS gpu_mins,
                   COALESCE(SUM(total_cost_usd), 0) AS cost_usd,
                   COALESCE(SUM(ai_credits), 0) AS ai_credits
            FROM artifact_usage_metrics
            WHERE (%s = '' OR user_email = %s)
              AND updated_at >= NOW() - INTERVAL '{lookback}'
            GROUP BY 1
            ORDER BY 1 ASC
            """,
            (em, em),
        ).fetchall()

        if not bucket_rows:
            bucket_rows = c.execute(
                f"""
                SELECT date_trunc('{trunc_unit}', updated_at) AS bucket,
                       COALESCE(SUM(rendered_scenes), 0) AS artifacts,
                       COALESCE(SUM(process_sec) / 60.0, 0) AS gpu_mins,
                       COALESCE(SUM(total_cost_usd), 0) AS cost_usd,
                       COALESCE(ROUND(SUM(total_cost_usd) * 100), 0) AS ai_credits
                FROM productions
                WHERE (%s = '' OR user_email = %s)
                  AND updated_at >= NOW() - INTERVAL '{lookback}'
                GROUP BY 1
                ORDER BY 1 ASC
                """,
                (em, em),
            ).fetchall()

        type_rows = c.execute(
            f"""
            SELECT model_type,
                   COUNT(*) AS artifacts,
                   COALESCE(SUM(gpu_mins), 0) AS gpu_mins,
                   COALESCE(SUM(total_cost_usd), 0) AS cost_usd,
                   COALESCE(SUM(ai_credits), 0) AS ai_credits
            FROM artifact_usage_metrics
            WHERE (%s = '' OR user_email = %s)
              AND updated_at >= NOW() - INTERVAL '{lookback}'
            GROUP BY model_type
            ORDER BY cost_usd DESC
            """,
            (em, em),
        ).fetchall()

    series: list[dict[str, Any]] = []
    for r in bucket_rows:
        dt = r["bucket"]
        if dt:
            lbl = dt.strftime("%H:%M") if gran == "hourly" else (dt.strftime("Wk %b %d") if gran == "weekly" else dt.strftime("%b %d"))
            iso = dt.astimezone(timezone.utc).isoformat(timespec="seconds")
        else:
            lbl, iso = "N/A", ""
        series.append({
            "label": lbl,
            "bucket_iso": iso,
            "artifacts": int(r["artifacts"] or 0),
            "gpu_mins": round(float(r["gpu_mins"] or 0.0), 2),
            "cost_usd": round(float(r["cost_usd"] or 0.0), 4),
            "ai_credits": int(r["ai_credits"] or 0),
        })

    by_type = [
        {
            "model_type": str(r["model_type"] or "other"),
            "artifacts": int(r["artifacts"] or 0),
            "gpu_mins": round(float(r["gpu_mins"] or 0.0), 2),
            "cost_usd": round(float(r["cost_usd"] or 0.0), 4),
            "ai_credits": int(r["ai_credits"] or 0),
        }
        for r in type_rows
    ]

    total_usd = round(sum(x["cost_usd"] for x in series), 4)
    total_cr = int(sum(x["ai_credits"] for x in series))
    total_gpu_mins = round(sum(x["gpu_mins"] for x in series), 2)
    total_artifacts = int(sum(x["artifacts"] for x in series))

    return {
        "ok": True,
        "service": "lumina-analytics",
        "granularity": gran,
        "lookback": lookback,
        "series": series,
        "by_type": by_type,
        "summary": {
            "total_cost_usd": total_usd,
            "total_ai_credits": total_cr,
            "total_gpu_mins": total_gpu_mins,
            "total_artifacts": total_artifacts,
        },
    }


@app.get("/benchmarks")
def get_benchmarks(user_email: str = "") -> dict[str, Any]:
    gpu_hr_rate = _live_gpu_rate()
    if not _init_db():
        return {"ok": False, "rows": [], "production_costs": []}

    def _est_stage(stage_id: str, model_name: str, artifacts: int, sec: float) -> float:
        m = (model_name or "").lower()
        if stage_id == "pre_production":
            return UNIT_COSTS["gemini_llm_per_run_usd"]
        if stage_id == "audio_music":
            return UNIT_COSTS["suno_per_track_usd"]
        if stage_id == "tts_narration":
            return 0.0
        if stage_id == "visual_assets":
            unit = UNIT_COSTS["fal_zimage_per_img_usd"] if "fal" in m else UNIT_COSTS["gemini_flash_per_img_usd"] if "gemini" in m else 0.0
            return round(unit * max(1, artifacts), 4)
        if stage_id == "video_render":
            return round((sec / 3600.0) * gpu_hr_rate, 4)
        if stage_id == "total":
            img_c = (UNIT_COSTS["fal_zimage_per_img_usd"] if "fal" in m else UNIT_COSTS["gemini_flash_per_img_usd"] if "gemini" in m else 0.0) * max(1, artifacts)
            gpu_c = (sec / 3600.0) * gpu_hr_rate * 0.78
            return round(img_c + gpu_c + UNIT_COSTS["gemini_llm_per_run_usd"] + UNIT_COSTS["suno_per_track_usd"], 4)
        return 0.0

    with _conn() as c:
        st_rows = c.execute(
            """
            SELECT video_type, studio_mode, model_name, stage_id,
                   COUNT(*) AS samples, MAX(artifact_count) AS max_artifacts,
                   MAX(runtime_sec) AS max_runtime_sec, MAX(actual_sec) AS max_sec,
                   AVG(actual_sec) AS avg_sec,
                   MAX(CASE WHEN artifact_count > 0 THEN actual_sec / artifact_count ELSE NULL END) AS max_sec_per_artifact,
                   MAX(updated_at) AS last_updated
            FROM stage_timing_history
            WHERE actual_sec > 0
            GROUP BY video_type, studio_mode, model_name, stage_id
            ORDER BY video_type ASC, studio_mode ASC, stage_id ASC, model_name ASC
            """
        ).fetchall()

        em = user_email.strip().lower()
        prod_rows = c.execute(
            """
            SELECT p.id, p.rel_id, p.folder_path, p.title, p.video_type, p.status, p.resolution, p.languages,
                   p.runtime_sec, p.process_sec, p.scene_count, p.rendered_scenes, p.run_settings,
                   p.final_files, p.published, p.published_platforms,
                   p.total_cost_usd, p.cost_breakdown, p.updated_at,
                   COALESCE((
                       SELECT json_agg(json_build_object(
                           'channel_id', pr.channel_id,
                           'platform', pr.platform,
                           'video_file', pr.artifact_name,
                           'status', pr.privacy_status,
                           'remote_url', pr.external_url
                       ))
                       FROM publish_records pr WHERE pr.production_id = p.id
                   ), '[]'::json) AS publish_history
            FROM productions p
            WHERE (%s = '' OR p.user_email = %s)
            ORDER BY p.mtime DESC
            LIMIT 100
            """,
            (em, em),
        ).fetchall()

    rows: list[dict[str, Any]] = []
    for r in st_rows:
        item = {
            "video_type": r["video_type"],
            "studio_mode": r["studio_mode"],
            "model_name": r["model_name"] or "default",
            "stage_id": r["stage_id"],
            "samples": int(r["samples"] or 0),
            "max_artifacts": int(r["max_artifacts"] or 0),
            "max_runtime_sec": int(r["max_runtime_sec"] or 0),
            "max_sec": round(float(r["max_sec"] or 0), 1),
            "avg_sec": round(float(r["avg_sec"] or 0), 1),
            "max_sec_per_artifact": round(float(r["max_sec_per_artifact"]), 2) if r["max_sec_per_artifact"] is not None else None,
            "last_updated": r["last_updated"].astimezone(timezone.utc).isoformat(timespec="seconds") if r["last_updated"] else "",
        }
        item["est_cost_usd"] = round(_est_stage(item["stage_id"], item["model_name"], item["max_artifacts"], item["max_sec"]), 4)
        rows.append(item)

    gpu_cost_per_sec = round(gpu_hr_rate / 3600.0, 6)
    production_costs: list[dict[str, Any]] = []

    with _conn() as c:
        for p in prod_rows:
            rs = p["run_settings"] if isinstance(p["run_settings"], dict) else {}
            folder = Path(str(p["folder_path"] or ""))
            vtype = str(p["video_type"] or "skit").lower()
            res_lbl = str(p["resolution"] or rs.get("resolution") or "1080p")

            cast_cnt = env_cnt = kf_cnt = thumb_cnt = tts_cnt = music_cnt = map_cnt = 0
            if folder.exists() and folder.is_dir():
                cast_cnt = len(list(folder.glob("char_*_sheet.png")))
                env_cnt = len(list(folder.glob("env_*.png")))
                kf_cnt = len(list(folder.glob("scene_*_keyframe.png")))
                thumb_cnt = len(list(folder.glob("thumbnail*.png")))
                tts_cnt = len(list(folder.glob("scene_*_dialogue.mp3"))) + len(list(folder.glob("narration*.mp3")))
                music_cnt = len(list(folder.glob("song*.mp3"))) + len(list(folder.glob("bgm*.mp3")))
                map_cnt = len(list(folder.glob("map_*.mp4")))

            n_scenes = max(1, int(p["scene_count"] or 0))
            rendered = int(p["rendered_scenes"] or 0)
            total_imgs = (cast_cnt + env_cnt + kf_cnt + thumb_cnt) or (n_scenes + 2)
            img_model_raw = str(rs.get("image_model") or "gemini").lower()
            if "fal" in img_model_raw:
                img_model_label, img_provider, img_unit = "fal.ai Z-Image / FLUX", "fal.ai", UNIT_COSTS["fal_zimage_per_img_usd"]
            elif "flux" in img_model_raw:
                img_model_label, img_provider, img_unit = "FLUX.1 Dev (GPU)", "vast.ai", 0.012
            else:
                img_model_label, img_provider, img_unit = "Gemini 3.1 Flash Image", "google-gemini", UNIT_COSTS["gemini_flash_per_img_usd"]
            images_usd = round(total_imgs * img_unit, 4)

            uses_a2v = vtype in ("concert", "music_video", "dance", "skit", "shortfilm", "webseries")
            motion_model_label = f"LTX-2.5 {res_lbl} {'A2Vid (Lip-Sync)' if uses_a2v else 'I2V Cinema'}"
            proc_sec = float(p["process_sec"] or 0.0)
            motion_sec = round(proc_sec * 0.82 if rendered > 0 else 0.0, 1)
            motion_usd = round((motion_sec / 3600.0) * gpu_hr_rate, 4)

            has_music = music_cnt > 0 or bool(rs.get("suno", False))
            music_tracks = max(music_cnt, 1 if has_music else 0)
            music_model_label = "Suno AI Music" if has_music else "None"
            music_usd = round(UNIT_COSTS["suno_per_track_usd"] * (1 if has_music else 0), 4)

            tts_raw = str(rs.get("tts_engine") or rs.get("narrator") or "edge-tts").lower()
            if tts_cnt == 0 and vtype in ("concert", "music_video"):
                tts_model_label, tts_usd = "Skipped (Suno Vocals)", 0.0
            elif "gemini" in tts_raw:
                tts_model_label, tts_usd = "Gemini Studio TTS", round(max(1, tts_cnt) * 0.004, 4)
            else:
                tts_model_label, tts_usd = "Edge-TTS Neural (Free)", 0.0

            llm_calls = 2 + (1 if vtype in ("concert", "music_video") else 0) + (1 if vtype == "documentary" else 0)
            llm_usd = round(UNIT_COSTS["gemini_llm_per_run_usd"], 4)

            total_usd = round(motion_usd + images_usd + music_usd + tts_usd + llm_usd, 4)
            credits_used = int(round(total_usd * 100))
            assembled_files = list(p["final_files"] or []) if isinstance(p["final_files"], list) else []
            if not assembled_files and folder.exists() and folder.is_dir():
                assembled_files = [f.name for f in sorted(folder.glob("final_story*.mp4"))]
            pub_records = p["publish_history"] if isinstance(p["publish_history"], list) else []
            pub_platforms = p["published_platforms"] if isinstance(p["published_platforms"], list) else []

            # Fetch exact per-clip render_sec timings from artifacts
            t_rows = c.execute(
                "SELECT filename, render_sec FROM artifacts WHERE production_id = %s AND render_sec IS NOT NULL AND render_sec > 0",
                (p["id"],),
            ).fetchall()
            art_timings = {str(tr["filename"]): round(float(tr["render_sec"]), 2) for tr in t_rows}

            clip_rows: list[dict[str, Any]] = []

            def _add_clip(fname: str, snum: int | None, mtype: str, mname: str, prov: str, gpu: str, purp: str, rsec: float, cdur: float, cost: float) -> None:
                c_usd = round(float(cost), 4)
                c_sec = round(c_usd / rsec, 6) if rsec > 0 else (round(c_usd / cdur, 6) if cdur > 0 else 0.0)
                clip_rows.append({
                    "id": f"{p['id']}:{fname}",
                    "production_id": p["id"],
                    "user_email": em,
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
                avg_rsec = round(motion_sec / max(1, len(scene_mp4_files)), 1) if scene_mp4_files else 0.0
                avg_dur = round(float(p["runtime_sec"] or 30) / max(1, len(scene_mp4_files)), 1) if scene_mp4_files else 5.0
                for f in scene_mp4_files:
                    m_s = re.search(r"scene_0*(\d+)", f.name)
                    rsec = art_timings.get(f.name) or avg_rsec
                    _add_clip(
                        f.name, int(m_s.group(1)) if m_s else None,
                        "lipsync" if uses_a2v else "motion", motion_model_label, "vast.ai", "RTX 5090",
                        "scene_lipsync_video" if uses_a2v else "scene_motion_video", rsec, avg_dur, round(rsec * gpu_cost_per_sec, 4),
                    )
                for f in sorted(folder.glob("map_*.mp4")):
                    _add_clip(f.name, None, "motion", "FFmpeg GPS Map Animator", "local", "CPU", "map_transition", art_timings.get(f.name, 4.0), 3.0, 0.0)
                for f in sorted(list(folder.glob("song*.mp3")) + list(folder.glob("bgm*.mp3"))):
                    _add_clip(f.name, None, "music", "Suno AI Music", "suno", "API", "bgm_or_song", art_timings.get(f.name, 35.0), 0.0, round(music_usd / max(1, music_cnt), 4))
                for f in sorted(list(folder.glob("scene_*_dialogue.mp3")) + list(folder.glob("narration*.mp3"))):
                    m_s = re.search(r"scene_0*(\d+)", f.name)
                    _add_clip(f.name, int(m_s.group(1)) if m_s else None, "tts", tts_model_label, "edge-tts" if tts_usd == 0 else "google-gemini", "API", "voice_dialogue", art_timings.get(f.name, 2.0), 0.0, round(tts_usd / max(1, tts_cnt), 4))
                for fn in assembled_files:
                    _add_clip(fn, None, "assembly", "FFmpeg A/V-Locked Stitch", "local", "CPU", "final_assembly", 12.0, float(p["runtime_sec"] or 0), 0.0)

            breakdown = {
                "motion_usd": motion_usd, "gpu_usd": motion_usd, "images_usd": images_usd,
                "music_usd": music_usd, "tts_usd": tts_usd, "llm_usd": llm_usd,
                "assembly_usd": 0.0, "publish_usd": 0.0, "ai_credits": credits_used,
                "telemetry": {
                    "image_model": img_model_label, "total_images": total_imgs,
                    "image_purposes": {"cast_sheets": cast_cnt, "env_sets": env_cnt, "keyframes": kf_cnt or n_scenes, "thumbnails": thumb_cnt},
                    "motion_model": motion_model_label, "shots_produced": rendered, "shots_planned": n_scenes,
                    "map_clips": map_cnt, "motion_sec": motion_sec,
                    "music_model": music_model_label, "music_tracks": music_tracks,
                    "tts_model": tts_model_label, "tts_clips": tts_cnt,
                    "llm_model": "Gemini 2.5 Flash", "llm_calls": llm_calls,
                    "assembly_engine": "FFmpeg A/V-Locked Local ($0.00)",
                    "assembled_artifacts": assembled_files,
                    "published": bool(p["published"]),
                    "published_platforms": pub_platforms,
                    "publish_records": pub_records,
                },
            }
            production_costs.append({
                "id": p["id"], "rel_id": p["rel_id"], "title": p["title"],
                "video_type": p["video_type"], "status": p["status"],
                "runtime_sec": int(p["runtime_sec"] or 0), "process_sec": round(proc_sec, 1),
                "rendered_scenes": rendered, "scene_count": n_scenes,
                "total_cost_usd": total_usd, "ai_credits": credits_used,
                "cost_breakdown": breakdown, "clips": clip_rows,
                "updated_at": p["updated_at"].astimezone(timezone.utc).isoformat(timespec="seconds") if p.get("updated_at") else "",
            })

    return {
        "ok": True,
        "service": "lumina-analytics",
        "gpu_hourly_usd": gpu_hr_rate,
        "unit_costs": UNIT_COSTS,
        "total_combinations": len(rows),
        "total_samples": sum(r["samples"] for r in rows),
        "total_studio_cost_usd": round(sum(float(x["total_cost_usd"]) for x in production_costs), 2),
        "total_studio_credits": int(sum(int(x["ai_credits"]) for x in production_costs)),
        "production_costs": production_costs,
        "rows": rows,
    }


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8770"))
    uvicorn.run(app, host="0.0.0.0", port=port)
