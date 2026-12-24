#!/usr/bin/env python3
"""Persistent in-memory LTX-2.5 Distilled worker daemon for dedicated RTX 5090 Video Box.

Loads Lightricks LTX-2.5 (22B transformer + Gemma4-12B + Video/Audio VAE + Spatial Upscaler)
ONCE into VRAM/RAM using the official `ltx_pipelines.distilled` parser & `DistilledPipeline`,
serving fast local HTTP `POST /render` requests on 127.0.0.1:8085 without reloading ~40GB per clip!
"""

from __future__ import annotations

import gc
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
os.environ.setdefault("HF_HOME", "/workspace/models")

MODEL_DIR = Path(os.environ.get("LTX_MODEL_DIR", "/workspace/models/ltx-2.5"))
PORT = int(os.environ.get("LTX_DAEMON_PORT", "8085"))

_PIPE_LOCK = threading.Lock()
_PIPE: Any = None
_PIPE_MODE: str | None = None  # "distilled" or "a2vid"
_PARSER: Any = None
_A2VID_PARSER: Any = None


def _base_model_cli_args() -> list[str]:
    return [
        "--transformer-path",
        str(MODEL_DIR / "diffusion_models/ltx-2.5-22b-distilled-transformer-bf16.safetensors"),
        "--text-encoder-path",
        str(MODEL_DIR / "text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors"),
        "--video-vae-path",
        str(MODEL_DIR / "vae/ltx-2.5-video-vae-bf16.safetensors"),
        "--audio-vae-path",
        str(MODEL_DIR / "vae/ltx-2.5-audio-vae-bf16.safetensors"),
        "--duration-head-path",
        str(MODEL_DIR / "model_patches/ltx-2.5-duration-head-bf16.safetensors"),
        "--spatial-upsampler-path",
        str(MODEL_DIR / "latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors"),
        "--quantization",
        "fp8-cast",
    ]


def _get_parser():
    global _PARSER
    if _PARSER is not None:
        return _PARSER
    import ltx_pipelines.distilled as d_mod

    # resolve_cli_params inspects sys.argv to detect split (--transformer-path) vs monolith checkpoints
    old_argv = sys.argv
    try:
        sys.argv = ["ltx_daemon.py"] + _base_model_cli_args()
        params = d_mod.resolve_cli_params(distilled=True)
    finally:
        sys.argv = old_argv

    _PARSER = d_mod.add_chunk_layout_args(
        d_mod.add_keyframe_decode_arg(
            d_mod.add_generated_keyframes_arg(
                d_mod.default_2_stage_distilled_arg_parser(params=params, supports_auto_duration=True)
            )
        )
    )
    return _PARSER


def _a2vid_model_cli_args() -> list[str]:
    return [
        "--transformer-path",
        str(MODEL_DIR / "diffusion_models/ltx-2.5-22b-distilled-transformer-bf16.safetensors"),
        "--text-encoder-path",
        str(MODEL_DIR / "text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors"),
        "--video-vae-path",
        str(MODEL_DIR / "vae/ltx-2.5-video-vae-bf16.safetensors"),
        "--audio-vae-path",
        str(MODEL_DIR / "vae/ltx-2.5-audio-vae-bf16.safetensors"),
        "--spatial-upsampler-path",
        str(MODEL_DIR / "latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors"),
        "--distilled-lora",
        str(MODEL_DIR / "loras/ltx-2.5-22b-distilled-lora-450-bf16.safetensors"),
        "--quantization",
        "fp8-cast",
    ]


def _get_a2vid_parser():
    global _A2VID_PARSER
    if _A2VID_PARSER is not None:
        return _A2VID_PARSER
    import ltx_pipelines.a2vid_two_stage as a_mod

    old_argv = sys.argv
    try:
        sys.argv = ["ltx_daemon.py"] + _a2vid_model_cli_args()
        params = a_mod.resolve_cli_params()
    finally:
        sys.argv = old_argv

    _A2VID_PARSER = a_mod.add_chunk_layout_args(
        a_mod.add_keyframe_decode_arg(
            a_mod.add_generated_keyframes_arg(a_mod.build_a2vid_arg_parser(params))
        )
    )
    return _A2VID_PARSER


def _ensure_pipeline(mode: str = "distilled"):
    global _PIPE, _PIPE_MODE
    if _PIPE is not None and _PIPE_MODE == mode:
        return _PIPE
    if _PIPE is not None and _PIPE_MODE != mode:
        print(f"[ltx-daemon] Switching cached pipeline {_PIPE_MODE} -> {mode} (fits cleanly in 32GB VRAM)...", flush=True)
        _PIPE = None
        _PIPE_MODE = None
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    t0 = time.perf_counter()
    if mode == "a2vid":
        import ltx_pipelines.a2vid_two_stage as a_mod

        parser = _get_a2vid_parser()
        base_args = parser.parse_args(
            _a2vid_model_cli_args()
            + ["--prompt", "warmup", "--audio-path", "/tmp/warmup.wav", "--output-path", "/tmp/ltx_warmup.mp4"]
        )
        print("[ltx-daemon] Loading persistent LTX-2.5 A2VidPipelineTwoStage (lip-sync) into RTX 5090...", flush=True)
        _PIPE = a_mod.A2VidPipelineTwoStage(
            model_paths=base_args.model_paths,
            distilled_lora=base_args.distilled_lora,
            spatial_upsampler_path=base_args.spatial_upsampler_path,
            loras=tuple(base_args.lora) if base_args.lora else (),
            quantization=base_args.quantization,
            compilation_config=base_args.compile,
            offload_mode=base_args.offload_mode,
            prompt_enhancer_gemma_root=base_args.prompt_enhancer_gemma_root,
            diffvae_optimization=base_args.diffvae_optimization,
        )
        _PIPE_MODE = "a2vid"
        print(f"[ltx-daemon] LTX-2.5 A2Vid ready & hot in memory in {time.perf_counter() - t0:.1f}s!", flush=True)
        return _PIPE

    import ltx_pipelines.distilled as d_mod

    parser = _get_parser()
    base_args = parser.parse_args(
        _base_model_cli_args()
        + ["--prompt", "warmup", "--output-path", "/tmp/ltx_warmup.mp4"]
    )
    print("[ltx-daemon] Loading persistent LTX-2.5 DistilledPipeline into RTX 5090...", flush=True)
    _PIPE = d_mod.DistilledPipeline(
        model_paths=base_args.model_paths,
        spatial_upsampler_path=base_args.spatial_upsampler_path,
        loras=tuple(base_args.lora) if base_args.lora else (),
        quantization=base_args.quantization,
        compilation_config=base_args.compile,
        offload_mode=base_args.offload_mode,
        prompt_enhancer_gemma_root=base_args.prompt_enhancer_gemma_root,
        diffvae_optimization=base_args.diffvae_optimization,
    )
    _PIPE_MODE = "distilled"
    print(f"[ltx-daemon] LTX-2.5 ready & hot in memory in {time.perf_counter() - t0:.1f}s!", flush=True)
    return _PIPE


def _unload_pipeline() -> None:
    global _PIPE, _PIPE_MODE
    with _PIPE_LOCK:
        if _PIPE is None:
            return
        _PIPE = None
        _PIPE_MODE = None
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass
        print("[ltx-daemon] Unloaded LTX-2.5 pipeline from VRAM.", flush=True)


def _render_clip(req: dict[str, Any]) -> dict[str, Any]:
    with _PIPE_LOCK:
        audio_path = str(req.get("audio_path") or "").strip()
        use_a2vid = bool(audio_path and Path(audio_path).exists())
        pipe = _ensure_pipeline("a2vid" if use_a2vid else "distilled")
        import torch

        prompt = str(req.get("prompt") or "")
        duration = max(1, min(12, int(req.get("duration") or 6)))
        fps = int(req.get("fps") or 24)
        num_frames = min(289, ((duration * fps + 4) // 8) * 8 + 1)
        width = int(req.get("width") or 1920)
        height = int(req.get("height") or 1088)
        seed = int(req.get("seed") or 42)
        out_path = Path(str(req["output_path"]))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        disable_audio = bool(req.get("disable_audio"))

        if use_a2vid:
            import subprocess as _sp
            import ltx_pipelines.a2vid_two_stage as a_mod

            # Decode MP3/compressed audio to uncompressed 48kHz PCM WAV before A2Vid so zero MP3 encoder
            # priming delay (24-52ms) can offset lip-sync between audio conditioning and final muxing.
            # For full-mix concert/music tracks (song*.mp3), also apply clean vocal-bandpass isolation
            # (180Hz-3800Hz + noise gate) so kick drums, guitar sub-bass & crowd roar don't trigger false mouth motion!
            eff_audio_path = audio_path
            tmp_wav: Path | None = None
            is_full_mix_song = ("song" in Path(audio_path).name.lower()) or (float(req.get("audio_start_time") or 0.0) > 0.0)
            if not audio_path.lower().endswith(".wav") or is_full_mix_song:
                try:
                    tmp_wav = out_path.with_suffix(".a2v_in.wav")
                    ff_cmd = ["ffmpeg", "-y", "-nostdin", "-loglevel", "error", "-i", audio_path]
                    if is_full_mix_song:
                        ff_cmd += ["-af", "pan=mono|c0=0.5*c0+0.5*c1,highpass=f=180,lowpass=f=3800,afftdn=nf=-22"]
                    ff_cmd += ["-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(tmp_wav)]
                    _sp.run(ff_cmd, check=True, stdout=_sp.DEVNULL, stderr=_sp.DEVNULL, timeout=30)
                    if tmp_wav.exists() and tmp_wav.stat().st_size > 1000:
                        eff_audio_path = str(tmp_wav)
                except Exception:
                    tmp_wav = None

            neg_prompt = str(req.get("negative_prompt") or "")
            audio_start = float(req.get("audio_start_time") or 0.0)
            a2v_scale = float(req.get("a2v_guidance_scale") or 4.5)
            cli = _a2vid_model_cli_args() + [
                "--width", str(width),
                "--height", str(height),
                "--frame-rate", str(fps),
                "--a2v-guidance-scale", str(a2v_scale),
                "--audio-path", eff_audio_path,
                "--audio-start-time", str(audio_start),
                "--audio-max-duration", str(duration),
                "--prompt", prompt,
                "--seed", str(seed),
                "--output-path", str(out_path),
            ]
            if neg_prompt:
                cli.extend(["--negative-prompt", neg_prompt])
            img_path = str(req.get("image_path") or "").strip()
            if img_path and Path(img_path).exists():
                cli.extend(["--image", img_path, "0", str(float(req.get("image_strength") or 1.0))])
            args = _get_a2vid_parser().parse_args(cli)
            hdr = a_mod.resolve_hdr_color_space(images=args.images, hdr=args.hdr)
            video_marker, _ = a_mod.markers_from_args(args, device=a_mod.get_device(), color_space=hdr)
            a_frames, a_max_dur = a_mod.resolve_a2vid_duration_or_exit(_get_a2vid_parser(), args, default_num_frames=num_frames)
            vae_dtype = a_mod.vae_dtype_for_hdr(hdr, torch.bfloat16)
            chunk_config = a_mod.chunk_config_from_args(args)
            video_guider_params = a_mod.MultiModalGuiderParams(
                cfg_scale=args.video_cfg_guidance_scale,
                stg_scale=args.video_stg_guidance_scale,
                rescale_scale=args.video_rescale_scale,
                modality_scale=args.a2v_guidance_scale,
                skip_step=args.video_skip_step,
                stg_blocks=args.video_stg_blocks,
            )
            t0 = time.perf_counter()
            with torch.inference_mode():
                chunks, _, _ = pipe.stream_chunks(
                    prompt=args.prompt,
                    negative_prompt=args.negative_prompt,
                    seed=args.seed,
                    height=args.height,
                    width=args.width,
                    num_frames=a_frames,
                    frame_rate=args.frame_rate,
                    num_inference_steps=args.num_inference_steps,
                    video_guider_params=video_guider_params,
                    images=args.images,
                    vae_dtype=vae_dtype,
                    color_space=hdr,
                    tiling_config=a_mod.AUTO_TILING,
                    enhance_prompt=args.enhance_prompt,
                    enhance_static_cache=args.enhance_static_cache,
                    audio_path=args.audio_path,
                    audio_start_time=args.audio_start_time,
                    audio_max_duration=a_max_dur,
                    max_batch_size=args.max_batch_size,
                    chunk_config=chunk_config,
                    generated_keyframes=args.num_generated_keyframes,
                    decode_with_keyframes=args.decode_with_keyframes,
                )
                a_mod.encode_media_segments(
                    chunks,
                    fps=args.frame_rate,
                    output_path=args.output_path,
                    video_chunks_number=None,
                    color_space=hdr,
                    video_marker=video_marker,
                )
            if tmp_wav is not None:
                try:
                    tmp_wav.unlink(missing_ok=True)
                except Exception:
                    pass
            elapsed = round(time.perf_counter() - t0, 2)
            print(f"[ltx-daemon] Rendered A2Vid {out_path.name} ({width}x{height}, {duration}s) in {elapsed:.1f}s (WARM)", flush=True)
            return {"ok": True, "output_path": str(out_path), "elapsed_sec": elapsed, "warm": True, "mode": "a2vid"}

        import ltx_pipelines.distilled as d_mod

        cli = _base_model_cli_args() + [
            "--width", str(width),
            "--height", str(height),
            "--num-frames", str(num_frames),
            "--frame-rate", str(fps),
            "--prompt", prompt,
            "--seed", str(seed),
            "--output-path", str(out_path),
        ]
        img_path = str(req.get("image_path") or "").strip()
        if img_path and Path(img_path).exists():
            cli.extend(["--image", img_path, "0", str(float(req.get("image_strength") or 1.0))])
        end_path = str(req.get("end_image_path") or "").strip()
        if end_path and Path(end_path).exists():
            cli.extend(["--image", end_path, str(num_frames - 1), str(float(req.get("end_image_strength") or 0.9))])

        args = _get_parser().parse_args(cli)
        hdr = d_mod.resolve_hdr_color_space(images=args.images, hdr=args.hdr)
        video_marker, audio_marker = d_mod.markers_from_args(args, device=d_mod.get_device(), color_space=hdr)
        vae_dtype = d_mod.vae_dtype_for_hdr(hdr, torch.bfloat16)
        chunk_config = d_mod.chunk_config_from_args(args)

        t0 = time.perf_counter()
        with torch.inference_mode():
            chunks, _, _ = pipe.stream_chunks(
                prompt=args.prompt,
                seed=args.seed,
                height=args.height,
                width=args.width,
                num_frames=args.num_frames,
                frame_rate=args.frame_rate,
                images=args.images,
                vae_dtype=vae_dtype,
                color_space=hdr,
                enhance_prompt=args.enhance_prompt,
                enhance_static_cache=args.enhance_static_cache,
                tiling_config=d_mod.AUTO_TILING,
                generated_keyframes=args.num_generated_keyframes,
                decode_with_keyframes=args.decode_with_keyframes,
                chunk_config=chunk_config,
            )
            d_mod.encode_media_segments(
                chunks,
                fps=args.frame_rate,
                output_path=args.output_path,
                video_chunks_number=None,
                color_space=hdr,
                video_marker=video_marker,
                audio_marker=audio_marker,
            )

        if disable_audio and out_path.exists():
            tmp_noaud = out_path.with_suffix(".noaudio.mp4")
            res = subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", str(out_path), "-c:v", "copy", "-an", str(tmp_noaud)],
                check=False,
            )
            if res.returncode == 0 and tmp_noaud.exists():
                tmp_noaud.replace(out_path)

        elapsed = round(time.perf_counter() - t0, 2)
        print(f"[ltx-daemon] Rendered {out_path.name} ({width}x{height}, {duration}s) in {elapsed:.1f}s (WARM)", flush=True)
        return {"ok": True, "output_path": str(out_path), "elapsed_sec": elapsed}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send(self, code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200, {"ok": True, "loaded": _PIPE is not None})
            return
        self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(body.decode("utf-8")) if body else {}
        except Exception:
            data = {}

        if self.path == "/unload":
            _unload_pipeline()
            self._send(200, {"ok": True, "loaded": False})
            return
        if self.path == "/warmup":
            try:
                with _PIPE_LOCK:
                    _ensure_pipeline()
                self._send(200, {"ok": True, "loaded": True})
            except BaseException as exc:
                self._send(500, {"ok": False, "error": str(exc)})
            return
        if self.path == "/render":
            try:
                res = _render_clip(data)
                self._send(200, res)
            except BaseException as exc:
                print(f"[ltx-daemon] Render error: {exc}", file=sys.stderr, flush=True)
                self._send(500, {"ok": False, "error": str(exc)})
            return
        self._send(404, {"ok": False, "error": "not found"})


def main() -> int:
    def _bg_warm() -> None:
        try:
            with _PIPE_LOCK:
                _ensure_pipeline()
        except BaseException as exc:
            print(f"[ltx-daemon] Background warmup skipped ({exc})", file=sys.stderr, flush=True)

    threading.Thread(target=_bg_warm, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), _Handler)
    print(f"[ltx-daemon] Listening on http://127.0.0.1:{PORT}", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
