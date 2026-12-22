#!/usr/bin/env python3
"""1-time helper: Push `/workspace/models` (LTX-2.5 + FLUX.2-klein-4B + Z-Image-Turbo)
from a running Vast.ai instance straight to your Cloudflare R2 bucket over fast datacenter uplink.

Usage:
    python scripts/sync_models_to_r2.py --env prod
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from pathlib import Path

from vast_client import (
    DEFAULT_CONFIG_PATH,
    VastClient,
    load_config,
    resolve_env_config,
)


def main() -> int:
    p = argparse.ArgumentParser(description="Upload lean ~80 GB models from Vast.ai to Cloudflare R2.")
    p.add_argument("-c", "--config", default=DEFAULT_CONFIG_PATH)
    p.add_argument("-e", "--env", default="prod")
    p.add_argument("--instance-id", type=int, default=0, help="Optional specific Vast.ai instance ID")
    args = p.parse_args()

    cfg = load_config(args.config)
    r2 = cfg.get("r2") or {}
    endpoint = str(r2.get("endpoint") or os.environ.get("R2_ENDPOINT") or "").strip()
    bucket = str(r2.get("bucket") or os.environ.get("R2_BUCKET") or "").strip()
    prefix = str(r2.get("prefix") or os.environ.get("R2_PREFIX") or "models").strip().strip("/")
    ak = str(r2.get("access_key_id") or os.environ.get("R2_ACCESS_KEY_ID") or "").strip()
    sk = str(r2.get("secret_access_key") or os.environ.get("R2_SECRET_ACCESS_KEY") or "").strip()

    if not (endpoint and bucket and ak and sk):
        print(
            "ERROR: Fill [r2] (endpoint, bucket, access_key_id, secret_access_key) in config.toml first.\n"
            "  Cloudflare Dashboard -> R2 -> Create bucket 'lumina-models' -> Manage R2 API Tokens.",
            file=sys.stderr,
        )
        return 1

    env_name, _, _, ssh_cfg = resolve_env_config(cfg, args.env)
    priv_key = Path(ssh_cfg.get("private_key_path") or "~/.ssh/id_ed25519").expanduser()

    client = VastClient(api_key=cfg["account"]["api_key"], base_url=cfg["account"]["api_base_url"])
    instances = client.list_instances()
    running = [
        i for i in instances
        if str(i.get("actual_status") or i.get("cur_state") or "").lower() == "running"
        and i.get("ssh_host") and i.get("ssh_port")
        and (not args.instance_id or int(i.get("id") or 0) == args.instance_id)
    ]
    if not running:
        print("ERROR: No running Vast.ai instance found. Provision/start one instance with models first.", file=sys.stderr)
        return 1

    inst = running[0]
    host = str(inst["ssh_host"])
    port = int(inst["ssh_port"])
    iid = inst["id"]
    print(f"=== Syncing /workspace/models from Vast.ai instance {iid} ({host}:{port}) -> r2://{bucket}/{prefix} ===")

    remote_script = f"""set -euo pipefail
if ! command -v rclone >/dev/null 2>&1; then
    echo "Installing rclone (zero-dep Python zipfile extractor)..."
    curl -fsSL https://downloads.rclone.org/rclone-current-linux-amd64.zip -o /tmp/rclone.zip
    python3 -c "import zipfile, shutil; z=zipfile.ZipFile('/tmp/rclone.zip'); m=[n for n in z.namelist() if n.endswith('/rclone')][0]; open('/usr/local/bin/rclone','wb').write(z.read(m))"
    chmod +x /usr/local/bin/rclone
    rm -f /tmp/rclone.zip
fi
export RCLONE_CONFIG_R2_TYPE=s3
export RCLONE_CONFIG_R2_PROVIDER=Cloudflare
export RCLONE_CONFIG_R2_ACCESS_KEY_ID={shlex.quote(ak)}
export RCLONE_CONFIG_R2_SECRET_ACCESS_KEY={shlex.quote(sk)}
export RCLONE_CONFIG_R2_ENDPOINT={shlex.quote(endpoint)}
export RCLONE_CONFIG_R2_ACL=private

for sub in ltx-2.5 flux2-klein-4b z-image-turbo; do
    if [ -d "/workspace/models/$sub" ]; then
        echo ">>> Uploading /workspace/models/$sub -> r2:{bucket}/{prefix}/$sub ..."
        rclone copy "/workspace/models/$sub" "r2:{bucket}/{prefix}/$sub" \\
            --transfers=16 \\
            --checkers=16 \\
            --multi-thread-streams=8 \\
            --s3-chunk-size=64M \\
            --s3-upload-concurrency=8 \\
            --exclude ".cache/**" \\
            --stats=10s \\
            --stats-one-line \\
            -v
    else
        echo ">>> Skipping /workspace/models/$sub (not found on instance)"
    fi
done
echo "=== Cloudflare R2 model archive sync COMPLETE! ==="
"""
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=20"]
    if priv_key.exists():
        cmd.extend(["-i", str(priv_key)])
    cmd.extend(["-p", str(port), f"root@{host}", "bash -s"])

    proc = subprocess.run(cmd, input=remote_script.replace("\r\n", "\n").encode("utf-8"), check=False)
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
