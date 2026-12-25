#!/usr/bin/env python3
"""Automatically search for the cheapest matching Vast.ai GPU offer and create an instance."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from vast_client import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_ENV,
    VastAPIError,
    VastClient,
    VastConfigError,
    format_ssh_command,
    get_state_path,
    load_config,
    record_instance,
    resolve_env_config,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Search Vast.ai offers and automatically create a GPU instance."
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
        "--offer-id",
        type=int,
        help="Skip offer search and rent this specific Vast.ai offer ID directly.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Search and display matching offers without creating an instance.",
    )
    parser.add_argument(
        "--no-wait",
        action="store_true",
        help="Return immediately after creation without waiting for 'running' state.",
    )
    parser.add_argument("--gpu", help="Override search.gpu_name from config.")
    parser.add_argument(
        "--machine-id",
        type=int,
        help="Override search.machine_id from config (set 0 to disable machine pinning).",
    )
    parser.add_argument("--num-gpus", type=int, help="Override search.num_gpus from config.")
    parser.add_argument("--max-dph", type=float, help="Override search.max_dph ($/hr) from config.")
    parser.add_argument("--disk", type=float, help="Override instance.disk_gb from config.")
    parser.add_argument("--image", help="Override instance.image from config.")
    parser.add_argument("--label", help="Override instance.label from config.")
    return parser.parse_args()


def print_offers(offers: list[dict]) -> None:
    print(f"\nFound {len(offers)} matching offer(s) (sorted by lowest $/hr):")
    header = (
        f"{'Row':>3}  {'Offer ID':>10}  {'GPU':<14}  {'VRAM':>5}  {'$/hr':>7}  "
        f"{'Rel%':>6}  {'Down(Mb)':>8}  {'~MB/s':>6}  {'~80GB':>6}  {'DL$/TB':>7}  {'80GB$':>6}  {'Location'}"
    )
    print(header)
    print("-" * len(header))
    for row_i, offer in enumerate(offers[:10], start=1):
        vram_gb = (offer.get("gpu_ram") or 0) / 1024.0
        rel_pct = (offer.get("reliability2") or 0) * 100.0
        down_mbps = float(offer.get("inet_down") or 0.0)
        # Convert Mbps -> MB/s (div by 8) with ~65% real-world CDN/R2 factor
        est_mbs = (down_mbps / 8.0) * 0.65
        est_min = (80000.0 / est_mbs / 60.0) if est_mbs > 1.0 else 99.0
        est_dl_str = f"~{est_min:.0f}m" if est_min < 60 else f"~{est_min / 60.0:.1f}h"
        dl_cost_tb = float(offer.get("inet_down_cost") or 0.0) * 1000.0
        dl_cost_80gb = dl_cost_tb * 0.08
        print(
            f"{row_i:>3}  "
            f"{offer.get('id', ''):>10}  "
            f"{str(offer.get('gpu_name', 'unknown'))[:14]:<14}  "
            f"{vram_gb:>5.1f}  "
            f"{offer.get('dph_total', 0.0):>7.3f}  "
            f"{rel_pct:>5.1f}%  "
            f"{down_mbps:>8.0f}  "
            f"{est_mbs:>6.0f}  "
            f"{est_dl_str:>6}  "
            f"${dl_cost_tb:>6.2f}  "
            f"${dl_cost_80gb:>5.2f}  "
            f"{offer.get('geolocation', 'N/A')}"
        )


def main() -> int:
    args = parse_args()

    try:
        config = load_config(args.config)
        env_name, search_cfg, instance_cfg, _ = resolve_env_config(config, args.env)
    except VastConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    print(f"Using environment: {env_name}")

    if args.gpu is not None:
        search_cfg["gpu_name"] = args.gpu
    if args.machine_id is not None:
        search_cfg["machine_id"] = args.machine_id
    if args.num_gpus is not None:
        search_cfg["num_gpus"] = args.num_gpus
    if args.max_dph is not None:
        search_cfg["max_dph"] = args.max_dph
    if args.disk is not None:
        instance_cfg["disk_gb"] = args.disk
        search_cfg["min_disk_gb"] = max(float(search_cfg.get("min_disk_gb", 0)), args.disk)
    if args.image is not None:
        instance_cfg["image"] = args.image
    if args.label is not None:
        instance_cfg["label"] = args.label

    client = VastClient(
        api_key=config["account"]["api_key"],
        base_url=config["account"]["api_base_url"],
    )

    try:
        selected_offer: dict | None = None
        if args.offer_id is not None:
            offer_id = args.offer_id
            print(f"Using explicitly specified offer ID: {offer_id}")
        else:
            print("Searching Vast.ai offers...")
            offers = client.search_offers(search_cfg)
            if not offers:
                print(
                    "No matching offers found. Try relaxing filters in your config "
                    "(e.g., max_dph, gpu_name, min_reliability).",
                    file=sys.stderr,
                )
                return 1
            print_offers(offers)
            if args.dry_run:
                print("\nDry run enabled — no instance was created.")
                return 0
            selected_offer = offers[0]
            offer_id = int(selected_offer["id"])
            print(
                f"\nSelecting cheapest offer {offer_id}: "
                f"{selected_offer.get('num_gpus')}x {selected_offer.get('gpu_name')} "
                f"at ${selected_offer.get('dph_total', 0.0):.3f}/hr"
            )

        if args.dry_run:
            print("Dry run enabled — no instance was created.")
            return 0

        print(f"Creating instance from offer {offer_id} (image={instance_cfg.get('image')})...")
        resp = client.create_instance(offer_id, instance_cfg)
        instance_id = resp.get("new_contract")
        if instance_id is None:
            print(f"Unexpected API response (missing 'new_contract'): {resp}", file=sys.stderr)
            return 1
        instance_id = int(instance_id)
        print(f"Created Vast.ai instance ID: {instance_id}")

        # Optionally attach an SSH public key if configured
        ssh_key_path = (config["account"].get("ssh_public_key_path") or "").strip()
        if ssh_key_path:
            key_file = Path(ssh_key_path).expanduser()
            if key_file.exists():
                pub_key = key_file.read_text(encoding="utf-8").strip()
                if pub_key:
                    client.attach_ssh_key(instance_id, pub_key)
                    print(f"Attached SSH public key from {key_file}")
            else:
                print(f"Warning: ssh_public_key_path not found: {key_file}", file=sys.stderr)

        state_path = get_state_path(config, args.config)
        state_entry = {
            "id": instance_id,
            "env": env_name,
            "offer_id": offer_id,
            "label": instance_cfg.get("label", ""),
            "image": instance_cfg.get("image", ""),
            "gpu_name": selected_offer.get("gpu_name") if selected_offer else None,
            "dph_total": selected_offer.get("dph_total") if selected_offer else None,
            "inet_down_cost": float(selected_offer.get("inet_down_cost") or 0.0) if selected_offer else 0.0,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        record_instance(state_path, state_entry)
        print(f"Saved instance ID to {state_path}")

        should_wait = bool(instance_cfg.get("wait_for_ready", True)) and not args.no_wait
        if should_wait:
            timeout = int(instance_cfg.get("ready_timeout_seconds", 300))
            interval = int(instance_cfg.get("poll_interval_seconds", 5))
            print(f"Waiting up to {timeout}s for instance {instance_id} to start...")
            inst = client.wait_for_instance_ready(
                instance_id,
                timeout_seconds=timeout,
                poll_interval_seconds=interval,
            )
            ssh_cmd = format_ssh_command(inst)
            state_entry["ssh_host"] = inst.get("ssh_host")
            state_entry["ssh_port"] = inst.get("ssh_port")
            record_instance(state_path, state_entry)

            print(f"\nInstance {instance_id} is RUNNING!")
            if ssh_cmd:
                print(f"SSH command: {ssh_cmd}")
        else:
            print("Skipping readiness wait (--no-wait or wait_for_ready=false).")

        return 0
    except (VastAPIError, TimeoutError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
