#!/usr/bin/env python3
"""Configure SSH access and bootstrap the provisioned Vast.ai instance for video generation."""

from __future__ import annotations

import argparse
import os
import re
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path

from vast_client import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_ENV,
    VastAPIError,
    VastClient,
    VastConfigError,
    get_state_path,
    load_config,
    load_state,
    record_instance,
    resolve_env_config,
)

SCRIPT_DIR = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Configure SSH access (~/.ssh/config) and run remote Docker/video setup on a Vast.ai instance."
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
        "--id",
        type=int,
        help="Specific Vast.ai instance ID (defaults to most recently created instance in local state).",
    )
    parser.add_argument(
        "--ssh-only",
        action="store_true",
        help="Only attach SSH key and write ~/.ssh/config alias; skip running remote_setup.sh.",
    )
    parser.add_argument(
        "--wait-ssh",
        type=int,
        default=120,
        help="Seconds to wait for the SSH port to accept TCP connections (default: 120).",
    )
    return parser.parse_args()


def update_ssh_config(alias: str, host: str, port: int, private_key_path: Path) -> Path:
    """Create or update a managed Host block in ~/.ssh/config."""
    ssh_dir = Path.home() / ".ssh"
    ssh_dir.mkdir(parents=True, exist_ok=True)
    config_file = ssh_dir / "config"

    begin_marker = f"# >>> vast-ai-setup:{alias} >>>"
    end_marker = f"# <<< vast-ai-setup:{alias} <<<"
    key_str = str(private_key_path).replace("\\", "/")

    block = (
        f"{begin_marker}\n"
        f"Host {alias}\n"
        f"    HostName {host}\n"
        f"    Port {port}\n"
        f"    User root\n"
        f"    IdentityFile \"{key_str}\"\n"
        f"    StrictHostKeyChecking accept-new\n"
        f"    ServerAliveInterval 30\n"
        f"{end_marker}\n"
    )

    existing = config_file.read_text(encoding="utf-8") if config_file.exists() else ""
    pattern = re.compile(
        rf"{re.escape(begin_marker)}.*?{re.escape(end_marker)}\n?",
        re.DOTALL,
    )
    if pattern.search(existing):
        updated = pattern.sub(block, existing)
    else:
        sep = "\n" if existing and not existing.endswith("\n") else ""
        updated = existing + sep + ("\n" if existing else "") + block

    config_file.write_text(updated, encoding="utf-8")
    return config_file


def wait_for_tcp_port(host: str, port: int, timeout_seconds: int) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=5):
                return
        except OSError:
            time.sleep(3)
    raise TimeoutError(f"SSH port {host}:{port} did not become reachable within {timeout_seconds}s.")


def run_cmd(cmd: list[str], *, redact: str | None = None) -> None:
    display = " ".join(cmd)
    if redact:
        display = display.replace(redact, "***")
    print(f"+ {display}")
    subprocess.run(cmd, check=True)


def main() -> int:
    args = parse_args()

    try:
        config = load_config(args.config)
        env_name, _, _, ssh_cfg = resolve_env_config(config, args.env)
    except VastConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    print(f"Using environment: {env_name}")
    client = VastClient(
        api_key=config["account"]["api_key"],
        base_url=config["account"]["api_base_url"],
    )
    state_path = get_state_path(config, args.config)

    instance_id = args.id
    if instance_id is None:
        tracked = load_state(state_path)
        env_matches = [item for item in tracked if item.get("env") == env_name]
        candidates = env_matches if env_matches else tracked
        if not candidates:
            print(
                f"No tracked instance found in local state for env '{env_name}'. "
                "Run create_instance.bat first or pass --id <ID>.",
                file=sys.stderr,
            )
            return 1
        instance_id = int(candidates[-1]["id"])

    try:
        inst = client.get_instance(instance_id)
    except VastAPIError as exc:
        print(f"Error querying instance {instance_id}: {exc}", file=sys.stderr)
        return 1

    if not inst:
        print(f"Instance {instance_id} not found on your Vast.ai account.", file=sys.stderr)
        return 1

    ssh_host = inst.get("ssh_host")
    ssh_port = inst.get("ssh_port")
    if not ssh_host or not ssh_port:
        print(
            f"Instance {instance_id} does not have SSH host/port assigned yet "
            f"(status: {inst.get('actual_status') or inst.get('cur_state')}).",
            file=sys.stderr,
        )
        return 1
    ssh_port = int(ssh_port)

    # Ensure SSH public key is attached to the instance
    pub_key_cfg = (config["account"].get("ssh_public_key_path") or "~/.ssh/id_ed25519.pub").strip()
    pub_key_path = Path(pub_key_cfg).expanduser()
    if pub_key_path.exists():
        pub_key = pub_key_path.read_text(encoding="utf-8").strip()
        if pub_key:
            try:
                client.attach_ssh_key(instance_id, pub_key)
                print(f"Ensured SSH public key ({pub_key_path}) is attached to instance {instance_id}.")
            except VastAPIError as exc:
                print(f"Note: attach_ssh_key returned: {exc}", file=sys.stderr)
    else:
        print(
            f"Warning: SSH public key not found at {pub_key_path}. "
            "Make sure your SSH key is registered in your Vast.ai account.",
            file=sys.stderr,
        )

    alias = (ssh_cfg.get("alias") or f"vast-video-{env_name}").strip()
    priv_key_path = Path(ssh_cfg.get("private_key_path") or "~/.ssh/id_ed25519").expanduser()

    ssh_config_file = update_ssh_config(alias, ssh_host, ssh_port, priv_key_path)
    print(f"Updated SSH config ({ssh_config_file}) with alias: ssh {alias}")

    # Persist latest SSH info into local state
    record_instance(
        state_path,
        {
            "id": instance_id,
            "env": env_name,
            "label": inst.get("label", ""),
            "gpu_name": inst.get("gpu_name"),
            "dph_total": inst.get("dph_total"),
            "ssh_host": ssh_host,
            "ssh_port": ssh_port,
            "ssh_alias": alias,
        },
    )

    if args.ssh_only:
        print(f"\nSSH configured! Connect with:\n  ssh {alias}")
        return 0

    print(f"Waiting for SSH at {ssh_host}:{ssh_port}...")
    try:
        wait_for_tcp_port(ssh_host, ssh_port, args.wait_ssh)
    except TimeoutError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    remote_setup = SCRIPT_DIR / "remote_setup.sh"
    test_video = SCRIPT_DIR / "test_video_gen.py"
    remote_setup_prod = SCRIPT_DIR / "remote_setup_prod.sh"
    run_ltx25 = SCRIPT_DIR / "run_ltx25.sh"
    if not remote_setup.exists() or not test_video.exists():
        print("Error: remote_setup.sh or test_video_gen.py is missing.", file=sys.stderr)
        return 1

    try:
        # Upload setup and test scripts
        run_cmd(["ssh", alias, "mkdir -p /workspace"])
        run_cmd(["scp", str(remote_setup), f"{alias}:/workspace/remote_setup.sh"])
        if env_name == "prod":
            if not remote_setup_prod.exists() or not run_ltx25.exists():
                print("Error: remote_setup_prod.sh or run_ltx25.sh is missing.", file=sys.stderr)
                return 1
            hf_token = (config["account"].get("hf_token") or os.environ.get("HF_TOKEN") or "").strip()
            hf_env_prefix = f"HF_TOKEN={shlex.quote(hf_token)} " if hf_token else ""
            run_cmd(["scp", str(remote_setup_prod), f"{alias}:/workspace/remote_setup_prod.sh"])
            run_cmd(["scp", str(run_ltx25), f"{alias}:/workspace/run_ltx25.sh"])
            run_cmd(
                [
                    "ssh",
                    alias,
                    "sed -i 's/\\r$//' /workspace/remote_setup.sh /workspace/remote_setup_prod.sh /workspace/run_ltx25.sh "
                    "&& chmod +x /workspace/remote_setup.sh /workspace/remote_setup_prod.sh /workspace/run_ltx25.sh "
                    "&& bash /workspace/remote_setup.sh "
                    f"&& {hf_env_prefix}bash /workspace/remote_setup_prod.sh",
                ],
                redact=hf_token or None,
            )
        else:
            run_cmd(["scp", str(test_video), f"{alias}:/workspace/test_video_gen.py"])
            # Normalize CRLF -> LF (since uploaded from Windows) and run setup
            run_cmd(
                [
                    "ssh",
                    alias,
                    "sed -i 's/\\r$//' /workspace/remote_setup.sh /workspace/test_video_gen.py "
                    "&& chmod +x /workspace/remote_setup.sh /workspace/test_video_gen.py "
                    "&& bash /workspace/remote_setup.sh",
                ]
            )
    except subprocess.CalledProcessError as exc:
        print(f"Remote setup command failed with exit code {exc.returncode}.", file=sys.stderr)
        return exc.returncode

    print("\nInstance is ready!")
    print(f"  Connect via SSH:      ssh {alias}")
    if env_name == "prod":
        print(f"  Run LTX-2.5 test:     ssh -t {alias} \"bash /workspace/run_ltx25.sh\"")
        print(f"  Download result MP4:  download_outputs.bat --env prod")
    else:
        print(f"  Run 16GB Wan2.1 test: ssh -t {alias} \"HF_HOME=/workspace/models python3 /workspace/test_video_gen.py\"")
        print(f"  Download result MP4:  download_outputs.bat --env dev")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
