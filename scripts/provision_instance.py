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
from typing import Any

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
    load_state,
    record_instance,
    remove_instances_from_state,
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
        "--machine-id",
        type=int,
        default=None,
        help="Rent a specific Vast.ai machine ID (e.g. --machine-id 157209 from the Vast web UI), bypassing restrictive search filters.",
    )
    parser.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="Skip interactive prompt and automatically select the cheapest matching offer.",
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
    parser.add_argument(
        "--force-new",
        action="store_true",
        help="Destroy any existing running instance for this env and provision a brand-new one (default: reuse existing instance & resume missing downloads).",
    )
    return parser.parse_args()


def find_existing_env_instance(
    client: VastClient,
    state_path: Path,
    env_name: str,
    expected_label: str = "",
) -> dict[str, Any] | None:
    """Return an active (running/loading/created) Vast.ai instance for this env, if one exists.

    Enforces the single-instance-at-a-time guard so re-running provision never rents a duplicate GPU.
    """
    tracked = load_state(state_path)
    tracked_env_ids = {int(item["id"]) for item in tracked if item.get("env") == env_name and item.get("id")}
    try:
        live_list = client.list_instances()
    except Exception:
        live_list = []

    dead_states = {"destroyed", "exited", "stopped", "offline"}
    for inst in live_list:
        iid = int(inst.get("id") or 0)
        if not iid:
            continue
        cur = str(inst.get("actual_status") or inst.get("cur_state") or "").lower()
        if cur in dead_states:
            continue
        lbl = str(inst.get("label") or "").strip()
        if iid in tracked_env_ids or (expected_label and lbl == expected_label):
            return inst
    return None

def resolve_offer_by_machine_id(client: VastClient, base_cfg: dict, machine_id: int) -> dict:
    # Bypass restrictive search filters (countries, min_cpu_ram_gb, max_dph, etc.) when user explicitly picks a machine_id
    cfg = {
        "machine_id": machine_id,
        "offer_type": base_cfg.get("offer_type", "on-demand"),
        "num_gpus": base_cfg.get("num_gpus", 1),
        "verified_only": False,
        "limit": 20,
    }
    offers = client.search_offers(cfg)
    exact = [o for o in offers if int(o.get("machine_id", -1)) == machine_id]
    if not exact:
        # Retry without num_gpus filter in case the machine only lists a different GPU count ask
        cfg.pop("num_gpus", None)
        offers = client.search_offers(cfg)
        exact = [o for o in offers if int(o.get("machine_id", -1)) == machine_id]
    if not exact:
        raise RuntimeError(f"No active rentable offer found for machine_id={machine_id}")
    # If a machine exposes multiple ask rows, pick the lowest total hourly rate
    return min(exact, key=lambda o: float(o.get("dph_total", float("inf"))))


def check_offer_requirements(offer: dict[str, Any], search_cfg: dict[str, Any]) -> list[str]:
    """Validate an offer against every requirement configured in [env.<env>.search].

    Returns a list of human-readable failure descriptions (empty list == all checks passed).
    """
    failures: list[str] = []

    req_gpu = (search_cfg.get("gpu_name") or "").strip()
    if req_gpu and str(offer.get("gpu_name") or "").strip() != req_gpu:
        failures.append(f"gpu_name: has '{offer.get('gpu_name')}', required '{req_gpu}'")

    req_num_gpus = search_cfg.get("num_gpus")
    if req_num_gpus and int(offer.get("num_gpus") or 0) != int(req_num_gpus):
        failures.append(f"num_gpus: has {offer.get('num_gpus')}, required {int(req_num_gpus)}")

    min_gpu_ram = search_cfg.get("min_gpu_ram_gb")
    if min_gpu_ram:
        actual_gpu_gb = float(offer.get("gpu_ram") or 0.0) / 1000.0
        if actual_gpu_gb < float(min_gpu_ram):
            failures.append(f"min_gpu_ram_gb: has {actual_gpu_gb:.1f} GB, required >= {float(min_gpu_ram):.1f} GB")

    min_cpu_ram = search_cfg.get("min_cpu_ram_gb")
    if min_cpu_ram:
        actual_cpu_gb = float(offer.get("cpu_ram") or 0.0) / 1000.0
        if actual_cpu_gb < float(min_cpu_ram):
            failures.append(f"min_cpu_ram_gb: has {actual_cpu_gb:.1f} GB, required >= {float(min_cpu_ram):.1f} GB")

    max_dph = search_cfg.get("max_dph")
    if max_dph is not None and float(max_dph) > 0:
        actual_dph = float(offer.get("dph_total") or 0.0)
        if actual_dph > float(max_dph):
            failures.append(f"max_dph: ${actual_dph:.3f}/hr exceeds limit <= ${float(max_dph):.3f}/hr")

    min_disk = search_cfg.get("min_disk_gb")
    if min_disk:
        actual_disk = float(offer.get("disk_space") or 0.0)
        if actual_disk < float(min_disk):
            failures.append(f"min_disk_gb: has {actual_disk:.1f} GB, required >= {float(min_disk):.1f} GB")

    min_rel = search_cfg.get("min_reliability")
    if min_rel:
        actual_rel = float(offer.get("reliability2") or 0.0)
        if actual_rel < float(min_rel):
            failures.append(f"min_reliability: has {actual_rel:.3f}, required >= {float(min_rel):.3f}")

    min_down = search_cfg.get("min_inet_down_mbps")
    if min_down:
        actual_down = float(offer.get("inet_down") or 0.0)
        if actual_down < float(min_down):
            failures.append(f"min_inet_down_mbps: has {actual_down:.0f} Mbps, required >= {float(min_down):.0f} Mbps")

    min_up = search_cfg.get("min_inet_up_mbps")
    if min_up:
        actual_up = float(offer.get("inet_up") or 0.0)
        if actual_up < float(min_up):
            failures.append(f"min_inet_up_mbps: has {actual_up:.0f} Mbps, required >= {float(min_up):.0f} Mbps")

    min_cuda = search_cfg.get("min_cuda_version")
    if min_cuda and float(min_cuda) > 0:
        actual_cuda = float(offer.get("cuda_max_good") or 0.0)
        if actual_cuda < float(min_cuda):
            failures.append(f"min_cuda_version: has CUDA {actual_cuda:.1f}, required >= {float(min_cuda):.1f}")

    min_ports = search_cfg.get("min_direct_ports")
    if min_ports and int(min_ports) > 0:
        actual_ports = int(offer.get("direct_port_count") or 0)
        if actual_ports < int(min_ports):
            failures.append(f"min_direct_ports: has {actual_ports} open ports, required >= {int(min_ports)}")

    if search_cfg.get("verified_only", True) and not bool(offer.get("verified", False)):
        failures.append("verified_only: host is NOT verified")

    if search_cfg.get("static_ip_only", False) and not bool(offer.get("static_ip", False)):
        failures.append("static_ip_only: host does NOT have a static IP")

    if search_cfg.get("datacenter_only", False) and not bool(offer.get("datacenter", False)):
        failures.append("datacenter_only: host is NOT a datacenter")

    geo_parts = [p.strip().upper() for p in str(offer.get("geolocation") or "").split(",") if p.strip()]
    countries = search_cfg.get("countries")
    if isinstance(countries, list) and countries:
        allowed = {str(c).strip().upper() for c in countries if str(c).strip()}
        if not any(gp in allowed for gp in geo_parts):
            failures.append(f"countries: location '{offer.get('geolocation')}' not in allowed {sorted(allowed)}")

    exclude_countries = search_cfg.get("exclude_countries")
    if isinstance(exclude_countries, list) and exclude_countries:
        blocked = {str(c).strip().upper() for c in exclude_countries if str(c).strip()}
        if any(gp in blocked for gp in geo_parts):
            failures.append(f"exclude_countries: location '{offer.get('geolocation')}' is in excluded {sorted(blocked)}")

    return failures


def _select_and_validate_machine(
    client: VastClient,
    search_cfg: dict[str, Any],
    machine_id: int,
    offers: list[dict[str, Any]] | None,
    *,
    auto_yes: bool = False,
) -> tuple[dict[str, Any] | None, int | None]:
    """Resolve a user-supplied machine_id, validate against search_cfg, and prompt if any check fails.

    Returns (selected_offer, offer_id) or (None, None) if cancelled.
    """
    cached_offers = offers
    current_mid = machine_id

    while True:
        print(f"\nLooking up explicit machine_id={current_mid}...")
        try:
            cand = resolve_offer_by_machine_id(client, search_cfg, current_mid)
        except VastAPIError as exc:
            print(f"Warning: {exc}", file=sys.stderr)
            if auto_yes or not sys.stdin.isatty():
                raise
            choice = input("Enter another Machine ID, [c] to select cheapest auto-searched offer, or [q] to cancel: ").strip().lower()
            if choice in ("q", "quit", ""):
                return None, None
            if choice == "c":
                if cached_offers is None:
                    print("Searching Vast.ai offers...")
                    cached_offers = client.search_offers(search_cfg)
                    if cached_offers:
                        print_offers(cached_offers)
                if not cached_offers:
                    print("No auto-searched offers available.", file=sys.stderr)
                    return None, None
                top = cached_offers[0]
                return top, int(top["id"])
            cleaned = choice.lstrip("m:").strip()
            if cleaned.isdigit():
                current_mid = int(cleaned)
                continue
            print(f"Invalid input '{choice}'.")
            continue

        cand_id = int(cand["id"])
        print_offers([cand])
        failures = check_offer_requirements(cand, search_cfg)
        if not failures:
            print(
                f"\n[OK] Machine m:{current_mid} (offer {cand_id}) satisfies ALL search requirements "
                f"({cand.get('num_gpus')}x {cand.get('gpu_name')}, ${cand.get('dph_total', 0.0):.3f}/hr, "
                f"ports={cand.get('direct_port_count')}, loc={cand.get('geolocation')})."
            )
            return cand, cand_id

        print(f"\n[WARNING] Machine m:{current_mid} (offer {cand_id}) FAILS {len(failures)} search requirement(s):")
        for fail in failures:
            print(f"  - {fail}")

        if auto_yes or not sys.stdin.isatty():
            print("Non-interactive mode (--yes): proceeding with explicit machine_id despite warnings.")
            return cand, cand_id

        if cached_offers is None:
            print("\nFetching auto-searched offers for comparison...")
            cached_offers = client.search_offers(search_cfg)
            if cached_offers:
                print_offers(cached_offers)

        print("\nHow would you like to proceed?")
        print(f"  [p] Proceed anyway with machine m:{current_mid} (offer {cand_id}, ${cand.get('dph_total', 0.0):.3f}/hr)")
        print("  [m] Enter a different Machine ID")
        if cached_offers:
            top = cached_offers[0]
            print(
                f"  [c] Select cheapest auto-searched offer {top.get('id')} "
                f"(m:{top.get('machine_id')}, ${top.get('dph_total', 0.0):.3f}/hr, {top.get('geolocation')})"
            )
        print("  [q] Cancel")

        default_opt = "c" if cached_offers else "q"
        ans = input(f"Your choice [{default_opt}]: ").strip().lower() or default_opt
        if ans == "p":
            return cand, cand_id
        if ans == "c" and cached_offers:
            top = cached_offers[0]
            print(
                f"\nSelecting cheapest auto-searched offer {top.get('id')} "
                f"(m:{top.get('machine_id')}, ${top.get('dph_total', 0.0):.3f}/hr)."
            )
            return top, int(top["id"])
        if ans == "m":
            new_in = input("Enter new Vast Machine ID (e.g. 157209): ").strip().lower().lstrip("m:").strip()
            if not new_in.isdigit():
                print(f"Invalid Machine ID '{new_in}'.")
                continue
            current_mid = int(new_in)
            continue
        if ans.lstrip("m:").strip().isdigit():
            current_mid = int(ans.lstrip("m:").strip())
            continue
        return None, None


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
        state_path = get_state_path(config, args.config)
        alias = (ssh_cfg.get("alias") or f"vast-video-{env_name}").strip()
        priv_key_path = Path(ssh_cfg.get("private_key_path") or "~/.ssh/id_ed25519").expanduser()

        # Single-Instance Idempotency Guard: reuse existing running instance & resume any missing downloads
        if not args.dry_run:
            existing_inst = find_existing_env_instance(
                client, state_path, env_name, expected_label=str(instance_cfg.get("label") or "")
            )
            if existing_inst is not None:
                ex_id = int(existing_inst["id"])
                ex_gpu = existing_inst.get("gpu_name") or "GPU"
                ex_dph = float(existing_inst.get("dph_total") or 0.0)
                ex_status = existing_inst.get("actual_status") or existing_inst.get("cur_state") or "running"
                print("\n==================================================================")
                print(f"Active '{env_name}' instance ALREADY EXISTS (Single-Instance Guard):")
                print(f"  Instance ID: {ex_id}  |  GPU: {ex_gpu}  |  Rate: ${ex_dph:.3f}/hr")
                print(f"  Status:      {ex_status}  |  SSH Alias: ssh {alias}")
                print("==================================================================")

                action = "d" if args.force_new else "r"
                if not args.force_new and not args.yes and sys.stdin.isatty():
                    print("\nOnly 1 instance should run at a time. Choose an action:")
                    print("  [r] Reuse existing instance & re-run idempotent model downloads + API deploy (Recommended)")
                    print("  [d] Destroy existing instance & provision a brand-new one")
                    print("  [q] Cancel")
                    action = input("Your choice [r]: ").strip().lower() or "r"

                if action == "q":
                    print("Cancelled — existing instance left untouched.")
                    return 0
                if action == "d":
                    print(f"Destroying existing instance {ex_id} before provisioning a new one...")
                    client.destroy_instance(ex_id)
                    remove_instances_from_state(state_path, {ex_id})
                else:
                    # Reuse existing instance idempotently!
                    timeout = int(instance_cfg.get("ready_timeout_seconds", 300))
                    interval = int(instance_cfg.get("poll_interval_seconds", 5))
                    inst = client.wait_for_instance_ready(ex_id, timeout_seconds=timeout, poll_interval_seconds=interval)
                    ssh_host = inst.get("ssh_host")
                    ssh_port = int(inst.get("ssh_port"))
                    ssh_config_file = update_ssh_config(alias, ssh_host, ssh_port, priv_key_path)
                    record_instance(
                        state_path,
                        {
                            "id": ex_id,
                            "env": env_name,
                            "offer_id": inst.get("ask_id"),
                            "label": instance_cfg.get("label", ""),
                            "image": inst.get("image_uuid") or custom_image,
                            "gpu_name": ex_gpu,
                            "dph_total": ex_dph,
                            "ssh_alias": alias,
                            "ssh_host": ssh_host,
                            "ssh_port": ssh_port,
                            "created_at": datetime.now(timezone.utc).isoformat(),
                            "ready_at": datetime.now(timezone.utc).isoformat(),
                        },
                    )
                    print(f"\nReusing existing instance {ex_id} (SSH config updated: {ssh_config_file})")
                    wait_for_tcp_port(ssh_host, ssh_port, 120)
                    if env_name == "prod":
                        local_setup = Path(__file__).resolve().parent / "remote_setup_prod.sh"
                        if local_setup.exists():
                            subprocess.run(["scp", str(local_setup), f"{alias}:/workspace/remote_setup_prod.sh"], check=False)
                        print("Re-running idempotent model downloads (skipping completed weights, resuming any missing)...")
                        hf_token = (config["account"].get("hf_token") or os.environ.get("HF_TOKEN") or "").strip()
                        hf_prefix = f"HF_TOKEN={shlex.quote(hf_token)} " if hf_token else ""
                        subprocess.run(
                            ["ssh", "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=10", alias, f"sed -i 's/\\r$//' /workspace/remote_setup_prod.sh && {hf_prefix}bash /workspace/remote_setup_prod.sh"],
                            check=True,
                        )
                    deploy_script = Path(__file__).resolve().parent / "deploy_api.py"
                    if deploy_script.exists():
                        print(f"\nEnsuring Vast.ai Cinema API is deployed & running on instance {ex_id}...")
                        subprocess.run([sys.executable, str(deploy_script), "--env", env_name], check=False)
                    print(f"\n[OK] Existing instance {ex_id} is synced, downloads complete, and ready!")
                    return 0

        selected_offer: dict | None = None
        explicit_machine_id = args.machine_id if args.machine_id is not None else int(search_cfg.get("machine_id") or 0)
        if args.offer_id is not None:
            offer_id = args.offer_id
            print(f"Using explicitly specified offer ID: {offer_id}")
        elif explicit_machine_id > 0:
            selected_offer, offer_id_opt = _select_and_validate_machine(
                client,
                search_cfg,
                explicit_machine_id,
                offers=None,
                auto_yes=bool(args.yes or args.dry_run),
            )
            if offer_id_opt is None:
                print("Cancelled — no offer selected.", file=sys.stderr)
                return 1
            offer_id = offer_id_opt
            if args.dry_run:
                print("\nDry run enabled — no instance was created.")
                return 0
        else:
            print("Searching Vast.ai offers...")
            offers = client.search_offers(search_cfg)
            if offers:
                print_offers(offers)
            else:
                print("No matching offers found from auto-search filters.", file=sys.stderr)
            if args.dry_run:
                print("\nDry run enabled — no instance was created.")
                return 0 if offers else 1

            chosen_machine_id: int | None = None
            if not args.yes and sys.stdin.isatty():
                if offers:
                    top = offers[0]
                    prompt_msg = (
                        f"\nPress Enter to select cheapest offer {top.get('id')} "
                        f"(m:{top.get('machine_id')}, ${top.get('dph_total', 0.0):.3f}/hr, {top.get('geolocation')}), "
                        "or enter a Vast Machine ID (e.g. 157209): "
                    )
                else:
                    prompt_msg = "\nEnter a Vast Machine ID (e.g. 157209) to rent directly, or press Enter to cancel: "
                try:
                    user_in = input(prompt_msg).strip()
                except EOFError:
                    user_in = ""
                if user_in:
                    cleaned_id = user_in.lower().lstrip("m:").strip()
                    if not cleaned_id.isdigit():
                        print(f"Invalid Machine ID '{user_in}'. Expected a numeric Vast Machine ID (e.g. 157209).", file=sys.stderr)
                        return 1
                    chosen_machine_id = int(cleaned_id)

            if chosen_machine_id is not None:
                selected_offer, offer_id_opt = _select_and_validate_machine(
                    client,
                    search_cfg,
                    chosen_machine_id,
                    offers=offers,
                    auto_yes=bool(args.yes),
                )
                if offer_id_opt is None:
                    print("Cancelled — no offer selected.", file=sys.stderr)
                    return 1
                offer_id = offer_id_opt
            else:
                if not offers:
                    print("Cancelled — no offer selected.", file=sys.stderr)
                    return 1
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
                ["ssh", "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=10", alias, f"{hf_prefix}bash /workspace/remote_setup_prod.sh"],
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
