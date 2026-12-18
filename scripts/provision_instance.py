#!/usr/bin/env python3
"""Provision a ready-to-use Vast.ai dev or prod instance from your custom pre-built Docker image.

Unlike create_instance.py (which uses the bare-bones PyTorch base image), this script:
  1. Uses your pre-baked Docker image from [docker] in config.toml.
  2. Provisions the Vast.ai instance and attaches your SSH key.
  3. Automatically configures `~/.ssh/config` (`ssh vast-video-dev` / `ssh vast-video-prod`).
  4. Optionally downloads prod LTX-2.5 model weights (`--download-models`).
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from create_instance import print_offers
from setup_instance import update_ssh_config, wait_for_tcp_port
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
    resolve_docker_image,
    resolve_env_config,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Provision a Vast.ai dev/prod instance using your custom pre-built Docker image."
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
        help=f"Environment profile from config (dev or prod; default: {DEFAULT_ENV}).",
    )
    parser.add_argument(
        "--image",
        help="Override the custom Docker image resolved from [docker] in config.toml.",
    )
    parser.add_argument(
        "--tag",
        help="Optional tag override for the custom Docker image (e.g. v1, latest).",
    )
    parser.add_argument(
        "--offer-id",
        type=int,
        help="Skip offer search and rent this specific Vast.ai offer ID directly.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show resolved custom image and matching offers without creating an instance.",
    )
    parser.add_argument(
        "--no-wait",
        action="store_true",
        help="Return immediately after creation without waiting for SSH.",
    )
    parser.add_argument(
        "--download-models",
        action="store_true",
        help="After provisioning prod, automatically run /workspace/remote_setup_prod.sh to download LTX-2.5 weights & LoRAs.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    try:
        config = load_config(args.config)
        env_name, search_cfg, instance_cfg, ssh_cfg = resolve_env_config(config, args.env)
        custom_image = args.image or resolve_docker_image(config, env_name, tag_override=args.tag)
    except VastConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    instance_cfg = dict(instance_cfg)
    instance_cfg["image"] = custom_image
    print(f"Using environment: {env_name}")
    print(f"Using custom image: {custom_image}")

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
                    "No matching offers found. Try relaxing filters in your config.",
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

        print(f"Provisioning instance from offer {offer_id} with custom image {custom_image}...")
        resp = client.create_instance(offer_id, instance_cfg)
        instance_id = resp.get("new_contract")
        if instance_id is None:
            print(f"Unexpected API response (missing 'new_contract'): {resp}", file=sys.stderr)
            return 1
        instance_id = int(instance_id)
        print(f"Created Vast.ai instance ID: {instance_id}")

        # Attach SSH public key
        ssh_key_path = (config["account"].get("ssh_public_key_path") or "~/.ssh/id_ed25519.pub").strip()
        key_file = Path(ssh_key_path).expanduser()
        if key_file.exists():
            pub_key = key_file.read_text(encoding="utf-8").strip()
            if pub_key:
                client.attach_ssh_key(instance_id, pub_key)
                print(f"Attached SSH public key from {key_file}")

        state_path = get_state_path(config, args.config)
        alias = (ssh_cfg.get("alias") or f"vast-video-{env_name}").strip()
        priv_key_path = Path(ssh_cfg.get("private_key_path") or "~/.ssh/id_ed25519").expanduser()

        state_entry = {
            "id": instance_id,
            "env": env_name,
            "offer_id": offer_id,
            "label": instance_cfg.get("label", ""),
            "image": custom_image,
            "gpu_name": selected_offer.get("gpu_name") if selected_offer else None,
            "dph_total": selected_offer.get("dph_total") if selected_offer else None,
            "ssh_alias": alias,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "ready_at": None,
            "provision_duration_sec": None,
        }
        record_instance(state_path, state_entry)
        prov_start = datetime.now(timezone.utc)

        should_wait = bool(instance_cfg.get("wait_for_ready", True)) and not args.no_wait
        if not should_wait:
            print("Skipping readiness wait (--no-wait).")
            return 0

        timeout = int(instance_cfg.get("ready_timeout_seconds", 300))
        interval = int(instance_cfg.get("poll_interval_seconds", 5))
        print(f"Waiting up to {timeout}s for instance {instance_id} to start...")
        inst = client.wait_for_instance_ready(
            instance_id,
            timeout_seconds=timeout,
            poll_interval_seconds=interval,
        )

        ssh_host = inst.get("ssh_host")
        ssh_port = int(inst.get("ssh_port"))
        ready_at = datetime.now(timezone.utc)
        prov_sec = round((ready_at - prov_start).total_seconds(), 1)
        state_entry["ssh_host"] = ssh_host
        state_entry["ssh_port"] = ssh_port
        state_entry["ready_at"] = ready_at.isoformat()
        state_entry["provision_duration_sec"] = prov_sec
        record_instance(state_path, state_entry)

        ssh_config_file = update_ssh_config(alias, ssh_host, ssh_port, priv_key_path)
        print(f"\nInstance {instance_id} is RUNNING! (Provisioned in {prov_sec:.1f}s)")
        print(f"Updated SSH config ({ssh_config_file}) with alias: ssh {alias}")
        print(f"Direct SSH: {format_ssh_command(inst)}")

        if args.download_models and env_name == "prod":
            print(f"Waiting for SSH at {ssh_host}:{ssh_port} to download LTX-2.5 weights & LoRAs...")
            wait_for_tcp_port(ssh_host, ssh_port, 180)
            hf_token = (config["account"].get("hf_token") or os.environ.get("HF_TOKEN") or "").strip()
            hf_prefix = f"HF_TOKEN={shlex.quote(hf_token)} " if hf_token else ""
            subprocess.run(
                ["ssh", alias, f"{hf_prefix}bash /workspace/remote_setup_prod.sh"],
                check=True,
            )

        print("\nNext commands:")
        print(f"  Connect via SSH:      ssh {alias}")
        if env_name == "prod":
            if not args.download_models:
                print(f"  Download LTX-2.5:     ssh -t {alias} \"bash /workspace/remote_setup_prod.sh\"")
            print(f"  Run LTX-2.5 test:     ssh -t {alias} \"bash /workspace/run_ltx25.sh\"")
            print(f"  Download result MP4:  download_outputs.bat --env prod")
        else:
            print(f"  Run Wan2.1 test:      ssh -t {alias} \"HF_HOME=/workspace/models python3 /workspace/test_video_gen.py\"")
            print(f"  Download result MP4:  download_outputs.bat --env dev")
        return 0
    except (VastAPIError, TimeoutError, subprocess.CalledProcessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
