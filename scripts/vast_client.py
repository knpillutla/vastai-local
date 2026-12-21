"""Shared Vast.ai REST API client, config loader, and local state manager.

Uses only the Python 3.11+ standard library (no third-party packages required).
"""

from __future__ import annotations

import json
import os
import time
import tomllib
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_API_BASE_URL = "https://console.vast.ai/api/v0"
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.toml"
DEFAULT_STATE_FILE = ".vast_instance_state.json"
DEFAULT_ENV = "dev"


class VastConfigError(RuntimeError):
    """Raised when configuration is missing or invalid."""


class VastAPIError(RuntimeError):
    """Raised when the Vast.ai API returns an error response."""

    def __init__(self, message: str, status_code: int | None = None, body: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


def load_config(config_path: str | Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """Load TOML configuration and validate required account settings."""
    path = Path(config_path)
    if not path.exists():
        raise VastConfigError(
            f"Config file not found: {path.resolve()}\n"
            f"Copy 'config.example.toml' to '{path.name}' and set your Vast.ai API key."
        )

    with path.open("rb") as f:
        config = tomllib.load(f)

    account = config.setdefault("account", {})
    api_key = (account.get("api_key") or "").strip()
    if not api_key or api_key == "YOUR_VAST_AI_API_KEY":
        api_key = os.environ.get("VAST_API_KEY", "").strip()

    if not api_key:
        raise VastConfigError(
            "Vast.ai API key is not configured. Set 'account.api_key' in your config file "
            "or export the VAST_API_KEY environment variable."
        )

    account["api_key"] = api_key
    account.setdefault("api_base_url", DEFAULT_API_BASE_URL)
    config.setdefault("search", {})
    config.setdefault("instance", {})
    config.setdefault("ssh", {})
    config.setdefault("state", {})
    config["state"].setdefault("state_file", DEFAULT_STATE_FILE)
    return config


def resolve_env_config(
    config: dict[str, Any],
    env_name: str | None = None,
) -> tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Resolve (env_name, search_cfg, instance_cfg, ssh_cfg) for the requested environment.

    Supports multi-environment configs under `[env.<name>.search|instance|ssh]` as well as
    legacy flat `[search]`, `[instance]`, `[ssh]` sections.
    """
    default_env = (config.get("defaults", {}).get("env") or DEFAULT_ENV).strip()
    selected = (env_name or default_env).strip()

    envs = config.get("env")
    if isinstance(envs, dict) and envs:
        if selected not in envs:
            available = ", ".join(sorted(envs.keys()))
            raise VastConfigError(
                f"Unknown environment '{selected}'. Available environments in config: {available}"
            )
        env_block = envs[selected]
        search_cfg = {**config.get("search", {}), **env_block.get("search", {})}
        instance_cfg = {**config.get("instance", {}), **env_block.get("instance", {})}
        ssh_cfg = {**config.get("ssh", {}), **env_block.get("ssh", {})}
        return selected, search_cfg, instance_cfg, ssh_cfg

    return selected, dict(config.get("search", {})), dict(config.get("instance", {})), dict(config.get("ssh", {}))


def resolve_docker_image(config: dict[str, Any], env_name: str, tag_override: str | None = None) -> str:
    """Resolve the full custom Docker image reference for an environment from [docker] config."""
    docker_cfg = config.get("docker", {})
    registry = (docker_cfg.get("registry") or "docker.io").strip().rstrip("/")
    username = (docker_cfg.get("username") or "").strip()
    if not username or username == "YOUR_DOCKER_USERNAME":
        raise VastConfigError(
            "Docker username is not configured. Set 'docker.username' in config.toml "
            "(e.g. your Docker Hub or GitHub Container Registry username)."
        )

    image_key = f"{env_name}_image"
    image_name = (docker_cfg.get(image_key) or f"vast-video-{env_name}:cu128").strip()
    if tag_override:
        base_repo = image_name.split(":", 1)[0]
        image_name = f"{base_repo}:{tag_override.strip()}"

    if registry in {"docker.io", "index.docker.io", ""}:
        return f"{username}/{image_name}"
    return f"{registry}/{username}/{image_name}"


def get_state_path(config: dict[str, Any], config_path: str | Path = DEFAULT_CONFIG_PATH) -> Path:
    """Resolve the state file path relative to the config file directory if not absolute."""
    raw = config.get("state", {}).get("state_file", DEFAULT_STATE_FILE)
    state_path = Path(raw).expanduser()
    if not state_path.is_absolute():
        state_path = Path(config_path).resolve().parent / state_path
    return state_path


def load_state(state_path: Path) -> list[dict[str, Any]]:
    """Load tracked instances from the local JSON state file."""
    if not state_path.exists():
        return []
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("instances"), list):
            return data["instances"]
    except (json.JSONDecodeError, OSError):
        pass
    return []


def save_state(state_path: Path, instances: list[dict[str, Any]]) -> None:
    """Persist tracked instances to the local JSON state file."""
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "instances": instances,
    }
    state_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def record_instance(state_path: Path, entry: dict[str, Any]) -> None:
    """Add or update an instance entry in the local state file."""
    instances = [item for item in load_state(state_path) if item.get("id") != entry.get("id")]
    instances.append(entry)
    save_state(state_path, instances)


def remove_instances_from_state(state_path: Path, instance_ids: set[int]) -> None:
    """Remove destroyed instance IDs from the local state file."""
    remaining = [item for item in load_state(state_path) if item.get("id") not in instance_ids]
    save_state(state_path, remaining)


class VastClient:
    """Minimal REST client for the Vast.ai v0 API."""

    def __init__(self, api_key: str, base_url: str = DEFAULT_API_BASE_URL, timeout: int = 30):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _v1_base_url(self) -> str:
        if self.base_url.endswith("/api/v0"):
            return self.base_url[:-len("/api/v0")] + "/api/v1"
        return self.base_url

    def _request(
        self,
        method: str,
        endpoint: str,
        payload: dict[str, Any] | None = None,
        *,
        use_v1: bool = False,
    ) -> Any:
        base = self._v1_base_url() if use_v1 else self.base_url
        url = f"{base}/{endpoint.lstrip('/')}"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "User-Agent": "vast-ai-setup-scripts/1.0",
        }
        data: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")

        req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise VastAPIError(
                f"Vast.ai API {method.upper()} {endpoint} failed with HTTP {exc.code}: {err_body}",
                status_code=exc.code,
                body=err_body,
            ) from exc
        except urllib.error.URLError as exc:
            raise VastAPIError(
                f"Network error calling Vast.ai API ({method.upper()} {endpoint}): {exc.reason}"
            ) from exc

    def search_offers(self, search_cfg: dict[str, Any]) -> list[dict[str, Any]]:
        """Search available GPU offers matching config criteria, sorted by lowest $/hr."""
        requested_limit = int(search_cfg.get("limit", 20))
        has_country_filter = bool(search_cfg.get("countries")) or bool(search_cfg.get("exclude_countries"))
        query: dict[str, Any] = {
            "rentable": {"eq": True},
            "rented": {"eq": False},
            "external": {"eq": False},
            "order": [["dph_total", "asc"]],
            "type": search_cfg.get("offer_type", "on-demand"),
            "limit": max(requested_limit, 200) if has_country_filter else requested_limit,
        }

        if search_cfg.get("verified_only", True):
            query["verified"] = {"eq": True}

        machine_id = search_cfg.get("machine_id")
        if machine_id and int(machine_id) > 0:
            query["machine_id"] = {"eq": int(machine_id)}

        gpu_name = (search_cfg.get("gpu_name") or "").strip()
        if gpu_name:
            query["gpu_name"] = {"eq": gpu_name}

        num_gpus = search_cfg.get("num_gpus")
        if num_gpus:
            query["num_gpus"] = {"eq": int(num_gpus)}

        min_gpu_ram_gb = search_cfg.get("min_gpu_ram_gb")
        if min_gpu_ram_gb:
            # Vast.ai reports gpu_ram in MiB (e.g. ~16311 for 16GB cards), so use 1000 MB/GB
            query["gpu_ram"] = {"gte": int(float(min_gpu_ram_gb) * 1000)}

        min_cpu_ram_gb = search_cfg.get("min_cpu_ram_gb")
        if min_cpu_ram_gb:
            # Vast.ai reports cpu_ram in MiB
            query["cpu_ram"] = {"gte": int(float(min_cpu_ram_gb) * 1000)}

        max_dph = search_cfg.get("max_dph")
        if max_dph is not None and float(max_dph) > 0:
            query["dph_total"] = {"lte": float(max_dph)}

        min_disk_gb = search_cfg.get("min_disk_gb")
        if min_disk_gb:
            query["disk_space"] = {"gte": float(min_disk_gb)}
            query["allocated_storage"] = float(min_disk_gb)

        min_reliability = search_cfg.get("min_reliability")
        if min_reliability:
            query["reliability2"] = {"gte": float(min_reliability)}

        min_inet_down = search_cfg.get("min_inet_down_mbps")
        if min_inet_down:
            query["inet_down"] = {"gte": float(min_inet_down)}

        min_inet_up = search_cfg.get("min_inet_up_mbps")
        if min_inet_up:
            query["inet_up"] = {"gte": float(min_inet_up)}

        min_cuda = search_cfg.get("min_cuda_version")
        if min_cuda and float(min_cuda) > 0:
            query["cuda_max_good"] = {"gte": float(min_cuda)}

        min_direct_ports = search_cfg.get("min_direct_ports")
        if min_direct_ports and int(min_direct_ports) > 0:
            query["direct_port_count"] = {"gte": int(min_direct_ports)}

        if search_cfg.get("static_ip_only", False):
            query["static_ip"] = {"eq": True}

        if search_cfg.get("datacenter_only", False):
            query["datacenter"] = {"eq": True}

        result = self._request("POST", "/bundles/", payload=query)
        offers = result.get("offers", []) if isinstance(result, dict) else []

        countries = search_cfg.get("countries")
        if isinstance(countries, list) and countries:
            allowed = {str(c).strip().upper() for c in countries if str(c).strip()}
            offers = [
                offer
                for offer in offers
                if any(p.strip().upper() in allowed for p in str(offer.get("geolocation") or "").split(","))
            ]

        exclude_countries = search_cfg.get("exclude_countries")
        if isinstance(exclude_countries, list) and exclude_countries:
            blocked = {str(c).strip().upper() for c in exclude_countries if str(c).strip()}
            offers = [
                offer
                for offer in offers
                if not any(p.strip().upper() in blocked for p in str(offer.get("geolocation") or "").split(","))
            ]

        return offers[:requested_limit]

    def create_instance(self, offer_id: int, instance_cfg: dict[str, Any]) -> dict[str, Any]:
        """Rent an offer and create an instance."""
        payload: dict[str, Any] = {
            "client_id": "me",
            "image": instance_cfg.get("image", "pytorch/pytorch:latest"),
            "disk": float(instance_cfg.get("disk_gb", 40)),
            "runtype": instance_cfg.get("runtype", "ssh"),
        }

        label = (instance_cfg.get("label") or "").strip()
        if label:
            payload["label"] = label

        onstart = (instance_cfg.get("onstart") or "").strip()
        env = dict(instance_cfg.get("env") or {})
        idle_minutes = instance_cfg.get("idle_auto_destroy_minutes", 60)
        if idle_minutes and int(idle_minutes) > 0:
            env.setdefault("IDLE_TIMEOUT_MINUTES", str(int(idle_minutes)))
            env.setdefault("VAST_API_KEY", self.api_key)
            watchdog_cmd = (
                "if [ -x /workspace/idle_watchdog.sh ]; then "
                "nohup bash /workspace/idle_watchdog.sh >/dev/null 2>&1 </dev/null & fi"
            )
            onstart = f"{watchdog_cmd}; {onstart}" if onstart else watchdog_cmd

        ollama_start_cmd = (
            "if command -v ollama >/dev/null 2>&1; then "
            "mkdir -p /workspace/models/ollama && "
            "nohup env OLLAMA_MODELS=/workspace/models/ollama ollama serve "
            ">/workspace/ollama.log 2>&1 </dev/null & fi"
        )
        api_start_cmd = (
            "if [ -f /workspace/api/server.py ]; then "
            "cd /workspace/api && nohup uvicorn server:app --host 0.0.0.0 --port 8080 "
            ">/workspace/api/server.log 2>&1 </dev/null & echo $! > /workspace/api/server.pid; fi"
        )
        boot_cmds = f"{ollama_start_cmd}; {api_start_cmd}"
        onstart = f"{boot_cmds}; {onstart}" if onstart else boot_cmds

        if onstart:
            payload["onstart"] = onstart

        if env:
            payload["env"] = env

        template_hash_id = (instance_cfg.get("template_hash_id") or "").strip()
        if template_hash_id:
            payload["template_hash_id"] = template_hash_id

        result = self._request("PUT", f"/asks/{offer_id}/", payload=payload)
        if not isinstance(result, dict) or not result.get("success", True):
            raise VastAPIError(f"Failed to create instance from offer {offer_id}: {result}")
        return result

    def attach_ssh_key(self, instance_id: int, ssh_public_key: str) -> dict[str, Any]:
        """Attach an SSH public key to an instance."""
        return self._request("POST", f"/instances/{instance_id}/ssh/", payload={"ssh_key": ssh_public_key.strip()})

    def list_instances(self) -> list[dict[str, Any]]:
        """List all instances belonging to the account (uses Vast.ai /api/v1/instances/)."""
        result = self._request("GET", "/instances/", use_v1=True)
        if isinstance(result, dict) and isinstance(result.get("instances"), list):
            return result["instances"]
        if isinstance(result, list):
            return result
        return []

    def get_instance(self, instance_id: int) -> dict[str, Any] | None:
        """Retrieve a single instance's details by ID."""
        try:
            result = self._request("GET", f"/instances/{instance_id}/")
            if isinstance(result, dict):
                if isinstance(result.get("instances"), dict):
                    return result["instances"]
                if result.get("id") == instance_id:
                    return result
        except VastAPIError:
            pass

        for inst in self.list_instances():
            if inst.get("id") == instance_id:
                return inst
        return None

    def destroy_instance(self, instance_id: int) -> dict[str, Any]:
        """Permanently destroy an instance."""
        return self._request("DELETE", f"/instances/{instance_id}/")

    def wait_for_instance_ready(
        self,
        instance_id: int,
        timeout_seconds: int = 300,
        poll_interval_seconds: int = 5,
    ) -> dict[str, Any]:
        """Poll until the instance reaches 'running' status (or timeout expires)."""
        deadline = time.monotonic() + timeout_seconds
        last_status = "unknown"

        while time.monotonic() < deadline:
            inst = self.get_instance(instance_id)
            if inst:
                actual = inst.get("actual_status")
                status = actual or "loading"
                if status != last_status:
                    print(f"  Instance {instance_id} status: {status}")
                    last_status = status

                if actual == "running" and inst.get("ssh_host") and inst.get("ssh_port"):
                    return inst
                if actual in {"exited", "error", "destroyed"} or inst.get("intended_status") == "stopped":
                    raise VastAPIError(
                        f"Instance {instance_id} stopped or failed (actual={actual}, intended={inst.get('intended_status')}): "
                        f"{inst.get('status_msg', '')}"
                    )
            time.sleep(poll_interval_seconds)

        raise TimeoutError(
            f"Timed out after {timeout_seconds}s waiting for instance {instance_id} "
            f"(last status: {last_status})."
        )


def format_ssh_command(inst: dict[str, Any]) -> str | None:
    """Return a ready-to-run SSH command if host and port are present."""
    host = inst.get("ssh_host")
    port = inst.get("ssh_port")
    if host and port:
        return f"ssh -p {port} root@{host}"
    return None
