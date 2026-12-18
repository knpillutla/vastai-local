#!/usr/bin/env python3
"""List active Vast.ai instances on your account."""

from __future__ import annotations

import argparse
import sys

from vast_client import (
    DEFAULT_CONFIG_PATH,
    VastAPIError,
    VastClient,
    VastConfigError,
    format_ssh_command,
    load_config,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="List active Vast.ai instances.")
    parser.add_argument(
        "-c",
        "--config",
        default=DEFAULT_CONFIG_PATH,
        help=f"Path to TOML config file (default: {DEFAULT_CONFIG_PATH})",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    try:
        config = load_config(args.config)
    except VastConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    client = VastClient(
        api_key=config["account"]["api_key"],
        base_url=config["account"]["api_base_url"],
    )

    try:
        instances = client.list_instances()
    except VastAPIError as exc:
        print(f"Error listing instances: {exc}", file=sys.stderr)
        return 1

    if not instances:
        print("No active instances on this Vast.ai account.")
        return 0

    header = f"{'ID':>10}  {'Status':<10}  {'GPU':<18}  {'#':>2}  {'$/hr':>7}  {'Label':<20}  {'SSH'}"
    print(header)
    print("-" * len(header))
    for inst in instances:
        status = inst.get("actual_status") or inst.get("cur_state") or "unknown"
        ssh_cmd = format_ssh_command(inst) or "-"
        print(
            f"{inst.get('id', ''):>10}  "
            f"{str(status)[:10]:<10}  "
            f"{str(inst.get('gpu_name', 'unknown'))[:18]:<18}  "
            f"{inst.get('num_gpus', 0):>2}  "
            f"{inst.get('dph_total', 0.0):>7.3f}  "
            f"{str(inst.get('label') or '-')[:20]:<20}  "
            f"{ssh_cmd}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
