#!/usr/bin/env python3
"""Detached background worker: waits for a single Vast.ai instance to boot,
updates SSH config, then runs remote model download/setup with retry/resume.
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

from setup_instance import update_ssh_config, wait_for_tcp_port
from vast_client import (
    DEFAULT_CONFIG_PATH,
    VastAPIError,
    VastClient,
    get_state_path,
    load_config,
    record_instance,
    resolve_env_config,
)

SCRIPT_DIR = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Wait for one Vast.ai instance and download models.")
    p.add_argument("--config", default=DEFAULT_CONFIG_PATH)
    p.add_argument("--env", default="prod")
    p.add_argument("--instance-id", type=int, required=True)
    p.add_argument("--ssh-alias", required=True)
    p.add_argument("--download-models", action="store_true")
    p.add_argument("--skip-image-models", action="store_true")
    p.add_argument("--poll-interval", type=float, default=10.0)
    p.add_argument("--boot-timeout", type=float, default=900.0)
    return p.parse_args()


def wait_for_running(client: VastClient, instance_id: int, poll_s: float, timeout_s: float) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            instances = client.list_instances()
        except VastAPIError as exc:
            print(f"[bg:{instance_id}] API error while polling: {exc}", flush=True)
            time.sleep(poll_s)
            continue

        match = next((i for i in instances if int(i.get("id") or 0) == instance_id), None)
        if match:
            status = str(match.get("actual_status") or match.get("cur_state") or "").lower()
            host = match.get("ssh_host")
            port = match.get("ssh_port")
            print(f"[bg:{instance_id}] status={status} ssh={host}:{port}", flush=True)
            if status == "running" and host and port:
                return match
            if status in {"destroyed", "exited", "error", "offline"}:
                raise RuntimeError(f"Instance {instance_id} entered terminal state: {status}")
        time.sleep(poll_s)
    raise TimeoutError(f"Instance {instance_id} did not become running within {timeout_s:.0f}s")


def run_remote_download(
    *,
    alias: str,
    host: str,
    port: int,
    private_key_path: Path | None,
    instance_id: int,
    env_name: str,
    hf_token: str,
    skip_image_models: bool,
    r2_cfg: dict | None = None,
    max_attempts: int = 3,
) -> None:
    setup_fname = "remote_setup_image.sh" if env_name == "image" else "remote_setup_prod.sh"
    local_setup = SCRIPT_DIR / setup_fname

    ssh_opts = [
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "ServerAliveInterval=20",
        "-o", "ServerAliveCountMax=15",
    ]
    if private_key_path and private_key_path.exists():
        ssh_opts.extend(["-i", str(private_key_path), "-o", "IdentitiesOnly=yes"])

    if local_setup.exists():
        scp_cmd = ["scp", *ssh_opts, "-P", str(port), str(local_setup), f"root@{host}:/workspace/{setup_fname}"]
        print(f"[bg:{instance_id}] uploading {setup_fname} to {alias}...", flush=True)
        scp_res = subprocess.run(scp_cmd, check=False)
        if scp_res.returncode != 0:
            subprocess.run(["scp", "-o", "BatchMode=yes", str(local_setup), f"{alias}:/workspace/{setup_fname}"], check=False)

    env_prefix = ""
    if hf_token:
        env_prefix += f"HF_TOKEN={shlex.quote(hf_token)} "
    if env_name == "prod" and skip_image_models:
        env_prefix += "SKIP_IMAGE_MODELS=1 "
    if isinstance(r2_cfg, dict):
        r2_ep = str(r2_cfg.get("endpoint") or os.environ.get("R2_ENDPOINT") or "").strip()
        r2_bkt = str(r2_cfg.get("bucket") or os.environ.get("R2_BUCKET") or "").strip()
        r2_pfx = str(r2_cfg.get("prefix") or os.environ.get("R2_PREFIX") or "models").strip()
        r2_ak = str(r2_cfg.get("access_key_id") or os.environ.get("R2_ACCESS_KEY_ID") or "").strip()
        r2_sk = str(r2_cfg.get("secret_access_key") or os.environ.get("R2_SECRET_ACCESS_KEY") or "").strip()
        if r2_ep and r2_bkt and r2_ak and r2_sk:
            env_prefix += (
                f"R2_ENDPOINT={shlex.quote(r2_ep)} "
                f"R2_BUCKET={shlex.quote(r2_bkt)} "
                f"R2_PREFIX={shlex.quote(r2_pfx)} "
                f"R2_ACCESS_KEY_ID={shlex.quote(r2_ak)} "
                f"R2_SECRET_ACCESS_KEY={shlex.quote(r2_sk)} "
            )

    remote_cmd = (
        f"if [ -f /workspace/{setup_fname} ]; then "
        f"sed -i 's/\\r$//' /workspace/{setup_fname} && {env_prefix}bash /workspace/{setup_fname}; "
        f"elif [ -x /workspace/download_models.sh ]; then "
        f"{env_prefix}bash /workspace/download_models.sh; "
        f"else echo 'No setup script found in /workspace' >&2; exit 1; fi"
    )

    for attempt in range(1, max_attempts + 1):
        target_cmd = (
            ["ssh", *ssh_opts, "-p", str(port), f"root@{host}", remote_cmd]
            if attempt == 1
            else ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=20", alias, remote_cmd]
        )
        print(f"[bg:{instance_id}] running remote download (attempt {attempt}/{max_attempts})", flush=True)
        proc = subprocess.run(target_cmd, check=False)
        if proc.returncode == 0:
            return
        if attempt < max_attempts and proc.returncode in (255, 4294967295, -1):
            print(
                f"[bg:{instance_id}] SSH dropped/failed (code {proc.returncode}), retrying in 5s...",
                flush=True,
            )
            time.sleep(5)
            continue
        raise RuntimeError(f"Remote download exited with code {proc.returncode}")


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    env_name, _, _, ssh_cfg = resolve_env_config(config, args.env)
    raw_key = ssh_cfg.get("private_key_path") or "~/.ssh/id_ed25519"
    priv_key_path = Path(raw_key).expanduser()

    client = VastClient(
        api_key=config["account"]["api_key"],
        base_url=config["account"]["api_base_url"],
    )

    print(f"[bg:{args.instance_id}] started watcher for env={env_name} alias={args.ssh_alias}", flush=True)
    inst = wait_for_running(client, args.instance_id, args.poll_interval, args.boot_timeout)

    host = str(inst["ssh_host"])
    port = int(inst["ssh_port"])
    ssh_config_file = update_ssh_config(args.ssh_alias, host, port, priv_key_path)
    print(f"[bg:{args.instance_id}] updated SSH config ({ssh_config_file}) for {args.ssh_alias} -> {host}:{port}", flush=True)

    state_path = get_state_path(config, args.config)
    record_instance(
        state_path,
        {
            "id": args.instance_id,
            "env": env_name,
            "ssh_alias": args.ssh_alias,
            "ssh_host": host,
            "ssh_port": port,
            "ready_at": datetime.now(timezone.utc).isoformat(),
        },
    )

    wait_for_tcp_port(host, port, 180)

    if args.download_models:
        hf_token = (config["account"].get("hf_token") or os.environ.get("HF_TOKEN") or "").strip()
        run_remote_download(
            alias=args.ssh_alias,
            host=host,
            port=port,
            private_key_path=priv_key_path if priv_key_path.exists() else None,
            instance_id=args.instance_id,
            env_name=env_name,
            hf_token=hf_token,
            skip_image_models=args.skip_image_models,
            r2_cfg=config.get("r2") or {},
        )

    print(f"[bg:{args.instance_id}] READY", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())