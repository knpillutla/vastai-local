#!/usr/bin/env python3
"""Lumina Studio — Isolated AWS S3 Storage Adapter (`aws-s3-storage`, port 8778).

Implements the standard Lumina Object Storage Provider HTTP contract for AWS S3 (BYOS / Enterprise):
  GET    /health
  POST   /objects/upload
  GET    /objects/presign?key=...&expires_sec=3600
  GET    /objects/list?prefix=...
  DELETE /objects?key=...
"""

from __future__ import annotations

import os
from typing import Any

import boto3
from fastapi import FastAPI, File, Form, UploadFile

app = FastAPI(title="AWS S3 Storage Adapter", version="1.0.0")


def _s3_cfg() -> dict[str, str]:
    return {
        "access_key_id": os.environ.get("AWS_ACCESS_KEY_ID", "").strip(),
        "secret_access_key": os.environ.get("AWS_SECRET_ACCESS_KEY", "").strip(),
        "region": os.environ.get("AWS_REGION", "us-east-1").strip(),
        "bucket": os.environ.get("AWS_S3_BUCKET", "").strip(),
    }


def _client():
    c = _s3_cfg()
    if not (c["access_key_id"] and c["secret_access_key"] and c["bucket"]):
        return None, c
    s3 = boto3.client(
        "s3",
        aws_access_key_id=c["access_key_id"],
        aws_secret_access_key=c["secret_access_key"],
        region_name=c["region"],
    )
    return s3, c


@app.get("/health")
def health() -> dict[str, Any]:
    s3, c = _client()
    return {
        "ok": True,
        "service": "aws-s3-storage",
        "provider": "aws_s3",
        "region": c["region"],
        "configured": s3 is not None,
        "bucket": c["bucket"] or "(not set)",
        "mode": "live" if s3 is not None else "sandbox",
    }


@app.post("/objects/upload")
async def upload_object(key: str = Form(...), file: UploadFile = File(...)) -> dict[str, Any]:
    s3, c = _client()
    raw = await file.read()
    if s3 is None:
        return {"ok": True, "provider": "aws_s3", "mode": "sandbox", "key": key, "size_bytes": len(raw), "uri": f"s3://sandbox/{key}"}
    s3.put_object(Bucket=c["bucket"], Key=key, Body=raw, ContentType=file.content_type or "application/octet-stream")
    return {"ok": True, "provider": "aws_s3", "mode": "live", "bucket": c["bucket"], "key": key, "size_bytes": len(raw), "uri": f"s3://{c['bucket']}/{key}"}


@app.get("/objects/presign")
def presign_object(key: str, expires_sec: int = 3600) -> dict[str, Any]:
    s3, c = _client()
    if s3 is None:
        return {"ok": True, "provider": "aws_s3", "mode": "sandbox", "key": key, "url": f"https://s3-sandbox.local/{key}"}
    url = s3.generate_presigned_url("get_object", Params={"Bucket": c["bucket"], "Key": key}, ExpiresIn=max(60, min(86400, expires_sec)))
    return {"ok": True, "provider": "aws_s3", "mode": "live", "key": key, "url": url}


@app.get("/objects/list")
def list_objects(prefix: str = "", limit: int = 100) -> dict[str, Any]:
    s3, c = _client()
    if s3 is None:
        return {"ok": True, "provider": "aws_s3", "mode": "sandbox", "objects": []}
    resp = s3.list_objects_v2(Bucket=c["bucket"], Prefix=prefix, MaxKeys=min(500, max(1, limit)))
    objs = [{"key": o["Key"], "size_bytes": int(o.get("Size") or 0), "last_modified": o["LastModified"].isoformat()} for o in (resp.get("Contents") or [])]
    return {"ok": True, "provider": "aws_s3", "mode": "live", "bucket": c["bucket"], "objects": objs}


@app.delete("/objects")
def delete_object(key: str) -> dict[str, Any]:
    s3, c = _client()
    if s3 is None:
        return {"ok": True, "provider": "aws_s3", "mode": "sandbox", "deleted": key}
    s3.delete_object(Bucket=c["bucket"], Key=key)
    return {"ok": True, "provider": "aws_s3", "mode": "live", "deleted": key}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8778"))
    uvicorn.run(app, host="0.0.0.0", port=port)
