#!/usr/bin/env python3
"""Lumina Studio — Dedicated Vast.ai GPU Provisioning Microservice (`vast-gpu-provisioner`).

Cloud-agnostic idempotent HTTP contract (port 8767) so future providers
(`azure-gpu-provisioner`, `aws-gpu-provisioner`) can drop in with zero changes to
`lumina-story-worker` or `lumina-ui`.

Endpoints:
  GET  /health                       — Service health, provider info, healthy worker count
  GET  /workers                      — Live healthy workers, hourly spend, idle countdown
  POST /provision                    — Idempotent GPU provisioning (reuses healthy or in-flight job)
  GET  /provision/{provision_job_id} — Poll live provisioning status & streaming logs
  POST /destroy                      — Idempotent destruction of idle/selected workers
  POST /heartbeat                    — Reset 10-minute inactivity auto-destroy timer
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

APP_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = APP_DIR if (APP_DIR / "scripts").exists() else APP_DIR.parent.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
CONFIG_PATH = Path(os.environ.get("CONFIG_PATH", str(PROJECT_ROOT / "config.toml")))
STATE_FILE = PROJECT_ROOT / ".vast_instance_state.json"
IMAGE_STATE_FILE = PROJECT_ROOT / ".vast_image_instance_state.json"

sys.path.insert(0, str(SCRIPTS_DIR))
from vast_client import VastClient, load_config, record_instance, remove_instances_from_state  # noqa: E402

app = FastAPI(title="Vast GPU Provisioner", version="1.0.0")

_LOCK = threading.RLock()
_PROV_JOBS: dict[str, dict[str, Any]] = {}
_IDEMPOTENCY_INDEX: dict[str, str] = {}
_LAST_ACTIVITY_TS: float = time.time()
_LOGS: list[dict[str, Any]] = []


class ProvisionReq(BaseModel):
    role: str = "video"  # "video" | "image"
    workers: int = 1
    idempotency_key: str = ""


class DestroyReq(BaseModel):
    role: str = "all"  # "all" | "video" | "image"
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
    print(f"[vast-gpu-provisioner] [{level.upper()}] {msg}", flush=True)


def _prepare_ssh_keys() -> None:
    """Copy read-only Windows host SSH keys from /host-ssh into /root/.ssh with strict 0600 perms."""
    host_ssh = Path("/host-ssh")
    root_ssh = Path("/root/.ssh")
    if not host_ssh.exists():
        return
    root_ssh.mkdir(parents=True, exist_ok=True)
    os.chmod(root_ssh, 0o700)
    for name in ("id_ed25519", "id_ed25519.pub", "id_rsa", "id_rsa.pub", "known_hosts"):
        src = host_ssh / name
        if src.exists() and src.is_file():
            dst = root_ssh / name
            shutil.copy2(src, dst)
            os.chmod(dst, 0o644 if name.endswith(".pub") or name == "known_hosts" else 0o600)


def _autoscaler_cfg() -> dict[str, Any]:
    try:
        cfg = load_config(CONFIG_PATH)
    except Exception:
        cfg = {}
    raw = cfg.get("autoscaler") or {}
    return {
        "enabled": bool(raw.get("enabled", True)),
        "max_image_workers": max(0, int(raw.get("max_image_workers", 1))),
        "max_video_workers": max(1, int(raw.get("max_video_workers", 4))),
        "idle_destroy_minutes": max(1, int(raw.get("idle_destroy_minutes", 10))),
        "max_hourly_spend_usd": float(raw.get("max_hourly_spend_usd", 2.00)),
        "max_4h_spend_usd": float(raw.get("max_4h_spend_usd", 5.00)),
    }


def _read_state_workers(path: Path, role: str = "all") -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    if isinstance(raw, dict):
        if isinstance(raw.get("workers"), list):
            out = [w for w in raw["workers"] if isinstance(w, dict)]
        elif isinstance(raw.get("instances"), list):
            allowed_envs = {"prod", "video"} if role == "video" else ({"image"} if role == "image" else {"prod", "video", "image"})
            out = [
                w for w in raw["instances"]
                if isinstance(w, dict) and str(w.get("env") or "").lower() in allowed_envs
            ]
        elif raw.get("id") or raw.get("instance_id"):
            out = [raw]
    elif isinstance(raw, list):
        out = [w for w in raw if isinstance(w, dict)]
    return out


def _parse_workers_json(logs: list[str]) -> list[dict[str, Any]]:
    for line in reversed(logs):
        if "Workers JSON:" in line:
            blob = line.split("Workers JSON:", 1)[1].strip()
            try:
                parsed = json.loads(blob)
                if isinstance(parsed, list):
                    return [w for w in parsed if isinstance(w, dict)]
            except Exception:
                pass
    return []


_PROBE_CACHE: dict[str, tuple[float, bool]] = {}


def _probe_worker_health(url: str, timeout: float = 1.2) -> bool:
    u = str(url or "").strip().rstrip("/")
    if not u:
        return False
    now = time.time()
    cached = _PROBE_CACHE.get(u)
    if cached and (now - cached[0]) < 15.0:
        return cached[1]
    ok = False
    try:
        req = urllib.request.Request(f"{u}/health", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ok = resp.status == 200
    except Exception:
        ok = False
    _PROBE_CACHE[u] = (now, ok)
    return ok


def _get_live_workers(role: str = "all") -> list[dict[str, Any]]:
    """Return live Vast.ai workers from state files verified via /health."""
    results: list[dict[str, Any]] = []
    pairs: list[tuple[str, Path]] = []
    if role in ("all", "video"):
        pairs.append(("video", STATE_FILE))
    if role in ("all", "image"):
        pairs.append(("image", IMAGE_STATE_FILE))
    seen_ids: set[int] = set()
    for rname, spath in pairs:
        for w in _read_state_workers(spath, rname):
            iid = int(w.get("instance_id") or w.get("id") or 0)
            if not iid or iid in seen_ids:
                continue
            seen_ids.add(iid)
            pub_url = str(w.get("public_url") or w.get("api_url") or "").strip()
            healthy = _probe_worker_health(pub_url) if pub_url else False
            results.append({
                "instance_id": iid,
                "role": rname,
                "gpu_name": str(w.get("gpu_name") or "RTX 5090"),
                "public_url": pub_url,
                "healthy": healthy,
                "hourly_usd": float(w.get("dph_total") or 0.55),
                "created_at": str(w.get("created_at") or ""),
                "ready_at": str(w.get("ready_at") or ""),
            })
    return results


def _destroy_instances(role: str = "all", instance_ids: list[int] | None = None) -> list[int]:
    destroyed: list[int] = []
    pruned_ids: set[int] = set()
    try:
        cfg = load_config(CONFIG_PATH)
        api_key = str((cfg.get("account") or {}).get("api_key") or (cfg.get("vast") or {}).get("api_key") or os.getenv("VAST_API_KEY") or "").strip()
        if not api_key:
            _log("Cannot destroy instances: Vast API key missing", "warn")
            return []
        client = VastClient(api_key)
        explicit_ids = bool(instance_ids)
        target_ids = set(int(x) for x in (instance_ids or []) if int(x) > 0)
        if not target_ids:
            now_ts = time.time()
            for w in _get_live_workers(role):
                # Never auto-reap a GPU that was created < 10 minutes ago (protects manual vast.bat boots!)
                c_raw = str(w.get("created_at") or "").strip()
                if c_raw:
                    try:
                        from datetime import datetime, timezone
                        c_dt = datetime.fromisoformat(c_raw.replace("Z", "+00:00"))
                        if not c_dt.tzinfo:
                            c_dt = c_dt.replace(tzinfo=timezone.utc)
                        if (now_ts - c_dt.timestamp()) < 600:
                            continue
                    except Exception:
                        pass
                target_ids.add(w["instance_id"])
            # Also query Vast.ai account directly so orphaned instances are never left billing!
            if role == "all":
                try:
                    for inst in client.list_instances():
                        st = str(inst.get("actual_status") or inst.get("cur_state") or "").lower()
                        start_ts = float(inst.get("start_date") or 0)
                        if start_ts and (now_ts - start_ts) < 600:
                            continue
                        if st not in ("destroyed", "exited", "stopped") and inst.get("id"):
                            target_ids.add(int(inst["id"]))
                except Exception:
                    pass
        for iid in sorted(target_ids):
            try:
                client.destroy_instance(iid)
                destroyed.append(iid)
                pruned_ids.add(iid)
                _log(f"Destroyed Vast.ai instance {iid}", "success")
            except Exception as exc:
                msg = str(exc)
                if "404" in msg or "no_such_instance" in msg:
                    pruned_ids.add(iid)
                _log(f"Failed destroying instance {iid}: {exc}", "warn")
        # Clean state files safely (bind-mounted .vast_instance_state.json cannot be unlinked!)
        if pruned_ids:
            for spath, rname in ((STATE_FILE, "video"), (IMAGE_STATE_FILE, "image")):
                if role in ("all", rname) and spath.exists():
                    try:
                        remove_instances_from_state(spath, pruned_ids)
                    except Exception:
                        pass
    except Exception as exc:
        _log(f"Destroy error: {exc}", "error")
    return destroyed


def _run_provision_thread(job_id: str, role: str, target_workers: int) -> None:
    global _LAST_ACTIVITY_TS
    _prepare_ssh_keys()
    env_arg = "image" if role == "image" else "prod"
    cmd = [
        sys.executable,
        "-u",
        str(SCRIPTS_DIR / "orchestrate_prod.py"),
        "--env", env_arg,
        "--workers", str(max(1, target_workers)),
        "--config", str(CONFIG_PATH),
    ]
    _log(f"Starting provision job {job_id}: {target_workers}x RTX 5090 ({role} pool)")
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(PROJECT_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            clean = line.rstrip()
            if not clean:
                continue
            with _LOCK:
                jb = _PROV_JOBS.get(job_id)
                if jb:
                    jb["logs"].append(clean)
                    if len(jb["logs"]) > 300:
                        jb["logs"] = jb["logs"][-300:]
        rc = proc.wait()
        # Persist Workers JSON public_url/api_url back into state file (orchestrate_prod/deploy_api print it to stdout)
        with _LOCK:
            parsed_workers = _parse_workers_json(_PROV_JOBS[job_id]["logs"])
        if parsed_workers:
            spath = IMAGE_STATE_FILE if role == "image" else STATE_FILE
            env_name = "image" if role == "image" else "prod"
            for pw in parsed_workers:
                iid = int(pw.get("instance_id") or pw.get("id") or 0)
                pub_url = str(pw.get("public_url") or pw.get("api_url") or "").strip().rstrip("/")
                if iid and pub_url:
                    try:
                        record_instance(spath, {
                            "id": iid,
                            "instance_id": iid,
                            "env": env_name,
                            "gpu_name": str(pw.get("gpu_name") or "RTX 5090"),
                            "public_url": pub_url,
                            "api_url": pub_url,
                        })
                    except Exception as rec_exc:
                        _log(f"Warning: failed saving worker {iid} URL to state: {rec_exc}", "warn")
        workers = [w for w in _get_live_workers(role) if w.get("healthy")]
        if not workers and parsed_workers:
            for pw in parsed_workers:
                iid = int(pw.get("instance_id") or pw.get("id") or 0)
                pub_url = str(pw.get("public_url") or pw.get("api_url") or "").strip().rstrip("/")
                if iid and pub_url and _probe_worker_health(pub_url):
                    workers.append({
                        "instance_id": iid,
                        "role": role,
                        "gpu_name": str(pw.get("gpu_name") or "RTX 5090"),
                        "public_url": pub_url,
                        "healthy": True,
                        "hourly_usd": float(pw.get("dph_total") or 0.62),
                    })
        log_msg: tuple[str, str] | None = None
        with _LOCK:
            jb = _PROV_JOBS[job_id]
            jb["finished_ts"] = time.time()
            jb["workers"] = workers
            if rc == 0 and workers:
                jb["status"] = "ready"
                _LAST_ACTIVITY_TS = time.time()
                log_msg = (f"Provision job {job_id} READY ({len(workers)} healthy {role} worker(s))!", "success")
            else:
                jb["status"] = "failed"
                tail = jb["logs"][-3:]
                jb["error"] = f"orchestrate_prod.py exited rc={rc}: {' | '.join(tail)}"
                log_msg = (f"Provision job {job_id} FAILED: {jb['error']}", "error")
        if log_msg:
            _log(log_msg[0], log_msg[1])
    except Exception as exc:
        with _LOCK:
            jb = _PROV_JOBS[job_id]
            jb["status"] = "failed"
            jb["finished_ts"] = time.time()
            jb["error"] = str(exc)
        _log(f"Provision job {job_id} exception: {exc}", "error")


def _idle_reaper_loop() -> None:
    """Auto-destroy idle Vast.ai GPUs after `idle_destroy_minutes` (default: 10m) of 0 active jobs."""
    global _LAST_ACTIVITY_TS
    worker_url = os.environ.get("STORY_WORKER_URL", "http://lumina-story-worker:8766").rstrip("/")
    while True:
        time.sleep(30)
        try:
            cfg = _autoscaler_cfg()
            if not cfg.get("enabled", True):
                continue
            # Check if any provisioning job is currently in flight
            with _LOCK:
                any_prov = any(j.get("status") == "provisioning" for j in _PROV_JOBS.values())
            if any_prov:
                _LAST_ACTIVITY_TS = time.time()
                continue
            # Check lumina-story-worker for active/pending jobs
            active_story_jobs = 0
            try:
                with urllib.request.urlopen(f"{worker_url}/health", timeout=3) as resp:
                    hd = json.loads(resp.read().decode("utf-8"))
                    active_story_jobs = int(hd.get("active_jobs") or 0)
            except Exception:
                pass
            if active_story_jobs > 0:
                _LAST_ACTIVITY_TS = time.time()
                continue
            live = _get_live_workers("all")
            if not live:
                continue
            idle_sec = time.time() - _LAST_ACTIVITY_TS
            limit_sec = cfg["idle_destroy_minutes"] * 60
            if idle_sec >= limit_sec:
                _log(f"Inactivity threshold reached ({idle_sec/60:.1f}m >= {cfg['idle_destroy_minutes']}m, 0 active jobs) — auto-destroying idle Vast.ai GPUs!", "warn")
                _destroy_instances("all")
        except Exception as exc:
            _log(f"Idle reaper tick error: {exc}", "warn")


@app.on_event("startup")
def _on_startup() -> None:
    _prepare_ssh_keys()
    if os.environ.get("ENABLE_LOCAL_IDLE_REAPER", "true").strip().lower() not in ("0", "false", "no"):
        threading.Thread(target=_idle_reaper_loop, daemon=True).start()
        _log("Started vast-gpu-provisioner adapter (local idle reaper enabled).")
    else:
        _log("Started vast-gpu-provisioner adapter (idle lifecycle managed by lumina-gpu-provisioner).")


@app.get("/health")
def health() -> dict[str, Any]:
    cfg = _autoscaler_cfg()
    live = _get_live_workers("all")
    healthy = [w for w in live if w.get("healthy")]
    return {
        "ok": True,
        "service": "vast-gpu-provisioner",
        "provider": "vast",
        "healthy_workers": len(healthy),
        "total_workers": len(live),
        "idle_destroy_minutes": cfg["idle_destroy_minutes"],
    }


@app.get("/workers")
def get_workers(role: str = "all") -> dict[str, Any]:
    cfg = _autoscaler_cfg()
    live = _get_live_workers(role)
    healthy = [w for w in live if w.get("healthy")]
    hourly = round(sum(float(w.get("hourly_usd") or 0.0) for w in live), 2)
    idle_sec = max(0.0, time.time() - _LAST_ACTIVITY_TS)
    destroy_in_sec = max(0, int(cfg["idle_destroy_minutes"] * 60 - idle_sec)) if live else None
    with _LOCK:
        active_prov = [
            {"provision_job_id": j["provision_job_id"], "role": j["role"], "status": j["status"], "elapsed_sec": round(time.time() - j["started_ts"], 1)}
            for j in _PROV_JOBS.values()
            if j.get("status") == "provisioning"
        ]
    return {
        "provider": "vast",
        "workers": live,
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
    return {"ok": True, "ts": _LAST_ACTIVITY_TS}


@app.post("/provision")
def provision(req: ProvisionReq) -> dict[str, Any]:
    global _LAST_ACTIVITY_TS
    _LAST_ACTIVITY_TS = time.time()
    role = "image" if req.role.strip().lower() == "image" else "video"
    cfg = _autoscaler_cfg()
    max_w = cfg["max_image_workers"] if role == "image" else cfg["max_video_workers"]
    desired = max(1, min(max_w, int(req.workers or 1)))

    # 1) Already have healthy workers online? Return immediately (idempotent fast path)
    healthy = [w for w in _get_live_workers(role) if w.get("healthy")]
    if len(healthy) >= desired:
        return {
            "ok": True,
            "provider": "vast",
            "status": "ready",
            "provision_job_id": None,
            "workers": healthy,
            "message": f"{len(healthy)} healthy {role} RTX 5090 worker(s) already online.",
        }

    with _LOCK:
        # 2) Idempotency key hit
        if req.idempotency_key and req.idempotency_key in _IDEMPOTENCY_INDEX:
            existing_id = _IDEMPOTENCY_INDEX[req.idempotency_key]
            jb = _PROV_JOBS.get(existing_id)
            if jb and jb.get("status") in ("provisioning", "ready"):
                return {
                    "ok": True,
                    "provider": "vast",
                    "status": jb["status"],
                    "provision_job_id": existing_id,
                    "workers": jb.get("workers", []),
                    "message": "Attached to existing provision job (idempotent).",
                }
        # 3) Already provisioning this role? Attach instead of double-spawning!
        for jid, jb in _PROV_JOBS.items():
            if jb.get("role") == role and jb.get("status") == "provisioning":
                if req.idempotency_key:
                    _IDEMPOTENCY_INDEX[req.idempotency_key] = jid
                return {
                    "ok": True,
                    "provider": "vast",
                    "status": "provisioning",
                    "provision_job_id": jid,
                    "workers": [],
                    "message": "Attached to in-flight GPU provisioning job.",
                }

        # 4) Start a new async provisioning job
        jid = f"prov_{role}_{int(time.time() * 1000)}"
        _PROV_JOBS[jid] = {
            "provision_job_id": jid,
            "provider": "vast",
            "role": role,
            "desired_workers": desired,
            "status": "provisioning",
            "started_ts": time.time(),
            "finished_ts": None,
            "workers": [],
            "logs": [f"[vast-gpu-provisioner] Provisioning {desired}x RTX 5090 ({role} pool) from Cloudflare R2..."],
            "error": None,
        }
        if req.idempotency_key:
            _IDEMPOTENCY_INDEX[req.idempotency_key] = jid

    threading.Thread(target=_run_provision_thread, args=(jid, role, desired), daemon=True).start()
    return {
        "ok": True,
        "provider": "vast",
        "status": "provisioning",
        "provision_job_id": jid,
        "workers": [],
        "message": f"Started provisioning {desired}x RTX 5090 ({role} pool).",
    }


@app.get("/provision/{provision_job_id}")
def get_provision_status(provision_job_id: str) -> dict[str, Any]:
    with _LOCK:
        jb = _PROV_JOBS.get(provision_job_id)
        if not jb:
            raise HTTPException(status_code=404, detail="Provision job not found")
        out = dict(jb)
    out["elapsed_sec"] = round((out["finished_ts"] or time.time()) - out["started_ts"], 1)
    return out


@app.post("/destroy")
def destroy(req: DestroyReq) -> dict[str, Any]:
    destroyed = _destroy_instances(role=req.role, instance_ids=req.instance_ids)
    return {"ok": True, "provider": "vast", "destroyed_instance_ids": destroyed}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PROVISIONER_PORT", "8768"))
    uvicorn.run(app, host="0.0.0.0", port=port)
