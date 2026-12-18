#!/usr/bin/env python3
"""Build and push the custom Docker image for dev or prod to Docker Hub / GHCR.

Optionally syncs updated scripts from the running Vast.ai instance before building
(since Vast.ai containers do not allow running `docker commit` inside the container).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from vast_client import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_ENV,
    VastConfigError,
    load_config,
    resolve_docker_image,
    resolve_env_config,
)

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build and push the pre-baked Docker image for dev or prod."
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
        help=f"Environment to build image for (dev or prod; default: {DEFAULT_ENV}).",
    )
    parser.add_argument(
        "--tag",
        help="Optional tag override (e.g. v1, latest). Replaces the tag in config.toml.",
    )
    parser.add_argument(
        "--sync-from-instance",
        action="store_true",
        help="Pull latest scripts from the running Vast.ai instance before building.",
    )
    parser.add_argument(
        "--no-push",
        action="store_true",
        help="Build the image locally without pushing to the registry.",
    )
    parser.add_argument(
        "--platform",
        default="linux/amd64",
        help="Target Docker platform (default: linux/amd64 for Vast.ai GPU hosts).",
    )
    return parser.parse_args()


def run_cmd(cmd: list[str]) -> None:
    print(f"+ {' '.join(cmd)}")
    subprocess.run(cmd, check=True)


def sync_scripts_from_instance(env_name: str, alias: str) -> None:
    """Pull updated workspace scripts from the running Vast.ai instance."""
    files = (
        ["remote_setup_prod.sh", "run_ltx25.sh"]
        if env_name == "prod"
        else ["test_video_gen.py"]
    )
    print(f"Syncing scripts from running '{env_name}' instance ({alias})...")
    for fname in files:
        dest = SCRIPT_DIR / fname
        try:
            run_cmd(["scp", f"{alias}:/workspace/{fname}", str(dest)])
        except subprocess.CalledProcessError:
            print(f"Warning: could not sync /workspace/{fname} from {alias}; using local copy.", file=sys.stderr)


def main() -> int:
    args = parse_args()

    try:
        config = load_config(args.config)
        env_name, _, _, ssh_cfg = resolve_env_config(config, args.env)
        image_ref = resolve_docker_image(config, env_name, tag_override=args.tag)
    except VastConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    dockerfile = SCRIPT_DIR / f"Dockerfile.{env_name}"
    if not dockerfile.exists():
        print(f"Error: Dockerfile not found: {dockerfile}", file=sys.stderr)
        return 1

    if args.sync_from_instance:
        alias = (ssh_cfg.get("alias") or f"vast-video-{env_name}").strip()
        sync_scripts_from_instance(env_name, alias)

    print(f"Building '{env_name}' image: {image_ref} (using {dockerfile.name})")
    try:
        run_cmd(
            [
                "docker",
                "build",
                "--platform",
                args.platform,
                "-f",
                str(dockerfile),
                "-t",
                image_ref,
                str(PROJECT_ROOT),
            ]
        )
        if not args.no_push:
            print(f"\nPushing image to registry: {image_ref}")
            print("(Make sure you have run `docker login` first.)")
            run_cmd(["docker", "push", image_ref])
            print(f"\nSuccessfully pushed {image_ref}!")
            print(f"Provision a new '{env_name}' instance using this image with:")
            print(f"  provision_instance.bat --env {env_name}")
        else:
            print(f"\nBuilt locally (--no-push): {image_ref}")
    except subprocess.CalledProcessError as exc:
        print(f"Docker command failed with exit code {exc.returncode}.", file=sys.stderr)
        return exc.returncode

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
