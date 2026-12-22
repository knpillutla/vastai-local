#!/usr/bin/env python3
"""Lumina Studio — Independent Story & Production Worker Service.

Runs `scripts/create_story.py` jobs inside its own isolated Docker container (`Dockerfile.story`),
streaming live logs and status over HTTP to the Lumina Studio UI container (`Dockerfile.ui`).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

STUDIO_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = STUDIO_DIR.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"

app = FastAPI(title="Lumina Story Worker", version="1.0.0")

_JOBS: dict[str, dict[str, Any]] = {}
_PROCS: dict[str, subprocess.Popen[str]] = {}
_LOCK = threading.Lock()


class RunJobReq(BaseModel):
    job_id: str
    args: list[str] = Field(default_factory=list)


def _worker_thread(job_id: str, args: list[str]) -> None:
    cmd = [sys.executable, "-u", str(SCRIPTS_DIR / "create_story.py"), *args]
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
            start_new_session=True,
        )
        with _LOCK:
            _PROCS[job_id] = proc
            _JOBS[job_id]["pid"] = proc.pid
        assert proc.stdout is not None
        for line in proc.stdout:
            clean = line.rstrip()
            if not clean:
                continue
            with _LOCK:
                j = _JOBS[job_id]
                j["logs"].append(clean)
                if len(j["logs"]) > 500:
                    j["logs"] = j["logs"][-500:]
                m_sb = re.search(r"Saved storyboard:\s*(.+storyboard\.json)", clean)
                if m_sb:
                    j["story_dir"] = str(Path(m_sb.group(1).strip()).parent)
        rc = proc.wait()
        with _LOCK:
            j = _JOBS[job_id]
            if j["status"] != "stopped":
                j["status"] = "completed" if rc == 0 else "failed"
            j["returncode"] = rc
            if rc != 0 and j["status"] != "stopped":
                j["error"] = f"Story worker exited with code {rc}"
            _PROCS.pop(job_id, None)
    except Exception as exc:
        with _LOCK:
            _JOBS[job_id]["status"] = "failed"
            _JOBS[job_id]["error"] = str(exc)
            _PROCS.pop(job_id, None)


@app.get("/health")
def health() -> dict[str, Any]:
    with _LOCK:
        active = sum(1 for j in _JOBS.values() if j.get("status") == "running")
    return {"ok": True, "service": "lumina-story-worker", "active_jobs": active}


@app.post("/jobs/run")
def run_job(req: RunJobReq) -> dict[str, Any]:
    with _LOCK:
        _JOBS[req.job_id] = {
            "job_id": req.job_id,
            "status": "running",
            "started_ts": time.time(),
            "story_dir": "",
            "logs": [f"[story-worker] Starting create_story.py ({req.job_id})"],
            "returncode": None,
            "error": None,
            "pid": None,
        }
    threading.Thread(target=_worker_thread, args=(req.job_id, req.args), daemon=True).start()
    return {"ok": True, "job_id": req.job_id}


@app.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    with _LOCK:
        j = _JOBS.get(job_id)
        if not j:
            raise HTTPException(status_code=404, detail="Job not found")
        return dict(j)


@app.post("/jobs/{job_id}/stop")
def stop_job(job_id: str) -> dict[str, Any]:
    with _LOCK:
        proc = _PROCS.get(job_id)
        j = _JOBS.get(job_id)
        if not j:
            raise HTTPException(status_code=404, detail="Job not found")
        j["status"] = "stopped"
        j["logs"].append("[story-worker] Stop requested by Lumina UI.")
    if proc and proc.poll() is None:
        try:
            import signal

            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    return {"ok": True}


@app.get("/jobs")
def list_jobs() -> dict[str, Any]:
    with _LOCK:
        return {"jobs": [dict(v) for v in _JOBS.values()]}


@app.on_event("startup")
def _auto_resume_pending_gpu_jobs() -> None:
    """On worker container restart, automatically discover any in-flight `.pending_gpu_job.json`
    in the shared workspace and launch idempotent `--resume` so polling & assembly continue hands-free!"""
    base_dir = Path(os.environ.get("LUMINA_BASE_DIR", str(Path.home() / "Downloads" / "vast-stories"))).expanduser()
    if not base_dir.exists():
        return
    for marker in base_dir.glob("**/.pending_gpu_job.json"):
        prod_dir = marker.parent
        if not (prod_dir / "storyboard.json").exists():
            continue
        job_id = f"autoresume_{int(time.time() * 1000)}_{prod_dir.name[:16]}"
        with _LOCK:
            if any(j.get("story_dir") == str(prod_dir) and j.get("status") == "running" for j in _JOBS.values()):
                continue
            _JOBS[job_id] = {
                "job_id": job_id,
                "status": "running",
                "started_ts": time.time(),
                "story_dir": str(prod_dir),
                "logs": [f"[story-worker] Auto-resuming pending GPU job in {prod_dir.name} after container restart..."],
                "returncode": None,
                "error": None,
                "pid": None,
            }
        threading.Thread(target=_worker_thread, args=(job_id, ["--resume", str(prod_dir)]), daemon=True).start()


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("STORY_WORKER_PORT", "8766"))
    uvicorn.run(app, host="0.0.0.0", port=port)
