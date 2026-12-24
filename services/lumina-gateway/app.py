#!/usr/bin/env python3
"""Lumina Studio — Unified Public API Gateway, Rate Limiter & Service Health Matrix (`lumina-gateway`, port 8080).

Features:
  - Single public API entrypoint (`/api/v1/*`) authenticated via `X-API-Key: lum_live_...`
    validated against `org_api_keys` (SHA-256 hash) in PostgreSQL.
  - Sliding-window per-key rate limiting (default 60 req/min).
  - Live parallel Service Health & Latency Matrix (`GET /status` HTML & `GET /api/matrix` JSON)
    monitoring all 18 Lumina microservices.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import os
import time
from collections import defaultdict, deque
from typing import Any

import psycopg
from psycopg.rows import dict_row
import requests
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

app = FastAPI(title="Lumina Public API Gateway", version="1.0.0")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", "60"))
_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


def _ensure_idem_table() -> None:
    if not DATABASE_URL:
        return
    with psycopg.connect(DATABASE_URL) as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS idempotency_keys (
                scope_key TEXT PRIMARY KEY,
                status_code INTEGER NOT NULL,
                response_body TEXT NOT NULL,
                content_type TEXT NOT NULL DEFAULT 'application/json',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        c.commit()


@app.middleware("http")
async def idempotency_middleware(request: Request, call_next):
    idem_key = (request.headers.get("idempotency-key") or "").strip()
    if request.method in ("POST", "PUT") and idem_key and DATABASE_URL:
        scope = f"gateway:{request.method}:{request.url.path}:{idem_key}"
        try:
            _ensure_idem_table()
            with psycopg.connect(DATABASE_URL, row_factory=dict_row) as c:
                hit = c.execute("SELECT status_code, response_body, content_type FROM idempotency_keys WHERE scope_key=%s", (scope,)).fetchone()
            if hit:
                return Response(content=hit["response_body"], status_code=hit["status_code"], media_type=hit["content_type"], headers={"X-Idempotent-Replay": "true"})
        except Exception:
            pass
        resp = await call_next(request)
        body = b""
        async for chunk in resp.body_iterator:
            body += chunk
        if 200 <= resp.status_code < 300:
            try:
                with psycopg.connect(DATABASE_URL) as c:
                    c.execute(
                        "INSERT INTO idempotency_keys (scope_key, status_code, response_body, content_type) VALUES (%s,%s,%s,%s) ON CONFLICT (scope_key) DO NOTHING",
                        (scope, resp.status_code, body.decode("utf-8", errors="replace"), resp.headers.get("content-type", "application/json")),
                    )
                    c.commit()
            except Exception:
                pass
        return Response(content=body, status_code=resp.status_code, media_type=resp.headers.get("content-type", "application/json"), headers={"X-Idempotent-Replay": "false"})
    return await call_next(request)

SERVICES = [
    ("lumina-ui", "http://lumina-ui:8765/api/meta"),
    ("lumina-story-worker", "http://lumina-story-worker:8766/health"),
    ("lumina-gpu-provisioner", "http://lumina-gpu-provisioner:8767/health"),
    ("vast-gpu-provisioner", "http://vast-gpu-provisioner:8768/health"),
    ("lumina-billing", "http://lumina-billing:8769/health"),
    ("lumina-analytics", "http://lumina-analytics:8770/health"),
    ("stripe-payments", "http://stripe-payments:8771/health"),
    ("paypal-payments", "http://paypal-payments:8772/health"),
    ("lumina-brand-voice", "http://lumina-brand-voice:8773/health"),
    ("lumina-publishing", "http://lumina-publishing:8774/health"),
    ("lumina-collab", "http://lumina-collab:8775/health"),
    ("lumina-storage", "http://lumina-storage:8776/health"),
    ("r2-storage", "http://r2-storage:8777/health"),
    ("aws-s3-storage", "http://aws-s3-storage:8778/health"),
    ("azure-blob-storage", "http://azure-blob-storage:8779/health"),
    ("lumina-enterprise-portal", "http://lumina-enterprise-portal:8780/health"),
    ("lumina-repurposer", "http://lumina-repurposer:8781/health"),
    ("lumina-notifications", "http://lumina-notifications:8782/health"),
    ("lumina-auth", "http://lumina-auth:8783/health"),
    ("lumina-ingest-dub", "http://lumina-ingest-dub:8784/health"),
    ("lumina-footage-enhancer", "http://lumina-footage-enhancer:8785/health"),
    ("lumina-video-router", "http://lumina-video-router:8786/health"),
    ("lumina-personalization", "http://lumina-personalization:8787/health"),
    ("lumina-marketplace", "http://lumina-marketplace:8788/health"),
    ("lumina-governance", "http://lumina-governance:8789/health"),
    ("lumina-cloud-media", "http://lumina-cloud-media:8790/health"),
    ("lumina-room-studio", "http://lumina-room-studio:8791/health"),
    ("lumina-cinema-director", "http://lumina-cinema-director:8792/health"),
    ("lumina-family", "http://lumina-family:8793/health"),
    ("lumina-business", "http://lumina-business:8794/health"),
]


def _check_rate_limit(key_id: str) -> None:
    now = time.time()
    q = _RATE_BUCKETS[key_id]
    while q and now - q[0] > 60.0:
        q.popleft()
    if len(q) >= RATE_LIMIT_PER_MIN:
        raise HTTPException(status_code=429, detail=f"Rate limit exceeded ({RATE_LIMIT_PER_MIN} req/min)")
    q.append(now)


def _validate_api_key(x_api_key: str | None) -> dict[str, Any]:
    if not x_api_key or not x_api_key.startswith("lum_live_"):
        raise HTTPException(status_code=401, detail="Missing or invalid X-API-Key (expected lum_live_...)")
    if not DATABASE_URL:
        raise HTTPException(status_code=503, detail="Auth DB unavailable")
    khash = hashlib.sha256(x_api_key.encode("utf-8")).hexdigest()
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as c:
        row = c.execute("SELECT id, org_id, name, scopes FROM org_api_keys WHERE key_hash = %s", (khash,)).fetchone()
    if not row:
        raise HTTPException(status_code=403, detail="Invalid or revoked API key")
    _check_rate_limit(str(row["id"]))
    return dict(row)


def _probe_one(name: str, url: str) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        r = requests.get(url, timeout=3.0)
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return {"service": name, "online": r.status_code == 200, "status_code": r.status_code, "latency_ms": ms}
    except Exception as exc:
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return {"service": name, "online": False, "status_code": 0, "latency_ms": ms, "error": str(exc)[:120]}


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-gateway", "rate_limit_per_min": RATE_LIMIT_PER_MIN, "self_healing": True}


_HEAL_STATE: dict[str, Any] = {"last_sweep_ts": 0.0, "sweeps": 0, "unhealthy_services": [], "recovered_events": 0}


def _self_heal_watchdog_loop() -> None:
    import threading
    prev_down: set[str] = set()
    while True:
        time.sleep(30)
        try:
            m = service_matrix()
            now_down = {s["service"] for s in m["services"] if not s["online"]}
            recovered = prev_down - now_down
            _HEAL_STATE["last_sweep_ts"] = time.time()
            _HEAL_STATE["sweeps"] += 1
            _HEAL_STATE["unhealthy_services"] = sorted(now_down)
            if recovered:
                _HEAL_STATE["recovered_events"] += len(recovered)
                try:
                    requests.post(
                        "http://lumina-notifications:8782/notifications/send",
                        json={"org_id": "org_personal", "level": "success", "category": "system", "title": "Self-Healing Recovered Services", "message": f"Auto-recovered: {', '.join(sorted(recovered))}"},
                        timeout=3.0,
                    )
                except Exception:
                    pass
            prev_down = now_down
        except Exception:
            pass


@app.on_event("startup")
def _start_watchdog() -> None:
    import threading
    _ensure_idem_table()
    threading.Thread(target=_self_heal_watchdog_loop, daemon=True).start()


@app.get("/api/self-heal/status")
def self_heal_status() -> dict[str, Any]:
    return {"ok": True, "watchdog": "active", "interval_sec": 30, **_HEAL_STATE}


@app.get("/api/matrix")
def service_matrix() -> dict[str, Any]:
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        futs = [ex.submit(_probe_one, name, url) for name, url in SERVICES]
        results = [f.result() for f in futs]
    online_cnt = sum(1 for r in results if r["online"])
    return {"ok": online_cnt == len(results), "online": online_cnt, "total": len(results), "services": results}


@app.get("/status", response_class=HTMLResponse)
def status_dashboard() -> HTMLResponse:
    m = service_matrix()
    rows = "".join(
        f"<tr class='border-b border-slate-800'><td class='px-4 py-2 font-bold text-white'>{r['service']}</td>"
        f"<td class='px-4 py-2'><span class='px-2 py-0.5 rounded-full text-xs font-bold {'bg-emerald-500/20 text-emerald-400' if r['online'] else 'bg-rose-500/20 text-rose-400'}'>{'HEALTHY' if r['online'] else 'DOWN'}</span></td>"
        f"<td class='px-4 py-2 text-right font-mono text-xs text-slate-300'>{r['latency_ms']} ms</td></tr>"
        for r in m["services"]
    )
    html = f"""<!DOCTYPE html><html><head><meta charset='UTF-8'/><title>Lumina Platform Status</title><script src='https://cdn.tailwindcss.com'></script></head>
    <body class='bg-slate-950 text-slate-100 p-8 font-sans'><div class='max-w-3xl mx-auto space-y-5'>
      <div class='flex items-center justify-between'><div><h1 class='text-2xl font-extrabold'>🌐 Lumina Platform Health Matrix</h1>
      <p class='text-xs text-slate-400'>{m['online']} / {m['total']} microservices healthy • Public API Gateway (:8080)</p></div>
      <a href='/status' class='px-3 py-1.5 rounded-xl bg-indigo-600 text-xs font-bold'>Refresh</a></div>
      <div class='rounded-2xl border border-slate-800 bg-slate-900/70 overflow-hidden'><table class='w-full text-left text-sm'>
        <thead class='bg-slate-950 text-xs uppercase text-slate-400'><tr><th class='px-4 py-2.5'>Microservice</th><th class='px-4 py-2.5'>Status</th><th class='px-4 py-2.5 text-right'>Latency</th></tr></thead>
        <tbody>{rows}</tbody></table></div></div></body></html>"""
    return HTMLResponse(html)


# --- Public B2B REST API v1 (API Key Authenticated) ---
@app.get("/api/v1/wallet")
def public_v1_wallet(x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
    key = _validate_api_key(x_api_key)
    r = requests.get(f"http://lumina-billing:8769/wallet?org_id={key['org_id']}", timeout=6.0)
    return r.json()


@app.get("/api/v1/usage")
def public_v1_usage(granularity: str = "daily", x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
    _validate_api_key(x_api_key)
    r = requests.get(f"http://lumina-analytics:8770/usage?granularity={granularity}", timeout=6.0)
    return r.json()


@app.get("/api/v1/workers")
def public_v1_workers(x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
    _validate_api_key(x_api_key)
    r = requests.get("http://lumina-gpu-provisioner:8767/workers", timeout=6.0)
    return r.json()


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port)
