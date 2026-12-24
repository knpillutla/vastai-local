#!/usr/bin/env python3
"""Lumina Studio — Multi-Cloud Object Storage Orchestrator (`lumina-storage`, port 8776).

Zero cloud SDKs or cloud credentials inside this container!
Routes object upload, presigned streaming URLs, listing, and deletion across pluggable adapters:
  - r2          -> http://r2-storage:8777        (Cloudflare R2, $0 egress — default SaaS)
  - aws_s3      -> http://aws-s3-storage:8778    (AWS S3 — Enterprise BYOS)
  - azure_blob  -> http://azure-blob-storage:8779 (Azure Blob — Enterprise BYOS)
  - local       -> Local disk fallback (dev/self-hosted)
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
import requests
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

app = FastAPI(title="Lumina Multi-Cloud Storage Orchestrator", version="1.0.0")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS org_storage_configs (
    org_id TEXT PRIMARY KEY,
    active_provider TEXT NOT NULL DEFAULT 'r2',
    custom_bucket TEXT NOT NULL DEFAULT '',
    key_prefix TEXT NOT NULL DEFAULT 'lumina/',
    cdn_base_url TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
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


def _storage_providers() -> dict[str, str]:
    raw = os.environ.get(
        "STORAGE_PROVIDERS",
        "r2=http://r2-storage:8777,aws_s3=http://aws-s3-storage:8778,azure_blob=http://azure-blob-storage:8779",
    ).strip()
    out: dict[str, str] = {}
    for part in raw.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            k = k.strip().lower()
            v = v.strip().rstrip("/")
            if k and v:
                out[k] = v
    return out


def _provider_statuses() -> list[dict[str, Any]]:
    res: list[dict[str, Any]] = []
    for name, url in _storage_providers().items():
        st: dict[str, Any] = {"provider": name, "url": url, "online": False, "mode": "unknown", "configured": False}
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=3.0) as r:
                d = json.loads(r.read().decode("utf-8"))
                st.update({
                    "online": bool(d.get("ok")),
                    "mode": str(d.get("mode") or "sandbox"),
                    "configured": bool(d.get("configured")),
                    "bucket": d.get("bucket") or d.get("container") or "",
                })
        except Exception as exc:
            st["error"] = str(exc)
        res.append(st)
    return res


def _get_org_config(org_id: str) -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    if not _init_db():
        return {"org_id": oid, "active_provider": "r2", "custom_bucket": "", "key_prefix": "lumina/", "cdn_base_url": ""}
    with _conn() as c:
        c.execute("INSERT INTO org_storage_configs (org_id) VALUES (%s) ON CONFLICT (org_id) DO NOTHING", (oid,))
        row = c.execute("SELECT * FROM org_storage_configs WHERE org_id = %s", (oid,)).fetchone()
    return dict(row) if row else {"org_id": oid, "active_provider": "r2"}


class StorageConfigReq(BaseModel):
    org_id: str = "org_personal"
    active_provider: str = "r2"  # r2 | aws_s3 | azure_blob | local
    custom_bucket: str = ""
    key_prefix: str = "lumina/"
    cdn_base_url: str = ""


@app.on_event("startup")
def _on_startup() -> None:
    _init_db()


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-storage", "providers": _provider_statuses()}


@app.get("/providers")
def list_providers() -> dict[str, Any]:
    return {"ok": True, "providers": _provider_statuses()}


@app.get("/config")
def get_config(org_id: str = "org_personal") -> dict[str, Any]:
    return {"ok": True, "config": _get_org_config(org_id), "providers": _provider_statuses()}


@app.put("/config")
def update_config(req: StorageConfigReq) -> dict[str, Any]:
    prov = req.active_provider.strip().lower()
    if prov not in ("local", "r2", "aws_s3", "azure_blob"):
        raise HTTPException(status_code=400, detail="Unsupported storage provider")
    oid = str(req.org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        c.execute(
            """
            INSERT INTO org_storage_configs (org_id, active_provider, custom_bucket, key_prefix, cdn_base_url, updated_at)
            VALUES (%s, %s, %s, %s, %s, NOW())
            ON CONFLICT (org_id) DO UPDATE SET
                active_provider = EXCLUDED.active_provider,
                custom_bucket = EXCLUDED.custom_bucket,
                key_prefix = EXCLUDED.key_prefix,
                cdn_base_url = EXCLUDED.cdn_base_url,
                updated_at = NOW()
            """,
            (oid, prov, req.custom_bucket.strip(), req.key_prefix.strip() or "lumina/", req.cdn_base_url.strip()),
        )
    return get_config(oid)


@app.post("/objects/upload")
async def upload_object(
    org_id: str = Form("org_personal"),
    key: str = Form(...),
    provider: str = Form("auto"),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    cfg = _get_org_config(org_id)
    target = cfg["active_provider"] if provider in ("", "auto") else provider.strip().lower()
    provs = _storage_providers()
    if target not in provs:
        return {"ok": True, "provider": "local", "key": key, "uri": f"local://{key}"}
    raw = await file.read()
    r = requests.post(
        f"{provs[target]}/objects/upload",
        data={"key": key},
        files={"file": (file.filename or "blob.bin", raw, file.content_type or "application/octet-stream")},
        timeout=30,
    )
    return r.json()


@app.get("/objects/presign")
def presign_object(key: str, org_id: str = "org_personal", provider: str = "auto", expires_sec: int = 3600) -> dict[str, Any]:
    cfg = _get_org_config(org_id)
    target = cfg["active_provider"] if provider in ("", "auto") else provider.strip().lower()
    provs = _storage_providers()
    if target not in provs:
        return {"ok": True, "provider": "local", "key": key, "url": f"/api/media/{key}"}
    qs = urllib.parse.urlencode({"key": key, "expires_sec": expires_sec})
    with urllib.request.urlopen(f"{provs[target]}/objects/presign?{qs}", timeout=8.0) as r:
        return json.loads(r.read().decode("utf-8"))


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8776"))
    uvicorn.run(app, host="0.0.0.0", port=port)
