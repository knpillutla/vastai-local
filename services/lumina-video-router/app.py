#!/usr/bin/env python3
"""Lumina Studio — Hybrid Multi-Model Video Router & Start->End Keyframe Control (`lumina-video-router`, port 8786)."""

from __future__ import annotations

import json
import os
import uuid
from typing import Any

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="Lumina Hybrid Multi-Model Video Router", version="1.0.0")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

VIDEO_PROVIDERS = [
    {"id": "vast_ltx", "name": "Vast.ai Local GPU (LTX-2.5)", "tier": "budget", "cost_per_sec_usd": 0.008, "credits_per_5s": 4, "max_res": "1080p", "supports_end_frame": True, "best_for": "High-volume B-roll, documentaries, landscapes, unlimited local runs"},
    {"id": "hailuo", "name": "MiniMax Hailuo 02", "tier": "balanced", "cost_per_sec_usd": 0.045, "credits_per_5s": 22, "max_res": "1080p", "supports_end_frame": True, "best_for": "Expressive character motion, dynamic lighting, social reels"},
    {"id": "kling2", "name": "Kling 2.0 Master", "tier": "balanced", "cost_per_sec_usd": 0.070, "credits_per_5s": 35, "max_res": "1080p", "supports_end_frame": True, "best_for": "Complex human action, martial arts, realistic hand/object physics"},
    {"id": "runway_gen4", "name": "Runway Gen-4 Turbo", "tier": "cinema_max", "cost_per_sec_usd": 0.095, "credits_per_5s": 48, "max_res": "4K", "supports_end_frame": True, "best_for": "Commercial ads, camera-path control, cinematic drama"},
    {"id": "veo3", "name": "Google Veo 3", "tier": "cinema_max", "cost_per_sec_usd": 0.120, "credits_per_5s": 60, "max_res": "4K", "supports_end_frame": True, "best_for": "Hero talking/action shots, native audio-visual realism, flagship trailers"},
]


def _conn() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def _init_db() -> None:
    if not DATABASE_URL:
        return
    with _conn() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS org_video_router_policy (
                org_id TEXT PRIMARY KEY,
                mode TEXT NOT NULL DEFAULT 'balanced',
                default_provider TEXT NOT NULL DEFAULT 'vast_ltx',
                hero_provider TEXT NOT NULL DEFAULT 'veo3',
                allow_cloud_burst BOOLEAN NOT NULL DEFAULT TRUE,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS keyframe_transitions (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL DEFAULT 'org_personal',
                production_id TEXT NOT NULL DEFAULT '',
                scene_num INTEGER NOT NULL DEFAULT 1,
                start_frame_url TEXT NOT NULL DEFAULT '',
                end_frame_url TEXT NOT NULL DEFAULT '',
                camera_motion TEXT NOT NULL DEFAULT 'Smooth push-in',
                provider_id TEXT NOT NULL DEFAULT 'vast_ltx',
                duration_sec DOUBLE PRECISION NOT NULL DEFAULT 5.0,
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
    return {"ok": True, "service": "lumina-video-router", "providers_count": len(VIDEO_PROVIDERS)}


@app.get("/providers")
def list_providers(org_id: str = "org_personal") -> dict[str, Any]:
    policy = {"org_id": org_id, "mode": "balanced", "default_provider": "vast_ltx", "hero_provider": "veo3", "allow_cloud_burst": True}
    transitions: list[dict[str, Any]] = []
    if DATABASE_URL:
        with _conn() as c:
            row = c.execute("SELECT * FROM org_video_router_policy WHERE org_id = %s", (org_id,)).fetchone()
            if row:
                policy = dict(row)
            trows = c.execute("SELECT * FROM keyframe_transitions WHERE org_id = %s ORDER BY created_at DESC LIMIT 20", (org_id,)).fetchall()
            transitions = [dict(r) for r in trows]
    return {"ok": True, "providers": VIDEO_PROVIDERS, "policy": policy, "transitions": transitions}


class PolicyBody(BaseModel):
    org_id: str = "org_personal"
    mode: str = "balanced"
    default_provider: str = "vast_ltx"
    hero_provider: str = "veo3"
    allow_cloud_burst: bool = True


@app.put("/policy")
def save_policy(body: PolicyBody) -> dict[str, Any]:
    with _conn() as c:
        c.execute(
            """
            INSERT INTO org_video_router_policy (org_id, mode, default_provider, hero_provider, allow_cloud_burst, updated_at)
            VALUES (%s, %s, %s, %s, %s, NOW())
            ON CONFLICT (org_id) DO UPDATE SET
                mode = EXCLUDED.mode, default_provider = EXCLUDED.default_provider,
                hero_provider = EXCLUDED.hero_provider, allow_cloud_burst = EXCLUDED.allow_cloud_burst, updated_at = NOW()
            """,
            (body.org_id, body.mode, body.default_provider, body.hero_provider, body.allow_cloud_burst),
        )
        c.commit()
    return {"ok": True, "policy": body.model_dump()}


class RouteShotBody(BaseModel):
    org_id: str = "org_personal"
    shot_type: str = "broll"  # broll | hero_action | talking_head | commercial
    duration_sec: float = 5.0
    override_provider: str = ""


@app.post("/route-shot")
def route_shot(body: RouteShotBody) -> dict[str, Any]:
    pol = {"mode": "balanced", "default_provider": "vast_ltx", "hero_provider": "veo3", "allow_cloud_burst": True}
    if DATABASE_URL:
        with _conn() as c:
            row = c.execute("SELECT * FROM org_video_router_policy WHERE org_id = %s", (body.org_id,)).fetchone()
            if row:
                pol = dict(row)
    chosen_id = body.override_provider or pol["default_provider"]
    if not body.override_provider:
        if pol["mode"] == "budget":
            chosen_id = "vast_ltx"
        elif pol["mode"] == "cinema_max":
            chosen_id = pol["hero_provider"]
        elif pol["mode"] == "balanced" and body.shot_type in {"hero_action", "commercial"} and pol["allow_cloud_burst"]:
            chosen_id = pol["hero_provider"]
        else:
            chosen_id = pol["default_provider"]
    prov = next((p for p in VIDEO_PROVIDERS if p["id"] == chosen_id), VIDEO_PROVIDERS[0])
    est_cost = round(prov["cost_per_sec_usd"] * body.duration_sec, 4)
    return {"ok": True, "selected_provider": prov, "est_cost_usd": est_cost, "est_credits": max(1, round(est_cost * 100))}


class TransitionBody(BaseModel):
    org_id: str = "org_personal"
    production_id: str = ""
    scene_num: int = 1
    start_frame_url: str = ""
    end_frame_url: str = ""
    camera_motion: str = "Smooth push-in"
    provider_id: str = "vast_ltx"
    duration_sec: float = 5.0


@app.post("/transitions")
def create_transition(body: TransitionBody) -> dict[str, Any]:
    tid = f"tr_{uuid.uuid4().hex[:10]}"
    with _conn() as c:
        c.execute(
            """
            INSERT INTO keyframe_transitions (id, org_id, production_id, scene_num, start_frame_url, end_frame_url, camera_motion, provider_id, duration_sec)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (tid, body.org_id, body.production_id, body.scene_num, body.start_frame_url, body.end_frame_url, body.camera_motion, body.provider_id, body.duration_sec),
        )
        c.commit()
    return {"ok": True, "id": tid, **body.model_dump()}
