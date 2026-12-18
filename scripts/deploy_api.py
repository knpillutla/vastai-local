#!/usr/bin/env python3
"""Deploy and start the Video Generation REST API (port 8080) on a Vast.ai dev/prod instance."""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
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
    resolve_env_config,
)

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Deploy and start the Video Generation REST API on your Vast.ai instance."
    )
    parser.add_argument("-c", "--config", default=DEFAULT_CONFIG_PATH)
    parser.add_argument("-e", "--env", default=None, help=f"dev or prod (default: {DEFAULT_ENV})")
    parser.add_argument("--port", type=int, default=8080, help="Container port (default: 8080)")
    parser.add_argument("--api-key", default="", help="Optional Bearer token (VIDEO_API_KEY) to protect endpoints.")
    return parser.parse_args()


def run_cmd(cmd: list[str], *, redact: str | None = None) -> None:
    display = " ".join(cmd)
    if redact:
        display = display.replace(redact, "***")
    print(f"+ {display}")
    subprocess.run(cmd, check=True)


def get_public_url(client: VastClient, state_path: Path, env_name: str, port: int) -> str | None:
    tracked = load_state(state_path)
    matches = [item for item in tracked if item.get("env") == env_name]
    if not matches:
        return None
    inst_id = int(matches[-1]["id"])
    try:
        inst = client.get_instance(inst_id)
    except VastAPIError:
        return None
    if not inst:
        return None
    public_ip = inst.get("public_ipaddr")
    ports = inst.get("ports") or {}
    mapped = ports.get(f"{port}/tcp")
    if public_ip and isinstance(mapped, list) and mapped:
        host_port = mapped[0].get("HostPort")
        if host_port:
            return f"http://{public_ip}:{host_port}"
    return None


def main() -> int:
    args = parse_args()
    try:
        config = load_config(args.config)
        env_name, _, _, ssh_cfg = resolve_env_config(config, args.env)
    except VastConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    alias = (ssh_cfg.get("alias") or f"vast-video-{env_name}").strip()
    api_dir = PROJECT_ROOT / "api"
    server_py = api_dir / "server.py"
    router_py = api_dir / "llm_router.py"
    reqs_txt = api_dir / "requirements.txt"
    run_img_py = SCRIPT_DIR / "run_image_edit.py"
    run_ltx_sh = SCRIPT_DIR / "run_ltx25.sh"
    hf_token = str(config.get("account", {}).get("hf_token") or "").strip()

    if not server_py.exists() or not reqs_txt.exists():
        print(f"Error: {server_py} or {reqs_txt} not found.", file=sys.stderr)
        return 1

    try:
        run_cmd(["ssh", alias, "mkdir -p /workspace/api /workspace/outputs/jobs"])
        run_cmd(["scp", str(server_py), f"{alias}:/workspace/api/server.py"])
        if router_py.exists():
            run_cmd(["scp", str(router_py), f"{alias}:/workspace/api/llm_router.py"])
        run_cmd(["scp", str(reqs_txt), f"{alias}:/workspace/api/requirements.txt"])
        if run_img_py.exists():
            run_cmd(["scp", str(run_img_py), f"{alias}:/workspace/run_image_edit.py"])
        if env_name == "prod" and run_ltx_sh.exists():
            run_cmd(["scp", str(run_ltx_sh), f"{alias}:/workspace/run_ltx25.sh"])

        env_parts = []
        if args.api_key:
            env_parts.append(f"VIDEO_API_KEY={shlex.quote(args.api_key)}")
        if hf_token:
            env_parts.append(f"HF_TOKEN={shlex.quote(hf_token)}")
        env_prefix = (" ".join(env_parts) + " ") if env_parts else ""

        remote_start = "\n".join(
            [
                "set -e",
                "sed -i 's/\\r$//' /workspace/api/server.py /workspace/api/llm_router.py /workspace/api/requirements.txt /workspace/run_image_edit.py /workspace/run_ltx25.sh 2>/dev/null || true",
                "chmod +x /workspace/run_image_edit.py /workspace/run_ltx25.sh 2>/dev/null || true",
                "pip install -q --no-cache-dir -r /workspace/api/requirements.txt",
                "python3 -c 'import diffusers, transformers, accelerate, PIL' 2>/dev/null || pip install -q --no-cache-dir transformers accelerate safetensors pillow sentencepiece protobuf git+https://github.com/huggingface/diffusers.git",
                "if [ -f /workspace/api/server.pid ]; then kill $(cat /workspace/api/server.pid) 2>/dev/null || true; rm -f /workspace/api/server.pid; fi",
                "python3 -c \"import os, signal, time, pathlib\npids = []\nfor p in pathlib.Path('/proc').iterdir():\n  if not p.name.isdigit(): continue\n  pid = int(p.name)\n  if pid in (os.getpid(), os.getppid()): continue\n  try: argv = p.joinpath('cmdline').read_bytes().decode(errors='ignore').split(chr(0))\n  except Exception: continue\n  if len(argv) >= 2 and argv[1].endswith('uvicorn') and 'server:app' in argv:\n    pids.append(pid)\n    try: os.kill(pid, signal.SIGTERM)\n    except Exception: pass\nfor _ in range(6):\n  pids = [pid for pid in pids if pathlib.Path(f'/proc/{pid}').exists()]\n  if not pids: break\n  time.sleep(0.5)\nfor pid in pids:\n  try: os.kill(pid, signal.SIGKILL)\n  except Exception: pass\ntime.sleep(0.5)\"",
                "cd /workspace/api",
                f"nohup env {env_prefix}uvicorn server:app --host 0.0.0.0 --port {args.port} > /workspace/api/server.log 2>&1 < /dev/null &",
                "NEW_PID=$!",
                "echo $NEW_PID > /workspace/api/server.pid",
                "sleep 3",
                "kill -0 $NEW_PID",
                f"curl -fsS http://127.0.0.1:{args.port}/health",
            ]
        )
        run_cmd(["ssh", alias, remote_start], redact=hf_token or args.api_key or None)
    except subprocess.CalledProcessError as exc:
        print(f"API deployment failed (exit code {exc.returncode}).", file=sys.stderr)
        return exc.returncode

    client = VastClient(
        api_key=config["account"]["api_key"],
        base_url=config["account"]["api_base_url"],
    )
    public_url = get_public_url(client, get_state_path(config, args.config), env_name, args.port)
    base_url = public_url or f"http://localhost:{args.port}"

    print("\n=== Video Generation REST API is LIVE! ===")
    if public_url:
        print(f"Public URL:  {public_url}")
        print(f"Swagger UI:  {public_url}/docs")
    print(f"SSH Tunnel:  ssh -N -L {args.port}:127.0.0.1:{args.port} {alias}")
    print("\n1) Submit a job:")
    print(
        f'   curl -X POST "{base_url}/jobs" -H "Content-Type: application/json" '
        '-d "{\\"model\\":\\"ltx-2.5\\",\\"prompt\\":\\"A golden retriever on a sunny beach\\",\\"negative_prompt\\":\\"blurry, low quality\\",\\"duration\\":5,\\"style\\":\\"realistic\\"}"'
    )
    print("\n2) Poll job status:")
    print(f'   curl "{base_url}/jobs/<JOB_ID>"')
    print("\n3) Download MP4 once status == completed:")
    print(f'   curl -L "{base_url}/jobs/<JOB_ID>/download" -o output.mp4')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
