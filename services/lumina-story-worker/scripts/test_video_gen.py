#!/usr/bin/env python3
"""Lightweight 16GB-VRAM text-to-video smoke test using Wan2.1-T2V-1.3B-Diffusers."""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import torch
from diffusers import AutoencoderKLWan, WanPipeline
from diffusers.utils import export_to_video


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a short test video using Wan2.1-T2V-1.3B (fits in 16GB VRAM)."
    )
    parser.add_argument(
        "--model-id",
        default="Wan-AI/Wan2.1-T2V-1.3B-Diffusers",
        help="Hugging Face model ID (default: Wan-AI/Wan2.1-T2V-1.3B-Diffusers).",
    )
    parser.add_argument(
        "--prompt",
        default=(
            "A cinematic aerial shot of turquoise ocean waves crashing gently against "
            "a rugged coastline at golden hour, smooth camera motion, sharp details."
        ),
        help="Text prompt for video generation.",
    )
    parser.add_argument(
        "--negative-prompt",
        default=(
            "Bright tones, overexposed, static, blurred details, subtitles, paintings, "
            "worst quality, low quality, JPEG compression residue, ugly, deformed."
        ),
        help="Negative prompt.",
    )
    parser.add_argument("--width", type=int, default=1280, help="Video width (default: 1280 for 720p).")
    parser.add_argument("--height", type=int, default=720, help="Video height (default: 720 for 720p).")
    parser.add_argument(
        "--frames",
        type=int,
        default=161,
        help="Number of frames (161 = ~10s at 16fps, 81 = ~5s, 49 = ~3s; must be 4k+1).",
    )
    parser.add_argument("--steps", type=int, default=30, help="Denoising steps (default: 30).")
    parser.add_argument("--fps", type=int, default=16, help="Output video FPS (default: 16).")
    parser.add_argument("--guidance-scale", type=float, default=5.0, help="CFG scale (default: 5.0).")
    parser.add_argument("--seed", type=int, default=42, help="Random seed (default: 42).")
    parser.add_argument(
        "--cpu-offload",
        action="store_true",
        help="Enable model CPU offload to reduce peak VRAM usage further.",
    )
    parser.add_argument(
        "--output",
        default="/workspace/outputs/test_output.mp4",
        help="Output MP4 path (default: /workspace/outputs/test_output.mp4).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is not available. Verify GPU passthrough and CUDA 12.8+ PyTorch.")

    # Avoid cuSOLVER handle init errors on RTX 50-series (Blackwell) with PyTorch 2.7 / CUDA 12.8
    # when UniPCMultistepScheduler calls torch.linalg.solve() on small matrices.
    try:
        torch.backends.cuda.preferred_linalg_library("magma")
    except Exception:
        pass

    gpu_name = torch.cuda.get_device_name(0)
    vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024**3)
    print(f"Using GPU: {gpu_name} ({vram_gb:.1f} GB VRAM)")
    print(f"Loading model: {args.model_id}")

    t0 = time.time()
    vae = AutoencoderKLWan.from_pretrained(
        args.model_id,
        subfolder="vae",
        torch_dtype=torch.float32,
    )
    pipe = WanPipeline.from_pretrained(
        args.model_id,
        vae=vae,
        torch_dtype=torch.bfloat16,
    )

    if args.cpu_offload or vram_gb <= 16.5:
        print("Enabling model CPU offload + VAE tiling for <=16GB VRAM headroom...")
        pipe.enable_model_cpu_offload()
        if hasattr(pipe.vae, "enable_tiling"):
            pipe.vae.enable_tiling()
    else:
        pipe.to("cuda")

    load_sec = time.time() - t0
    duration_sec = (args.frames - 1) / args.fps
    gen_start_wall = datetime.now()
    print(
        f"Model loaded in {load_sec:.1f}s. Generating {args.width}x{args.height} "
        f"({args.frames} frames / ~{duration_sec:.1f}s @ {args.fps}fps)..."
    )
    print(f"Generation start time: {gen_start_wall.strftime('%Y-%m-%d %H:%M:%S')}")

    t1 = time.time()
    generator = torch.Generator(device="cuda").manual_seed(args.seed)
    frames = pipe(
        prompt=args.prompt,
        negative_prompt=args.negative_prompt,
        height=args.height,
        width=args.width,
        num_frames=args.frames,
        guidance_scale=args.guidance_scale,
        num_inference_steps=args.steps,
        generator=generator,
    ).frames[0]

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    export_to_video(frames, str(out_path), fps=args.fps)
    gen_end_wall = datetime.now()
    gen_sec = time.time() - t1
    total_sec = time.time() - t0
    peak_gb = torch.cuda.max_memory_allocated() / (1024**3)
    print(f"Saved {out_path} (peak VRAM: {peak_gb:.2f} GB).")
    print(f"Start time:      {gen_start_wall.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"End time:        {gen_end_wall.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Generation time: {gen_sec:.1f}s")
    print(f"Total time (incl. load): {total_sec:.1f}s")

    meta_path = Path(f"{out_path}.meta.json")
    meta = {
        "model": args.model_id,
        "resolution": f"{args.width}x{args.height}",
        "fps": args.fps,
        "frames": args.frames,
        "duration_sec": round(duration_sec, 1),
        "start_time": gen_start_wall.strftime("%Y-%m-%d %H:%M:%S"),
        "end_time": gen_end_wall.strftime("%Y-%m-%d %H:%M:%S"),
        "generation_time_sec": round(gen_sec, 2),
        "total_time_sec": round(total_sec, 2),
        "peak_vram_gb": round(peak_gb, 2),
    }
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
