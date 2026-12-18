#!/usr/bin/env python3
"""Auto-destroy Vast.ai instances that have been idle (no GPU or API activity) for N minutes.

Modes:
  1. Continuous watcher (default):   auto_destroy_idle.bat --idle-minutes 60
  2. Single check (for cron/tasks):  auto_destroy_idle.bat --once --idle-minutes 60
  3. Windows Task Scheduler setup:   auto_destroy_idle.bat --install-task --idle-minutes 60
                                     auto_destroy_idle.bat --uninstall-task
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from vast_client import (
    DEFAULT_CONFIG_PATH,
    VastAPIError,
    VastClient,
    VastConfigError,
    get_state_path,
    load_config,
    remove_instances_from_state,
)

TASK_NAME = "VastAI-AutoDestroyIdle"
SCRIPT_DIR = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Auto-destroy Vast.ai instances after a period of inactivity (default: 60 minutes)."
    )
    parser.add_argument("-c", "--config", default=str(DEFAULT_CONFIG_PATH))
    parser.add_argument("--idle-minutes", type=float, default=60.0, help="Idle timeout in minutes (default: 60).")
    parser.add_argument("--gpu-threshold", type=float, default=5.0, help="GPU util %% considered active (default: 5.0).")
    parser.add_argument("--poll-seconds", type=int, default=60, help="Seconds between checks in watch mode (default: 60).")
    parser.add_argument("--once", action="store_true", help="Run a single check and exit (for Task Scheduler).")
    parser.add_argument("--dry-run", action="store_true", help="Log what would be destroyed without actually destroying.")
    parser.add_argument("--install-task", action="store_true", help="Register a Windows Scheduled Task (runs every 5 min).")
    parser.add_argument("--uninstall-task", action="store_true", help="Remove the Windows Scheduled Task.")
    return parser.parse_args()


def get_tracker_path(config_path: str) -> Path:
    return Path(config_path).resolve().parent / ".vast_idle_tracker.json"


def load_tracker(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def save_tracker(path: Path, data: dict[str, dict]) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def has_active_api_jobs(inst: dict) -> bool:
    """Check if our Video REST API on port 8080 reports queued/running jobs."""
    public_ip = inst.get("public_ipaddr")
    mapped = (inst.get("ports") or {}).get("8080/tcp")
    if not (public_ip and isinstance(mapped, list) and mapped and mapped[0].get("HostPort")):
        return False
    base = f"http://{public_ip}:{mapped[0]['HostPort']}"
    try:
        with urllib.request.urlopen(f"{base}/jobs", timeout=4) as resp:
            jobs = json.loads(resp.read().decode("utf-8"))
            if isinstance(jobs, list):
                return any(j.get("status") in {"queued", "running"} for j in jobs)
    except Exception:
        pass
    return False


def check_once(
    client: VastClient,
    state_path: Path,
    tracker_path: Path,
    idle_minutes: float,
    gpu_threshold: float,
    dry_run: bool,
) -> None:
    now = datetime.now(timezone.utc)
    now_str = now.strftime("%Y-%m-%d %H:%M:%S UTC")
    instances = client.list_instances()
    tracker = load_tracker(tracker_path)
    active_ids: set[str] = set()
    destroyed_ids: set[int] = set()

    if not instances:
        print(f"[{now_str}] No active Vast.ai instances.")
        if tracker:
            save_tracker(tracker_path, {})
        return

    for inst in instances:
        inst_id = int(inst["id"])
        key = str(inst_id)
        active_ids.add(key)

        status = str(inst.get("actual_status") or inst.get("cur_state") or "unknown")
        gpu_util = float(inst.get("gpu_util") or 0.0)
        label = inst.get("label") or "-"
        api_busy = has_active_api_jobs(inst) if status == "running" else False

        is_active = (status != "running") or (gpu_util >= gpu_threshold) or api_busy
        if is_active or key not in tracker:
            tracker[key] = {
                "last_active_at": now.isoformat(),
                "label": label,
                "gpu_name": inst.get("gpu_name"),
            }
            reason = "loading" if status != "running" else ("API job active" if api_busy else f"GPU {gpu_util:.1f}%")
            if key not in tracker or is_active:
                print(f"[{now_str}] Instance {inst_id} ({label}): ACTIVE ({reason}) — idle timer reset.")
            continue

        last_active = datetime.fromisoformat(tracker[key]["last_active_at"])
        idle_mins = (now - last_active).total_seconds() / 60.0
        remaining = max(0.0, idle_minutes - idle_mins)
        print(
            f"[{now_str}] Instance {inst_id} ({label}): IDLE {idle_mins:.1f}/{idle_minutes:.0f} min "
            f"(GPU {gpu_util:.1f}%, API idle; destroy in {remaining:.1f} min)"
        )

        if idle_mins >= idle_minutes:
            if dry_run:
                print(f"  [DRY RUN] Would destroy idle instance {inst_id} ({label}).")
            else:
                try:
                    client.destroy_instance(inst_id)
                    print(f"  AUTO-DESTROYED idle instance {inst_id} ({label}) after {idle_mins:.1f} min of inactivity.")
                    destroyed_ids.add(inst_id)
                    tracker.pop(key, None)
                except VastAPIError as exc:
                    print(f"  Error destroying instance {inst_id}: {exc}", file=sys.stderr)

    # Prune stale entries for instances no longer on Vast.ai
    tracker = {k: v for k, v in tracker.items() if k in active_ids and int(k) not in destroyed_ids}
    save_tracker(tracker_path, tracker)
    if destroyed_ids:
        remove_instances_from_state(state_path, destroyed_ids)


def install_windows_task(config_path: str, idle_minutes: float) -> int:
    python_exe = sys.executable
    script_path = Path(__file__).resolve()
    tr = f'"{python_exe}" "{script_path}" --once --config "{Path(config_path).resolve()}" --idle-minutes {idle_minutes}'
    cmd = [
        "schtasks",
        "/Create",
        "/F",
        "/SC",
        "MINUTE",
        "/MO",
        "5",
        "/TN",
        TASK_NAME,
        "/TR",
        tr,
    ]
    print(f"Installing Windows Scheduled Task '{TASK_NAME}' (runs every 5 minutes, idle timeout={idle_minutes:.0f} min)...")
    subprocess.run(cmd, check=True)
    print(f"Installed! Check status anytime with: schtasks /Query /TN {TASK_NAME}")
    print(f"Uninstall anytime with: auto_destroy_idle.bat --uninstall-task")
    return 0


def uninstall_windows_task() -> int:
    print(f"Removing Windows Scheduled Task '{TASK_NAME}'...")
    subprocess.run(["schtasks", "/Delete", "/F", "/TN", TASK_NAME], check=True)
    print("Removed.")
    return 0


def main() -> int:
    args = parse_args()

    if args.install_task:
        return install_windows_task(args.config, args.idle_minutes)
    if args.uninstall_task:
        return uninstall_windows_task()

    try:
        config = load_config(args.config)
    except VastConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    client = VastClient(
        api_key=config["account"]["api_key"],
        base_url=config["account"]["api_base_url"],
    )
    state_path = get_state_path(config, args.config)
    tracker_path = get_tracker_path(args.config)

    try:
        while True:
            check_once(
                client,
                state_path,
                tracker_path,
                idle_minutes=args.idle_minutes,
                gpu_threshold=args.gpu_threshold,
                dry_run=args.dry_run,
            )
            if args.once:
                return 0
            time.sleep(args.poll_seconds)
    except KeyboardInterrupt:
        print("\nStopped idle watchdog.")
        return 0
    except VastAPIError as exc:
        print(f"API error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
