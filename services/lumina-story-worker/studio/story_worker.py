#!/usr/bin/env python3
"""Lumina Studio — Independent Story & Production Worker Service.

Runs `scripts/create_story.py` jobs inside its own isolated Docker container (`Dockerfile.story`),
streaming live logs and status over HTTP to the Lumina Studio UI container (`Dockerfile.ui`).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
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


GPU_PROVISIONER_URL = os.environ.get("GPU_PROVISIONER_URL", "").strip().rstrip("/")
BILLING_SERVICE_URL = os.environ.get("BILLING_SERVICE_URL", "").strip().rstrip("/")
ANALYTICS_SERVICE_URL = os.environ.get("ANALYTICS_SERVICE_URL", "").strip().rstrip("/")


def _svc_post(base_url: str, path: str, payload: dict[str, Any], timeout: float = 5.0) -> dict[str, Any] | None:
    if not base_url:
        return None
    try:
        req = urllib.request.Request(
            f"{base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _meter_and_deduct(job_id: str, story_dir: str, model_key: str, artifact_name: str, qty: float, mtype: str, mname: str, provider: str, gpu_type: str, purpose: str) -> None:
    """Fire-and-forget idempotent credit deduction to `lumina-billing` + telemetry event to `lumina-analytics`."""
    prod_key = Path(story_dir).name if story_dir else job_id
    d_key = f"{prod_key}:{artifact_name}:{model_key}"
    res = _svc_post(
        BILLING_SERVICE_URL,
        "/deduct",
        {
            "deduction_key": d_key,
            "org_id": "org_personal",
            "production_id": prod_key,
            "model_key": model_key,
            "quantity": qty,
            "description": f"{prod_key} • {artifact_name} ({mname})",
        },
        timeout=4.0,
    )
    billed_usd = float((res or {}).get("billed_usd") or 0.0)
    _svc_post(
        ANALYTICS_SERVICE_URL,
        "/events/usage",
        {
            "production_id": prod_key,
            "artifact_name": artifact_name,
            "model_type": mtype,
            "model_name": mname,
            "provider": provider,
            "gpu_type": gpu_type,
            "purpose": purpose,
            "render_sec": qty if gpu_type == "RTX 5090" else 0.0,
            "total_cost_usd": billed_usd,
        },
        timeout=4.0,
    )


def _prov_http(method: str, path: str, payload: dict[str, Any] | None = None, timeout: float = 8.0) -> dict[str, Any]:
    url = f"{GPU_PROVISIONER_URL}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _append_log(job_id: str, line: str) -> None:
    with _LOCK:
        j = _JOBS.get(job_id)
        if not j:
            return
        j["logs"].append(line)
        if len(j["logs"]) > 500:
            j["logs"] = j["logs"][-500:]


def _ensure_gpu_ready(job_id: str, args: list[str], *, wait_file: Path | None = None, hold_status: bool = True) -> bool:
    """Call `lumina-gpu-provisioner` to ensure a healthy video GPU is online.
    - When `hold_status=True` (blocking mode): holds job in `provisioning_gpu` before starting `create_story.py`.
    - When `hold_status=False` (parallel mode): kicks off provisioning in background and writes result to
      `wait_file` so Pre-Production, Suno/BGM, TTS, and Gemini Visual Assets run IMMEDIATELY and only
      Motion Video Render waits for the GPU!
    """
    def _write_wait(status: str, workers: list[Any] | None = None, error: str = "") -> None:
        if not wait_file:
            return
        try:
            wait_file.write_text(
                json.dumps({"status": status, "workers": workers or [], "error": error, "ts": time.time()}),
                encoding="utf-8",
            )
        except Exception:
            pass

    if not GPU_PROVISIONER_URL or "--reassemble-only" in args:
        _write_wait("ready")
        return True
    try:
        res = _prov_http(
            "POST",
            "/provision",
            {"role": "video", "workers": 1, "idempotency_key": job_id, "provider": "auto"},
            timeout=10.0,
        )
    except Exception as exc:
        _append_log(job_id, f"[story-worker] GPU provisioner unreachable ({exc}) — continuing with local/existing config.")
        _write_wait("ready")
        return True

    st = str(res.get("status") or "").lower()
    if st == "ready":
        _append_log(job_id, f"[story-worker] GPU ready: {res.get('message', 'healthy worker online')}")
        _write_wait("ready", res.get("workers") or [])
        return True

    prov_id = res.get("provision_job_id")
    if not prov_id:
        _append_log(job_id, f"[story-worker] GPU provisioner returned status={st} without job id — continuing.")
        _write_wait("ready")
        return True

    with _LOCK:
        j = _JOBS[job_id]
        if j["status"] == "stopped":
            _write_wait("failed", error="Job stopped")
            return False
        if hold_status:
            j["status"] = "provisioning_gpu"
        j["provision_job_id"] = prov_id
    if hold_status:
        _append_log(job_id, f"[story-worker] Waiting for GPU provisioning ({prov_id}) — job held in 'provisioning_gpu' until ready...")
    else:
        _append_log(job_id, f"[story-worker] Parallel GPU provisioning started ({prov_id}) — Pre-Production, BGM, TTS & Gemini Images running NOW (job will hold ONLY at Motion Render if GPU is still booting)...")

    seen_logs = 0
    consecutive_404s = 0
    while True:
        time.sleep(3.5)
        with _LOCK:
            if _JOBS[job_id]["status"] == "stopped":
                _append_log(job_id, "[story-worker] Job stopped while waiting for GPU provisioning.")
                _write_wait("failed", error="Job stopped")
                return False
        try:
            pst = _prov_http("GET", f"/provision/{prov_id}", timeout=6.0)
            consecutive_404s = 0
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                consecutive_404s += 1
                _append_log(job_id, f"[story-worker] GPU provisioner job {prov_id} missing (404 #{consecutive_404s}/3).")
                if consecutive_404s >= 3:
                    err = f"GPU provisioner restarted and lost job {prov_id}; please retry."
                    _write_wait("failed", error=err)
                    if hold_status:
                        with _LOCK:
                            _JOBS[job_id]["status"] = "failed"
                            _JOBS[job_id]["error"] = err
                    return False
                continue
            _append_log(job_id, f"[story-worker] Polling GPU provisioner ({prov_id}): {exc}")
            continue
        except Exception as exc:
            _append_log(job_id, f"[story-worker] Polling GPU provisioner ({prov_id}): {exc}")
            continue

        plogs = pst.get("logs") or []
        if len(plogs) > seen_logs:
            for ln in plogs[seen_logs:]:
                _append_log(job_id, ln)
            seen_logs = len(plogs)

        cur = str(pst.get("status") or "").lower()
        if cur == "ready":
            with _LOCK:
                if _JOBS[job_id]["status"] == "stopped":
                    _write_wait("failed", error="Job stopped")
                    return False
                if _JOBS[job_id]["status"] == "provisioning_gpu":
                    _JOBS[job_id]["status"] = "running"
            _write_wait("ready", pst.get("workers") or [])
            _append_log(job_id, f"[story-worker] GPU cluster READY ({len(pst.get('workers') or [])} worker(s))!")
            return True
        if cur == "failed":
            err = str(pst.get("error") or "GPU provisioning failed")
            _write_wait("failed", error=err)
            if hold_status:
                with _LOCK:
                    _JOBS[job_id]["status"] = "failed"
                    _JOBS[job_id]["error"] = f"GPU provisioning failed: {err}"
            _append_log(job_id, f"[story-worker] ERROR: GPU provisioning failed: {err}")
            return False


def _worker_thread(job_id: str, args: list[str]) -> None:
    # 1) Pre-flight AI Credits balance check via lumina-billing (skip on local reassembly)
    if BILLING_SERVICE_URL and "--reassemble-only" not in args:
        chk = _svc_post(BILLING_SERVICE_URL, "/check-balance", {"org_id": "org_personal", "min_credits": 10}, timeout=4.0)
        if chk and chk.get("ok") and not chk.get("sufficient", True):
            msg = f"Insufficient AI Credits ({chk.get('available_credits', 0)} cr available, min {chk.get('required_min_credits', 10)} cr required). Please add credits in Billing & Credits."
            _append_log(job_id, f"[story-worker] BLOCKED: {msg}")
            with _LOCK:
                _JOBS[job_id]["status"] = "failed"
                _JOBS[job_id]["error"] = msg
            return

    # 2) Determine if GPU is only needed for Motion Video (parallel mode: Pre-Prod, BGM, TTS & Cloud Images run NOW!)
    needs_local_img_gpu = False
    for idx_a, a in enumerate(args):
        if a in ("--image-backend", "--edit-backend-image") and idx_a + 1 < len(args):
            if str(args[idx_a + 1]).lower() in ("flux", "qwen"):
                needs_local_img_gpu = True
    proc_env = dict(os.environ)
    wait_file: Path | None = None
    # In Guided Stage-by-Stage Review mode (--step-by-step), only provision GPU when ready for Motion Render!
    skip_gpu_for_review_step = False
    if "--step-by-step" in args and not needs_local_img_gpu:
        resume_dir: Path | None = None
        for idx_a, a in enumerate(args):
            if a == "--resume" and idx_a + 1 < len(args):
                resume_dir = Path(args[idx_a + 1])
                break
        if resume_dir is None or not resume_dir.exists():
            # Fresh job: Checkpoint 1 only runs Pre-Production + Audio (zero GPU needed!)
            skip_gpu_for_review_step = True
        else:
            has_visuals = (resume_dir / "thumbnail.png").exists() or bool(list(resume_dir.glob("scene_*_keyframe.png")))
            has_final = (resume_dir / "final_story.mp4").exists()
            if not has_visuals or has_final:
                # Checkpoint 2 (Visual Assets with cloud images) or Final Assembly (CPU FFmpeg): zero GPU needed!
                skip_gpu_for_review_step = True

    # Zero-GPU Output Modes, Cloud Video Backends, or user-unchecked Video Motion (--skip-video) NEVER need a Vast.ai GPU!
    if "--skip-video" in args:
        skip_gpu_for_review_step = True
    for idx_a, a in enumerate(args):
        if a == "--output-mode" and idx_a + 1 < len(args):
            if str(args[idx_a + 1]).strip().lower() in ("static_vfx", "static_vfx_lyrics", "audio_lyrics", "static_slideshow"):
                skip_gpu_for_review_step = True
                break
        if a == "--video-backend" and idx_a + 1 < len(args):
            if str(args[idx_a + 1]).strip().lower().startswith("fal_"):
                skip_gpu_for_review_step = True
                break

    if "--reassemble-only" not in args and not skip_gpu_for_review_step and GPU_PROVISIONER_URL:
        if needs_local_img_gpu:
            if not _ensure_gpu_ready(job_id, args, hold_status=True):
                return
        else:
            wait_file = Path(f"/tmp/lumina_gpu_{job_id}.json")
            wait_file.unlink(missing_ok=True)
            proc_env["GPU_PROVISION_WAIT_FILE"] = str(wait_file)
            threading.Thread(
                target=_ensure_gpu_ready,
                args=(job_id, args),
                kwargs={"wait_file": wait_file, "hold_status": False},
                daemon=True,
            ).start()

    cmd = [sys.executable, "-u", str(SCRIPTS_DIR / "create_story.py"), *args]
    last_hb = time.time()
    uses_fal = any("fal" in str(a).lower() for a in args)
    is_lipsync = any(str(a).lower() in ("concert", "skit", "shortfilm", "webseries", "music_video", "dance") for a in args)
    img_model_key = "fal_zimage" if uses_fal else "gemini_flash_image"
    img_model_name = "fal.ai Z-Image / FLUX" if uses_fal else "Gemini 3.1 Flash Image"
    img_provider = "fal.ai" if uses_fal else "google-gemini"
    vid_model_key = "ltx25_1080p_lipsync" if is_lipsync else "ltx25_1080p_motion"
    vid_model_name = "LTX-2.5 1080p A2Vid (Lip-Sync)" if is_lipsync else "LTX-2.5 1080p I2V Cinema"
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(PROJECT_ROOT),
            env=proc_env,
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
            if GPU_PROVISIONER_URL and (time.time() - last_hb) >= 30.0:
                last_hb = time.time()
                try:
                    _prov_http("POST", "/heartbeat", {"source": "lumina-story-worker", "active_jobs": 1}, timeout=2.0)
                except Exception:
                    pass
            clean = line.rstrip()
            if not clean:
                continue
            cur_story_dir = ""
            with _LOCK:
                j = _JOBS[job_id]
                j["logs"].append(clean)
                if len(j["logs"]) > 500:
                    j["logs"] = j["logs"][-500:]
                m_sb = re.search(r"Saved storyboard:\s*(.+storyboard\.json)", clean)
                if m_sb:
                    j["story_dir"] = str(Path(m_sb.group(1).strip()).parent)
                if "[MOTION HOLD]" in clean and j["status"] == "running":
                    j["status"] = "provisioning_gpu"
                elif "[MOTION RESUME]" in clean and j["status"] == "provisioning_gpu":
                    j["status"] = "running"
                cur_story_dir = j.get("story_dir", "")

            # Real-time credit metering & deduction hooks
            if BILLING_SERVICE_URL:
                if "Saved storyboard:" in clean:
                    threading.Thread(
                        target=_meter_and_deduct,
                        args=(job_id, cur_story_dir, "gemini_llm_run", "storyboard.json", 1.0, "llm", "Gemini 2.5 Flash", "google-gemini", "API", "storyboard"),
                        daemon=True,
                    ).start()
                elif (m_img := re.search(r"Saved\s+(?:keyframe|character sheet|environment|thumbnail)[^:]*:\s*([^\s]+\.png)", clean, re.I)):
                    fname = Path(m_img.group(1)).name
                    threading.Thread(
                        target=_meter_and_deduct,
                        args=(job_id, cur_story_dir, img_model_key, fname, 1.0, "image", img_model_name, img_provider, "API", "visual_asset"),
                        daemon=True,
                    ).start()
                elif "Saved Suno" in clean or "Downloaded Suno" in clean:
                    threading.Thread(
                        target=_meter_and_deduct,
                        args=(job_id, cur_story_dir, "suno_music", "song.mp3", 1.0, "music", "Suno AI Music", "suno", "API", "bgm_or_song"),
                        daemon=True,
                    ).start()
                elif (m_vid := re.search(r"Saved\s+(scene_\d+[^\s]*\.mp4).*?(?:in\s+([\d.]+)s)?", clean, re.I)):
                    fname = Path(m_vid.group(1)).name
                    rsec = float(m_vid.group(2) or 180.0)
                    threading.Thread(
                        target=_meter_and_deduct,
                        args=(job_id, cur_story_dir, vid_model_key, fname, rsec, "lipsync" if is_lipsync else "motion", vid_model_name, "vast.ai", "RTX 5090", "scene_video"),
                        daemon=True,
                    ).start()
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
        active = sum(1 for j in _JOBS.values() if j.get("status") in ("running", "provisioning_gpu"))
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
