#!/usr/bin/env python3
"""Provision a ready-to-use Vast.ai dev or prod instance from your custom pre-built Docker image.

Unlike create_instance.py (which uses the bare-bones PyTorch base image), this script:
1. Uses your pre-baked Docker image from [docker] in config.toml.
2. Provisions 4 Vast.ai worker instances by default (override with --workers 1..4)
   and attaches your SSH key.
3. Automatically configures ~/.ssh/config (`ssh vast-video-dev` / `ssh vast-video-prod` / `-w0`..`-w3`).
4. Optionally downloads prod LTX-2.5 model weights (`--download-models`) with SSH reconnect/resume.
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import time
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

DEAD_STATES = {"destroyed", "exited", "stopped", "offline", "error"}
SCRIPT_DIR = Path(__file__).resolve().parent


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
        "--exclude-offers",
        default="",
        help="Comma-separated offer IDs already rented by earlier slots in this batch.",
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
        "--wait",
        action="store_true",
        help="Force synchronous wait + remote download even in multi-worker mode.",
    )
    parser.add_argument(
        "--download-models",
        action="store_true",
        help="After provisioning prod, automatically run /workspace/remote_setup_prod.sh to download LTX-2.5 weights & LoRAs.",
    )
    parser.add_argument(
        "--force-new",
        action="store_true",
        help="Destroy any existing running instance for this env/slot and provision a brand-new one.",
    )
    parser.add_argument(
        "--gpu",
        default=None,
        help="Override GPU model(s) from config.toml — single model or comma-separated list to pick cheapest (e.g. 'RTX 5090').",
    )
    parser.add_argument(
        "--topology",
        choices=["split", "single"],
        default=None,
        help="GPU topology for prod provisioning: 'split' or 'single'.",
    )
    parser.add_argument(
        "--single",
        action="store_true",
        help="Shortcut for --topology single (provision a single combined box for both images and video).",
    )
    parser.add_argument(
        "--video-only",
        action="store_true",
        help="Provision/reuse ONLY the Video Box (skips image box and sets SKIP_IMAGE_MODELS=1).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="Number of parallel worker instances to provision for batch runs (1 to 4; default: 4).",
    )
    parser.add_argument(
        "--worker-slot",
        type=int,
        default=None,
        help="Internal/explicit worker slot index (0..N-1) for namespacing label, SSH alias, and singleton guard.",
    )
    parser.add_argument(
        "--no-singleton",
        action="store_true",
        help="Bypass the single-instance-per-env guard so multiple independent instances can run together.",
    )
    parser.add_argument(
        "--spot",
        action="store_true",
        default=False,
        help="Search & rent cheaper Interruptible (Spot/Bid) GPU offers instead of On-Demand.",
    )
    parser.add_argument(
        "--on-demand",
        action="store_false",
        dest="spot",
        help="Rent a dedicated On-Demand GPU offer (DEFAULT).",
    )
    parser.add_argument(
        "--bid-cushion",
        type=float,
        default=0.02,
        help="Extra $/hr added above minimum Spot bid for eviction resistance when using --spot (default: 0.02).",
    )
    return parser.parse_args()


def _parse_excluded_offers(raw: str) -> set[int]:
    out: set[int] = set()
    for part in (raw or "").split(","):
        s = part.strip()
        if s.isdigit():
            out.add(int(s))
    return out


def _run_ssh_setup_with_retry(alias: str, remote_cmd: str, max_attempts: int = 3) -> None:
    """Run remote setup script over SSH with automatic reconnect/resume if Vast.ai's SSH proxy drops."""
    cmd = ["ssh", "-o", "ServerAliveInterval=20", "-o", "ServerAliveCountMax=15", alias, remote_cmd]
    for attempt in range(1, max_attempts + 1):
        res = subprocess.run(cmd, check=False)
        if res.returncode == 0:
            return
        if attempt < max_attempts and res.returncode in (255, 4294967295, -1):
            print(
                f"\n[SSH dropped by Vast proxy (code {res.returncode})] Reconnecting in 5s to resume downloads "
                f"(attempt {attempt + 1}/{max_attempts})...",
                flush=True,
            )
            time.sleep(5)
            continue
        raise subprocess.CalledProcessError(res.returncode, cmd)


def _safe_ssh_endpoint(inst: dict[str, Any], instance_id: int) -> tuple[str, int]:
    host = inst.get("ssh_host")
    raw_port = inst.get("ssh_port")
    if not host or raw_port is None:
        raise RuntimeError(f"Instance {instance_id} is running but missing ssh_host/ssh_port: {inst}")
    try:
        port = int(raw_port)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Instance {instance_id} has invalid ssh_port={raw_port!r}") from exc
    return str(host), port


def _log_already_ready(instance_id: int) -> bool:
    log_path = SCRIPT_DIR.parent / "logs" / f"setup-worker-{instance_id}.log"
    if not log_path.exists():
        return False
    tail = "\n".join(log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-30:]).lower()
    return "ready" in tail and "error:" not in tail and "unrecognized arguments" not in tail


def spawn_background_setup(
    *,
    config_path: str,
    env_name: str,
    instance_id: int,
    ssh_alias: str,
    download_models: bool,
    skip_image_models: bool,
    timeout_s: int,
    poll_s: int,
) -> Path:
    logs_dir = SCRIPT_DIR.parent / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / f"setup-worker-{instance_id}.log"

    # Rotate/clear stale error logs before relaunching so status checks reflect the new run.
    if log_path.exists():
        prior_tail = "\n".join(log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-20:]).lower()
        if "unrecognized arguments" in prior_tail or "error:" in prior_tail:
            rotated = logs_dir / f"setup-worker-{instance_id}.prev.log"
            try:
                log_path.replace(rotated)
            except OSError:
                pass

    cmd = [
        sys.executable,
        str(SCRIPT_DIR / "setup_worker_bg.py"),
        "--config",
        str(config_path),
        "--env",
        env_name,
        "--instance-id",
        str(instance_id),
        "--ssh-alias",
        ssh_alias,
        "--boot-timeout",
        str(max(60, timeout_s)),
        "--poll-interval",
        str(max(2, poll_s)),
    ]
    if download_models:
        cmd.append("--download-models")
    if skip_image_models:
        cmd.append("--skip-image-models")

    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    log_file = open(log_path, "ab")
    try:
        header = f"\n--- relaunch {datetime.now(timezone.utc).isoformat()} alias={ssh_alias} ---\n".encode("utf-8")
        log_file.write(header)
        log_file.flush()
        subprocess.Popen(
            cmd,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            close_fds=True,
            creationflags=creationflags,
        )
    finally:
        log_file.close()
    print(f"  [bg] spawned setup for {instance_id} -> {log_path}", flush=True)
    return log_path


def _collect_active_worker_slots(
    client: VastClient,
    state_path: Path,
    env_name: str,
    base_label: str,
) -> tuple[dict[int, dict[str, Any]], set[int]]:
    """Return {slot_idx: instance_dict} for live non-dead workers and their offer/ask IDs."""
    tracked = {
        int(item["id"]): item
        for item in load_state(state_path)
        if item.get("env") == env_name and item.get("id") is not None
    }
    try:
        live = client.list_instances()
    except Exception:
        live = []

    by_id: dict[int, dict[str, Any]] = {}
    for inst in live:
        try:
            iid = int(inst.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if not iid:
            continue
        status = str(inst.get("actual_status") or inst.get("cur_state") or "").lower()
        if status in DEAD_STATES:
            continue
        by_id[iid] = {**tracked.get(iid, {}), **inst}

    active_slots: dict[int, dict[str, Any]] = {}
    used_offers: set[int] = set()
    for iid, inst in by_id.items():
        for raw_oid in (inst.get("offer_id"), inst.get("ask_id")):
            if raw_oid is not None:
                try:
                    used_offers.add(int(raw_oid))
                except (TypeError, ValueError):
                    pass

        lbl = str(inst.get("label") or "").strip()
        slot = inst.get("worker_slot")
        if slot is None:
            if lbl == base_label:
                slot = 0
            elif lbl.startswith(f"{base_label}-w") and lbl[len(base_label) + 2 :].isdigit():
                slot = int(lbl[len(base_label) + 2 :])
        if slot is not None:
            active_slots[int(slot)] = inst

    return active_slots, used_offers


def find_existing_env_instance(
    client: VastClient,
    state_path: Path,
    env_name: str,
    expected_label: str = "",
) -> dict[str, Any] | None:
    """Return an active Vast.ai instance matching this env/label, if one exists."""
    tracked = load_state(state_path)
    tracked_env_ids = {
        int(item["id"])
        for item in tracked
        if item.get("env") == env_name and item.get("label") == expected_label and item.get("id")
    }
    try:
        live_list = client.list_instances()
    except Exception:
        live_list = []

    for inst in live_list:
        iid = int(inst.get("id") or 0)
        if not iid:
            continue
        cur = str(inst.get("actual_status") or inst.get("cur_state") or "").lower()
        if cur in DEAD_STATES:
            continue
        lbl = str(inst.get("label") or "").strip()
        if iid in tracked_env_ids or (expected_label and lbl == expected_label):
            return inst
    return None


def resolve_offer_by_machine_id(client: VastClient, base_cfg: dict[str, Any], machine_id: int) -> dict[str, Any]:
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
        cfg.pop("num_gpus", None)
        offers = client.search_offers(cfg)
        exact = [o for o in offers if int(o.get("machine_id", -1)) == machine_id]
    if not exact:
        raise RuntimeError(f"No active rentable offer found for machine_id={machine_id}")
    return min(exact, key=lambda o: float(o.get("dph_total", float("inf"))))


def check_offer_requirements(offer: dict[str, Any], search_cfg: dict[str, Any]) -> list[str]:
    """Validate an offer against every requirement configured in [env.<env>.search]."""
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


def _lookup_existing_created_at(state_path: Path, instance_id: int) -> str | None:
    for item in load_state(state_path):
        if item.get("id") == instance_id and item.get("created_at"):
            return str(item["created_at"])
    return None


def main() -> int:
    args = parse_args()
    excluded_offers = _parse_excluded_offers(args.exclude_offers)

    # Multi-worker fan-out (default 4 instances; pass --workers 1 for a single instance)
    worker_count = max(1, min(4, int(args.workers)))
    if args.worker_slot is None and worker_count > 1:
        try:
            config = load_config(args.config)
            env_name, _, instance_cfg, ssh_cfg = resolve_env_config(config, args.env)
            client = VastClient(
                api_key=config["account"]["api_key"],
                base_url=config["account"]["api_base_url"],
            )
            state_path = get_state_path(config, args.config)
            base_label = str(instance_cfg.get("label") or f"vast-video-{env_name}").strip()
            base_alias = str(ssh_cfg.get("alias") or f"vast-video-{env_name}").strip()
            active_slots, live_offers = _collect_active_worker_slots(client, state_path, env_name, base_label)
            excluded_offers.update(live_offers)
        except Exception:
            env_name = (args.env or DEFAULT_ENV).strip().lower()
            instance_cfg = {}
            base_alias = f"vast-video-{env_name}"
            active_slots = {}

        if not args.dry_run and not args.force_new and len(active_slots) >= worker_count:
            ids = [int(active_slots[s]["id"]) for s in sorted(active_slots)[:worker_count]]
            print(f"Already have {len(active_slots)}/{worker_count} active '{env_name}' workers: {ids}.")
            if args.download_models and not args.wait and env_name in {"prod", "image"}:
                for slot in sorted(active_slots)[:worker_count]:
                    ex_id = int(active_slots[slot]["id"])
                    slot_alias = base_alias if slot == 0 else f"{base_alias}-w{slot}"
                    if not _log_already_ready(ex_id):
                        spawn_background_setup(
                            config_path=args.config,
                            env_name=env_name,
                            instance_id=ex_id,
                            ssh_alias=slot_alias,
                            download_models=True,
                            skip_image_models=(env_name == "prod"),
                            timeout_s=int(instance_cfg.get("ready_timeout_seconds") or 900),
                            poll_s=int(instance_cfg.get("poll_interval_seconds") or 10),
                        )
            return 0

        print(f"Provisioning {worker_count} parallel worker instances (idempotent, rent-first, background setup)...")
        failures = 0
        rented_ids: list[int] = [int(active_slots[s]["id"]) for s in sorted(active_slots)]
        for slot in range(worker_count):
            if not args.dry_run and not args.force_new and slot in active_slots:
                ex = active_slots[slot]
                ex_id = int(ex["id"])
                ex_status = ex.get("actual_status") or ex.get("cur_state") or "active"
                slot_alias = base_alias if slot == 0 else f"{base_alias}-w{slot}"
                print(f"\n--- Worker slot {slot + 1}/{worker_count}: already active (id={ex_id}, {ex_status}) ---")
                if args.download_models and not args.wait and env_name in {"prod", "image"} and not _log_already_ready(ex_id):
                    spawn_background_setup(
                        config_path=args.config,
                        env_name=env_name,
                        instance_id=ex_id,
                        ssh_alias=slot_alias,
                        download_models=True,
                        skip_image_models=(env_name == "prod"),
                        timeout_s=int(instance_cfg.get("ready_timeout_seconds") or 900),
                        poll_s=int(instance_cfg.get("poll_interval_seconds") or 10),
                    )
                continue

            cmd = [
                sys.executable,
                str(Path(__file__).resolve()),
                "--config",
                str(args.config),
                "--worker-slot",
                str(slot),
                "--no-singleton",
                "--video-only",
            ]
            if not args.wait:
                cmd.append("--no-wait")
            if excluded_offers:
                cmd.extend(["--exclude-offers", ",".join(str(x) for x in sorted(excluded_offers))])
            if args.env:
                cmd.extend(["--env", args.env])
            if args.image:
                cmd.extend(["--image", args.image])
            if args.tag:
                cmd.extend(["--tag", args.tag])
            if args.gpu:
                cmd.extend(["--gpu", args.gpu])
            if args.topology:
                cmd.extend(["--topology", args.topology])
            if args.single:
                cmd.append("--single")
            if args.download_models:
                cmd.append("--download-models")
            if args.force_new:
                cmd.append("--force-new")
            if args.dry_run:
                cmd.append("--dry-run")
            if args.yes:
                cmd.append("--yes")
            if args.spot:
                cmd.append("--spot")
            else:
                cmd.append("--on-demand")
            cmd.extend(["--bid-cushion", str(args.bid_cushion)])
            print(f"\n--- Worker slot {slot + 1}/{worker_count} ---")
            rc = subprocess.run(cmd, check=False).returncode
            if rc != 0:
                failures += 1
            try:
                cfg_tmp = load_config(args.config)
                st_tmp = load_state(get_state_path(cfg_tmp, args.config))
                for item in st_tmp:
                    oid = item.get("offer_id")
                    iid = item.get("id")
                    if oid is not None:
                        excluded_offers.add(int(oid))
                    if iid is not None and int(iid) not in rented_ids:
                        rented_ids.append(int(iid))
            except Exception:
                pass
        if not args.dry_run:
            print(f"\nActive/rented worker IDs ({len(rented_ids)}): {rented_ids}")
            if not args.wait and args.download_models:
                print("Background boot + model download logs: logs\\setup-worker-<id>.log")
        return 1 if failures == worker_count else 0

    slot_idx = args.worker_slot if args.worker_slot is not None else 0

    try:
        config = load_config(args.config)
        studio_cfg = config.get("studio") or {}
        eff_topology = "single" if args.single else (args.topology or str(studio_cfg.get("gpu_topology") or "split").strip().lower())
        if eff_topology not in {"split", "single"}:
            eff_topology = "split"

        if (args.env or "").strip().lower() == "prod" and eff_topology == "split" and not args.video_only and "image" in (config.get("env") or {}):
            print("============================================================================")
            print("  SPLIT-GPU TOPOLOGY (Default): Dedicated Image Box + Video Box")
            print("  (Use --single or --video-only to provision only the video box.)")
            print("============================================================================\n")
            img_cmd = [
                sys.executable,
                str(Path(__file__).resolve()),
                "--config",
                str(args.config),
                "--env",
                "image",
                "--topology",
                "single",
                "--worker-slot",
                str(slot_idx),
                "--workers",
                "1",
            ]
            if args.download_models:
                img_cmd.append("--download-models")
            if args.yes:
                img_cmd.append("--yes")
            if args.dry_run:
                img_cmd.append("--dry-run")
            if args.force_new:
                img_cmd.append("--force-new")
            if args.spot:
                img_cmd.append("--spot")
            if args.gpu:
                img_cmd.extend(["--gpu", args.gpu])
            rc_img = subprocess.run(img_cmd, check=False).returncode
            if rc_img != 0:
                print(f"[Warning] Image Box provisioning exited with code {rc_img}; continuing to Video Box (prod)...")

        env_name, search_cfg, instance_cfg, ssh_cfg = resolve_env_config(config, args.env)
        search_cfg = dict(search_cfg)
        if args.gpu and (env_name != "prod" or eff_topology == "single"):
            search_cfg["gpu_name"] = args.gpu
        custom_image = args.image or resolve_docker_image(config, env_name, tag_override=args.tag)
    except VastConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    base_label = str(instance_cfg.get("label") or f"vast-video-{env_name}").strip()
    slot_label = base_label if slot_idx == 0 else f"{base_label}-w{slot_idx}"
    base_alias = (ssh_cfg.get("alias") or f"vast-video-{env_name}").strip()
    alias = base_alias if slot_idx == 0 else f"{base_alias}-w{slot_idx}"

    instance_cfg = dict(instance_cfg)
    instance_cfg["image"] = custom_image
    instance_cfg["label"] = slot_label
    print(f"Using environment: {env_name} (slot={slot_idx}, alias={alias})")
    print(f"Using custom image: {custom_image}")

    client = VastClient(
        api_key=config["account"]["api_key"],
        base_url=config["account"]["api_base_url"],
    )
    state_path = get_state_path(config, args.config)
    priv_key_path = Path(ssh_cfg.get("private_key_path") or "~/.ssh/id_ed25519").expanduser()

    try:
        singleton_guard = not args.no_singleton and worker_count == 1
        if not args.dry_run and singleton_guard:
            existing_inst = find_existing_env_instance(client, state_path, env_name, expected_label=slot_label)
            if existing_inst is not None:
                ex_id = int(existing_inst["id"])
                ex_gpu = existing_inst.get("gpu_name") or "GPU"
                ex_dph = float(existing_inst.get("dph_total") or 0.0)
                ex_status = existing_inst.get("actual_status") or existing_inst.get("cur_state") or "running"
                print(f"\nActive '{env_name}' instance {ex_id} ({ex_gpu}, ${ex_dph:.3f}/hr, {ex_status}) found.")

                action = "d" if args.force_new else "r"
                if not args.force_new and not args.yes and sys.stdin.isatty():
                    choice = input("Reuse [r], Destroy & recreate [d], or Cancel [q] [r]: ").strip().lower() or "r"
                    action = choice
                if action == "q":
                    return 0
                if action == "d":
                    client.destroy_instance(ex_id)
                    remove_instances_from_state(state_path, {ex_id})
                else:
                    timeout = int(instance_cfg.get("ready_timeout_seconds", 300))
                    interval = int(instance_cfg.get("poll_interval_seconds", 5))
                    inst = client.wait_for_instance_ready(ex_id, timeout_seconds=timeout, poll_interval_seconds=interval)
                    ssh_host, ssh_port = _safe_ssh_endpoint(inst, ex_id)
                    ssh_config_file = update_ssh_config(alias, ssh_host, ssh_port, priv_key_path)
                    now_iso = datetime.now(timezone.utc).isoformat()
                    record_instance(
                        state_path,
                        {
                            "id": ex_id,
                            "env": env_name,
                            "worker_slot": slot_idx,
                            "offer_id": inst.get("ask_id"),
                            "label": slot_label,
                            "image": inst.get("image_uuid") or custom_image,
                            "gpu_name": ex_gpu,
                            "dph_total": ex_dph,
                            "ssh_alias": alias,
                            "ssh_host": ssh_host,
                            "ssh_port": ssh_port,
                            "created_at": _lookup_existing_created_at(state_path, ex_id) or now_iso,
                            "ready_at": now_iso,
                        },
                    )
                    wait_for_tcp_port(ssh_host, ssh_port, 120)
                    if args.download_models and env_name in {"prod", "image"}:
                        setup_fname = "remote_setup_image.sh" if env_name == "image" else "remote_setup_prod.sh"
                        local_setup = SCRIPT_DIR / setup_fname
                        if local_setup.exists():
                            subprocess.run(["scp", str(local_setup), f"{alias}:/workspace/{setup_fname}"], check=False)
                        hf_token = (config["account"].get("hf_token") or os.environ.get("HF_TOKEN") or "").strip()
                        env_prefix = f"HF_TOKEN={shlex.quote(hf_token)} " if hf_token else ""
                        if env_name == "prod" and (eff_topology == "split" or args.video_only):
                            env_prefix += "SKIP_IMAGE_MODELS=1 "
                        _run_ssh_setup_with_retry(
                            alias,
                            f"sed -i 's/\\r$//' /workspace/{setup_fname} && {env_prefix}bash /workspace/{setup_fname}",
                        )
                    deploy_script = SCRIPT_DIR / "deploy_api.py"
                    if deploy_script.exists():
                        subprocess.run([sys.executable, str(deploy_script), "--env", env_name], check=False)
                    print(f"\n[OK] Reused instance {ex_id} (SSH alias: {alias}, config: {ssh_config_file})")
                    return 0

        selected_offer: dict[str, Any] | None = None
        explicit_machine_id = args.machine_id if args.machine_id is not None else int(search_cfg.get("machine_id") or 0)
        if args.offer_id is not None:
            offer_id = args.offer_id
        elif explicit_machine_id > 0:
            selected_offer, offer_id_opt = _select_and_validate_machine(
                client, search_cfg, explicit_machine_id, offers=None, auto_yes=bool(args.yes or args.dry_run)
            )
            if offer_id_opt is None:
                return 1
            offer_id = offer_id_opt
            if args.dry_run:
                return 0
        else:
            if args.spot:
                search_cfg["offer_type"] = "bid"
            offers = client.search_offers(search_cfg)
            if excluded_offers:
                offers = [o for o in offers if int(o.get("id") or 0) not in excluded_offers]
            if offers:
                print_offers(offers)
            else:
                print("No matching offers found from auto-search filters.", file=sys.stderr)
            if args.dry_run:
                return 0 if offers else 1
            if not offers:
                return 1
            pick_idx = 0
            if not args.yes and sys.stdin.isatty():
                raw = input(f"Select row 1-{min(len(offers), 10)} [default 1]: ").strip()
                if raw.isdigit() and 1 <= int(raw) <= min(len(offers), 10):
                    pick_idx = int(raw) - 1
            selected_offer = offers[pick_idx]
            offer_id = int(selected_offer["id"])

        if args.spot and selected_offer:
            base_bid = float(selected_offer.get("min_bid") or selected_offer.get("dph_total") or 0.0)
            disk_gb_val = float(instance_cfg.get("disk_gb", 130))
            storage_mo = float(selected_offer.get("storage_cost") or 0.20)
            storage_hr = (disk_gb_val * storage_mo) / 730.0
            if base_bid > 0:
                instance_cfg["bid_price"] = round(base_bid + storage_hr + max(0.0, float(args.bid_cushion or 0.0)), 4)

        resp = client.create_instance(offer_id, instance_cfg)
        instance_id = resp.get("new_contract")
        if instance_id is None:
            print(f"Unexpected API response (missing 'new_contract'): {resp}", file=sys.stderr)
            return 1
        instance_id = int(instance_id)
        print(f"Created Vast.ai instance ID: {instance_id}")

        ssh_key_path = (config["account"].get("ssh_public_key_path") or "~/.ssh/id_ed25519.pub").strip()
        key_file = Path(ssh_key_path).expanduser()
        if key_file.exists():
            pub_key = key_file.read_text(encoding="utf-8").strip()
            if pub_key:
                client.attach_ssh_key(instance_id, pub_key)

        created_iso = datetime.now(timezone.utc).isoformat()
        state_entry: dict[str, Any] = {
            "id": instance_id,
            "env": env_name,
            "worker_slot": slot_idx,
            "offer_id": offer_id,
            "label": slot_label,
            "image": custom_image,
            "gpu_name": selected_offer.get("gpu_name") if selected_offer else None,
            "dph_total": selected_offer.get("dph_total") if selected_offer else None,
            "ssh_alias": alias,
            "created_at": created_iso,
            "ready_at": None,
            "provision_duration_sec": None,
        }
        record_instance(state_path, state_entry)
        prov_start = datetime.now(timezone.utc)

        timeout = int(instance_cfg.get("ready_timeout_seconds", 300))
        interval = int(instance_cfg.get("poll_interval_seconds", 5))
        skip_img = bool(env_name == "prod" and (eff_topology == "split" or args.video_only))

        if args.no_wait and not args.wait:
            if args.download_models and env_name in {"prod", "image"}:
                spawn_background_setup(
                    config_path=args.config,
                    env_name=env_name,
                    instance_id=instance_id,
                    ssh_alias=alias,
                    download_models=True,
                    skip_image_models=skip_img,
                    timeout_s=max(timeout, 900),
                    poll_s=interval,
                )
            return 0

        if not bool(instance_cfg.get("wait_for_ready", True)):
            return 0

        inst = client.wait_for_instance_ready(instance_id, timeout_seconds=timeout, poll_interval_seconds=interval)
        ssh_host, ssh_port = _safe_ssh_endpoint(inst, instance_id)

        ready_at = datetime.now(timezone.utc)
        state_entry["ssh_host"] = ssh_host
        state_entry["ssh_port"] = ssh_port
        state_entry["ready_at"] = ready_at.isoformat()
        state_entry["provision_duration_sec"] = round((ready_at - prov_start).total_seconds(), 1)
        record_instance(state_path, state_entry)

        ssh_config_file = update_ssh_config(alias, ssh_host, ssh_port, priv_key_path)
        print(f"Instance {instance_id} RUNNING -> ssh {alias} ({format_ssh_command(inst)}, config: {ssh_config_file})")

        if args.download_models and env_name in {"prod", "image"}:
            setup_fname = "remote_setup_image.sh" if env_name == "image" else "remote_setup_prod.sh"
            wait_for_tcp_port(ssh_host, ssh_port, 180)
            local_setup = SCRIPT_DIR / setup_fname
            if local_setup.exists():
                subprocess.run(["scp", str(local_setup), f"{alias}:/workspace/{setup_fname}"], check=False)
            hf_token = (config["account"].get("hf_token") or os.environ.get("HF_TOKEN") or "").strip()
            env_prefix = f"HF_TOKEN={shlex.quote(hf_token)} " if hf_token else ""
            if skip_img:
                env_prefix += "SKIP_IMAGE_MODELS=1 "
            _run_ssh_setup_with_retry(
                alias,
                f"sed -i 's/\\r$//' /workspace/{setup_fname} && {env_prefix}bash /workspace/{setup_fname}",
            )
            deploy_script = SCRIPT_DIR / "deploy_api.py"
            if deploy_script.exists():
                subprocess.run([sys.executable, str(deploy_script), "--env", env_name], check=False)

        return 0
    except (VastAPIError, TimeoutError, subprocess.CalledProcessError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())