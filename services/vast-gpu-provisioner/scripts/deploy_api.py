#!/usr/bin/env python3
"""Deploy and start the Video Generation REST API (port 8080) on 1 to 4 Vast.ai instances.

Auto-discovers active/running instances for the target environment (up to --max-workers,
default 4) from the Vast.ai API and local state. Optionally watches continuously so
workers are deployed as soon as they become available (e.g., 1 -> 2 -> 3 -> 4 GPUs).
"""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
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

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent

DEAD_STATES = {"destroyed", "exited", "stopped", "offline", "error"}
ACTIVE_STATES = {"running", "loading", "created", "starting"}


@dataclass(frozen=True)
class WorkerTarget:
    instance_id: int
    ssh_alias: str
    ssh_host: str | None
    ssh_port: int | None
    public_ip: str | None
    mapped_port: int | None
    gpu_name: str
    status: str

    @property
    def key(self) -> str:
        return f"{self.instance_id}:{self.ssh_host}:{self.ssh_port}"

    @property
    def ssh_destination(self) -> str:
        if self.ssh_host and self.ssh_port:
            return f"root@{self.ssh_host}"
        return self.ssh_alias

    @property
    def public_url(self) -> str | None:
        if self.public_ip and self.mapped_port:
            return f"http://{self.public_ip}:{self.mapped_port}"
        return None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Auto-detect and deploy the Video Generation REST API across 1 to 4 Vast.ai instances."
    )
    parser.add_argument("-c", "--config", default=DEFAULT_CONFIG_PATH)
    parser.add_argument("-e", "--env", default=None, help=f"dev or prod (default: {DEFAULT_ENV})")
    parser.add_argument("--port", type=int, default=8080, help="Container port (default: 8080)")
    parser.add_argument(
        "--max-workers", "--workers",
        dest="max_workers",
        type=int,
        default=4,
        help="Maximum number of instances to discover and deploy to (1 to 4; default: 4)",
    )
    parser.add_argument(
        "--api-key",
        default="",
        help="Optional Bearer token (VIDEO_API_KEY) to protect endpoints.",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Continuously poll for 1..4 available instances and deploy newly ready ones.",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=10.0,
        help="Seconds between auto-detection polls in --watch mode (default: 10)",
    )
    parser.add_argument(
        "--watch-timeout",
        type=float,
        default=0.0,
        help="Optional max seconds to watch (0 = run until interrupted or target count reached with --exit-when-full).",
    )
    parser.add_argument(
        "--exit-when-full",
        action="store_true",
        default=True,
        help="In --watch mode, exit automatically once --max-workers instances are deployed (default: True).",
    )
    parser.add_argument(
        "--keep-watching",
        action="store_false",
        dest="exit_when_full",
        help="Keep polling even after all --max-workers instances have been deployed.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-deploy even if an instance was already deployed in this process/manifest.",
    )
    parser.add_argument(
        "--reinstall-deps",
        action="store_true",
        help="Force pip install / diffusers check during deploy instead of skipping when already present.",
    )
    parser.add_argument(
        "--include-all-envs",
        action="store_true",
        help="Include active instances regardless of env/label match (up to --max-workers).",
    )
    return parser.parse_args()


def _redact_cmd(cmd: list[str], secrets: list[str]) -> str:
    rendered = " ".join(shlex.quote(part) for part in cmd)
    for secret in secrets:
        if secret:
            rendered = rendered.replace(secret, "***")
    return rendered


def run_ssh(
    target: WorkerTarget,
    remote_script: str,
    *,
    ssh_key_path: Path | None = None,
    secrets: list[str] | None = None,
    log_prefix: str = "",
) -> None:
    secret_list = [s for s in (secrets or []) if s]
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=20"]
    if ssh_key_path and ssh_key_path.exists():
        cmd.extend(["-i", str(ssh_key_path)])
    if target.ssh_host and target.ssh_port:
        cmd.extend(["-p", str(target.ssh_port), f"root@{target.ssh_host}", "bash -s"])
    else:
        cmd.extend([target.ssh_alias, "bash -s"])

    print(f"{log_prefix}+ {_redact_cmd(cmd, secret_list)} <script>", flush=True)
    lf_script_bytes = remote_script.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
    proc = subprocess.run(
        cmd,
        input=lf_script_bytes,
        capture_output=True,
        check=False,
    )
    stdout_txt = (proc.stdout or b"").decode("utf-8", errors="replace")
    stderr_txt = (proc.stderr or b"").decode("utf-8", errors="replace")
    if stdout_txt:
        for line in stdout_txt.splitlines():
            print(f"{log_prefix}{line}", flush=True)
    if proc.returncode != 0:
        err = stderr_txt.strip()
        for s in secret_list:
            err = err.replace(s, "***")
        if err:
            for line in err.splitlines():
                print(f"{log_prefix}STDERR: {line}", file=sys.stderr, flush=True)
        raise subprocess.CalledProcessError(proc.returncode, cmd, output=proc.stdout, stderr=err)


def run_scp(
    src: Path,
    target: WorkerTarget,
    remote_path: str,
    *,
    ssh_key_path: Path | None = None,
    log_prefix: str = "",
) -> None:
    cmd = ["scp", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new"]
    if ssh_key_path and ssh_key_path.exists():
        cmd.extend(["-i", str(ssh_key_path)])
    if target.ssh_host and target.ssh_port:
        cmd.extend(["-P", str(target.ssh_port), str(src), f"root@{target.ssh_host}:{remote_path}"])
    else:
        cmd.extend([str(src), f"{target.ssh_alias}:{remote_path}"])

    print(f"{log_prefix}+ {' '.join(shlex.quote(p) for p in cmd)}", flush=True)
    subprocess.run(cmd, check=True)


def _extract_mapped_port(inst: dict[str, Any], container_port: int) -> int | None:
    ports = inst.get("ports") or {}
    mapped = ports.get(f"{container_port}/tcp")
    if isinstance(mapped, list) and mapped:
        raw = mapped[0].get("HostPort")
        if raw is not None:
            try:
                return int(raw)
            except (TypeError, ValueError):
                return None
    return None


def _matches_env(inst: dict[str, Any], tracked_ids: set[int], env_name: str, base_alias: str, include_all: bool) -> bool:
    if include_all:
        return True
    iid = int(inst.get("id") or 0)
    if iid in tracked_ids:
        return True
    label = str(inst.get("label") or "").lower()
    alias = str(inst.get("ssh_alias") or "").lower()
    env_l = env_name.lower()
    return (
        env_l in label
        or base_alias.lower() in label
        or base_alias.lower() in alias
        or (env_l == "prod" and "5090" in str(inst.get("gpu_name") or "").lower())
    )


def discover_targets(
    client: VastClient,
    state_path: Path,
    env_name: str,
    base_alias: str,
    container_port: int,
    max_workers: int,
    include_all_envs: bool,
) -> list[WorkerTarget]:
    """Constantly discover 1..max_workers active instances from Vast.ai API + local state."""
    tracked = load_state(state_path)
    tracked_by_id: dict[int, dict[str, Any]] = {}
    for item in tracked:
        if item.get("env") == env_name or include_all_envs:
            try:
                tracked_by_id[int(item["id"])] = item
            except (KeyError, TypeError, ValueError):
                continue

    live_instances: list[dict[str, Any]] = []
    try:
        live_instances = client.list_instances()
    except VastAPIError:
        live_instances = []

    by_id: dict[int, dict[str, Any]] = {}
    for inst in live_instances:
        try:
            iid = int(inst.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if not iid:
            continue
        status = str(inst.get("actual_status") or inst.get("cur_state") or "").lower()
        if status in DEAD_STATES:
            continue
        if _matches_env(inst, set(tracked_by_id.keys()), env_name, base_alias, include_all_envs):
            by_id[iid] = {**tracked_by_id.get(iid, {}), **inst}

    # Fallback to tracked state if live API returned empty
    if not by_id:
        for iid, item in tracked_by_id.items():
            status = str(item.get("actual_status") or item.get("cur_state") or "running").lower()
            if status not in DEAD_STATES:
                by_id[iid] = item

    # Deterministic ordering: running first, then by instance ID
    ordered = sorted(
        by_id.values(),
        key=lambda d: (
            0 if str(d.get("actual_status") or d.get("cur_state") or "").lower() == "running" else 1,
            int(d.get("id") or 0),
        ),
    )[:max_workers]

    targets: list[WorkerTarget] = []
    for idx, inst in enumerate(ordered):
        iid = int(inst["id"])
        host = inst.get("ssh_host")
        raw_port = inst.get("ssh_port")
        port: int | None = None
        if raw_port is not None:
            try:
                port = int(raw_port)
            except (TypeError, ValueError):
                port = None
        alias = str(inst.get("ssh_alias") or (base_alias if idx == 0 else f"{base_alias}-w{idx}")).strip()
        targets.append(
            WorkerTarget(
                instance_id=iid,
                ssh_alias=alias,
                ssh_host=str(host) if host else None,
                ssh_port=port,
                public_ip=str(inst["public_ipaddr"]) if inst.get("public_ipaddr") else None,
                mapped_port=_extract_mapped_port(inst, container_port),
                gpu_name=str(inst.get("gpu_name") or "GPU"),
                status=str(inst.get("actual_status") or inst.get("cur_state") or "unknown").lower(),
            )
        )
    return targets


def deploy_to_target(
    target: WorkerTarget,
    *,
    env_name: str,
    port: int,
    api_key: str,
    hf_token: str,
    reinstall_deps: bool,
    ssh_key_path: Path | None,
    files: dict[str, Path],
) -> dict[str, Any]:
    prefix = f"[w:{target.instance_id} {target.gpu_name}] "
    if target.status != "running" or not (target.ssh_host and target.ssh_port):
        raise RuntimeError(f"Instance {target.instance_id} not ready yet (status={target.status})")

    remote_paths = [
        "/workspace/api/server.py",
        "/workspace/api/llm_router.py",
        "/workspace/api/requirements.txt",
        "/workspace/run_image_edit.py",
        "/workspace/idle_watchdog.sh",
        "/workspace/run_ltx25.sh",
        "/workspace/ltx_daemon.py",
    ]
    run_ssh(
        target,
        "set -e && mkdir -p /workspace/api /workspace/outputs/jobs",
        ssh_key_path=ssh_key_path,
        log_prefix=prefix,
    )

    for key, remote_dest in [
        ("server_py", "/workspace/api/server.py"),
        ("router_py", "/workspace/api/llm_router.py"),
        ("reqs_txt", "/workspace/api/requirements.txt"),
        ("run_img_py", "/workspace/run_image_edit.py"),
        ("watchdog_sh", "/workspace/idle_watchdog.sh"),
    ]:
        src = files.get(key)
        if src and src.exists():
            run_scp(src, target, remote_dest, ssh_key_path=ssh_key_path, log_prefix=prefix)

    if env_name == "prod":
        for key, remote_dest in [
            ("run_ltx_sh", "/workspace/run_ltx25.sh"),
            ("ltx_daemon_py", "/workspace/ltx_daemon.py"),
        ]:
            src = files.get(key)
            if src and src.exists():
                run_scp(src, target, remote_dest, ssh_key_path=ssh_key_path, log_prefix=prefix)

    env_lines = [f"PORT={port}"]
    if api_key:
        env_lines.append(f"VIDEO_API_KEY={shlex.quote(api_key)}")
    if hf_token:
        env_lines.append(f"HF_TOKEN={shlex.quote(hf_token)}")
    env_file_b64 = json.dumps("\n".join(env_lines) + "\n")

    install_block = (
        "pip install -q --no-cache-dir -r /workspace/api/requirements.txt\n"
        "python3 -c 'import diffusers, transformers, accelerate, PIL' 2>/dev/null || "
        "pip install -q --no-cache-dir transformers accelerate safetensors pillow sentencepiece protobuf "
        "git+https://github.com/huggingface/diffusers.git"
        if reinstall_deps
        else (
            "python3 -c 'import fastapi, uvicorn, diffusers, transformers, accelerate, PIL' 2>/dev/null || "
            "pip install -q --no-cache-dir -r /workspace/api/requirements.txt"
        )
    )

    remote_script = f"""set -euo pipefail
sed -i 's/\\r$//' {' '.join(remote_paths)} 2>/dev/null || true
chmod +x /workspace/run_image_edit.py /workspace/run_ltx25.sh /workspace/ltx_daemon.py /workspace/idle_watchdog.sh 2>/dev/null || true

python3 - <<'PY'
import json, pathlib
env_path = pathlib.Path('/workspace/api/.env')
env_path.write_text(json.loads({env_file_b64!r}), encoding='utf-8')
env_path.chmod(0o600)
PY

{install_block}

if [ -f /workspace/api/server.pid ]; then
  OLD_PID=$(cat /workspace/api/server.pid 2>/dev/null || true)
  if [ -n "$OLD_PID" ]; then kill "$OLD_PID" 2>/dev/null || true; fi
  rm -f /workspace/api/server.pid
fi

python3 - <<'PY'
import os, pathlib, signal, time
pids = []
for p in pathlib.Path('/proc').iterdir():
    if not p.name.isdigit():
        continue
    pid = int(p.name)
    if pid in (os.getpid(), os.getppid()):
        continue
    try:
        cmd = ' '.join(p.joinpath('cmdline').read_bytes().decode(errors='ignore').split(chr(0)))
    except Exception:
        continue
    if ('uvicorn' in cmd and 'server:app' in cmd) or ('ltx_daemon.py' in cmd):
        pids.append(pid)
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
for _ in range(10):
    pids = [pid for pid in pids if pathlib.Path(f'/proc/{{pid}}').exists()]
    if not pids:
        break
    time.sleep(0.5)
for pid in pids:
    try:
        os.kill(pid, signal.SIGKILL)
    except Exception:
        pass
PY

cd /workspace/api
if [ -f /workspace/api/.env ]; then
  python3 - <<'PY'
import os, pathlib, shlex
for raw in pathlib.Path('/workspace/api/.env').read_text(encoding='utf-8').splitlines():
    line = raw.strip()
    if not line or line.startswith('#') or '=' not in line:
        continue
    k, v = line.split('=', 1)
    k = k.strip()
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        if v[0] == "'":
            v = v[1:-1]
        else:
            v = shlex.split(v)[0] if v else ''
    os.environ[k] = v
PY
  set -a
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      ''|'#'*) continue ;;
      *=*)
        key="${{line%%=*}}"
        val="${{line#*=}}"
        eval "export ${{key}}=${{val}}"
        ;;
    esac
  done < /workspace/api/.env
  set +a
fi

nohup uvicorn server:app --host 0.0.0.0 --port {port} > /workspace/api/server.log 2>&1 < /dev/null &
NEW_PID=$!
echo "$NEW_PID" > /workspace/api/server.pid

for i in $(seq 1 20); do
  if curl -fsS "http://127.0.0.1:{port}/health" >/dev/null 2>&1; then
    echo "HEALTH_OK pid=$NEW_PID"
    exit 0
  fi
  kill -0 "$NEW_PID"
  sleep 1
done
echo "Health check timed out" >&2
exit 1
"""

    run_ssh(
        target,
        remote_script,
        ssh_key_path=ssh_key_path,
        secrets=[api_key, hf_token],
        log_prefix=prefix,
    )
    return {
        "instance_id": target.instance_id,
        "gpu_name": target.gpu_name,
        "ssh": f"ssh -p {target.ssh_port} root@{target.ssh_host}",
        "public_url": target.public_url,
    }


def main() -> int:
    args = parse_args()
    max_workers = max(1, min(4, int(args.max_workers)))

    try:
        config = load_config(args.config)
        env_name, _, _, ssh_cfg = resolve_env_config(config, args.env)
    except VastConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    base_alias = (ssh_cfg.get("alias") or f"vast-video-{env_name}").strip()
    raw_key = ssh_cfg.get("private_key_path")
    ssh_key_path = Path(raw_key).expanduser() if raw_key else None

    api_dir = PROJECT_ROOT / "api"
    files = {
        "server_py": api_dir / "server.py",
        "router_py": api_dir / "llm_router.py",
        "reqs_txt": api_dir / "requirements.txt",
        "run_img_py": SCRIPT_DIR / "run_image_edit.py",
        "watchdog_sh": SCRIPT_DIR / "idle_watchdog.sh",
        "run_ltx_sh": SCRIPT_DIR / "run_ltx25.sh",
        "ltx_daemon_py": SCRIPT_DIR / "ltx_daemon.py",
    }
    if not files["server_py"].exists() or not files["reqs_txt"].exists():
        print(f"Error: {files['server_py']} or {files['reqs_txt']} not found.", file=sys.stderr)
        return 1

    hf_token = str(config.get("account", {}).get("hf_token") or "").strip()
    client = VastClient(
        api_key=config["account"]["api_key"],
        base_url=config["account"]["api_base_url"],
    )
    state_path = get_state_path(config, args.config)

    deployed_keys: set[str] = set()
    deployed_results: dict[int, dict[str, Any]] = {}
    lock = threading.Lock()
    start_ts = time.monotonic()

    def run_pass() -> list[dict[str, Any]]:
        targets = discover_targets(
            client=client,
            state_path=state_path,
            env_name=env_name,
            base_alias=base_alias,
            container_port=args.port,
            max_workers=max_workers,
            include_all_envs=args.include_all_envs,
        )
        ready = [t for t in targets if t.status == "running" and t.ssh_host and t.ssh_port]
        pending = [
            t for t in ready
            if args.force or t.key not in deployed_keys
        ]
        print(
            f"[auto-detect] found {len(targets)}/{max_workers} active instance(s), "
            f"{len(ready)} ready, {len(pending)} to deploy.",
            flush=True,
        )
        if not pending:
            return []

        pass_results: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=min(4, len(pending))) as pool:
            future_map = {
                pool.submit(
                    deploy_to_target,
                    t,
                    env_name=env_name,
                    port=args.port,
                    api_key=args.api_key,
                    hf_token=hf_token,
                    reinstall_deps=args.reinstall_deps,
                    ssh_key_path=ssh_key_path,
                    files=files,
                ): t
                for t in pending
            }
            for fut in as_completed(future_map):
                t = future_map[fut]
                try:
                    res = fut.result()
                    with lock:
                        deployed_keys.add(t.key)
                        deployed_results[t.instance_id] = res
                    pass_results.append(res)
                except Exception as exc:
                    print(f"[w:{t.instance_id}] deploy failed: {exc}", file=sys.stderr, flush=True)
        return pass_results

    try:
        if not args.watch:
            run_pass()
        else:
            print(
                f"Watching for 1..{max_workers} '{env_name}' instances every {args.poll_interval}s "
                f"(Ctrl+C to stop)..."
            )
            while True:
                run_pass()
                if args.exit_when_full and len(deployed_results) >= max_workers:
                    break
                if args.watch_timeout > 0 and (time.monotonic() - start_ts) >= args.watch_timeout:
                    break
                time.sleep(max(1.0, args.poll_interval))
    except KeyboardInterrupt:
        print("\nStopped watching.")

    if not deployed_results:
        print("No instances were deployed.", file=sys.stderr)
        return 1

    print(f"\n=== Video Generation REST API LIVE on {len(deployed_results)}/{max_workers} worker(s) ===")
    try:
        from vast_client import get_state_path, record_instance  # noqa: E402
        st_path = get_state_path(config, args.config)
    except Exception:
        st_path = None
        record_instance = None  # type: ignore[assignment]
    for iid in sorted(deployed_results):
        info = deployed_results[iid]
        print(f"  - Instance {iid} ({info['gpu_name']}): {info['ssh']}" + (f" | {info['public_url']}" if info["public_url"] else ""))
        if st_path and record_instance and info.get("public_url"):
            try:
                record_instance(st_path, {
                    "id": iid,
                    "instance_id": iid,
                    "env": env_name,
                    "gpu_name": str(info.get("gpu_name") or "RTX 5090"),
                    "public_url": str(info["public_url"]).rstrip("/"),
                    "api_url": str(info["public_url"]).rstrip("/"),
                })
            except Exception:
                pass
    print(f"Workers JSON: {json.dumps([deployed_results[k] for k in sorted(deployed_results)])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())