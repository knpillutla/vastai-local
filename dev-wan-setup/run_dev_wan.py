import argparse
import json
import math
import os
import random
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime

def run_cmd(cmd):
    print(f"Running: {' '.join(cmd)}")
    subprocess.run(cmd, check=True)

def load_ssh_config(script_dir, cli_host=None, cli_port=None):
    if cli_host and cli_port:
        return cli_host, str(cli_port)

    cfg_path = os.path.join(script_dir, "vast_config.json")
    if not os.path.exists(cfg_path):
        raise FileNotFoundError(
            f"Config file not found: {cfg_path}\nCreate vast_config.json with your Vast.ai SSH details."
        )

    with open(cfg_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    host = cli_host or cfg.get("host", "").strip()
    port = str(cli_port or cfg.get("port", "")).strip()
    ssh_cmd = cfg.get("ssh_command", "").strip()

    if ssh_cmd and (not host or not port):
        p_match = re.search(r"-p\s+(\d+)", ssh_cmd)
        h_match = re.search(r"root@([^\s]+)", ssh_cmd)
        if p_match and not port:
            port = p_match.group(1)
        if h_match and not host:
            host = h_match.group(1)

    if not host or not port:
        raise ValueError(
            f"Missing host or port in {cfg_path}. Paste your Vast.ai 'ssh -p ... root@...' string into 'ssh_command'."
        )
    return host, port

def find_ffmpeg():
    sys_ff = shutil.which("ffmpeg")
    if sys_ff:
        return sys_ff
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        raise RuntimeError(
            "FFmpeg not found locally. Run: pip install imageio-ffmpeg"
        )

def stream_remote_log(ssh, target, stop_event):
    cmd = ssh + [target, "tail -n 0 -f /workspace/server.log"]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        while not stop_event.is_set():
            line = proc.stdout.readline()
            if not line:
                time.sleep(0.2)
                continue
            print(f"  [GPU] {line.rstrip()}", flush=True)
    finally:
        proc.terminate()

def concat_clips_locally(clip_paths, final_out_path, target_total_sec=0):
    ffmpeg_bin = find_ffmpeg()
    work_dir = os.path.dirname(final_out_path)
    list_file = os.path.join(work_dir, "_concat_list.txt")

    clip_dur = 5.0
    repeats = max(1, math.ceil(target_total_sec / (len(clip_paths) * clip_dur))) if target_total_sec > 0 else 1

    with open(list_file, "w", encoding="utf-8") as f:
        for _ in range(repeats):
            for p in clip_paths:
                safe_p = os.path.abspath(p).replace("\\", "/").replace("'", "'\\''")
                f.write(f"file '{safe_p}'\n")

    try:
        cmd = [
            ffmpeg_bin, "-y",
            "-f", "concat", "-safe", "0",
            "-i", list_file,
            "-c", "copy",
            final_out_path,
        ]
        if target_total_sec > 0:
            cmd.extend(["-t", str(target_total_sec)])
        run_cmd(cmd)
    finally:
        if os.path.exists(list_file):
            os.remove(list_file)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["t2v", "i2v", "img", "multi", "animate"], default="multi")
    p.add_argument("--aspect", choices=["portrait", "landscape"], default="landscape")
    p.add_argument("--seconds", type=int, default=5)
    p.add_argument("--scenes", type=int, default=4, help="Number of 5s scenes for multi mode")
    p.add_argument("--total-seconds", type=int, default=0, help="Optional loop target duration (e.g. 10800 for 3 hrs)")
    p.add_argument("--fast", action="store_true", default=True)
    p.add_argument("--hq", action="store_true", help="Use 30-step high quality instead of 4-step fast")
    p.add_argument("--image", default=None, help="Local image path for animate mode")
    p.add_argument("--output-dir", required=True)
    p.add_argument("--host", default=None, help="Optional override for vast_config.json")
    p.add_argument("--port", default=None, help="Optional override for vast_config.json")
    p.add_argument("--prompt", required=True)
    p.add_argument("--motion", default=None)
    p.add_argument("--seed", type=int, default=-1)
    p.add_argument("--setup-only", action="store_true")
    p.add_argument("--restart-server", action="store_true")
    args = p.parse_args()

    script_dir = os.path.dirname(os.path.abspath(__file__))
    vast_host, vast_port = load_ssh_config(script_dir, args.host, args.port)
    print(f"Target Vast.ai Instance: root@{vast_host}:{vast_port}")

    clean_out_dir = args.output_dir.strip('"').rstrip("\\/")
    os.makedirs(clean_out_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    ssh_opts = [
        "-o", "StrictHostKeyChecking=no",
        "-o", "ServerAliveInterval=30",
        "-o", "ServerAliveCountMax=120",
    ]
    ssh = ["ssh"] + ssh_opts + ["-p", vast_port]
    scp = ["scp"] + ssh_opts + ["-P", vast_port]
    target = f"root@{vast_host}"
    local_server = os.path.join(script_dir, "server.py")

    # 1. Verify & install remote dependencies
    setup_cmd = (
        "mkdir -p /workspace/models && "
        "python -c 'import torch, torchvision, diffusers, transformers, accelerate, safetensors, peft, imageio, imageio_ffmpeg, cv2, huggingface_hub' 2>/dev/null || "
        "pip install -U torch torchvision diffusers transformers accelerate safetensors peft pillow imageio imageio-ffmpeg opencv-python 'huggingface_hub[cli]'"
    )
    if args.mode in ("i2v", "img", "multi") or args.setup_only:
        setup_cmd += (
            " && if [ ! -f /workspace/models/ponyRealism_V23.safetensors ] || [ $(stat -c%s /workspace/models/ponyRealism_V23.safetensors) -lt 1000000000 ]; then "
            "rm -f /workspace/models/ponyRealism_V23.safetensors && "
            "(hf download ronnypala223/pony ponyRealism_V23.safetensors --local-dir /workspace/models || "
            "huggingface-cli download ronnypala223/pony ponyRealism_V23.safetensors --local-dir /workspace/models); "
            "fi"
        )
    run_cmd(ssh + [target, setup_cmd])

    # 2. Upload server.py and safely restart via /proc if requested
    run_cmd(scp + [local_server, f"{target}:/workspace/server.py"])

    restart_flag = ""
    if args.restart_server:
        restart_flag = (
            "python -c 'import os, signal; "
            "[os.kill(int(p), signal.SIGKILL) for p in os.listdir(\"/proc\") if p.isdigit() and int(p) != os.getpid() "
            "and b\"/workspace/server.py\" in open(f\"/proc/{p}/cmdline\", \"rb\").read().split(b\"\\x00\")]' 2>/dev/null || true; "
            "sleep 2; "
            "nvidia-smi --query-gpu=memory.used,memory.free --format=csv; "
        )

    health_url = "http://127.0.0.1" + ":8000/health"
    start_srv = (
        f"{restart_flag}"
        f"if ! curl -sf {health_url} >/dev/null; then "
        f"nohup python -u /workspace/server.py > /workspace/server.log 2>&1 < /dev/null & "
        f"for i in $(seq 1 30); do curl -sf {health_url} >/dev/null && break; sleep 1; done; "
        f"fi"
    )
    run_cmd(ssh + [target, start_srv])

    if args.setup_only:
        print("\nSetup complete and persistent server running!")
        return

    server_url = "http://127.0.0.1" + ":8000"
    trigger_cmd = (
        f"python -c 'import sys, urllib.request; "
        f"req = urllib.request.Request(\"{server_url}\", data=sys.stdin.buffer.read(), headers={{\"Content-Type\": \"application/json\"}}); "
        f"print(urllib.request.urlopen(req).read().decode())'"
    )

    if args.mode == "multi":
        raw_prompts = [s.strip() for s in args.prompt.split(";") if s.strip()]
        scene_prompts = raw_prompts if len(raw_prompts) > 1 else [raw_prompts[0]] * max(1, args.scenes)

        items = []
        for idx, sc_prompt in enumerate(scene_prompts, start=1):
            sc_seed = (args.seed + idx - 1) if args.seed != -1 else random.randint(1, 2_000_000_000)
            items.append({
                "prompt": sc_prompt,
                "motion": args.motion,
                "seed": sc_seed,
                "seconds": 5,
                "out_prefix": f"/workspace/out_{stamp}_s{idx:02d}",
            })

        use_fast = False if args.hq else True
        payload = json.dumps({
            "mode": "batch_i2v",
            "aspect": args.aspect,
            "fast": args.fast,
            "items": items,
            "fast": use_fast
        })

        print(f"\n=== Running Two-Phase Batch ({len(items)} scenes | {args.aspect}) ===")
        stop_event = threading.Event()
        log_thread = threading.Thread(target=stream_remote_log, args=(ssh, target, stop_event), daemon=True)
        log_thread.start()
        try:
            subprocess.run(ssh + [target, trigger_cmd], input=payload.encode("utf-8"), check=True)
        finally:
            stop_event.set()
            log_thread.join(timeout=2)

        downloaded_videos = []
        remote_files = []
        for idx, item in enumerate(items, start=1):
            for ext in (".png", ".mp4"):
                r_file = f"{item['out_prefix']}{ext}"
                l_file = os.path.join(clean_out_dir, f"gen_{stamp}_s{idx:02d}{ext}")
                run_cmd(scp + [f"{target}:{r_file}", l_file])
                remote_files.append(r_file)
                if ext == ".mp4":
                    downloaded_videos.append(l_file)

        run_cmd(ssh + [target, f"rm -f {' '.join(remote_files)}"])

        final_mp4 = os.path.join(clean_out_dir, f"final_{stamp}.mp4")
        print(f"\n=== Concatenating {len(downloaded_videos)} clips locally with FFmpeg ===")
        concat_clips_locally(downloaded_videos, final_mp4, target_total_sec=args.total_seconds)
        print(f"\nDone! Final concatenated video saved to: {os.path.abspath(final_mp4)}")

    else:
        remote_prefix = f"/workspace/out_{stamp}"
        remote_input_img = None

        if args.mode == "animate":
            if not args.image:
                raise ValueError("--image path is required for animate mode")
            clean_img_path = args.image.strip('"')
            if not os.path.exists(clean_img_path):
                raise FileNotFoundError(f"Input image not found: {clean_img_path}")
            ext_in = os.path.splitext(clean_img_path)[1] or ".png"
            remote_input_img = f"/workspace/in_{stamp}{ext_in}"
            run_cmd(scp + [clean_img_path, f"{target}:{remote_input_img}"])

        payload = json.dumps({
            "mode": args.mode,
            "aspect": args.aspect,
            "seconds": args.seconds,
            "fast": args.fast,
            "prompt": args.prompt,
            "motion": args.motion or args.prompt,
            "input_image": remote_input_img,
            "seed": args.seed,
            "out_prefix": remote_prefix,
        })

        print(f"\n=== Generating ({args.mode} | {args.aspect} | {args.seconds}s) ===")
        stop_event = threading.Event()
        log_thread = threading.Thread(target=stream_remote_log, args=(ssh, target, stop_event), daemon=True)
        log_thread.start()
        try:
            subprocess.run(ssh + [target, trigger_cmd], input=payload.encode("utf-8"), check=True)
        finally:
            stop_event.set()
            log_thread.join(timeout=2)

        exts = (".png", ".mp4") if args.mode == "i2v" else ((".png",) if args.mode == "img" else (".mp4",))
        for ext in exts:
            run_cmd(scp + [f"{target}:{remote_prefix}{ext}", os.path.join(clean_out_dir, f"gen_{stamp}{ext}")])

        files_to_rm = [f"{remote_prefix}{ext}" for ext in exts]
        if remote_input_img:
            files_to_rm.append(remote_input_img)
        run_cmd(ssh + [target, f"rm -f {' '.join(files_to_rm)}"])
        print(f"\nDone! Saved to: {os.path.abspath(clean_out_dir)}")

if __name__ == "__main__":
    main()
