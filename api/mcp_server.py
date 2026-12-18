#!/usr/bin/env python3
"""Zero-dependency Stdio MCP Server for Vast.ai Cinema Studio & Video Generation API.

Exposes the entire Cinema Studio pipeline (Concept -> Screenplay -> Cinematography -> Storyboard,
Long-Form Per-Scene Chunking, Suno Lyrics, Local GPU Image Editing, and LTX-2.5 Video Jobs)
as native Antigravity MCP tools.

Automatically discovers the active Vast.ai instance public URL from `config.toml` + state file
on every call (or uses VAST_STUDIO_API_URL env var if set).
"""

from __future__ import annotations

import json
import os
import random
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

API_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = API_DIR.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
sys.path.insert(0, str(API_DIR))

from test_api_client import discover_api_url  # noqa: E402
from vast_client import DEFAULT_CONFIG_PATH  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "vast-cinema-studio", "version": "1.1.0"}

SUPPORTED_STYLES = [
    "none",
    "realistic",
    "imax_cinema",
    "mythological_realism",
    "tollywood_cinema",
    "psytrance_concert",
    "anime",
    "cartoon",
    "3d_pixar",
    "claymation",
    "cyberpunk_scifi",
    "watercolor",
    "noir",
    "product_commercial",
]

STYLE_SCHEMA = {
    "type": "string",
    "enum": SUPPORTED_STYLES,
    "default": "realistic",
    "description": "Visual style preset (use 'none' when anchoring directly on a styled keyframe image).",
}


def _get_base_url(env_name: str = "prod") -> str:
    override = os.environ.get("VAST_STUDIO_API_URL", "").strip()
    if override:
        return override.rstrip("/")
    cfg_path = os.environ.get("VAST_CONFIG_PATH", str(DEFAULT_CONFIG_PATH))
    return discover_api_url(cfg_path, env_name, 8080).rstrip("/")


def _api_key() -> str:
    return os.environ.get("VIDEO_API_KEY", "").strip()


def _http_json(method: str, url: str, payload: dict | None = None, timeout: int = 600) -> Any:
    headers = {"Accept": "application/json"}
    key = _api_key()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {body[:1000]}") from exc


def _http_multipart(
    url: str,
    fields: dict[str, str],
    files: list[tuple[str, Path]],
    timeout: int = 600,
) -> bytes:
    boundary = f"----McpVastBoundary{random.randint(100000, 999999)}"
    body = bytearray()
    for name, val in fields.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n'.encode())
    for field_name, fpath in files:
        if not fpath.exists():
            raise FileNotFoundError(f"File not found: {fpath}")
        ext = fpath.suffix.lower()
        mime = (
            "image/jpeg"
            if ext in {".jpg", ".jpeg"}
            else "image/png"
            if ext == ".png"
            else "audio/mpeg"
            if ext == ".mp3"
            else "audio/wav"
            if ext == ".wav"
            else "application/octet-stream"
        )
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(
            f'Content-Disposition: form-data; name="{field_name}"; filename="{fpath.name}"\r\n'
            f"Content-Type: {mime}\r\n\r\n".encode()
        )
        body.extend(fpath.read_bytes())
        body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())

    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    key = _api_key()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=bytes(body), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        err = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {err[:1000]}") from exc


TOOLS: list[dict[str, Any]] = [
    {
        "name": "studio_health",
        "description": "Check live Vast.ai Cinema Studio API health, queue size, installed local Ollama LLM models, and supported styles/models.",
        "inputSchema": {
            "type": "object",
            "properties": {"env": {"type": "string", "default": "prod"}},
        },
    },
    {
        "name": "studio_styles",
        "description": "List all supported visual styles (realistic, imax_cinema, mythological_realism, tollywood_cinema, psytrance_concert, anime, cartoon, 3d_pixar, claymation, cyberpunk_scifi, watercolor, noir, product_commercial, none), video models, image models, video types, and aspect formats.",
        "inputSchema": {
            "type": "object",
            "properties": {"env": {"type": "string", "default": "prod"}},
        },
    },
    {
        "name": "studio_concept",
        "description": "Stage 1: Generate master Concept & Story Bible (logline, story_arc, scene_outline, world_and_palette, plain-studio character turnarounds) from a theme/genre or existing script.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "theme": {"type": "string"},
                "video_type": {"type": "string", "default": "shortfilm"},
                "genre": {"type": "string", "default": ""},
                "language": {"type": "string", "default": ""},
                "video_format": {"type": "string", "enum": ["long", "short"], "default": "long"},
                "total_duration": {"type": "integer"},
                "existing_script": {"type": "string", "default": ""},
                "model": {"type": "string"},
            },
            "required": ["theme"],
        },
    },
    {
        "name": "studio_screenplay",
        "description": "Stage 2: Write scene-by-scene screenplay (1 vs multiple shots/scene) + authentic spoken dialogue (native+Romanized) or Suno-ready lyrics. Auto-routes Indian languages to Sarvam.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "concept": {"type": "object"},
                "language": {"type": "string", "default": ""},
                "video_type": {"type": "string", "default": "shortfilm"},
                "total_duration": {"type": "integer"},
                "model": {"type": "string"},
            },
            "required": ["concept"],
        },
    },
    {
        "name": "studio_cinematography",
        "description": "Stage 3: Direct shot-by-shot camera angles/moves (<=45 deg arcs, face-visible), actor blocking, dance choreography, or concert light choreography. Auto-routes to Gemma 4.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "concept": {"type": "object"},
                "screenplay": {"type": "object"},
                "video_type": {"type": "string", "default": "shortfilm"},
                "style": STYLE_SCHEMA,
                "video_format": {"type": "string", "enum": ["long", "short"], "default": "long"},
                "model": {"type": "string"},
            },
            "required": ["concept", "screenplay"],
        },
    },
    {
        "name": "studio_storyboard",
        "description": "Stage 4: Compile Concept + Screenplay + Cinematography into render-ready storyboard.json for FLUX/Qwen keyframes and LTX-2.5 video rendering.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "concept": {"type": "object"},
                "screenplay": {"type": "object"},
                "cinematography": {"type": "object"},
                "style": STYLE_SCHEMA,
                "video_format": {"type": "string", "enum": ["long", "short"], "default": "long"},
                "model": {"type": "string"},
            },
            "required": ["concept", "screenplay", "cinematography"],
        },
    },
    {
        "name": "studio_produce",
        "description": "All-in-one master pipeline for shorts, skits, and music videos (<= 4 min): runs Concept -> Screenplay -> Cinematography -> Storyboard and returns one JSON bundle.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "theme": {"type": "string"},
                "video_type": {"type": "string", "default": "shortfilm"},
                "genre": {"type": "string", "default": ""},
                "style": STYLE_SCHEMA,
                "language": {"type": "string", "default": ""},
                "video_format": {"type": "string", "enum": ["long", "short"], "default": "long"},
                "total_duration": {"type": "integer"},
                "existing_script": {"type": "string", "default": ""},
            },
            "required": ["theme"],
        },
    },
    {
        "name": "studio_scene_chunk",
        "description": "Run Screenplay -> Cinematography -> Storyboard for ONE scene from concept.scene_outline (for long-form episodes/movies) with continuity recaps & outfits.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "concept": {"type": "object"},
                "scene_outline_item": {"type": "object"},
                "previous_scene_summary": {"type": "string", "default": ""},
                "previous_outfits": {"type": "string", "default": ""},
                "video_type": {"type": "string", "default": "shortfilm"},
                "style": STYLE_SCHEMA,
                "language": {"type": "string", "default": ""},
                "video_format": {"type": "string", "enum": ["long", "short"], "default": "long"},
            },
            "required": ["concept", "scene_outline_item"],
        },
    },
    {
        "name": "studio_start_project",
        "description": "Start an async long-form project (30-min episode or 3-hour movie): generates Concept Bible once, then chunks every scene in background.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "theme": {"type": "string"},
                "video_type": {"type": "string", "default": "movie"},
                "genre": {"type": "string", "default": ""},
                "style": STYLE_SCHEMA,
                "language": {"type": "string", "default": ""},
                "video_format": {"type": "string", "enum": ["long", "short"], "default": "long"},
                "total_duration": {"type": "integer", "default": 1800},
                "existing_script": {"type": "string", "default": ""},
            },
            "required": ["theme"],
        },
    },
    {
        "name": "studio_get_project",
        "description": "Poll an async long-form project's progress, Concept Bible, and list of ready scene numbers.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_id": {"type": "string"}},
            "required": ["project_id"],
        },
    },
    {
        "name": "studio_get_project_scene",
        "description": "Fetch one completed scene's full JSON (screenplay, cinematography, storyboard) from a long-form project.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "scene_number": {"type": "integer"},
            },
            "required": ["project_id", "scene_number"],
        },
    },
    {
        "name": "director_lyrics",
        "description": "Generate Suno-ready & LTX-2.5-ready song lyrics (native + Romanized + style prompt + BPM + sections) via local Ollama.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "theme": {"type": "string"},
                "language": {"type": "string", "default": ""},
                "genre": {"type": "string", "default": "cinematic"},
                "mood": {"type": "string", "default": "energetic"},
                "bpm": {"type": "integer"},
                "duration_sec": {"type": "integer", "default": 45},
                "model": {"type": "string"},
            },
            "required": ["theme"],
        },
    },
    {
        "name": "director_llm",
        "description": "Call any specific installed local Ollama LLM directly (e.g. qwen3:30b, gemma4:26b, sarvam-m).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "model": {"type": "string"},
                "system_prompt": {"type": "string", "default": "You are a helpful film director and creative writer."},
                "json_mode": {"type": "boolean", "default": False},
                "temperature": {"type": "number", "default": 0.7},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "gpu_generate_image",
        "description": "Generate a character sheet or multi-reference scene keyframe on the Vast.ai RTX 5090 using flux, qwen, omnigen2, or zimage, and save the PNG locally.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "output_path": {"type": "string", "description": "Local path where the generated PNG will be saved."},
                "model": {"type": "string", "enum": ["flux", "qwen", "omnigen2", "zimage"], "default": "flux"},
                "video_format": {"type": "string", "enum": ["long", "short"], "default": "long"},
                "reference_image_paths": {"type": "array", "items": {"type": "string"}, "default": []},
                "seed": {"type": "integer", "default": 42},
            },
            "required": ["prompt", "output_path"],
        },
    },
    {
        "name": "gpu_submit_video",
        "description": "Submit an LTX-2.5 video generation job (text-only, keyframe image-to-video, or audio+image beat/lip-sync). Returns job_id for polling.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "duration": {"type": "integer", "default": 6, "minimum": 1, "maximum": 12},
                "style": {**STYLE_SCHEMA, "default": "none"},
                "video_format": {"type": "string", "enum": ["long", "short"], "default": "long"},
                "image_path": {"type": "string"},
                "image_strength": {"type": "number", "default": 1.0},
                "audio_path": {"type": "string"},
                "audio_start_time": {"type": "number", "default": 0.0},
                "disable_audio": {"type": "boolean", "default": False},
                "seed": {"type": "integer", "default": 42},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "gpu_job_status",
        "description": "Check an LTX-2.5 video job's status and optionally download the completed MP4 to output_path.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string"},
                "download_to": {"type": "string", "description": "Optional local path to save the MP4 if status == completed."},
            },
            "required": ["job_id"],
        },
    },
]


def _handle_tool_call(name: str, args: dict[str, Any]) -> Any:
    env_name = str(args.get("env") or "prod")
    base = _get_base_url(env_name)

    if name == "studio_health":
        health = _http_json("GET", f"{base}/health", timeout=15)
        models = _http_json("GET", f"{base}/director/models", timeout=15)
        styles = _http_json("GET", f"{base}/styles", timeout=15)
        return {"base_url": base, "health": health, "director_models": models, "styles": styles}

    if name == "studio_styles":
        return _http_json("GET", f"{base}/styles", timeout=15)

    simple_post_map = {
        "studio_concept": "/studio/concept",
        "studio_screenplay": "/studio/screenplay",
        "studio_cinematography": "/studio/cinematography",
        "studio_storyboard": "/studio/storyboard",
        "studio_produce": "/studio/produce",
        "studio_scene_chunk": "/studio/scene",
        "studio_start_project": "/studio/project",
        "director_lyrics": "/director/lyrics",
        "director_llm": "/director/llm",
    }
    if name in simple_post_map:
        return _http_json("POST", f"{base}{simple_post_map[name]}", payload=args)

    if name == "studio_get_project":
        return _http_json("GET", f"{base}/studio/project/{args['project_id']}")

    if name == "studio_get_project_scene":
        return _http_json("GET", f"{base}/studio/project/{args['project_id']}/scenes/{args['scene_number']}")

    if name == "gpu_generate_image":
        vfmt = str(args.get("video_format") or "long")
        w, h = (1024, 1536) if vfmt == "short" else (1536, 1024)
        fields = {
            "prompt": str(args["prompt"]),
            "model": str(args.get("model") or "flux"),
            "width": str(w),
            "height": str(h),
            "seed": str(args.get("seed", 42)),
        }
        files = [("images", Path(p).expanduser()) for p in (args.get("reference_image_paths") or [])]
        png_bytes = _http_multipart(f"{base}/images/edit", fields=fields, files=files)
        out_p = Path(args["output_path"]).expanduser()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_bytes(png_bytes)
        return {"saved_path": str(out_p), "bytes": len(png_bytes), "model": fields["model"], "size": f"{w}x{h}"}

    if name == "gpu_submit_video":
        vfmt = str(args.get("video_format") or "long")
        w, h = (1088, 1920) if vfmt == "short" else (1920, 1088)
        dur = max(1, min(12, int(args.get("duration", 6))))
        audio_p = args.get("audio_path")
        img_p = args.get("image_path")
        if audio_p:
            fields = {
                "prompt": str(args["prompt"]),
                "style": str(args.get("style", "none")),
                "duration": str(dur),
                "audio_start_time": str(args.get("audio_start_time", 0.0)),
                "width": str(w),
                "height": str(h),
                "seed": str(args.get("seed", 42)),
            }
            files = [("audio", Path(audio_p).expanduser())]
            if img_p:
                files.append(("image", Path(img_p).expanduser()))
            return json.loads(_http_multipart(f"{base}/jobs/audio", fields=fields, files=files).decode("utf-8"))
        if img_p:
            fields = {
                "prompt": str(args["prompt"]),
                "style": str(args.get("style", "none")),
                "duration": str(dur),
                "image_strength": str(args.get("image_strength", 1.0)),
                "width": str(w),
                "height": str(h),
                "seed": str(args.get("seed", 42)),
                "disable_audio": "true" if args.get("disable_audio") else "false",
            }
            files = [("image", Path(img_p).expanduser())]
            return json.loads(_http_multipart(f"{base}/jobs/image", fields=fields, files=files).decode("utf-8"))
        return _http_json(
            "POST",
            f"{base}/jobs",
            payload={
                "model": "ltx-2.5",
                "prompt": str(args["prompt"]),
                "style": str(args.get("style", "none")),
                "duration": dur,
                "width": w,
                "height": h,
                "seed": int(args.get("seed", 42)),
                "disable_audio": bool(args.get("disable_audio", False)),
            },
        )

    if name == "gpu_job_status":
        job = _http_json("GET", f"{base}/jobs/{args['job_id']}", timeout=30)
        dl_to = args.get("download_to")
        if dl_to and job.get("status") == "completed":
            req = urllib.request.Request(f"{base}/jobs/{args['job_id']}/download")
            key = _api_key()
            if key:
                req.add_header("Authorization", f"Bearer {key}")
            out_p = Path(dl_to).expanduser()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(req, timeout=300) as resp:
                out_p.write_bytes(resp.read())
            job["downloaded_path"] = str(out_p)
        return job

    raise ValueError(f"Unknown tool: {name}")


def _send(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue

        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if method == "notifications/initialized":
            continue
        if method == "initialize":
            _send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": PROTOCOL_VERSION,
                        "capabilities": {"tools": {}},
                        "serverInfo": SERVER_INFO,
                    },
                }
            )
            continue
        if method == "ping":
            _send({"jsonrpc": "2.0", "id": req_id, "result": {}})
            continue
        if method == "tools/list":
            _send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
            continue
        if method == "tools/call":
            tool_name = str(params.get("name") or "")
            tool_args = params.get("arguments") or {}
            try:
                res = _handle_tool_call(tool_name, tool_args)
                _send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": json.dumps(res, indent=2, ensure_ascii=False)}],
                            "isError": False,
                        },
                    }
                )
            except Exception as exc:
                _send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": f"Error: {exc}"}],
                            "isError": True,
                        },
                    }
                )
            continue
        if req_id is not None:
            _send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
