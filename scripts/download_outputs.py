#!/usr/bin/env python3
"""Download generated video output(s) from the Vast.ai instance to your local Downloads folder."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from vast_client import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_ENV,
    VastConfigError,
    load_config,
    resolve_env_config,
)


def parse_args() -> argparse.Namespace:
    default_downloads = str(Path.home() / "Downloads")
    parser = argparse.ArgumentParser(
        description="Download generated video output(s) from your Vast.ai instance to Downloads."
    )
    parser.add_argument(
        "-c",
        "--config",
        default=DEFAULT_CONFIG_PATH,
        help=f"Path to TOML config file (default: {DEFAULT_CONFIG_PATH})",
    )
    parser.add_argument(
        "-e",
        "--env",
        default=None,
        help=f"Environment profile from config (e.g. dev, prod; default: {DEFAULT_ENV}).",
    )
    parser.add_argument(
        "--remote",
        default="/workspace/outputs/test_output.mp4",
        help="Remote file path on the Vast.ai instance (default: /workspace/outputs/test_output.mp4).",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Download all files from /workspace/outputs/ instead of just test_output.mp4.",
    )
    parser.add_argument(
        "--dest",
        default=default_downloads,
        help=f"Local destination folder (default: {default_downloads}).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    try:
        config = load_config(args.config)
        env_name, _, _, ssh_cfg = resolve_env_config(config, args.env)
    except VastConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    alias = (ssh_cfg.get("alias") or f"vast-video-{env_name}").strip()
    dest_dir = Path(args.dest).expanduser()
    dest_dir.mkdir(parents=True, exist_ok=True)

    remote_src = f"{alias}:/workspace/outputs/*" if args.all else f"{alias}:{args.remote}"
    cmd = ["scp", remote_src, str(dest_dir)]
    print(f"Using environment: {env_name} (SSH alias: {alias})")
    print(f"+ {' '.join(cmd)}")

    start_wall = datetime.now()
    start_mono = time.perf_counter()
    print(f"Download start time: {start_wall.strftime('%Y-%m-%d %H:%M:%S')}")

    try:
        subprocess.run(cmd, check=True)
    except subprocess.CalledProcessError as exc:
        end_wall = datetime.now()
        elapsed = time.perf_counter() - start_mono
        print(
            f"Download failed at {end_wall.strftime('%Y-%m-%d %H:%M:%S')} after {elapsed:.2f}s "
            f"(exit code {exc.returncode}). "
            "Verify the file exists on the instance and that setup_instance.bat has been run.",
            file=sys.stderr,
        )
        return exc.returncode

    end_wall = datetime.now()
    elapsed = time.perf_counter() - start_mono

    if args.all:
        print(f"Downloaded outputs to: {dest_dir}")
    else:
        local_file = dest_dir / Path(args.remote).name
        size_str = ""
        if local_file.exists():
            size_mb = local_file.stat().st_size / (1024 * 1024)
            speed_mbps = size_mb / elapsed if elapsed > 0 else 0.0
            size_str = f" ({size_mb:.2f} MB, {speed_mbps:.2f} MB/s)"
        print(f"Downloaded to: {local_file}{size_str}")

    print(f"Download start time: {start_wall.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Download end time:   {end_wall.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Total download time: {elapsed:.2f}s")

    # Fetch optional creation timing metadata (<remote>.meta.json) if present
    if not args.all:
        meta_remote = f"{args.remote}.meta.json"
        meta_proc = subprocess.run(
            ["ssh", alias, f"cat '{meta_remote}' 2>/dev/null"],
            capture_output=True,
            text=True,
        )
        if meta_proc.returncode == 0 and meta_proc.stdout.strip():
            try:
                # Vast.ai SSH welcome banner may precede JSON; locate first '{'
                raw = meta_proc.stdout
                json_start = raw.find("{")
                if json_start != -1:
                    meta = json.loads(raw[json_start:])
                    print("\n--- Video Creation Timing ---")
                    if meta.get("model"):
                        print(f"Model:           {meta['model']}")
                    if meta.get("resolution"):
                        print(f"Resolution:      {meta['resolution']} ({meta.get('duration_sec', '?')}s)")
                    if meta.get("start_time"):
                        print(f"Creation start:  {meta['start_time']}")
                    if meta.get("end_time"):
                        print(f"Creation end:    {meta['end_time']}")
                    if meta.get("generation_time_sec") is not None:
                        print(f"Generation time: {meta['generation_time_sec']}s")
                    if meta.get("total_time_sec") is not None:
                        print(f"Total create time: {meta['total_time_sec']}s")
            except json.JSONDecodeError:
                pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
