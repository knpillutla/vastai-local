#!/usr/bin/env python3
"""Lumina Studio — Isolated Azure Blob Storage Adapter (`azure-blob-storage`, port 8779).

Implements the standard Lumina Object Storage Provider HTTP contract for Azure Blob (BYOS / Enterprise):
  GET    /health
  POST   /objects/upload
  GET    /objects/presign?key=...&expires_sec=3600
  GET    /objects/list?prefix=...
  DELETE /objects?key=...
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from azure.storage.blob import BlobSasPermissions, BlobServiceClient, generate_blob_sas
from fastapi import FastAPI, File, Form, UploadFile

app = FastAPI(title="Azure Blob Storage Adapter", version="1.0.0")


def _az_cfg() -> dict[str, str]:
    return {
        "connection_string": os.environ.get("AZURE_STORAGE_CONNECTION_STRING", "").strip(),
        "container": os.environ.get("AZURE_STORAGE_CONTAINER", "lumina-media").strip(),
    }


def _client():
    c = _az_cfg()
    if not c["connection_string"]:
        return None, c
    svc = BlobServiceClient.from_connection_string(c["connection_string"])
    return svc, c


@app.get("/health")
def health() -> dict[str, Any]:
    svc, c = _client()
    return {
        "ok": True,
        "service": "azure-blob-storage",
        "provider": "azure_blob",
        "configured": svc is not None,
        "container": c["container"],
        "mode": "live" if svc is not None else "sandbox",
    }


@app.post("/objects/upload")
async def upload_object(key: str = Form(...), file: UploadFile = File(...)) -> dict[str, Any]:
    svc, c = _client()
    raw = await file.read()
    if svc is None:
        return {"ok": True, "provider": "azure_blob", "mode": "sandbox", "key": key, "size_bytes": len(raw), "uri": f"azblob://sandbox/{key}"}
    cc = svc.get_container_client(c["container"])
    try:
        cc.create_container()
    except Exception:
        pass
    cc.upload_blob(name=key, data=raw, overwrite=True)
    return {"ok": True, "provider": "azure_blob", "mode": "live", "container": c["container"], "key": key, "size_bytes": len(raw), "uri": f"azblob://{c['container']}/{key}"}


@app.get("/objects/presign")
def presign_object(key: str, expires_sec: int = 3600) -> dict[str, Any]:
    svc, c = _client()
    if svc is None:
        return {"ok": True, "provider": "azure_blob", "mode": "sandbox", "key": key, "url": f"https://azblob-sandbox.local/{c['container']}/{key}"}
    acc_name = svc.account_name
    acc_key = svc.credential.account_key if hasattr(svc.credential, "account_key") else ""
    sas = generate_blob_sas(
        account_name=acc_name,
        container_name=c["container"],
        blob_name=key,
        account_key=acc_key,
        permission=BlobSasPermissions(read=True),
        expiry=datetime.now(timezone.utc) + timedelta(seconds=max(60, min(86400, expires_sec))),
    )
    url = f"https://{acc_name}.blob.core.windows.net/{c['container']}/{key}?{sas}"
    return {"ok": True, "provider": "azure_blob", "mode": "live", "key": key, "url": url}


@app.get("/objects/list")
def list_objects(prefix: str = "", limit: int = 100) -> dict[str, Any]:
    svc, c = _client()
    if svc is None:
        return {"ok": True, "provider": "azure_blob", "mode": "sandbox", "objects": []}
    cc = svc.get_container_client(c["container"])
    objs = []
    for b in cc.list_blobs(name_starts_with=prefix or None):
        objs.append({"key": b.name, "size_bytes": int(b.size or 0), "last_modified": b.last_modified.isoformat() if b.last_modified else ""})
        if len(objs) >= limit:
            break
    return {"ok": True, "provider": "azure_blob", "mode": "live", "container": c["container"], "objects": objs}


@app.delete("/objects")
def delete_object(key: str) -> dict[str, Any]:
    svc, c = _client()
    if svc is None:
        return {"ok": True, "provider": "azure_blob", "mode": "sandbox", "deleted": key}
    svc.get_container_client(c["container"]).delete_blob(key)
    return {"ok": True, "provider": "azure_blob", "mode": "live", "deleted": key}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8779"))
    uvicorn.run(app, host="0.0.0.0", port=port)
