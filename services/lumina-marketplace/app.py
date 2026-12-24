#!/usr/bin/env python3
"""Lumina Studio — White-Label Agency, Creator Marketplace & Post-Publish Viral Loop (`lumina-marketplace`, port 8788)."""

from __future__ import annotations

import os
import uuid
from typing import Any

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Lumina Marketplace, White-Label & Viral Loop", version="1.0.0")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

SEED_LISTINGS = [
    ("mkt_01", "Anime Opening Trailer Blueprint", "storyboard", "anime", "Lumina Creators", 50, "6-shot high-energy Makoto Shinkai anime opener with camera whip-pans and golden-hour climax."),
    ("mkt_02", "Pixar 3D Kids Story Pack", "storyboard", "pixar", "Lumina Creators", 40, "Warm 3D animated moral story structure with expressive character lighting and gentle narration pacing."),
    ("mkt_03", "High-Converting UGC Ad Blueprint", "template", "advertising", "Growth Studio", 30, "3-second pattern-interrupt hook + problem/agitate/solve + crisp product hero reveal for TikTok/Reels."),
    ("mkt_04", "Indian Royal Wedding LUT & Pacing", "lut", "event_film", "Desi Cinema Lab", 25, "Warm marigold & sandstone golden-hour color recipe + 0.5x slow-mo highlight beat sheet."),
    ("mkt_05", "Executive SaaS Launch Deck Video", "template", "explainer", "B2B Motion", 45, "Boardroom-ready 60s SaaS launch blueprint with pain-point intro, clean UI focus, and enterprise CTA."),
    ("mkt_06", "SAT / STEM Whiteboard Tutor Kit", "preset", "tutoring", "EduCraft", 0, "Free clean overhead whiteboard & step-by-step problem-solving structure for tutors and educators."),
    ("mkt_07", "Cinematic Light-Leak & Film Grain FX", "effect", "shortfilm", "CineFX Lab", 20, "Anamorphic 35mm lens flare, golden bokeh light leaks, and subtle Kodak grain overlay pack to mix into any video."),
    ("mkt_08", "Dynamic Camera Controls (Whip-Pan & Dolly)", "control", "advertising", "MotionPro", 35, "Reusable camera motion presets: FPV drone dive, orbital product spin, macro push-in, and smooth gimbal glide."),
    ("mkt_09", "Luxury E-Commerce Photoshoot Studio Pack", "photoshoot", "product_review", "StudioLux", 30, "Marble podium, sunlit linen, obsidian stone, and editorial studio lighting backdrops for instant product photoshoots & ads."),
    ("mkt_10", "Viral Ad Lower-Thirds & CTA Pack", "ad_pack", "advertising", "Growth Studio", 25, "High-converting flash-sale badges, animated star ratings, and split-screen before/after ad frames."),
]


def _conn() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def _init_db() -> None:
    if not DATABASE_URL:
        return
    with _conn() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS org_whitelabel_config (
                org_id TEXT PRIMARY KEY,
                agency_name TEXT NOT NULL DEFAULT 'Lumina Studio',
                custom_domain TEXT NOT NULL DEFAULT '',
                logo_url TEXT NOT NULL DEFAULT '',
                primary_color TEXT NOT NULL DEFAULT '#6366f1',
                client_markup_pct DOUBLE PRECISION NOT NULL DEFAULT 25.0,
                hide_lumina_badge BOOLEAN NOT NULL DEFAULT FALSE,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS marketplace_listings (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'template',
                studio_type TEXT NOT NULL DEFAULT 'shortfilm',
                creator_name TEXT NOT NULL DEFAULT 'Community Creator',
                price_credits INTEGER NOT NULL DEFAULT 0,
                description TEXT NOT NULL DEFAULT '',
                installs INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS channel_performance_metrics (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL DEFAULT 'org_personal',
                production_title TEXT NOT NULL,
                platform TEXT NOT NULL DEFAULT 'youtube',
                hook_style TEXT NOT NULL DEFAULT 'Curiosity Question',
                ctr_pct DOUBLE PRECISION NOT NULL DEFAULT 0,
                retention_pct DOUBLE PRECISION NOT NULL DEFAULT 0,
                views INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        for lid, title, cat, st, creator, price, desc in SEED_LISTINGS:
            c.execute(
                """
                INSERT INTO marketplace_listings (id, title, category, studio_type, creator_name, price_credits, description, installs)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 12)
                ON CONFLICT (id) DO NOTHING
                """,
                (lid, title, cat, st, creator, price, desc),
            )
        c.commit()


@app.on_event("startup")
def startup() -> None:
    _init_db()


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-marketplace"}


@app.get("/overview")
def overview(org_id: str = "org_personal") -> dict[str, Any]:
    with _conn() as c:
        wl = c.execute("SELECT * FROM org_whitelabel_config WHERE org_id = %s", (org_id,)).fetchone()
        listings = c.execute("SELECT * FROM marketplace_listings ORDER BY installs DESC, created_at DESC LIMIT 50").fetchall()
        perf = c.execute("SELECT * FROM channel_performance_metrics WHERE org_id = %s ORDER BY created_at DESC LIMIT 30", (org_id,)).fetchall()
    perf_list = [dict(p) for p in perf]
    best_hook = "Curiosity Question"
    avg_ctr = 0.0
    if perf_list:
        avg_ctr = round(sum(p["ctr_pct"] for p in perf_list) / len(perf_list), 2)
        best = max(perf_list, key=lambda x: x["ctr_pct"] * 0.5 + x["retention_pct"] * 0.5)
        best_hook = best["hook_style"]
    return {
        "ok": True,
        "whitelabel": dict(wl) if wl else {"org_id": org_id, "agency_name": "Lumina Studio", "custom_domain": "", "logo_url": "", "primary_color": "#6366f1", "client_markup_pct": 25.0, "hide_lumina_badge": False},
        "listings": [dict(x) for x in listings],
        "performance": perf_list,
        "director_insights": {
            "avg_ctr_pct": avg_ctr,
            "top_performing_hook": best_hook,
            "recommendation": f"Prioritize '{best_hook}' openings in the first 3 seconds and keep scene cuts under 5.5s for peak retention.",
        },
    }


class WhiteLabelBody(BaseModel):
    org_id: str = "org_personal"
    agency_name: str = "My AI Agency"
    custom_domain: str = ""
    logo_url: str = ""
    primary_color: str = "#6366f1"
    client_markup_pct: float = 25.0
    hide_lumina_badge: bool = False


@app.put("/whitelabel")
def save_whitelabel(body: WhiteLabelBody) -> dict[str, Any]:
    with _conn() as c:
        c.execute(
            """
            INSERT INTO org_whitelabel_config (org_id, agency_name, custom_domain, logo_url, primary_color, client_markup_pct, hide_lumina_badge, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (org_id) DO UPDATE SET
                agency_name=EXCLUDED.agency_name, custom_domain=EXCLUDED.custom_domain, logo_url=EXCLUDED.logo_url,
                primary_color=EXCLUDED.primary_color, client_markup_pct=EXCLUDED.client_markup_pct,
                hide_lumina_badge=EXCLUDED.hide_lumina_badge, updated_at=NOW()
            """,
            (body.org_id, body.agency_name, body.custom_domain, body.logo_url, body.primary_color, body.client_markup_pct, body.hide_lumina_badge),
        )
        c.commit()
    return {"ok": True, "whitelabel": body.model_dump()}


class PublishListingBody(BaseModel):
    title: str
    category: str = "template"
    studio_type: str = "shortfilm"
    creator_name: str = "Studio Creator"
    price_credits: int = 25
    description: str = ""


@app.post("/listings")
def publish_listing(body: PublishListingBody) -> dict[str, Any]:
    lid = f"mkt_{uuid.uuid4().hex[:8]}"
    with _conn() as c:
        c.execute(
            "INSERT INTO marketplace_listings (id, title, category, studio_type, creator_name, price_credits, description) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (lid, body.title, body.category, body.studio_type, body.creator_name, max(0, body.price_credits), body.description),
        )
        c.commit()
    return {"ok": True, "id": lid}


@app.post("/listings/{listing_id}/install")
def install_listing(listing_id: str) -> dict[str, Any]:
    with _conn() as c:
        row = c.execute("UPDATE marketplace_listings SET installs = installs + 1 WHERE id = %s RETURNING *", (listing_id,)).fetchone()
        c.commit()
    if not row:
        raise HTTPException(status_code=404, detail="Listing not found")
    creator_share = round(row["price_credits"] * 0.70, 1)
    return {"ok": True, "listing": dict(row), "creator_rev_share_credits": creator_share}


class PerfBody(BaseModel):
    org_id: str = "org_personal"
    production_title: str
    platform: str = "youtube"
    hook_style: str = "Curiosity Question"
    ctr_pct: float = 7.5
    retention_pct: float = 64.0
    views: int = 12500


@app.post("/performance")
def log_performance(body: PerfBody) -> dict[str, Any]:
    pid = f"prf_{uuid.uuid4().hex[:8]}"
    with _conn() as c:
        c.execute(
            "INSERT INTO channel_performance_metrics (id, org_id, production_title, platform, hook_style, ctr_pct, retention_pct, views) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (pid, body.org_id, body.production_title, body.platform, body.hook_style, body.ctr_pct, body.retention_pct, body.views),
        )
        c.commit()
    return {"ok": True, "id": pid}
