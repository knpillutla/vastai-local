#!/usr/bin/env python3
"""Lumina Studio — Multi-Cloud GPU Provisioning Orchestrator (`lumina-gpu-provisioner`).

Sits in front of pluggable cloud-specific provisioner containers:
  - vast-gpu-provisioner  (http://vast-gpu-provisioner:8768)
  - azure-gpu-provisioner (future: http://azure-gpu-provisioner:8769)
  - aws-gpu-provisioner   (future: http://aws-gpu-provisioner:8770)

Responsibilities:
  1. Single cloud-agnostic HTTP API for `lumina-story-worker` & `lumina-ui`.
  2. Multi-cloud routing & load decisions (check live capacity, select best provider,
     automatic failover to next configured provider if primary fails).
  3. Idempotent provisioning (deduplicates concurrent requests by `idempotency_key` or role).
  4. Centralized inactivity auto-destroy reaper (`idle_destroy_minutes`, default 10 min)
     across all registered cloud providers.
"""

from __future__ import annotations

import json
import os
import threading
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = Path(os.environ.get("CONFIG_PATH", str(APP_DIR / "config.toml")))

app = FastAPI(title="Lumina GPU Provisioner (Orchestrator)", version="1.0.0")

_LOCK = threading.RLock()
_ORCH_JOBS: dict[str, dict[str, Any]] = {}
_IDEMPOTENCY_INDEX: dict[str, str] = {}
_LAST_ACTIVITY_TS: float = time.time()
_LOGS: list[dict[str, Any]] = []


class ProvisionReq(BaseModel):
    role: str = "video"  # "video" | "image"
    workers: int = 1
    idempotency_key: str = ""
    provider: str = "auto"  # "auto" | "vast" | "azure" | "aws"


class DestroyReq(BaseModel):
    role: str = "all"  # "all" | "video" | "image"
    provider: str = "all"  # "all" | specific provider name
    instance_ids: list[int] = Field(default_factory=list)


class HeartbeatReq(BaseModel):
    source: str = "lumina-story-worker"
    active_jobs: int = 1


def _log(msg: str, level: str = "info") -> None:
    entry = {"ts": round(time.time(), 1), "level": level, "msg": msg}
    with _LOCK:
        _LOGS.append(entry)
        if len(_LOGS) > 200:
            del _LOGS[:-200]
    print(f"[lumina-gpu-provisioner] [{level.upper()}] {msg}", flush=True)


def _autoscaler_cfg() -> dict[str, Any]:
    raw: dict[str, Any] = {}
    try:
        if CONFIG_PATH.exists():
            cfg = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            raw = cfg.get("autoscaler") or {}
    except Exception:
        pass
    return {
        "enabled": bool(raw.get("enabled", True)),
        "max_image_workers": max(0, int(raw.get("max_image_workers", 1))),
        "max_video_workers": max(1, int(raw.get("max_video_workers", 4))),
        "idle_destroy_minutes": max(1, int(raw.get("idle_destroy_minutes", 10))),
        "max_hourly_spend_usd": float(raw.get("max_hourly_spend_usd", 2.00)),
        "max_4h_spend_usd": float(raw.get("max_4h_spend_usd", 5.00)),
    }


def _get_providers() -> list[dict[str, Any]]:
    """Parse GPU_PROVIDERS env var: e.g. 'vast=http://vast-gpu-provisioner:8768,azure=http://azure-gpu-provisioner:8769'."""
    raw = os.environ.get("GPU_PROVIDERS", "vast=http://vast-gpu-provisioner:8768").strip()
    providers: list[dict[str, Any]] = []
    if raw.startswith("["):
        try:
            for idx, item in enumerate(json.loads(raw)):
                if isinstance(item, dict) and item.get("name") and item.get("url"):
                    providers.append({
                        "name": str(item["name"]).strip().lower(),
                        "url": str(item["url"]).strip().rstrip("/"),
                        "priority": int(item.get("priority", idx + 1)),
                    })
        except Exception:
            pass
    else:
        for idx, part in enumerate(raw.split(",")):
            part = part.strip()
            if "=" not in part:
                continue
            name, url = part.split("=", 1)
            name = name.strip().lower()
            url = url.strip().rstrip("/")
            if name and url:
                providers.append({"name": name, "url": url, "priority": idx + 1})
    providers.sort(key=lambda p: p["priority"])
    return providers


def _http_json(method: str, url: str, payload: dict[str, Any] | None = None, timeout: float = 5.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _query_all_providers_workers(role: str = "all") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (provider_statuses, aggregated_workers)."""
    provider_statuses: list[dict[str, Any]] = []
    all_workers: list[dict[str, Any]] = []
    for p in _get_providers():
        st = {
            "name": p["name"],
            "url": p["url"],
            "priority": p["priority"],
            "online": False,
            "healthy_workers": 0,
            "total_workers": 0,
            "hourly_usd": 0.0,
            "error": None,
        }
        try:
            res = _http_json("GET", f"{p['url']}/workers?role={role}", timeout=4.0)
            workers = res.get("workers") or []
            for w in workers:
                w = dict(w)
                w.setdefault("provider", p["name"])
                all_workers.append(w)
            st["online"] = True
            st["healthy_workers"] = int(res.get("healthy_count") or sum(1 for w in workers if w.get("healthy")))
            st["total_workers"] = len(workers)
            st["hourly_usd"] = float(res.get("hourly_usd") or 0.0)
        except Exception as exc:
            st["error"] = str(exc)
        provider_statuses.append(st)
    return provider_statuses, all_workers


def _orchestrate_provision_thread(orch_job_id: str, role: str, workers: int, preferred_provider: str, idempotency_key: str) -> None:
    """Delegate provisioning across registered cloud providers with automatic failover."""
    global _LAST_ACTIVITY_TS
    providers = _get_providers()
    if preferred_provider and preferred_provider != "auto":
        providers = [p for p in providers if p["name"] == preferred_provider]

    if not providers:
        with _LOCK:
            jb = _ORCH_JOBS[orch_job_id]
            jb["status"] = "failed"
            jb["finished_ts"] = time.time()
            jb["error"] = f"No configured GPU provider matches '{preferred_provider}'"
        return

    errors: list[str] = []
    for p in providers:
        pname = p["name"]
        purl = p["url"]
        with _LOCK:
            jb = _ORCH_JOBS[orch_job_id]
            jb["active_provider"] = pname
            jb["logs"].append(f"[lumina-gpu-provisioner] Routing {workers}x {role} GPU request to provider '{pname}' ({purl})...")
        _log(f"Orchestrator job {orch_job_id}: routing {workers}x {role} to '{pname}'")

        try:
            res = _http_json(
                "POST",
                f"{purl}/provision",
                {"role": role, "workers": workers, "idempotency_key": idempotency_key or orch_job_id},
                timeout=10.0,
            )
        except Exception as exc:
            msg = f"Provider '{pname}' unreachable: {exc}"
            errors.append(msg)
            _log(msg, "warn")
            with _LOCK:
                _ORCH_JOBS[orch_job_id]["logs"].append(f"[lumina-gpu-provisioner] {msg} — trying next provider...")
            continue

        p_status = str(res.get("status") or "").lower()
        p_job_id = res.get("provision_job_id")
        if p_status == "ready":
            w_list = res.get("workers") or []
            for w in w_list:
                w.setdefault("provider", pname)
            with _LOCK:
                jb = _ORCH_JOBS[orch_job_id]
                jb["status"] = "ready"
                jb["finished_ts"] = time.time()
                jb["provider_job_id"] = p_job_id
                jb["workers"] = w_list
                jb["logs"].append(f"[lumina-gpu-provisioner] Provider '{pname}' ready ({len(w_list)} worker(s)).")
            _LAST_ACTIVITY_TS = time.time()
            return

        if not p_job_id:
            msg = f"Provider '{pname}' returned status={p_status} without provision_job_id"
            errors.append(msg)
            with _LOCK:
                _ORCH_JOBS[orch_job_id]["logs"].append(f"[lumina-gpu-provisioner] {msg}")
            continue

        with _LOCK:
            _ORCH_JOBS[orch_job_id]["provider_job_id"] = p_job_id

        # Poll cloud adapter until ready or failed (self-healing on adapter restart / repeated 404s)
        seen_log_count = 0
        consecutive_404s = 0
        while True:
            time.sleep(3.5)
            try:
                st = _http_json("GET", f"{purl}/provision/{p_job_id}", timeout=6.0)
                consecutive_404s = 0
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    consecutive_404s += 1
                    with _LOCK:
                        _ORCH_JOBS[orch_job_id]["logs"].append(
                            f"[lumina-gpu-provisioner] Provider '{pname}' lost job {p_job_id} (404 #{consecutive_404s}/3)."
                        )
                    if consecutive_404s >= 3:
                        errors.append(f"Provider '{pname}' restarted and lost job {p_job_id}")
                        break
                    continue
                with _LOCK:
                    _ORCH_JOBS[orch_job_id]["logs"].append(f"[lumina-gpu-provisioner] Waiting for '{pname}' status ({exc})...")
                continue
            except Exception as exc:
                with _LOCK:
                    _ORCH_JOBS[orch_job_id]["logs"].append(f"[lumina-gpu-provisioner] Waiting for '{pname}' status ({exc})...")
                continue

            plogs = st.get("logs") or []
            if len(plogs) > seen_log_count:
                new_lines = plogs[seen_log_count:]
                seen_log_count = len(plogs)
                with _LOCK:
                    jb = _ORCH_JOBS[orch_job_id]
                    jb["logs"].extend(new_lines)
                    if len(jb["logs"]) > 350:
                        jb["logs"] = jb["logs"][-350:]

            cur_st = str(st.get("status") or "").lower()
            if cur_st == "ready":
                w_list = st.get("workers") or []
                for w in w_list:
                    w.setdefault("provider", pname)
                with _LOCK:
                    jb = _ORCH_JOBS[orch_job_id]
                    jb["status"] = "ready"
                    jb["finished_ts"] = time.time()
                    jb["workers"] = w_list
                    jb["logs"].append(f"[lumina-gpu-provisioner] Provider '{pname}' READY ({len(w_list)} healthy GPU worker(s))!")
                _LAST_ACTIVITY_TS = time.time()
                _log(f"Orchestrator job {orch_job_id} READY on '{pname}' ({len(w_list)} worker(s))", "success")
                return
            if cur_st == "failed":
                err = str(st.get("error") or f"Provider '{pname}' provisioning failed")
                errors.append(f"{pname}: {err}")
                _log(f"Orchestrator job {orch_job_id}: provider '{pname}' failed ({err})", "warn")
                with _LOCK:
                    _ORCH_JOBS[orch_job_id]["logs"].append(f"[lumina-gpu-provisioner] Provider '{pname}' failed: {err}")
                break  # Try next fallback provider if any

    with _LOCK:
        jb = _ORCH_JOBS[orch_job_id]
        jb["status"] = "failed"
        jb["finished_ts"] = time.time()
        jb["error"] = " ; ".join(errors) or "All configured GPU providers failed"
    _log(f"Orchestrator job {orch_job_id} FAILED across all providers: {jb['error']}", "error")


def _idle_reaper_loop() -> None:
    """Centralized inactivity reaper: after `idle_destroy_minutes` of 0 active jobs, destroy idle GPUs across all clouds."""
    global _LAST_ACTIVITY_TS
    worker_url = os.environ.get("STORY_WORKER_URL", "http://lumina-story-worker:8766").rstrip("/")
    while True:
        time.sleep(30)
        try:
            cfg = _autoscaler_cfg()
            if not cfg.get("enabled", True):
                continue
            with _LOCK:
                any_prov = any(j.get("status") == "provisioning" for j in _ORCH_JOBS.values())
            if any_prov:
                _LAST_ACTIVITY_TS = time.time()
                continue
            active_story_jobs = 0
            try:
                hd = _http_json("GET", f"{worker_url}/health", timeout=3.0)
                active_story_jobs = int(hd.get("active_jobs") or 0)
            except Exception:
                pass
            if active_story_jobs > 0:
                _LAST_ACTIVITY_TS = time.time()
                continue
            p_statuses, all_workers = _query_all_providers_workers("all")
            if not all_workers:
                continue
            now_ts = time.time()
            # Protect manually provisioned / freshly booted GPUs: count idle time from the newest worker's created_at
            newest_worker_ts = 0.0
            for w in all_workers:
                c_raw = str(w.get("created_at") or "").strip()
                if c_raw:
                    try:
                        from datetime import datetime, timezone
                        c_dt = datetime.fromisoformat(c_raw.replace("Z", "+00:00"))
                        if not c_dt.tzinfo:
                            c_dt = c_dt.replace(tzinfo=timezone.utc)
                        newest_worker_ts = max(newest_worker_ts, c_dt.timestamp())
                    except Exception:
                        pass
            if newest_worker_ts > _LAST_ACTIVITY_TS:
                _LAST_ACTIVITY_TS = newest_worker_ts
            idle_sec = now_ts - _LAST_ACTIVITY_TS
            has_paid_ingress = any(float(w.get("inet_down_cost") or 0.0) > 0.0 for w in all_workers)
            eff_idle_mins = max(60, cfg["idle_destroy_minutes"]) if has_paid_ingress else cfg["idle_destroy_minutes"]
            limit_sec = eff_idle_mins * 60
            if idle_sec >= limit_sec:
                _log(
                    f"Inactivity threshold reached ({idle_sec/60:.1f}m >= {eff_idle_mins}m{' [paid-bandwidth 60m retention]' if has_paid_ingress else ''}, 0 active jobs) — destroying idle GPUs across all providers!",
                    "warn",
                )
                for ps in p_statuses:
                    if ps["online"] and ps["total_workers"] > 0:
                        try:
                            _http_json("POST", f"{ps['url']}/destroy", {"role": "all", "instance_ids": []}, timeout=15.0)
                            _log(f"Sent auto-destroy to provider '{ps['name']}'", "success")
                        except Exception as exc:
                            _log(f"Auto-destroy error on '{ps['name']}': {exc}", "warn")
                _LAST_ACTIVITY_TS = time.time()
        except Exception as exc:
            _log(f"Idle reaper tick error: {exc}", "warn")


@app.on_event("startup")
def _on_startup() -> None:
    threading.Thread(target=_idle_reaper_loop, daemon=True).start()
    pnames = [p["name"] for p in _get_providers()]
    _log(f"Started lumina-gpu-provisioner orchestrator (providers: {', '.join(pnames) or 'none'}).")


@app.get("/health")
def health() -> dict[str, Any]:
    cfg = _autoscaler_cfg()
    p_statuses, all_workers = _query_all_providers_workers("all")
    healthy = [w for w in all_workers if w.get("healthy")]
    return {
        "ok": True,
        "service": "lumina-gpu-provisioner",
        "role": "orchestrator",
        "providers": p_statuses,
        "healthy_workers": len(healthy),
        "total_workers": len(all_workers),
        "idle_destroy_minutes": cfg["idle_destroy_minutes"],
    }


@app.get("/providers")
def list_providers() -> dict[str, Any]:
    p_statuses, _ = _query_all_providers_workers("all")
    return {"providers": p_statuses}


@app.get("/workers")
def get_workers(role: str = "all") -> dict[str, Any]:
    cfg = _autoscaler_cfg()
    p_statuses, all_workers = _query_all_providers_workers(role)
    healthy = [w for w in all_workers if w.get("healthy")]
    hourly = round(sum(float(w.get("hourly_usd") or 0.0) for w in all_workers), 2)
    idle_sec = max(0.0, time.time() - _LAST_ACTIVITY_TS)
    destroy_in_sec = max(0, int(cfg["idle_destroy_minutes"] * 60 - idle_sec)) if all_workers else None
    with _LOCK:
        active_prov = [
            {
                "provision_job_id": j["provision_job_id"],
                "role": j["role"],
                "active_provider": j.get("active_provider"),
                "status": j["status"],
                "elapsed_sec": round(time.time() - j["started_ts"], 1),
            }
            for j in _ORCH_JOBS.values()
            if j.get("status") == "provisioning"
        ]
    return {
        "service": "lumina-gpu-provisioner",
        "providers": p_statuses,
        "workers": all_workers,
        "healthy_count": len(healthy),
        "hourly_usd": hourly,
        "idle_sec": round(idle_sec, 1),
        "idle_destroy_minutes": cfg["idle_destroy_minutes"],
        "destroy_in_sec": destroy_in_sec,
        "active_provisions": active_prov,
        "logs": _LOGS[-30:],
    }


@app.post("/heartbeat")
def heartbeat(req: HeartbeatReq) -> dict[str, Any]:
    global _LAST_ACTIVITY_TS
    _LAST_ACTIVITY_TS = time.time()
    for p in _get_providers():
        try:
            _http_json("POST", f"{p['url']}/heartbeat", req.model_dump(), timeout=2.0)
        except Exception:
            pass
    return {"ok": True, "ts": _LAST_ACTIVITY_TS}


@app.post("/provision")
def provision(req: ProvisionReq) -> dict[str, Any]:
    global _LAST_ACTIVITY_TS
    _LAST_ACTIVITY_TS = time.time()
    role = "image" if req.role.strip().lower() == "image" else "video"
    cfg = _autoscaler_cfg()
    max_w = cfg["max_image_workers"] if role == "image" else cfg["max_video_workers"]
    desired = max(1, min(max_w, int(req.workers or 1)))
    preferred = (req.provider or "auto").strip().lower()

    # 1) Fast path: already have enough healthy workers across registered clouds
    _, all_workers = _query_all_providers_workers(role)
    healthy = [w for w in all_workers if w.get("healthy") and (preferred == "auto" or w.get("provider") == preferred)]
    if len(healthy) >= desired:
        return {
            "ok": True,
            "service": "lumina-gpu-provisioner",
            "status": "ready",
            "provision_job_id": None,
            "workers": healthy,
            "message": f"{len(healthy)} healthy {role} GPU worker(s) already online.",
        }

    with _LOCK:
        # 2) Idempotency key hit
        if req.idempotency_key and req.idempotency_key in _IDEMPOTENCY_INDEX:
            existing_id = _IDEMPOTENCY_INDEX[req.idempotency_key]
            jb = _ORCH_JOBS.get(existing_id)
            if jb and jb.get("status") in ("provisioning", "ready"):
                return {
                    "ok": True,
                    "service": "lumina-gpu-provisioner",
                    "status": jb["status"],
                    "provision_job_id": existing_id,
                    "active_provider": jb.get("active_provider"),
                    "workers": jb.get("workers", []),
                    "message": "Attached to existing orchestrated provision job (idempotent).",
                }
        # 3) Already provisioning this role? Attach instead of double-spawning!
        for jid, jb in _ORCH_JOBS.items():
            if jb.get("role") == role and jb.get("status") == "provisioning":
                if req.idempotency_key:
                    _IDEMPOTENCY_INDEX[req.idempotency_key] = jid
                return {
                    "ok": True,
                    "service": "lumina-gpu-provisioner",
                    "status": "provisioning",
                    "provision_job_id": jid,
                    "active_provider": jb.get("active_provider"),
                    "workers": [],
                    "message": "Attached to in-flight orchestrated GPU provisioning job.",
                }

        # 4) Create new orchestrated provisioning job
        jid = f"orch_{role}_{int(time.time() * 1000)}"
        _ORCH_JOBS[jid] = {
            "provision_job_id": jid,
            "role": role,
            "desired_workers": desired,
            "preferred_provider": preferred,
            "active_provider": None,
            "provider_job_id": None,
            "status": "provisioning",
            "started_ts": time.time(),
            "finished_ts": None,
            "workers": [],
            "logs": [f"[lumina-gpu-provisioner] Evaluating cloud providers for {desired}x {role} GPU..."],
            "error": None,
        }
        if req.idempotency_key:
            _IDEMPOTENCY_INDEX[req.idempotency_key] = jid

    threading.Thread(
        target=_orchestrate_provision_thread,
        args=(jid, role, desired, preferred, req.idempotency_key),
        daemon=True,
    ).start()
    return {
        "ok": True,
        "service": "lumina-gpu-provisioner",
        "status": "provisioning",
        "provision_job_id": jid,
        "workers": [],
        "message": f"Orchestrating {desired}x {role} GPU provisioning...",
    }


@app.get("/provision/{provision_job_id}")
def get_provision_status(provision_job_id: str) -> dict[str, Any]:
    with _LOCK:
        jb = _ORCH_JOBS.get(provision_job_id)
        if not jb:
            raise HTTPException(status_code=404, detail="Provision job not found")
        out = dict(jb)
    out["elapsed_sec"] = round((out["finished_ts"] or time.time()) - out["started_ts"], 1)
    return out


@app.post("/destroy")
def destroy(req: DestroyReq) -> dict[str, Any]:
    target_provider = (req.provider or "all").strip().lower()
    results: dict[str, Any] = {}
    for p in _get_providers():
        if target_provider != "all" and p["name"] != target_provider:
            continue
        try:
            res = _http_json(
                "POST",
                f"{p['url']}/destroy",
                {"role": req.role, "instance_ids": req.instance_ids},
                timeout=20.0,
            )
            results[p["name"]] = res
        except Exception as exc:
            results[p["name"]] = {"ok": False, "error": str(exc)}
    return {"ok": True, "service": "lumina-gpu-provisioner", "results": results}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("ORCHESTRATOR_PORT", "8767"))
    uvicorn.run(app, host="0.0.0.0", port=port)
