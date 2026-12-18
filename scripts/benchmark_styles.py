#!/usr/bin/env python3
"""Upload & run the 8-second multi-style benchmark on dev or prod and download all MP4s + report."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from vast_client import DEFAULT_CONFIG_PATH, DEFAULT_ENV, VastConfigError, load_config, resolve_env_config

SCRIPT_DIR = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    default_dest = str(Path.home() / "Downloads" / "vast-benchmarks")
    parser = argparse.ArgumentParser(
        description="Run 8-second multi-style video benchmark on dev (Wan2.1) or prod (LTX-2.5) and download results."
    )
    parser.add_argument("-c", "--config", default=DEFAULT_CONFIG_PATH)
    parser.add_argument("-e", "--env", default=None, help=f"dev or prod (default: {DEFAULT_ENV})")
    parser.add_argument("--dest", default=default_dest, help=f"Local destination folder (default: {default_dest})")
    parser.add_argument("--width", type=int, default=832, help="DEV only: width (default: 832; 1280 for 720p)")
    parser.add_argument("--height", type=int, default=480, help="DEV only: height (default: 480; 720 for 720p)")
    return parser.parse_args()


def run_cmd(cmd: list[str]) -> None:
    print(f"+ {' '.join(cmd)}")
    subprocess.run(cmd, check=True)


def main() -> int:
    args = parse_args()
    try:
        config = load_config(args.config)
        env_name, _, _, ssh_cfg = resolve_env_config(config, args.env)
    except VastConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    alias = (ssh_cfg.get("alias") or f"vast-video-{env_name}").strip()
    dest_dir = Path(args.dest).expanduser() / env_name
    dest_dir.mkdir(parents=True, exist_ok=True)

    prompts_file = SCRIPT_DIR / "style_prompts.json"
    try:
        run_cmd(["ssh", alias, "mkdir -p /workspace/outputs/benchmark"])
        run_cmd(["scp", str(prompts_file), f"{alias}:/workspace/style_prompts.json"])

        if env_name == "prod":
            bench_script = SCRIPT_DIR / "run_style_benchmark_prod.sh"
            run_cmd(["scp", str(bench_script), f"{alias}:/workspace/run_style_benchmark_prod.sh"])
            run_cmd(["scp", str(SCRIPT_DIR / "run_ltx25.sh"), f"{alias}:/workspace/run_ltx25.sh"])
            run_cmd(
                [
                    "ssh",
                    "-t",
                    alias,
                    "sed -i 's/\\r$//' /workspace/run_style_benchmark_prod.sh /workspace/run_ltx25.sh "
                    "&& chmod +x /workspace/run_style_benchmark_prod.sh /workspace/run_ltx25.sh "
                    "&& bash /workspace/run_style_benchmark_prod.sh",
                ]
            )
        else:
            bench_script = SCRIPT_DIR / "run_style_benchmark_dev.py"
            run_cmd(["scp", str(bench_script), f"{alias}:/workspace/run_style_benchmark_dev.py"])
            run_cmd(
                [
                    "ssh",
                    "-t",
                    alias,
                    "sed -i 's/\\r$//' /workspace/run_style_benchmark_dev.py "
                    "&& HF_HOME=/workspace/models python3 /workspace/run_style_benchmark_dev.py "
                    f"--width {args.width} --height {args.height}",
                ]
            )

        # Download all benchmark MP4s and timing reports
        print(f"\nDownloading benchmark videos + timing report to {dest_dir}...")
        dl_start_wall = datetime.now()
        dl_start = time.perf_counter()
        run_cmd(["scp", f"{alias}:/workspace/outputs/benchmark/*", str(dest_dir)])
        dl_elapsed = time.perf_counter() - dl_start
        dl_end_wall = datetime.now()

        print(f"\nDownloaded all '{env_name}' benchmark files to: {dest_dir}")
        print(f"Download start: {dl_start_wall.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"Download end:   {dl_end_wall.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"Download total: {dl_elapsed:.2f}s")

        summary_txt = dest_dir / "benchmark_summary.txt"
        if summary_txt.exists():
            print("\n" + summary_txt.read_text(encoding="utf-8"))
        return 0
    except subprocess.CalledProcessError as exc:
        print(f"Benchmark failed (exit code {exc.returncode}).", file=sys.stderr)
        return exc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
