#!/usr/bin/env python3
"""Automatically destroy Vast.ai instance(s) using config and local state."""

from __future__ import annotations

import argparse
import sys

from vast_client import (
    DEFAULT_CONFIG_PATH,
    VastAPIError,
    VastClient,
    VastConfigError,
    get_state_path,
    load_config,
    load_state,
    remove_instances_from_state,
    resolve_env_config,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Destroy Vast.ai instance(s). Defaults to the most recently created instance in local state."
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
        help="Target tracked instance(s) belonging to this environment (e.g. dev, prod).",
    )
    parser.add_argument(
        "--id",
        dest="instance_ids",
        type=int,
        action="append",
        help="Specific instance ID to destroy (may be passed multiple times).",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Destroy all instances tracked in the local state file.",
    )
    parser.add_argument(
        "--all-account",
        action="store_true",
        help="Destroy ALL active instances on the Vast.ai account (use with caution).",
    )
    parser.add_argument(
        "--label",
        help="Destroy all active account instances matching this label.",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Skip interactive confirmation prompt (for unattended automation).",
    )
    return parser.parse_args()


def resolve_targets(args: argparse.Namespace, client: VastClient, state_path) -> list[int]:
    if args.instance_ids:
        return list(dict.fromkeys(args.instance_ids))

    if args.all_account:
        return [int(inst["id"]) for inst in client.list_instances() if inst.get("id") is not None]

    if args.label:
        return [
            int(inst["id"])
            for inst in client.list_instances()
            if inst.get("id") is not None and inst.get("label") == args.label
        ]

    tracked = load_state(state_path)
    if args.env:
        tracked = [item for item in tracked if item.get("env") == args.env]
    if not tracked:
        return []

    if args.all:
        return [int(item["id"]) for item in tracked if item.get("id") is not None]

    # Default: most recently created tracked instance
    latest = tracked[-1]
    return [int(latest["id"])] if latest.get("id") is not None else []


def main() -> int:
    args = parse_args()

    try:
        config = load_config(args.config)
        if args.env:
            resolve_env_config(config, args.env)
    except VastConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    client = VastClient(
        api_key=config["account"]["api_key"],
        base_url=config["account"]["api_base_url"],
    )
    state_path = get_state_path(config, args.config)

    try:
        target_ids = resolve_targets(args, client, state_path)
    except VastAPIError as exc:
        print(f"Error fetching instances: {exc}", file=sys.stderr)
        return 1

    if not target_ids:
        print("No target instances found to destroy.")
        return 0

    print(f"Instance(s) scheduled for destruction: {', '.join(str(i) for i in target_ids)}")
    if not args.yes:
        reply = input("Permanently destroy these instance(s)? All data will be lost [y/N]: ").strip().lower()
        if reply not in {"y", "yes"}:
            print("Aborted.")
            return 0

    destroyed: set[int] = set()
    had_errors = False
    for inst_id in target_ids:
        try:
            client.destroy_instance(inst_id)
            print(f"Destroyed instance {inst_id}.")
            destroyed.add(inst_id)
        except VastAPIError as exc:
            if exc.status_code == 404:
                print(f"Instance {inst_id} was already destroyed (HTTP 404); removing from local state.")
                destroyed.add(inst_id)
            else:
                print(f"Failed to destroy instance {inst_id}: {exc}", file=sys.stderr)
                had_errors = True

    if destroyed:
        remove_instances_from_state(state_path, destroyed)
        print(f"Updated local state file: {state_path}")

    return 1 if had_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
