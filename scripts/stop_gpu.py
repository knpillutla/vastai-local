#!/usr/bin/env python3
"""Immediately cancel any running GPU job (LTX-2.5, FLUX/Qwen image edit, or Ollama LLM) and free VRAM."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(PROJECT_ROOT / "api"))

from test_api_client import discover_api_url  # noqa: E402
from vast_client import DEFAULT_CONFIG_PATH  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Cancel active GPU jobs and unload Ollama VRAM on Vast.ai.")
    parser.add_argument("-e", "--env", default="prod", help="Environment (default: prod).")
    parser.add_argument("-c", "--config", default=str(DEFAULT_CONFIG_PATH), help="Path to config.toml.")
    parser.add_argument("--url", default=None, help="Optional API base URL override.")
    parser.add_argument("--api-key", default="", help="Optional Bearer token.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    alias = f"vast-video-{args.env}"

    try:
        base_url = (args.url or discover_api_url(args.config, args.env, 8080)).rstrip("/")
    except Exception as exc:
        print(f"Could not auto-discover API URL ({exc}); falling back to SSH cleanup...")
        base_url = None

    if base_url:
        headers = {"Accept": "application/json"}
        if args.api_key:
            headers["Authorization"] = f"Bearer {args.api_key}"
        req = urllib.request.Request(f"{base_url}/gpu/cancel", data=b"", headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            print(f"API cancel response ({base_url}/gpu/cancel):")
            print(json.dumps(data, indent=2))
        except Exception as exc:
            print(f"Note: API /gpu/cancel failed ({exc}); running SSH kill fallback...")
            base_url = None

    if not base_url:
        subprocess.run(
            [
                "ssh",
                "-o",
                "ConnectTimeout=8",
                "-T",
                alias,
                "pkill -9 -f 'run_image_edit\\.py' 2>/dev/null || true; "
                "pkill -9 -f 'run_ltx25\\.sh' 2>/dev/null || true; "
                "pkill -9 -f 'ltx_pipelines' 2>/dev/null || true; "
                "pkill -9 -f 'test_video_gen\\.py' 2>/dev/null || true; "
                "pkill -9 -f '/usr/local/lib/ollama/llama-server' 2>/dev/null || true; "
                "pkill -9 -f 'ollama runner' 2>/dev/null || true",
            ],
            check=False,
        )

    res = subprocess.run(
        [
            "ssh",
            "-o",
            "ConnectTimeout=8",
            "-T",
            alias,
            "nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode == 0 and res.stdout.strip():
        last_line = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()][-1]
        print(f"GPU status ({alias}): {last_line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
