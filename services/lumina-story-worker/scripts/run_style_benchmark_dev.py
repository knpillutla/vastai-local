#!/usr/bin/env python3
"""Generate an 8-second video for each visual style on DEV (Wan2.1-T2V-1.3B) and log timings."""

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
    parser = argparse.ArgumentParser(description="Run 8-second multi-style benchmark on Wan2.1-T2V-1.3B.")
    parser.add_argument("--prompts", default="/workspace/style_prompts.json", help="Path to style_prompts.json")
    parser.add_argument("--output-dir", default="/workspace/outputs/benchmark", help="Output directory for MP4s")
    parser.add_argument("--model-id", default="Wan-AI/Wan2.1-T2V-1.3B-Diffusers")
    parser.add_argument("--width", type=int, default=832, help="Video width (default: 832; use 1280 for 720p)")
    parser.add_argument("--height", type=int, default=480, help="Video height (default: 480; use 720 for 720p)")
    parser.add_argument("--frames", type=int, default=129, help="Frames (129 = 8.0s at 16fps; 4k+1)")
    parser.add_argument("--fps", type=int, default=16)
    parser.add_argument("--steps", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is not available.")

    try:
        torch.backends.cuda.preferred_linalg_library("magma")
    except Exception:
        pass

    prompts = json.loads(Path(args.prompts).read_text(encoding="utf-8"))
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    gpu_name = torch.cuda.get_device_name(0)
    vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024**3)
    print(f"GPU: {gpu_name} ({vram_gb:.1f} GB VRAM)")
    print(f"Loading {args.model_id} once for {len(prompts)} styles ({args.width}x{args.height}, {args.frames} frames @ {args.fps}fps)...")

    t_load0 = time.time()
    vae = AutoencoderKLWan.from_pretrained(args.model_id, subfolder="vae", torch_dtype=torch.float32)
    pipe = WanPipeline.from_pretrained(args.model_id, vae=vae, torch_dtype=torch.bfloat16)
    if vram_gb <= 16.5:
        pipe.enable_model_cpu_offload()
        if hasattr(pipe.vae, "enable_tiling"):
            pipe.vae.enable_tiling()
    else:
        pipe.to("cuda")
    load_sec = time.time() - t_load0
    print(f"Model loaded in {load_sec:.1f}s.\n")

    negative_prompt = (
        "Bright tones, overexposed, static, blurred details, subtitles, "
        "worst quality, low quality, JPEG compression residue, ugly, deformed."
    )

    results = []
    bench_start = time.time()
    for idx, item in enumerate(prompts, start=1):
        style = item["style"]
        prompt = item["prompt"]
        out_path = out_dir / f"dev_{style}.mp4"
        print(f"[{idx}/{len(prompts)}] Generating style '{style}' -> {out_path.name}")

        start_wall = datetime.now()
        t0 = time.time()
        torch.cuda.reset_peak_memory_stats()
        generator = torch.Generator(device="cuda").manual_seed(args.seed)
        frames = pipe(
            prompt=prompt,
            negative_prompt=negative_prompt,
            height=args.height,
            width=args.width,
            num_frames=args.frames,
            guidance_scale=5.0,
            num_inference_steps=args.steps,
            generator=generator,
        ).frames[0]
        export_to_video(frames, str(out_path), fps=args.fps)
        elapsed = time.time() - t0
        end_wall = datetime.now()
        peak_gb = torch.cuda.max_memory_allocated() / (1024**3)
        duration_sec = round((args.frames - 1) / args.fps, 1)

        record = {
            "style": style,
            "file": out_path.name,
            "model": args.model_id,
            "resolution": f"{args.width}x{args.height}",
            "duration_sec": duration_sec,
            "start_time": start_wall.strftime("%Y-%m-%d %H:%M:%S"),
            "end_time": end_wall.strftime("%Y-%m-%d %H:%M:%S"),
            "generation_time_sec": round(elapsed, 2),
            "peak_vram_gb": round(peak_gb, 2),
        }
        Path(f"{out_path}.meta.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        results.append(record)
        print(f"  Done '{style}' in {elapsed:.1f}s (peak VRAM: {peak_gb:.2f} GB)\n")

    total_bench = time.time() - bench_start
    summary = {
        "env": "dev",
        "gpu": gpu_name,
        "model": args.model_id,
        "resolution": f"{args.width}x{args.height}",
        "target_duration_sec": round((args.frames - 1) / args.fps, 1),
        "model_load_sec": round(load_sec, 2),
        "total_generation_sec": round(total_bench, 2),
        "total_with_load_sec": round(load_sec + total_bench, 2),
        "videos": results,
    }
    (out_dir / "benchmark_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    lines = [
        f"DEV Benchmark Summary ({args.model_id} on {gpu_name})",
        f"Resolution: {args.width}x{args.height} | Duration: {summary['target_duration_sec']}s | Model load: {load_sec:.1f}s",
        "",
        f"{'Style':<20} {'File':<28} {'Gen Time':>10} {'Peak VRAM':>10}",
        "-" * 72,
    ]
    for r in results:
        lines.append(
            f"{r['style']:<20} {r['file']:<28} {r['generation_time_sec']:>9.1f}s {r['peak_vram_gb']:>8.2f}GB"
        )
    lines.append("-" * 72)
    lines.append(f"Total generation time ({len(results)} videos): {total_bench:.1f}s ({total_bench/60:.1f} min)")
    lines.append(f"Total incl. model load: {load_sec + total_bench:.1f}s ({(load_sec + total_bench)/60:.1f} min)")
    report = "\n".join(lines) + "\n"
    (out_dir / "benchmark_summary.txt").write_text(report, encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
