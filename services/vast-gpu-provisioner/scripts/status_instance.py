#!/usr/bin/env python3
"""Show live status and provisioning duration for Vast.ai dev/prod instances."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from vast_client import (
    DEFAULT_CONFIG_PATH,
    VastAPIError,
    VastClient,
    VastConfigError,
    format_ssh_command,
    get_state_path,
    load_config,
    load_state,
    record_instance,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check Vast.ai instance status and total provisioning duration."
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
        help="Optional environment filter (dev or prod).",
    )
    parser.add_argument(
        "-w",
        "--watch",
        action="store_true",
        help="Poll every 5 seconds until all matching instances reach 'running' status.",
    )
    parser.add_argument(
        "--no-gpu",
        action="store_true",
        help="Skip live SSH nvidia-smi / API /health probes.",
    )
    return parser.parse_args()


def fmt_duration(seconds: float) -> str:
    secs = max(0, int(round(seconds)))
    mins, rem = divmod(secs, 60)
    if mins > 0:
        return f"{mins}m {rem:02d}s"
    return f"{rem}s"


def parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _derive_api_url(inst: dict, meta: dict) -> str:
    url = str(meta.get("public_url") or meta.get("api_url") or "").strip().rstrip("/")
    if url:
        return url
    pub_ip = str(inst.get("public_ipaddr") or "").strip()
    ports = inst.get("ports") or {}
    if pub_ip and isinstance(ports, dict):
        mappings = ports.get("8080/tcp") or []
        if isinstance(mappings, list) and mappings:
            hp = mappings[0].get("HostPort")
            if hp:
                return f"http://{pub_ip}:{hp}"
    return ""


def _probe_api_health(api_url: str, timeout: float = 4.0) -> dict | None:
    if not api_url:
        return None
    try:
        with urllib.request.urlopen(f"{api_url}/health", timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _probe_gpu_ssh(inst: dict, meta: dict, ssh_cfg: dict | None) -> str | None:
    ssh_host = str(inst.get("ssh_host") or meta.get("ssh_host") or "").strip()
    ssh_port = inst.get("ssh_port") or meta.get("ssh_port")
    if not ssh_host or not ssh_port:
        return None
    key_raw = str((ssh_cfg or {}).get("private_key_path") or "~/.ssh/id_ed25519")
    key_path = Path(key_raw).expanduser()
    cmd = [
        "ssh",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=6",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "LogLevel=ERROR",
    ]
    if key_path.exists():
        cmd += ["-i", str(key_path)]
    cmd += [
        "-p", str(ssh_port),
        f"root@{ssh_host}",
        "nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit --format=csv,noheader,nounits",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=False)
        if proc.returncode != 0:
            return None
        lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip() and "," in ln]
        if not lines:
            return None
        parts = [p.strip() for p in lines[-1].split(",")]
        if len(parts) < 6:
            return None
        util, mem_u, mem_t, temp, pwr, pwr_lim = parts[:6]
        return (
            f"Util: {util}% | VRAM: {int(float(mem_u)):,} / {int(float(mem_t)):,} MiB | "
            f"Temp: {temp}°C | Power: {float(pwr):.0f} / {float(pwr_lim):.0f} W"
        )
    except Exception:
        return None


def _vast_gpu_fallback(inst: dict) -> str | None:
    bits = []
    if inst.get("gpu_util") is not None:
        bits.append(f"Util: {inst['gpu_util']}%")
    if inst.get("gpu_temp") is not None:
        bits.append(f"Temp: {inst['gpu_temp']}°C")
    return " | ".join(bits) if bits else None


def render_status(
    client: VastClient,
    state_path,
    env_filter: str | None,
    *,
    show_gpu: bool = True,
    ssh_cfg: dict | None = None,
) -> tuple[bool, bool]:
    """Print status table. Returns (has_instances, all_running)."""
    instances = client.list_instances()
    tracked_list = load_state(state_path)
    tracked_by_id = {item.get("id"): item for item in tracked_list if item.get("id") is not None}

    if env_filter:
        filtered = []
        for inst in instances:
            meta = tracked_by_id.get(inst.get("id"), {})
            inst_env = meta.get("env")
            label = str(inst.get("label") or "")
            if inst_env == env_filter or f"-{env_filter}-" in label:
                filtered.append(inst)
        instances = filtered

    if not instances:
        scope = f" for env '{env_filter}'" if env_filter else ""
        print(f"No active Vast.ai instances{scope}.")
        return False, True

    now = datetime.now(timezone.utc)
    header = (
        f"{'ID':>10}  {'Env':<5}  {'Status':<10}  {'GPU':<15}  {'$/hr':>6}  "
        f"{'Provision Time':<22}  {'SSH'}"
    )
    print(header)
    print("-" * len(header))

    all_running = True
    for inst in instances:
        inst_id = inst.get("id")
        meta = dict(tracked_by_id.get(inst_id, {}))
        inst_env = meta.get("env") or ("prod" if "prod" in str(inst.get("label") or "") else "dev")
        status = str(inst.get("actual_status") or inst.get("cur_state") or "unknown")
        ssh_cmd = format_ssh_command(inst) or "-"
        if meta.get("ssh_alias"):
            ssh_cmd = f"ssh {meta['ssh_alias']} ({ssh_cmd})"

        created_dt = parse_iso(meta.get("created_at"))
        if created_dt is None and inst.get("start_date"):
            try:
                created_dt = datetime.fromtimestamp(float(inst["start_date"]), tz=timezone.utc)
            except (TypeError, ValueError):
                created_dt = None

        prov_sec = meta.get("provision_duration_sec")
        if status == "running":
            if prov_sec is None and created_dt is not None:
                prov_sec = round((now - created_dt).total_seconds(), 1)
                meta["id"] = inst_id
                meta["env"] = inst_env
                meta["ready_at"] = now.isoformat()
                meta["provision_duration_sec"] = prov_sec
                record_instance(state_path, meta)
            prov_str = fmt_duration(prov_sec) if prov_sec is not None else "ready"
        else:
            all_running = False
            if created_dt is not None:
                elapsed = (now - created_dt).total_seconds()
                prov_str = f"{fmt_duration(elapsed)} (loading...)"
            else:
                prov_str = "loading..."

        print(
            f"{inst_id:>10}  "
            f"{inst_env:<5}  "
            f"{status[:10]:<10}  "
            f"{str(inst.get('gpu_name', 'unknown'))[:15]:<15}  "
            f"{inst.get('dph_total', 0.0):>6.3f}  "
            f"{prov_str:<22}  "
            f"{ssh_cmd}"
        )

        if show_gpu and status == "running":
            gpu_line = _probe_gpu_ssh(inst, meta, ssh_cfg) or _vast_gpu_fallback(inst)
            if gpu_line:
                print(f"{'':>12}GPU: {gpu_line}")
            else:
                print(f"{'':>12}GPU: unavailable (SSH probe timed out)")

            api_url = _derive_api_url(inst, meta)
            if api_url:
                h = _probe_api_health(api_url)
                if h:
                    print(
                        f"{'':>12}API: {api_url} | status={h.get('status')} | "
                        f"role={h.get('worker_role', '?')} | queue={h.get('queue_size', '?')} | "
                        f"ltx_warm={h.get('ltx_daemon_warm', '?')}"
                    )
                else:
                    print(f"{'':>12}API: {api_url} | unreachable")

    return True, all_running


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
    state_path = get_state_path(config, args.config)
    ssh_cfg = (config.get("env", {}).get(args.env or "prod", {}).get("ssh")) or config.get("ssh")

    try:
        while True:
            has_instances, all_running = render_status(
                client, state_path, args.env, show_gpu=not args.no_gpu, ssh_cfg=ssh_cfg
            )
            if not args.watch or not has_instances or all_running:
                return 0
            print("\nWaiting 5s for instance(s) to finish provisioning...\n")
            time.sleep(5)
    except (VastAPIError, KeyboardInterrupt) as exc:
        if isinstance(exc, VastAPIError):
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
