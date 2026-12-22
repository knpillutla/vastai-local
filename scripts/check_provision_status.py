#!/usr/bin/env python3
"""Check provisioning, SSH, and background setup status across Vast.ai worker slots."""

from __future__ import annotations

import argparse
import json
import re
import socket
import sys
from pathlib import Path
from typing import Any

from vast_client import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_ENV,
    VastAPIError,
    VastClient,
    VastConfigError,
    get_state_path,
    load_config,
    load_state,
    resolve_env_config,
)

DEAD_STATES = {"destroyed", "exited", "stopped", "offline", "error"}
SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Inspect worker slot status and background setup logs.")
    p.add_argument("-c", "--config", default=DEFAULT_CONFIG_PATH)
    p.add_argument("-e", "--env", default=None, help=f"dev or prod (default: {DEFAULT_ENV})")
    p.add_argument("--workers", type=int, default=4, help="Expected worker slots (default: 4)")
    p.add_argument("--tail", type=int, default=3, help="Log lines to show per worker (default: 3)")
    p.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    p.add_argument("--check-ssh", action="store_true", help="Test TCP connectivity to ssh_host:ssh_port")
    return p.parse_args()


def _tcp_open(host: str | None, port: Any, timeout_s: float = 2.0) -> bool:
    if not host or port is None:
        return False
    try:
        p = int(port)
    except (TypeError, ValueError):
        return False
    try:
        with socket.create_connection((str(host), p), timeout=timeout_s):
            return True
    except OSError:
        return False


def _inspect_log(instance_id: int | None, tail_lines: int) -> dict[str, Any]:
    if not instance_id:
        return {"log_path": None, "state": "no-id", "last_lines": []}
    log_path = REPO_ROOT / "logs" / f"setup-worker-{instance_id}.log"
    if not log_path.exists():
        return {"log_path": str(log_path), "state": "no-log", "last_lines": []}

    raw_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    tail = raw_lines[-max(1, tail_lines) :] if raw_lines else []
    joined = "\n".join(raw_lines[-40:]).lower()

    if re.search(r"\bready\b|setup complete|models.*complete", joined):
        state = "ready"
    elif "error" in joined or "traceback" in joined or "failed" in joined or "timeout" in joined:
        state = "error"
    elif raw_lines:
        state = "running"
    else:
        state = "empty"

    return {"log_path": str(log_path), "state": state, "last_lines": tail}


def _slot_from_instance(inst: dict[str, Any], base_label: str) -> int | None:
    if inst.get("worker_slot") is not None:
        try:
            return int(inst["worker_slot"])
        except (TypeError, ValueError):
            pass
    lbl = str(inst.get("label") or "").strip()
    if lbl == base_label:
        return 0
    if lbl.startswith(f"{base_label}-w"):
        suffix = lbl[len(base_label) + 2 :]
        if suffix.isdigit():
            return int(suffix)
    return None


def main() -> int:
    args = parse_args()
    try:
        config = load_config(args.config)
        env_name, _, instance_cfg, ssh_cfg = resolve_env_config(config, args.env)
    except VastConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    base_label = str(instance_cfg.get("label") or f"vast-video-{env_name}").strip()
    base_alias = str(ssh_cfg.get("alias") or f"vast-video-{env_name}").strip()
    state_path = get_state_path(config, args.config)
    tracked_items = [i for i in load_state(state_path) if i.get("env") == env_name]

    client = VastClient(
        api_key=config["account"]["api_key"],
        base_url=config["account"]["api_base_url"],
    )

    api_error: str | None = None
    live_items: list[dict[str, Any]] = []
    try:
        live_items = client.list_instances()
    except VastAPIError as exc:
        api_error = str(exc)

    by_id: dict[int, dict[str, Any]] = {}
    for item in tracked_items:
        iid = int(item.get("id") or 0)
        if iid:
            by_id[iid] = dict(item)
    for item in live_items:
        iid = int(item.get("id") or 0)
        if iid:
            merged = {**by_id.get(iid, {}), **item}
            merged["_live"] = True
            by_id[iid] = merged

    slots_map: dict[int, dict[str, Any]] = {}
    for iid, inst in by_id.items():
        status = str(inst.get("actual_status") or inst.get("cur_state") or "unknown").lower()
        slot = _slot_from_instance(inst, base_label)
        if slot is None:
            continue
        existing = slots_map.get(slot)
        existing_dead = existing is None or str(existing.get("actual_status") or existing.get("cur_state") or "").lower() in DEAD_STATES
        current_dead = status in DEAD_STATES
        if existing is None or (existing_dead and not current_dead) or inst.get("_live"):
            slots_map[slot] = inst

    worker_count = max(1, min(4, int(args.workers)))
    rows: list[dict[str, Any]] = []
    active_count = 0

    for slot in range(worker_count):
        alias = base_alias if slot == 0 else f"{base_alias}-w{slot}"
        inst = slots_map.get(slot)
        iid = int(inst.get("id") or 0) if inst else None
        status = str((inst or {}).get("actual_status") or (inst or {}).get("cur_state") or "missing").lower()
        is_active = bool(iid) and status not in DEAD_STATES
        if is_active:
            active_count += 1

        host = (inst or {}).get("ssh_host")
        port = (inst or {}).get("ssh_port")
        ssh_ok = _tcp_open(host, port) if (args.check_ssh and is_active) else None
        log_info = _inspect_log(iid, args.tail)

        rows.append(
            {
                "slot": slot,
                "alias": alias,
                "id": iid,
                "offer_id": (inst or {}).get("offer_id") or (inst or {}).get("ask_id"),
                "status": status,
                "gpu": (inst or {}).get("gpu_name"),
                "dph_total": (inst or {}).get("dph_total"),
                "geolocation": (inst or {}).get("geolocation"),
                "ssh": f"{host}:{port}" if host and port else None,
                "ssh_tcp_open": ssh_ok,
                "bg_log": log_info,
            }
        )

    if args.json:
        print(
            json.dumps(
                {
                    "env": env_name,
                    "active_workers": active_count,
                    "expected_workers": worker_count,
                    "api_error": api_error,
                    "slots": rows,
                },
                indent=2,
            )
        )
        return 0

    print(f"Environment: {env_name} | Active slots: {active_count}/{worker_count}")
    if api_error:
        print(f"[WARN] Vast API error (showing cached state): {api_error}")
    print("Slot  Alias                  ID         Offer      Status     $/hr     SSH / Log State")
    print("-" * 96)
    for r in rows:
        iid_str = str(r["id"]) if r["id"] else "-"
        oid_str = str(r["offer_id"]) if r["offer_id"] else "-"
        dph_str = f"${float(r['dph_total']):.3f}" if r["dph_total"] is not None else "-"
        ssh_part = f"ssh={r['ssh_tcp_open']}" if r["ssh_tcp_open"] is not None else (r["ssh"] or "no-ssh")
        bg_state = r["bg_log"]["state"]
        print(
            f"{r['slot']:4d}  {r['alias']:<21}  {iid_str:<9}  {oid_str:<9}  "
            f"{r['status']:<9}  {dph_str:<7}  {ssh_part}, bg={bg_state}"
        )
        for line in r["bg_log"]["last_lines"]:
            print(f"      └─ {line}")

    if active_count < worker_count:
        print(f"\nMissing {worker_count - active_count} slot(s). Run: vast.bat {env_name} provision --yes")
    elif all(r["status"] == "running" and r["bg_log"]["state"] == "ready" for r in rows):
        print(f"\nAll {worker_count} workers ready. Run: vast.bat {env_name} deploy")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())