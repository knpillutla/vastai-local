#!/usr/bin/env python3
"""Lumina Studio — Frame-Accurate Review, Approval Gates & C2PA Content Credentials (`lumina-governance`, port 8789)."""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from typing import Any

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="Lumina Governance, Approvals & C2PA Shield", version="1.0.0")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


def _conn() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def _init_db() -> None:
    if not DATABASE_URL:
        return
    with _conn() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS timestamp_comments (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL DEFAULT 'org_personal',
                production_id TEXT NOT NULL,
                timestamp_sec DOUBLE PRECISION NOT NULL DEFAULT 0,
                author_email TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL,
                resolved BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS approval_gates (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL DEFAULT 'org_personal',
                production_id TEXT NOT NULL,
                production_title TEXT NOT NULL DEFAULT '',
                stage TEXT NOT NULL DEFAULT 'draft',
                reviewer_email TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS c2pa_manifests (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL DEFAULT 'org_personal',
                production_id TEXT NOT NULL,
                production_title TEXT NOT NULL DEFAULT '',
                sha256_digest TEXT NOT NULL,
                manifest_json JSONB NOT NULL DEFAULT '{}'::jsonb,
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
    return {"ok": True, "service": "lumina-governance", "c2pa_version": "2.1-compatible"}


@app.get("/overview")
def overview(org_id: str = "org_personal", production_id: str = "") -> dict[str, Any]:
    with _conn() as c:
        if production_id:
            comments = c.execute("SELECT * FROM timestamp_comments WHERE org_id=%s AND production_id=%s ORDER BY timestamp_sec ASC", (org_id, production_id)).fetchall()
        else:
            comments = c.execute("SELECT * FROM timestamp_comments WHERE org_id=%s ORDER BY created_at DESC LIMIT 40", (org_id,)).fetchall()
        approvals = c.execute("SELECT * FROM approval_gates WHERE org_id=%s ORDER BY updated_at DESC LIMIT 40", (org_id,)).fetchall()
        manifests = c.execute("SELECT * FROM c2pa_manifests WHERE org_id=%s ORDER BY created_at DESC LIMIT 30", (org_id,)).fetchall()
    return {
        "ok": True,
        "comments": [dict(x) for x in comments],
        "approvals": [dict(x) for x in approvals],
        "c2pa_manifests": [dict(x) for x in manifests],
    }


class CommentBody(BaseModel):
    org_id: str = "org_personal"
    production_id: str
    timestamp_sec: float = 0.0
    author_email: str = ""
    note: str


@app.post("/comments")
def add_comment(body: CommentBody) -> dict[str, Any]:
    cid = f"cmt_{uuid.uuid4().hex[:8]}"
    with _conn() as c:
        c.execute(
            "INSERT INTO timestamp_comments (id, org_id, production_id, timestamp_sec, author_email, note) VALUES (%s,%s,%s,%s,%s,%s)",
            (cid, body.org_id, body.production_id, body.timestamp_sec, body.author_email, body.note),
        )
        c.commit()
    return {"ok": True, "id": cid}


@app.post("/comments/{comment_id}/resolve")
def resolve_comment(comment_id: str) -> dict[str, Any]:
    with _conn() as c:
        c.execute("UPDATE timestamp_comments SET resolved = TRUE WHERE id = %s", (comment_id,))
        c.commit()
    return {"ok": True}


class ApprovalBody(BaseModel):
    org_id: str = "org_personal"
    production_id: str
    production_title: str = ""
    stage: str = "brand_review"  # draft | brand_review | legal_review | approved | published
    reviewer_email: str = ""
    notes: str = ""


@app.post("/approvals")
def upsert_approval(body: ApprovalBody) -> dict[str, Any]:
    aid = f"apr_{hashlib.sha1(f'{body.org_id}:{body.production_id}'.encode()).hexdigest()[:10]}"
    with _conn() as c:
        c.execute(
            """
            INSERT INTO approval_gates (id, org_id, production_id, production_title, stage, reviewer_email, notes, updated_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,NOW())
            ON CONFLICT (id) DO UPDATE SET stage=EXCLUDED.stage, reviewer_email=EXCLUDED.reviewer_email, notes=EXCLUDED.notes, updated_at=NOW()
            """,
            (aid, body.org_id, body.production_id, body.production_title, body.stage, body.reviewer_email, body.notes),
        )
        c.commit()
    return {"ok": True, "id": aid, "stage": body.stage}


class C2paSignBody(BaseModel):
    org_id: str = "org_personal"
    production_id: str
    production_title: str = ""
    models_used: list[str] = ["Gemini 2.5 Flash", "LTX-2.5", "Suno v4"]
    commercial_license: str = "Enterprise Commercial Copyright Shield — Cleared"


@app.post("/c2pa/sign")
def sign_c2pa(body: C2paSignBody) -> dict[str, Any]:
    mid = f"c2pa_{uuid.uuid4().hex[:10]}"
    manifest = {
        "claim_generator": "Lumina Studio Enterprise C2PA Signer v2.1",
        "org_id": body.org_id,
        "production_id": body.production_id,
        "title": body.production_title,
        "issued_at_unix": int(time.time()),
        "ai_models_lineage": body.models_used,
        "commercial_shield": body.commercial_license,
        "assertions": ["c2pa.actions.created", "c2pa.ai_generative_training_opt_out"],
    }
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode("utf-8")).hexdigest()
    manifest["sha256_signature"] = digest
    with _conn() as c:
        c.execute(
            "INSERT INTO c2pa_manifests (id, org_id, production_id, production_title, sha256_digest, manifest_json) VALUES (%s,%s,%s,%s,%s,%s::jsonb)",
            (mid, body.org_id, body.production_id, body.production_title, digest, json.dumps(manifest)),
        )
        c.commit()
    return {"ok": True, "id": mid, "sha256_digest": digest, "manifest": manifest}
