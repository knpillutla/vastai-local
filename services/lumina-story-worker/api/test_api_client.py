#!/usr/bin/env python3
"""Sample REST API client: submit a video job, poll until completed, and download the MP4.

Uses only the Python standard library. If --prompt is omitted, automatically generates
a fresh, unique prompt every time.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from vast_client import (  # noqa: E402
    DEFAULT_CONFIG_PATH,
    VastAPIError,
    VastClient,
    VastConfigError,
    get_state_path,
    load_config,
    load_state,
)

SUBJECTS = [
    "a young explorer with a glowing lantern",
    "a sleek silver fox with luminous eyes",
    "a tiny steampunk airship",
    "a lone samurai carrying a paper umbrella",
    "a curious mechanical owl",
    "a floating crystal whale",
    "a street musician playing a violin",
    "a red vintage train",
]

ACTIONS = [
    "gliding gracefully across",
    "sprinting joyfully through",
    "drifting peacefully over",
    "pausing in wonder beside",
    "weaving smoothly between",
    "soaring effortlessly above",
]

SETTINGS = [
    "a sunlit valley of swaying wildflowers",
    "a rain-slicked neon alleyway at midnight",
    "towering clouds above a calm ocean at golden hour",
    "an ancient bamboo forest filled with fireflies",
    "a snowy mountain village with warm glowing windows",
    "a bustling rooftop market overlooking a harbor",
    "a misty canyon with cascading waterfalls",
]

CAMERA_AND_LIGHTING = [
    "cinematic sweeping drone shot, volumetric sunbeams, crisp motion",
    "smooth tracking shot, dramatic twilight reflections, rich colors",
    "gentle camera orbit, soft rim lighting, drifting petals in the wind",
    "dynamic low-angle dolly shot, atmospheric mist, ultra-detailed",
]


def generate_random_prompt() -> str:
    return (
        f"{random.choice(SUBJECTS)} {random.choice(ACTIONS)} {random.choice(SETTINGS)}, "
        f"{random.choice(CAMERA_AND_LIGHTING)}."
    )


def parse_args() -> argparse.Namespace:
    default_dest = str(Path.home() / "Downloads")
    parser = argparse.ArgumentParser(
        description="Submit a video job to the REST API, poll until done, and download the MP4."
    )
    parser.add_argument("--prompt", default=None, help="Text prompt (auto-generates a new random prompt if omitted).")
    parser.add_argument("--negative-prompt", default=None, help="Optional negative prompt.")
    parser.add_argument("--style", default="anime", help="Style preset (default: anime; use 'none' with --image).")
    parser.add_argument("--duration", type=int, default=5, help="Duration in seconds, 1..12 (default: 5).")
    parser.add_argument(
        "--format",
        dest="video_format",
        choices=["long", "short"],
        default="long",
        help="Video aspect format: 'long' (16:9 landscape) or 'short' (9:16 vertical for YouTube Shorts/Reels).",
    )
    parser.add_argument(
        "--resolution",
        choices=["720p", "1080p"],
        default="1080p",
        help="Target resolution: '720p' (1280x768 / 768x1280, ~2.5x faster) or '1080p' (1920x1088 / 1088x1920).",
    )
    parser.add_argument("--model", default=None, help="Model name (default: ltx-2.5 on prod, wan-2.1 on dev).")
    parser.add_argument("--image", default=None, help="Optional local reference image (.png/.jpg/.webp) for image-to-video (frame 0).")
    parser.add_argument("--image-strength", type=float, default=1.0, help="Start reference image conditioning strength 0.1..1.0 (default: 1.0).")
    parser.add_argument("--end-image", default=None, help="Optional ending keyframe image (.png/.jpg/.webp) for LTX-2.5 start->end interpolation.")
    parser.add_argument("--end-image-strength", type=float, default=0.9, help="End reference image conditioning strength 0.1..1.0 (default: 0.9).")
    parser.add_argument("--audio", default=None, help="Optional local audio file (.mp3/.wav) for beat-synced / lip-synced audio-to-video.")
    parser.add_argument("--audio-start-time", type=float, default=0.0, help="Start offset in seconds within --audio (default: 0.0).")
    parser.add_argument("--no-audio", action="store_true", help="Strip audio track from output MP4 (video-only for mixing your own music).")
    parser.add_argument("--seed", type=int, default=None, help="Optional random seed.")
    parser.add_argument("--url", default=None, help="API base URL (auto-discovered from Vast.ai instance if omitted).")
    parser.add_argument("-e", "--env", default="prod", help="Environment to auto-discover URL from (default: prod).")
    parser.add_argument("-c", "--config", default=str(DEFAULT_CONFIG_PATH), help="Path to config.toml.")
    parser.add_argument("--port", type=int, default=8080, help="Container API port (default: 8080).")
    parser.add_argument("--api-key", default="", help="Optional Bearer token if VIDEO_API_KEY is enabled.")
    parser.add_argument("--poll-interval", type=int, default=5, help="Seconds between status polls (default: 5).")
    parser.add_argument("--dest", default=default_dest, help=f"Download directory (default: {default_dest}).")
    return parser.parse_args()


def discover_api_url(config_path: str, env_name: str, port: int) -> str:
    config = load_config(config_path)
    state_path = get_state_path(config, config_path)
    tracked = [item for item in load_state(state_path) if item.get("env") == env_name]
    if not tracked:
        raise RuntimeError(
            f"No tracked '{env_name}' instance found. Pass --url http://... or provision an instance first."
        )
    inst_id = int(tracked[-1]["id"])
    client = VastClient(config["account"]["api_key"], config["account"]["api_base_url"])
    inst = client.get_instance(inst_id)
    if not inst:
        raise RuntimeError(f"Instance {inst_id} not found on Vast.ai.")
    public_ip = inst.get("public_ipaddr")
    mapped = (inst.get("ports") or {}).get(f"{port}/tcp")
    if public_ip and isinstance(mapped, list) and mapped and mapped[0].get("HostPort"):
        public_url = f"http://{public_ip}:{mapped[0]['HostPort']}"
        try:
            with urllib.request.urlopen(f"{public_url}/health", timeout=2.5):
                return public_url
        except Exception:
            local_url = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(f"{local_url}/health", timeout=1.5):
                    return local_url
            except Exception:
                return public_url
    return f"http://127.0.0.1:{port}"


def api_json(method: str, url: str, payload: dict | None = None, api_key: str = "") -> dict:
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def api_multipart(url: str, fields: dict[str, str], files: dict[str, Path], api_key: str = "") -> dict:
    boundary = f"----VastApiBoundary{random.randint(100000, 999999)}"
    body = bytearray()
    for name, val in fields.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n'.encode())
    for name, fpath in files.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(
            f'Content-Disposition: form-data; name="{name}"; filename="{fpath.name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n".encode()
        )
        body.extend(fpath.read_bytes())
        body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())

    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Accept": "application/json",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, data=bytes(body), headers=headers, method="POST")
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            if attempt >= 3:
                raise
            time.sleep(3 * attempt)


def main() -> int:
    args = parse_args()

    try:
        base_url = (args.url or discover_api_url(args.config, args.env, args.port)).rstrip("/")
    except (VastConfigError, VastAPIError, RuntimeError) as exc:
        print(f"Error resolving API URL: {exc}", file=sys.stderr)
        return 1

    prompt = args.prompt or generate_random_prompt()
    model = args.model or ("ltx-2.5" if args.env == "prod" else "wan-2.1")
    seed = args.seed if args.seed is not None else random.randint(1, 999999)

    if args.resolution == "720p":
        width, height = (768, 1280) if args.video_format == "short" else (1280, 768)
    else:
        width, height = (1088, 1920) if args.video_format == "short" else (1920, 1088)

    payload = {
        "model": model,
        "prompt": prompt,
        "negative_prompt": args.negative_prompt,
        "duration": args.duration,
        "style": args.style,
        "width": width,
        "height": height,
        "seed": seed,
        "disable_audio": bool(args.no_audio),
    }

    print(f"API Base URL: {base_url}")
    print(f"Model:        {model}")
    print(f"Format:       {args.video_format} ({width}x{height})")
    print(f"Style:        {args.style}")
    print(f"Duration:     {args.duration}s")
    if args.image:
        print(f"Ref Image:    {args.image} (strength={args.image_strength})")
    if args.end_image:
        print(f"End Image:    {args.end_image} (strength={args.end_image_strength})")
    if args.audio:
        print(f"Audio Track:  {args.audio} (start={args.audio_start_time}s, duration={args.duration}s)")
    print(f"Prompt:       {prompt}")
    dest_dir = Path(args.dest).expanduser()
    dest_dir.mkdir(parents=True, exist_ok=True)
    pending_file = dest_dir / ".pending_gpu_job.json"
    import hashlib as _hl
    req_sig = _hl.sha256(f"{prompt}|{args.duration}|{width}x{height}|{args.image or ''}".encode("utf-8")).hexdigest()[:16]

    job: dict | None = None
    if pending_file.exists():
        try:
            saved = json.loads(pending_file.read_text(encoding="utf-8"))
            if saved.get("sig") == req_sig and saved.get("job_id"):
                check_st = api_json("GET", f"{base_url}/jobs/{saved['job_id']}", api_key=args.api_key)
                if check_st.get("status") in {"queued", "running", "completed"}:
                    job = {"job_id": saved["job_id"], "status": check_st["status"]}
                    print(f"\n[1/3] Re-attaching to existing Vast.ai GPU job_id={saved['job_id']} (status={check_st['status']}) — skipping duplicate submission!")
        except Exception:
            pass

    if job is None:
        print("\n[1/3] Submitting job...")
        try:
            if args.audio:
                audio_path = Path(args.audio).expanduser()
                if not audio_path.exists():
                    print(f"Error: audio file not found: {audio_path}", file=sys.stderr)
                    return 1
                files: dict[str, Path] = {"audio": audio_path}
                if args.image:
                    img_path = Path(args.image).expanduser()
                    if not img_path.exists():
                        print(f"Error: reference image not found: {img_path}", file=sys.stderr)
                        return 1
                    files["image"] = img_path
                fields = {
                    "prompt": prompt,
                    "style": args.style,
                    "duration": str(args.duration),
                    "audio_start_time": str(args.audio_start_time),
                    "width": str(width),
                    "height": str(height),
                    "seed": str(seed),
                }
                if args.negative_prompt:
                    fields["negative_prompt"] = args.negative_prompt
                job = api_multipart(
                    f"{base_url}/jobs/audio",
                    fields=fields,
                    files=files,
                    api_key=args.api_key,
                )
            elif args.image:
                img_path = Path(args.image).expanduser()
                if not img_path.exists():
                    print(f"Error: reference image not found: {img_path}", file=sys.stderr)
                    return 1
                files_img: dict[str, Path] = {"image": img_path}
                fields_img = {
                    "prompt": prompt,
                    "style": args.style,
                    "duration": str(args.duration),
                    "image_strength": str(args.image_strength),
                    "width": str(width),
                    "height": str(height),
                    "seed": str(seed),
                    "disable_audio": "true" if args.no_audio else "false",
                }
                if args.end_image:
                    end_p = Path(args.end_image).expanduser()
                    if not end_p.exists():
                        print(f"Error: end reference image not found: {end_p}", file=sys.stderr)
                        return 1
                    files_img["end_image"] = end_p
                    fields_img["end_image_strength"] = str(args.end_image_strength)
                job = api_multipart(
                    f"{base_url}/jobs/image",
                    fields=fields_img,
                    files=files_img,
                    api_key=args.api_key,
                )
            else:
                job = api_json("POST", f"{base_url}/jobs", payload=payload, api_key=args.api_key)
        except urllib.error.URLError as exc:
            print(f"Failed to submit job to {base_url}: {exc}", file=sys.stderr)
            return 1
        print(f"Submitted! job_id={job['job_id']}, status={job['status']}")
        try:
            pending_file.write_text(json.dumps({"job_id": job["job_id"], "sig": req_sig, "base_url": base_url}), encoding="utf-8")
        except Exception:
            pass

    job_id = job["job_id"]

    print(f"\n[2/3] Polling {base_url}/jobs/{job_id} every {args.poll_interval}s...")
    poll_start = time.perf_counter()
    while True:
        status_data = api_json("GET", f"{base_url}/jobs/{job_id}", api_key=args.api_key)
        st = status_data["status"]
        elapsed = time.perf_counter() - poll_start
        print(f"  [{elapsed:6.1f}s] status={st}")

        if st == "completed":
            print(f"\nJob completed! Generation time: {status_data.get('generation_time_sec')}s")
            break
        if st == "failed":
            pending_file.unlink(missing_ok=True)
            print(f"\nJob failed: {status_data.get('error')}", file=sys.stderr)
            return 1
        time.sleep(args.poll_interval)

    local_file = dest_dir / f"{job_id}_{args.style}.mp4"

    print(f"\n[3/3] Downloading MP4 to {local_file}...")
    dl_start_wall = datetime.now()
    dl_start = time.perf_counter()
    headers = {"Authorization": f"Bearer {args.api_key}"} if args.api_key else {}
    req = urllib.request.Request(f"{base_url}/jobs/{job_id}/download", headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=300) as resp, local_file.open("wb") as out_f:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out_f.write(chunk)

    dl_elapsed = time.perf_counter() - dl_start
    dl_end_wall = datetime.now()
    pending_file.unlink(missing_ok=True)
    size_mb = local_file.stat().st_size / (1024 * 1024)
    speed = size_mb / dl_elapsed if dl_elapsed > 0 else 0.0

    print(f"\nSaved: {local_file} ({size_mb:.2f} MB, {speed:.2f} MB/s)")
    print(f"Video creation time: {status_data.get('generation_time_sec')}s")
    print(f"Download start:      {dl_start_wall.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Download end:        {dl_end_wall.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Total download time: {dl_elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
