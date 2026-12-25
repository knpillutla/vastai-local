"""PostgreSQL metadata store for Lumina Studio multi-user SaaS.

Single source of truth for users, channels, productions, artifacts, jobs,
publish records, and Image/Music Studio items. Media binaries (.mp4/.png/.mp3)
stay on local disk for now via `storage_backend = 'local'` and `storage_uri`,
ready to swap seamlessly to `azure_blob` or `s3`.
"""

from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover
    psycopg = None  # type: ignore
    dict_row = None  # type: ignore

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://lumina:lumina_studio_dev@lumina-postgres:5432/lumina_studio",
).strip()

_INIT_LOCK = threading.Lock()
_SCHEMA_READY = False

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    email TEXT PRIMARY KEY,
    slug TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    plan TEXT NOT NULL DEFAULT 'Pro Creator',
    provider TEXT NOT NULL DEFAULT 'google',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS user_sessions (
    session_id TEXT PRIMARY KEY,
    user_email TEXT NOT NULL REFERENCES users(email) ON DELETE CASCADE,
    provider TEXT NOT NULL DEFAULT 'google',
    ip_address TEXT NOT NULL DEFAULT '',
    user_agent TEXT NOT NULL DEFAULT '',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '30 days')
);
CREATE INDEX IF NOT EXISTS idx_sessions_user_active ON user_sessions(user_email, is_active, expires_at);

CREATE TABLE IF NOT EXISTS channels (
    id TEXT PRIMARY KEY,
    user_email TEXT NOT NULL REFERENCES users(email) ON DELETE CASCADE,
    platform TEXT NOT NULL,
    name TEXT NOT NULL,
    handle TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT 'English',
    connected BOOLEAN NOT NULL DEFAULT TRUE,
    oauth_authorized BOOLEAN NOT NULL DEFAULT FALSE,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_channels_user ON channels(user_email);

CREATE TABLE IF NOT EXISTS productions (
    id TEXT PRIMARY KEY,
    user_email TEXT NOT NULL REFERENCES users(email) ON DELETE CASCADE,
    rel_id TEXT NOT NULL,
    folder_path TEXT NOT NULL,
    storage_backend TEXT NOT NULL DEFAULT 'local',
    title TEXT NOT NULL,
    webseries TEXT NOT NULL DEFAULT '',
    video_type TEXT NOT NULL DEFAULT 'skit',
    doc_mode TEXT NOT NULL DEFAULT '',
    style TEXT NOT NULL DEFAULT 'realistic',
    format TEXT NOT NULL DEFAULT 'short',
    resolution TEXT NOT NULL DEFAULT '1080p',
    languages JSONB NOT NULL DEFAULT '["English"]'::jsonb,
    scene_count INTEGER NOT NULL DEFAULT 0,
    rendered_scenes INTEGER NOT NULL DEFAULT 0,
    map_count INTEGER NOT NULL DEFAULT 0,
    final_files JSONB NOT NULL DEFAULT '[]'::jsonb,
    thumbnail_url TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    runtime_sec INTEGER NOT NULL DEFAULT 0,
    process_sec DOUBLE PRECISION NOT NULL DEFAULT 0,
    total_cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
    cost_breakdown JSONB NOT NULL DEFAULT '{}'::jsonb,
    published BOOLEAN NOT NULL DEFAULT FALSE,
    published_platforms JSONB NOT NULL DEFAULT '[]'::jsonb,
    run_settings JSONB NOT NULL DEFAULT '{}'::jsonb,
    storyboard_meta JSONB NOT NULL DEFAULT '{}'::jsonb,
    mtime DOUBLE PRECISION NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_email, rel_id)
);
CREATE INDEX IF NOT EXISTS idx_productions_user_mtime ON productions(user_email, mtime DESC);

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    production_id TEXT NOT NULL REFERENCES productions(id) ON DELETE CASCADE,
    user_email TEXT NOT NULL,
    filename TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'other',
    storage_backend TEXT NOT NULL DEFAULT 'local',
    storage_uri TEXT NOT NULL,
    size_bytes BIGINT NOT NULL DEFAULT 0,
    render_sec DOUBLE PRECISION,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (production_id, filename)
);
CREATE INDEX IF NOT EXISTS idx_artifacts_prod ON artifacts(production_id);

CREATE TABLE IF NOT EXISTS artifact_usage_metrics (
    id TEXT PRIMARY KEY,
    production_id TEXT NOT NULL REFERENCES productions(id) ON DELETE CASCADE,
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

CREATE TABLE IF NOT EXISTS org_wallets (
    org_id TEXT PRIMARY KEY,
    balance_usd DOUBLE PRECISION NOT NULL DEFAULT 25.0,
    credits_per_usd INTEGER NOT NULL DEFAULT 100,
    spent_total_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    provider_allocations JSONB NOT NULL DEFAULT '{"vast": 0.0, "gemini": 0.0, "fal": 0.0, "suno": 0.0}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS billing_ledger (
    id BIGSERIAL PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_email TEXT NOT NULL DEFAULT '',
    entry_type TEXT NOT NULL DEFAULT 'topup',
    provider TEXT NOT NULL DEFAULT 'wallet',
    amount_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    ai_credits INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_billing_ledger_org ON billing_ledger(org_id, created_at DESC);

CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    user_email TEXT NOT NULL,
    production_id TEXT,
    story_dir TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    video_type TEXT NOT NULL DEFAULT 'documentary',
    status TEXT NOT NULL DEFAULT 'running',
    started_ts DOUBLE PRECISION NOT NULL DEFAULT 0,
    finished_ts DOUBLE PRECISION,
    elapsed_sec DOUBLE PRECISION NOT NULL DEFAULT 0,
    user_inputs JSONB NOT NULL DEFAULT '{}'::jsonb,
    logs_tail JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_jobs_user_status ON jobs(user_email, status);

CREATE TABLE IF NOT EXISTS publish_records (
    id TEXT PRIMARY KEY,
    production_id TEXT NOT NULL REFERENCES productions(id) ON DELETE CASCADE,
    user_email TEXT NOT NULL,
    artifact_name TEXT NOT NULL DEFAULT '',
    platform TEXT NOT NULL DEFAULT 'youtube',
    channel_id TEXT NOT NULL DEFAULT '',
    external_id TEXT NOT NULL DEFAULT '',
    external_url TEXT NOT NULL DEFAULT '',
    privacy_status TEXT NOT NULL DEFAULT 'private',
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    published_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_publish_prod ON publish_records(production_id);

CREATE TABLE IF NOT EXISTS media_studio_items (
    id TEXT PRIMARY KEY,
    user_email TEXT NOT NULL,
    studio_type TEXT NOT NULL,
    filename TEXT NOT NULL,
    storage_backend TEXT NOT NULL DEFAULT 'local',
    storage_uri TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL DEFAULT '',
    directed_prompt TEXT NOT NULL DEFAULT '',
    style TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    aspect_ratio TEXT NOT NULL DEFAULT '',
    duration_sec DOUBLE PRECISION,
    render_sec DOUBLE PRECISION,
    group_id TEXT NOT NULL DEFAULT '',
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_email, studio_type, filename)
);
CREATE INDEX IF NOT EXISTS idx_media_user_type ON media_studio_items(user_email, studio_type, created_at DESC);

CREATE TABLE IF NOT EXISTS stage_timing_history (
    id TEXT PRIMARY KEY,
    production_id TEXT NOT NULL,
    video_type TEXT NOT NULL DEFAULT 'documentary',
    studio_mode TEXT NOT NULL DEFAULT 'prod',
    model_name TEXT NOT NULL DEFAULT '',
    stage_id TEXT NOT NULL,
    runtime_sec INTEGER NOT NULL DEFAULT 60,
    artifact_count INTEGER NOT NULL DEFAULT 0,
    actual_sec DOUBLE PRECISION NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE stage_timing_history ADD COLUMN IF NOT EXISTS model_name TEXT NOT NULL DEFAULT '';
ALTER TABLE stage_timing_history ADD COLUMN IF NOT EXISTS artifact_count INTEGER NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_stage_timing_lookup ON stage_timing_history(video_type, studio_mode, model_name, stage_id);

CREATE TABLE IF NOT EXISTS culture_presets (
    code TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    languages JSONB NOT NULL DEFAULT '[]'::jsonb,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    sort_order INTEGER NOT NULL DEFAULT 100,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS organizations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    org_type TEXT NOT NULL DEFAULT 'personal',
    plan TEXT NOT NULL DEFAULT 'pro',
    domain TEXT NOT NULL DEFAULT '',
    sso_provider TEXT NOT NULL DEFAULT 'none',
    sso_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    default_role_code TEXT NOT NULL DEFAULT 'user',
    settings JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS roles (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    org_id TEXT,
    max_cultures INTEGER NOT NULL DEFAULT 2,
    max_languages INTEGER NOT NULL DEFAULT 3,
    allowed_tabs JSONB NOT NULL DEFAULT '["*"]'::jsonb,
    can_manage_presets BOOLEAN NOT NULL DEFAULT FALSE,
    can_manage_users BOOLEAN NOT NULL DEFAULT FALSE,
    permissions JSONB NOT NULL DEFAULT '{}'::jsonb,
    sort_order INTEGER NOT NULL DEFAULT 100,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE roles ADD COLUMN IF NOT EXISTS permissions JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE roles ADD COLUMN IF NOT EXISTS org_id TEXT;

ALTER TABLE productions ADD COLUMN IF NOT EXISTS total_cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0;
ALTER TABLE productions ADD COLUMN IF NOT EXISTS cost_breakdown JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE users ADD COLUMN IF NOT EXISTS org_id TEXT NOT NULL DEFAULT 'org_personal';
ALTER TABLE users ADD COLUMN IF NOT EXISTS role_code TEXT NOT NULL DEFAULT 'super_admin';
ALTER TABLE users ADD COLUMN IF NOT EXISTS selected_cultures JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE users ADD COLUMN IF NOT EXISTS selected_languages JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE users ADD COLUMN IF NOT EXISTS max_cultures_override INTEGER;
ALTER TABLE users ADD COLUMN IF NOT EXISTS max_languages_override INTEGER;
ALTER TABLE users ADD COLUMN IF NOT EXISTS allowed_tabs_override JSONB;
ALTER TABLE users ADD COLUMN IF NOT EXISTS selected_tabs JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE roles ADD COLUMN IF NOT EXISTS allowed_languages JSONB NOT NULL DEFAULT '["*"]'::jsonb;

CREATE TABLE IF NOT EXISTS language_usage (
    name TEXT PRIMARY KEY,
    use_count INTEGER NOT NULL DEFAULT 1,
    promoted BOOLEAN NOT NULL DEFAULT FALSE,
    last_used_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


def is_available() -> bool:
    return psycopg is not None and bool(DATABASE_URL)


def get_dynamic_languages() -> dict[str, Any]:
    if not is_available():
        return {"promoted": [], "trending": []}
    init_db()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT name, use_count, promoted FROM language_usage ORDER BY promoted DESC, use_count DESC, name ASC LIMIT 100"
        ).fetchall()
    promoted = [r["name"] for r in rows if r["promoted"]]
    return {"promoted": promoted, "trending": [dict(r) for r in rows]}


def record_language_use(name: str, promote_threshold: int = 3) -> dict[str, Any]:
    clean = " ".join(str(name or "").strip().split()).title()
    if not clean or len(clean) > 40:
        return {"ok": False, "error": "Invalid language name"}
    if not is_available():
        return {"ok": True, "name": clean, "use_count": 1, "promoted": False}
    init_db()
    with get_conn() as conn:
        row = conn.execute(
            """
            INSERT INTO language_usage (name, use_count, promoted, last_used_at)
            VALUES (%s, 1, %s, NOW())
            ON CONFLICT (name) DO UPDATE SET
                use_count = language_usage.use_count + 1,
                promoted = CASE WHEN language_usage.use_count + 1 >= %s THEN TRUE ELSE language_usage.promoted END,
                last_used_at = NOW()
            RETURNING name, use_count, promoted
            """,
            (clean, promote_threshold <= 1, promote_threshold),
        ).fetchone()
    return {"ok": True, **dict(row)}


@contextmanager
def get_conn():
    if not is_available():
        raise RuntimeError("PostgreSQL driver (psycopg) or DATABASE_URL not configured")
    conn = psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=4)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> bool:
    global _SCHEMA_READY
    if not is_available():
        return False
    with _INIT_LOCK:
        if _SCHEMA_READY:
            return True
        try:
            with get_conn() as conn:
                conn.execute(SCHEMA_SQL)
            _SCHEMA_READY = True
            return True
        except Exception as exc:
            print(f"[lumina-db] Postgres init skipped/failed: {exc}", flush=True)
            return False


def _prod_pk(user_email: str, rel_id: str) -> str:
    return f"{user_email.lower().strip()}::{rel_id}"


CONSUMER_EMAIL_DOMAINS = frozenset({
    "gmail.com", "googlemail.com", "yahoo.com", "ymail.com",
    "outlook.com", "hotmail.com", "live.com", "msn.com",
    "icloud.com", "me.com", "mac.com", "aol.com",
    "proton.me", "protonmail.com", "zoho.com", "mail.com",
})


def upsert_user(email: str, slug: str, name: str = "", plan: str = "standard", provider: str = "google") -> None:
    if not init_db():
        return
    em = email.lower().strip()
    if not em:
        return
    ensure_default_organizations()
    domain = em.split("@", 1)[1] if "@" in em else ""
    prov = str(provider or "google").strip().lower()
    with get_conn() as conn:
        existing = conn.execute("SELECT email FROM users WHERE email = %s", (em,)).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE users SET
                    slug = %s,
                    name = COALESCE(NULLIF(%s, ''), name),
                    provider = %s,
                    updated_at = NOW()
                WHERE email = %s
                """,
                (slug, name, prov, em),
            )
            return
        # Brand-new user: first user bootstraps as Global Super Admin; corporate domain joins its Enterprise org;
        # all non-corporate / social signups (Google, Facebook, personal email) join the shared 'org_individuals' pool.
        total_users = int((conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone() or {}).get("cnt") or 0)
        if total_users == 0:
            org_id, role_code, eff_plan = "org_personal", "super_admin", "enterprise"
        else:
            corp = None
            if domain and domain not in CONSUMER_EMAIL_DOMAINS:
                corp = conn.execute(
                    "SELECT id, default_role_code, plan FROM organizations WHERE LOWER(domain) = %s AND org_type = 'enterprise' LIMIT 1",
                    (domain,),
                ).fetchone()
            if corp:
                org_id = str(corp["id"])
                role_code = str(corp["default_role_code"] or "user")
                eff_plan = str(corp["plan"] or "enterprise")
            elif prov in {"google", "facebook", "apple"} or domain in CONSUMER_EMAIL_DOMAINS or not domain:
                org_id, role_code, eff_plan = "org_individuals", "user", normalize_plan_code(plan or "standard")
            else:
                org_id, role_code, eff_plan = "org_individuals", "user", normalize_plan_code(plan or "standard")
        conn.execute(
            """
            INSERT INTO users (email, slug, name, plan, provider, org_id, role_code, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            """,
            (em, slug, name, eff_plan, prov, org_id, role_code),
        )


def upsert_production(user_email: str, prod: dict[str, Any], run_settings: dict[str, Any] | None = None, storyboard_meta: dict[str, Any] | None = None) -> None:
    if not init_db():
        return
    em = user_email.lower().strip()
    rel_id = str(prod.get("id") or "")
    if not em or not rel_id:
        return
    pk = _prod_pk(em, rel_id)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO productions (
                id, user_email, rel_id, folder_path, storage_backend,
                title, webseries, video_type, doc_mode, style, format, resolution,
                languages, scene_count, rendered_scenes, map_count, final_files,
                thumbnail_url, status, runtime_sec, process_sec,
                published, published_platforms, run_settings, storyboard_meta, mtime, updated_at
            )
            VALUES (
                %s, %s, %s, %s, 'local',
                %s, %s, %s, %s, %s, %s, %s,
                %s::jsonb, %s, %s, %s, %s::jsonb,
                %s, %s, %s, %s,
                %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, NOW()
            )
            ON CONFLICT (id) DO UPDATE SET
                folder_path = EXCLUDED.folder_path,
                title = EXCLUDED.title,
                webseries = EXCLUDED.webseries,
                video_type = EXCLUDED.video_type,
                doc_mode = EXCLUDED.doc_mode,
                style = EXCLUDED.style,
                format = EXCLUDED.format,
                resolution = EXCLUDED.resolution,
                languages = EXCLUDED.languages,
                scene_count = EXCLUDED.scene_count,
                rendered_scenes = EXCLUDED.rendered_scenes,
                map_count = EXCLUDED.map_count,
                final_files = EXCLUDED.final_files,
                thumbnail_url = EXCLUDED.thumbnail_url,
                status = EXCLUDED.status,
                runtime_sec = GREATEST(EXCLUDED.runtime_sec, productions.runtime_sec),
                process_sec = CASE WHEN EXCLUDED.process_sec > 0 THEN EXCLUDED.process_sec ELSE productions.process_sec END,
                published = EXCLUDED.published OR productions.published,
                published_platforms = CASE WHEN jsonb_array_length(EXCLUDED.published_platforms) > 0 THEN EXCLUDED.published_platforms ELSE productions.published_platforms END,
                run_settings = CASE WHEN EXCLUDED.run_settings <> '{}'::jsonb THEN EXCLUDED.run_settings ELSE productions.run_settings END,
                storyboard_meta = CASE WHEN EXCLUDED.storyboard_meta <> '{}'::jsonb THEN EXCLUDED.storyboard_meta ELSE productions.storyboard_meta END,
                mtime = EXCLUDED.mtime,
                updated_at = NOW()
            """,
            (
                pk, em, rel_id, str(prod.get("folder") or ""),
                str(prod.get("title") or rel_id),
                str(prod.get("webseries") or ""),
                str(prod.get("video_type") or "skit"),
                str(prod.get("doc_mode") or ""),
                str(prod.get("style") or "realistic"),
                str(prod.get("format") or "short"),
                str(prod.get("resolution") or "1080p"),
                json.dumps(prod.get("languages") or ["English"]),
                int(prod.get("scene_count") or 0),
                int(prod.get("rendered_scenes") or 0),
                int(prod.get("map_count") or 0),
                json.dumps(prod.get("final_files") or []),
                prod.get("thumbnail_url"),
                str(prod.get("status") or "draft"),
                int(prod.get("runtime_sec") or 0),
                float(prod.get("process_sec") or 0.0),
                bool(prod.get("published", False)),
                json.dumps(prod.get("published_platforms") or []),
                json.dumps(run_settings or {}),
                json.dumps(storyboard_meta or {}),
                float(prod.get("mtime") or time.time()),
            ),
        )


def sync_production_artifacts(user_email: str, rel_id: str, artifacts: list[dict[str, Any]]) -> None:
    if not init_db():
        return
    em = user_email.lower().strip()
    pk = _prod_pk(em, rel_id)
    rows = []
    keep_names = []
    for a in artifacts:
        fname = str(a.get("filename") or "")
        if not fname:
            continue
        keep_names.append(fname)
        rows.append((
            f"{pk}::{fname}", pk, em, fname,
            str(a.get("kind") or "other"),
            str(a.get("storage_uri") or ""),
            int(a.get("size_bytes") or 0),
            a.get("render_sec"),
            json.dumps(a.get("metadata") or {}),
        ))
    with get_conn() as conn:
        if rows:
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO artifacts (id, production_id, user_email, filename, kind, storage_backend, storage_uri, size_bytes, render_sec, metadata, updated_at)
                    VALUES (%s, %s, %s, %s, %s, 'local', %s, %s, %s, %s::jsonb, NOW())
                    ON CONFLICT (production_id, filename) DO UPDATE SET
                        kind = EXCLUDED.kind,
                        storage_uri = EXCLUDED.storage_uri,
                        size_bytes = EXCLUDED.size_bytes,
                        render_sec = COALESCE(EXCLUDED.render_sec, artifacts.render_sec),
                        metadata = EXCLUDED.metadata,
                        updated_at = NOW()
                    """,
                    rows,
                )
        if keep_names:
            conn.execute(
                "DELETE FROM artifacts WHERE production_id = %s AND NOT (filename = ANY(%s))",
                (pk, keep_names),
            )


def list_productions(user_email: str) -> list[dict[str, Any]]:
    if not init_db():
        return []
    em = user_email.lower().strip()
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT rel_id, folder_path, storage_backend, title, webseries, video_type, doc_mode,
                   style, format, resolution, languages, scene_count, rendered_scenes, map_count,
                   final_files, thumbnail_url, status, runtime_sec, process_sec,
                   published, published_platforms, mtime, updated_at
            FROM productions
            WHERE user_email = %s
            ORDER BY mtime DESC
            """,
            (em,),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "id": r["rel_id"],
                "folder": r["folder_path"],
                "storage_backend": r["storage_backend"],
                "title": r["title"],
                "webseries": r["webseries"],
                "video_type": r["video_type"],
                "doc_mode": r["doc_mode"],
                "style": r["style"],
                "format": r["format"],
                "resolution": r["resolution"],
                "languages": r["languages"] or ["English"],
                "scene_count": r["scene_count"],
                "rendered_scenes": r["rendered_scenes"],
                "map_count": r["map_count"],
                "final_files": r["final_files"] or [],
                "thumbnail_url": r["thumbnail_url"],
                "status": r["status"],
                "runtime_sec": r["runtime_sec"],
                "process_sec": round(float(r["process_sec"] or 0), 1),
                "published": bool(r["published"]),
                "published_platforms": r["published_platforms"] or [],
                "updated_at": r["updated_at"].astimezone(timezone.utc).isoformat(timespec="seconds") if r["updated_at"] else "",
                "mtime": float(r["mtime"] or 0),
            }
        )
    return out


def delete_production(user_email: str, rel_id: str) -> None:
    if not init_db():
        return
    pk = _prod_pk(user_email, rel_id)
    with get_conn() as conn:
        conn.execute("DELETE FROM productions WHERE id = %s", (pk,))


def set_production_published(user_email: str, rel_id: str, published: bool, platforms: list[str]) -> None:
    if not init_db():
        return
    pk = _prod_pk(user_email, rel_id)
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE productions
            SET published = %s, published_platforms = %s::jsonb, updated_at = NOW()
            WHERE id = %s
            """,
            (bool(published), json.dumps(platforms or []), pk),
        )


def upsert_job(job: dict[str, Any]) -> None:
    if not init_db():
        return
    jid = str(job.get("job_id") or "")
    if not jid:
        return
    started = float(job.get("started_ts") or time.time())
    status = str(job.get("status") or "running")
    finished = float(job["finished_ts"]) if job.get("finished_ts") else (time.time() if status in ("completed", "failed", "stopped") else None)
    elapsed = round((finished or time.time()) - started, 1)
    logs = job.get("logs") if isinstance(job.get("logs"), list) else []
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO jobs (job_id, user_email, production_id, story_dir, title, video_type, status, started_ts, finished_ts, elapsed_sec, user_inputs, logs_tail, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, NOW())
            ON CONFLICT (job_id) DO UPDATE SET
                story_dir = COALESCE(NULLIF(EXCLUDED.story_dir, ''), jobs.story_dir),
                title = COALESCE(NULLIF(EXCLUDED.title, ''), jobs.title),
                status = EXCLUDED.status,
                finished_ts = COALESCE(EXCLUDED.finished_ts, jobs.finished_ts),
                elapsed_sec = EXCLUDED.elapsed_sec,
                user_inputs = CASE WHEN EXCLUDED.user_inputs <> '{}'::jsonb THEN EXCLUDED.user_inputs ELSE jobs.user_inputs END,
                logs_tail = EXCLUDED.logs_tail,
                updated_at = NOW()
            """,
            (
                jid,
                str(job.get("user_email") or "").lower().strip(),
                job.get("production_id"),
                str(job.get("story_dir") or ""),
                str(job.get("title") or ""),
                str(job.get("video_type") or "documentary"),
                status,
                started,
                finished,
                elapsed,
                json.dumps(job.get("user_inputs") or {}),
                json.dumps(logs[-120:]),
            ),
        )


def sync_channels(user_email: str, channels: list[dict[str, Any]]) -> None:
    if not init_db():
        return
    em = user_email.lower().strip()
    if not em:
        return
    with get_conn() as conn:
        for ch in channels:
            cid = str(ch.get("id") or "")
            if not cid:
                continue
            conn.execute(
                """
                INSERT INTO channels (id, user_email, platform, name, handle, language, connected, oauth_authorized, metadata, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, NOW())
                ON CONFLICT (id) DO UPDATE SET
                    platform = EXCLUDED.platform,
                    name = EXCLUDED.name,
                    handle = EXCLUDED.handle,
                    language = EXCLUDED.language,
                    connected = EXCLUDED.connected,
                    oauth_authorized = EXCLUDED.oauth_authorized,
                    metadata = EXCLUDED.metadata,
                    updated_at = NOW()
                """,
                (
                    cid, em,
                    str(ch.get("platform") or "youtube"),
                    str(ch.get("name") or ""),
                    str(ch.get("handle") or ""),
                    str(ch.get("language") or "English"),
                    bool(ch.get("connected", True)),
                    bool(ch.get("oauth_authorized", False)),
                    json.dumps({k: v for k, v in ch.items() if k not in ("id", "platform", "name", "handle", "language", "connected", "oauth_authorized")}),
                ),
            )


def create_session(session_id: str, user_email: str, provider: str = "google", ip_address: str = "", user_agent: str = "") -> None:
    if not init_db():
        return
    em = user_email.lower().strip()
    if not session_id or not em:
        return
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO user_sessions (session_id, user_email, provider, ip_address, user_agent, is_active, created_at, last_seen_at, expires_at)
            VALUES (%s, %s, %s, %s, %s, TRUE, NOW(), NOW(), NOW() + INTERVAL '30 days')
            ON CONFLICT (session_id) DO UPDATE SET
                is_active = TRUE,
                last_seen_at = NOW(),
                expires_at = NOW() + INTERVAL '30 days'
            """,
            (session_id, em, provider, ip_address[:64], user_agent[:240]),
        )


def get_session(session_id: str) -> dict[str, Any] | None:
    if not session_id or not init_db():
        return None
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT s.session_id, s.user_email, s.provider, s.ip_address, s.user_agent,
                   s.created_at, s.last_seen_at, s.expires_at,
                   u.slug, u.name, u.plan
            FROM user_sessions s
            JOIN users u ON u.email = s.user_email
            WHERE s.session_id = %s AND s.is_active = TRUE AND s.expires_at > NOW()
            """,
            (session_id,),
        ).fetchone()
        if row:
            conn.execute("UPDATE user_sessions SET last_seen_at = NOW() WHERE session_id = %s", (session_id,))
    return dict(row) if row else None


def get_latest_active_user() -> dict[str, Any] | None:
    if not init_db():
        return None
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT s.session_id, u.email, u.slug, u.name, u.plan, u.provider, s.last_seen_at
            FROM user_sessions s
            JOIN users u ON u.email = s.user_email
            WHERE s.is_active = TRUE AND s.expires_at > NOW()
            ORDER BY s.last_seen_at DESC
            LIMIT 1
            """
        ).fetchone()
    if not row:
        return None
    return {
        "email": row["email"],
        "slug": row["slug"],
        "name": row["name"] or row["email"].split("@")[0].title(),
        "plan": row["plan"] or "Pro Creator",
        "provider": row["provider"] or "google",
        "session_id": row["session_id"],
    }


def list_channels(user_email: str) -> list[dict[str, Any]]:
    if not init_db():
        return []
    em = user_email.lower().strip()
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, platform, name, handle, language, connected, oauth_authorized, metadata
            FROM channels
            WHERE user_email = %s
            ORDER BY created_at ASC
            """,
            (em,),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r["metadata"] or {})
        item.update({
            "id": r["id"],
            "platform": r["platform"],
            "name": r["name"],
            "handle": r["handle"],
            "language": r["language"],
            "connected": bool(r["connected"]),
            "oauth_authorized": bool(r["oauth_authorized"]),
        })
        out.append(item)
    return out


def delete_channel(user_email: str, channel_id: str) -> None:
    if not init_db():
        return
    with get_conn() as conn:
        conn.execute(
            "DELETE FROM channels WHERE user_email = %s AND id = %s",
            (user_email.lower().strip(), channel_id),
        )


def get_published_map(user_email: str) -> dict[str, dict[str, Any]]:
    if not init_db():
        return {}
    em = user_email.lower().strip()
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT rel_id, published, published_platforms, updated_at
            FROM productions
            WHERE user_email = %s AND published = TRUE
            """,
            (em,),
        ).fetchall()
    return {
        r["rel_id"]: {
            "published": bool(r["published"]),
            "platforms": r["published_platforms"] or [],
            "published_at": r["updated_at"].astimezone(timezone.utc).isoformat(timespec="seconds") if r["updated_at"] else "",
        }
        for r in rows
    }


def get_production(user_email: str, rel_id: str) -> dict[str, Any] | None:
    if not init_db():
        return None
    pk = _prod_pk(user_email, rel_id)
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM productions WHERE id = %s", (pk,)).fetchone()
    return dict(row) if row else None


def list_artifacts(user_email: str, rel_id: str) -> list[dict[str, Any]]:
    if not init_db():
        return []
    pk = _prod_pk(user_email, rel_id)
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT filename, kind, storage_backend, storage_uri, size_bytes, render_sec, metadata FROM artifacts WHERE production_id = %s ORDER BY filename ASC",
            (pk,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_job(job_id: str) -> dict[str, Any] | None:
    if not job_id or not init_db():
        return None
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE job_id = %s", (job_id,)).fetchone()
    if not row:
        return None
    return {
        "job_id": row["job_id"],
        "user_email": row["user_email"],
        "production_id": row["production_id"],
        "story_dir": row["story_dir"],
        "title": row["title"],
        "video_type": row["video_type"],
        "status": row["status"],
        "started_ts": float(row["started_ts"] or 0),
        "finished_ts": float(row["finished_ts"]) if row["finished_ts"] else None,
        "elapsed_sec": float(row["elapsed_sec"] or 0),
        "user_inputs": row["user_inputs"] or {},
        "logs": row["logs_tail"] or [],
    }


def record_stage_timing(
    production_id: str,
    video_type: str,
    studio_mode: str,
    stage_id: str,
    runtime_sec: int,
    actual_sec: float,
    model_name: str = "",
    artifact_count: int = 0,
) -> None:
    """Persist completed stage (or 'total') timing sample in PostgreSQL keyed by type/mode/model/artifact_count."""
    if not production_id or not stage_id or actual_sec <= 0 or actual_sec > 28800:
        return
    if not init_db():
        return
    pk = f"{production_id}::{stage_id}"
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO stage_timing_history (id, production_id, video_type, studio_mode, model_name, stage_id, runtime_sec, artifact_count, actual_sec, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (id) DO UPDATE SET
                video_type = EXCLUDED.video_type,
                studio_mode = EXCLUDED.studio_mode,
                model_name = COALESCE(NULLIF(EXCLUDED.model_name, ''), stage_timing_history.model_name),
                runtime_sec = GREATEST(EXCLUDED.runtime_sec, stage_timing_history.runtime_sec),
                artifact_count = GREATEST(EXCLUDED.artifact_count, stage_timing_history.artifact_count),
                actual_sec = EXCLUDED.actual_sec,
                updated_at = NOW()
            """,
            (
                pk,
                production_id,
                (video_type or "documentary").lower(),
                (studio_mode or "prod").lower(),
                (model_name or "").lower(),
                stage_id,
                max(10, int(runtime_sec or 60)),
                max(0, int(artifact_count or 0)),
                round(float(actual_sec), 1),
            ),
        )


def get_stage_eta_averages(
    video_type: str,
    studio_mode: str,
    target_runtime_sec: int,
    stage_models: dict[str, str] | None = None,
    stage_artifact_targets: dict[str, int] | None = None,
) -> dict[str, int]:
    """Return conservative MAX historical ETA seconds per stage_id (and 'total'),
    keyed by (video_type, studio_mode, model_name, stage_id) and scaled by artifact_count or runtime_sec."""
    if not init_db():
        return {}
    vt = (video_type or "documentary").lower()
    sm = (studio_mode or "prod").lower()
    target_rt = max(15, int(target_runtime_sec or 60))
    models_map = {k: (v or "").lower() for k, v in (stage_models or {}).items()}
    art_targets = stage_artifact_targets or {}
    fixed_stages = {"pre_production", "audio_music", "publish_channel"}
    artifact_stages = {"visual_assets", "tts_narration"}
    all_stage_ids = ["pre_production", "audio_music", "tts_narration", "visual_assets", "video_render", "assembly", "publish_channel", "total"]
    out: dict[str, int] = {}

    with get_conn() as conn:
        for sid in all_stage_ids:
            m_name = models_map.get(sid, "")
            row = None
            # Priority 1: exact (video_type, studio_mode, model_name, stage_id)
            if m_name:
                row = conn.execute(
                    """
                    SELECT MAX(actual_sec) AS max_sec,
                           MAX(actual_sec / GREATEST(runtime_sec, 15.0)) AS max_per_rt,
                           MAX(CASE WHEN artifact_count > 0 THEN actual_sec / artifact_count ELSE NULL END) AS max_per_art
                    FROM stage_timing_history
                    WHERE video_type = %s AND studio_mode = %s AND model_name = %s AND stage_id = %s AND actual_sec > 0
                    """,
                    (vt, sm, m_name, sid),
                ).fetchone()
            # Priority 2: (video_type, model_name, stage_id) across modes
            if (not row or row["max_sec"] is None) and m_name:
                row = conn.execute(
                    """
                    SELECT MAX(actual_sec) AS max_sec,
                           MAX(actual_sec / GREATEST(runtime_sec, 15.0)) AS max_per_rt,
                           MAX(CASE WHEN artifact_count > 0 THEN actual_sec / artifact_count ELSE NULL END) AS max_per_art
                    FROM stage_timing_history
                    WHERE video_type = %s AND model_name = %s AND stage_id = %s AND actual_sec > 0
                    """,
                    (vt, m_name, sid),
                ).fetchone()
            # Priority 3: (video_type, studio_mode, stage_id)
            if not row or row["max_sec"] is None:
                row = conn.execute(
                    """
                    SELECT MAX(actual_sec) AS max_sec,
                           MAX(actual_sec / GREATEST(runtime_sec, 15.0)) AS max_per_rt,
                           MAX(CASE WHEN artifact_count > 0 THEN actual_sec / artifact_count ELSE NULL END) AS max_per_art
                    FROM stage_timing_history
                    WHERE video_type = %s AND studio_mode = %s AND stage_id = %s AND actual_sec > 0
                    """,
                    (vt, sm, sid),
                ).fetchone()
            # Priority 4: (video_type, stage_id)
            if not row or row["max_sec"] is None:
                row = conn.execute(
                    """
                    SELECT MAX(actual_sec) AS max_sec,
                           MAX(actual_sec / GREATEST(runtime_sec, 15.0)) AS max_per_rt,
                           MAX(CASE WHEN artifact_count > 0 THEN actual_sec / artifact_count ELSE NULL END) AS max_per_art
                    FROM stage_timing_history
                    WHERE video_type = %s AND stage_id = %s AND actual_sec > 0
                    """,
                    (vt, sid),
                ).fetchone()

            if not row or row["max_sec"] is None:
                continue

            if sid in fixed_stages:
                est = int(round(float(row["max_sec"] or 0)))
            elif sid == "video_render":
                # Scale video_render by total rendered video duration (runtime_sec) so 5s vs 8s clips at 720p/1080p scale accurately!
                est = int(round(float(row["max_per_rt"] or 0) * target_rt))
            elif sid == "assembly":
                # Scale assembly by total runtime_sec AND cut count (supports 3m -> 3hr 1080p assembly accurately)
                cut_mult = max(1.0, int(art_targets.get("assembly") or 2) / 2.0)
                est = int(round(min(3600.0, float(row["max_per_rt"] or 0) * target_rt * cut_mult)))
            elif sid in artifact_stages and row["max_per_art"] is not None and int(art_targets.get(sid) or 0) > 0:
                est = int(round(float(row["max_per_art"]) * int(art_targets[sid])))
            else:
                est = int(round(float(row["max_per_rt"] or 0) * target_rt))
            if est > 0:
                out[sid] = est
    return out


def get_production_artifact_timings(prod_id: str) -> dict[str, float]:
    """Return {filename: render_sec} from PostgreSQL artifacts table for exact per-clip compute timing."""
    if not prod_id or not init_db():
        return {}
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT filename, render_sec FROM artifacts WHERE production_id = %s AND render_sec IS NOT NULL AND render_sec > 0",
            (prod_id,),
        ).fetchall()
    return {str(r["filename"]): round(float(r["render_sec"]), 2) for r in rows}


def upsert_artifact_usage_batch(rows: list[dict[str, Any]]) -> None:
    if not rows or not init_db():
        return
    with get_conn() as conn:
        for r in rows:
            conn.execute(
                """
                INSERT INTO artifact_usage_metrics (
                    id, production_id, user_email, artifact_name, scene_number,
                    model_type, model_name, provider, gpu_type, purpose,
                    render_sec, gpu_mins, clip_duration_sec, cost_per_sec_usd,
                    total_cost_usd, ai_credits, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                ON CONFLICT (id) DO UPDATE SET
                    model_type = EXCLUDED.model_type,
                    model_name = EXCLUDED.model_name,
                    provider = EXCLUDED.provider,
                    gpu_type = EXCLUDED.gpu_type,
                    purpose = EXCLUDED.purpose,
                    render_sec = EXCLUDED.render_sec,
                    gpu_mins = EXCLUDED.gpu_mins,
                    clip_duration_sec = EXCLUDED.clip_duration_sec,
                    cost_per_sec_usd = EXCLUDED.cost_per_sec_usd,
                    total_cost_usd = EXCLUDED.total_cost_usd,
                    ai_credits = EXCLUDED.ai_credits,
                    updated_at = NOW()
                """,
                (
                    r["id"], r["production_id"], r.get("user_email", ""),
                    r["artifact_name"], r.get("scene_number"),
                    r["model_type"], r["model_name"], r["provider"], r.get("gpu_type", ""),
                    r.get("purpose", ""),
                    round(float(r.get("render_sec") or 0.0), 2),
                    round(float(r.get("gpu_mins") or 0.0), 3),
                    round(float(r.get("clip_duration_sec") or 0.0), 2),
                    round(float(r.get("cost_per_sec_usd") or 0.0), 6),
                    round(float(r.get("total_cost_usd") or 0.0), 4),
                    int(r.get("ai_credits") or 0),
                ),
            )


def update_production_cost(prod_id: str, total_cost_usd: float, cost_breakdown: dict[str, Any]) -> None:
    if not prod_id or not init_db():
        return
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE productions
            SET total_cost_usd = %s,
                cost_breakdown = %s::jsonb
            WHERE id = %s
            """,
            (round(float(total_cost_usd or 0.0), 4), json.dumps(cost_breakdown or {}), prod_id),
        )


def list_production_costs(user_email: str) -> list[dict[str, Any]]:
    if not user_email or not init_db():
        return []
    with get_conn() as conn:
        rows = conn.execute(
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
            WHERE p.user_email = %s
            ORDER BY p.mtime DESC
            LIMIT 100
            """,
            (user_email.strip().lower(),),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append({
            "id": r["id"],
            "rel_id": r["rel_id"],
            "folder_path": r["folder_path"],
            "title": r["title"],
            "video_type": r["video_type"],
            "status": r["status"],
            "resolution": r["resolution"] or "1080p",
            "languages": r["languages"] if isinstance(r["languages"], list) else ["English"],
            "runtime_sec": int(r["runtime_sec"] or 0),
            "process_sec": round(float(r["process_sec"] or 0.0), 1),
            "scene_count": int(r["scene_count"] or 0),
            "rendered_scenes": int(r["rendered_scenes"] or 0),
            "run_settings": r["run_settings"] if isinstance(r["run_settings"], dict) else {},
            "final_files": r["final_files"] if isinstance(r["final_files"], list) else [],
            "published": bool(r.get("published")),
            "published_platforms": r["published_platforms"] if isinstance(r["published_platforms"], list) else [],
            "publish_history": r["publish_history"] if isinstance(r["publish_history"], list) else [],
            "total_cost_usd": round(float(r["total_cost_usd"] or 0.0), 4),
            "cost_breakdown": r["cost_breakdown"] if isinstance(r["cost_breakdown"], dict) else {},
            "updated_at": r["updated_at"].astimezone(timezone.utc).isoformat(timespec="seconds") if r.get("updated_at") else "",
        })
    return out


def list_stage_benchmarks() -> list[dict[str, Any]]:
    """Return aggregated PostgreSQL MAX timing & artifact benchmarks grouped by (video_type, studio_mode, model_name, stage_id)."""
    if not init_db():
        return []
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT video_type,
                   studio_mode,
                   model_name,
                   stage_id,
                   COUNT(*) AS samples,
                   MAX(artifact_count) AS max_artifacts,
                   MAX(runtime_sec) AS max_runtime_sec,
                   MAX(actual_sec) AS max_sec,
                   AVG(actual_sec) AS avg_sec,
                   MAX(CASE WHEN artifact_count > 0 THEN actual_sec / artifact_count ELSE NULL END) AS max_sec_per_artifact,
                   MAX(updated_at) AS last_updated
            FROM stage_timing_history
            WHERE actual_sec > 0
            GROUP BY video_type, studio_mode, model_name, stage_id
            ORDER BY video_type ASC, studio_mode ASC, stage_id ASC, model_name ASC
            """
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append({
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
        })
    return out


def revoke_session(session_id: str) -> None:
    if not session_id or not init_db():
        return
    with get_conn() as conn:
        conn.execute("UPDATE user_sessions SET is_active = FALSE WHERE session_id = %s", (session_id,))


def _load_presets_json_file(json_path: Path) -> dict[str, Any]:
    if json_path and json_path.exists():
        return json.loads(json_path.read_text(encoding="utf-8"))
    return {"version": "1.0", "language_to_culture": {}, "cultures": {}}


def reset_culture_presets_from_json(json_path: Path, clear_existing: bool = False) -> dict[str, Any]:
    """Seed (or reset) PostgreSQL `culture_presets` table from `culture_presets.json`."""
    data = _load_presets_json_file(json_path)
    cultures = data.get("cultures") or {}
    lang_map = data.get("language_to_culture") or {}
    if not init_db():
        return {**data, "source": "json_fallback"}
    with get_conn() as conn:
        if clear_existing:
            conn.execute("DELETE FROM culture_presets")
        for idx, (code, obj) in enumerate(cultures.items()):
            langs = [lg for lg, c in lang_map.items() if c == code]
            label = str(obj.get("label") or code)
            conn.execute(
                """
                INSERT INTO culture_presets (code, label, languages, payload, sort_order, updated_at)
                VALUES (%s, %s, %s::jsonb, %s::jsonb, %s, NOW())
                ON CONFLICT (code) DO UPDATE SET
                    label = EXCLUDED.label,
                    languages = EXCLUDED.languages,
                    payload = EXCLUDED.payload,
                    sort_order = EXCLUDED.sort_order,
                    updated_at = NOW()
                """,
                (code, label, json.dumps(langs), json.dumps(obj), idx * 10),
            )
    return list_culture_presets(json_path)


def list_culture_presets(json_fallback_path: Path) -> dict[str, Any]:
    """Read culture presets from PostgreSQL (auto-seeding from JSON if empty), with JSON fallback."""
    try:
        if init_db():
            with get_conn() as conn:
                rows = conn.execute(
                    "SELECT code, label, languages, payload, sort_order FROM culture_presets ORDER BY sort_order ASC, code ASC"
                ).fetchall()
            if not rows and json_fallback_path and json_fallback_path.exists():
                return reset_culture_presets_from_json(json_fallback_path, clear_existing=False)
            cultures: dict[str, Any] = {}
            lang_map: dict[str, str] = {}
            for r in rows:
                code = str(r["code"])
                payload = dict(r["payload"] or {})
                payload["label"] = str(r["label"] or payload.get("label") or code)
                payload["languages"] = list(r["languages"] or [])
                payload["sort_order"] = int(r["sort_order"] or 100)
                cultures[code] = payload
                for lg in payload["languages"]:
                    lang_map[str(lg)] = code
            return {
                "version": "1.0",
                "source": "postgres",
                "language_to_culture": lang_map,
                "cultures": cultures,
            }
    except Exception:
        pass
    data = _load_presets_json_file(json_fallback_path)
    data["source"] = "json_fallback"
    return data


def upsert_culture_preset(
    code: str,
    label: str,
    languages: list[str],
    payload: dict[str, Any],
    sort_order: int = 100,
) -> bool:
    clean_code = "".join(ch for ch in code.strip().lower().replace(" ", "_") if ch.isalnum() or ch == "_")
    if not clean_code or not init_db():
        return False
    clean_payload = dict(payload or {})
    clean_payload["label"] = label.strip() or clean_code
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO culture_presets (code, label, languages, payload, sort_order, updated_at)
            VALUES (%s, %s, %s::jsonb, %s::jsonb, %s, NOW())
            ON CONFLICT (code) DO UPDATE SET
                label = EXCLUDED.label,
                languages = EXCLUDED.languages,
                payload = EXCLUDED.payload,
                sort_order = EXCLUDED.sort_order,
                updated_at = NOW()
            """,
            (clean_code, label.strip() or clean_code, json.dumps([str(x).strip() for x in (languages or []) if str(x).strip()]), json.dumps(clean_payload), int(sort_order)),
        )
    return True


def delete_culture_preset(code: str) -> bool:
    if not code or not init_db():
        return False
    with get_conn() as conn:
        res = conn.execute("DELETE FROM culture_presets WHERE code = %s", (code.strip().lower(),))
    return (res.rowcount or 0) > 0


ALL_STUDIO_TABS = [
    "cinema",
    "documentary",
    "tour",
    "webseries",
    "shortfilm",
    "skit",
    "music",
    "dance",
    "concert",
    "devotional",
    "spiritual",
    "relaxation",
    "yoga_fitness",
    "health_nutrition",
    "senior_wellness",
    "manufacturing",
    "mega_engineering",
    "medical_edu",
    "space_cosmos",
    "astrology",
    "art_culture",
    "culture",
    "folktales",
    "podcast",
    "product_review",
    "advertising",
    "diy",
    "training_hr",
    "real_estate",
    "explainer",
    "news_briefing",
    "education",
    "tutoring",
    "tutorial",
    "tech_training",
    "virtual_teacher",
    "event_film",
    "audio_to_video",
    "video_dub",
    "footage_enhance",
]

DEFAULT_ROLE_PERMS_ADMIN = {
    "productions": ["read", "create", "delete"],
    "publishing": ["read", "create", "delete"],
    "media_studio": ["read", "create", "delete"],
    "billing": ["read", "create", "delete"],
    "analytics": ["read"],
    "presets": ["read", "create", "delete"],
    "admin": ["read", "create", "delete"],
}
DEFAULT_ROLE_PERMS_OWNER = {
    "productions": ["read", "create", "delete"],
    "publishing": ["read", "create", "delete"],
    "media_studio": ["read", "create", "delete"],
    "billing": ["read", "create", "delete"],
    "analytics": ["read"],
    "presets": ["read"],
    "admin": ["read", "create", "delete"],
}
DEFAULT_ROLE_PERMS_SUPER_USER = {
    "productions": ["read", "create", "delete"],
    "publishing": ["read", "create", "delete"],
    "media_studio": ["read", "create", "delete"],
    "billing": ["read"],
    "analytics": ["read"],
    "presets": ["read"],
    "admin": [],
}
DEFAULT_ROLE_PERMS_CONTRIBUTOR = {
    "productions": ["read", "create"],
    "publishing": ["read", "create"],
    "media_studio": ["read", "create"],
    "billing": [],
    "analytics": ["read"],
    "presets": ["read"],
    "admin": [],
}
DEFAULT_ROLE_PERMS_USER = {
    "productions": ["read", "create", "delete"],
    "publishing": ["read", "create"],
    "media_studio": ["read", "create"],
    "billing": ["read", "create"],
    "analytics": ["read"],
    "presets": ["read"],
    "admin": [],
}
DEFAULT_ROLE_PERMS_BILLING_ADMIN = {
    "productions": ["read"],
    "publishing": [],
    "media_studio": [],
    "billing": ["read", "create", "delete"],
    "analytics": ["read"],
    "presets": [],
    "admin": [],
}
DEFAULT_ROLE_PERMS_BILLING_READER = {
    "productions": ["read"],
    "publishing": [],
    "media_studio": [],
    "billing": ["read"],
    "analytics": ["read"],
    "presets": [],
    "admin": [],
}
DEFAULT_ROLE_PERMS_MONITOR = {
    "productions": ["read"],
    "publishing": ["read"],
    "media_studio": ["read"],
    "billing": [],
    "analytics": ["read"],
    "presets": ["read"],
    "admin": [],
}

DEFAULT_ROLES = [
    {
        "code": "super_admin",
        "name": "Super Admin",
        "max_cultures": 0,
        "max_languages": 0,
        "allowed_tabs": ["*"],
        "can_manage_presets": True,
        "can_manage_users": True,
        "permissions": DEFAULT_ROLE_PERMS_ADMIN,
        "sort_order": 10,
    },
    {
        "code": "owner",
        "name": "Org Owner",
        "max_cultures": 0,
        "max_languages": 0,
        "allowed_tabs": ["*"],
        "can_manage_presets": False,
        "can_manage_users": True,
        "permissions": DEFAULT_ROLE_PERMS_OWNER,
        "sort_order": 12,
    },
    {
        "code": "org_admin",
        "name": "Enterprise Org Admin",
        "max_cultures": 0,
        "max_languages": 0,
        "allowed_tabs": ["*"],
        "can_manage_presets": False,
        "can_manage_users": True,
        "permissions": {
            "productions": ["read", "create", "delete"],
            "publishing": ["read", "create", "delete"],
            "media_studio": ["read", "create", "delete"],
            "billing": ["read", "create"],
            "analytics": ["read"],
            "presets": ["read"],
            "admin": ["read", "create", "delete"],
        },
        "sort_order": 15,
    },
    {
        "code": "super_user",
        "name": "Super User (Agency)",
        "max_cultures": 10,
        "max_languages": 10,
        "allowed_tabs": ["*"],
        "can_manage_presets": False,
        "can_manage_users": False,
        "permissions": DEFAULT_ROLE_PERMS_SUPER_USER,
        "sort_order": 20,
    },
    {
        "code": "contributor",
        "name": "Contributor",
        "max_cultures": 5,
        "max_languages": 5,
        "allowed_tabs": ["*"],
        "can_manage_presets": False,
        "can_manage_users": False,
        "permissions": DEFAULT_ROLE_PERMS_CONTRIBUTOR,
        "sort_order": 25,
    },
    {
        "code": "user",
        "name": "Creator (User)",
        "max_cultures": 2,
        "max_languages": 3,
        "allowed_tabs": ["skit", "concert", "documentary", "tour", "music", "dance", "podcast", "product_review", "advertising", "diy", "training_hr", "real_estate", "explainer", "news_briefing", "education", "tutoring", "tutorial", "tech_training", "virtual_teacher", "event_film"],
        "can_manage_presets": False,
        "can_manage_users": False,
        "permissions": DEFAULT_ROLE_PERMS_USER,
        "sort_order": 30,
    },
    {
        "code": "billing_admin",
        "name": "Billing Admin",
        "max_cultures": 1,
        "max_languages": 1,
        "allowed_tabs": ["skit"],
        "can_manage_presets": False,
        "can_manage_users": False,
        "permissions": DEFAULT_ROLE_PERMS_BILLING_ADMIN,
        "sort_order": 40,
    },
    {
        "code": "billing_reader",
        "name": "Billing Reader",
        "max_cultures": 1,
        "max_languages": 1,
        "allowed_tabs": ["skit"],
        "can_manage_presets": False,
        "can_manage_users": False,
        "permissions": DEFAULT_ROLE_PERMS_BILLING_READER,
        "sort_order": 45,
    },
    {
        "code": "monitor",
        "name": "Monitor (Read-Only Ops)",
        "max_cultures": 0,
        "max_languages": 0,
        "allowed_tabs": ["*"],
        "can_manage_presets": False,
        "can_manage_users": False,
        "permissions": DEFAULT_ROLE_PERMS_MONITOR,
        "sort_order": 50,
    },
]


def ensure_default_organizations() -> list[dict[str, Any]]:
    """Ensure the default 'org_personal' organization exists and return all orgs."""
    default_org = {
        "id": "org_personal",
        "name": "Personal Workspace",
        "org_type": "personal",
        "plan": "pro",
        "domain": "",
        "sso_provider": "none",
        "sso_config": {},
        "default_role_code": "user",
        "settings": {},
    }
    if not init_db():
        return [default_org]
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO organizations (id, name, org_type, plan, domain, sso_provider, sso_config, default_role_code, settings, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s::jsonb, NOW(), NOW())
            ON CONFLICT (id) DO NOTHING
            """,
            ("org_personal", "Personal Workspace", "personal", "pro", "", "none", "{}", "user", "{}"),
        )
        conn.execute(
            """
            INSERT INTO organizations (id, name, org_type, plan, domain, sso_provider, sso_config, default_role_code, settings, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s::jsonb, NOW(), NOW())
            ON CONFLICT (id) DO NOTHING
            """,
            ("org_individuals", "Lumina Individual Creators", "individual_pool", "standard", "", "none", "{}", "user", "{}"),
        )
        rows = conn.execute(
            """
            SELECT o.id, o.name, o.org_type, o.plan, o.domain, o.sso_provider, o.sso_config,
                   o.default_role_code, o.settings,
                   (SELECT COUNT(*) FROM users u WHERE u.org_id = o.id) AS user_count
            FROM organizations o
            ORDER BY CASE WHEN o.id = 'org_personal' THEN 0 ELSE 1 END, o.created_at ASC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def upsert_organization(
    org_id: str,
    name: str,
    org_type: str = "enterprise",
    plan: str = "enterprise",
    domain: str = "",
    sso_provider: str = "none",
    sso_config: dict[str, Any] | None = None,
    default_role_code: str = "user",
    settings: dict[str, Any] | None = None,
) -> bool:
    clean_id = "".join(ch for ch in org_id.strip().lower().replace(" ", "_") if ch.isalnum() or ch == "_")
    if not clean_id or not init_db():
        return False
    ensure_default_organizations()
    eff_type = "personal" if (clean_id == "org_personal" or org_type == "personal") else "enterprise"
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO organizations (id, name, org_type, plan, domain, sso_provider, sso_config, default_role_code, settings, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s::jsonb, NOW(), NOW())
            ON CONFLICT (id) DO UPDATE SET
                name = EXCLUDED.name,
                org_type = EXCLUDED.org_type,
                plan = EXCLUDED.plan,
                domain = EXCLUDED.domain,
                sso_provider = EXCLUDED.sso_provider,
                sso_config = EXCLUDED.sso_config,
                default_role_code = EXCLUDED.default_role_code,
                settings = EXCLUDED.settings,
                updated_at = NOW()
            """,
            (
                clean_id,
                name.strip() or clean_id,
                eff_type,
                plan.strip() or "enterprise",
                domain.strip().lower(),
                sso_provider.strip().lower() or "none",
                json.dumps(sso_config or {}),
                default_role_code.strip().lower() or "user",
                json.dumps(settings or {}),
            ),
        )
    return True


def delete_organization(org_id: str) -> bool:
    oid = org_id.strip().lower()
    if oid in {"org_personal", "org_individuals"} or not oid or not init_db():
        return False
    with get_conn() as conn:
        conn.execute("UPDATE users SET org_id = 'org_personal' WHERE org_id = %s", (oid,))
        conn.execute("UPDATE roles SET org_id = NULL WHERE org_id = %s", (oid,))
        res = conn.execute("DELETE FROM organizations WHERE id = %s", (oid,))
    return (res.rowcount or 0) > 0


def ensure_default_roles() -> list[dict[str, Any]]:
    """Ensure the built-in roles exist in PostgreSQL and return all roles."""
    if not init_db():
        return list(DEFAULT_ROLES)
    ensure_default_organizations()
    with get_conn() as conn:
        for r in DEFAULT_ROLES:
            conn.execute(
                """
                INSERT INTO roles (code, name, org_id, max_cultures, max_languages, allowed_tabs, can_manage_presets, can_manage_users, permissions, sort_order, updated_at)
                VALUES (%s, %s, NULL, %s, %s, %s::jsonb, %s, %s, %s::jsonb, %s, NOW())
                ON CONFLICT (code) DO UPDATE SET
                    permissions = CASE WHEN roles.permissions = '{}'::jsonb THEN EXCLUDED.permissions ELSE roles.permissions END
                """,
                (
                    r["code"],
                    r["name"],
                    r["max_cultures"],
                    r["max_languages"],
                    json.dumps(r["allowed_tabs"]),
                    r["can_manage_presets"],
                    r["can_manage_users"],
                    json.dumps(r["permissions"]),
                    r["sort_order"],
                ),
            )
        rows = conn.execute(
            "SELECT code, name, org_id, max_cultures, max_languages, allowed_tabs, allowed_languages, can_manage_presets, can_manage_users, permissions, sort_order FROM roles ORDER BY sort_order ASC, code ASC"
        ).fetchall()
    return [dict(x) for x in rows]


def upsert_role(
    code: str,
    name: str,
    max_cultures: int,
    max_languages: int,
    allowed_tabs: list[str],
    can_manage_presets: bool = False,
    can_manage_users: bool = False,
    permissions: dict[str, list[str]] | None = None,
    org_id: str | None = None,
    sort_order: int = 50,
    allowed_languages: list[str] | None = None,
) -> bool:
    clean_code = "".join(ch for ch in code.strip().lower().replace(" ", "_") if ch.isalnum() or ch == "_")
    if not clean_code or not init_db():
        return False
    ensure_default_roles()
    tabs = ["*"] if "*" in (allowed_tabs or []) else [str(t).strip() for t in (allowed_tabs or []) if str(t).strip()]
    if not tabs:
        tabs = ["skit"]
    langs = ["*"] if (not allowed_languages or "*" in allowed_languages) else [str(l).strip() for l in allowed_languages if str(l).strip()]
    clean_perms = permissions if isinstance(permissions, dict) else DEFAULT_ROLE_PERMS_USER
    eff_manage_presets = bool(can_manage_presets or "create" in (clean_perms.get("presets") or []))
    eff_manage_users = bool(can_manage_users or "create" in (clean_perms.get("admin") or []))
    clean_org = (org_id or "").strip().lower() or None
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO roles (code, name, org_id, max_cultures, max_languages, allowed_tabs, allowed_languages, can_manage_presets, can_manage_users, permissions, sort_order, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s::jsonb, %s, NOW())
            ON CONFLICT (code) DO UPDATE SET
                name = EXCLUDED.name,
                org_id = EXCLUDED.org_id,
                max_cultures = EXCLUDED.max_cultures,
                max_languages = EXCLUDED.max_languages,
                allowed_tabs = EXCLUDED.allowed_tabs,
                allowed_languages = EXCLUDED.allowed_languages,
                can_manage_presets = EXCLUDED.can_manage_presets,
                can_manage_users = EXCLUDED.can_manage_users,
                permissions = EXCLUDED.permissions,
                sort_order = EXCLUDED.sort_order,
                updated_at = NOW()
            """,
            (clean_code, name.strip() or clean_code, clean_org, max(0, int(max_cultures)), max(0, int(max_languages)), json.dumps(tabs), json.dumps(langs), eff_manage_presets, eff_manage_users, json.dumps(clean_perms), int(sort_order)),
        )
    return True


def delete_role(code: str) -> bool:
    c = code.strip().lower()
    if c in ("super_admin", "owner", "org_admin", "super_user", "contributor", "user", "billing_admin", "billing_reader", "monitor") or not init_db():
        return False
    with get_conn() as conn:
        conn.execute("UPDATE users SET role_code = 'user' WHERE role_code = %s", (c,))
        res = conn.execute("DELETE FROM roles WHERE code = %s", (c,))
    return (res.rowcount or 0) > 0


def list_all_users_rbac() -> list[dict[str, Any]]:
    if not init_db():
        return []
    ensure_default_roles()
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT u.email, u.name, u.plan, u.org_id, u.role_code, u.selected_cultures, u.selected_languages,
                   u.max_cultures_override, u.max_languages_override, u.allowed_tabs_override,
                   r.name AS role_name, o.name AS org_name, o.org_type AS org_type
            FROM users u
            LEFT JOIN roles r ON r.code = u.role_code
            LEFT JOIN organizations o ON o.id = u.org_id
            ORDER BY u.created_at ASC
            """
        ).fetchall()
    return [dict(r) for r in rows]


DEFAULT_PLAN_ENTITLEMENTS: dict[str, dict[str, Any]] = {
    "standard": {"code": "standard", "label": "Standard (Starter)", "max_languages": 1, "max_tabs": 5, "can_use_ai_studio_builder": False},
    "plus": {"code": "plus", "label": "Plus", "max_languages": 3, "max_tabs": 12, "can_use_ai_studio_builder": False},
    "pro": {"code": "pro", "label": "Pro", "max_languages": 5, "max_tabs": 22, "can_use_ai_studio_builder": False},
    "ultra": {"code": "ultra", "label": "Ultra", "max_languages": 10, "max_tabs": 38, "can_use_ai_studio_builder": False},
    "ultimate": {"code": "ultimate", "label": "Ultimate", "max_languages": 0, "max_tabs": 0, "can_use_ai_studio_builder": True},
    "enterprise": {"code": "enterprise", "label": "Enterprise", "max_languages": 0, "max_tabs": 0, "can_use_ai_studio_builder": True},
}


def normalize_plan_code(raw_plan: str) -> str:
    p = str(raw_plan or "standard").strip().lower()
    if "enterprise" in p:
        return "enterprise"
    if "ultimate" in p:
        return "ultimate"
    if "ultra" in p:
        return "ultra"
    if "pro" in p:
        return "pro"
    if "plus" in p:
        return "plus"
    return "standard"


def get_user_effective_access(email: str, plan_entitlements_override: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Compute effective org, role, subscription plan caps (languages & studios), and tab permissions."""
    em = str(email or "").strip().lower()
    default_sa = {
        "email": em,
        "org_id": "org_personal",
        "org_name": "Personal Workspace",
        "org_type": "personal",
        "role_code": "super_admin",
        "role_name": "Super Admin",
        "plan_code": "enterprise",
        "plan_label": "Enterprise",
        "max_cultures": 0,
        "max_languages": 0,
        "max_tabs": 0,
        "can_use_ai_studio_builder": True,
        "allowed_tabs": list(ALL_STUDIO_TABS),
        "can_manage_presets": True,
        "can_manage_users": True,
        "permissions": DEFAULT_ROLE_PERMS_ADMIN,
        "selected_cultures": [],
        "selected_languages": [],
        "selected_tabs": [],
        "all_tabs": list(ALL_STUDIO_TABS),
    }
    if not em or not init_db():
        return default_sa
    roles_map = {r["code"]: r for r in ensure_default_roles()}
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT u.email, u.plan, u.org_id, u.role_code, u.selected_cultures, u.selected_languages, u.selected_tabs,
                   u.max_cultures_override, u.max_languages_override, u.allowed_tabs_override,
                   o.name AS org_name, o.org_type AS org_type, o.plan AS org_plan
            FROM users u
            LEFT JOIN organizations o ON o.id = u.org_id
            WHERE u.email = %s
            """,
            (em,),
        ).fetchone()
    if not row:
        return default_sa
    rc = str(row["role_code"] or "super_admin")
    role = roles_map.get(rc) or roles_map.get("user") or DEFAULT_ROLES[0]
    raw_tabs = row["allowed_tabs_override"] if row["allowed_tabs_override"] is not None else role.get("allowed_tabs", ["*"])
    eff_tabs = list(ALL_STUDIO_TABS) if ("*" in (raw_tabs or [])) else [t for t in (raw_tabs or []) if t in ALL_STUDIO_TABS]
    if not eff_tabs:
        eff_tabs = list(ALL_STUDIO_TABS)
    ent_map = dict(DEFAULT_PLAN_ENTITLEMENTS)
    if isinstance(plan_entitlements_override, dict):
        for k, v in plan_entitlements_override.items():
            if isinstance(v, dict):
                ent_map[k] = {**ent_map.get(k, {}), **v}
    plan_code = normalize_plan_code(row["org_plan"] or row["plan"] or "pro")
    ent = ent_map.get(plan_code) or DEFAULT_PLAN_ENTITLEMENTS["pro"]
    is_unlimited_role = rc in {"super_admin", "owner"}
    plan_max_langs = 0 if is_unlimited_role else int(ent.get("max_languages") or 0)
    plan_max_tabs = 0 if is_unlimited_role else int(ent.get("max_tabs") or 0)
    can_ai_builder = True if is_unlimited_role else bool(ent.get("can_use_ai_studio_builder"))
    max_c = int(row["max_cultures_override"]) if row["max_cultures_override"] is not None else int(role.get("max_cultures") or 0)
    if row["max_languages_override"] is not None:
        max_l = int(row["max_languages_override"])
    elif plan_max_langs > 0:
        max_l = plan_max_langs
    else:
        max_l = 0 if is_unlimited_role else int(role.get("max_languages") or 0)
    sel_tabs = [str(x) for x in (row["selected_tabs"] or []) if str(x).strip()]
    raw_langs = role.get("allowed_languages") or ["*"]
    eff_role_langs = [] if ("*" in raw_langs) else [str(l).strip() for l in raw_langs if str(l).strip()]
    perms_dict = dict(role.get("permissions") or DEFAULT_ROLE_PERMS_USER)
    prod_perms = set(perms_dict.get("productions") or [])
    pub_perms = set(perms_dict.get("publish") or [])
    return {
        "email": em,
        "org_id": str(row["org_id"] or "org_personal"),
        "org_name": str(row["org_name"] or "Personal Workspace"),
        "org_type": str(row["org_type"] or "personal"),
        "role_code": rc,
        "role_name": str(role.get("name") or rc),
        "plan_code": plan_code,
        "plan_label": str(ent.get("label") or plan_code.title()),
        "max_cultures": max_c,
        "max_languages": max_l,
        "max_tabs": plan_max_tabs,
        "can_use_ai_studio_builder": can_ai_builder,
        "allowed_tabs": eff_tabs,
        "allowed_languages": eff_role_langs,
        "can_produce": is_unlimited_role or ("create" in prod_perms),
        "can_edit": is_unlimited_role or ("edit" in prod_perms) or ("create" in prod_perms),
        "can_publish": is_unlimited_role or ("publish" in pub_perms) or ("create" in pub_perms),
        "can_approve": is_unlimited_role or ("approve" in prod_perms),
        "view_only": (not is_unlimited_role) and ("create" not in prod_perms) and ("edit" not in prod_perms),
        "can_manage_presets": bool(role.get("can_manage_presets")),
        "can_manage_users": bool(role.get("can_manage_users")),
        "permissions": perms_dict,
        "selected_cultures": list(row["selected_cultures"] or []),
        "selected_languages": eff_role_langs if eff_role_langs else list(row["selected_languages"] or []),
        "selected_tabs": sel_tabs,
        "all_tabs": list(ALL_STUDIO_TABS),
    }


def update_user_studio_selection(email: str, selected_languages: list[str] | None = None, selected_tabs: list[str] | None = None) -> bool:
    em = str(email or "").strip().lower()
    if not em or not init_db():
        return False
    with get_conn() as conn:
        if selected_languages is not None:
            conn.execute("UPDATE users SET selected_languages = %s::jsonb WHERE email = %s", (json.dumps(selected_languages), em))
        if selected_tabs is not None:
            conn.execute("UPDATE users SET selected_tabs = %s::jsonb WHERE email = %s", (json.dumps(selected_tabs), em))
    return True


def update_user_preferences(email: str, selected_cultures: list[str], selected_languages: list[str]) -> dict[str, Any]:
    em = str(email or "").strip().lower()
    if not em or not init_db():
        return get_user_effective_access(em)
    acc = get_user_effective_access(em)
    c_list = [str(x).strip() for x in (selected_cultures or []) if str(x).strip()]
    l_list = [str(x).strip() for x in (selected_languages or []) if str(x).strip()]
    if acc["max_cultures"] > 0:
        c_list = c_list[: acc["max_cultures"]]
    if acc["max_languages"] > 0:
        l_list = l_list[: acc["max_languages"]]
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET selected_cultures = %s::jsonb, selected_languages = %s::jsonb WHERE email = %s",
            (json.dumps(c_list), json.dumps(l_list), em),
        )
    return get_user_effective_access(em)


def admin_update_user_rbac(
    email: str,
    role_code: str,
    org_id: str | None = None,
    selected_cultures: list[str] | None = None,
    selected_languages: list[str] | None = None,
    max_cultures_override: int | None = None,
    max_languages_override: int | None = None,
) -> bool:
    em = str(email or "").strip().lower()
    if not em or not init_db():
        return False
    ensure_default_roles()
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE users
            SET role_code = %s,
                org_id = COALESCE(%s, org_id),
                selected_cultures = COALESCE(%s::jsonb, selected_cultures),
                selected_languages = COALESCE(%s::jsonb, selected_languages),
                max_cultures_override = %s,
                max_languages_override = %s
            WHERE email = %s
            """,
            (
                role_code.strip().lower(),
                (org_id.strip().lower() if org_id else None),
                json.dumps(selected_cultures) if selected_cultures is not None else None,
                json.dumps(selected_languages) if selected_languages is not None else None,
                max_cultures_override,
                max_languages_override,
                em,
            ),
        )
    return True


def get_org_wallet(org_id: str = "org_personal") -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    default_alloc = {"vast": 0.0, "gemini": 0.0, "fal": 0.0, "suno": 0.0}
    if not init_db():
        return {
            "org_id": oid,
            "balance_usd": 25.0,
            "credits_per_usd": 100,
            "ai_credits": 2500,
            "spent_total_usd": 0.0,
            "provider_allocations": default_alloc,
            "ledger": [],
        }
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO org_wallets (org_id, balance_usd, credits_per_usd, spent_total_usd, provider_allocations)
            VALUES (%s, 25.0, 100, 0.0, %s::jsonb)
            ON CONFLICT (org_id) DO NOTHING
            """,
            (oid, json.dumps(default_alloc)),
        )
        row = conn.execute("SELECT * FROM org_wallets WHERE org_id = %s", (oid,)).fetchone()
        led_rows = conn.execute(
            "SELECT id, user_email, entry_type, provider, amount_usd, ai_credits, description, created_at FROM billing_ledger WHERE org_id = %s ORDER BY created_at DESC LIMIT 25",
            (oid,),
        ).fetchall()
    bal = float(row["balance_usd"]) if row else 25.0
    cpu = int(row["credits_per_usd"]) if row else 100
    alloc = dict(default_alloc)
    if row and isinstance(row.get("provider_allocations"), dict):
        for k, v in row["provider_allocations"].items():
            alloc[str(k)] = round(float(v or 0.0), 4)
    ledger = [
        {
            "id": int(r["id"]),
            "user_email": r["user_email"],
            "entry_type": r["entry_type"],
            "provider": r["provider"],
            "amount_usd": round(float(r["amount_usd"] or 0.0), 4),
            "ai_credits": int(r["ai_credits"] or 0),
            "description": r["description"],
            "created_at": r["created_at"].isoformat() if r.get("created_at") else "",
        }
        for r in led_rows
    ]
    return {
        "org_id": oid,
        "balance_usd": round(bal, 4),
        "credits_per_usd": cpu,
        "ai_credits": int(round(bal * cpu)),
        "spent_total_usd": round(float(row["spent_total_usd"] or 0.0), 4) if row else 0.0,
        "provider_allocations": alloc,
        "ledger": ledger,
    }


def add_org_wallet_credits(
    org_id: str,
    user_email: str,
    amount_usd: float,
    provider: str = "wallet",
    description: str = "",
) -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    prov = str(provider or "wallet").strip().lower()
    amt = round(max(0.0, float(amount_usd or 0.0)), 4)
    w = get_org_wallet(oid)
    if amt <= 0 or not init_db():
        return w
    cpu = int(w.get("credits_per_usd") or 100)
    credits = int(round(amt * cpu))
    alloc = dict(w.get("provider_allocations") or {"vast": 0.0, "gemini": 0.0, "fal": 0.0, "suno": 0.0})
    new_bal = float(w["balance_usd"])
    entry_type = "topup"
    if prov == "wallet":
        new_bal = round(new_bal + amt, 4)
        desc = description or f"Added ${amt:.2f} ({credits:,} AI Credits) to Lumina Unified Wallet"
    else:
        # Allocate/top-up a specific upstream provider pool (Vast.ai / Gemini / fal.ai / Suno)
        # Also reflects in total available studio balance so the user has one unified view
        new_bal = round(new_bal + amt, 4)
        alloc[prov] = round(float(alloc.get(prov, 0.0)) + amt, 4)
        entry_type = "provider_topup"
        desc = description or f"Added ${amt:.2f} ({credits:,} AI Credits) allocated to {prov.upper()}"
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE org_wallets
            SET balance_usd = %s,
                provider_allocations = %s::jsonb,
                updated_at = NOW()
            WHERE org_id = %s
            """,
            (new_bal, json.dumps(alloc), oid),
        )
        conn.execute(
            """
            INSERT INTO billing_ledger (org_id, user_email, entry_type, provider, amount_usd, ai_credits, description)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (oid, str(user_email or ""), entry_type, prov, amt, credits, desc),
        )
    return get_org_wallet(oid)


def get_health_summary() -> dict[str, Any]:
    if not is_available():
        return {"online": False, "detail": "psycopg not installed or DATABASE_URL unset"}
    try:
        init_db()
        with get_conn() as conn:
            counts = {}
            for tbl in ("users", "user_sessions", "productions", "artifacts", "jobs", "channels", "media_studio_items"):
                row = conn.execute(f"SELECT COUNT(*) AS c FROM {tbl}").fetchone()
                counts[tbl] = int(row["c"]) if row else 0
            active_sess = conn.execute(
                "SELECT COUNT(*) AS c FROM user_sessions WHERE is_active = TRUE AND expires_at > NOW()"
            ).fetchone()
            counts["active_sessions"] = int(active_sess["c"]) if active_sess else 0
        return {
            "online": True,
            "storage_backend": "local (Azure Blob / S3 ready)",
            "counts": counts,
            "detail": (
                f"PostgreSQL 17 • {counts['users']} users ({counts['active_sessions']} active sessions) • "
                f"{counts['productions']} productions • {counts['artifacts']} artifacts • "
                f"{counts['jobs']} jobs • {counts['channels']} channels"
            ),
        }
    except Exception as exc:
        return {"online": False, "detail": f"PostgreSQL error: {exc}"}
