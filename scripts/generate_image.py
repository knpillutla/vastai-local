#!/usr/bin/env python3
"""Generate standalone images directly on Vast.ai GPU (zimage, flux, qwen, omnigen2) — no storyboard or LLM needed."""

from __future__ import annotations

import argparse
import os
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(PROJECT_ROOT / "api"))

from test_api_client import discover_api_url  # noqa: E402
from vast_client import DEFAULT_CONFIG_PATH  # noqa: E402

FORMAT_DIMS = {
    "short": (1088, 1920),
    "long": (1920, 1088),
    "square": (1024, 1024),
}


def parse_args() -> argparse.Namespace:
    default_dest = str(Path.home() / "Downloads" / "vast-images")
    parser = argparse.ArgumentParser(
        description="Generate or edit standalone images on Vast.ai GPU (zimage, flux, qwen, omnigen2) without a storyboard."
    )
    parser.add_argument("-p", "--prompt", default=None, help="Image prompt text (or motion prompt when using --image-folder / --image-name).")
    parser.add_argument(
        "--image-folder",
        "--folder",
        "--from-folder",
        default=None,
        dest="image_folder",
        help="Animate existing images from this folder with LTX-2.5 (skips image generation). Combine with --image-name to target specific file(s).",
    )
    parser.add_argument(
        "--image-name",
        action="append",
        default=[],
        help="Specific image filename(s), glob pattern(s) (e.g. 'scene_*.png'), or full path(s) to animate with LTX-2.5 (skips image generation).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Re-render MP4 even if <image_stem>.mp4 already exists (when animating existing images).",
    )
    parser.add_argument(
        "-m",
        "--model",
        choices=["zimage", "flux", "qwen", "omnigen2"],
        default="zimage",
        help="Local Vast.ai GPU image model (default: zimage).",
    )
    parser.add_argument(
        "--format",
        choices=["short", "long", "square"],
        default="long",
        help="Aspect preset: long (1920x1088 16:9 1080p, default), short (1088x1920 9:16 1080p), square (1024x1024).",
    )
    parser.add_argument("--width", type=int, default=None, help="Optional explicit width override (multiple of 16).")
    parser.add_argument("--height", type=int, default=None, help="Optional explicit height override (multiple of 16).")
    parser.add_argument("--negative-prompt", default="", help="Optional negative prompt (used by qwen/omnigen2).")
    parser.add_argument(
        "--image",
        action="append",
        default=[],
        help="Optional reference image path(s) for editing (flux/qwen/omnigen2). Can be passed multiple times.",
    )
    parser.add_argument("-n", "--count", type=int, default=1, help="Number of image variations to generate (default: 1).")
    parser.add_argument("--seed", type=int, default=None, help="Optional fixed seed (random by default).")
    parser.add_argument("--steps", type=int, default=None, help="Optional inference steps override.")
    parser.add_argument("-o", "--out", default=None, help="Optional exact output PNG path (when --count 1).")
    parser.add_argument("--dest", default=default_dest, help=f"Output folder (default: {default_dest}).")
    parser.add_argument("-e", "--env", default="prod", help="Vast.ai environment (default: prod).")
    parser.add_argument("-c", "--config", default=str(DEFAULT_CONFIG_PATH), help="Path to config.toml.")
    parser.add_argument("--url", default=None, help="Optional API base URL override.")
    parser.add_argument("--api-key", default="", help="Optional Bearer token.")
    parser.add_argument(
        "--video",
        "--animate",
        action="store_true",
        dest="video",
        help="Automatically feed each generated image into the LTX-2.5 motion/video model after creating it.",
    )
    parser.add_argument(
        "--ask-video",
        action="store_true",
        help="After generating each image, pause and ask [y/N] whether to animate it with LTX-2.5 (so you can inspect it first).",
    )
    parser.add_argument(
        "--video-prompt",
        default=None,
        help="Optional motion/dialogue prompt for LTX-2.5 when --video or --ask-video is used (defaults to --prompt).",
    )
    parser.add_argument("--video-model", default="ltx-2.5", help="Motion model name (default: ltx-2.5).")
    parser.add_argument("--duration", type=int, default=6, help="Video duration in seconds (1..12, default: 6).")
    parser.add_argument(
        "--resolution",
        choices=["720p", "1080p"],
        default="720p",
        help="Video resolution when animating (default: 720p).",
    )
    parser.add_argument(
        "--image-strength",
        type=float,
        default=1.0,
        help="Image conditioning strength for LTX-2.5 (default: 1.0).",
    )
    parser.add_argument("--no-audio", action="store_true", help="Disable audio on the generated video.")
    return parser.parse_args()


def _cancel_gpu(base_url: str, api_key: str) -> None:
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(f"{base_url}/gpu/cancel", data=b"", headers=headers, method="POST")
    try:
        urllib.request.urlopen(req, timeout=8).read()
    except Exception:
        pass


def _call_images_edit(
    base_url: str,
    *,
    model: str,
    prompt: str,
    dest_path: Path,
    width: int,
    height: int,
    seed: int,
    negative_prompt: str = "",
    steps: int | None = None,
    ref_images: list[Path] | None = None,
    api_key: str = "",
) -> Path:
    boundary = f"----VastImgBoundary{int(time.time() * 1000)}"
    body = bytearray()

    def _add_field(name: str, value: str) -> None:
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())

    _add_field("model", model)
    _add_field("prompt", prompt)
    _add_field("width", str(width))
    _add_field("height", str(height))
    _add_field("seed", str(seed))
    if negative_prompt:
        _add_field("negative_prompt", negative_prompt)
    if steps is not None:
        _add_field("steps", str(steps))

    for img_path in ref_images or []:
        if not img_path.exists():
            raise FileNotFoundError(f"Reference image not found: {img_path}")
        mime = "image/jpeg" if img_path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(
            f'Content-Disposition: form-data; name="images"; filename="{img_path.name}"\r\n'
            f"Content-Type: {mime}\r\n\r\n".encode()
        )
        body.extend(img_path.read_bytes())
        body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())

    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(f"{base_url}/images/edit", data=bytes(body), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=600) as resp:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(resp.read())
    return dest_path


def _detect_image_format(img_path: Path, default_fmt: str) -> str:
    """Detect 'short' (portrait) vs 'long' (landscape) from PNG/image dimensions."""
    try:
        data = img_path.read_bytes()[:32]
        if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
            w = int.from_bytes(data[16:20], "big")
            h = int.from_bytes(data[20:24], "big")
            return "short" if h > w else "long"
    except Exception:
        pass
    try:
        from PIL import Image  # type: ignore

        with Image.open(img_path) as im:
            w, h = im.size
            return "short" if h > w else "long"
    except Exception:
        pass
    return "long" if default_fmt == "long" else "short"


def _animate_image(
    img_path: Path,
    v_prompt: str,
    args: argparse.Namespace,
    *,
    vid_format: str,
) -> tuple[int, Path | None, float]:
    """Feed a single image into LTX-2.5 and rename the downloaded MP4 to <image_stem>.mp4."""
    dur = max(1, min(12, int(args.duration)))
    client_script = PROJECT_ROOT / "api" / "test_api_client.py"
    before_mp4s = set(img_path.parent.glob("*.mp4"))
    v_cmd = [
        sys.executable,
        str(client_script),
        "--env",
        args.env,
        "--config",
        args.config,
        "--model",
        args.video_model,
        "--style",
        "none",
        "--format",
        vid_format,
        "--resolution",
        args.resolution,
        "--duration",
        str(dur),
        "--prompt",
        v_prompt,
        "--image",
        str(img_path),
        "--image-strength",
        str(args.image_strength),
        "--dest",
        str(img_path.parent),
    ]
    if args.url:
        v_cmd.extend(["--url", args.url])
    if args.api_key:
        v_cmd.extend(["--api-key", args.api_key])
    if args.no_audio:
        v_cmd.append("--no-audio")

    print(f"  Feeding '{img_path.name}' into {args.video_model} ({dur}s, {vid_format} {args.resolution})...")
    tv0 = time.perf_counter()
    proc = subprocess.run(v_cmd, check=False)
    v_elapsed = time.perf_counter() - tv0
    if proc.returncode != 0:
        print(f"  Error: video generation failed (exit code {proc.returncode}).", file=sys.stderr)
        return proc.returncode, None, v_elapsed
    new_mp4s = sorted(set(img_path.parent.glob("*.mp4")) - before_mp4s, key=lambda p: p.stat().st_mtime)
    if new_mp4s:
        target_mp4 = img_path.with_suffix(".mp4")
        if target_mp4.exists():
            target_mp4.unlink()
        new_mp4s[-1].rename(target_mp4)
        print(f"  -> Video done in {v_elapsed:.1f}s ({target_mp4})")
        return 0, target_mp4, v_elapsed
    print(f"  -> Video done in {v_elapsed:.1f}s")
    return 0, None, v_elapsed


def _resolve_folder_images(folder: str | None, image_names: list[str]) -> list[Path]:
    exts = {".png", ".jpg", ".jpeg", ".webp"}
    results: list[Path] = []
    seen: set[Path] = set()

    if folder:
        fdir = Path(folder).expanduser()
        if not fdir.exists() or not fdir.is_dir():
            raise FileNotFoundError(f"Image folder not found: {fdir}")
        if image_names:
            for pat in image_names:
                p_direct = Path(pat).expanduser()
                if p_direct.is_absolute() and p_direct.exists():
                    matches = [p_direct]
                else:
                    matches = sorted(fdir.glob(pat))
                    if not matches and (fdir / pat).exists():
                        matches = [fdir / pat]
                for m in matches:
                    if m.is_file() and m.suffix.lower() in exts and m.resolve() not in seen:
                        seen.add(m.resolve())
                        results.append(m)
        else:
            for m in sorted(fdir.iterdir()):
                if m.is_file() and m.suffix.lower() in exts and m.resolve() not in seen:
                    seen.add(m.resolve())
                    results.append(m)
    elif image_names:
        for pat in image_names:
            p = Path(pat).expanduser()
            if p.exists() and p.is_file() and p.suffix.lower() in exts and p.resolve() not in seen:
                seen.add(p.resolve())
                results.append(p)
            else:
                for m in sorted(Path(".").glob(pat)):
                    if m.is_file() and m.suffix.lower() in exts and m.resolve() not in seen:
                        seen.add(m.resolve())
                        results.append(m)
    return results


def main() -> int:
    args = parse_args()

    try:
        base_url = (args.url or discover_api_url(args.config, args.env, 8080)).rstrip("/")
    except Exception as exc:
        print(f"Error: Could not discover Vast.ai API URL ({exc}).", file=sys.stderr)
        return 1

    # Mode 1: Animate existing image(s) from --image-folder and/or --image-name
    if args.image_folder or args.image_name:
        v_prompt = (args.video_prompt or args.prompt or "").strip()
        if not v_prompt:
            print("Error: Provide --prompt or --video-prompt for motion generation.", file=sys.stderr)
            return 2
        try:
            targets = _resolve_folder_images(args.image_folder, args.image_name)
        except FileNotFoundError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if not targets:
            print("Error: No matching images (.png/.jpg/.jpeg/.webp) found.", file=sys.stderr)
            return 1

        print(f"=== Animating {len(targets)} image(s) with {args.video_model} ===")
        batch_t0 = time.perf_counter()
        rendered_count = 0
        try:
            for idx, img_p in enumerate(targets, start=1):
                target_mp4 = img_p.with_suffix(".mp4")
                if target_mp4.exists() and target_mp4.stat().st_size > 0 and not args.overwrite:
                    print(f"[{idx}/{len(targets)}] Skipping (already exists, use --overwrite to re-render): {target_mp4.name}")
                    continue
                vid_fmt = _detect_image_format(img_p, args.format)
                print(f"\n[{idx}/{len(targets)}] Image: {img_p.name}")
                rc, _, _ = _animate_image(img_p, v_prompt, args, vid_format=vid_fmt)
                if rc != 0:
                    return rc
                rendered_count += 1
        except KeyboardInterrupt:
            print("\nInterrupted (Ctrl+C) — cancelling active GPU job on Vast.ai...")
            _cancel_gpu(base_url, args.api_key)
            return 130
        total_sec = time.perf_counter() - batch_t0
        print(f"\nDone: animated {rendered_count}/{len(targets)} image(s) in {total_sec:.1f}s ({total_sec/60:.1f} min).")
        return 0

    # Mode 2: Generate new image(s) on Vast.ai GPU (and optionally animate with --video / --ask-video)
    if not args.prompt:
        print("Error: --prompt is required when generating new images (or pass --image-folder / --image-name).", file=sys.stderr)
        return 2

    w_def, h_def = FORMAT_DIMS[args.format]
    width = args.width or w_def
    height = args.height or h_def
    ref_paths = [Path(p).expanduser() for p in (args.image or [])]

    slug = re.sub(r"[^a-zA-Z0-9]+", "_", args.prompt.lower()).strip("_")[:36] or "image"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest_dir = Path(args.dest).expanduser()
    count = max(1, int(args.count))

    try:
        for i in range(1, count + 1):
            seed = (args.seed + i - 1) if args.seed is not None else random.randint(1, 999999)
            if args.out and count == 1:
                out_path = Path(args.out).expanduser()
            else:
                suffix = f"_{i:02d}" if count > 1 else ""
                out_path = dest_dir / f"{slug}_{args.model}_{ts}{suffix}.png"

            print(f"[{i}/{count}] Generating {width}x{height} image with '{args.model}' (seed={seed}) -> {out_path}")
            t0 = time.perf_counter()
            try:
                _call_images_edit(
                    base_url,
                    model=args.model,
                    prompt=args.prompt,
                    dest_path=out_path,
                    width=width,
                    height=height,
                    seed=seed,
                    negative_prompt=args.negative_prompt,
                    steps=args.steps,
                    ref_images=ref_paths,
                    api_key=args.api_key,
                )
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace").strip()
                print(f"Error ({exc}): {err_body[:800]}", file=sys.stderr)
                return 1
            elapsed = time.perf_counter() - t0
            print(f"  -> Done in {elapsed:.1f}s ({out_path})")

            do_video = bool(args.video)
            v_prompt = (args.video_prompt or args.prompt).strip()
            if not do_video and args.ask_video:
                ans = input(f"Animate '{out_path.name}' with {args.video_model}? [y/N]: ").strip().lower()
                if ans in {"y", "yes"}:
                    do_video = True
                    custom_vp = input("Motion/dialogue prompt (press Enter to reuse image prompt): ").strip()
                    if custom_vp:
                        v_prompt = custom_vp

            if do_video:
                vid_format = "long" if args.format == "long" else "short"
                rc, _, _ = _animate_image(out_path, v_prompt, args, vid_format=vid_format)
                if rc != 0:
                    return rc
    except KeyboardInterrupt:
        print("\nInterrupted (Ctrl+C) — cancelling active GPU job on Vast.ai...")
        _cancel_gpu(base_url, args.api_key)
        return 130

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
