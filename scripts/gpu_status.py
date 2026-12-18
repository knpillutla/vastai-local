#!/usr/bin/env python3
"""Check Vast.ai GPU utilization, VRAM, loaded Ollama models, running AI processes, and API queue status."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(PROJECT_ROOT / "api"))

from test_api_client import discover_api_url  # noqa: E402
from vast_client import DEFAULT_CONFIG_PATH  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect Vast.ai GPU utilization, VRAM, Ollama models, running processes, and API health."
    )
    parser.add_argument("-e", "--env", default="prod", help="Environment (default: prod).")
    parser.add_argument("-c", "--config", default=str(DEFAULT_CONFIG_PATH), help="Path to config.toml.")
    parser.add_argument("--url", default=None, help="Optional API base URL override.")
    parser.add_argument("--api-key", default="", help="Optional Bearer token.")
    parser.add_argument(
        "-w",
        "--watch",
        type=int,
        nargs="?",
        const=5,
        default=0,
        help="Refresh continuously every N seconds (default 5s when flag is given without a number).",
    )
    return parser.parse_args()


def _clean_ssh_output(raw: str) -> str:
    """Strip Vast.ai SSH welcome banner lines from stdout."""
    lines = []
    for ln in raw.splitlines():
        s = ln.strip()
        if s.startswith("Welcome to vast.ai.") or s == "Have fun!":
            continue
        lines.append(ln)
    return "\n".join(lines).strip()


def _check_api_health(base_url: str | None, api_key: str) -> str:
    if not base_url:
        return "not discovered"
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(f"{base_url}/health", headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        status = data.get("status", "unknown")
        workers = data.get("gpu_workers", "?")
        qsize = data.get("queue_size", "?")
        return f"{status} (gpu_workers={workers}, queue_size={qsize}) [{base_url}]"
    except Exception as exc:
        return f"unreachable ({exc}) [{base_url}]"


def fetch_and_print(alias: str, base_url: str | None, api_key: str) -> int:
    remote_script = (
        "echo '=== GPU ==='\n"
        "nvidia-smi --query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw "
        "--format=csv,noheader 2>/dev/null || echo 'nvidia-smi unavailable'\n"
        "echo '=== GPU PROCESSES ==='\n"
        "GPU_PROCS=$(nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader 2>/dev/null || true)\n"
        "if [ -n \"$GPU_PROCS\" ]; then echo \"$GPU_PROCS\"; else echo '(none - GPU idle)'; fi\n"
        "echo '=== OLLAMA MODELS ==='\n"
        "ollama ps 2>/dev/null || echo '(ollama not running)'\n"
        "echo '=== RUNNING AI / API PROCESSES ==='\n"
        "ps -eo pid,pcpu,pmem,etime,args --sort=-pcpu 2>/dev/null | "
        "grep -E 'uvicorn|run_image_edit|run_ltx25|ltx_pipelines|test_video_gen|llama-server|ollama serve' | "
        "grep -v grep || echo '(none)'\n"
    )

    api_status = _check_api_health(base_url, api_key)
    res = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=8", "-T", alias, remote_script],
        capture_output=True,
        text=True,
        check=False,
    )

    print(f"=== Vast.ai GPU Status ({alias}) ===")
    print(f"API Health: {api_status}\n")
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip()
        print(f"SSH error connecting to '{alias}': {err}", file=sys.stderr)
        return res.returncode

    out = _clean_ssh_output(res.stdout)
    print(out)
    return 0


def main() -> int:
    args = parse_args()
    alias = f"vast-video-{args.env}"
    try:
        base_url = (args.url or discover_api_url(args.config, args.env, 8080)).rstrip("/")
    except Exception:
        base_url = None

    if args.watch and args.watch > 0:
        try:
            while True:
                os.system("cls" if os.name == "nt" else "clear")
                print(f"[{time.strftime('%H:%M:%S')}] Refreshing every {args.watch}s (Ctrl+C to stop)\n")
                fetch_and_print(alias, base_url, args.api_key)
                time.sleep(args.watch)
        except KeyboardInterrupt:
            print("\nStopped watching GPU status.")
            return 0
    return fetch_and_print(alias, base_url, args.api_key)


if __name__ == "__main__":
    raise SystemExit(main())
