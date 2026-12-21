import os
os.environ.setdefault("PYTORCH_ALLOC_CONF", "expandable_segments:True")

import gc
import json
import math
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
import imageio
import numpy as np
from PIL import Image
import torch
from diffusers import (
    AutoencoderKLWan,
    EulerAncestralDiscreteScheduler,
    StableDiffusionXLPipeline,
    WanImageToVideoPipeline,
    WanPipeline,
)
from diffusers.utils import load_image

# Optional: Set a 5B-compatible Wan 2.2 LoRA repo & weight filename from Hugging Face
WAN_5B_LORA_REPO = ""
WAN_5B_LORA_FILE = ""
WAN_5B_LORA_SCALE = 0.85

CACHE = {"name": None, "pipe": None}

def attach_wan_lora(pipe):
    if not WAN_5B_LORA_REPO:
        return
    kwargs = {"adapter_name": "nsfw"}
    if WAN_5B_LORA_FILE:
        kwargs["weight_name"] = WAN_5B_LORA_FILE
    pipe.load_lora_weights(WAN_5B_LORA_REPO, **kwargs)
    pipe.set_adapters(["nsfw"], adapter_weights=[WAN_5B_LORA_SCALE])

def get_pipe(name):
    if CACHE["name"] == name and CACHE["pipe"] is not None:
        return CACHE["pipe"]

    # Unload previous model to keep 16GB VRAM free
    if CACHE["pipe"] is not None:
        del CACHE["pipe"]
        CACHE["pipe"] = None
        CACHE["name"] = None
        gc.collect()
        torch.cuda.empty_cache()

    is_fast = name.endswith("_fast")
    model_id = (
        "FastVideo/FastWan2.2-TI2V-5B-FullAttn-Diffusers"
        if is_fast
        else "Wan-AI/Wan2.2-TI2V-5B-Diffusers"
    )

    if name == "sdxl":
        pipe = StableDiffusionXLPipeline.from_single_file(
            "/workspace/models/ponyRealism_V23.safetensors",
            dtype=torch.float16,
            use_safetensors=True,
        ).to("cuda")
        pipe.scheduler = EulerAncestralDiscreteScheduler.from_config(pipe.scheduler.config)
        pipe.vae.enable_slicing()
    elif name.startswith("wan_t2v"):
        vae = AutoencoderKLWan.from_pretrained(model_id, subfolder="vae", dtype=torch.float32)
        pipe = WanPipeline.from_pretrained(model_id, vae=vae, dtype=torch.bfloat16)
        attach_wan_lora(pipe)
        pipe.enable_sequential_cpu_offload()
        pipe.vae.enable_tiling()
        pipe.vae.enable_slicing()
    elif name.startswith("wan_i2v"):
        vae = AutoencoderKLWan.from_pretrained(model_id, subfolder="vae", dtype=torch.float32)
        pipe = WanImageToVideoPipeline.from_pretrained(model_id, vae=vae, dtype=torch.bfloat16)
        attach_wan_lora(pipe)
        pipe.enable_sequential_cpu_offload()
        pipe.vae.enable_tiling()
        pipe.vae.enable_slicing()

    CACHE["name"] = name
    CACHE["pipe"] = pipe
    return pipe

def frame_to_uint8(frame):
    if isinstance(frame, Image.Image):
        return np.asarray(frame.convert("RGB"), dtype=np.uint8)
    arr = np.asarray(frame)
    if arr.dtype != np.uint8:
        arr = np.clip(arr * 255.0, 0, 255).astype(np.uint8)
    return arr

def calc_wan_frames(sec, fps=24):
    raw = max(1, sec) * fps
    return ((raw - 1) // 4) * 4 + 1

def generate_sdxl_image(sdxl, prompt, out_png, width, height, gen):
    img_prompt = (
        prompt
        if "score_9" in prompt
        else f"score_9, score_8_up, score_7_up, source_real, {prompt}, photorealistic"
    )
    human_words = (
        "girl", "woman", "boy", "man", "person", "people",
        "couple", "portrait", "1girl", "1boy", "nude", "naked",
        "lady", "guy", "female", "male", "model", "human"
    )
    is_human = any(w in prompt.lower() for w in human_words)

    neg = "score_6, score_5, score_4, anime, cartoon, 3d, render, deformed, bad anatomy"
    if not is_human:
        img_prompt += ", feral, four legs, wildlife photography"
        neg += ", anthro, furry, humanoid, biped, human body, person, man, woman, clothing"

    image = sdxl(
        prompt=img_prompt,
        negative_prompt=neg,
        width=width,
        height=height,
        num_inference_steps=30,
        guidance_scale=6.5,
        generator=gen,
    ).images[0]
    image.save(out_png)

def render_wan_video(mode, suffix, prompt, motion, anchor_png, out_mp4, wan_w, wan_h, total_seconds, use_fast, gen):
    steps = 4 if use_fast else 30
    cfg = 1.0 if use_fast else 5.0
    fps = 24
    chunk_max = 5
    num_chunks = math.ceil(total_seconds / chunk_max)
    remaining_sec = total_seconds
    anchor_img = load_image(anchor_png).resize((wan_w, wan_h)) if mode in ("i2v", "animate") else None

    writer = imageio.get_writer(out_mp4, fps=fps, codec="libx264", quality=8)
    try:
        for idx in range(num_chunks):
            chunk_sec = min(chunk_max, remaining_sec)
            remaining_sec -= chunk_sec
            n_frames = calc_wan_frames(chunk_sec, fps)
            print(
                f"  [Chunk {idx + 1}/{num_chunks}] {chunk_sec}s ({n_frames} frames | {'4-step fast' if use_fast else '30-step HQ'})...",
                flush=True,
            )

            if idx == 0 and mode == "t2v":
                wan = get_pipe(f"wan_t2v{suffix}")
                chunk_frames = wan(
                    prompt=prompt,
                    height=wan_h,
                    width=wan_w,
                    num_frames=n_frames,
                    num_inference_steps=steps,
                    guidance_scale=cfg,
                    generator=gen,
                ).frames[0]
            else:
                wan = get_pipe(f"wan_i2v{suffix}")
                chunk_frames = wan(
                    image=anchor_img,
                    prompt=motion,
                    height=wan_h,
                    width=wan_w,
                    num_frames=n_frames,
                    num_inference_steps=steps,
                    guidance_scale=cfg,
                    generator=gen,
                ).frames[0]

            frames_to_write = chunk_frames if idx == 0 else chunk_frames[1:]
            for f in frames_to_write:
                writer.append_data(frame_to_uint8(f))

            last_rgb = frame_to_uint8(chunk_frames[-1])
            anchor_img = Image.fromarray(last_rgb).resize((wan_w, wan_h))
            del chunk_frames, frames_to_write
            gc.collect()
            torch.cuda.empty_cache()
    finally:
        writer.close()

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(length))
            mode = req.get("mode", "t2v")
            aspect = req.get("aspect", "landscape")

            if aspect == "portrait":
                sdxl_w, sdxl_h = 832, 1216
                wan_w, wan_h = 480, 720
            else:
                sdxl_w, sdxl_h = 1216, 832
                wan_w, wan_h = 832, 480

            with torch.inference_mode():
                if mode == "batch_i2v":
                    items = req["items"]
                    use_fast = bool(req.get("fast", True))
                    suffix = "_fast" if use_fast else ""

                    print(f"[Phase 1/2] Loading SDXL once for {len(items)} scene images...", flush=True)
                    sdxl = get_pipe("sdxl")
                    for idx, item in enumerate(items, start=1):
                        print(f"  [Image {idx}/{len(items)}] {item['prompt']}", flush=True)
                        gen = torch.Generator("cuda").manual_seed(int(item["seed"])) if int(item["seed"]) != -1 else None
                        generate_sdxl_image(sdxl, item["prompt"], f"{item['out_prefix']}.png", sdxl_w, sdxl_h, gen)

                    print(f"[Phase 2/2] Swapping to Wan 2.2 once for {len(items)} scene videos...", flush=True)
                    for idx, item in enumerate(items, start=1):
                        print(f"  [Video {idx}/{len(items)}] Animating {item['out_prefix']}.png...", flush=True)
                        gen = torch.Generator("cuda").manual_seed(int(item["seed"])) if int(item["seed"]) != -1 else None
                        motion = item.get("motion") or item["prompt"]
                        render_wan_video(
                            "i2v", suffix, item["prompt"], motion,
                            f"{item['out_prefix']}.png", f"{item['out_prefix']}.mp4",
                            wan_w, wan_h, int(item.get("seconds", 5)), use_fast, gen
                        )
                else:
                    prompt = req["prompt"]
                    motion = req.get("motion") or prompt
                    seed = int(req.get("seed", -1))
                    prefix = req["out_prefix"]
                    total_seconds = max(1, min(600, int(req.get("seconds", 5))))
                    use_fast = bool(req.get("fast", True)) or (total_seconds > 15)
                    suffix = "_fast" if use_fast else ""
                    gen = torch.Generator("cuda").manual_seed(seed) if seed != -1 else None

                    if mode in ("img", "i2v"):
                        sdxl = get_pipe("sdxl")
                        generate_sdxl_image(sdxl, prompt, f"{prefix}.png", sdxl_w, sdxl_h, gen)

                    if mode in ("i2v", "t2v", "animate"):
                        anchor_file = req.get("input_image") or f"{prefix}.png"
                        render_wan_video(
                            mode, suffix, prompt, motion,
                            anchor_file, f"{prefix}.mp4",
                            wan_w, wan_h, total_seconds, use_fast, gen
                        )

            gc.collect()
            torch.cuda.empty_cache()

            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"DONE")
        except Exception:
            err = traceback.format_exc()
            print(err, flush=True)
            self.send_response(500)
            self.end_headers()
            self.wfile.write(err.encode("utf-8"))

if __name__ == "__main__":
    print("Starting single-worker persistent model server on 127.0.0.1:8000...", flush=True)
    HTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
