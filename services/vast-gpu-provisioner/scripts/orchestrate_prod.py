#!/usr/bin/env python3
"""All-in-one idempotent, self-healing orchestrator for Vast.ai prod GPU workers.

Invoked automatically by `vast.bat prod provision [args...]`.
Composes the individual debugging scripts cleanly:
  1. Self-heal & destroy stuck/exited/offline/error instances (or all with --fresh)
  2. Idempotent provision (`provision_instance.py`) — reuses healthy workers, rents only missing ones
  3. Wait for all workers' R2/HF model sync (`setup_worker_bg.py`) with auto-repair on host failure
  4. Auto-seed Cloudflare R2 archive (`sync_models_to_r2.py`) if [r2] is configured & bucket is empty
  5. Auto-deploy latest API + warm LTX-2.5 daemon (`deploy_api.py`) & verify `/health`

Individual scripts (`provision_instance.py`, `deploy_api.py`, `sync_models_to_r2.py`,
`check_provision_status.py`) remain standalone for targeted debugging.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from vast_client import (  # noqa: E402
    DEFAULT_CONFIG_PATH,
    VastClient,
    get_state_path,
    load_config,
    load_state,
    remove_instances_from_state,
    resolve_env_config,
)

BROKEN_STATES = {"exited", "offline", "error", "destroyed"}


def parse_args() -> tuple[argparse.Namespace, list[str]]:
    p = argparse.ArgumentParser(
        description="Idempotent, self-healing Vast.ai prod orchestrator (cleanup -> provision -> R2 sync -> deploy -> verify)."
    )
    p.add_argument("-c", "--config", default=DEFAULT_CONFIG_PATH)
    p.add_argument("-e", "--env", default="prod")
    p.add_argument("--workers", type=int, default=1, help="Target number of healthy prod workers (1..4; default: 1)")
    p.add_argument("--fresh", action="store_true", help="Destroy all existing prod instances first before provisioning fresh ones")
    p.add_argument("--dry-run", action="store_true", help="Preview matching offers without renting or modifying instances")
    p.add_argument("--skip-r2-push", action="store_true", help="Skip automatic 1-time model upload to Cloudflare R2")
    p.add_argument("--skip-deploy", action="store_true", help="Skip automatic deploy_api.py phase")
    p.add_argument("--no-wait", action="store_true", help="Return immediately after renting (background setup only)")
    p.add_argument("--setup-timeout", type=int, default=1800, help="Max seconds to wait for model download/sync (default: 1800)")
    return p.parse_known_args()


def _load_tracked_env_ids(state_path: Path, env_name: str) -> set[int]:
    ids: set[int] = set()
    for item in load_state(state_path):
        if isinstance(item, dict) and item.get("env") == env_name and item.get("id"):
            try:
                ids.add(int(item["id"]))
            except Exception:
                pass
    return ids


def phase_1_self_heal(
    client: VastClient,
    state_path: Path,
    env_name: str,
    *,
    fresh: bool,
    dry_run: bool,
) -> list[dict[str, Any]]:
    print("\n=== [1/5] Self-Healing & Inspecting Existing Vast.ai Instances ===", flush=True)
    tracked_ids = _load_tracked_env_ids(state_path, env_name)
    live = client.list_instances()
    live_by_id = {int(i["id"]): i for i in live if i.get("id")}

    # Prune state entries that no longer exist on Vast.ai
    for tid in list(tracked_ids):
        if tid not in live_by_id:
            if not dry_run:
                remove_instances_from_state(state_path, {tid})
            print(f"  [cleanup] Pruned vanished instance {tid} from local state.", flush=True)

    healthy_running: list[dict[str, Any]] = []
    for iid, inst in sorted(live_by_id.items()):
        lbl = str(inst.get("label") or "").lower()
        is_our_env = (iid in tracked_ids) or (f"video-{env_name}" in lbl) or (env_name == "prod" and "5090" in lbl)
        if not is_our_env:
            continue
        status = str(inst.get("actual_status") or inst.get("cur_state") or "unknown").lower()
        intended = str(inst.get("intended_status") or "").lower()

        if fresh:
            print(f"  [--fresh] Destroying existing {env_name} instance {iid} (status={status})...", flush=True)
            if not dry_run:
                try:
                    client.destroy_instance(iid)
                except Exception as exc:
                    print(f"    Warning: destroy {iid} returned: {exc}", flush=True)
                remove_instances_from_state(state_path, {iid})
            continue

        is_stuck_sched = status in ("scheduling", "created") and not inst.get("ssh_host")
        if status in BROKEN_STATES or intended == "stopped" or is_stuck_sched:
            print(f"  [self-heal] Destroying broken/stuck instance {iid} (status={status}, intended={intended})...", flush=True)
            if not dry_run:
                try:
                    client.destroy_instance(iid)
                except Exception as exc:
                    print(f"    Warning: destroy {iid} returned: {exc}", flush=True)
                remove_instances_from_state(state_path, {iid})
            continue

        healthy_running.append(inst)
        print(
            f"  [healthy] Reusing instance {iid} ({inst.get('gpu_name')}, status={status}, "
            f"${float(inst.get('dph_total') or 0):.3f}/hr)",
            flush=True,
        )

    return healthy_running


def phase_2_provision(
    config_path: str,
    env_name: str,
    workers: int,
    extra_args: list[str],
    *,
    dry_run: bool,
) -> int:
    print(f"\n=== [2/5] Idempotent Provisioning (target={workers} worker(s), env={env_name}) ===", flush=True)
    cmd = [
        sys.executable,
        str(SCRIPT_DIR / "provision_instance.py"),
        "--config", config_path,
        "--env", env_name,
        "--download-models",
        "--workers", str(workers),
        "--yes",
    ]
    if env_name == "prod" and "--single" not in extra_args and "--video-only" not in extra_args:
        cmd.append("--video-only")
    if dry_run:
        cmd.append("--dry-run")
    cmd.extend(extra_args)

    proc = subprocess.run(cmd, check=False)
    return proc.returncode


def phase_3_wait_for_models(
    client: VastClient,
    state_path: Path,
    env_name: str,
    workers: int,
    timeout_s: int,
) -> list[dict[str, Any]]:
    print(f"\n=== [3/5] Waiting for Model Sync (Cloudflare R2 / HF) on {workers} Worker(s) ===", flush=True)
    logs_dir = PROJECT_ROOT / "logs"
    deadline = time.monotonic() + timeout_s
    last_print = 0.0

    while time.monotonic() < deadline:
        tracked_ids = _load_tracked_env_ids(state_path, env_name)
        live = client.list_instances()
        env_live = [
            i for i in live
            if i.get("id") and (
                int(i["id"]) in tracked_ids
                or f"video-{env_name}" in str(i.get("label") or "").lower()
            )
        ]

        ready_list: list[dict[str, Any]] = []
        status_lines: list[str] = []
        for inst in env_live:
            iid = int(inst["id"])
            st = str(inst.get("actual_status") or inst.get("cur_state") or "unknown").lower()
            log_p = logs_dir / f"setup-worker-{iid}.log"
            tail_lines: list[str] = []
            if log_p.exists():
                try:
                    tail_lines = [ln.strip() for ln in log_p.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()][-3:]
                except Exception:
                    pass
            tail_blob = " | ".join(tail_lines)
            is_log_ready = any(f"[bg:{iid}] READY" in ln for ln in tail_lines)
            is_failed = st in BROKEN_STATES or any("Traceback" in ln or "RuntimeError:" in ln for ln in tail_lines)

            if st == "running" and (is_log_ready or not log_p.exists()):
                ready_list.append(inst)
                status_lines.append(f"  - w:{iid} READY ({st})")
            elif is_failed:
                status_lines.append(f"  - w:{iid} FAILED ({st}): {tail_blob[:120]}")
            else:
                snippet = tail_lines[-1][:110] if tail_lines else f"status={st}"
                status_lines.append(f"  - w:{iid} syncing... {snippet}")

        now = time.monotonic()
        if now - last_print >= 15.0 or len(ready_list) >= workers:
            print(f"[sync] {len(ready_list)}/{workers} worker(s) READY:", flush=True)
            for sl in status_lines:
                print(sl, flush=True)
            last_print = now

        if len(ready_list) >= workers:
            return ready_list[:workers]
        time.sleep(5)

    raise TimeoutError(f"Timed out after {timeout_s}s waiting for {workers} worker(s) to finish model sync.")


def phase_4_auto_seed_r2(
    cfg: dict[str, Any],
    env_name: str,
    worker: dict[str, Any],
    priv_key: Path | None,
) -> None:
    r2 = cfg.get("r2") or {}
    endpoint = str(r2.get("endpoint") or os.environ.get("R2_ENDPOINT") or "").strip()
    bucket = str(r2.get("bucket") or os.environ.get("R2_BUCKET") or "").strip()
    prefix = str(r2.get("prefix") or os.environ.get("R2_PREFIX") or "models").strip().strip("/")
    ak = str(r2.get("access_key_id") or os.environ.get("R2_ACCESS_KEY_ID") or "").strip()
    sk = str(r2.get("secret_access_key") or os.environ.get("R2_SECRET_ACCESS_KEY") or "").strip()

    if not (endpoint and bucket and ak and sk):
        print("\n=== [4/5] Cloudflare R2 not configured in config.toml [r2] — skipping R2 archive check ===", flush=True)
        return

    print(f"\n=== [4/5] Verifying Cloudflare R2 Archive (r2://{bucket}/{prefix}) ===", flush=True)
    host = str(worker.get("ssh_host") or "")
    port = int(worker.get("ssh_port") or 0)
    iid = int(worker["id"])
    if not host or not port:
        return

    check_script = f"""set -e
if ! command -v rclone >/dev/null 2>&1; then
    curl -fsSL https://downloads.rclone.org/rclone-current-linux-amd64.zip -o /tmp/rclone.zip
    python3 -c "import zipfile; z=zipfile.ZipFile('/tmp/rclone.zip'); m=[n for n in z.namelist() if n.endswith('/rclone')][0]; open('/usr/local/bin/rclone','wb').write(z.read(m))"
    chmod +x /usr/local/bin/rclone
    rm -f /tmp/rclone.zip
fi
RCLONE_CONFIG_R2_TYPE=s3 \
RCLONE_CONFIG_R2_PROVIDER=Cloudflare \
RCLONE_CONFIG_R2_ACCESS_KEY_ID={shlex.quote(ak)} \
RCLONE_CONFIG_R2_SECRET_ACCESS_KEY={shlex.quote(sk)} \
RCLONE_CONFIG_R2_ENDPOINT={shlex.quote(endpoint)} \
RCLONE_CONFIG_R2_ACL=private \
rclone lsf "r2:{bucket}/{prefix}/ltx-2.5/diffusion_models/ltx-2.5-22b-distilled-transformer-bf16.safetensors" 2>/dev/null | grep -q safetensors && echo "R2_PRESENT" || echo "R2_MISSING"
"""
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=10"]
    if priv_key and priv_key.exists():
        cmd.extend(["-i", str(priv_key)])
    cmd.extend(["-p", str(port), f"root@{host}", "bash -s"])
    res = subprocess.run(cmd, input=check_script.replace("\r\n", "\n").encode("utf-8"), capture_output=True, check=False)
    out = (res.stdout or b"").decode("utf-8", errors="replace")

    if "R2_PRESENT" in out:
        print(f"  [OK] Cloudflare R2 archive r2://{bucket}/{prefix} is already populated!", flush=True)
        return

    print(f"  [R2] Archive not yet in R2 — auto-uploading ~80 GB from worker {iid} -> r2://{bucket}/{prefix}...", flush=True)
    sync_cmd = [
        sys.executable,
        str(SCRIPT_DIR / "sync_models_to_r2.py"),
        "--env", env_name,
        "--instance-id", str(iid),
    ]
    sync_res = subprocess.run(sync_cmd, check=False)
    if sync_res.returncode == 0:
        print("  [OK] Cloudflare R2 model archive populated! All future boots will pull in ~2-3 min.", flush=True)
    else:
        print(f"  [WARN] R2 auto-upload returned exit code {sync_res.returncode}; continuing with API deploy.", flush=True)


def phase_5_deploy_and_verify(config_path: str, env_name: str, workers: int, *, force_deploy: bool = False) -> int:
    print(f"\n=== [5/5] Verifying / Deploying API + Warm LTX-2.5 Daemon ({workers} Worker(s)) ===", flush=True)
    state_path = get_state_path(load_config(config_path), config_path)
    env_items = [
        item for item in load_state(state_path)
        if isinstance(item, dict) and item.get("env") == env_name and item.get("api_url")
    ]
    all_healthy_warm = (not force_deploy) and len(env_items) >= workers
    if all_healthy_warm:
        for item in env_items[:workers]:
            url = str(item["api_url"]).rstrip("/")
            try:
                with urllib.request.urlopen(f"{url}/health", timeout=5) as resp:
                    h = json.loads(resp.read().decode("utf-8"))
                if h.get("status") == "ok" and h.get("ltx_daemon_warm"):
                    print(f"  [OK] Instance {item.get('id')} already healthy & warm ({url}) — skipping redeploy.", flush=True)
                else:
                    all_healthy_warm = False
                    break
            except Exception:
                all_healthy_warm = False
                break
    if all_healthy_warm:
        return 0

    cmd = [
        sys.executable,
        str(SCRIPT_DIR / "deploy_api.py"),
        "--config", config_path,
        "--env", env_name,
        "--workers", str(workers),
        "--force",
    ]
    proc = subprocess.run(cmd, check=False)
    if proc.returncode != 0:
        return proc.returncode

    # Refresh state and check /health for warm daemon status
    for item in load_state(state_path):
        if isinstance(item, dict) and item.get("env") == env_name and item.get("api_url"):
            url = str(item["api_url"]).rstrip("/")
            try:
                with urllib.request.urlopen(f"{url}/health", timeout=6) as resp:
                    h = json.loads(resp.read().decode("utf-8"))
                print(
                    f"  [LIVE] Instance {item.get('id')} -> {url}/health "
                    f"(status={h.get('status')}, ltx_daemon_warm={h.get('ltx_daemon_warm')})",
                    flush=True,
                )
            except Exception as exc:
                print(f"  [WARN] Health check on {url}: {exc}", flush=True)
    return 0


def main() -> int:
    args, extra_args = parse_args()
    workers = max(1, min(4, int(args.workers)))
    cfg = load_config(args.config)
    env_name, _, _, ssh_cfg = resolve_env_config(cfg, args.env)
    state_path = get_state_path(cfg, args.config)
    priv_key = Path(ssh_cfg.get("private_key_path") or "~/.ssh/id_ed25519").expanduser()

    client = VastClient(api_key=cfg["account"]["api_key"], base_url=cfg["account"]["api_base_url"])

    # 1. Self-heal stuck/broken instances (or wipe all if --fresh)
    healthy_running = phase_1_self_heal(client, state_path, env_name, fresh=args.fresh, dry_run=args.dry_run)

    # 2. Idempotent provision (skip completely if we already have >= target healthy running workers!)
    if len(healthy_running) >= workers and not args.fresh:
        print(
            f"\n=== [2/5] Already have {len(healthy_running)}/{workers} healthy running {env_name} worker(s) — skipping new rental ===",
            flush=True,
        )
        if args.dry_run or args.no_wait:
            return 0
    else:
        rc = phase_2_provision(args.config, env_name, workers, extra_args, dry_run=args.dry_run)
        if rc != 0 or args.dry_run or args.no_wait:
            return rc

    # 3. Wait for all workers' model sync (Cloudflare R2 fast-pull or HF fallback)
    ready_workers = phase_3_wait_for_models(client, state_path, env_name, workers, args.setup_timeout)

    # 4. Auto-seed Cloudflare R2 archive on first run so future boots take ~2-3 min
    if not args.skip_r2_push and ready_workers:
        phase_4_auto_seed_r2(cfg, env_name, ready_workers[0], priv_key)

    # 5. Deploy latest FastAPI + warm LTX-2.5 daemon + verify health
    if not args.skip_deploy:
        return phase_5_deploy_and_verify(args.config, env_name, workers)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
