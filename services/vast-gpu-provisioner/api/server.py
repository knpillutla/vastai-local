#!/usr/bin/env python3
"""Video Generation REST API for Vast.ai GPU instances (LTX-2.5 & Wan2.1).

Endpoints:
  POST /jobs                  Submit a generation job -> returns job_id
  GET  /jobs/{job_id}         Poll job status (queued | running | completed | failed)
  GET  /jobs/{job_id}/download Download the generated MP4 once completed
  GET  /jobs                  List recent jobs
  GET  /styles                List supported styles and models
  GET  /health                Service & queue health
"""

from __future__ import annotations

import asyncio
import json
import os
import queue
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

JOBS_DIR = Path(os.environ.get("JOBS_DIR", "/workspace/outputs/jobs"))
JOBS_DIR.mkdir(parents=True, exist_ok=True)
API_KEY = os.environ.get("VIDEO_API_KEY", "").strip()
MAX_RETAINED_JOBS = max(1, int(os.environ.get("MAX_RETAINED_JOBS", "20")))

DEFAULT_NEGATIVE_PROMPT = (
    "shaky, glitchy, low quality, worst quality, deformed, distorted, disfigured, "
    "motion smear, motion artifacts, fused fingers, bad anatomy, weird hand, ugly, static"
)

STYLE_PREFIXES: dict[str, str] = {
    "none": "",
    "realistic": "Photorealistic cinematic live-action shot, 35mm film lens, natural lighting and motion: ",
    "imax_cinema": "IMAX 70mm large-format theatrical cinema, anamorphic depth of field, rich filmic color grading, dramatic lighting: ",
    "mythological_realism": "Grand photorealistic Indian epic mythological cinema, sacred golden-hour and divine volumetric lighting, intricate traditional ornaments and textures: ",
    "tollywood_cinema": "High-budget vibrant modern South Indian theatrical cinema, rich jewel-toned color palette, expressive lighting, crisp 35mm film look: ",
    "psytrance_concert": "Vibrant psychedelic festival concert cinematography, glowing fractal neon mandalas, volumetric laser beams, cosmic nebula atmosphere: ",
    "anime": "High-budget Japanese 2D anime scene in Studio Ghibli and Makoto Shinkai style, vibrant cel shading: ",
    "cartoon": "Vibrant Western 2D cartoon animation with bold clean outlines and expressive motion: ",
    "3d_pixar": "3D CGI animated film in Pixar style, soft subsurface scattering, cinematic lighting: ",
    "claymation": "Handcrafted stop-motion claymation miniature diorama, tactile clay textures, warm studio lighting: ",
    "cyberpunk_scifi": "Futuristic cyberpunk sci-fi scene, neon holograms, volumetric fog, dramatic cinematic lighting: ",
    "watercolor": "Animated hand-painted watercolor illustration on textured paper, flowing brushstrokes: ",
    "noir": "High-contrast neo-noir cinema, moody chiaroscuro shadows, rain-slicked reflections, 35mm film grain: ",
    "product_commercial": "Ultra-sharp macro studio product commercial in slow motion, luxury studio lighting: ",
}

ModelName = Literal["ltx-2.5", "ltx-2.5-dev", "wan-2.1"]
StyleName = Literal[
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


class SubmitJobRequest(BaseModel):
    model: ModelName = Field(
        default="ltx-2.5",
        description="Model to run: 'ltx-2.5' (distilled 8-step, fastest), 'ltx-2.5-dev' (guided, supports negative_prompt), or 'wan-2.1'.",
    )
    prompt: str = Field(..., min_length=1, max_length=2000, description="Text prompt describing the video.")
    negative_prompt: str | None = Field(
        default=None,
        max_length=1000,
        description="Negative prompt (applied on wan-2.1 and ltx-2.5-dev; ignored on ltx-2.5 distilled CFG=1).",
    )
    duration: int = Field(default=5, ge=1, le=12, description="Video duration in seconds (1 to 12).")
    style: StyleName = Field(default="none", description="Visual style preset applied to the prompt.")
    width: int | None = Field(default=None, ge=256, le=1920, description="Optional width override (e.g. 1920 for 16:9, 1088 for 9:16 Shorts).")
    height: int | None = Field(default=None, ge=256, le=1920, description="Optional height override (e.g. 1088 for 16:9, 1920 for 9:16 Shorts).")
    seed: int = Field(default=42, ge=0, description="Random seed.")
    disable_audio: bool = Field(default=False, description="If true, strip audio track so output MP4 is video-only.")


class JobResponse(BaseModel):
    job_id: str
    status: Literal["queued", "running", "completed", "failed"]
    model: str
    style: str
    duration: int
    prompt: str
    negative_prompt: str | None = None
    negative_prompt_applied: bool = True
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None
    generation_time_sec: float | None = None
    file_size_bytes: int | None = None
    download_url: str | None = None
    error: str | None = None


def verify_api_key(authorization: str | None = Header(default=None)) -> None:
    if not API_KEY:
        return
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token.")
    token = authorization.removeprefix("Bearer ").strip()
    if token != API_KEY:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid API key.")


app = FastAPI(title="Vast.ai Video Generation API", version="1.0.0")

def _detect_gpu_count() -> int:
    env_override = os.environ.get("GPU_WORKERS", "").strip()
    if env_override.isdigit() and int(env_override) >= 1:
        return int(env_override)
    try:
        out = subprocess.check_output(["nvidia-smi", "-L"], text=True, stderr=subprocess.DEVNULL, timeout=5)
        gpus = [line for line in out.splitlines() if line.strip().startswith("GPU ")]
        return max(1, len(gpus))
    except Exception:
        return 1


GPU_COUNT = _detect_gpu_count()
_lock = threading.Lock()
_gpu_locks = [threading.Lock() for _ in range(GPU_COUNT)]
_gpu_lock = _gpu_locks[0]
_job_queue: queue.Queue[str] = queue.Queue()


def _job_meta_path(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.json"


def _job_video_path(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.mp4"


def _save_job(record: dict) -> None:
    with _lock:
        _job_meta_path(record["job_id"]).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def _load_job(job_id: str) -> dict | None:
    path = _job_meta_path(job_id)
    if not path.exists():
        return None
    with _lock:
        return json.loads(path.read_text(encoding="utf-8"))


def _build_styled_prompt(prompt: str, style: str) -> str:
    prefix = STYLE_PREFIXES.get(style, "")
    return f"{prefix}{prompt}" if prefix else prompt


_IMAGE_PIPE_CACHE: dict[str, Any] = {}
_IMAGE_CACHE_LOCK = threading.Lock()


def _is_dedicated_image_box() -> bool:
    """True on dedicated image worker box (keeps both Z-Image & FLUX warm in RAM/VRAM permanently)."""
    env_flag = (os.environ.get("IMAGE_CACHE_PERSISTENT") or "").strip().lower()
    if env_flag in {"1", "true", "yes"}:
        return True
    if env_flag in {"0", "false", "no"}:
        return False
    # Auto-detect: if no LTX-2.5 transformer weights exist on this machine, it is a dedicated image box!
    ltx_ckpt = Path("/workspace/models/ltx-2.5/diffusion_models/ltx-2.5-22b-distilled-transformer-bf16.safetensors")
    return not ltx_ckpt.exists()


def _is_video_only_worker() -> bool:
    """True on video RTX 5090 workers — blocks local image models (FLUX/Z-Image/Qwen) so LTX-2.5 stays warm in VRAM."""
    if _is_dedicated_image_box():
        return False
    allow = (os.environ.get("ALLOW_IMAGE_MODELS") or "").strip().lower()
    if allow in {"1", "true", "yes"}:
        return False
    role = (os.environ.get("WORKER_ROLE") or "video").strip().lower()
    return role == "video"


def _clear_image_pipe_cache() -> None:
    """Release any resident image pipelines (called before video jobs on single-box GPUs)."""
    if not _IMAGE_PIPE_CACHE:
        return
    with _IMAGE_CACHE_LOCK:
        _IMAGE_PIPE_CACHE.clear()
    try:
        import gc
        import torch

        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def _resolve_local_image_source(local_dir: str, repo_id: str) -> str:
    p = Path(local_dir)
    if (p / "model_index.json").exists() and (p / "vae").exists() and (p / "transformer").exists():
        return str(p)
    return repo_id


def _get_cached_image_pipe(model_name: str):
    """Keep the active image model (`zimage` or `flux`) 100% resident directly in 24GB VRAM (`pipe.to('cuda')`)
    for ~2-5s/image inference with ZERO CPU RAM swap! Automatically evicts the other model only when switching."""
    with _IMAGE_CACHE_LOCK:
        if model_name in _IMAGE_PIPE_CACHE:
            return _IMAGE_PIPE_CACHE[model_name]
        # Evict any previous model so we NEVER exceed 29GB host RAM or trigger disk swap!
        if _IMAGE_PIPE_CACHE:
            _IMAGE_PIPE_CACHE.clear()
            import gc
            import torch

            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

        import torch

        os.environ.setdefault("HF_HOME", "/workspace/models")
        os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
        if model_name == "flux":
            from diffusers import Flux2KleinPipeline

            src = _resolve_local_image_source("/workspace/models/flux2-klein-4b", "black-forest-labs/FLUX.2-klein-4B")
            pipe = Flux2KleinPipeline.from_pretrained(src, torch_dtype=torch.bfloat16)
            pipe.to("cuda")
            _IMAGE_PIPE_CACHE["flux"] = pipe
            return pipe
        if model_name == "zimage":
            from diffusers import ZImagePipeline

            src = _resolve_local_image_source("/workspace/models/z-image-turbo", "Tongyi-MAI/Z-Image-Turbo")
            pipe = ZImagePipeline.from_pretrained(src, torch_dtype=torch.bfloat16)
            pipe.to("cuda")
            _IMAGE_PIPE_CACHE["zimage"] = pipe
            return pipe
        return None


def _run_cached_image_inference(
    model_name: str,
    prompt: str,
    ref_paths: list[Path],
    width: int,
    height: int,
    seed: int,
    out_path: Path,
) -> bool:
    """Fast in-memory inference for `flux` and `zimage` (no subprocess boot or disk reload)."""
    if model_name not in {"flux", "zimage"}:
        return False
    if model_name == "zimage" and ref_paths:
        return False  # zimage img2img uses separate pipeline; use subprocess fallback
    pipe = _get_cached_image_pipe(model_name)
    if pipe is None:
        return False
    import torch
    from PIL import Image

    ref_imgs = [Image.open(p).convert("RGB") for p in ref_paths if p.exists()]
    gen = torch.Generator(device="cuda").manual_seed(seed)
    with torch.inference_mode():
        if model_name == "flux":
            kwargs: dict[str, Any] = {
                "prompt": prompt,
                "width": width,
                "height": height,
                "num_inference_steps": 4,
                "guidance_scale": 1.0,
                "generator": gen,
            }
            if len(ref_imgs) == 1:
                kwargs["image"] = ref_imgs[0]
            elif len(ref_imgs) > 1:
                kwargs["image"] = ref_imgs
            out_img = pipe(**kwargs).images[0]
        else:
            out_img = pipe(
                prompt=prompt,
                width=width,
                height=height,
                num_inference_steps=8,
                guidance_scale=0.0,
                generator=gen,
            ).images[0]
    out_img.save(out_path)
    return out_path.exists()


def _prewarm_image_box_models() -> None:
    """On a dedicated RTX 3090 image box, pre-load FLUX directly into 24GB VRAM (single active model, zero RAM swap)."""
    if not _is_dedicated_image_box():
        return
    p = Path("/workspace/models/flux2-klein-4b")
    if (p / "model_index.json").exists() and (p / "transformer").exists():
        try:
            with _gpu_lock:
                _get_cached_image_pipe("flux")
            print("[image-cache] Pre-warmed 'flux' directly in 24GB VRAM (ready for ~3s inference, zero RAM swap).", flush=True)
        except Exception as exc:
            print(f"[image-cache] Pre-warm skipped for 'flux': {exc}", flush=True)


def _start_ltx_daemon_if_available() -> None:
    """On RTX 5090 Video Box (where LTX-2.5 weights exist), start the persistent in-memory LTX-2.5 daemon
    on 127.0.0.1:8085 so the 22B motion model stays permanently hot in VRAM across every scene clip!"""
    if _is_dedicated_image_box():
        return
    daemon_py = Path("/workspace/ltx_daemon.py")
    ltx_dir = Path("/workspace/LTX-2")
    if not daemon_py.exists() or not ltx_dir.exists():
        return
    import urllib.request

    try:
        with urllib.request.urlopen("http://127.0.0.1:8085/health", timeout=1.0) as r:
            if r.status == 200:
                return
    except Exception:
        pass
    try:
        env = {
            **os.environ,
            "PATH": f"/root/.local/bin:{os.environ.get('PATH', '')}",
            "HF_HOME": "/workspace/models",
            "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
        }
        subprocess.Popen(
            ["uv", "run", "python", str(daemon_py)],
            cwd=str(ltx_dir),
            env=env,
            stdout=open("/workspace/api/ltx_daemon.log", "ab"),
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        print("[ltx-daemon] Started persistent LTX-2.5 worker daemon on 127.0.0.1:8085", flush=True)
    except Exception as exc:
        print(f"[ltx-daemon] Could not start daemon (will use run_ltx25.sh fallback): {exc}", flush=True)


def _ltx_daemon_health() -> dict[str, Any]:
    import urllib.request

    try:
        with urllib.request.urlopen("http://127.0.0.1:8085/health", timeout=1.0) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return {"ok": False, "loaded": False}


def _unload_ltx_daemon() -> None:
    """Release persistent LTX-2.5 VRAM only if a local image job runs on a single-box GPU."""
    import urllib.request

    try:
        req = urllib.request.Request("http://127.0.0.1:8085/unload", data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5.0):
            pass
    except Exception:
        pass


def _try_render_via_ltx_daemon(payload: dict[str, Any]) -> bool:
    import urllib.request

    try:
        req = urllib.request.Request(
            "http://127.0.0.1:8085/render",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=900) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return bool(data.get("ok")) and Path(str(payload["output_path"])).exists()
    except Exception as exc:
        print(f"[ltx-daemon] Warm render unavailable ({exc}); falling back to run_ltx25.sh", flush=True)
        return False


def _free_ollama_vram() -> None:
    """Instantly release any resident Ollama llama-server / runner VRAM before image or video GPU jobs."""
    for pat in ("/usr/local/lib/ollama/llama-server", "ollama runner"):
        subprocess.run(["pkill", "-9", "-f", pat], capture_output=True)
    time.sleep(0.3)


def _execute_job(job_id: str, gpu_id: int = 0) -> None:
    _clear_image_pipe_cache()
    record = _load_job(job_id)
    if not record:
        return

    _free_ollama_vram()

    record["status"] = "running"
    record["gpu_id"] = gpu_id
    record["started_at"] = datetime.now(timezone.utc).isoformat()
    _save_job(record)

    t0 = time.perf_counter()
    out_path = _job_video_path(job_id)
    styled_prompt = _build_styled_prompt(record["prompt"], record["style"])
    neg_prompt = (record.get("negative_prompt") or DEFAULT_NEGATIVE_PROMPT).strip()
    model = record["model"]
    duration = int(record["duration"])
    seed = int(record.get("seed", 42))
    gpu_env = {
        **os.environ,
        "CUDA_VISIBLE_DEVICES": str(gpu_id),
        "HF_HOME": "/workspace/models",
        "PATH": f"/root/.local/bin:{os.environ.get('PATH', '')}",
        "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
    }

    try:
        if model == "wan-2.1":
            fps = 16
            num_frames = ((duration * fps + 2) // 4) * 4 + 1
            width = record.get("width") or 832
            height = record.get("height") or 480
            cmd = [
                "python3",
                "/workspace/test_video_gen.py",
                "--prompt",
                styled_prompt,
                "--negative-prompt",
                neg_prompt,
                "--width",
                str(width),
                "--height",
                str(height),
                "--frames",
                str(num_frames),
                "--seed",
                str(seed),
                "--output",
                str(out_path),
            ]
            subprocess.run(cmd, check=True, env=gpu_env, capture_output=True, text=True)

        elif model == "ltx-2.5":
            # Uses persistent warm LTX-2.5 daemon on 127.0.0.1:8085 first (zero 40GB reload!),
            # falling back seamlessly to run_ltx25.sh if daemon is unavailable.
            image_path = record.get("image_path")
            img_arg = str(image_path) if (image_path and Path(image_path).exists()) else ""
            disable_audio_arg = "1" if record.get("disable_audio") else "0"
            width = record.get("width") or 1920
            height = record.get("height") or 1088
            end_img_arg = str(record.get("end_image_path") or "")
            end_img_str = str(record.get("end_image_strength", 0.9))
            rendered_warm = _try_render_via_ltx_daemon(
                {
                    "prompt": styled_prompt,
                    "duration": duration,
                    "output_path": str(out_path),
                    "image_path": img_arg,
                    "image_strength": float(record.get("image_strength", 1.0)),
                    "disable_audio": bool(record.get("disable_audio")),
                    "width": width,
                    "height": height,
                    "end_image_path": end_img_arg,
                    "end_image_strength": float(record.get("end_image_strength", 0.9)),
                    "seed": seed,
                }
            )
            if not rendered_warm:
                cmd = [
                    "bash",
                    "/workspace/run_ltx25.sh",
                    styled_prompt,
                    str(duration),
                    str(out_path),
                    img_arg,
                    str(record.get("image_strength", 1.0)),
                    disable_audio_arg,
                    str(width),
                    str(height),
                    end_img_arg,
                    end_img_str,
                ]
                subprocess.run(cmd, check=True, env=gpu_env, capture_output=True, text=True)

        elif model == "ltx-2.5-a2v":
            # Audio-to-video pipeline (speech lip-sync or music beat-sync + optional reference image)
            model_dir = Path("/workspace/models/ltx-2.5")
            width = record.get("width") or 1920
            height = record.get("height") or 1088
            audio_path = record.get("audio_path")
            if not audio_path or not Path(audio_path).exists():
                raise RuntimeError("Audio file missing for ltx-2.5-a2v job.")
            # LTX-2.5 Audio VAE requires 2-channel stereo input AND a2vid clamps output length to audio duration;
            # pad short dialogue audio with clean silence up to `duration` so a 1.7s line in a 4s scene renders the full 4s!
            stereo_wav = Path(audio_path).with_suffix(".stereo48k.wav")
            try:
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-nostdin", "-loglevel", "error",
                        "-i", str(audio_path),
                        "-af", f"apad=whole_dur={float(duration):.2f}",
                        "-ac", "2", "-ar", "48000", str(stereo_wav),
                    ],
                    check=True,
                    capture_output=True,
                    timeout=30,
                )
                if stereo_wav.exists() and stereo_wav.stat().st_size > 0:
                    audio_path = str(stereo_wav)
            except Exception:
                pass
            # Try persistent warm A2VidPipelineTwoStage inside ltx_daemon first (~85-95s/clip vs ~4m 15s cold CLI!)
            warm_a2v_ok = _try_render_via_ltx_daemon(
                {
                    "prompt": styled_prompt,
                    "negative_prompt": neg_prompt,
                    "duration": duration,
                    "fps": 24,
                    "width": width,
                    "height": height,
                    "seed": seed,
                    "output_path": str(out_path),
                    "audio_path": str(audio_path),
                    "audio_start_time": float(record.get("audio_start_time", 0.0)),
                    "image_path": str(record.get("image_path") or ""),
                    "image_strength": 1.0,
                }
            )
            if not warm_a2v_ok:
                cmd = [
                    "uv",
                    "run",
                    "python",
                    "-m",
                    "ltx_pipelines.a2vid_two_stage",
                    "--transformer-path",
                    str(model_dir / "diffusion_models/ltx-2.5-22b-distilled-transformer-bf16.safetensors"),
                    "--text-encoder-path",
                    str(model_dir / "text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors"),
                    "--video-vae-path",
                    str(model_dir / "vae/ltx-2.5-video-vae-bf16.safetensors"),
                    "--audio-vae-path",
                    str(model_dir / "vae/ltx-2.5-audio-vae-bf16.safetensors"),
                    "--spatial-upsampler-path",
                    str(model_dir / "latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors"),
                    "--distilled-lora",
                    str(model_dir / "loras/ltx-2.5-22b-distilled-lora-450-bf16.safetensors"),
                    "--quantization",
                    "fp8-cast",
                    "--width",
                    str(width),
                    "--height",
                    str(height),
                    "--frame-rate",
                    "24",
                    "--audio-path",
                    str(audio_path),
                    "--audio-start-time",
                    str(record.get("audio_start_time", 0.0)),
                    "--audio-max-duration",
                    str(duration),
                    "--prompt",
                    styled_prompt,
                    "--negative-prompt",
                    neg_prompt,
                    "--seed",
                    str(seed),
                    "--output-path",
                    str(out_path),
                ]
                image_path = record.get("image_path")
                if image_path and Path(image_path).exists():
                    cmd.extend(["--image", str(image_path), "0", "1.0"])
                subprocess.run(cmd, check=True, cwd="/workspace/LTX-2", env=gpu_env, capture_output=True, text=True)

        elif model == "ltx-2.5-dev":
            # Guided LTX-2.5 dev pipeline (supports --negative-prompt)
            model_dir = Path("/workspace/models/ltx-2.5")
            num_frames = min(289, ((duration * 24 + 4) // 8) * 8 + 1)
            width = record.get("width") or 1920
            height = record.get("height") or 1088
            cmd = [
                "uv",
                "run",
                "python",
                "-m",
                "ltx_pipelines.ti2vid_two_stages",
                "--transformer-path",
                str(model_dir / "diffusion_models/ltx-2.5-22b-dev-transformer-bf16.safetensors"),
                "--text-encoder-path",
                str(model_dir / "text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors"),
                "--video-vae-path",
                str(model_dir / "vae/ltx-2.5-video-vae-bf16.safetensors"),
                "--audio-vae-path",
                str(model_dir / "vae/ltx-2.5-audio-vae-bf16.safetensors"),
                "--spatial-upsampler-path",
                str(model_dir / "latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors"),
                "--distilled-lora",
                str(model_dir / "loras/ltx-2.5-22b-distilled-lora-450-bf16.safetensors"),
                "--quantization",
                "fp8-cast",
                "--width",
                str(width),
                "--height",
                str(height),
                "--num-frames",
                str(num_frames),
                "--frame-rate",
                "24",
                "--prompt",
                styled_prompt,
                "--negative-prompt",
                neg_prompt,
                "--seed",
                str(seed),
                "--output-path",
                str(out_path),
            ]
            subprocess.run(cmd, check=True, cwd="/workspace/LTX-2", env=gpu_env, capture_output=True, text=True)
        else:
            raise ValueError(f"Unsupported model: {model}")

        if not out_path.exists():
            raise RuntimeError(f"Generation finished but output file was not created: {out_path}")

        elapsed = round(time.perf_counter() - t0, 2)
        record["status"] = "completed"
        record["completed_at"] = datetime.now(timezone.utc).isoformat()
        record["generation_time_sec"] = elapsed
        record["file_size_bytes"] = out_path.stat().st_size
        record["download_url"] = f"/jobs/{job_id}/download"
        _save_job(record)

    except subprocess.CalledProcessError as exc:
        err_tail = (exc.stderr or exc.stdout or str(exc))[-1500:]
        record["status"] = "failed"
        record["completed_at"] = datetime.now(timezone.utc).isoformat()
        record["generation_time_sec"] = round(time.perf_counter() - t0, 2)
        record["error"] = err_tail
        _save_job(record)
    except Exception as exc:
        record["status"] = "failed"
        record["completed_at"] = datetime.now(timezone.utc).isoformat()
        record["generation_time_sec"] = round(time.perf_counter() - t0, 2)
        record["error"] = str(exc)
        _save_job(record)
    finally:
        _cleanup_old_jobs()


def _cleanup_old_jobs(keep: int = MAX_RETAINED_JOBS) -> None:
    """Keep the most recent `keep` finished jobs on disk and delete older job artifacts."""
    try:
        meta_files = [
            p
            for p in JOBS_DIR.glob("*.json")
            if not p.name.endswith(".meta.json")
        ]
        meta_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        finished_kept = 0
        for meta in meta_files:
            job_id = meta.stem
            try:
                data = json.loads(meta.read_text(encoding="utf-8"))
                st = data.get("status", "")
            except Exception:
                st = "failed"
            if st in {"queued", "running"}:
                continue
            if finished_kept < keep:
                finished_kept += 1
                continue
            for artifact in JOBS_DIR.glob(f"{job_id}*"):
                try:
                    artifact.unlink(missing_ok=True)
                except OSError:
                    pass
    except Exception:
        pass


_cleanup_old_jobs()


def _worker_loop(gpu_id: int) -> None:
    while True:
        job_id = _job_queue.get()
        try:
            with _gpu_locks[gpu_id]:
                _execute_job(job_id, gpu_id=gpu_id)
        finally:
            _job_queue.task_done()


_worker_threads = [
    threading.Thread(target=_worker_loop, args=(gid,), daemon=True, name=f"gpu-job-worker-{gid}")
    for gid in range(GPU_COUNT)
]
for _t in _worker_threads:
    _t.start()

threading.Thread(target=_prewarm_image_box_models, daemon=True, name="image-cache-prewarm").start()
threading.Thread(target=_start_ltx_daemon_if_available, daemon=True, name="ltx-daemon-boot").start()


@app.get("/health")
def health() -> dict:
    ltx_h = _ltx_daemon_health() if not _is_dedicated_image_box() else {"ok": False, "loaded": False}
    return {
        "status": "ok",
        "gpu_workers": GPU_COUNT,
        "queue_size": _job_queue.qsize(),
        "jobs_dir": str(JOBS_DIR),
        "worker_role": "image" if _is_dedicated_image_box() else ("video" if _is_video_only_worker() else "any"),
        "persistent_image_cache": _is_dedicated_image_box(),
        "cached_image_models": sorted(_IMAGE_PIPE_CACHE.keys()),
        "ltx_daemon_warm": bool(ltx_h.get("loaded")),
    }


@app.post("/vram/clear")
def clear_cached_vram() -> dict:
    """Release cached in-memory image pipelines (Z-Image/FLUX) so standalone CLI LTX-2.5 runs get all 32GB VRAM."""
    _clear_image_pipe_cache()
    return {"ok": True, "cached_image_models": sorted(_IMAGE_PIPE_CACHE.keys())}


@app.post("/gpu/cancel", dependencies=[Depends(verify_api_key)])
def cancel_active_gpu_work() -> dict:
    """Immediately stop orphaned GPU subprocesses (image/video/Ollama runners), unload Ollama VRAM, and clear queue."""
    import urllib.request

    # 1. Drain any pending queued video jobs
    drained = 0
    while True:
        try:
            jid = _job_queue.get_nowait()
            rec = _load_job(jid)
            if rec and rec.get("status") == "queued":
                rec["status"] = "failed"
                rec["error"] = "Cancelled by user (POST /gpu/cancel)"
                rec["completed_at"] = datetime.now(timezone.utc).isoformat()
                _save_job(rec)
            _job_queue.task_done()
            drained += 1
        except queue.Empty:
            break

    # 2. Kill active GPU worker subprocesses (releases _gpu_lock immediately)
    killed_patterns: list[str] = []
    for pat in ("run_image_edit.py", "run_ltx25.sh", "ltx_pipelines", "test_video_gen.py", "/usr/local/lib/ollama/llama-server", "ollama runner"):
        res = subprocess.run(["pkill", "-9", "-f", pat], capture_output=True)
        if res.returncode == 0:
            killed_patterns.append(pat)

    # 3. Ask Ollama to unload any resident models from VRAM
    unloaded: list[str] = []
    ollama_url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    try:
        with urllib.request.urlopen(f"{ollama_url}/api/ps", timeout=3) as resp:
            ps_data = json.loads(resp.read().decode("utf-8"))
        for m in ps_data.get("models", []):
            mname = m.get("name")
            if not mname:
                continue
            try:
                req = urllib.request.Request(
                    f"{ollama_url}/api/generate",
                    data=json.dumps({"model": mname, "keep_alive": 0}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                urllib.request.urlopen(req, timeout=5).read()
                unloaded.append(mname)
            except Exception:
                pass
    except Exception:
        pass

    return {
        "status": "cancelled",
        "drained_queued_jobs": drained,
        "killed_subprocesses": killed_patterns,
        "unloaded_ollama_models": unloaded,
    }


@app.get("/styles")
def list_styles() -> dict:
    return {
        "video_models": ["ltx-2.5", "ltx-2.5-dev", "wan-2.1"],
        "image_models": ["flux", "qwen", "omnigen2", "zimage"],
        "video_types": [
            "shortfilm",
            "skit",
            "music_video",
            "dance",
            "concert",
            "jam_session",
            "devotional",
            "mythology",
            "movie",
            "episode",
            "commercial",
        ],
        "video_formats": {"long": "16:9 landscape (1920x1088)", "short": "9:16 vertical Shorts/Reels (1088x1920)"},
        "styles": list(STYLE_PREFIXES.keys()),
        "style_descriptions": STYLE_PREFIXES,
        "notes": {
            "ltx-2.5": "Distilled 8-step 1080p pipeline (CFG=1; negative_prompt is accepted but ignored).",
            "ltx-2.5-dev": "Guided dev pipeline (supports negative_prompt; requires dev transformer weights).",
            "wan-2.1": "Lightweight 16GB model (supports negative_prompt).",
        },
    }


@app.post(
    "/jobs",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_api_key)],
)
def submit_job(req: SubmitJobRequest) -> JobResponse:
    job_id = uuid.uuid4().hex[:12]
    record = {
        "job_id": job_id,
        "status": "queued",
        "model": req.model,
        "style": req.style,
        "duration": req.duration,
        "prompt": req.prompt,
        "negative_prompt": req.negative_prompt,
        "negative_prompt_applied": req.model != "ltx-2.5",
        "width": req.width,
        "height": req.height,
        "seed": req.seed,
        "disable_audio": req.disable_audio,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "started_at": None,
        "completed_at": None,
        "generation_time_sec": None,
        "file_size_bytes": None,
        "download_url": None,
        "error": None,
    }
    _save_job(record)
    _job_queue.put(job_id)
    return JobResponse(**record)


@app.post(
    "/jobs/image",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_api_key)],
)
async def submit_image_job(
    image: UploadFile = File(..., description="Reference/starting image (.png, .jpg, .webp) to anchor the character/scene."),
    prompt: str = Form(..., min_length=1, max_length=2000),
    style: StyleName = Form(default="none"),
    duration: int = Form(default=5, ge=1, le=12),
    image_strength: float = Form(default=1.0, ge=0.1, le=1.0),
    end_image: UploadFile | None = File(default=None, description="Optional ending keyframe image for LTX-2.5 start->end frame interpolation."),
    end_image_strength: float = Form(default=0.9, ge=0.1, le=1.0),
    width: int | None = Form(default=None),
    height: int | None = Form(default=None),
    seed: int = Form(default=42),
    disable_audio: bool = Form(default=False),
) -> JobResponse:
    job_id = uuid.uuid4().hex[:12]
    img_ext = Path(image.filename or "ref.png").suffix or ".png"
    image_dest = JOBS_DIR / f"{job_id}_image{img_ext}"
    image_dest.write_bytes(await image.read())

    end_image_dest_str: str | None = None
    if end_image is not None and end_image.filename:
        end_ext = Path(end_image.filename or "end.png").suffix or ".png"
        end_dest = JOBS_DIR / f"{job_id}_end_image{end_ext}"
        end_dest.write_bytes(await end_image.read())
        end_image_dest_str = str(end_dest)

    record = {
        "job_id": job_id,
        "status": "queued",
        "model": "ltx-2.5",
        "style": style,
        "duration": duration,
        "prompt": prompt,
        "negative_prompt": None,
        "negative_prompt_applied": False,
        "image_path": str(image_dest),
        "image_strength": image_strength,
        "end_image_path": end_image_dest_str,
        "end_image_strength": end_image_strength,
        "width": width,
        "height": height,
        "seed": seed,
        "disable_audio": disable_audio,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "started_at": None,
        "completed_at": None,
        "generation_time_sec": None,
        "file_size_bytes": None,
        "download_url": None,
        "error": None,
    }
    _save_job(record)
    _job_queue.put(job_id)
    return JobResponse(**record)


@app.post(
    "/jobs/audio",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_api_key)],
)
async def submit_audio_job(
    audio: UploadFile = File(..., description="Input audio file (.wav, .mp3, .m4a, .ogg) for speech lip-sync or music beat-sync."),
    prompt: str = Form(..., min_length=1, max_length=2000),
    negative_prompt: str | None = Form(default=None),
    style: StyleName = Form(default="none"),
    duration: int = Form(default=5, ge=1, le=12),
    audio_start_time: float = Form(default=0.0, ge=0.0),
    width: int | None = Form(default=None),
    height: int | None = Form(default=None),
    seed: int = Form(default=42),
    image: UploadFile | None = File(default=None, description="Optional starting/reference image (.png, .jpg, .webp)."),
) -> JobResponse:
    job_id = uuid.uuid4().hex[:12]

    audio_ext = Path(audio.filename or "audio.wav").suffix or ".wav"
    audio_dest = JOBS_DIR / f"{job_id}_audio{audio_ext}"
    audio_dest.write_bytes(await audio.read())

    image_dest: Path | None = None
    if image is not None and image.filename:
        img_ext = Path(image.filename).suffix or ".png"
        image_dest = JOBS_DIR / f"{job_id}_image{img_ext}"
        image_dest.write_bytes(await image.read())

    record = {
        "job_id": job_id,
        "status": "queued",
        "model": "ltx-2.5-a2v",
        "style": style,
        "duration": duration,
        "prompt": prompt,
        "negative_prompt": negative_prompt,
        "negative_prompt_applied": True,
        "audio_path": str(audio_dest),
        "audio_start_time": audio_start_time,
        "image_path": str(image_dest) if image_dest else None,
        "width": width,
        "height": height,
        "seed": seed,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "started_at": None,
        "completed_at": None,
        "generation_time_sec": None,
        "file_size_bytes": None,
        "download_url": None,
        "error": None,
    }
    _save_job(record)
    _job_queue.put(job_id)
    return JobResponse(**record)


@app.get("/jobs", response_model=list[JobResponse], dependencies=[Depends(verify_api_key)])
def list_jobs() -> list[JobResponse]:
    jobs = []
    for meta_file in sorted(JOBS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            jobs.append(JobResponse(**json.loads(meta_file.read_text(encoding="utf-8"))))
        except Exception:
            continue
    return jobs


@app.get("/jobs/{job_id}", response_model=JobResponse, dependencies=[Depends(verify_api_key)])
def get_job(job_id: str) -> JobResponse:
    record = _load_job(job_id)
    if not record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found.")
    return JobResponse(**record)


@app.get("/jobs/{job_id}/download", dependencies=[Depends(verify_api_key)])
def download_job(job_id: str) -> FileResponse:
    record = _load_job(job_id)
    if not record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found.")

    if record["status"] != "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job '{job_id}' is not ready (current status: {record['status']}).",
        )

    video_path = _job_video_path(job_id)
    if not video_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Output MP4 file not found on disk.")

    return FileResponse(
        path=video_path,
        media_type="video/mp4",
        filename=f"{job_id}_{record['style']}.mp4",
    )


@app.post("/images/edit", dependencies=[Depends(verify_api_key)])
async def generate_or_edit_image(
    prompt: str = Form(..., min_length=1, max_length=4000),
    model: Literal["flux", "qwen", "omnigen2", "zimage"] = Form(default="flux"),
    width: int = Form(default=1536, ge=256, le=2048),
    height: int = Form(default=1024, ge=256, le=2048),
    seed: int = Form(default=42),
    negative_prompt: str = Form(default=" "),
    images: list[UploadFile] | None = File(default=None, description="Optional reference image(s) for multi-ref editing."),
) -> FileResponse:
    """Generate or edit an image on local GPU using FLUX.2-klein-4B or Qwen-Image-Edit-2511."""
    if _is_video_only_worker():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Video-only worker: local image models (FLUX/Z-Image/Qwen) are restricted to dedicated image workers so LTX-2.5 stays permanently warm in VRAM. Use Gemini/fal.ai or provision a dedicated image worker.",
        )
    img_job_id = f"img_{uuid.uuid4().hex[:10]}"
    tmp_dir = JOBS_DIR / img_job_id
    tmp_dir.mkdir(parents=True, exist_ok=True)
    out_path = tmp_dir / "output.png"

    cmd = [
        "python3",
        "/workspace/run_image_edit.py",
        "--model",
        model,
        "--prompt",
        prompt,
        "--negative-prompt",
        negative_prompt,
        "--width",
        str(width),
        "--height",
        str(height),
        "--seed",
        str(seed),
        "--output",
        str(out_path),
    ]
    ref_paths: list[Path] = []
    if images:
        for idx, upload in enumerate(images):
            if not upload or not upload.filename:
                continue
            ext = Path(upload.filename).suffix or ".png"
            ref_path = tmp_dir / f"ref_{idx:02d}{ext}"
            ref_path.write_bytes(await upload.read())
            ref_paths.append(ref_path)
            cmd.extend(["--image", str(ref_path)])

    env = {
        **os.environ,
        "HF_HOME": "/workspace/models",
        "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
    }
    def _run_sync_gpu_image() -> None:
        with _gpu_lock:
            _free_ollama_vram()
            # Release warm LTX-2.5 daemon first on single-box 5090 so the active image model gets 100% of 32GB VRAM
            if not _is_dedicated_image_box():
                _unload_ltx_daemon()
            # Fast persistent in-memory VRAM path for `flux` & `zimage` (avoids 30s disk reload between consecutive images;
            # automatically cleared by `_clear_image_pipe_cache()` as soon as LTX-2.5 video rendering starts!)
            if model in {"flux", "zimage"}:
                if _run_cached_image_inference(model, prompt, ref_paths, width, height, seed, out_path):
                    return
            subprocess.run(cmd, check=True, env=env, capture_output=True, text=True)

    try:
        await asyncio.to_thread(_run_sync_gpu_image)
    except subprocess.CalledProcessError as exc:
        err_tail = (exc.stderr or exc.stdout or str(exc))[-1500:]
        raise HTTPException(status_code=500, detail=f"Local image generation ({model}) failed: {err_tail}") from exc

    if not out_path.exists():
        raise HTTPException(status_code=500, detail="Image generation finished but output PNG was not created.")

    return FileResponse(path=out_path, media_type="image/png", filename=f"{img_job_id}_{model}.png")


class DirectorStoryboardRequest(BaseModel):
    theme: str = Field(..., min_length=1, max_length=2000)
    video_type: str = Field(default="skit")
    style: str = Field(default="realistic")
    language: str = Field(default="")
    video_format: Literal["long", "short"] = Field(default="long")
    num_scenes: int | None = Field(default=None, ge=1, le=20)
    duration: int | None = Field(default=None, ge=1, le=12)
    total_duration: int | None = Field(default=None, ge=5, le=300)
    model: str | None = Field(default=None, description="Optional Ollama model override (e.g. qwen3:30b, gemma4:26b, mashriram/sarvam-1:latest).")
    native_script: bool = Field(default=False, description="Write spoken dialogue inside LTX-2.5 prompts in native script (e.g. తెలుగు / हिन्दी) instead of Romanized letters.")
    end_frames: bool = Field(default=False, description="Generate explicit end_keyframe_prompt per scene for start->end keyframe interpolation (K0->K1, K1->K2, ...).")
    cast: list[dict] | None = Field(default=None, description="Optional recurring series cast lock: [{'name': 'Lavanya', 'description': '...'}].")


@app.get("/director/models", dependencies=[Depends(verify_api_key)])
def list_director_models() -> dict:
    """List installed local Ollama LLM models available to the Multi-LLM Router."""
    from llm_router import OLLAMA_URL, list_ollama_models

    return {"ollama_url": OLLAMA_URL, "models": list_ollama_models()}


@app.post("/director/storyboard", dependencies=[Depends(verify_api_key)])
def generate_director_storyboard(req: DirectorStoryboardRequest) -> dict:
    """Route request across local Ollama specialist LLMs (Sarvam / Gemma 4 / Qwen3) and return ONE JSON bundle."""
    from llm_router import run_multi_llm_director

    try:
        with _gpu_lock:
            return run_multi_llm_director(
                theme=req.theme,
                video_type=req.video_type,
                style=req.style,
                language=req.language,
                video_format=req.video_format,
                num_scenes=req.num_scenes,
                duration=req.duration,
                total_duration=req.total_duration,
                model_override=req.model,
                native_script=req.native_script,
                end_frames=req.end_frames,
                cast=req.cast,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Multi-LLM director failed: {exc}") from exc


class RoutePreviewRequest(BaseModel):
    theme: str = Field(..., min_length=1, max_length=2000)
    language: str = Field(default="")
    video_type: str = Field(default="skit")


class DialogueRequest(BaseModel):
    theme: str = Field(..., min_length=1, max_length=2000)
    language: str = Field(default="")
    video_type: str = Field(default="skit")
    model: str | None = Field(default=None, description="Optional Ollama model override (e.g. sarvam-m, qwen3:30b).")


class CinematographyRequest(BaseModel):
    theme: str = Field(..., min_length=1, max_length=2000)
    video_type: str = Field(default="skit")
    style: str = Field(default="realistic")
    video_format: Literal["long", "short"] = Field(default="long")
    dialogue_context: str = Field(default="")
    model: str | None = Field(default=None, description="Optional Ollama model override (e.g. gemma4:26b, qwen3:30b).")


class DirectLLMRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=8000)
    model: str | None = Field(default=None, description="Specific Ollama model (e.g. qwen3:30b, gemma4:26b, sarvam-m).")
    system_prompt: str = Field(default="You are a helpful film director and creative writer.")
    json_mode: bool = Field(default=False)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)


@app.post("/director/route", dependencies=[Depends(verify_api_key)])
def preview_routing(req: RoutePreviewRequest) -> dict:
    """Preview which specialist LLMs the router will select for this theme/language/type."""
    from llm_router import list_ollama_models, plan_routing

    return plan_routing(req.theme, req.language, req.video_type, list_ollama_models())


@app.post("/director/dialogue", dependencies=[Depends(verify_api_key)])
def generate_dialogue_only(req: DialogueRequest) -> dict:
    """Call ONLY the dialogue/lyrics specialist LLM (e.g. Sarvam for Indian languages) -> JSON."""
    from llm_router import run_dialogue_specialist

    try:
        with _gpu_lock:
            return run_dialogue_specialist(
                theme=req.theme,
                language=req.language,
                video_type=req.video_type,
                model_override=req.model,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Dialogue specialist failed: {exc}") from exc


@app.post("/director/cinematography", dependencies=[Depends(verify_api_key)])
def generate_cinematography_only(req: CinematographyRequest) -> dict:
    """Call ONLY the cinematography/choreography specialist LLM (e.g. Gemma 4) -> JSON."""
    from llm_router import run_cinematography_specialist

    try:
        with _gpu_lock:
            return run_cinematography_specialist(
                theme=req.theme,
                video_type=req.video_type,
                style=req.style,
                video_format=req.video_format,
                dialogue_context=req.dialogue_context,
                model_override=req.model,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Cinematography specialist failed: {exc}") from exc


class LyricsRequest(BaseModel):
    theme: str = Field(..., min_length=1, max_length=2000)
    language: str = Field(default="")
    genre: str = Field(default="cinematic", description="e.g. psytrance, tollywood mass, romantic melody, classical fusion, hip-hop")
    mood: str = Field(default="energetic", description="e.g. fierce, devotional, romantic, playful, epic")
    bpm: int | None = Field(default=None, ge=50, le=220)
    duration_sec: int = Field(default=45, ge=10, le=300)
    model: str | None = Field(default=None, description="Optional Ollama model override (e.g. sarvam-m, qwen3:30b).")


@app.post("/director/lyrics", dependencies=[Depends(verify_api_key)])
def generate_lyrics_only(req: LyricsRequest) -> dict:
    """Call ONLY the lyricist specialist LLM -> Suno-ready & LTX-2.5-ready lyrics JSON (native + Romanized + style tags)."""
    from llm_router import run_lyrics_specialist

    try:
        with _gpu_lock:
            return run_lyrics_specialist(
                theme=req.theme,
                language=req.language,
                genre=req.genre,
                mood=req.mood,
                bpm=req.bpm,
                duration_sec=req.duration_sec,
                model_override=req.model,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Lyrics specialist failed: {exc}") from exc


@app.post("/director/llm", dependencies=[Depends(verify_api_key)])
def call_specific_llm(req: DirectLLMRequest) -> dict:
    """Call ANY installed Ollama LLM directly (qwen3, gemma4, sarvam-m, etc.) -> JSON."""
    from llm_router import run_direct_llm

    try:
        with _gpu_lock:
            return run_direct_llm(
                prompt=req.prompt,
                model=req.model,
                system_prompt=req.system_prompt,
                json_mode=req.json_mode,
                temperature=req.temperature,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Direct LLM call failed: {exc}") from exc


# ==============================================================================
# 4-STAGE IMAX / GLOBAL CINEMA STUDIO PIPELINE ENDPOINTS (Independent + Master)
# ==============================================================================

class StudioConceptRequest(BaseModel):
    theme: str = Field(..., min_length=1, max_length=2000)
    video_type: str = Field(default="shortfilm", description="shortfilm, skit, music_video, dance, concert, jam_session, devotional, mythology, movie, episode, commercial")
    genre: str = Field(default="", description="e.g. rom-com, comedy, psytrance concert, jam session, devotional, thriller, epic mythology")
    style: str = Field(default="realistic", description="Visual style preset (anime, mythological_realism, psytrance_concert, realistic, 3d_pixar, etc.)")
    language: str = Field(default="")
    video_format: Literal["long", "short"] = Field(default="long")
    total_duration: int | None = Field(default=None, ge=5, le=600)
    existing_script: str = Field(default="", description="Optional existing script/story to adapt instead of originating from scratch.")
    cast: list[dict] | None = Field(default=None, description="Optional recurring series cast lock: [{'name': 'Lavanya', 'description': '...'}].")
    model: str | None = Field(default=None)


class StudioScreenplayRequest(BaseModel):
    concept: dict = Field(..., description="Output `concept` object from POST /studio/concept.")
    language: str = Field(default="")
    video_type: str = Field(default="shortfilm")
    total_duration: int | None = Field(default=None, ge=5, le=600)
    native_script: bool = Field(default=False)
    model: str | None = Field(default=None)


class StudioCinematographyRequest(BaseModel):
    concept: dict = Field(..., description="Output `concept` object from POST /studio/concept.")
    screenplay: dict = Field(..., description="Output `screenplay` object from POST /studio/screenplay.")
    video_type: str = Field(default="shortfilm")
    style: str = Field(default="realistic")
    video_format: Literal["long", "short"] = Field(default="long")
    model: str | None = Field(default=None)


class StudioStoryboardRequest(BaseModel):
    concept: dict = Field(..., description="Output `concept` object from POST /studio/concept.")
    screenplay: dict = Field(..., description="Output `screenplay` object from POST /studio/screenplay.")
    cinematography: dict = Field(..., description="Output `cinematography` object from POST /studio/cinematography.")
    style: str = Field(default="realistic")
    video_format: Literal["long", "short"] = Field(default="long")
    native_script: bool = Field(default=False)
    model: str | None = Field(default=None)


class StudioProduceRequest(BaseModel):
    theme: str = Field(..., min_length=1, max_length=2000)
    video_type: str = Field(default="shortfilm")
    genre: str = Field(default="")
    style: str = Field(default="realistic")
    language: str = Field(default="")
    video_format: Literal["long", "short"] = Field(default="long")
    total_duration: int | None = Field(default=None, ge=5, le=600)
    existing_script: str = Field(default="")
    native_script: bool = Field(default=False)
    cast: list[dict] | None = Field(default=None)


@app.post("/studio/concept", dependencies=[Depends(verify_api_key)])
def studio_stage1_concept(req: StudioConceptRequest) -> dict:
    """Stage 1: Concept, storyline arc, character bible & world palette -> JSON."""
    from llm_router import run_studio_concept

    try:
        with _gpu_lock:
            return run_studio_concept(
                theme=req.theme,
                video_type=req.video_type,
                genre=req.genre,
                style=req.style,
                language=req.language,
                video_format=req.video_format,
                total_duration=req.total_duration,
                existing_script=req.existing_script,
                cast=req.cast,
                model_override=req.model,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Studio concept stage failed: {exc}") from exc


@app.post("/studio/screenplay", dependencies=[Depends(verify_api_key)])
def studio_stage2_screenplay(req: StudioScreenplayRequest) -> dict:
    """Stage 2: Scene-by-scene screenplay (1 vs multiple shots/scene) + dialogue or lyrics -> JSON."""
    from llm_router import run_studio_screenplay

    try:
        with _gpu_lock:
            return run_studio_screenplay(
                concept=req.concept,
                language=req.language,
                video_type=req.video_type,
                total_duration=req.total_duration,
                model_override=req.model,
                native_script=req.native_script,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Studio screenplay stage failed: {exc}") from exc


@app.post("/studio/cinematography", dependencies=[Depends(verify_api_key)])
def studio_stage3_cinematography(req: StudioCinematographyRequest) -> dict:
    """Stage 3: Shot-by-shot camera angles/moves, dance or concert light choreography & expressions -> JSON."""
    from llm_router import run_studio_cinematography

    try:
        with _gpu_lock:
            return run_studio_cinematography(
                concept=req.concept,
                screenplay=req.screenplay,
                video_type=req.video_type,
                style=req.style,
                video_format=req.video_format,
                model_override=req.model,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Studio cinematography stage failed: {exc}") from exc


@app.post("/studio/storyboard", dependencies=[Depends(verify_api_key)])
def studio_stage4_storyboard(req: StudioStoryboardRequest) -> dict:
    """Stage 4: Compile Concept + Screenplay + Cinematography into render-ready storyboard.json -> JSON."""
    from llm_router import run_studio_storyboard

    try:
        with _gpu_lock:
            return run_studio_storyboard(
                concept=req.concept,
                screenplay=req.screenplay,
                cinematography=req.cinematography,
                style=req.style,
                video_format=req.video_format,
                native_script=req.native_script,
                model_override=req.model,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Studio storyboard stage failed: {exc}") from exc


@app.post("/studio/produce", dependencies=[Depends(verify_api_key)])
def studio_master_produce(req: StudioProduceRequest) -> dict:
    """Master One-Click Pipeline (<= 4 min shorts/music videos): Runs Stage 1 -> 2 -> 3 -> 4 and returns ONE JSON."""
    from llm_router import run_studio_produce

    try:
        with _gpu_lock:
            return run_studio_produce(
                theme=req.theme,
                video_type=req.video_type,
                genre=req.genre,
                style=req.style,
                language=req.language,
                video_format=req.video_format,
                total_duration=req.total_duration,
                existing_script=req.existing_script,
                native_script=req.native_script,
                cast=req.cast,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Studio master pipeline failed: {exc}") from exc


class StudioSceneChunkRequest(BaseModel):
    concept: dict = Field(..., description="Master Concept Bible from POST /studio/concept.")
    scene_outline_item: dict = Field(..., description="One item from concept.scene_outline (scene_number, title, location, summary, approx_duration_sec).")
    previous_scene_summary: str = Field(default="", description="2-sentence recap from the previous scene for continuity.")
    previous_outfits: str = Field(default="", description="Outfits from the previous scene to carry forward if same event.")
    video_type: str = Field(default="shortfilm")
    style: str = Field(default="realistic")
    language: str = Field(default="")
    video_format: Literal["long", "short"] = Field(default="long")
    native_script: bool = Field(default=False)


class StudioProjectRequest(BaseModel):
    theme: str = Field(..., min_length=1, max_length=4000)
    video_type: str = Field(default="movie", description="episode, movie, shortfilm, music_video, concert, jam_session, devotional, mythology, skit")
    genre: str = Field(default="")
    style: str = Field(default="realistic")
    language: str = Field(default="")
    video_format: Literal["long", "short"] = Field(default="long")
    total_duration: int | None = Field(default=1800, ge=30, le=14400, description="Total runtime in seconds (e.g. 1800 for 30-min episode, 10800 for 3-hr movie).")
    existing_script: str = Field(default="")
    native_script: bool = Field(default=False)
    cast: list[dict] | None = Field(default=None)


PROJECTS_DIR = JOBS_DIR.parent / "projects"
PROJECTS_DIR.mkdir(parents=True, exist_ok=True)


def _save_project_meta(project_id: str, meta: dict) -> None:
    pdir = PROJECTS_DIR / project_id
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "project.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _run_project_worker(project_id: str, req_data: dict) -> None:
    from llm_router import run_studio_concept, run_studio_scene_chunk

    pdir = PROJECTS_DIR / project_id
    meta = json.loads((pdir / "project.json").read_text(encoding="utf-8"))
    meta["status"] = "running_concept"
    meta["started_at"] = datetime.now(timezone.utc).isoformat()
    _save_project_meta(project_id, meta)

    try:
        with _gpu_lock:
            s1 = run_studio_concept(
                theme=req_data["theme"],
                video_type=req_data["video_type"],
                genre=req_data["genre"],
                style=req_data.get("style", "realistic"),
                language=req_data["language"],
                video_format=req_data["video_format"],
                total_duration=req_data["total_duration"],
                existing_script=req_data["existing_script"],
                cast=req_data.get("cast"),
            )
        concept = s1["concept"]
        outline = concept.get("scene_outline") or [
            {"scene_number": 1, "title": concept.get("title", "Scene 1"), "summary": concept.get("logline", req_data["theme"])}
        ]
        (pdir / "concept_bible.json").write_text(json.dumps(concept, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        meta["status"] = "running_scenes"
        meta["routing_plan"] = s1["routing_plan"]
        meta["total_scenes"] = len(outline)
        meta["completed_scenes"] = 0
        meta["ready_scenes"] = []
        _save_project_meta(project_id, meta)

        prev_summary = ""
        prev_outfits = ""
        for idx, item in enumerate(outline, start=1):
            snum = int(item.get("scene_number") or idx)
            item = {**item, "scene_number": snum}
            with _gpu_lock:
                chunk = run_studio_scene_chunk(
                    concept=concept,
                    scene_outline_item=item,
                    previous_scene_summary=prev_summary,
                    previous_outfits=prev_outfits,
                    video_type=req_data["video_type"],
                    style=req_data["style"],
                    language=req_data["language"],
                    video_format=req_data["video_format"],
                    native_script=bool(req_data.get("native_script", False)),
                )
            (pdir / f"scene_{snum:03d}.json").write_text(
                json.dumps(chunk, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            prev_summary = chunk.get("scene_recap") or prev_summary
            prev_outfits = chunk.get("last_outfits") or prev_outfits
            meta["completed_scenes"] = idx
            meta["ready_scenes"].append(
                {
                    "scene_number": snum,
                    "title": chunk.get("title", f"Scene {snum}"),
                    "url": f"/studio/project/{project_id}/scenes/{snum}",
                }
            )
            _save_project_meta(project_id, meta)

        meta["status"] = "completed"
        meta["completed_at"] = datetime.now(timezone.utc).isoformat()
        _save_project_meta(project_id, meta)
    except Exception as exc:
        meta["status"] = "failed"
        meta["error"] = str(exc)
        meta["completed_at"] = datetime.now(timezone.utc).isoformat()
        _save_project_meta(project_id, meta)


@app.post("/studio/scene", dependencies=[Depends(verify_api_key)])
def studio_single_scene_chunk(req: StudioSceneChunkRequest) -> dict:
    """Synchronous per-scene chunker: runs Screenplay -> Cinematography -> Storyboard for ONE scene -> JSON."""
    from llm_router import run_studio_scene_chunk

    try:
        with _gpu_lock:
            return run_studio_scene_chunk(
                concept=req.concept,
                scene_outline_item=req.scene_outline_item,
                previous_scene_summary=req.previous_scene_summary,
                previous_outfits=req.previous_outfits,
                video_type=req.video_type,
                style=req.style,
                language=req.language,
                video_format=req.video_format,
                native_script=req.native_script,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Studio scene chunk failed: {exc}") from exc


@app.post("/studio/project", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(verify_api_key)])
def create_longform_project(req: StudioProjectRequest) -> dict:
    """Async long-form producer (30-min episodes / 3-hour movies): builds Concept Bible once, then chunks per scene."""
    project_id = f"proj_{uuid.uuid4().hex[:10]}"
    meta = {
        "project_id": project_id,
        "status": "queued",
        "theme": req.theme,
        "video_type": req.video_type,
        "genre": req.genre,
        "style": req.style,
        "language": req.language,
        "video_format": req.video_format,
        "total_duration": req.total_duration,
        "total_scenes": 0,
        "completed_scenes": 0,
        "ready_scenes": [],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "started_at": None,
        "completed_at": None,
        "error": None,
    }
    _save_project_meta(project_id, meta)
    t = threading.Thread(target=_run_project_worker, args=(project_id, req.model_dump()), daemon=True)
    t.start()
    return meta


@app.get("/studio/project/{project_id}", dependencies=[Depends(verify_api_key)])
def get_longform_project(project_id: str) -> dict:
    """Poll long-form project progress, Concept Bible, and list of ready scene JSON endpoints."""
    pdir = PROJECTS_DIR / project_id
    meta_path = pdir / "project.json"
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found.")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    concept_path = pdir / "concept_bible.json"
    if concept_path.exists():
        meta["concept"] = json.loads(concept_path.read_text(encoding="utf-8"))
    return meta


@app.get("/studio/project/{project_id}/scenes/{scene_number}", dependencies=[Depends(verify_api_key)])
def get_longform_project_scene(project_id: str, scene_number: int) -> dict:
    """Fetch one completed scene's full JSON (screenplay + cinematography + render-ready storyboard)."""
    scene_path = PROJECTS_DIR / project_id / f"scene_{scene_number:03d}.json"
    if not scene_path.exists():
        raise HTTPException(status_code=404, detail=f"Scene {scene_number} not ready or not found in '{project_id}'.")
    return json.loads(scene_path.read_text(encoding="utf-8"))
