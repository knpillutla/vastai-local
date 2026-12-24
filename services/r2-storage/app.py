#!/usr/bin/env python3
"""Lumina Studio — Isolated Cloudflare R2 Storage Adapter (`r2-storage`, port 8777).

Implements the standard Lumina Object Storage Provider HTTP contract ($0 egress):
  GET    /health
  POST   /objects/upload
  GET    /objects/presign?key=...&expires_sec=3600
  GET    /objects/list?prefix=...
  DELETE /objects?key=...
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config
from fastapi import FastAPI, File, Form, HTTPException, UploadFile

app = FastAPI(title="Cloudflare R2 Storage Adapter", version="1.0.0")

CONFIG_PATH = Path(os.environ.get("CONFIG_PATH", "/app/config.toml"))


def _r2_cfg() -> dict[str, str]:
    acc = os.environ.get("R2_ACCOUNT_ID", "").strip()
    ak = os.environ.get("R2_ACCESS_KEY_ID", "").strip()
    sk = os.environ.get("R2_SECRET_ACCESS_KEY", "").strip()
    bkt = os.environ.get("R2_BUCKET", "").strip()
    ep = os.environ.get("R2_ENDPOINT_URL", "").strip()
    if (not ak or not sk) and CONFIG_PATH.exists():
        try:
            raw = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8")).get("r2") or {}
            acc = acc or str(raw.get("account_id") or "").strip()
            ak = ak or str(raw.get("access_key_id") or "").strip()
            sk = sk or str(raw.get("secret_access_key") or "").strip()
            bkt = bkt or str(raw.get("bucket") or raw.get("bucket_name") or "").strip()
            ep = ep or str(raw.get("endpoint_url") or "").strip()
        except Exception:
            pass
    if not ep and acc:
        ep = f"https://{acc}.r2.cloudflarestorage.com"
    return {"account_id": acc, "access_key_id": ak, "secret_access_key": sk, "bucket": bkt, "endpoint_url": ep}


def _client():
    c = _r2_cfg()
    if not (c["access_key_id"] and c["secret_access_key"] and c["endpoint_url"] and c["bucket"]):
        return None, c
    s3 = boto3.client(
        "s3",
        endpoint_url=c["endpoint_url"],
        aws_access_key_id=c["access_key_id"],
        aws_secret_access_key=c["secret_access_key"],
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )
    return s3, c


@app.get("/health")
def health() -> dict[str, Any]:
    s3, c = _client()
    return {
        "ok": True,
        "service": "r2-storage",
        "provider": "r2",
        "egress_cost": "$0/GB",
        "configured": s3 is not None,
        "bucket": c["bucket"] or "(not set)",
        "mode": "live" if s3 is not None else "sandbox",
    }


@app.post("/objects/upload")
async def upload_object(key: str = Form(...), file: UploadFile = File(...)) -> dict[str, Any]:
    s3, c = _client()
    raw = await file.read()
    if s3 is None:
        return {"ok": True, "provider": "r2", "mode": "sandbox", "key": key, "size_bytes": len(raw), "uri": f"r2://sandbox/{key}"}
    s3.put_object(Bucket=c["bucket"], Key=key, Body=raw, ContentType=file.content_type or "application/octet-stream")
    return {"ok": True, "provider": "r2", "mode": "live", "bucket": c["bucket"], "key": key, "size_bytes": len(raw), "uri": f"r2://{c['bucket']}/{key}"}


@app.get("/objects/presign")
def presign_object(key: str, expires_sec: int = 3600) -> dict[str, Any]:
    s3, c = _client()
    if s3 is None:
        return {"ok": True, "provider": "r2", "mode": "sandbox", "key": key, "url": f"https://r2-sandbox.local/{key}"}
    url = s3.generate_presigned_url("get_object", Params={"Bucket": c["bucket"], "Key": key}, ExpiresIn=max(60, min(86400, expires_sec)))
    return {"ok": True, "provider": "r2", "mode": "live", "key": key, "url": url}


@app.get("/objects/list")
def list_objects(prefix: str = "", limit: int = 100) -> dict[str, Any]:
    s3, c = _client()
    if s3 is None:
        return {"ok": True, "provider": "r2", "mode": "sandbox", "objects": []}
    resp = s3.list_objects_v2(Bucket=c["bucket"], Prefix=prefix, MaxKeys=min(500, max(1, limit)))
    objs = [{"key": o["Key"], "size_bytes": int(o.get("Size") or 0), "last_modified": o["LastModified"].isoformat()} for o in (resp.get("Contents") or [])]
    return {"ok": True, "provider": "r2", "mode": "live", "bucket": c["bucket"], "objects": objs}


@app.delete("/objects")
def delete_object(key: str) -> dict[str, Any]:
    s3, c = _client()
    if s3 is None:
        return {"ok": True, "provider": "r2", "mode": "sandbox", "deleted": key}
    s3.delete_object(Bucket=c["bucket"], Key=key)
    return {"ok": True, "provider": "r2", "mode": "live", "deleted": key}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8777"))
    uvicorn.run(app, host="0.0.0.0", port=port)
