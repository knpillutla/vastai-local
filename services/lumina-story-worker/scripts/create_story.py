#!/usr/bin/env python3
"""Generate a multi-scene story/skit from a theme, render each scene via the Vast.ai REST API,
download every MP4, and optionally stitch them into a single final short film.

Supports:
  - Gemini API (GEMINI_API_KEY env var or config.toml [llm].gemini_api_key)
  - OpenAI API (OPENAI_API_KEY env var or config.toml [llm].openai_api_key)
  - Built-in local storyboard generator (works with zero external API keys for immediate testing)
  - Custom/edited storyboard JSON via --storyboard-file
"""

from __future__ import annotations

import argparse
import atexit
import base64
import json
import os
import random
import re
import shutil
import signal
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

from vast_client import DEFAULT_CONFIG_PATH, load_config  # noqa: E402


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return False
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            kernel32.CloseHandle(handle)
            return bool(ok and code.value == 259)  # STILL_ACTIVE
        except Exception:
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False


def _release_gpu_production_lock(lock_path: Path | None) -> None:
    if not lock_path or not lock_path.exists():
        return
    try:
        info = json.loads(lock_path.read_text(encoding="utf-8"))
        if int(info.get("pid") or -1) == os.getpid():
            lock_path.unlink(missing_ok=True)
            print("Released Vast.ai GPU production lock (next queued production can now start).", flush=True)
    except Exception:
        pass


def _acquire_gpu_production_lock(
    lock_root: Path,
    story_dir: Path,
    title: str,
    *,
    lock_name: str = ".lumina_gpu_production.lock",
    stage_label: str = "Visual Assets & Video Render",
) -> Path:
    """Serialize Vast.ai GPU stages to ONE production per GPU box at a time.

    - Split-GPU mode (RTX 3090 image box + RTX 5090 video box): uses separate locks
      (`.lumina_image_gpu.lock` and `.lumina_video_gpu.lock`) so Production #2 can build images
      on the 3090 in parallel while Production #1 renders video on the 5090!
    - Single-GPU mode: uses one shared `.lumina_gpu_production.lock` to prevent model reload thrashing.
    """
    lock_root.mkdir(parents=True, exist_ok=True)
    lock_path = lock_root / lock_name
    payload = json.dumps(
        {
            "pid": os.getpid(),
            "story_dir": str(story_dir),
            "title": str(title or story_dir.name),
            "acquired_at": time.time(),
        },
        ensure_ascii=False,
    )
    announced_holder = ""
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            atexit.register(_release_gpu_production_lock, lock_path)

            def _sigterm_cleanup(_signum, _frame):
                _release_gpu_production_lock(lock_path)
                raise SystemExit(143)

            try:
                signal.signal(signal.SIGTERM, _sigterm_cleanup)
            except Exception:
                pass
            if announced_holder:
                print(f"GPU lock acquired — starting {stage_label} for '{title}'.", flush=True)
            return lock_path
        except FileExistsError:
            holder_title = "another production"
            stale = False
            try:
                info = json.loads(lock_path.read_text(encoding="utf-8"))
                holder_pid = int(info.get("pid") or 0)
                holder_dir = str(info.get("story_dir") or "")
                holder_title = str(info.get("title") or holder_dir or "another production")
                acquired_at = float(info.get("acquired_at") or 0.0)
                if holder_pid == os.getpid():
                    return lock_path
                # Same production resumed, dead PID, recycled non-create_story PID (Docker container restart), or >4h old -> stale!
                pid_is_story = False
                if holder_pid > 0 and _is_pid_alive(holder_pid):
                    try:
                        cmd_p = Path(f"/proc/{holder_pid}/cmdline")
                        pid_is_story = (not cmd_p.exists()) or ("create_story.py" in cmd_p.read_bytes().decode("utf-8", errors="ignore"))
                    except Exception:
                        pid_is_story = True
                if (
                    (holder_dir and holder_dir == str(story_dir))
                    or (holder_pid > 0 and not pid_is_story)
                    or (acquired_at > 0 and (time.time() - acquired_at) > 14400)
                ):
                    stale = True
            except Exception:
                stale = True
            if stale:
                try:
                    lock_path.unlink(missing_ok=True)
                    continue
                except Exception:
                    pass
            if holder_title != announced_holder:
                print(
                    f"GPU busy with '{holder_title}' — queued at Visual Assets until it finishes GPU rendering "
                    "(Gemini, Suno, and TTS ran in parallel; waiting to avoid model reload thrashing)...",
                    flush=True,
                )
                announced_holder = holder_title
            time.sleep(3.0)


def parse_args() -> argparse.Namespace:
    default_dest = str(Path.home() / "Downloads" / "vast-stories")
    parser = argparse.ArgumentParser(
        description="Generate a multi-scene story from a theme and render each scene via test_api."
    )
    parser.add_argument(
        "--theme",
        default=None,
        help="High-level theme/concept for the short film, documentary, or web-series episode. Omit to auto-pick a fresh, non-repeating high-CTR theme (tracked in used_themes.json to avoid duplicates).",
    )
    parser.add_argument(
        "--scenes",
        type=int,
        default=None,
        help="Optional exact number of scenes. Omit to let the LLM choose the optimal scene count based on --total-duration or the story.",
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=None,
        help="Optional fixed duration per scene (1..12s). Omit to let the LLM pick a natural duration (3..12s) for each scene.",
    )
    parser.add_argument(
        "--deep-auto",
        action="store_true",
        default=False,
        help="Enable 2-Pass Deep Chapter Architect (LLM decides natural comprehensive depth & covers all areas with live Google Search research, up to --max-duration).",
    )
    parser.add_argument(
        "--max-duration",
        type=int,
        default=1500,
        help="Maximum total video duration in seconds when --deep-auto is enabled (default: 1500 = 25 minutes).",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        default=False,
        help="Skip ALL LLM calls: pass the exact raw --theme prompt verbatim to Z-Image (or --image-backend) and then pass the exact same raw prompt + keyframe directly to LTX-2.5.",
    )
    parser.add_argument(
        "--total-duration",
        type=int,
        default=None,
        help="Optional target total video length in seconds (e.g. 30); LLM distributes natural scene durations to match.",
    )
    parser.add_argument("--style", default="realistic", help="Visual style preset (default: realistic).")
    parser.add_argument(
        "--type",
        dest="video_type",
        default="skit",
        help="Content type: skit, dance, shortfilm, music_video, concert, jam_session, devotional, mythology, commercial (default: skit).",
    )
    parser.add_argument(
        "--format",
        dest="video_format",
        choices=["long", "short"],
        default="long",
        help="Video aspect format: 'long' (default, 16:9 landscape) or 'short' (9:16 vertical for YouTube Shorts/Reels).",
    )
    parser.add_argument(
        "--resolution",
        choices=["720p", "1080p"],
        default="1080p",
        help="Video resolution: '1080p' (default, crisp native 1920x1088 long / 1088x1920 short) or '720p' (~2.5x faster draft: 1280x768 / 768x1280).",
    )
    parser.add_argument("--language", default="", help="Spoken dialogue language (e.g. Telugu, Hindi, Tamil, English). Defaults to theme/English.")
    parser.add_argument(
        "--native-script",
        action="store_true",
        help="Write spoken dialogue quotes inside LTX-2.5 prompts in native script (e.g. తెలుగు / हिन्दी / தமிழ்) instead of Romanized English letters for cleaner pronunciation.",
    )
    parser.add_argument("--model", default="ltx-2.5", help="Model name (default: ltx-2.5).")
    parser.add_argument("-e", "--env", default="prod", help="Vast.ai environment (default: prod).")
    parser.add_argument("-c", "--config", default=str(DEFAULT_CONFIG_PATH), help="Path to config.toml.")
    parser.add_argument("--url", default=None, help="Optional API base URL override.")
    parser.add_argument("--api-key", default="", help="Optional Bearer token for the video API.")
    parser.add_argument("--image", default=None, help="Optional reference image passed to scene 1 (or all scenes with --image-all).")
    parser.add_argument("--image-all", action="store_true", help="Pass --image to every scene instead of only scene 1.")
    parser.add_argument(
        "--cast-dir",
        default=None,
        help="Reuse recurring characters & their turnaround sheets from a previous episode folder (reads char_*_sheet.png + storyboard.json character names/descriptions).",
    )
    parser.add_argument(
        "--char",
        action="append",
        default=[],
        help="Reuse an existing character turnaround sheet for a recurring character: 'Name=C:\\path\\to\\sheet.png' or 'C:\\path\\to\\char_01_name_sheet.png' (repeatable).",
    )
    parser.add_argument(
        "--char-voice",
        action="append",
        default=[],
        help="Pin a reusable character voice (repeatable): 'Name=sample:/path/to/voice.mp3' or 'Name=azure:en-US-AndrewMultilingualNeural'.",
    )
    parser.add_argument(
        "--step-by-step",
        action="store_true",
        default=False,
        help="Guided Review Mode: pause cleanly after each major stage (Pre-Prod+Audio, Visual Assets, Motion Render) so user can review & click Resume.",
    )
    parser.add_argument(
        "--output-mode",
        choices=["full_motion", "static_vfx", "static_slideshow", "static_vfx_lyrics", "audio_lyrics"],
        default="full_motion",
        help="Output render mode: full_motion (LTX-2.5 GPU), static_vfx ($0 GPU Ken Burns + glow), static_slideshow ($0 GPU multi-image scenic crossfade), static_vfx_lyrics ($0 GPU + synced lyrics), audio_lyrics ($0 GPU minimalist lyrics + MP3).",
    )
    parser.add_argument(
        "--video-backend",
        choices=["vast_ltx25", "fal_kling", "fal_veo3", "fal_hailuo", "fal_seedance"],
        default="vast_ltx25",
        help="Motion video engine: vast_ltx25 (default, self-healing Vast.ai RTX 5090 ~$0.65/hr) or fast cloud API via Fal (fal_kling, fal_veo3, fal_hailuo, fal_seedance).",
    )
    parser.add_argument("--skip-audio", action="store_true", default=False, help="Skip AI TTS/dialogue voice generation (manual upload mode).")
    parser.add_argument("--skip-images", action="store_true", default=False, help="Skip AI scene image/keyframe generation (manual upload mode).")
    parser.add_argument("--skip-video", action="store_true", default=False, help="Skip AI video motion generation ($0 GPU — manual upload mode).")
    parser.add_argument("--skip-assembly", action="store_true", default=False, help="Skip final FFmpeg assembly (user will assemble manually).")
    parser.add_argument("--loop-broadcast-sec", type=int, default=0, help="If >0 (e.g. 900, 1800, 3600, 10800), render 3-4 hero LTX-2.5 living motion clips and seamlessly loop + Suno BGM to broadcast duration ($0 extra GPU!).")
    parser.add_argument(
        "--env-image",
        default=None,
        help="Optional existing empty-location/set reference plate (e.g. env_01_setting.png from Episode 1) to lock the exact same apartment/balcony/set across episodes.",
    )
    parser.add_argument(
        "--reuse-env",
        action="store_true",
        help="When using --cast-dir, also reuse env_01_setting.png from that episode folder to keep the exact same set.",
    )
    parser.add_argument(
        "--no-env-ref",
        action="store_true",
        help="Skip generating/passing an empty environment set plate (env_01_setting.png).",
    )
    parser.add_argument(
        "--webseries",
        "--series",
        default=None,
        dest="webseries",
        help="Named web-series mode (e.g. --webseries 'Telugu Wits'): saves & auto-reuses recurring cast sheets + environment set plate under <dest>/series/<name>/assets and auto-numbers ep_01, ep_02, ep_03...",
    )
    parser.add_argument(
        "--llm-backend",
        choices=["auto", "local", "gemini", "openai"],
        default="auto",
        help="Storyboard LLM backend: 'auto' (Gemini default -> OpenAI -> local Ollama router), or override to 'local', 'gemini', or 'openai'.",
    )
    parser.add_argument(
        "--llm-model",
        default=None,
        help="Optional specific local Ollama LLM model override (e.g. qwen3:30b, gemma4:26b, mashriram/sarvam-1:latest). Automatically routes via local Ollama when set.",
    )
    parser.add_argument(
        "--image-backend",
        choices=["auto", "fal_zimage", "flux", "qwen", "omnigen2", "zimage", "gemini", "openai"],
        default="fal_zimage",
        help="First-pass image generation backend for character sheets, env plates, and standalone keyframes (default: fal_zimage; override with zimage, flux, qwen, gemini, or openai).",
    )
    parser.add_argument(
        "--edit-backend-image",
        choices=["auto", "flux", "qwen", "omnigen2", "zimage", "gemini", "openai"],
        default="flux",
        help="Backend for multi-reference scene keyframe editing (default: flux on Vast.ai GPU; override with qwen, gemini, or openai).",
    )
    parser.add_argument(
        "--no-auto-image",
        action="store_true",
        help="Disable automatic character reference image generation.",
    )
    parser.add_argument(
        "--no-char-sheets",
        "--no-chars",
        "--skip-char-sheets",
        action="store_true",
        dest="no_char_sheets",
        help="Skip generating character turnaround sheets and generate per-scene keyframes directly from prompts (uses --image-backend, e.g. zimage).",
    )
    parser.add_argument(
        "--image-strength",
        type=float,
        default=1.0,
        help="Reference image conditioning strength for scenes (default: 1.0 for per-scene keyframes).",
    )
    parser.add_argument(
        "--keyframes-only",
        action="store_true",
        help="Generate storyboard + character sheets + per-scene keyframes without rendering videos yet.",
    )
    parser.add_argument(
        "--qa-images",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Auto-inspect generated keyframes and chained end-frames with Gemini Vision for duplicate limbs, extra hands/fingers, or distorted faces, and auto-regenerate before video motion (default: ON).",
    )
    parser.add_argument(
        "--chain-frames",
        action="store_true",
        default=True,
        help="Continuity mode (default: ON): generate Scene 1 (and new-location scenes with same_outfit_as_previous=false) upfront; automatically chain continuing scenes from the previous MP4's ending frame + character sheets.",
    )
    parser.add_argument(
        "--no-chain-frames",
        action="store_false",
        dest="chain_frames",
        help="Disable automatic last-frame chaining and generate all scene keyframes upfront from character sheets.",
    )
    parser.add_argument(
        "--max-chain-hops",
        type=int,
        default=None,
        help="Maximum consecutive chained video hops before auto re-anchoring with a fresh keyframe (default: 0 = unbroken single-take for 'short', 2 for 'long'; pass any integer to override).",
    )
    parser.add_argument(
        "--restore-chained-frames",
        action="store_true",
        default=False,
        help="Optional FLUX/Qwen re-edit pass on chained frames (default: OFF — direct -sseof -0.20 chaining avoids duplicate limbs and preserves exact poses).",
    )
    parser.add_argument(
        "--no-restore-chained-frames",
        action="store_false",
        dest="restore_chained_frames",
        help="Skip recreating chained keyframes and feed the raw extracted video frame directly into LTX-2.5.",
    )
    parser.add_argument(
        "--end-frames",
        action="store_true",
        help="Start+End keyframe interpolation mode (K0->K1, K1->K2, ...): LLM generates start & end poses per scene, upfront keyframes are generated for every boundary, and Scene N+1 starts from Scene N's exact end keyframe.",
    )
    parser.add_argument(
        "--end-image-strength",
        type=float,
        default=0.9,
        help="Ending keyframe conditioning strength for --end-frames (default: 0.9 for smooth fluid arrival).",
    )
    parser.add_argument(
        "--prepend-thumbnail",
        action="store_true",
        dest="prepend_thumbnail",
        default=True,
        help="Prepend thumbnail.png as an ultra-brief 0.12s (~3 frames) opening cover frame at 0:00 of final_story.mp4 (default: ON) so YouTube Shorts lets you select it as the thumbnail while staying practically invisible on playback.",
    )
    parser.add_argument(
        "--no-prepend-thumbnail",
        action="store_false",
        dest="prepend_thumbnail",
        help="Do not prepend thumbnail.png to the start of final_story.mp4.",
    )
    parser.add_argument(
        "--create-short",
        action="store_true",
        default=False,
        help="When format is 'long' (16:9), also auto-cut a 20-second vertical 9:16 highlight Short/Reel (final_short_20s*.mp4) from the most interesting beats after assembly (zero extra GPU cost).",
    )
    parser.add_argument(
        "--short-duration",
        type=float,
        default=20.0,
        help="Target duration in seconds for the auto-generated highlight Short when --create-short is enabled (default: 20s).",
    )
    parser.add_argument(
        "--no-audio",
        action="store_true",
        help="Strip audio track from every generated MP4 so you can mix your own music with ffmpeg.",
    )
    parser.add_argument(
        "--audio",
        default=None,
        help="Optional .mp3/.wav music or dialogue track to slice sequentially across scenes for beat/lip-synced video (POST /jobs/audio).",
    )
    parser.add_argument(
        "--audio-start-time",
        type=float,
        default=0.0,
        help="Starting offset in seconds within --audio for Scene 1 (default: 0.0).",
    )
    parser.add_argument(
        "--bgm",
        default=None,
        help="Optional continuous Suno/instrumental .mp3/.wav track mixed softly under final_story.mp4 while keeping LTX-2.5 dialogue & SFX.",
    )
    parser.add_argument(
        "--bgm-volume",
        type=float,
        default=0.15,
        help="Volume level for --bgm mix (default: 0.15 ~= -16.5 dB so spoken dialogue stays crystal clear).",
    )
    parser.add_argument(
        "--suno",
        action="store_true",
        help="Auto-generate Suno music via MusicAPI.ai: creates a full vocal/music song (and syncs storyboard durations, lip movement, and dance/instrument motion to the song!) for music_video/dance/concert/jam_session/devotional, OR creates mood-matched instrumental BGM for skit/documentary/shortfilm/commercial/mythology.",
    )
    parser.add_argument(
        "--suno-song",
        action="store_true",
        help="Force Suno Song-Driven Mode (vocal/full track via MusicAPI.ai) regardless of --type, syncing storyboard durations and LTX-2.5 lip/body motion directly to the generated song.",
    )
    parser.add_argument(
        "--suno-bgm",
        action="store_true",
        help="Auto-generate an instrumental Suno BGM track via MusicAPI.ai and mix it softly under final_story.mp4 while preserving spoken dialogue & Foley SFX.",
    )
    parser.add_argument(
        "--bgm-pool-size",
        type=int,
        default=12,
        help="Max cached Suno instrumental BGM tracks per niche in cache/bgm/<type>/<bucket>/ before randomly reusing from the pool (default: 12).",
    )
    parser.add_argument(
        "--fresh-bgm",
        action="store_true",
        help="Force generating a brand-new Suno instrumental BGM even when the niche pool already has --bgm-pool-size tracks.",
    )
    parser.add_argument(
        "--suno-model",
        default=None,
        help="Suno/Sonic model version for MusicAPI.ai (default from config.toml or sonic-v4-5; e.g. sonic-v4-5, sonic-v5).",
    )
    parser.add_argument(
        "--suno-tags",
        default="",
        help="Optional Suno style/genre tags override (e.g. '140 BPM Telugu folk-pop dance, dholak, male and female vocals').",
    )
    parser.add_argument(
        "--suno-lyrics",
        default="",
        help="Optional custom lyrics string or path to a .txt lyrics file for Suno Song-Driven Mode.",
    )
    parser.add_argument(
        "--music-api-key",
        default="",
        help="Optional MusicAPI.ai Bearer key override (otherwise read from MUSIC_API_KEY env var or config.toml [music].api_key).",
    )
    parser.add_argument(
        "--doc-mode",
        default="auto",
        help="Documentary sub-mode (when --type documentary): 'auto' or any filename in prompts/documentary/ (e.g. encyclopedia, city_tour, top_attractions, country, region_tour, culture_traditions, economy_policy, demographics_society, rural_life, mountains_highlands, beaches_coasts, unspoiled_nature, resorts_tourism, wildlife, nature, food_street, product_review, historical, science, space, mega_engineering, mystery, business_case, survival_extreme).",
    )
    parser.add_argument(
        "--region",
        default="",
        help="Optional region filter for documentaries (e.g. 'South India', 'Southeast Asia', 'Scandinavia').",
    )
    parser.add_argument(
        "--continent",
        default="",
        help="Optional continent filter for documentaries (e.g. 'Asia', 'Europe', 'Africa', 'South America', 'World').",
    )
    parser.add_argument(
        "--country",
        default="",
        help="Optional country filter for documentaries (e.g. 'India', 'Japan', 'Italy', 'Thailand').",
    )
    parser.add_argument(
        "--city",
        default="",
        help="Optional city filter for documentaries (e.g. 'Hyderabad', 'Tokyo', 'Bangkok', 'Rome').",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="Optional number of days for travel itineraries (e.g. --days 1, --days 3, --days 10). Auto-enables 'itinerary' mode with Google Maps route links and verified safest-area hotels in YouTube description.",
    )
    parser.add_argument(
        "--itinerary-type",
        choices=["", "classic", "spiritual", "relaxation", "tranquil_escapes", "romantic", "adventure", "family", "budget", "luxury", "foodie", "solo"],
        default="",
        help="Optional travel itinerary style/vibe: classic, spiritual, relaxation, tranquil_escapes, romantic, adventure, family, budget, luxury, foodie, solo.",
    )
    parser.add_argument(
        "--narrator",
        choices=["auto", "male", "female"],
        default="auto",
        help="Voiceover narrator gender for documentaries (default: auto — picks the most natural neural voice per language; override with male or female).",
    )
    parser.add_argument(
        "--tts-narrator",
        choices=["gemini", "azure", "edge", "elevenlabs", "ltx", "none"],
        default="gemini",
        help="Studio voiceover engine: 'gemini' (default — natural expressive Gemini 2.5 Flash Native TTS), 'azure' (Azure AI Speech SSML), 'edge' (free Microsoft Edge Neural TTS), 'elevenlabs' (ElevenLabs Multilingual v2), 'ltx' (native LTX-2.5 audio), or 'none'.",
    )
    parser.add_argument(
        "--tts-dialogue",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Lock a permanent Edge-TTS studio voice per character across every scene & web-series episode, synthesize scene_XX_dialogue.mp3 upfront, lock motion duration to dialogue length, and feed to LTX-2.5 for lip sync (auto-ON for --webseries & shortfilm; use --no-tts-dialogue to use native LTX-2.5 audio).",
    )
    parser.add_argument(
        "--static-camera",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Reels-only authentic static smartphone/tripod mode: zero camera movement inside clips (no dolly/zoom/pan), static 2-angle cuts, deep-focus smartphone optics, and subtle BGM under dialogue.",
    )
    parser.add_argument(
        "--custom-script-file",
        default="",
        help="Optional path to a UTF-8 text file containing the user's own script or song lyrics (honored verbatim by default, or polished if --polish-script is set).",
    )
    parser.add_argument(
        "--polish-script",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="When --custom-script-file is provided, polish grammar/pacing to make it production-ready while preserving the user's story, facts, and punchlines (default: False = honor verbatim).",
    )
    parser.add_argument(
        "--tts-voice",
        default="",
        help="Optional explicit Edge-TTS neural voice override (e.g. 'te-IN-ShrutiNeural', 'te-IN-MohanNeural', 'en-GB-RyanNeural').",
    )
    parser.add_argument(
        "--tts-rate",
        default="+0%",
        help="Optional Edge-TTS speech speed adjustment (e.g. '-5%%', '+5%%', default: '+0%%').",
    )
    parser.add_argument(
        "--map-transitions",
        action="store_true",
        dest="map_transitions",
        default=None,
        help="Insert animated 1080p GPS map transitions between stops (covered stops in green, next path animating in coral-orange). Defaults to ON automatically for city_tour/top_attractions/country/food_street documentaries.",
    )
    parser.add_argument(
        "--no-map-transitions",
        action="store_false",
        dest="map_transitions",
        help="Disable animated map transition clips between documentary stops.",
    )
    parser.add_argument(
        "--map-style",
        choices=["dark", "voyager"],
        default="dark",
        help="Map tile theme for animated city/country tour transitions: 'dark' (default, Vox/Johnny Harris dark gold) or 'voyager' (bright crisp street map).",
    )
    parser.add_argument(
        "--map-overlay",
        choices=["auto", "pip", "slide", "none"],
        default="auto",
        help="How to display GPS route maps on documentaries & tours: 'auto' (Option C Smart Hybrid — larger 5.5s PiP for short tours <=2min, animated point-to-point slides for longer tours & multi-day itineraries, plus complete end-of-tour overview map), 'pip', 'slide', or 'none'.",
    )
    parser.add_argument(
        "--upscale",
        nargs="?",
        const="both",
        choices=["none", "1080p", "4k", "both"],
        default="none",
        help="Optional Lanczos+sharpen upscale of the final stitched video. Default: none (720p only). Pass bare --upscale (or --upscale both) to create BOTH 1080p and 4k, or specify --upscale 1080p / --upscale 4k.",
    )
    parser.add_argument(
        "--tight-cuts",
        action="store_true",
        default=True,
        help="Trim excess trailing silence beyond ~0.6s after speech ends on middle shots (~1.0s on final shot) for snappy Shorts retention (default: ON for dialogue skits/shortfilms).",
    )
    parser.add_argument(
        "--no-tight-cuts",
        action="store_false",
        dest="tight_cuts",
        help="Disable automatic trailing-silence trimming.",
    )
    parser.add_argument(
        "--thumbnail-text",
        default=None,
        help="Optional custom curiosity-question text to burn onto thumbnail.png (defaults to storyboard's `thumbnail_hook` in the story language).",
    )
    parser.add_argument(
        "--no-thumbnail",
        action="store_true",
        help="Skip generating thumbnail.png with the curiosity-question banner.",
    )
    parser.add_argument(
        "--storyboard-file",
        "--resume",
        default=None,
        dest="storyboard_file",
        help="Resume an existing story by passing either its folder path or its storyboard.json (auto-restores all saved run_settings.json inputs unless overridden on CLI).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Generate and save storyboard.json without calling the video API.")
    parser.add_argument("--dest", default=default_dest, help=f"Base output folder (default: {default_dest}).")
    return parser.parse_args()


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", text.lower()).strip("_")
    return (slug[:40] or "story") + "_" + datetime.now().strftime("%Y%m%d_%H%M%S")


import prompt_loader  # noqa: E402


def _notify_qa_gate_async(story_dir: Path, filename: str) -> None:
    """Fire-and-forget call to lumina-qa-gate (:8795) right after an image or video clip is generated (0s added latency)."""
    qa_url = (os.environ.get("QA_GATE_URL") or "http://lumina-qa-gate:8795").rstrip("/")
    try:
        req = urllib.request.Request(
            f"{qa_url}/qa/inspect-artifact",
            data=json.dumps({"folder_path": str(story_dir), "filename": filename, "async_mode": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=2).read()
    except Exception:
        pass


def _style_visual_directives(style: str) -> tuple[str, str]:
    """Load (turnaround_sheet_style, keyframe_style) from admin custom styles or prompts/common/styles.json."""
    st_key = (style or "").strip().lower()
    if st_key:
        try:
            custom_p = Path(os.environ.get("LUMINA_BASE_DIR", "/data/vast-stories")) / "_custom_visual_styles.json"
            if custom_p.exists():
                cdata = json.loads(custom_p.read_text(encoding="utf-8"))
                for item in (cdata.get("custom_styles") or []):
                    if isinstance(item, dict) and str(item.get("id") or "").strip().lower() == st_key:
                        sh = str(item.get("sheet") or item.get("frame") or "").strip()
                        fr = str(item.get("frame") or item.get("sheet") or "").strip()
                        if sh and fr:
                            return sh, fr
        except Exception:
            pass
    return prompt_loader.get_style_visual_directives(style)


def _resolve_doc_mode(doc_mode: str, theme: str) -> str:
    return prompt_loader.resolve_doc_mode(doc_mode, theme)


def _llm_prompt_instructions(
    theme: str,
    num_scenes: int | None,
    duration: int | None,
    style: str,
    language: str = "",
    total_duration: int | None = None,
    video_type: str = "skit",
    video_format: str = "long",
    native_script: bool = False,
    end_frames: bool = False,
    song_context: dict | None = None,
    doc_mode: str = "auto",
    narrator: str = "auto",
    itinerary_days: int | None = None,
    itinerary_type: str = "",
    static_camera: bool = False,
    custom_script: str = "",
    polish_script: bool = False,
) -> str:
    """Assemble modular storyboard prompt from prompts/common/, prompts/types/, and prompts/documentary/."""
    return prompt_loader.build_storyboard_prompt(
        theme=theme,
        num_scenes=num_scenes,
        duration=duration,
        style=style,
        language=language,
        total_duration=total_duration,
        video_type=video_type,
        video_format=video_format,
        native_script=native_script,
        end_frames=end_frames,
        song_context=song_context,
        doc_mode=doc_mode,
        narrator=narrator,
        itinerary_days=itinerary_days,
        itinerary_type=itinerary_type,
        static_camera=static_camera,
        custom_script=custom_script,
        polish_script=polish_script,
    )


def _parse_json_lenient(raw_text: str) -> dict:
    """Parse LLM or hand-edited JSON, tolerating markdown fences, trailing commas, and unescaped inner quotes."""
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # 1) Remove trailing commas before } or ] and control chars
    cleaned = re.sub(r",\s*([}\]])", r"\1", text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    # 2) Iteratively escape unescaped double quotes inside JSON string values (e.g. spoken dialogue)
    fixed = cleaned
    for _ in range(30):
        try:
            return json.loads(fixed)
        except json.JSONDecodeError as exc:
            pos = exc.pos
            # Walk back from the error position to find the stray unescaped quote inside the string
            q_idx = fixed.rfind('"', 0, pos)
            if q_idx <= 0:
                raise
            fixed = fixed[:q_idx] + '\\"' + fixed[q_idx + 1 :]
    return json.loads(fixed)


def _enforce_max_shot_duration(sb: dict, max_sec: float = 5.5) -> dict:
    """Global Quality Gate: auto-split any single scene exceeding `max_sec` into
    alternating dynamic cuts WITHOUT duplicating `scene_number` or dialogue lines."""
    scenes = sb.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        return sb
    new_scenes: list[dict] = []
    angles = ["front", "reverse", "left", "right"]
    for sc in scenes:
        dur = float(sc.get("duration") or sc.get("duration_sec") or 5.0)
        dlines = sc.get("dialogue_lines") if isinstance(sc.get("dialogue_lines"), list) else []
        if dur <= max_sec + 0.5:
            new_scenes.append(sc)
            continue
        # Never split a single-line dialogue scene <= 8.5s (otherwise TTS duplicates the entire line across 2 shots!)
        if len(dlines) == 1 and dur <= 8.5:
            new_scenes.append(sc)
            continue
        chunks = max(2, int(round(dur / max(3.5, max_sec * 0.85))))
        if dlines and len(dlines) < chunks:
            chunks = max(1, len(dlines))
        if chunks <= 1:
            new_scenes.append(sc)
            continue
        sub_dur = round(dur / chunks, 1)
        nar = str(sc.get("narration") or sc.get("dialogue") or "").strip()
        words = nar.split()
        w_per = max(1, (len(words) + chunks - 1) // chunks) if words else 0
        dl_per = max(1, (len(dlines) + chunks - 1) // chunks) if dlines else 0
        for ci in range(chunks):
            sub = dict(sc)
            sub["duration"] = sub_dur
            sub["duration_sec"] = sub_dur
            base_title = str(sc.get("title") or f"Scene {sc.get('scene', 1)}")
            sub["title"] = f"{base_title} (Part {ci + 1}/{chunks})"
            if dlines:
                sub["dialogue_lines"] = dlines[ci * dl_per : (ci + 1) * dl_per]
            if words:
                sub_txt = " ".join(words[ci * w_per : (ci + 1) * w_per]).strip()
                if "narration" in sc:
                    sub["narration"] = sub_txt
                if "dialogue" in sc:
                    sub["dialogue"] = sub_txt
            if ci > 0:
                sub["camera_angle"] = angles[ci % len(angles)]
                sub["same_outfit_as_previous"] = True
                sub["continue_from_previous_frame"] = True  # Chain Part 2/2 from Part 1/2's end frame ($0 duplicate keyframe!)
                framing = "tight alternating single-subject medium close-up, crisp natural 5-finger grip, mic held cleanly below chin if singing" if ci % 2 else "dynamic wide establishing cutaway angle showing full environment & natural movement"
                base_p = str(sc.get("prompt") or "")
                sub["prompt"] = f"{base_p} [{framing}]".strip()
                if sc.get("keyframe_prompt"):
                    sub["keyframe_prompt"] = f"{sc['keyframe_prompt']} [{framing}]".strip()
            new_scenes.append(sub)
    for idx, sc in enumerate(new_scenes, start=1):
        sc["scene"] = idx
        sc["scene_number"] = idx  # Critical: prevent TTS pacing lock from duplicating audio/duration across split parts!
    sb["scenes"] = new_scenes
    return sb


def generate_storyboard_gemini(
    api_key: str,
    theme: str,
    num_scenes: int | None,
    duration: int | None,
    style: str,
    language: str = "",
    total_duration: int | None = None,
    video_type: str = "skit",
    video_format: str = "long",
    native_script: bool = False,
    end_frames: bool = False,
    song_context: dict | None = None,
    doc_mode: str = "auto",
    narrator: str = "auto",
    itinerary_days: int | None = None,
    itinerary_type: str = "",
    static_camera: bool = False,
    custom_script: str = "",
    polish_script: bool = False,
) -> dict:
    prompt_text = _llm_prompt_instructions(
        theme, num_scenes, duration, style, language, total_duration, video_type, video_format, native_script=native_script, end_frames=end_frames, song_context=song_context, doc_mode=doc_mode, narrator=narrator, itinerary_days=itinerary_days, itinerary_type=itinerary_type, static_camera=static_camera, custom_script=custom_script, polish_script=polish_script
    )
    last_exc: Exception | None = None
    for model_name in ("gemini-flash-latest", "gemini-3.5-flash", "gemini-3.5-flash-lite"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        body = {
            "contents": [{"parts": [{"text": prompt_text}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.8},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
            return _enforce_max_shot_duration(
                _parse_json_lenient(raw_text),
                max_sec=5.5,
            )
        except Exception as exc:
            last_exc = exc
    raise RuntimeError(f"All Gemini text models failed: {last_exc}")


def generate_storyboard_openai(
    api_key: str,
    theme: str,
    num_scenes: int | None,
    duration: int | None,
    style: str,
    language: str = "",
    total_duration: int | None = None,
    video_type: str = "skit",
    video_format: str = "long",
    native_script: bool = False,
    end_frames: bool = False,
    song_context: dict | None = None,
    doc_mode: str = "auto",
    narrator: str = "auto",
    static_camera: bool = False,
    custom_script: str = "",
    polish_script: bool = False,
) -> dict:
    body = {
        "model": "gpt-4o-mini",
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    f"You are an expert {video_type} director, choreographer, and screenwriter crafting LTX-2.5 video prompts. "
                    "Output valid JSON only."
                ),
            },
            {
                "role": "user",
                "content": _llm_prompt_instructions(
                    theme, num_scenes, duration, style, language, total_duration, video_type, video_format, native_script=native_script, end_frames=end_frames, song_context=song_context, doc_mode=doc_mode, narrator=narrator, static_camera=static_camera, custom_script=custom_script, polish_script=polish_script
                ),
            },
        ],
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    raw_text = data["choices"][0]["message"]["content"]
    return _parse_json_lenient(raw_text)


def generate_storyboard_fallback(theme: str, num_scenes: int, duration: int, style: str) -> dict:
    """Built-in storyboard generator when no Gemini/OpenAI API key is configured."""
    lower = theme.lower()
    if "telugu" in lower and ("wife" in lower or "husband" in lower):
        char_bible = (
            "Cozy modern Hyderabad apartment living room with warm morning sunlight, indoor plants, and filter coffee mugs on a wooden table. "
            "On the left, Arjun, a charming 26-year-old South Indian man with neat short black hair, light stubble, wearing a casual olive-green cotton kurta. "
            "On the right, Priya, a cheerful 25-year-old South Indian woman with long wavy dark hair, small bindi, wearing a bright mustard-yellow kurti with silver jhumkas."
        )
        preset_scenes = [
            (
                "The Missing Coffee",
                f"Medium two-shot in a {char_bible} Smooth gentle push-in. Arjun looks dramatically at his empty coffee mug on the table, turns to Priya with a playful puppy-dog expression and speaks in expressive Telugu: 'Priya, naa filter coffee ekkada? Nuvvu taagesava?' Light comedic morning kitchen ambience.",
            ),
            (
                "Caught Red-Handed",
                f"Medium close-up in a {char_bible} Subtle camera pan to the right. Priya hides a steaming steel coffee tumbler behind her back with a mischievous grin, raises her eyebrows and replies playfully in Telugu: 'Nenu kaadu! Adi coffee devudu teesukelladu!' Soft playful chuckle and warm sunlight.",
            ),
            (
                "The Dramatic Negotiation",
                f"Medium two-shot in a {char_bible} Gentle tracking shot. Arjun leans forward with exaggerated Bollywood-style drama, puts his hand over his heart and says in warm funny Telugu: 'Sare, oka smile isthe nenu kotha coffee chesthanu!' Priya bursts into genuine laughter.",
            ),
            (
                "Sweet Ending",
                f"Warm cinematic medium two-shot in a {char_bible} Slow pull-back. Priya smiles lovingly, hands him the steaming coffee tumbler and says sweetly in Telugu: 'Sare hero, idigo mee coffee!' Both clink their mugs together laughing happily, warm romantic acoustic guitar notes fading in.",
            ),
        ]
        scenes = []
        for idx in range(num_scenes):
            title, prompt = preset_scenes[idx % len(preset_scenes)]
            scenes.append(
                {
                    "scene_number": idx + 1,
                    "title": title,
                    "duration": duration,
                    "style": style,
                    "prompt": prompt,
                }
            )
        return {
            "title": "Filter Coffee Romance (Telugu Skit)",
            "characters": char_bible,
            "scenes": scenes,
        }

    # Generic structured fallback for any other theme
    beats = [
        ("Opening Setup", "Wide establishing shot introducing the main characters and setting with natural cinematic motion and ambient sound."),
        ("Inciting Moment", "Medium shot with smooth camera push-in as the characters interact, expressive faces and natural dialogue."),
        ("Funny / Dramatic Twist", "Dynamic tracking shot capturing a surprising comedic or emotional reaction between the characters."),
        ("Memorable Finale", "Warm cinematic pull-back shot wrapping up the story on a high note with fitting background audio."),
    ]
    scenes = []
    for idx in range(num_scenes):
        beat_title, beat_desc = beats[idx % len(beats)]
        scenes.append(
            {
                "scene_number": idx + 1,
                "title": beat_title,
                "duration": duration,
                "style": style,
                "prompt": f"Scene {idx + 1} of '{theme}'. {beat_desc}",
            }
        )
    return {"title": theme[:60], "characters": "Consistent cast and setting across all scenes.", "scenes": scenes}


OPENAI_IMAGE_MODELS = (
    "gpt-image-2.6-sunburst",
    "gpt-image-2.5-sunburst",
    "gpt-image-2",
    "gpt-image-1",
)


def generate_reference_image_openai(api_key: str, image_prompt: str, dest_path: Path) -> Path | None:
    """Generate a 16:9 character reference image via OpenAI Images API (gpt-image-2.6 -> gpt-image-2 -> dall-e-3)."""
    attempts = [
        {"model": m, "prompt": image_prompt, "size": "1536x1024", "quality": "medium"}
        for m in OPENAI_IMAGE_MODELS
    ] + [
        {
            "model": "dall-e-3",
            "prompt": image_prompt,
            "size": "1792x1024",
            "response_format": "b64_json",
        },
    ]
    for payload in attempts:
        req = urllib.request.Request(
            "https://api.openai.com/v1/images/generations",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        try:
            print(f"Generating character reference image with OpenAI ({payload['model']})...")
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            item = data["data"][0]
            if item.get("b64_json"):
                dest_path.write_bytes(base64.b64decode(item["b64_json"]))
                return dest_path
            if item.get("url"):
                with urllib.request.urlopen(item["url"], timeout=60) as img_resp:
                    dest_path.write_bytes(img_resp.read())
                return dest_path
        except Exception as exc:
            print(f"  Note: OpenAI {payload['model']} image generation failed ({exc}); trying fallback...", file=sys.stderr)
    return None


def generate_character_sheet_gemini(api_key: str, char_name: str, turnaround_prompt: str, dest_path: Path) -> Path | None:
    """Generate an individual 3-view (front, 3/4 side profile, full back) turnaround sheet in plain neutral studio wear."""
    full_prompt = (
        f"Create a clean 16:9 horizontal actor/character body-and-face turnaround reference sheet for ONE person ({char_name}) "
        "on a plain neutral light-gray studio background showing 3 crisp full-body head-to-toe views side-by-side: "
        "1) Full Front view, 2) Full 3/4 Side profile view, 3) Full Back view. "
        "Dress them ONLY in plain, simple, form-fitting neutral studio clothing (plain light-gray fitted t-shirt and "
        "plain dark fitted pants) so their exact face, hairstyle, height, and body composition are clearly visible. "
        f"NO story costumes, NO text, NO labels, NO watermarks.\nCharacter details: {turnaround_prompt}"
    )
    for model_name in ("gemini-3.1-flash-image", "gemini-2.5-flash-image", "gemini-3-pro-image"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        body = {
            "contents": [{"parts": [{"text": full_prompt}]}],
            "generationConfig": {"responseModalities": ["IMAGE"]},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            print(f"Generating 3-view turnaround sheet for '{char_name}' with Gemini ({model_name}) -> {dest_path.name}")
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for cand in data.get("candidates", []):
                for part in cand.get("content", {}).get("parts", []):
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        dest_path.write_bytes(base64.b64decode(inline["data"]))
                        return dest_path
        except Exception as exc:
            print(f"  Note: Gemini {model_name} character sheet failed ({exc}); trying fallback...", file=sys.stderr)
    return None


def generate_scene_image_gemini(
    api_key: str,
    scene_prompt: str,
    dest_path: Path,
    video_format: str = "long",
) -> Path | None:
    """Generate a standalone 9:16 or 16:9 scene/landmark/wildlife/product keyframe with Gemini (NO turnaround wrapper)."""
    aspect_ratio = "9:16" if video_format == "short" else "16:9"
    for model_name in ("gemini-3.1-flash-image", "gemini-2.5-flash-image", "gemini-3-pro-image"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        body = {
            "contents": [{"parts": [{"text": scene_prompt}]}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                "imageConfig": {"aspectRatio": aspect_ratio},
            },
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            print(f"  Generating scene keyframe with Gemini ({model_name}, {aspect_ratio}) -> {dest_path.name}")
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for cand in data.get("candidates", []):
                for part in cand.get("content", {}).get("parts", []):
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        dest_path.write_bytes(base64.b64decode(inline["data"]))
                        return dest_path
        except Exception as exc:
            print(f"  Note: Gemini {model_name} scene image failed ({exc}); trying fallback...", file=sys.stderr)
    return None


def edit_scene_keyframe_gemini(
    api_key: str,
    ref_images: list[Path],
    scene_prompt: str,
    dest_path: Path,
    *,
    outfits: str = "",
    prev_keyframe: Path | None = None,
    video_format: str = "long",
) -> Path | None:
    """Generate a scene keyframe from plain-clothing character sheets + optional previous scene keyframe for outfit continuity."""
    parts: list[dict] = []
    for ref_image in ref_images:
        img_b64 = base64.b64encode(ref_image.read_bytes()).decode("ascii")
        mime = "image/jpeg" if ref_image.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
        parts.append({"inline_data": {"mime_type": mime, "data": img_b64}})

    prev_note = ""
    if prev_keyframe is not None and prev_keyframe.exists():
        img_b64 = base64.b64encode(prev_keyframe.read_bytes()).decode("ascii")
        mime = "image/jpeg" if prev_keyframe.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
        parts.append({"inline_data": {"mime_type": mime, "data": img_b64}})
        prev_note = (
            "The LAST attached image is the previous continuous shot from this same scene — carry over the EXACT "
            "same story outfits, room furniture, background props, window, and exact time-of-day lighting from that "
            "previous shot into this new camera angle/pose. DO NOT change sunset/daylight into nighttime and DO NOT "
            "add new background props or fairy lights. "
        )

    aspect_desc = "9:16 vertical portrait" if video_format == "short" else "16:9 widescreen"
    outfit_note = f"Story outfits for this scene (IGNORE the plain gray studio wear in the turnaround sheets): {outfits}\n" if outfits else ""
    edit_instruction = (
        f"The first {len(ref_images)} attached image(s) are plain-clothing actor turnaround sheets used ONLY for "
        "exact face, skin tone, hairstyle, height, and body composition — DO NOT copy their plain gray studio t-shirts/pants. "
        f"{prev_note}"
        f"{outfit_note}"
        f"Generate a SINGLE natural {aspect_desc} cinematic scene still frame (NOT a collage or split screen) "
        "with rich, vivid film colors and detailed environment matching the exact mood, lighting, body language, "
        "posture, hand gestures, and facial expression required by the scene context and content (e.g., powerful "
        "commanding stance and fierce/serious/intense/serene focus for epic/mythological/dramatic scenes — NEVER "
        "casual smiling, laughing, or relaxed posing unless explicitly requested by the scene; warm, bright, and "
        "homely for domestic scenes; never flat, washed-out, or sterile):\n"
        f"{scene_prompt}\n"
        "Single continuous cinematic frame only. In multi-character dialogue scenes, characters must look at each other "
        "(natural 3/4 eye-line) and NOT stare into the camera lens. No text, no labels, no watermarks."
    )
    parts.append({"text": edit_instruction})

    body = {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }
    for model_name in ("gemini-3.1-flash-image", "gemini-2.5-flash-image", "gemini-3-pro-image"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for cand in data.get("candidates", []):
                for part in cand.get("content", {}).get("parts", []):
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        dest_path.write_bytes(base64.b64decode(inline["data"]))
                        return dest_path
        except Exception as exc:
            print(f"  Note: Gemini {model_name} edit failed ({exc}); trying fallback...", file=sys.stderr)
    return None


def edit_scene_keyframe_openai(
    api_key: str,
    ref_images: list[Path],
    scene_prompt: str,
    dest_path: Path,
    *,
    outfits: str = "",
    prev_keyframe: Path | None = None,
    video_format: str = "long",
) -> Path | None:
    """Generate a character-consistent scene keyframe via OpenAI /v1/images/edits (multi-image)."""
    all_images = list(ref_images)
    prev_note = ""
    if prev_keyframe is not None and prev_keyframe.exists():
        all_images.append(prev_keyframe)
        prev_note = (
            "The LAST attached image is the previous continuous shot from this same scene — carry over the EXACT "
            "same story outfits, room furniture, background props, and exact time-of-day lighting into this new angle. "
        )

    aspect_desc = "9:16 vertical portrait" if video_format == "short" else "16:9 widescreen"
    img_size = "1024x1536" if video_format == "short" else "1536x1024"
    outfit_note = f"Story outfits for this scene (IGNORE plain gray studio wear in actor sheets): {outfits}\n" if outfits else ""
    edit_instruction = (
        f"The first {len(ref_images)} attached image(s) are plain-clothing actor turnaround sheets used ONLY for "
        "exact face, skin tone, hairstyle, height, and body composition — DO NOT copy their plain gray studio wear. "
        f"{prev_note}{outfit_note}"
        f"Generate a SINGLE natural {aspect_desc} cinematic starting frame (NOT a collage) matching the exact mood, "
        "lighting, body language, posture, and facial expression of this scene (for daytime scenes use crisp, bright, "
        "neutral 5500K natural white daylight with true colors — NO yellowish, amber, sepia, or golden-hour wash):\n"
        f"{scene_prompt}\n"
        "Single continuous cinematic frame only. In multi-character dialogue scenes, characters must look at each other "
        "(natural 3/4 eye-line) and NOT stare into the camera lens. No text, no labels, no watermarks."
    )

    for model_name in OPENAI_IMAGE_MODELS:
        boundary = f"----OpenAiEditBoundary{int(time.time() * 1000)}"
        fields = {
            "model": model_name,
            "prompt": edit_instruction,
            "size": img_size,
            "quality": "medium",
        }
        body = bytearray()
        for name, val in fields.items():
            body.extend(f"--{boundary}\r\n".encode())
            body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n'.encode())
        field_key = "image[]" if len(all_images) > 1 else "image"
        for img_path in all_images:
            mime = "image/jpeg" if img_path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
            body.extend(f"--{boundary}\r\n".encode())
            body.extend(
                f'Content-Disposition: form-data; name="{field_key}"; filename="{img_path.name}"\r\n'
                f"Content-Type: {mime}\r\n\r\n".encode()
            )
            body.extend(img_path.read_bytes())
            body.extend(b"\r\n")
        body.extend(f"--{boundary}--\r\n".encode())

        req = urllib.request.Request(
            "https://api.openai.com/v1/images/edits",
            data=bytes(body),
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            item = data["data"][0]
            if item.get("b64_json"):
                dest_path.write_bytes(base64.b64decode(item["b64_json"]))
                return dest_path
            if item.get("url"):
                with urllib.request.urlopen(item["url"], timeout=60) as img_resp:
                    dest_path.write_bytes(img_resp.read())
                return dest_path
        except Exception as exc:
            print(f"  Note: OpenAI {model_name} image edit failed ({exc}); trying fallback...", file=sys.stderr)
    return None


LOCAL_GPU_IMAGE_BACKENDS = {"flux", "qwen", "omnigen2", "zimage"}


def _resolve_vast_api_url(args: argparse.Namespace) -> str | None:
    if args.url:
        return args.url.rstrip("/")
    try:
        sys.path.insert(0, str(PROJECT_ROOT / "api"))
        from test_api_client import discover_api_url

        return discover_api_url(args.config, args.env, 8080).rstrip("/")
    except Exception:
        return None


def get_fal_api_key(config_path: str) -> tuple[str, str]:
    """Return `(fal_api_key, zimage_model)` from config.toml [fal] or FAL_KEY env var."""
    key = (os.environ.get("FAL_KEY") or os.environ.get("FAL_API_KEY") or "").strip()
    model = "fal-ai/z-image/turbo"
    try:
        cfg = load_config(config_path)
        fcfg = cfg.get("fal") or {}
        if not key:
            key = str(fcfg.get("api_key") or "").strip()
        if fcfg.get("zimage_model"):
            model = str(fcfg["zimage_model"]).strip()
    except Exception:
        pass
    return key, model


def generate_image_fal_zimage(
    fal_key: str,
    prompt: str,
    dest_path: Path,
    *,
    width: int = 1536,
    height: int = 1024,
    seed: int | None = None,
    model: str = "fal-ai/z-image/turbo",
) -> Path | None:
    """Generate a fast image via fal.ai Z-Image-Turbo (~1.5s) so local RTX 3090 stays 100% locked on FLUX."""
    if not fal_key:
        return None
    endpoint = f"https://fal.run/{model.lstrip('/')}"
    payload: dict = {
        "prompt": prompt,
        "image_size": {"width": int(width), "height": int(height)},
        "num_inference_steps": 8,
        "num_images": 1,
        "enable_safety_checker": False,
        "output_format": "png",
    }
    if seed is not None:
        payload["seed"] = int(seed)
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Key {fal_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        imgs = data.get("images") or []
        img_url = imgs[0].get("url") if imgs and isinstance(imgs[0], dict) else None
        if not img_url:
            return None
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(img_url, timeout=60) as img_resp:
            dest_path.write_bytes(img_resp.read())
        return dest_path if dest_path.exists() and dest_path.stat().st_size > 0 else None
    except Exception as exc:
        print(f"  Warning: fal.ai Z-Image failed ({exc}); falling back to local GPU...", file=sys.stderr, flush=True)
        return None


_FAL_VIDEO_MODELS = {
    "fal_kling": "fal-ai/kling-video/v2.1/master/image-to-video",
    "fal_veo3": "fal-ai/veo3/fast/image-to-video",
    "fal_hailuo": "fal-ai/minimax/hailuo-02/standard/image-to-video",
    "fal_seedance": "fal-ai/bytedance/seedance/v1/pro/image-to-video",
}


def generate_video_via_fal(
    fal_key: str,
    backend_id: str,
    prompt: str,
    dest_mp4: Path,
    *,
    image_path: Path | None = None,
    duration: int = 5,
    video_format: str = "long",
) -> Path | None:
    """Fast Cloud Motion via Fal.ai Queue API (Kling 2.1 / Veo 3 Fast / Hailuo 02 / Seedance Pro)."""
    model_id = _FAL_VIDEO_MODELS.get(backend_id)
    if not fal_key or not model_id:
        return None
    try:
        payload: dict[str, Any] = {
            "prompt": prompt,
            "aspect_ratio": "9:16" if video_format == "short" else "16:9",
            "duration": "5" if duration <= 6 else "10",
        }
        if image_path is not None and image_path.exists():
            mime = "image/jpeg" if image_path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
            b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
            payload["image_url"] = f"data:{mime};base64,{b64}"
        headers = {
            "Authorization": f"Key {fal_key}",
            "Content-Type": "application/json",
            "User-Agent": "LuminaStudio/1.0",
        }
        req = urllib.request.Request(
            f"https://queue.fal.run/{model_id}",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            qdata = json.loads(resp.read().decode("utf-8"))
        status_url = qdata.get("status_url")
        response_url = qdata.get("response_url")
        if not status_url or not response_url:
            return None
        print(f"  [Fast Cloud Motion: {backend_id}] Submitted -> polling {model_id}...", flush=True)
        deadline = time.time() + 420
        while time.time() < deadline:
            time.sleep(4)
            sreq = urllib.request.Request(status_url, headers={"Authorization": f"Key {fal_key}"})
            with urllib.request.urlopen(sreq, timeout=30) as sr:
                st = json.loads(sr.read().decode("utf-8"))
            state_s = str(st.get("status") or "").upper()
            if state_s == "COMPLETED":
                break
            if state_s in {"FAILED", "CANCELLED"}:
                raise RuntimeError(f"Fal job {state_s}: {st}")
        rreq = urllib.request.Request(response_url, headers={"Authorization": f"Key {fal_key}"})
        with urllib.request.urlopen(rreq, timeout=60) as rr:
            rdata = json.loads(rr.read().decode("utf-8"))
        vid_obj = rdata.get("video") if isinstance(rdata.get("video"), dict) else {}
        vid_url = vid_obj.get("url") or rdata.get("video_url")
        if not vid_url:
            return None
        dest_mp4.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(vid_url, timeout=120) as vr:
            dest_mp4.write_bytes(vr.read())
        return dest_mp4 if dest_mp4.exists() and dest_mp4.stat().st_size > 0 else None
    except Exception as exc:
        print(f"  Warning: Fast Cloud Motion ({backend_id}) failed ({exc}); falling back to Vast.ai LTX-2.5...", file=sys.stderr, flush=True)
        return None


def _resolve_vast_image_api_url(args: argparse.Namespace, fallback_url: str | None = None) -> str | None:
    """Resolve dedicated Image GPU API URL (RTX 3090 `image` env) with seamless fallback to single-box URL."""
    env_override = (os.environ.get("VAST_IMAGE_API_URL") or "").strip()
    if env_override:
        return env_override.rstrip("/")
    try:
        sys.path.insert(0, str(PROJECT_ROOT / "api"))
        from test_api_client import discover_api_url

        img_url = discover_api_url(args.config, "image", 8080)
        if img_url:
            return img_url.rstrip("/")
    except Exception:
        pass
    return fallback_url


def generate_image_vast_api(
    base_url: str,
    model_name: str,
    prompt: str,
    dest_path: Path,
    *,
    ref_images: list[Path] | None = None,
    width: int = 1536,
    height: int = 1024,
    seed: int = 42,
    api_key: str = "",
) -> Path | None:
    """Call POST {base_url}/images/edit on the Vast.ai GPU (flux, qwen, omnigen2, or zimage)."""
    boundary = f"----VastImgBoundary{int(time.time() * 1000)}"
    fields = {
        "prompt": prompt,
        "model": model_name,
        "width": str(width),
        "height": str(height),
        "seed": str(seed),
    }
    body = bytearray()
    for name, val in fields.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n'.encode())
    for img_path in ref_images or []:
        if not img_path.exists():
            continue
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
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            dest_path.write_bytes(resp.read())
        return dest_path if dest_path.exists() and dest_path.stat().st_size > 0 else None
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace").strip()
        print(f"  Note: Vast.ai local GPU image ({model_name}) failed ({exc}): {err_body[:600]}", file=sys.stderr)
        return None
    except Exception as exc:
        print(f"  Note: Vast.ai local GPU image ({model_name}) failed ({exc}).", file=sys.stderr)
        return None


def fact_check_documentary_storyboard(gemini_key: str, storyboard: dict, story_dir: Path) -> dict:
    """Verify EVERY documentary & tour scene's historical, geographical, and factual claims against live Google Search
    using Gemini 2.5 Flash Grounding BEFORE generating any TTS, images, or video.

    Processes in 12-scene batches so even 25-minute deep documentaries are 100% verified without hitting token limits.
    Any unverified, exaggerated, or fabricated scene is COMPLETELY REPLACED/RECREATED (title, narration, keyframe_prompt,
    prompt, shots, and location) with 100% verifiable real-world facts and logged in `fact_check_report.json`.
    """
    scenes = storyboard.get("scenes")
    if not gemini_key or not isinstance(scenes, list) or not scenes:
        return storyboard
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent?key={gemini_key}"
        by_num = {int(sc.get("scene_number", 0)): sc for sc in scenes}
        all_corrections: list[dict] = []
        batch_summaries: list[str] = []
        batch_size = 12
        total_batches = (len(scenes) + batch_size - 1) // batch_size
        t0 = time.perf_counter()
        print(
            f"Running live Google Search fact-check on all {len(scenes)} scenes ({total_batches} batch(es))...",
            flush=True,
        )
        applied = 0
        for b_idx in range(0, len(scenes), batch_size):
            batch = scenes[b_idx : b_idx + batch_size]
            compact_scenes = [
                {
                    "scene_number": sc.get("scene_number"),
                    "title": sc.get("title", ""),
                    "narration": sc.get("narration", ""),
                    "keyframe_prompt": sc.get("keyframe_prompt", ""),
                    "prompt": sc.get("prompt", ""),
                    "shots": [
                        {
                            "shot_number": sh.get("shot_number"),
                            "keyframe_prompt": sh.get("keyframe_prompt", ""),
                            "prompt": sh.get("prompt", ""),
                        }
                        for sh in (sc.get("shots") or [])
                        if isinstance(sh, dict)
                    ],
                    "location": sc.get("location"),
                }
                for sc in batch
            ]
            fc_prompt = (
                "You are a strict National Geographic / BBC documentary & travel fact-checker with live Google Search.\n"
                f"Title: {storyboard.get('title', '')}\n"
                f"Setting: {storyboard.get('setting', '')}\n"
                "Verify EVERY historical claim, date, age, statistic, physical structure, landmark, GPS coordinate, "
                "geography, road/corridor name, and cultural detail in these scenes using Google Search:\n"
                f"{json.dumps(compact_scenes, ensure_ascii=False)}\n\n"
                "MANDATORY RULE: If ANY scene contains unverified, fabricated, exaggerated, or inaccurate facts "
                "(e.g., invented underground vaults, wrong founding years, wrong GPS coordinates, wrong river/highway names, "
                "or non-existent landmarks), you MUST COMPLETELY REPLACE/RECREATE that scene's title, narration, "
                "keyframe_prompt, prompt, shots (if present), and location (if present) with 100% verified real-world facts "
                "in the exact same language and style. Keep artistic lighting/camera directions intact.\n"
                "Return ONLY valid JSON (no markdown fences) with this exact schema:\n"
                "{\n"
                '  "overall_verified": true,\n'
                '  "summary": "1-sentence verification summary for this batch",\n'
                '  "corrections": [\n'
                "    {\n"
                '      "scene_number": 2,\n'
                '      "issue": "Brief explanation of the unverified or inaccurate claim",\n'
                '      "title": "Recreated 100% factual scene title",\n'
                '      "narration": "Recreated 100% factual narration in the exact same language & length",\n'
                '      "keyframe_prompt": "Recreated factual keyframe visual matching real-world place",\n'
                '      "prompt": "Recreated factual motion prompt matching the corrected narration",\n'
                '      "shots": [{"shot_number": 1, "keyframe_prompt": "...", "prompt": "..."}],\n'
                '      "location": {"name": "Verified Landmark Name", "subtitle": "Verified highlight", "lat": 0.0, "lon": 0.0}\n'
                "    }\n"
                "  ]\n"
                "}\n"
                "If all scenes in this batch are factually accurate, return `\"corrections\": []`."
            )
            body = {
                "contents": [{"parts": [{"text": fc_prompt}]}],
                "tools": [{"google_search": {}}],
                "generationConfig": {"temperature": 0.1},
            }
            req = urllib.request.Request(
                url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST"
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            raw = "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
            if "```" in raw:
                m_jb = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", raw)
                if m_jb:
                    raw = m_jb.group(1).strip()
            start_b, end_b = raw.find("{"), raw.rfind("}")
            if start_b != -1 and end_b > start_b:
                raw = raw[start_b : end_b + 1]
            report_b = json.loads(raw)
            if report_b.get("summary"):
                batch_summaries.append(str(report_b["summary"]))
            corrections = report_b.get("corrections") if isinstance(report_b.get("corrections"), list) else []
            for corr in corrections:
                if not isinstance(corr, dict):
                    continue
                snum = int(corr.get("scene_number") or 0)
                target_sc = by_num.get(snum)
                if not target_sc:
                    continue
                issue = str(corr.get("issue") or "unverified claim").strip()
                for field in ("title", "narration", "keyframe_prompt", "prompt"):
                    new_val = str(corr.get(field) or "").strip()
                    if new_val:
                        target_sc[field] = new_val
                if isinstance(corr.get("location"), dict) and corr["location"].get("lat") is not None:
                    old_loc = target_sc.get("location") if isinstance(target_sc.get("location"), dict) else {}
                    merged_loc = dict(old_loc)
                    merged_loc.update(corr["location"])
                    target_sc["location"] = merged_loc
                if isinstance(corr.get("shots"), list) and corr["shots"] and isinstance(target_sc.get("shots"), list):
                    for idx_sh, c_sh in enumerate(corr["shots"]):
                        if idx_sh < len(target_sc["shots"]) and isinstance(c_sh, dict):
                            for sf in ("keyframe_prompt", "prompt"):
                                if str(c_sh.get(sf) or "").strip():
                                    target_sc["shots"][idx_sh][sf] = str(c_sh[sf]).strip()
                elif isinstance(target_sc.get("shots"), list) and target_sc["shots"]:
                    if str(corr.get("keyframe_prompt") or "").strip():
                        target_sc["shots"][0]["keyframe_prompt"] = str(corr["keyframe_prompt"]).strip()
                    if str(corr.get("prompt") or "").strip():
                        target_sc["shots"][0]["prompt"] = str(corr["prompt"]).strip()
                all_corrections.append(corr)
                applied += 1
                print(f"  [FACT-CHECK REPLACED] Scene {snum}: {issue}", flush=True)

        elapsed = time.perf_counter() - t0
        if applied == 0:
            print(f"  [FACT-CHECK PASS] All {len(scenes)} scenes verified against live Google Search ({elapsed:.1f}s).", flush=True)
        else:
            print(f"  [FACT-CHECK DONE] Replaced/recreated {applied} non-factual scene(s) via live Google Search ({elapsed:.1f}s).", flush=True)
        try:
            full_report = {
                "overall_verified": True,
                "total_scenes_checked": len(scenes),
                "scenes_replaced": applied,
                "summaries": batch_summaries,
                "corrections": all_corrections,
            }
            (story_dir / "fact_check_report.json").write_text(
                json.dumps(full_report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
        except Exception:
            pass
    except Exception as exc:
        print(f"  Note: documentary fact-check skipped ({exc})", file=sys.stderr, flush=True)
    return storyboard


def generate_deep_auto_storyboard_gemini(
    gemini_key: str,
    args: argparse.Namespace,
) -> dict:
    """Universal 3-Pass Studio Architect for ALL long-form production types (>2 min or --deep-auto, up to 3 hrs):

      Pass 1 (Master Outline & World Bible): Locks title, characters, 360° environments, YouTube packaging,
             and compact 2-3 scene chapters (with live Google Search grounding for Documentaries & Tours).
      Pass 2 (Per-Chapter Screenplay & Multi-Shot Breakdown): Expands 1 chapter at a time (2-3 scenes,
             ~2,200 tokens — well under 8,192 max tokens, ZERO truncation even for 1.5-3 hr episodes!),
             carrying forward story/outfit continuity from the previous chapter.
      Pass 3 (Per-Chapter Cinematography & Model-Aware Polish): Dedicated DP pass tailored to the selected
             image model (Gemini 3 Pro / Z-Image / FLUX) + LTX-2.5 motion model to elevate lens, lighting,
             rich color depth, camera motion, and synced Foley SFX.
    """
    vtype = args.video_type.lower().strip()
    is_tour = vtype == "tour"
    is_doc_or_tour = vtype in ("documentary", "tour")
    is_auto = bool(getattr(args, "deep_auto", False))
    target_dur = int(args.total_duration or 0)
    if is_auto:
        max_dur = max(180, min(1500, int(getattr(args, "max_duration", 1500) or 1500)))
    else:
        max_dur = max(180, min(10800, target_dur or 600))
    max_mins = max(3, round(max_dur / 60))
    # Cap each chapter to 2-3 scenes (~30-45s) so every Pass 2 & Pass 3 call stays ~2,200 tokens (<30% of 8192 limit!)
    target_ch_count = max(4, min(40, round((target_dur or min(max_dur, 720)) / 42)))

    lang = (args.language or "English").split(",")[0].strip() or "English"
    eff_mode, doc_guidance, _ = prompt_loader.load_doc_mode_directive(args.doc_mode, args.theme) if is_doc_or_tour else ("story", "", False)
    role_desc, type_focus = prompt_loader.load_type_directive(vtype)
    sheet_style_desc, _ = prompt_loader.get_style_visual_directives(args.style)
    img_model_label = str(getattr(args, "image_backend", "auto") or "auto").strip().lower()
    if img_model_label in ("", "auto"):
        img_model_label = "fal-ai/z-image/turbo" if getattr(args, "studio_mode", "prod") == "test" else "gemini-3.1-flash-image"
    elif img_model_label in ("fal_zimage", "zimage"):
        img_model_label = "fal-ai/z-image/turbo"
    elif img_model_label == "gemini":
        img_model_label = "gemini-3.1-flash-image"
    elif img_model_label == "flux":
        img_model_label = "FLUX.2-klein-4B"

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent?key={gemini_key}"

    dur_mission = (
        f"- YOU decide the ideal natural total runtime based on how much rich verifiable material exists "
        f"(5 min up to HARD MAX CAP of {max_mins} min / {max_dur}s — NEVER pad with fluff!).\n"
        f"- Divide into 6 to 14 compact chapters (strictly 2-3 scenes per chapter).\n"
        if is_auto
        else f"- Plan an exact ~{max_mins}-minute ({max_dur}s) production divided into ~{target_ch_count} compact chapters "
             f"(STRICTLY 2-3 scenes per chapter so every chapter stays rich and detailed).\n"
    )
    char_env_schema = (
        '  "environments": [],\n'
        '  "characters": [],\n'
        if is_doc_or_tour
        else (
            '  "environments": [\n'
            '    {"id": "env_01", "name": "Location Name", "description": "Architecture, wall color, flooring, lighting", "views": {"front": "...", "reverse": "...", "left": "...", "right": "..."}}\n'
            '  ],\n'
            '  "characters": [\n'
            '    {"name": "Character first name", "description": "Exact regional ethnicity, age, build, facial features, skin tone, hairstyle (for divine/mythological deities include exact sacred iconography, crown, ornaments & traditional attire)", '
            f'"turnaround_prompt": "Full-body character reference sheet of this single figure on a clean neutral background across 3 crisp views side-by-side (front, 3/4 side, back) — for modern/human actors wear plain form-fitting light-gray t-shirt and dark trousers; for DIVINE/MYTHOLOGICAL DEITIES wear their full traditional sacred attire, golden crown, divine ornaments & regalia (NEVER plain gray t-shirt), {sheet_style_desc}, NO text or labels"}}\n'
            '  ],\n'
        )
    )

    outline_prompt = (
        f"You are an {role_desc} planning a theatrical, deeply crafted {vtype} ({eff_mode}) on:\n"
        f'"{args.theme}"\n\n'
        f"{('Mode guidance: ' + doc_guidance + chr(10)) if doc_guidance else ''}"
        f"Type focus: {type_focus}\n"
        f"Target language: {lang} ({'native script' if args.native_script else 'natural colloquial phrasing'})\n"
        f"Visual style: {args.style} | Format: {'9:16 Vertical' if args.video_format == 'short' else '16:9 Widescreen'}\n\n"
        "PASS 1 — MASTER OUTLINE & WORLD BIBLE:\n"
        + ("- Use live Google Search to gather 100% VERIFIED real-world facts, dates, figures, and real landmarks.\n" if is_doc_or_tour else "- Craft an unforgettable dramatic/emotional arc with distinct characters and 360-degree environments.\n")
        + dur_mission
        + "\nReturn ONLY valid JSON (no markdown fences) with this exact schema:\n"
        "{\n"
        '  "title": "Compelling title",\n'
        f'  "chosen_duration_sec": {target_dur or 720},\n'
        '  "thumbnail_hook": "Punchy 3-6 word spoiler-free curiosity hook in the target language",\n'
        '  "youtube_packaging": {\n'
        '    "title": "High-CTR YouTube title (<=70 chars)",\n'
        '    "alt_titles": ["Alt title 1", "Alt title 2"],\n'
        '    "description": "Engaging 2-3 sentence YouTube description with comment trigger & 5-7 hashtags",\n'
        '    "tags": ["tag1", "tag2", "tag3", "tag4", "tag5", "tag6", "tag7", "tag8"],\n'
        '    "hashtags": ["#Tag1", "#Tag2", "#Tag3", "#Tag4"],\n'
        '    "pinned_comment": "Short engagement pinned comment in target language"\n'
        "  },\n"
        '  "setting": "Main visual setting & cinematic mood",\n'
        '  "travel_recommendation": "1 practical insider tip (for tours) or key takeaway (for docs/stories)",\n'
        f"{char_env_schema}"
        '  "chapters": [\n'
        "    {\n"
        '      "chapter_number": 1,\n'
        '      "title": "Chapter / Sequence title",\n'
        '      "scene_count": 3,\n'
        '      "day": 1,\n'
        '      "story_beats": ["Beat 1 with verified fact or dramatic turn", "Beat 2"],\n'
        '      "locations_or_landmarks": ["Real landmark or env_01"]\n'
        "    }\n"
        "  ]\n"
        "}"
    )
    print(f"=== Pass 1/3: Master Outline & World Bible ({vtype}, up to {max_mins}m{' + live Google Search' if is_doc_or_tour else ''}) ===", flush=True)
    body1: dict = {
        "contents": [{"parts": [{"text": outline_prompt}]}],
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": 8192},
    }
    if is_doc_or_tour:
        body1["tools"] = [{"google_search": {}}]
    else:
        body1["generationConfig"]["responseMimeType"] = "application/json"
        body1["generationConfig"]["thinkingConfig"] = {"thinkingBudget": 0}
    req1 = urllib.request.Request(
        url, data=json.dumps(body1).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req1, timeout=75) as resp1:
        data1 = json.loads(resp1.read().decode("utf-8"))
    parts1 = data1.get("candidates", [{}])[0].get("content", {}).get("parts", [])
    raw1 = "\n".join(str(p.get("text") or "") for p in parts1 if isinstance(p, dict)).strip()
    if "```" in raw1:
        m1 = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", raw1)
        if m1:
            raw1 = m1.group(1).strip()
    s1, e1 = raw1.find("{"), raw1.rfind("}")
    if s1 != -1 and e1 > s1:
        raw1 = raw1[s1 : e1 + 1]
    outline = json.loads(raw1)
    chapters = outline.get("chapters") if isinstance(outline.get("chapters"), list) else []
    if not chapters:
        raise RuntimeError("Pass 1 outline returned no chapters.")
    chosen_sec = min(max_dur, int(outline.get("chosen_duration_sec") or target_dur or 600))
    outline_chars = [] if vtype == "documentary" else (outline.get("characters") if isinstance(outline.get("characters"), list) else [])
    outline_envs = outline.get("environments") if isinstance(outline.get("environments"), list) else []
    print(f"  -> Planned {len(chapters)} chapters (~{round(chosen_sec / 60, 1)} min): {outline.get('title')}", flush=True)

    is_doc_only = vtype == "documentary"
    all_scenes: list[dict] = []
    cum_sec = 0
    prev_summary = ""
    for ch_idx, ch_obj in enumerate(chapters):
        if cum_sec >= max_dur and not is_doc_only:
            break
        # For documentaries, NEVER drop final chapters (e.g. Nature & Wildlife, Future Outlook):
        # if runtime budget is tight, cap remaining chapters to 1 tight scene each so the full arc finishes cleanly.
        rem_chapters = max(1, len(chapters) - ch_idx)
        doc_tight_budget = is_doc_only and (cum_sec >= max_dur or (max_dur - cum_sec) / rem_chapters < 20)
        ch_num = ch_obj.get("chapter_number", len(all_scenes) + 1)
        ch_title = str(ch_obj.get("title") or f"Chapter {ch_num}")
        loc_schema = (
            '      "location": {"name": "Exact Real Landmark/City", "subtitle": "3-6 word highlight", "day": 1, "transport": "Train / Metro / Bus / Ferry / Cab / Walk", "lat": 0.0, "lon": 0.0},\n'
            if is_tour
            else (
                '      "location": {"name": "Exact Famous Landmark Name (2-5 words)", "region": "City or Region, Country", "lat": 0.0, "lon": 0.0},\n'
                if is_doc_only
                else ""
            )
        )
        # --- PASS 2: Per-Chapter Screenplay & Multi-Shot Breakdown (strictly 2-3 scenes -> ~2,200 tokens!) ---
        continuity_note = (
            f"\nPrevious chapter ended with: {prev_summary}\nMaintain smooth editorial flow to this new chapter.\n"
            if (prev_summary and is_doc_only)
            else (f"\nPrevious chapter ended with: {prev_summary}\nMaintain strict outfit, character, and story continuity.\n" if prev_summary else "")
        )
        cast_env_ctx = (
            f"Environments: {json.dumps([{'id': e.get('id'), 'name': e.get('name')} for e in outline_envs], ensure_ascii=False)}\n"
            if (is_doc_only and outline_envs)
            else (
                f"Characters: {json.dumps([{'name': c.get('name'), 'description': c.get('description')} for c in outline_chars], ensure_ascii=False)}\n"
                f"Environments: {json.dumps([{'id': e.get('id'), 'name': e.get('name')} for e in outline_envs], ensure_ascii=False)}\n"
                if (outline_chars or outline_envs)
                else ""
            )
        )
        scene_count_rule = (
            "- Write EXACTLY 1 rich, high-impact scene for this chapter to stay within runtime while completing the full arc.\n"
            if doc_tight_budget
            else "- Write 2 to 3 scenes for this chapter.\n"
        )
        doc_screenplay_rule = (
            "- For EACH scene, write BBC/Vox broadcast `narration` (30-42 words, 2-3 punchy journalistic sentences in target language: "
            "fact/hook + vivid human or engineering contrast + narrative bridge) AND a `shots` array with 2 to 3 distinct 5-6s visual cuts "
            "(Wide Establishing -> Intimate Detail/Macro -> Hero Angle). Leave `outfits` EMPTY (`\"\"`) — ZERO AI presenters/hosts posing on camera! "
            "Keep EVERY shot's `keyframe_prompt` 100% isolated to THAT exact shot's real setting (indoor labs/cleanrooms/museums stay strictly indoors). "
            "Keep top-level `keyframe_prompt` and `prompt` equal to Shot 1. NO voiceover dialogue inside `prompt`.\n"
            if is_doc_only
            else (
                "- For EACH scene, write rich continuous `narration` (18-28 words in target language) AND a `shots` array with "
                "2 to 3 distinct 5-6s visual cuts of the SAME landmark/topic (Wide Establishing -> Local Detail -> Hero Angle). "
                "Keep top-level `keyframe_prompt` and `prompt` equal to Shot 1. NO voiceover dialogue inside `prompt`.\n"
                if is_tour
                else "- For EACH scene, write natural everyday colloquial spoken dialogue (1 speaker per 5-8s shot, never stiff textbook phrasing), "
                     "explicit `outfits`, `environment_id`, `camera_angle` (front|reverse|left|right), and `continue_from_previous_frame`.\n"
            )
        )
        exp_prompt = (
            f"PASS 2 — SCREENPLAY & MULTI-SHOT BREAKDOWN for Chapter {ch_num}/{len(chapters)} of the {vtype} "
            f'"{outline.get("title", args.theme)}".\n'
            f"Language: {lang} ({'native script' if args.native_script else 'natural colloquial phrasing'}) | Style: {args.style}\n"
            f"Format: {'9:16 Vertical' if args.video_format == 'short' else '16:9 Widescreen'}\n"
            f"{cast_env_ctx}{continuity_note}"
            f"Chapter brief:\n{json.dumps(ch_obj, ensure_ascii=False)}\n\n"
            "RULES:\n"
            + scene_count_rule
            + doc_screenplay_rule
            + "Return ONLY valid JSON: {\"scenes\": [ ... ]} where each scene has:\n"
            "{\n"
            '  "scene_number": 1,\n'
            '  "title": "Scene title",\n'
            '  "duration": 8,\n'
            f'  "style": "{args.style}",\n'
            '  "same_outfit_as_previous": false,\n'
            '  "continue_from_previous_frame": false,\n'
            '  "environment_id": "env_01",\n'
            '  "camera_angle": "front",\n'
            '  "outfits": "",\n'
            '  "keyframe_prompt": "Detailed starting frame (NO text/watermarks)",\n'
            f"{loc_schema}"
            + (
                '  "narration": "30-42 words (2-3 crisp BBC/Vox sentences) in target language",\n'
                if is_doc_only
                else ('  "narration": "18-28 words continuous narration in target language",\n' if is_tour else "")
            )
            + '  "foley_sfx": "Synced realistic environmental Foley",\n'
            '  "prompt": "Complete LTX-2.5 video + audio motion prompt"'
            + (
                ',\n  "shots": [\n'
                '    {"shot_number": 1, "duration": 6, "keyframe_prompt": "...", "foley_sfx": "...", "prompt": "..."},\n'
                '    {"shot_number": 2, "duration": 6, "keyframe_prompt": "...", "foley_sfx": "...", "prompt": "..."},\n'
                '    {"shot_number": 3, "duration": 5, "keyframe_prompt": "...", "foley_sfx": "...", "prompt": "..."}\n'
                "  ]\n"
                if is_doc_or_tour
                else "\n"
            )
            + "}"
        )
        print(f"  -> Pass 2/3 (Screenplay): Chapter {ch_num}/{len(chapters)} — {ch_title}...", flush=True)
        body2 = {
            "contents": [{"parts": [{"text": exp_prompt}]}],
            "generationConfig": {
                "temperature": 0.45,
                "maxOutputTokens": 8192,
                "thinkingConfig": {"thinkingBudget": 0},
                "responseMimeType": "application/json",
            },
        }
        parsed2 = None
        for _attempt in range(2):
            try:
                req2 = urllib.request.Request(
                    url, data=json.dumps(body2).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST"
                )
                with urllib.request.urlopen(req2, timeout=75) as resp2:
                    data2 = json.loads(resp2.read().decode("utf-8"))
                raw2 = data2["candidates"][0]["content"]["parts"][0]["text"]
                parsed2 = _parse_json_lenient(raw2)
                break
            except Exception as exc_ch:
                print(f"     Chapter {ch_num} screenplay retry {_attempt + 1}: {exc_ch}", flush=True)
        if not isinstance(parsed2, dict) or not parsed2.get("scenes"):
            continue
        ch_scenes = [s for s in parsed2["scenes"] if isinstance(s, dict)]

        # --- PASS 3: Per-Chapter Director of Photography / Model-Aware Cinematography Polish ---
        if "z-image" in img_model_label.lower():
            model_img_rules = (
                "Z-IMAGE-TURBO PROMPT RULES: Front-load the camera perspective and main subject in the FIRST 12 words "
                "(e.g., 'High-altitude panoramic aerial helicopter photograph of Helsinki skyline and harbor...'). "
                "Use crisp, concrete visual nouns and vivid colors; NEVER write technical Kelvin numbers like '5500K'; "
                "NEVER include foreground people on aerial, drone, helicopter, city panorama, or landscape shots "
                "(explicitly describe pure unobstructed aerial architecture/landscape)."
            )
        elif "gemini" in img_model_label.lower():
            model_img_rules = (
                "GEMINI 3.1 FLASH IMAGE PROMPT RULES: Name the exact real-world city, landmark, monument, and architectural "
                "details with photojournalistic National Geographic accuracy, crisp bright natural daylight, deep blue skies, "
                "and layered foreground-midground-background depth. On aerial/drone/helicopter city overview shots, keep the "
                "frame 100% pure panoramic skyline/landscape with NO foreground people posing."
            )
        else:
            model_img_rules = (
                f"{img_model_label} PROMPT RULES: Concrete, unambiguous visual composition with clear subject placement, "
                "unobstructed hero framing, crisp architectural/environmental textures, and NO foreground people on aerial/landscape shots."
            )
        dp_prompt = (
            f"PASS 3 — DIRECTOR OF PHOTOGRAPHY & MODEL-AWARE CINEMATOGRAPHY POLISH for Chapter {ch_num}/{len(chapters)}.\n"
            f"Target Image Model: {img_model_label} | Target Motion Model: LTX-2.5 | Visual Style: {args.style}\n"
            f"Input chapter scenes JSON:\n{json.dumps({'scenes': ch_scenes}, ensure_ascii=False)}\n\n"
            "UPGRADE EVERY `keyframe_prompt`, `prompt`, `foley_sfx`, and `shots[]` (while keeping `title`, `narration`, "
            "`outfits`, `location`, `environment_id`, and spoken dialogue 100% intact!):\n"
            "1. BRIGHT NATURAL DAYLIGHT (NEVER DULL, NEVER YELLOWISH/GOLDEN HUE): "
            "Use crisp, bright, true-to-life natural white daylight with vibrant real colors (clear blue skies, "
            "lush natural greens, clean whites, accurate skin tones). STRICTLY DO NOT write 'golden hour', 'golden amber', "
            "'amber sunrise', 'warm golden light', or orange/yellowish sunset tints on daytime scenes!\n"
            f"2. MODEL-SPECIFIC IMAGE PROMPTS (`keyframe_prompt`): {model_img_rules} NO text, labels, watermarks, or close foreground birds.\n"
            "3. LTX-2.5 TEMPORAL MOTION PROMPTS (`prompt`): Focus strictly on continuous motion starting from the keyframe — "
            "one smooth, purposeful camera movement (sweeping aerial flyover, slow dolly glide, crane reveal — never static frozen tripod) "
            "+ subtle physical movement (rippling water, drifting clouds, swaying trees, moving traffic/ships) + grounded Foley in `foley_sfx`.\n"
            "Return ONLY valid JSON with the exact same `{\"scenes\": [...]}` structure."
        )
        print(f"  -> Pass 3/3 (Cinematography DP): Polishing Chapter {ch_num}/{len(chapters)} for {img_model_label} + LTX-2.5...", flush=True)
        body3 = {
            "contents": [{"parts": [{"text": dp_prompt}]}],
            "generationConfig": {
                "temperature": 0.35,
                "maxOutputTokens": 8192,
                "thinkingConfig": {"thinkingBudget": 0},
                "responseMimeType": "application/json",
            },
        }
        try:
            req3 = urllib.request.Request(
                url, data=json.dumps(body3).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST"
            )
            with urllib.request.urlopen(req3, timeout=75) as resp3:
                data3 = json.loads(resp3.read().decode("utf-8"))
            parsed3 = _parse_json_lenient(data3["candidates"][0]["content"]["parts"][0]["text"])
            if isinstance(parsed3, dict) and isinstance(parsed3.get("scenes"), list) and len(parsed3["scenes"]) == len(ch_scenes):
                merged_ch_scenes = []
                for orig_sc, dp_sc in zip(ch_scenes, parsed3["scenes"]):
                    if not isinstance(dp_sc, dict):
                        merged_ch_scenes.append(orig_sc)
                        continue
                    merged = dict(orig_sc)
                    # Only take cinematography/prompt upgrades from Pass 3 — NEVER allow Pass 3 to drop
                    # narration, title, location, duration, or other Pass 2 editorial fields!
                    for k in ("keyframe_prompt", "prompt", "foley_sfx", "camera_angle", "shots"):
                        if dp_sc.get(k):
                            merged[k] = dp_sc[k]
                    if dp_sc.get("narration") and not merged.get("narration"):
                        merged["narration"] = dp_sc["narration"]
                    merged_ch_scenes.append(merged)
                ch_scenes = merged_ch_scenes
        except Exception as exc_dp:
            print(f"     Chapter {ch_num} DP polish skipped (keeping Pass 2 screenplay): {exc_dp}", flush=True)

        for sc_idx, sc in enumerate(ch_scenes):
            sh_list = sc.get("shots") if isinstance(sc.get("shots"), list) else []
            sc_est = sum(int(s.get("duration") or 6) for s in sh_list if isinstance(s, dict)) or int(sc.get("duration") or 8)
            if cum_sec + sc_est > max_dur and len(all_scenes) >= 6 and (not is_doc_only or sc_idx > 0):
                break
            sc["scene_number"] = len(all_scenes) + 1
            if is_doc_only:
                sc["chapter_number"] = int(ch_num)
                sc["chapter_title"] = ch_title
                sc["is_chapter_start"] = (sc_idx == 0)
            all_scenes.append(sc)
            cum_sec += sc_est
        if ch_scenes:
            last_sc = ch_scenes[-1]
            prev_summary = f"Scene '{last_sc.get('title', '')}' in {last_sc.get('environment_id', '')} | outfits: {last_sc.get('outfits', '')}"

    if not all_scenes:
        raise RuntimeError("3-Pass Studio Architect produced no scenes.")
    print(f"  -> Universal 3-Pass Storyboard assembled: {len(all_scenes)} scenes (~{round(cum_sec / 60, 1)} min)", flush=True)
    return {
        "title": outline.get("title") or args.theme[:60],
        "thumbnail_hook": outline.get("thumbnail_hook") or "",
        "youtube_packaging": outline.get("youtube_packaging") or {},
        "setting": outline.get("setting") or "",
        "travel_recommendation": outline.get("travel_recommendation") or "",
        "environments": outline_envs,
        "characters": outline_chars,
        "scenes": all_scenes,
    }


def validate_image_anatomy_gemini(
    gemini_key: str,
    image_path: Path,
    *,
    char_refs: list[Path] | None = None,
    env_ref: Path | None = None,
    scene_summary: str = "",
) -> tuple[bool, list[str]]:
    """Fast Gemini Vision QA gate that catches anatomy defects, spatial/physics errors,
    split-screen/grid bleed, severe character face drift, and wrong-location background leaks
    BEFORE feeding an image into LTX-2.5 motion generation.

    Returns `(passed, issues_list)`. Fails open (`True, []`) if the API is unreachable.
    """
    if not gemini_key or not image_path.exists() or image_path.stat().st_size < 500:
        return True, []
    try:
        def _img_part(p: Path) -> dict:
            m = "image/jpeg" if p.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
            return {"inlineData": {"mimeType": m, "data": base64.b64encode(p.read_bytes()).decode("ascii")}}

        parts: list[dict] = []
        ref_notes: list[str] = ["Image 1 is the GENERATED SCENE KEYFRAME to inspect."]
        idx_c = 2
        valid_chars = [p for p in (char_refs or [])[:3] if p and p.exists() and p.stat().st_size > 500]
        if valid_chars:
            ref_notes.append(
                f"Image(s) {idx_c}..{idx_c + len(valid_chars) - 1} are the MASTER CHARACTER TURNAROUND SHEETS for the on-screen character(s)."
            )
            idx_c += len(valid_chars)
        valid_env = env_ref if (env_ref and env_ref.exists() and env_ref.stat().st_size > 500) else None
        if valid_env:
            ref_notes.append(f"Image {idx_c} is the TARGET ENVIRONMENT SET PLATE for this scene's location.")

        continuity_rules = ""
        if valid_chars:
            continuity_rules += (
                "3) Character identity drift: compare Image 1 against the master character sheets — flag ONLY obvious face/identity swaps, "
                "completely different person/age/gender, or wrong number of characters.\n"
            )
        if valid_env:
            continuity_rules += (
                "4) Background & layout continuity: compare Image 1's location against the target environment plate — flag if Image 1 "
                "rendered as a split-screen/2x2 collage grid, or if a completely wrong location leaked in (e.g. an outdoor market inside a home kitchen).\n"
            )

        scene_ctx = f"Expected scene brief: {scene_summary[:350]}\n" if scene_summary else ""
        qa_prompt = (
            "You are a strict film-production AI image QA inspector.\n"
            + " ".join(ref_notes) + "\n"
            + scene_ctx
            + "Inspect Image 1 carefully for obvious AI defects:\n"
            "1) Anatomy defects: extra or duplicate arms, extra hands, phantom third arm/hand, fused/merged limbs, extra legs, duplicate heads, or severely distorted/melted faces.\n"
            "2) Physics & spatial logic defects: objects floating impossibly in mid-air (floating bags/cups/phones), split-screen/collage borders, or nonsensical room geometry (e.g. a TV mounted behind the headboard of a bed someone is sitting on to watch TV, or an impossibly narrow corridor bedroom).\n"
            + continuity_rules
            + "Ignore minor lighting, wardrobe folds, or stylistic differences. Do NOT be overly nitpicky on clean usable frames. "
            "Return ONLY valid JSON: {\"pass\": true, \"issues\": []} if clean, or "
            "{\"pass\": false, \"issues\": [\"concise actionable defect description\"]} if any clear defect above is visible."
        )
        parts.append({"text": qa_prompt})
        parts.append(_img_part(image_path))
        for cp in valid_chars:
            parts.append(_img_part(cp))
        if valid_env:
            parts.append(_img_part(valid_env))

        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent?key={gemini_key}"
        body = {
            "contents": [{"parts": parts}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
        }
        req = urllib.request.Request(
            url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST"
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        raw = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        if raw.startswith("```"):
            raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw).strip()
        parsed = json.loads(raw)
        passed = bool(parsed.get("pass", True))
        issues = [str(x).strip() for x in (parsed.get("issues") or []) if str(x).strip()]
        return passed, issues
    except Exception:
        return True, []


def _crop_env_angle_quadrant(sheet_path: Path, angle: str, cache_dir: Path) -> Path:
    """Crop the matching single camera angle (front/reverse/left/right) from a 2x2 360-degree environment sheet.

    Passing the clean single-angle crop to FLUX/Qwen/Gemini Edit gives full 360-degree room continuity
    with ZERO risk of 2x2 split-screen grid bleed in the generated scene keyframe!
    """
    ang = (angle or "front").strip().lower().split()[0]
    if ang not in {"front", "reverse", "left", "right"}:
        ang = "front"
    cache_dir.mkdir(parents=True, exist_ok=True)
    out_p = cache_dir / f"{sheet_path.stem}_{ang}.png"
    if out_p.exists() and out_p.stat().st_size > 0 and out_p.stat().st_mtime >= sheet_path.stat().st_mtime:
        return out_p
    try:
        from PIL import Image

        with Image.open(sheet_path) as im:
            w, h = im.size
            if w < 512 or h < 300:
                return sheet_path
            hw, hh = w // 2, h // 2
            # Slight 2% inset cleanly strips any thin divider seam between 2x2 panels
            mx, my = max(4, int(hw * 0.02)), max(4, int(hh * 0.02))
            boxes = {
                "front": (mx, my, hw - mx, hh - my),
                "reverse": (hw + mx, my, w - mx, hh - my),
                "left": (mx, hh + my, hw - mx, h - my),
                "right": (hw + mx, hh + my, w - mx, h - my),
            }
            crop = im.crop(boxes[ang]).convert("RGB")
            crop.save(out_p, format="PNG")
            return out_p
    except Exception:
        return sheet_path


def generate_scene_keyframe(
    gemini_key: str,
    openai_key: str,
    ref_images: list[Path],
    scene_prompt: str,
    dest_path: Path,
    *,
    outfits: str = "",
    prev_keyframe: Path | None = None,
    video_format: str = "long",
    image_backend: str = "auto",
    vast_api_url: str | None = None,
    vast_api_key: str = "",
    seed: int = 42,
    setting: str = "",
    ref_labels: list[str] | None = None,
    style: str = "realistic",
    anchor_prev_for_flux: bool = False,
    env_image: Path | None = None,
) -> Path | None:
    """Generate a character-consistent scene keyframe using selected cloud or local Vast.ai GPU backend."""
    width, height = (1088, 1920) if video_format == "short" else (1920, 1088)
    aspect_desc = "9:16 vertical portrait" if video_format == "short" else "16:9 widescreen"
    # For FLUX.2-klein, pass character sheets (+ optional empty env set plate) for fresh scenes,
    # and include prev_keyframe when generating a matching end_keyframe or non-flux editors.
    use_prev = prev_keyframe and prev_keyframe.exists() and (image_backend != "flux" or anchor_prev_for_flux)
    use_env = bool(env_image and env_image.exists() and not anchor_prev_for_flux)
    local_refs = list(ref_images) + ([env_image] if use_env else []) + ([prev_keyframe] if use_prev else [])
    if ref_labels:
        mapping_str = " ".join(
            f"Reference Image {i + 1} is {lbl}." for i, lbl in enumerate(ref_labels[: len(ref_images)])
        )
        side_lock = (
            " The person on the LEFT side of the frame MUST be Reference Image 1, and the person on the RIGHT side "
            "of the frame MUST be Reference Image 2 — NEVER clone the same person/gender onto both bodies."
            if len(ref_labels) == 2
            else ""
        )
        mapping_line = (
            f"{mapping_str}{side_lock} Strictly keep each character's exact face, gender, build, and height locked to "
            "their own reference image — NEVER swap heads, faces, genders, or outfits between characters. "
        )
    else:
        mapping_line = "Keep each character's exact face, gender, build, and proportions locked to their reference image. "
    if use_env:
        env_idx = len(ref_images) + 1
        if image_backend in ("flux", "qwen"):
            setting_line = (
                f"Reference Image {env_idx} is the EXACT empty background/camera-angle set plate for this scene's location ({setting or 'story set'}): "
                "place the characters naturally INSIDE this exact room/location, strictly preserving its walls, windows, "
                "furniture layout, floor, decor, and lighting as ONE single unified full-frame photograph "
                "(COMPLETELY IGNORE the plain gray studio wall in the character sheets!). "
            )
        else:
            setting_line = (
                f"Reference Image {env_idx} is the 360-degree 4-angle (2x2) architectural environment turnaround sheet of this EXACT location ({setting or 'story set'}) "
                "showing all four views (front 0°, opposite reverse 180°, left 90°, right 270°). "
                "Choose the exact matching wall/perspective for this shot's camera direction and render ONE single unified full-frame photograph "
                "(NEVER output a 2x2 grid or split-screen!), strictly preserving the room's walls, windows, furniture layout, floor, decor, and lighting "
                "(COMPLETELY IGNORE the plain gray studio wall in the character sheets!). "
            )
    else:
        setting_line = f"Environment (IGNORE the plain gray studio wall in the reference sheets): {setting}. " if setting else ""
    mood_check = f"{setting} {scene_prompt}".lower()
    is_dark_or_warm = (
        (style or "").lower().strip() in {"mythological_realism", "cyberpunk_scifi", "noir", "psytrance_concert"}
        or any(
            k in mood_check
            for k in ("night", "midnight", "candle", "neon", "moonlight", "dimly lit", "evening lamp", "fire", "torch", "divine")
        )
    )
    lighting_cue = (
        "lighting and color temperature strictly matching the scene's mood and setting"
        if is_dark_or_warm
        else "clean, bright, crisp natural white daylight (accurate neutral 5500K white balance, NO yellow, amber, sepia, or golden glow tint)"
    )
    eyeline_line = (
        "Follow the EXACT natural posture, seating/standing blocking, and camera composition described in the scene "
        "(e.g., seated together on a sofa, mid-action at a table/kitchen/wardrobe, outdoor park/balcony, or close-up glance), "
        "with crisp, natural facial expressions and sharp focus (f/5.6 deep focus — NEVER blur or soft-focus either person's face). "
        if len(ref_images) >= 2
        else "SOLO CHARACTER SHOT: Depict ONLY ONE SINGLE PERSON in the entire frame — DO NOT draw multiple views, twins, or duplicate copies of this character from the multi-view turnaround sheet! "
    )
    # Align outfit description order to match Reference Image 1 (LEFT) -> Reference Image 2 (RIGHT) so FLUX never swaps outfits!
    ordered_outfits = outfits
    if outfits and ref_labels and len(ref_labels) >= 2:
        parts = [p.strip() for p in re.split(r"(?<=[.;])\s+", outfits) if p.strip()]
        if len(parts) >= 2:
            matched_parts: list[str] = []
            used_idx: set[int] = set()
            for idx_lbl, lbl in enumerate(ref_labels[: len(ref_images)], start=1):
                first_name = lbl.split("(")[0].strip().lower()
                side_tag = "LEFT person" if idx_lbl == 1 else ("RIGHT person" if idx_lbl == 2 else f"Person {idx_lbl}")
                for pi, ptxt in enumerate(parts):
                    if pi not in used_idx and first_name and first_name in ptxt.lower():
                        matched_parts.append(f"{side_tag} (Reference Image {idx_lbl}): {ptxt}")
                        used_idx.add(pi)
                        break
            if matched_parts:
                leftover = [parts[pi] for pi in range(len(parts)) if pi not in used_idx]
                ordered_outfits = " ".join(matched_parts + leftover)

    _, frame_style_desc = _style_visual_directives(style)
    local_prompt = (
        f"{mapping_line}"
        f"Ignore the plain gray studio t-shirt/pants in the reference sheets; dress each character strictly in their own "
        f"vibrant, colorful, stylish, elegant outfit with tasteful accessories (zero bland loungewear unless requested; "
        f"NO color/pattern bleed between people): {ordered_outfits or 'vibrant colorful stylish outfits with tasteful accessories'}. "
        f"{setting_line}"
        f"{eyeline_line}"
        f"Generate a single {aspect_desc} {frame_style_desc} of attractive, charismatic, well-groomed, stylish characters "
        f"with {lighting_cue}, anatomically natural hands and arms cleanly separated from clothing with simple physically "
        f"grounded props (NO floating cups or broken mid-air pours):\n{scene_prompt}"
    )

    if image_backend in LOCAL_GPU_IMAGE_BACKENDS:
        # Route zimage directly to fast, ultra-low-cost Fal.ai Z-Image Turbo (~$0.005/img, ~1.5s) so video-only Vast.ai workers stay warm!
        if image_backend == "zimage":
            _cfg_fal = load_config()
            _fal_k = str(_cfg_fal.get("fal", {}).get("api_key", "") or os.environ.get("FAL_KEY", "")).strip()
            _fal_zm = str(_cfg_fal.get("fal", {}).get("zimage_model", "fal-ai/z-image/turbo") or "fal-ai/z-image/turbo").strip()
            if _fal_k:
                print(f"  Creating scene keyframe on fal.ai ({_fal_zm}, {width}x{height}) -> {dest_path.name}", flush=True)
                _fal_clean_p = f"Single {aspect_desc} {frame_style_desc}: {scene_prompt}. {setting_line} {lighting_cue}. NO multi-view turnaround sheet, NO gray studio wall, NO collage."
                _fres = generate_image_fal_zimage(_fal_k, _fal_clean_p, dest_path, width=width, height=height, model=_fal_zm)
                if _fres and _fres.exists():
                    return _fres
        if vast_api_url:
            print(f"  Creating scene keyframe on Vast.ai GPU ({image_backend}, {width}x{height}) -> {dest_path.name}")
            _vres = generate_image_vast_api(
                vast_api_url, image_backend, local_prompt, dest_path, ref_images=local_refs, width=width, height=height, seed=seed, api_key=vast_api_key
            )
            if _vres and _vres.exists():
                return _vres
        # Graceful fallback to Gemini if local image worker is video-only (HTTP 409)
        if gemini_key:
            print(f"  Fallback: creating scene keyframe with Gemini Nano Banana -> {dest_path.name}", flush=True)
            _gres = edit_scene_keyframe_gemini(
                gemini_key, ref_images, scene_prompt, dest_path, outfits=outfits, prev_keyframe=prev_keyframe, video_format=video_format
            )
            if _gres and _gres.exists():
                return _gres
        return None

    if image_backend in {"auto", "gemini"} and gemini_key:
        extra = " + prev scene outfit ref" if prev_keyframe else ""
        print(f"  Creating scene keyframe with Gemini Nano Banana ({len(ref_images)} actor sheet(s){extra}) -> {dest_path.name}")
        res = edit_scene_keyframe_gemini(
            gemini_key, ref_images, scene_prompt, dest_path, outfits=outfits, prev_keyframe=prev_keyframe, video_format=video_format
        )
        if res:
            return res
    if image_backend in {"auto", "openai"} and openai_key and ref_images:
        extra = " + prev scene outfit ref" if prev_keyframe else ""
        print(f"  Creating scene keyframe with OpenAI image edit ({len(ref_images)} actor sheet(s){extra}) -> {dest_path.name}")
        res = edit_scene_keyframe_openai(
            openai_key, ref_images, scene_prompt, dest_path, outfits=outfits, prev_keyframe=prev_keyframe, video_format=video_format
        )
        if res:
            return res
    if image_backend == "auto" and vast_api_url:
        for local_model in ("flux", "qwen"):
            print(f"  Fallback: creating scene keyframe on Vast.ai GPU ({local_model}, {width}x{height}) -> {dest_path.name}")
            res = generate_image_vast_api(
                vast_api_url, local_model, local_prompt, dest_path, ref_images=local_refs, width=width, height=height, seed=seed, api_key=vast_api_key
            )
            if res:
                return res
    return None


def get_llm_keys(config_path: str) -> tuple[str, str]:
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    try:
        cfg = load_config(config_path)
        llm_cfg = cfg.get("llm", {})
        gemini_key = gemini_key or str(llm_cfg.get("gemini_api_key") or "").strip()
        openai_key = openai_key or str(llm_cfg.get("openai_api_key") or "").strip()
    except Exception:
        pass
    return gemini_key, openai_key


def generate_storyboard_local_router(args: argparse.Namespace) -> dict | None:
    """Call POST {vast_api_url}/director/storyboard on the Vast.ai GPU (Ollama Multi-LLM Router)."""
    base_url = _resolve_vast_api_url(args)
    if not base_url:
        return None
    payload = {
        "theme": args.theme,
        "video_type": args.video_type,
        "style": args.style,
        "language": args.language,
        "video_format": args.video_format,
        "num_scenes": args.scenes,
        "duration": args.duration,
        "total_duration": args.total_duration,
        "model": args.llm_model,
        "native_script": bool(args.native_script),
        "end_frames": bool(args.end_frames),
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if args.api_key:
        headers["Authorization"] = f"Bearer {args.api_key}"
    req = urllib.request.Request(
        f"{base_url}/director/storyboard",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=600) as resp:
        bundle = json.loads(resp.read().decode("utf-8"))
    sb = bundle.get("storyboard") or bundle
    sb["_director_bundle"] = bundle
    plan = bundle.get("routing_plan") or {}
    if plan:
        print(
            f"  Router plan: dialogue={plan.get('dialogue_model')} | "
            f"cinematography={plan.get('cinematography_model')} | "
            f"assembler={plan.get('assembler_model')}"
        )
    return sb


def build_storyboard(args: argparse.Namespace, song_context: dict | None = None) -> dict:
    if args.storyboard_file:
        return _parse_json_lenient(Path(args.storyboard_file).read_text(encoding="utf-8"))

    if getattr(args, "raw", False):
        raw_p = (args.theme or "").strip()
        if not raw_p:
            raise RuntimeError("--raw requires --theme \"<your prompt>\"")
        raw_dur = max(1, min(12, int(args.duration or args.total_duration or 8)))
        print("Raw mode (--raw): skipping LLM storyboard — sending exact prompt verbatim to image model & LTX-2.5.", flush=True)
        return {
            "title": raw_p[:60],
            "setting": "",
            "characters": [],
            "scenes": [
                {
                    "scene_number": 1,
                    "title": raw_p[:40],
                    "duration": raw_dur,
                    "style": "none",
                    "same_outfit_as_previous": False,
                    "continue_from_previous_frame": False,
                    "outfits": "",
                    "keyframe_prompt": raw_p,
                    "foley_sfx": "",
                    "prompt": raw_p,
                }
            ],
        }

    gemini_key, openai_key = get_llm_keys(args.config)
    llm_backend = "local" if args.llm_model else args.llm_backend

    if llm_backend == "local":
        print(f"Generating '{args.video_type}' storyboard using Vast.ai local Ollama Multi-LLM Router...")
        sb = generate_storyboard_local_router(args)
        if sb:
            return sb
        raise RuntimeError("Local Ollama Multi-LLM Router failed or Vast.ai API URL could not be reached.")

    last_llm_err = ""
    if llm_backend in {"auto", "gemini"} and gemini_key:
        if getattr(args, "deep_auto", False) or ((args.total_duration or 0) > 120 and not args.audio):
            print(f"Generating long-form '{args.video_type}' storyboard using Universal 3-Pass Studio Architect...")
            try:
                return generate_deep_auto_storyboard_gemini(gemini_key, args)
            except Exception as exc:
                last_llm_err = str(exc)
                print(f"Warning: Universal 3-pass failed ({exc}); falling back to standard Gemini...", file=sys.stderr)
        _cscript = ""
        _csf = str(getattr(args, "custom_script_file", "") or "").strip()
        if _csf and Path(_csf).expanduser().is_file():
            try:
                _cscript = Path(_csf).expanduser().read_text(encoding="utf-8").strip()
            except Exception:
                _cscript = ""
        _cpolish = bool(getattr(args, "polish_script", False))
        print(f"Generating '{args.video_type}' storyboard using Gemini API...")
        try:
            return generate_storyboard_gemini(
                gemini_key, args.theme, args.scenes, args.duration, args.style, args.language, args.total_duration, args.video_type, args.video_format, native_script=bool(args.native_script), end_frames=bool(args.end_frames), song_context=song_context, doc_mode=args.doc_mode, narrator=args.narrator, itinerary_days=args.days, itinerary_type=args.itinerary_type, static_camera=bool(getattr(args, "static_camera", False)), custom_script=_cscript, polish_script=_cpolish
            )
        except Exception as exc:
            last_llm_err = str(exc)
            print(f"Warning: Gemini API failed ({exc}); trying next backend...", file=sys.stderr)

    if llm_backend in {"auto", "openai"} and openai_key:
        _cscript = ""
        _csf = str(getattr(args, "custom_script_file", "") or "").strip()
        if _csf and Path(_csf).expanduser().is_file():
            try:
                _cscript = Path(_csf).expanduser().read_text(encoding="utf-8").strip()
            except Exception:
                _cscript = ""
        _cpolish = bool(getattr(args, "polish_script", False))
        print(f"Generating '{args.video_type}' storyboard using OpenAI API...")
        try:
            return generate_storyboard_openai(
                openai_key, args.theme, args.scenes, args.duration, args.style, args.language, args.total_duration, args.video_type, args.video_format, native_script=bool(args.native_script), end_frames=bool(args.end_frames), song_context=song_context, doc_mode=args.doc_mode, narrator=args.narrator, static_camera=bool(getattr(args, "static_camera", False)), custom_script=_cscript, polish_script=_cpolish
            )
        except Exception as exc:
            last_llm_err = str(exc)
            print(f"Warning: OpenAI API failed ({exc}); trying next backend...", file=sys.stderr)

    if llm_backend == "auto":
        try:
            print(f"Trying Vast.ai local Ollama Multi-LLM Router for '{args.video_type}' storyboard...")
            sb = generate_storyboard_local_router(args)
            if sb:
                return sb
        except Exception as exc:
            if not last_llm_err:
                last_llm_err = str(exc)
            print(f"Warning: Local Ollama router unavailable ({exc}).", file=sys.stderr)

    err_detail = last_llm_err or "No LLM backend succeeded"
    hint = (
        " Check Gemini API credits/billing at https://aistudio.google.com/apikey"
        if any(k in err_detail for k in ("402", "403", "401", "429", "Payment Required", "Quota"))
        else ""
    )
    raise RuntimeError(
        f"Pre-Production aborted — LLM storyboard generation failed ({err_detail}).{hint} "
        "Refusing to waste GPU/Suno credits on generic placeholder scenes."
    )


def _match_color_balance(target_path: Path, anchor_path: Path, strength: float = 0.85) -> bool:
    """Match target image's per-channel RGB mean/std to anchor image so chained scenes never drift yellow/goldish."""
    if not target_path.exists() or not anchor_path.exists() or target_path.resolve() == anchor_path.resolve():
        return False
    try:
        import numpy as np  # type: ignore
        from PIL import Image  # type: ignore

        tgt_im = Image.open(target_path).convert("RGB")
        ref_im = Image.open(anchor_path).convert("RGB")
        tgt = np.asarray(tgt_im, dtype=np.float32)
        ref = np.asarray(ref_im, dtype=np.float32)

        t_mean = tgt.mean(axis=(0, 1), keepdims=True)
        t_std = np.maximum(tgt.std(axis=(0, 1), keepdims=True), 1.0)
        r_mean = ref.mean(axis=(0, 1), keepdims=True)
        r_std = np.maximum(ref.std(axis=(0, 1), keepdims=True), 1.0)

        # Clamp std ratio so contrast never blows out if framing shifts slightly
        scale = np.clip(r_std / t_std, 0.75, 1.33)
        matched = (tgt - t_mean) * scale + r_mean
        blended = np.clip(tgt * (1.0 - strength) + matched * strength, 0.0, 255.0).astype(np.uint8)
        Image.fromarray(blended, mode="RGB").save(target_path, format="PNG")
        return True
    except Exception:
        return False


def _find_ffmpeg() -> str | None:
    """Return local ffmpeg executable path (PATH or bundled imageio-ffmpeg) so frame extraction/trim/stitch need zero SSH."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # type: ignore

        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and Path(p).exists():
            return p
    except Exception:
        pass
    return None


def extract_last_frame(
    mp4_path: Path,
    dest_png: Path,
    ssh_alias: str | None = None,
    upscale: bool = True,
) -> Path | None:
    """Extract a crisp frame ~4-5 frames (0.20s) before EOF of an MP4 clip (avoids LTX-2.5's soft final-frame VAE tail).

    When `upscale=True` (default), gently denoises H.264 compression artifacts, 2x Lanczos-upscales
    sub-1600px (720p) frames, and applies AMD FidelityFX Contrast Adaptive Sharpening (`cas=0.55`)
    so multi-scene chaining stays crisp without any AI drift or duplicate-limb artifacts.
    """
    if not mp4_path.exists() or mp4_path.stat().st_size == 0:
        return None
    vf_chain = (
        "hqdn3d=0.8:0.8:2:2,"
        "scale=if(lt(max(iw\\,ih)\\,1600)\\,iw*2\\,iw):if(lt(max(iw\\,ih)\\,1600)\\,ih*2\\,ih):flags=lanczos,"
        "cas=0.55"
    )
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        try:
            cmd = [ffmpeg, "-y", "-sseof", "-0.20", "-i", str(mp4_path)]
            if upscale:
                cmd += ["-vf", vf_chain]
            cmd += ["-frames:v", "1", str(dest_png)]
            subprocess.run(cmd, check=True, capture_output=True)
            return dest_png if dest_png.exists() and dest_png.stat().st_size > 0 else None
        except subprocess.CalledProcessError:
            # Fallback without filter if a custom ffmpeg build lacks `cas`/`hqdn3d`
            try:
                subprocess.run(
                    [ffmpeg, "-y", "-sseof", "-0.20", "-i", str(mp4_path), "-frames:v", "1", str(dest_png)],
                    check=True,
                    capture_output=True,
                )
                return dest_png if dest_png.exists() and dest_png.stat().st_size > 0 else None
            except subprocess.CalledProcessError:
                pass
    if not ssh_alias:
        return None
    ssh_opts = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3"]
    for attempt in range(2):
        remote_tmp = f"/tmp/vast_lastframe_{int(time.time())}_{attempt}"
        try:
            subprocess.run(["ssh", *ssh_opts, "-T", ssh_alias, f"mkdir -p {remote_tmp}"], check=True, capture_output=True, timeout=45)
            subprocess.run(["scp", *ssh_opts, str(mp4_path), f"{ssh_alias}:{remote_tmp}/in.mp4"], check=True, capture_output=True, timeout=90)
            remote_vf = f"-vf '{vf_chain}'" if upscale else ""
            subprocess.run(
                [
                    "ssh",
                    *ssh_opts,
                    "-T",
                    ssh_alias,
                    f"ffmpeg -y -loglevel error -sseof -0.20 -i {remote_tmp}/in.mp4 {remote_vf} -frames:v 1 {remote_tmp}/last.png",
                ],
                check=True,
                capture_output=True,
                timeout=60,
            )
            subprocess.run(["scp", *ssh_opts, f"{ssh_alias}:{remote_tmp}/last.png", str(dest_png)], check=True, capture_output=True, timeout=60)
            subprocess.run(["ssh", *ssh_opts, "-T", ssh_alias, f"rm -rf {remote_tmp}"], check=False, capture_output=True, timeout=30)
            if dest_png.exists() and dest_png.stat().st_size > 0:
                return dest_png
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            continue
    return None


def trim_trailing_silence(
    mp4_path: Path,
    *,
    tail_sec: float = 0.35,
    lead_sec: float = 0.15,
    trim_leading: bool = True,
    ssh_alias: str | None = None,
) -> bool:
    """Frame-accurately trim excess leading and trailing silence for snappy Shorts pacing."""
    if not mp4_path.exists() or mp4_path.stat().st_size == 0:
        return False
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        try:
            probe = subprocess.run(
                [ffmpeg, "-i", str(mp4_path), "-af", "silencedetect=n=-28dB:d=0.35", "-f", "null", "-"],
                capture_output=True,
                text=True,
                check=False,
            )
            log = probe.stderr or ""
            dur_m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", log)
            if not dur_m:
                return False
            total_dur = int(dur_m.group(1)) * 3600 + int(dur_m.group(2)) * 60 + float(dur_m.group(3))
            starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", log)]
            ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", log)]
            if not starts:
                return False

            # Leading silence trim (keep a short `lead_sec` breath before the first spoken word)
            start_at = 0.0
            if trim_leading and len(ends) >= 1 and starts[0] <= 0.12 and ends[0] >= (lead_sec + 0.25):
                candidate_start = round(max(0.0, ends[0] - lead_sec), 2)
                if candidate_start <= total_dur - 1.5:
                    start_at = candidate_start

            # Trailing silence trim (merge consecutive near-contiguous silent blocks at EOF)
            cut_at = total_dur
            has_eof_silence = (len(ends) < len(starts)) or ((total_dur - ends[-1]) <= 0.35)
            if has_eof_silence:
                idx = len(starts) - 1
                trailing_start = starts[idx]
                while idx > 0 and idx - 1 < len(ends) and (trailing_start - ends[idx - 1]) <= 0.15:
                    idx -= 1
                    trailing_start = starts[idx]
                candidate_cut = round(trailing_start + tail_sec, 2)
                if trailing_start >= (start_at + 1.2) and (total_dur - candidate_cut) >= 0.20:
                    cut_at = candidate_cut

            new_dur = round(cut_at - start_at, 2)
            if (start_at > 0.0 or cut_at < total_dur) and new_dur >= 1.2:
                tmp_out = mp4_path.with_suffix(".tight.mp4")
                cmd_trim = [ffmpeg, "-y", "-loglevel", "error", "-i", str(mp4_path)]
                if start_at > 0.0:
                    cmd_trim += ["-ss", str(start_at)]
                cmd_trim += [
                    "-t", str(new_dur),
                    "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
                    str(tmp_out),
                ]
                subprocess.run(cmd_trim, check=True, capture_output=True)
                if tmp_out.exists() and tmp_out.stat().st_size > 0:
                    tmp_out.replace(mp4_path)
                    print(f"  -> Tight cut: trimmed {mp4_path.name} ({total_dur:.1f}s -> {new_dur:.1f}s, start={start_at:.2f}s)")
                    return True
        except Exception:
            return False
        return False

    if not ssh_alias:
        return False
    ssh_opts = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3"]
    remote_dir = f"/tmp/vast_tight_{int(time.time())}"
    try:
        subprocess.run(["ssh", *ssh_opts, "-T", ssh_alias, f"mkdir -p {remote_dir}"], check=True, capture_output=True, timeout=30)
        subprocess.run(["scp", *ssh_opts, str(mp4_path), f"{ssh_alias}:{remote_dir}/in.mp4"], check=True, capture_output=True, timeout=90)
        py_trim = (
            "import re, subprocess, sys\n"
            f"tail = {tail_sec}\n"
            "p = subprocess.run(['ffmpeg','-i',sys.argv[1],'-af','silencedetect=n=-28dB:d=0.35','-f','null','-'], capture_output=True, text=True)\n"
            "log = p.stderr or ''\n"
            "dm = re.search(r'Duration:\\s*(\\d+):(\\d+):(\\d+(?:\\.\\d+)?)', log)\n"
            "if not dm: sys.exit(0)\n"
            "tot = int(dm.group(1))*3600 + int(dm.group(2))*60 + float(dm.group(3))\n"
            "starts = [float(x) for x in re.findall(r'silence_start:\\s*([0-9.]+)', log)]\n"
            "ends = [float(x) for x in re.findall(r'silence_end:\\s*([0-9.]+)', log)]\n"
            "if not starts or (len(ends) >= len(starts) and (tot - ends[-1]) > 0.35): sys.exit(0)\n"
            "cut = round(starts[-1] + tail, 2)\n"
            "if starts[-1] >= 1.5 and (tot - cut) >= 0.30:\n"
            "  subprocess.run(['ffmpeg','-y','-loglevel','error','-i',sys.argv[1],'-t',str(cut),'-c:v','libx264','-preset','fast','-crf','18','-c:a','aac','-b:a','192k',sys.argv[2]], check=True)\n"
            "  print(f'TRIMMED:{tot:.1f}:{cut:.1f}')\n"
        )
        res = subprocess.run(
            ["ssh", *ssh_opts, "-T", ssh_alias, f"python3 -c {json.dumps(py_trim)} {remote_dir}/in.mp4 {remote_dir}/out.mp4"],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        m_trim = re.search(r"TRIMMED:([0-9.]+):([0-9.]+)", res.stdout or "")
        if m_trim:
            subprocess.run(["scp", *ssh_opts, f"{ssh_alias}:{remote_dir}/out.mp4", str(mp4_path)], check=True, capture_output=True, timeout=90)
            print(f"  -> Tight cut: trimmed {mp4_path.name} ({m_trim.group(1)}s -> {m_trim.group(2)}s)")
            subprocess.run(["ssh", *ssh_opts, "-T", ssh_alias, f"rm -rf {remote_dir}"], check=False, capture_output=True, timeout=30)
            return True
        subprocess.run(["ssh", *ssh_opts, "-T", ssh_alias, f"rm -rf {remote_dir}"], check=False, capture_output=True, timeout=30)
    except Exception:
        return False
    return False


def mix_bgm_audio(
    video_path: Path,
    bgm_path: Path,
    output_path: Path,
    *,
    volume: float = 0.10,
    ssh_alias: str | None = None,
) -> bool:
    """Mix one continuous instrumental BGM track softly underneath narration/dialogue with automatic
    sidechain ducking (dips ~6-8 dB smoothly while narrator speaks, lifts gently during pauses)."""
    if not video_path.exists() or not bgm_path.exists():
        return False
    # Clamp volume gently so BGM stays warm & cinematic without ever fatiguing the ears
    eff_vol = min(float(volume), 0.10) if volume > 0 else 0.10
    # Pad [0:a] with highpass rumble cleanup + apad so BGM + -shortest NEVER truncate video,
    # and master final mix to broadcast -14 LUFS loudness!
    filter_complex = (
        f"[0:a]highpass=f=65,apad,asplit=2[voice][sc];"
        f"[1:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,volume={eff_vol:.3f}[bgm_raw];"
        f"[bgm_raw][sc]sidechaincompress=threshold=0.025:ratio=6:attack=40:release=450:makeup=1[bgm_duck];"
        f"[voice][bgm_duck]amix=inputs=2:duration=shortest:dropout_transition=2:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
    )
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        try:
            # Probe exact video duration so output matches video 100% (never truncated by shorter audio/BGM)
            vid_dur = 0.0
            try:
                pr = subprocess.run([ffmpeg, "-i", str(video_path)], capture_output=True, text=True, check=False)
                md = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", pr.stderr or "")
                if md:
                    vid_dur = int(md.group(1)) * 3600 + int(md.group(2)) * 60 + float(md.group(3))
            except Exception:
                vid_dur = 0.0
            cmd = [
                ffmpeg, "-y",
                "-i", str(video_path),
                "-stream_loop", "-1", "-i", str(bgm_path),
                "-filter_complex", filter_complex,
                "-map", "0:v:0", "-map", "[aout]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            ]
            if vid_dur > 0.5:
                cmd.extend(["-t", f"{vid_dur:.3f}"])
            else:
                cmd.append("-shortest")
            cmd.extend(["-movflags", "+faststart", str(output_path)])
            subprocess.run(cmd, check=True, capture_output=True)
            return output_path.exists()
        except subprocess.CalledProcessError:
            return False
    if not ssh_alias:
        return False
    remote_dir = f"/tmp/vast_bgm_{int(time.time())}"
    try:
        print(f"Mixing continuous BGM ({bgm_path.name} @ vol={volume}) on '{ssh_alias}'...")
        subprocess.run(["ssh", ssh_alias, f"mkdir -p {remote_dir}"], check=True, capture_output=True)
        subprocess.run(["scp", str(video_path), f"{ssh_alias}:{remote_dir}/in.mp4"], check=True, capture_output=True)
        subprocess.run(["scp", str(bgm_path), f"{ssh_alias}:{remote_dir}/bgm{bgm_path.suffix}"], check=True, capture_output=True)
        cmd = (
            f"ffmpeg -y -loglevel error -i {remote_dir}/in.mp4 -stream_loop -1 -i {remote_dir}/bgm{bgm_path.suffix} "
            f"-filter_complex \"{filter_complex}\" -map 0:v:0 -map '[aout]' "
            f"-c:v copy -c:a aac -b:a 192k -shortest {remote_dir}/out.mp4"
        )
        subprocess.run(["ssh", ssh_alias, cmd], check=True, capture_output=True)
        subprocess.run(["scp", f"{ssh_alias}:{remote_dir}/out.mp4", str(output_path)], check=True, capture_output=True)
        subprocess.run(["ssh", ssh_alias, f"rm -rf {remote_dir}"], check=False, capture_output=True)
        return output_path.exists()
    except subprocess.CalledProcessError:
        return False


def upscale_final_video(
    video_path: Path,
    output_path: Path,
    target: str,
    video_format: str,
    ssh_alias: str | None = None,
) -> bool:
    """Fast studio Lanczos + subtle unsharp upscale of the final stitched cut to 1080p or 4K."""
    if not video_path.exists() or target == "none":
        return False
    if target == "4k":
        w, h = (2160, 3840) if video_format == "short" else (3840, 2160)
    else:
        w, h = (1080, 1920) if video_format == "short" else (1920, 1080)
    vf = f"scale={w}:{h}:flags=lanczos,unsharp=5:5:0.45:5:5:0.0"
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        try:
            subprocess.run(
                [
                    ffmpeg, "-y", "-i", str(video_path),
                    "-vf", vf,
                    "-c:v", "libx264", "-crf", "17", "-preset", "fast",
                    "-c:a", "copy",
                    str(output_path),
                ],
                check=True,
                capture_output=True,
            )
            return output_path.exists()
        except subprocess.CalledProcessError:
            return False
    if not ssh_alias:
        return False
    remote_dir = f"/tmp/vast_up_{int(time.time())}"
    try:
        print(f"Upscaling final cut to {target} ({w}x{h}) on '{ssh_alias}'...")
        subprocess.run(["ssh", ssh_alias, f"mkdir -p {remote_dir}"], check=True, capture_output=True)
        subprocess.run(["scp", str(video_path), f"{ssh_alias}:{remote_dir}/in.mp4"], check=True, capture_output=True)
        cmd = (
            f"ffmpeg -y -loglevel error -i {remote_dir}/in.mp4 "
            f"-vf \"{vf}\" -c:v libx264 -crf 17 -preset fast -c:a copy {remote_dir}/out.mp4"
        )
        subprocess.run(["ssh", ssh_alias, cmd], check=True, capture_output=True)
        subprocess.run(["scp", f"{ssh_alias}:{remote_dir}/out.mp4", str(output_path)], check=True, capture_output=True)
        subprocess.run(["ssh", ssh_alias, f"rm -rf {remote_dir}"], check=False, capture_output=True)
        return output_path.exists()
    except subprocess.CalledProcessError:
        return False


def _render_zero_gpu_static_or_lyric_video(
    story_dir: Path,
    storyboard: dict,
    audio_path: Path,
    artwork_paths: list[Path],
    output_mp4: Path,
    *,
    mode: str = "static_vfx",
    video_format: str = "long",
    language: str = "English",
    resolution: str = "1080p",
    target_duration: float | None = None,
) -> bool:
    """$0 GPU CPU-FFmpeg renderer for Spiritual/Devotional/Music/Relaxation modes:
    - `static_vfx`: sacred artwork(s) + slow Ken Burns zoom + warm golden glow vignette over full audio
    - `static_slideshow`: multi-image scenic crossfade slideshow with smooth Ken Burns
    - `static_vfx_lyrics`: same artwork + VFX + native-language synced lyrics/scripture cards (HarfBuzz/Noto)
    - `audio_lyrics`: minimalist dark-sacred gradient + centered native-language lyrics + studio MP3 copy
    """
    from PIL import Image, ImageDraw, ImageFont

    is_720 = str(resolution or "1080p").strip().lower() == "720p"
    if video_format == "short":
        W, H = (720, 1280) if is_720 else (1080, 1920)
    else:
        W, H = (1280, 720) if is_720 else (1920, 1080)
    try:
        dur = float(subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(audio_path)],
            text=True,
        ).strip())
    except Exception:
        dur = float(target_duration or 30.0)
    if target_duration and float(target_duration) > 0:
        dur = min(dur, float(target_duration))
    dur = max(5.0, min(600.0, dur))

    # Always save a clean studio MP3 copy alongside the video for audio-only listeners
    final_mp3 = story_dir / "final_audio.mp3"
    try:
        shutil.copy2(audio_path, final_mp3)
    except Exception:
        pass

    # Build base visual image (either sacred artwork or minimalist dark-gold gradient for audio_lyrics)
    base_img_path = story_dir / "_zero_gpu_base.png"
    valid_art = [p for p in artwork_paths if p and p.exists() and p.stat().st_size > 1000]
    if mode == "audio_lyrics" or not valid_art:
        bg = Image.new("RGB", (W, H), (14, 16, 26))
        dr = ImageDraw.Draw(bg)
        for y in range(H):
            t = y / max(1, H - 1)
            r = int(14 + 26 * (1 - abs(t - 0.45)))
            g = int(16 + 18 * (1 - abs(t - 0.45)))
            b = int(28 + 14 * (1 - t))
            dr.line([(0, y), (W, y)], fill=(r, g, b))
        bg.save(base_img_path)
    else:
        im = Image.open(valid_art[0]).convert("RGB")
        # Cover-crop to exact WxH
        src_ratio = im.width / max(1, im.height)
        dst_ratio = W / H
        if src_ratio > dst_ratio:
            nh = H
            nw = int(H * src_ratio)
        else:
            nw = W
            nh = int(W / src_ratio)
        im = im.resize((nw, nh), Image.Resampling.LANCZOS)
        left = (nw - W) // 2
        top = (nh - H) // 2
        im = im.crop((left, top, left + W, top + H))
        im.save(base_img_path)

    # Collect lyric / scripture lines from storyboard if lyrics mode is active
    lyric_lines: list[str] = []
    if mode in ("static_vfx_lyrics", "audio_lyrics"):
        raw_lyrics = str((storyboard.get("suno_song") or {}).get("lyrics") or storyboard.get("lyrics") or "").strip()
        if raw_lyrics:
            for ln in raw_lyrics.splitlines():
                cl = re.sub(r"^\[[^\]]+\]\s*", "", ln).strip()
                if cl and len(cl) >= 4:
                    lyric_lines.append(cl)
        if not lyric_lines:
            for sc in storyboard.get("scenes") or []:
                for fld in ("narration", "dialogue", "lyric_line", "title"):
                    val = sc.get(fld)
                    if isinstance(val, str) and val.strip():
                        lyric_lines.append(val.strip())
                        break
                    elif isinstance(val, list):
                        for item in val:
                            if isinstance(item, dict) and item.get("line"):
                                lyric_lines.append(str(item["line"]).strip())
        if not lyric_lines:
            lyric_lines = [str(storyboard.get("title") or "Sacred Reflection").strip()]

    # Build slow Ken Burns + warm golden glow VFX base video (or multi-image scenic crossfade slideshow!)
    fps = 24
    if mode == "static_slideshow" and len(valid_art) >= 2:
        slide_imgs: list[Path] = []
        for idx_a, ap_img in enumerate(valid_art[:8]):
            im = Image.open(ap_img).convert("RGB")
            src_ratio = im.width / max(1, im.height)
            dst_ratio = W / H
            if src_ratio > dst_ratio:
                nh, nw = H, int(H * src_ratio)
            else:
                nw, nh = W, int(W / src_ratio)
            im = im.resize((nw, nh), Image.Resampling.LANCZOS)
            im = im.crop(((nw - W) // 2, (nh - H) // 2, (nw - W) // 2 + W, (nh - H) // 2 + H))
            sp = story_dir / f"_slide_{idx_a:02d}.png"
            im.save(sp)
            slide_imgs.append(sp)
        n_sl = len(slide_imgs)
        xfade_d = min(1.5, dur / max(4, n_sl * 3))
        seg_d = (dur + xfade_d * (n_sl - 1)) / n_sl
        seg_frames = max(24, int(round(seg_d * fps)))
        sl_inputs: list[str] = []
        fc_sl: list[str] = []
        for idx_s, sp in enumerate(slide_imgs):
            # Single still frame input (NO -loop 1!) so zoompan expands 1 frame -> seg_frames instead of multiplying frames!
            sl_inputs += ["-i", str(sp)]
            fc_sl.append(
                f"[{idx_s}:v]scale={W}:{H},zoompan=z='min(zoom+0.0004,1.08)':d={seg_frames}:"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={fps},settb=AVTB,fps={fps},format=yuv420p[s{idx_s}]"
            )
        prev_s = "s0"
        offset = seg_d - xfade_d
        for idx_s in range(1, n_sl):
            nxt_s = f"xf{idx_s}"
            fc_sl.append(f"[{prev_s}][s{idx_s}]xfade=transition=fade:duration={xfade_d:.2f}:offset={max(0.1, offset):.2f}[{nxt_s}]")
            prev_s = nxt_s
            offset += seg_d - xfade_d
        fade_out_st = max(0.5, dur - 2.0)
        fc_sl.append(f"[{prev_s}]eq=contrast=1.03:saturation=1.06,vignette=PI/4.5[vout]")
        fc_sl.append(f"[{n_sl}:a]atrim=0:{dur:.2f},afade=t=out:st={fade_out_st:.2f}:d=2.0,loudnorm=I=-14.0:TP=-1.5:LRA=11.0[aout]")
        cmd = [
            "ffmpeg", "-y", *sl_inputs, "-i", str(audio_path),
            "-filter_complex", ";".join(fc_sl),
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{dur:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
            str(output_mp4),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        base_img_path.unlink(missing_ok=True)
        for sp in slide_imgs:
            sp.unlink(missing_ok=True)
        return res.returncode == 0 and output_mp4.exists() and output_mp4.stat().st_size > 1000

    total_frames = max(24, int(round(dur * fps)))
    vf_vfx = (
        f"scale={W}:{H},zoompan=z='min(zoom+0.00035,1.12)':d={total_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={fps},"
        "eq=contrast=1.04:saturation=1.08:brightness=0.01,vignette=PI/4.5"
    )
    if mode in ("static_vfx", "static_slideshow") or not lyric_lines:
        cmd = [
            "ffmpeg", "-y", "-loop", "1", "-i", str(base_img_path), "-i", str(audio_path),
            "-vf", vf_vfx,
            "-af", "loudnorm=I=-14.0:TP=-1.5:LRA=11.0",
            "-t", f"{dur:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
            str(output_mp4),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        base_img_path.unlink(missing_ok=True)
        return res.returncode == 0 and output_mp4.exists() and output_mp4.stat().st_size > 1000

    # Render native-language lyric overlay PNG cards (group into ~12-18 cards across duration)
    max_cards = min(len(lyric_lines), max(4, int(dur / 4.0)))
    step = max(1, (len(lyric_lines) + max_cards - 1) // max_cards)
    chunks = ["\n".join(lyric_lines[i : i + step]) for i in range(0, len(lyric_lines), step)]
    card_dur = dur / max(1, len(chunks))
    card_files: list[Path] = []
    font_size = max(34, int(W * (0.048 if video_format == "short" else 0.032)))
    for idx_c, txt_c in enumerate(chunks):
        font_p = _pick_shorts_hook_font(txt_c, language)
        try:
            fnt = ImageFont.truetype(font_p, font_size)
        except Exception:
            fnt = ImageFont.load_default()
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dr = ImageDraw.Draw(ov)
        wrapped: list[str] = []
        max_w = int(W * 0.84)
        for raw_ln in txt_c.splitlines():
            cur = ""
            for w in raw_ln.split():
                test = (cur + " " + w).strip()
                bb = dr.textbbox((0, 0), test, font=fnt, stroke_width=3)
                if (bb[2] - bb[0]) <= max_w or not cur:
                    cur = test
                else:
                    wrapped.append(cur)
                    cur = w
            if cur:
                wrapped.append(cur)
        wrapped = wrapped[:4]
        lh = int(font_size * 1.45)
        pad_x, pad_y = int(W * 0.04), int(H * 0.02)
        box_h = len(wrapped) * lh + pad_y * 2
        by0 = int(H * 0.44 - box_h / 2) if mode == "audio_lyrics" else int(H * 0.72 - box_h / 2)
        bx0 = int(W * 0.06)
        bx1 = W - bx0
        by1 = by0 + box_h
        dr.rounded_rectangle([bx0, by0, bx1, by1], radius=22, fill=(10, 12, 20, 185), outline=(245, 196, 81, 210), width=3)
        yc = by0 + pad_y
        for wln in wrapped:
            bb = dr.textbbox((0, 0), wln, font=fnt, stroke_width=3)
            lw = bb[2] - bb[0]
            dr.text(((W - lw) // 2, yc), wln, font=fnt, fill=(255, 244, 204, 255), stroke_width=3, stroke_fill=(0, 0, 0, 255))
            yc += lh
        cp = story_dir / f"_lyric_card_{idx_c:03d}.png"
        ov.save(cp)
        card_files.append(cp)

    inputs = ["-loop", "1", "-i", str(base_img_path), "-i", str(audio_path)]
    for cp in card_files:
        inputs += ["-loop", "1", "-t", f"{dur:.2f}", "-i", str(cp)]
    fc = [f"[0:v]{vf_vfx}[v0]"]
    prev_lbl = "v0"
    for idx_c in range(len(card_files)):
        t0 = idx_c * card_dur
        t1 = (idx_c + 1) * card_dur
        nxt = f"v{idx_c + 1}"
        fc.append(f"[{prev_lbl}][{idx_c + 2}:v]overlay=0:0:enable='between(t,{t0:.2f},{t1:.2f})':eof_action=pass[{nxt}]")
        prev_lbl = nxt
    fc.append("[1:a]loudnorm=I=-14.0:TP=-1.5:LRA=11.0[ao]")

    cmd = [
        "ffmpeg", "-y", *inputs,
        "-filter_complex", ";".join(fc),
        "-map", f"[{prev_lbl}]", "-map", "[ao]",
        "-t", f"{dur:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
        str(output_mp4),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    base_img_path.unlink(missing_ok=True)
    for cp in card_files:
        cp.unlink(missing_ok=True)
    return res.returncode == 0 and output_mp4.exists() and output_mp4.stat().st_size > 1000


def _pick_shorts_hook_font(text: str, language: str = "") -> str:
    """Select an installed bold Noto font matching the script in `text` (falls back to Latin bold)."""
    script_candidates: list[tuple[tuple[int, int], list[str]]] = [
        ((0x0C00, 0x0C7F), ["/usr/share/fonts/truetype/noto/NotoSansTeluguUI-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSansTelugu-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSansTelugu-SemiCondensedBold.ttf"]),
        ((0x0900, 0x097F), ["/usr/share/fonts/truetype/noto/NotoSansDevanagariUI-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSansDevanagariUI-Regular.ttf"]),
        ((0x0D00, 0x0D7F), ["/usr/share/fonts/truetype/noto/NotoSansMalayalamUI-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSansMalayalam-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSansMalayalam-ExtraCondensedBold.ttf"]),
        ((0x0B80, 0x0BFF), ["/usr/share/fonts/truetype/noto/NotoSansTamilUI-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf"]),
        ((0x0C80, 0x0CFF), ["/usr/share/fonts/truetype/noto/NotoSansKannadaUI-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSansKannada-Bold.ttf"]),
        ((0x0980, 0x09FF), ["/usr/share/fonts/truetype/noto/NotoSansBengaliUI-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSansBengali-Bold.ttf"]),
        ((0x0A80, 0x0AFF), ["/usr/share/fonts/truetype/noto/NotoSansGujaratiUI-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSansGujarati-Bold.ttf"]),
        ((0x0A00, 0x0A7F), ["/usr/share/fonts/truetype/noto/NotoSansGurmukhiUI-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSansGurmukhi-Bold.ttf"]),
        ((0x0600, 0x06FF), ["/usr/share/fonts/truetype/noto/NotoSansArabicUI-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf"]),
    ]
    for (lo, hi), paths in script_candidates:
        if any(lo <= ord(ch) <= hi for ch in text):
            for p in paths:
                if Path(p).exists():
                    return p
    for p in (
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansUI-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if Path(p).exists():
            return p
    return "DejaVuSans-Bold.ttf"


def burn_shorts_hook_title(
    input_mp4: Path,
    output_mp4: Path,
    hook_text: str,
    *,
    language: str = "",
    hold_sec: float = 2.1,
    fade_sec: float = 0.4,
) -> bool:
    """Burn a crisp native-language hook title onto Frame 0..(hold_sec+fade_sec) of a Short.
    - Keeps final_story.mp4 clean (caller outputs to a separate `final_story_shorts_hook.mp4`).
    - Uses Pillow + libraqm/HarfBuzz so Indic/Arabic conjunct shaping renders accurately.
    - Frame 0 doubles as a custom YouTube Shorts thumbnail frame (no phone verification needed)."""
    clean_hook = " ".join(str(hook_text or "").split()).strip()
    if not clean_hook or not input_mp4.exists():
        return False
    try:
        from PIL import Image, ImageDraw, ImageFont

        dims = subprocess.check_output(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(input_mp4)],
            text=True,
        ).strip().split("x")
        W, H = int(dims[0]), int(dims[1])
    except Exception:
        return False

    font_path = _pick_shorts_hook_font(clean_hook, language)
    font_size = max(34, int(W * 0.068))
    try:
        font = ImageFont.truetype(font_path, font_size)
    except Exception:
        return False

    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    max_w = int(W * 0.84)
    words = clean_hook.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        test = (cur + " " + w).strip()
        bb = draw.textbbox((0, 0), test, font=font, stroke_width=4)
        if (bb[2] - bb[0]) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    lines = lines[:3]

    line_h = int(font_size * 1.42)
    pad_x, pad_y = int(W * 0.055), int(H * 0.018)
    max_line_w = max((draw.textbbox((0, 0), ln, font=font, stroke_width=4)[2] - draw.textbbox((0, 0), ln, font=font, stroke_width=4)[0]) for ln in lines)
    box_w = min(int(W * 0.92), max_line_w + pad_x * 2)
    box_h = len(lines) * line_h + pad_y * 2
    bx0 = (W - box_w) // 2
    by0 = int(H * 0.11)  # upper safe zone: clear of Shorts top UI & center faces
    bx1, by1 = bx0 + box_w, by0 + box_h

    draw.rounded_rectangle([bx0 + 4, by0 + 6, bx1 + 4, by1 + 6], radius=24, fill=(0, 0, 0, 110))
    draw.rounded_rectangle([bx0, by0, bx1, by1], radius=24, fill=(18, 18, 22, 225), outline=(255, 214, 10, 245), width=5)

    y_cur = by0 + pad_y - int(font_size * 0.06)
    for ln in lines:
        bb = draw.textbbox((0, 0), ln, font=font, stroke_width=4)
        lw = bb[2] - bb[0]
        draw.text(((W - lw) // 2, y_cur), ln, font=font, fill=(255, 228, 70, 255), stroke_width=4, stroke_fill=(0, 0, 0, 255))
        y_cur += line_h

    overlay_png = output_mp4.with_suffix(".hook_overlay.png")
    img.save(overlay_png)
    total_ov = round(hold_sec + fade_sec, 2)
    cmd = [
        "ffmpeg", "-y", "-i", str(input_mp4), "-loop", "1", "-t", f"{total_ov + 0.1:.2f}", "-i", str(overlay_png),
        "-filter_complex",
        f"[1:v]format=rgba,fade=t=out:st={hold_sec:.2f}:d={fade_sec:.2f}:alpha=1[ov];"
        f"[0:v][ov]overlay=0:0:enable='between(t,0,{total_ov:.2f})':eof_action=pass[v]",
        "-map", "[v]", "-map", "0:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "copy", "-movflags", "+faststart",
        str(output_mp4),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    try:
        overlay_png.unlink(missing_ok=True)
    except OSError:
        pass
    return res.returncode == 0 and output_mp4.exists() and output_mp4.stat().st_size > 0


def _detect_silences(
    video_path: Path,
    *,
    noise_db: int = -32,
    min_silence_sec: float = 0.28,
) -> tuple[float, list[tuple[float, float]]]:
    """Return (total_duration, [(start, end), ...]) of silences longer than `min_silence_sec`."""
    try:
        dur_out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(video_path)],
            text=True,
        ).strip()
        total_dur = float(dur_out)
    except Exception:
        return 0.0, []

    det = subprocess.run(
        ["ffmpeg", "-i", str(video_path), "-af", f"silencedetect=noise={noise_db}dB:d={min_silence_sec}", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    silences: list[tuple[float, float]] = []
    cur_start: float | None = None
    for ln in det.stderr.splitlines():
        if "silence_start:" in ln:
            try:
                cur_start = float(ln.split("silence_start:", 1)[1].strip().split()[0])
            except Exception:
                cur_start = None
        elif "silence_end:" in ln and cur_start is not None:
            try:
                end_v = float(ln.split("silence_end:", 1)[1].strip().split()[0])
                silences.append((max(0.0, cur_start), min(total_dur, end_v)))
            except Exception:
                pass
            cur_start = None
    if cur_start is not None:
        silences.append((max(0.0, cur_start), total_dur))
    return total_dur, silences


def trim_dead_air_for_shorts(
    input_mp4: Path,
    output_mp4: Path,
    *,
    noise_db: int = -32,
    min_silence_sec: float = 0.28,
    keep_pad_sec: float = 0.07,
    lead_pad_sec: float = 0.04,
    trail_pad_sec: float = 0.08,
) -> tuple[bool, float, float]:
    """Zero-GPU FFmpeg retention trimmer for Shorts: strips silent intro dead-air at 0:00,
    compresses inter-line pauses > min_silence_sec down to ~2*keep_pad_sec, and trims
    trailing silence for tight looping while keeping audio & video 100% lip-synced."""
    total_dur, silences = _detect_silences(input_mp4, noise_db=noise_db, min_silence_sec=min_silence_sec)
    if total_dur <= 0.0 or not silences:
        return False, total_dur, total_dur

    # Convert silences to synchronized keep intervals
    keep: list[tuple[float, float]] = []
    cursor = 0.0
    for s_start, s_end in silences:
        if s_start <= 0.05:
            # Trim silent opening straight to lead_pad_sec before first spoken sound
            cursor = max(0.0, s_end - lead_pad_sec)
            continue
        seg_end = min(total_dur, s_start + keep_pad_sec)
        if seg_end > cursor + 0.05:
            keep.append((cursor, seg_end))
        if s_end >= total_dur - 0.05:
            cursor = total_dur
            break
        cursor = max(seg_end, s_end - keep_pad_sec)
    if cursor < total_dur - 0.05:
        keep.append((cursor, min(total_dur, total_dur if not silences or silences[-1][1] < total_dur - 0.05 else cursor + trail_pad_sec)))
    if not keep:
        return False, total_dur, total_dur

    new_dur = sum(b - a for a, b in keep)
    if total_dur - new_dur < 0.35:
        return False, total_dur, total_dur

    fc_parts: list[str] = []
    concat_in: list[str] = []
    for idx, (a, b) in enumerate(keep):
        fc_parts.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{idx}]")
        fc_parts.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[a{idx}]")
        concat_in.append(f"[v{idx}][a{idx}]")
    fc_parts.append(f"{''.join(concat_in)}concat=n={len(keep)}:v=1:a=1[vc][ac]")
    fc_parts.append("[ac]loudnorm=I=-14.0:TP=-1.5:LRA=11.0[ao]")

    cmd = [
        "ffmpeg", "-y", "-i", str(input_mp4),
        "-filter_complex", ";".join(fc_parts),
        "-map", "[vc]", "-map", "[ao]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(output_mp4),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not output_mp4.exists() or output_mp4.stat().st_size == 0:
        return False, total_dur, total_dur
    return True, total_dur, new_dur


def prepend_thumbnail_frame(
    video_path: Path,
    thumb_path: Path,
    duration_sec: float = 0.12,
) -> bool:
    """Prepend `thumb_path` as an ultra-brief (~3 frames) opening cover frame at 0:00 of `video_path`.

    Practically invisible on normal playback while making `thumbnail.png` selectable at 0:00 in
    YouTube Shorts' mobile cover-frame picker (and default cover on desktop).
    """
    if not video_path.exists() or not thumb_path.exists() or thumb_path.stat().st_size == 0:
        return False
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return False
    try:
        probe = subprocess.run([ffmpeg, "-i", str(video_path)], capture_output=True, text=True, check=False)
        log = probe.stderr or ""
        dim_m = re.search(r"Video:.*?,\s*(\d{3,4})x(\d{3,4})", log)
        fps_m = re.search(r"(\d+(?:\.\d+)?)\s*fps", log)
        sr_m = re.search(r"Audio:.*?,\s*(\d+)\s*Hz", log)
        has_audio = "Audio:" in log
        w, h = (int(dim_m.group(1)), int(dim_m.group(2))) if dim_m else (1088, 1920)
        fps = float(fps_m.group(1)) if fps_m else 24.0
        sr = int(sr_m.group(1)) if sr_m else 48000
        tmp_out = video_path.with_suffix(".thumbcover.mp4")

        if has_audio:
            fc = (
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps:.4f},format=yuv420p,setpts=PTS-STARTPTS[v0];"
                f"[2:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps:.4f},format=yuv420p,setpts=PTS-STARTPTS[v1];"
                f"[1:a]atrim=0:{duration_sec:.3f},asetpts=PTS-STARTPTS[a0];"
                f"[2:a]aresample={sr},aformat=sample_rates={sr}:channel_layouts=stereo,asetpts=PTS-STARTPTS[a1];"
                f"[v0][a0][v1][a1]concat=n=2:v=1:a=1[vout][aout]"
            )
            cmd = [
                ffmpeg, "-y", "-nostdin", "-loglevel", "error",
                "-loop", "1", "-t", f"{duration_sec:.3f}", "-i", str(thumb_path),
                "-f", "lavfi", "-t", f"{duration_sec:.3f}", "-i", f"anullsrc=r={sr}:cl=stereo",
                "-i", str(video_path),
                "-filter_complex", fc,
                "-map", "[vout]", "-map", "[aout]",
                "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                str(tmp_out),
            ]
        else:
            fc = (
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps:.4f},format=yuv420p,setpts=PTS-STARTPTS[v0];"
                f"[1:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps:.4f},format=yuv420p,setpts=PTS-STARTPTS[v1];"
                f"[v0][v1]concat=n=2:v=1:a=0[vout]"
            )
            cmd = [
                ffmpeg, "-y", "-nostdin", "-loglevel", "error",
                "-loop", "1", "-t", f"{duration_sec:.3f}", "-i", str(thumb_path),
                "-i", str(video_path),
                "-filter_complex", fc,
                "-map", "[vout]",
                "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                str(tmp_out),
            ]
        subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
        if tmp_out.exists() and tmp_out.stat().st_size > 0:
            tmp_out.replace(video_path)
            return True
    except Exception:
        try:
            tmp_out.unlink(missing_ok=True)
        except Exception:
            pass
        return False
    return False


def stitch_videos(scene_files: list[Path], output_file: Path, ssh_alias: str | None = None) -> bool:
    if len(scene_files) < 2:
        return False

    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        # Frame-accurate A/V-locked concat:
        # Plain `-f concat -c copy` on AAC clips stacks 21-50ms of AAC priming + V/A duration mismatch
        # at every scene boundary, causing visible lip-sync drift by Scene 2-4!
        # Instead, lock every clip's audio stream to its exact video duration (apad + atrim) and concat cleanly.
        try:
            ffprobe_bin = shutil.which("ffprobe") or (str(Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix)) if Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix).exists() else "ffprobe")
            clip_infos: list[tuple[Path, float, bool]] = []
            target_w, target_h = 0, 0
            for p in scene_files:
                v_dur = 0.0
                has_a = False
                try:
                    pr = subprocess.check_output(
                        [ffprobe_bin, "-v", "error", "-show_entries", "stream=codec_type,width,height,duration:format=duration", "-of", "json", str(p)],
                        timeout=15,
                    ).decode("utf-8", errors="ignore")
                    info = json.loads(pr)
                    streams = info.get("streams") or []
                    vs = next((s for s in streams if s.get("codec_type") == "video"), {})
                    aus = next((s for s in streams if s.get("codec_type") == "audio"), None)
                    v_dur = float(vs.get("duration") or (info.get("format") or {}).get("duration") or 0.0)
                    has_a = aus is not None
                    if not target_w and vs.get("width") and vs.get("height"):
                        target_w, target_h = int(vs["width"]), int(vs["height"])
                except Exception:
                    pass
                clip_infos.append((p, v_dur, has_a))

            # Use exact A/V-locked filtergraph when clips have audio and count is reasonable (<= 60 clips)
            if clip_infos and all(vd > 0.1 for _, vd, _ in clip_infos) and len(clip_infos) <= 60:
                cmd_st = [ffmpeg, "-y", "-nostdin", "-loglevel", "error"]
                for p, _, _ in clip_infos:
                    cmd_st += ["-i", str(p)]
                fc_parts: list[str] = []
                concat_in: list[str] = []
                for idx, (_, v_dur, has_a) in enumerate(clip_infos):
                    v_scale = (
                        f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,"
                        f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
                        if target_w and target_h
                        else ""
                    )
                    fc_parts.append(f"[{idx}:v]{v_scale}fps=24,format=yuv420p,setpts=PTS-STARTPTS[v{idx}];")
                    if has_a:
                        fc_parts.append(
                            f"[{idx}:a]aresample=48000:async=1:first_pts=0,aformat=sample_rates=48000:channel_layouts=stereo,"
                            f"apad,atrim=0:{v_dur:.6f},asetpts=PTS-STARTPTS[a{idx}];"
                        )
                    else:
                        fc_parts.append(
                            f"anullsrc=r=48000:cl=stereo,atrim=0:{v_dur:.6f},asetpts=PTS-STARTPTS[a{idx}];"
                        )
                    concat_in.append(f"[v{idx}][a{idx}]")
                fc = "".join(fc_parts) + "".join(concat_in) + f"concat=n={len(clip_infos)}:v=1:a=1[vout][aout]"
                cmd_st += [
                    "-filter_complex", fc,
                    "-map", "[vout]", "-map", "[aout]",
                    "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                    "-movflags", "+faststart",
                    str(output_file),
                ]
                subprocess.run(cmd_st, check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=360)
                return True

            # Fallback for very large (>60 clip) productions: demuxer concat with re-encode
            concat_list = output_file.parent / "concat_list.txt"
            lines = [f"file '{p.resolve().as_posix()}'" for p in scene_files]
            concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")
            cmd_st = [
                ffmpeg, "-y", "-nostdin", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", str(concat_list),
                "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-r", "24", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(output_file),
            ]
            subprocess.run(cmd_st, check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=360)
            return True
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            return False

    # Fallback: stitch on the Vast.ai instance (where ffmpeg is pre-installed) and download final_story.mp4
    if not ssh_alias:
        return False
    remote_dir = f"/tmp/vast_stitch_{int(time.time())}"
    try:
        print(f"Local ffmpeg not found — stitching {len(scene_files)} scenes on '{ssh_alias}'...")
        subprocess.run(["ssh", ssh_alias, f"mkdir -p {remote_dir}"], check=True, capture_output=True)
        remote_lines = []
        for idx, p in enumerate(scene_files, start=1):
            rname = f"s{idx:02d}.mp4"
            subprocess.run(["scp", str(p), f"{ssh_alias}:{remote_dir}/{rname}"], check=True, capture_output=True)
            remote_lines.append(f"file '{remote_dir}/{rname}'")
        list_cmd = f"printf '%s\\n' {' '.join(json.dumps(line) for line in remote_lines)} > {remote_dir}/list.txt"
        stitch_cmd = (
            f"{list_cmd} && ffmpeg -y -loglevel error -f concat -safe 0 -i {remote_dir}/list.txt "
            f"-c copy {remote_dir}/final_story.mp4"
        )
        subprocess.run(["ssh", ssh_alias, stitch_cmd], check=True, capture_output=True)
        subprocess.run(["scp", f"{ssh_alias}:{remote_dir}/final_story.mp4", str(output_file)], check=True, capture_output=True)
        subprocess.run(["ssh", ssh_alias, f"rm -rf {remote_dir}"], check=False, capture_output=True)
        return output_file.exists()
    except subprocess.CalledProcessError:
        return False


def _infer_char_name_from_filename(path: Path) -> str:
    stem = path.stem
    m = re.match(r"^char_\d+_(.+?)_sheet$", stem, flags=re.IGNORECASE)
    raw = m.group(1) if m else re.sub(r"_sheet$", "", stem, flags=re.IGNORECASE)
    return raw.replace("_", " ").strip().title() or stem


def _load_recurring_cast(args: argparse.Namespace) -> list[dict]:
    """Load recurring character names, descriptions, and sheet paths from --cast-dir and/or --char."""
    entries: list[dict] = []
    seen_names: set[str] = set()

    if args.cast_dir:
        cdir = Path(args.cast_dir).expanduser()
        if not cdir.exists() or not cdir.is_dir():
            raise FileNotFoundError(f"--cast-dir folder not found: {cdir}")
        prev_chars: dict[str, str] = {}
        prev_sb = cdir / "storyboard.json"
        if not prev_sb.exists():
            prev_sb = cdir / "series_bible.json"
        if prev_sb.exists():
            try:
                sb_data = json.loads(prev_sb.read_text(encoding="utf-8"))
                for ch in sb_data.get("characters") or []:
                    cn = str(ch.get("name") or "").strip()
                    cd = str(ch.get("description") or "").strip()
                    if cn:
                        prev_chars[cn.lower()] = cd
            except Exception:
                pass
        for sheet in sorted(cdir.glob("char_*_sheet.png")):
            cname = _infer_char_name_from_filename(sheet)
            desc = prev_chars.get(cname.lower(), "")
            if not desc:
                for k, v in prev_chars.items():
                    if k in sheet.stem.lower():
                        cname = k.title()
                        desc = v
                        break
            if cname.lower() not in seen_names:
                seen_names.add(cname.lower())
                entries.append({"name": cname, "description": desc, "sheet_path": sheet.resolve()})

    for spec in args.char or []:
        if "=" in spec:
            cname_raw, p_raw = spec.split("=", 1)
            cname = cname_raw.strip()
            sheet = Path(p_raw.strip()).expanduser()
        else:
            sheet = Path(spec.strip()).expanduser()
            cname = _infer_char_name_from_filename(sheet)
        if not sheet.exists():
            raise FileNotFoundError(f"--char sheet not found: {sheet}")
        if cname.lower() not in seen_names:
            seen_names.add(cname.lower())
            entries.append({"name": cname, "description": "", "sheet_path": sheet.resolve()})

    return entries


def _bgm_pool_dir(
    dest_root: Path,
    *,
    video_type: str,
    doc_mode: str = "auto",
    style: str = "realistic",
    theme: str = "",
) -> Path:
    """Return partitioned BGM cache directory: `cache/bgm/<type>/<bucket>/`."""
    def _slug(val: str, fallback: str) -> str:
        return re.sub(r"[^a-zA-Z0-9]+", "_", (val or "").lower()).strip("_") or fallback

    vt_slug = _slug(video_type, "skit")
    if vt_slug in ("documentary", "tour"):
        eff_mode = _resolve_doc_mode(doc_mode, theme)
        sub_bucket = _slug(eff_mode, "nature")
    else:
        sub_bucket = _slug(style, "realistic")
    return dest_root / "cache" / "bgm" / vt_slug / sub_bucket


def _theme_cache_file(
    dest_root: Path,
    *,
    video_type: str,
    doc_mode: str = "auto",
    style: str = "realistic",
    language: str = "",
    webseries: str | None = None,
) -> Path:
    """Return partitioned cache path: `cache/themes/<type>/<sub_bucket>/<lang>.json`."""
    def _slug(val: str, fallback: str) -> str:
        return re.sub(r"[^a-zA-Z0-9]+", "_", (val or "").lower()).strip("_") or fallback

    primary_lang = (language or "english").split(",")[0].strip()
    lang_slug = _slug(primary_lang, "english")
    if webseries:
        return dest_root / "cache" / "themes" / "webseries" / _slug(webseries, "series") / f"{lang_slug}.json"
    vt_slug = _slug(video_type, "skit")
    sub_bucket = _slug(doc_mode if vt_slug in ("documentary", "tour") else style, "default")
    return dest_root / "cache" / "themes" / vt_slug / sub_bucket / f"{lang_slug}.json"


def _load_used_themes(
    dest_root: Path,
    *,
    video_type: str = "",
    doc_mode: str = "auto",
    style: str = "realistic",
    language: str = "",
    webseries: str | None = None,
) -> list[dict]:
    """Load previously used themes from partitioned `cache/themes/.../*.json` (with legacy fallback)."""
    entries: list[dict] = []
    candidate_files: list[Path] = []
    if video_type:
        candidate_files.append(
            _theme_cache_file(
                dest_root,
                video_type=video_type,
                doc_mode=doc_mode,
                style=style,
                language=language,
                webseries=webseries,
            )
        )
    legacy_file = dest_root / "used_themes.json"
    if legacy_file.exists():
        candidate_files.append(legacy_file)

    seen_titles: set[str] = set()
    for hf in candidate_files:
        if not hf.exists():
            continue
        try:
            raw = json.loads(hf.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                for e in raw:
                    if not isinstance(e, dict):
                        continue
                    t_key = str(e.get("title") or e.get("theme") or "").strip().lower()
                    if t_key and t_key not in seen_titles:
                        seen_titles.add(t_key)
                        entries.append(e)
        except Exception:
            pass
    return entries


def _record_used_theme(
    dest_root: Path,
    *,
    theme: str,
    title: str,
    video_type: str,
    doc_mode: str,
    style: str = "realistic",
    language: str = "",
    webseries: str | None = None,
) -> None:
    """Persist used theme/title into partitioned `cache/themes/<type>/<bucket>/<lang>.json`."""
    history_file = _theme_cache_file(
        dest_root,
        video_type=video_type,
        doc_mode=doc_mode,
        style=style,
        language=language,
        webseries=webseries,
    )
    history_file.parent.mkdir(parents=True, exist_ok=True)
    entries: list[dict] = []
    if history_file.exists():
        try:
            raw = json.loads(history_file.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                entries = [e for e in raw if isinstance(e, dict)]
        except Exception:
            pass
    clean_theme = theme.split("\n\nRECURRING SERIES CAST")[0].strip()
    entries.append(
        {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "title": title.strip(),
            "theme": clean_theme,
            "video_type": video_type,
            "doc_mode": doc_mode,
            "style": style,
            "language": language,
            "webseries": webseries or "",
        }
    )
    history_file.write_text(json.dumps(entries[-300:], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _auto_pick_unique_theme(
    args: argparse.Namespace,
    dest_root: Path,
) -> str:
    """Use Gemini/OpenAI (or a diverse fallback pool) to pick a fresh, high-CTR, non-repeating theme."""
    used = _load_used_themes(
        dest_root,
        video_type=args.video_type,
        doc_mode=args.doc_mode,
        style=args.style,
        language=args.language,
        webseries=args.webseries,
    )
    avoid_lines = []
    for item in used[-60:]:
        t = str(item.get("theme") or item.get("title") or "").strip()
        if t:
            avoid_lines.append(f"- {t[:120]}")
    avoid_block = "\n".join(avoid_lines) if avoid_lines else "(none yet)"

    vtype = args.video_type.lower().strip()
    dmode = args.doc_mode if vtype in ("documentary", "tour") else ""
    lang = args.language.strip() or "English"
    ws_note = f" for recurring web-series '{args.webseries}'" if args.webseries else ""
    mode_note = f" ({vtype} sub-mode: {dmode})" if dmode and dmode != "auto" else ""
    mode_brief = ""
    if vtype in ("documentary", "tour") and dmode and dmode != "auto":
        _, dm_txt, _ = prompt_loader.load_doc_mode_directive(dmode, "")
        mode_brief = f"\nSub-mode creative focus: {dm_txt[:320]}\n"
    geo_parts = [
        v.strip()
        for v in (
            getattr(args, "city", ""),
            getattr(args, "country", ""),
            getattr(args, "region", ""),
            getattr(args, "continent", ""),
        )
        if v and v.strip()
    ]
    geo_scope = ", ".join(geo_parts)
    region_note = f" focused specifically on: {geo_scope}" if geo_scope else ""

    prompt = (
        f"You are a viral YouTube {'Shorts' if args.video_format == 'short' else 'Long-form'} creative producer. "
        f"Invent ONE fresh, ultra-engaging, high-CTR, specific theme/concept for a '{vtype}'{mode_note} video{ws_note}{region_note} "
        f"in {lang} (visual style: {args.style}).{mode_brief}\n\n"
        f"CRITICAL UNIQUENESS RULE (avoid YouTube repetitive-content flags):\n"
        f"Do NOT repeat, recycle, or closely resemble ANY of these previously produced themes/titles:\n"
        f"{avoid_block}\n\n"
        "Pick a completely different angle, location, scenario, twist, or subject. "
        "Return ONLY valid JSON: {\"theme\": \"one vivid, specific 1-sentence theme/concept\"}"
    )

    gemini_key, openai_key = get_llm_keys(args.config)
    if gemini_key:
        for model_name in ("gemini-flash-latest", "gemini-2.5-flash", "gemini-2.0-flash"):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={gemini_key}"
            body = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 1.0},
            }
            req = urllib.request.Request(
                url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST"
            )
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                parsed = _parse_json_lenient(data["candidates"][0]["content"]["parts"][0]["text"])
                picked = str(parsed.get("theme") or "").strip()
                if picked:
                    return picked
            except Exception:
                continue

    if openai_key:
        body = {
            "model": "gpt-4o-mini",
            "response_format": {"type": "json_object"},
            "temperature": 1.0,
            "messages": [{"role": "user", "content": prompt}],
        }
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {openai_key}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            parsed = _parse_json_lenient(data["choices"][0]["message"]["content"])
            picked = str(parsed.get("theme") or "").strip()
            if picked:
                return picked
        except Exception:
            pass

    # Diverse offline fallback pool filtered against used history
    used_lower = " ".join(str(u.get("theme") or u.get("title") or "").lower() for u in used)
    pools: dict[str, list[str]] = {
        "documentary": [
            "end-to-end Kyoto city tour covering Fushimi Inari, Arashiyama Bamboo Grove, Kinkaku-ji, and hidden alley matcha cafes",
            "snow leopards hunting across freezing Himalayan cliffs in Ladakh wildlife sanctuary",
            "how the Millau Viaduct mega-bridge stands taller than the Eiffel Tower above storm clouds",
            "unsolved mystery of the Yonaguni underwater stone pyramid off the coast of Japan",
            "end-to-end Rome city tour covering Colosseum, Trevi Fountain, Pantheon, and local Trastevere trattorias",
            "inside the James Webb Space Telescope's discovery of the oldest galaxies in deep space",
            "end-to-end Istanbul street food tour from Grand Bazaar simit to Bosphorus balik ekmek",
            "how the ancient Nabataeans engineered Petra's hidden desert water channels in Jordan",
        ],
        "skit": [
            f"playful couple arguing over who stole the last slice of midnight biryani in {lang}",
            f"husband secretly trying to assemble IKEA furniture without reading the manual while wife teases him in {lang}",
            f"couple getting ready for a wedding where he claims he's ready in 5 minutes and takes an hour in {lang}",
            f"wife catches husband rehearsing a fake sick voice to skip Monday morning office in {lang}",
            f"couple debating who is the better driver while stuck in weekend city traffic in {lang}",
        ],
        "concert": [
            "142 BPM neon psytrance forest festival anthem with laser pyramids and euphoric crowd",
            "electric sunset rooftop synthwave live concert overlooking a glowing cyberpunk skyline",
            "explosive stadium rock encore with pyrotechnics and thousands of phone lights",
        ],
        "dance": [
            f"high-energy street festival dance battle under glowing monsoon lanterns in {lang}",
            f"joyful rooftop wedding sangeet flash-mob dance celebration at golden sunset in {lang}",
        ],
        "jam_session": [
            f"four friends casually singing an unplugged acoustic guitar and cajon jam session on a rainy terrace in {lang}",
            f"late-night cozy studio jam with bamboo flute, tabla, and soulful harmonies in {lang}",
        ],
    }
    candidates = pools.get(vtype, pools["skit"])
    fresh = [c for c in candidates if c.lower()[:28] not in used_lower]
    return random.choice(fresh or candidates)


def main() -> int:
    args = parse_args()

    # Allow --storyboard-file / --resume to accept EITHER a story folder OR storyboard.json, and auto-load run_settings.json
    if args.storyboard_file:
        sb_in = Path(args.storyboard_file).expanduser().resolve()
        if sb_in.is_dir():
            sb_in = sb_in / "storyboard.json"
        if not sb_in.exists():
            print(f"Error: storyboard not found at {sb_in}", file=sys.stderr)
            return 1
        args.storyboard_file = str(sb_in)
        saved_cfg_path = sb_in.parent / "run_settings.json"
        if saved_cfg_path.exists():
            try:
                saved = json.loads(saved_cfg_path.read_text(encoding="utf-8"))
                cli_flags = set(sys.argv[1:])
                flag_map = {
                    "video_type": ("--type",),
                    "style": ("--style",),
                    "video_format": ("--format",),
                    "resolution": ("--resolution",),
                    "language": ("--language",),
                    "native_script": ("--native-script",),
                    "image_backend": ("--image-backend",),
                    "edit_backend_image": ("--edit-backend-image",),
                    "chain_frames": ("--chain-frames", "--no-chain-frames"),
                    "prepend_thumbnail": ("--prepend-thumbnail", "--no-prepend-thumbnail"),
                    "max_chain_hops": ("--max-chain-hops",),
                    "restore_chained_frames": ("--restore-chained-frames", "--no-restore-chained-frames"),
                    "end_frames": ("--end-frames",),
                    "tight_cuts": ("--tight-cuts", "--no-tight-cuts"),
                    "upscale": ("--upscale",),
                    "bgm": ("--bgm",),
                    "bgm_volume": ("--bgm-volume",),
                    "audio": ("--audio",),
                    "audio_start_time": ("--audio-start-time",),
                    "suno": ("--suno",),
                    "suno_song": ("--suno-song",),
                    "suno_bgm": ("--suno-bgm",),
                    "doc_mode": ("--doc-mode",),
                    "region": ("--region",),
                    "continent": ("--continent",),
                    "country": ("--country",),
                    "city": ("--city",),
                    "narrator": ("--narrator",),
                    "tts_narrator": ("--tts-narrator",),
                    "tts_dialogue": ("--tts-dialogue", "--no-tts-dialogue"),
                    "static_camera": ("--static-camera", "--no-static-camera"),
                    "custom_script_file": ("--custom-script-file",),
                    "polish_script": ("--polish-script", "--no-polish-script"),
                    "tts_voice": ("--tts-voice",),
                    "tts_rate": ("--tts-rate",),
                    "map_transitions": ("--map-transitions", "--no-map-transitions"),
                    "map_style": ("--map-style",),
                    "map_overlay": ("--map-overlay",),
                    "create_short": ("--create-short",),
                    "output_mode": ("--output-mode",),
                    "video_backend": ("--video-backend",),
                    "total_duration": ("--total-duration",),
                    "skip_audio": ("--skip-audio",),
                    "skip_images": ("--skip-images",),
                    "skip_video": ("--skip-video",),
                    "skip_assembly": ("--skip-assembly",),
                    "loop_broadcast_sec": ("--loop-broadcast-sec",),
                    "no_env_ref": ("--no-env-ref",),
                }
                for attr, flags in flag_map.items():
                    if attr in saved and saved[attr] is not None and not any(f in cli_flags for f in flags):
                        setattr(args, attr, saved[attr])
                print(f"Loaded saved run settings from {saved_cfg_path.name} (CLI flags override).")
            except Exception:
                pass

    series_root: Path | None = None
    series_cast_dir: Path | None = None
    series_assets_dir: Path | None = None
    series_ep_num = 1
    if args.webseries:
        s_folder = re.sub(r'[<>:"/\\|?*]+', "", args.webseries.strip()).strip() or "webseries"
        series_root = Path(args.dest).expanduser() / "webseries" / s_folder
        series_cast_dir = series_root / "cast"
        series_assets_dir = series_root / "assets"
        series_root.mkdir(parents=True, exist_ok=True)
        existing_eps = sorted(
            p for p in series_root.iterdir()
            if p.is_dir() and re.match(r"^(?:Episode\s+\d+|ep_\d+)", p.name, flags=re.IGNORECASE)
        )
        series_ep_num = len(existing_eps) + 1
        if series_cast_dir.exists() and any(series_cast_dir.glob("char_*_sheet.png")):
            if not args.cast_dir:
                args.cast_dir = str(series_cast_dir)
            bible_file = series_cast_dir / "series_bible.json"
            if bible_file.exists():
                try:
                    sb_bible = json.loads(bible_file.read_text(encoding="utf-8"))
                    cli_flags = set(sys.argv[1:])
                    if "--type" not in cli_flags and sb_bible.get("video_type"):
                        args.video_type = str(sb_bible["video_type"])
                    if "--style" not in cli_flags and sb_bible.get("style"):
                        args.style = str(sb_bible["style"])
                    if "--language" not in cli_flags and sb_bible.get("language"):
                        args.language = str(sb_bible["language"])
                    if "--format" not in cli_flags and sb_bible.get("format"):
                        args.video_format = str(sb_bible["format"])
                    if "--native-script" not in cli_flags and sb_bible.get("native_script"):
                        args.native_script = True
                    if "--total-duration" not in cli_flags and "--duration" not in cli_flags and sb_bible.get("total_duration"):
                        args.total_duration = int(sb_bible["total_duration"])
                    if "--image-backend" not in cli_flags and sb_bible.get("image_backend"):
                        args.image_backend = str(sb_bible["image_backend"])
                    if "--edit-backend-image" not in cli_flags and sb_bible.get("edit_backend_image"):
                        args.edit_backend_image = str(sb_bible["edit_backend_image"])
                    if "--resolution" not in cli_flags and sb_bible.get("resolution"):
                        args.resolution = str(sb_bible["resolution"])
                    if "--llm-backend" not in cli_flags and sb_bible.get("llm_backend"):
                        args.llm_backend = str(sb_bible["llm_backend"])
                    if "--llm-model" not in cli_flags and sb_bible.get("llm_model"):
                        args.llm_model = str(sb_bible["llm_model"])
                except Exception:
                    pass
            print(f"=== Web Series '{args.webseries}' — Episode {series_ep_num:02d} (reusing cast/ & assets/ from {series_root}) ===")
        else:
            print(f"=== Web Series '{args.webseries}' — Episode {series_ep_num:02d} (creating cast/ & assets/ under {series_root}) ===")

    dest_root = Path(args.dest).expanduser()
    if not args.storyboard_file and not (args.theme or "").strip():
        args.theme = _auto_pick_unique_theme(args, dest_root)
        print(f"=== Auto-picked unique theme (deduped via cache/themes/) ===\n  -> {args.theme}", flush=True)
    elif args.theme is None:
        args.theme = ""
    geo_parts_main = [v.strip() for v in (args.city, args.country, args.region, args.continent) if v and v.strip()]
    geo_scope_main = ", ".join(geo_parts_main)
    if geo_scope_main and not args.storyboard_file and geo_scope_main.lower() not in args.theme.lower():
        args.theme = f"{args.theme} (Location focus: {geo_scope_main})".strip()

    try:
        recurring_cast = _load_recurring_cast(args)
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if recurring_cast and not args.storyboard_file:
        cast_summary = "; ".join(
            f"{c['name']} ({c['description']})" if c["description"] else c["name"]
            for c in recurring_cast
        )
        print(f"Recurring cast locked ({len(recurring_cast)}): {', '.join(c['name'] for c in recurring_cast)}")
        args.theme = (
            f"{args.theme}\n\n"
            f"RECURRING SERIES CAST (MANDATORY FOR LEADS): Reuse these exact recurring lead characters with their "
            f"exact names and physical descriptions (do NOT rename or replace them): {cast_summary}. "
            f"If this episode's theme calls for additional guest/supporting characters, you may add them to the `characters` list."
        )
        if args.reuse_env and series_cast_dir and (series_cast_dir / "series_bible.json").exists():
            try:
                sb_bible = json.loads((series_cast_dir / "series_bible.json").read_text(encoding="utf-8"))
                prev_setting = str(sb_bible.get("setting") or "").strip()
                if prev_setting:
                    args.theme += f"\nRECURRING SERIES SET (reuse unless theme moves outdoors/elsewhere): {prev_setting}"
            except Exception:
                pass

    # Suno MusicAPI.ai Song-Driven Mode: generate the song FIRST so storyboard scene count, durations,
    # choreography, and singing lip-sync match the exact Suno audio length & lyrics!
    import suno_music  # noqa: E402

    music_types = {"music_video", "dance", "concert", "jam_session", "devotional", "psytrance"}
    is_music_type = args.video_type.lower().strip() in music_types or args.style.lower().strip() == "psytrance_concert"
    want_suno_song = bool(args.suno_song or (args.suno and is_music_type))
    want_suno_bgm = bool(args.suno_bgm or (args.suno and not is_music_type))
    song_context: dict | None = None
    staged_suno_dir: Path | None = None

    if want_suno_song and not args.storyboard_file and not args.audio:
        cfg_m_key, m_base_url, m_default_mv = suno_music.load_music_config(args.config)
        music_api_key = args.music_api_key.strip() or cfg_m_key
        suno_mv = args.suno_model or m_default_mv
        gemini_key_s, _ = get_llm_keys(args.config)

        custom_lyrics = args.suno_lyrics.strip()
        if custom_lyrics and Path(custom_lyrics).expanduser().is_file():
            custom_lyrics = Path(custom_lyrics).expanduser().read_text(encoding="utf-8").strip()
        _csf_suno = str(getattr(args, "custom_script_file", "") or "").strip()
        _user_script_txt = ""
        if _csf_suno and Path(_csf_suno).expanduser().is_file():
            try:
                _user_script_txt = Path(_csf_suno).expanduser().read_text(encoding="utf-8").strip()
            except Exception:
                _user_script_txt = ""
        if _user_script_txt and not custom_lyrics and not getattr(args, "polish_script", False):
            custom_lyrics = _user_script_txt

        _suno_theme_in = args.theme
        if _user_script_txt and getattr(args, "polish_script", False):
            _suno_theme_in = f"{args.theme}\n\n[USER DRAFT LYRICS — POLISH & MAKE PRODUCTION-READY WHILE PRESERVING HOOK & MEANING]:\n{_user_script_txt[:2500]}"

        if gemini_key_s and (not custom_lyrics or not args.suno_tags.strip()):
            spec = suno_music.generate_song_spec_gemini(
                gemini_key_s,
                _suno_theme_in,
                video_type=args.video_type,
                language=args.language,
                total_duration=args.total_duration,
                instrumental=False,
            )
        else:
            spec = {"title": args.theme[:40], "tags": args.suno_tags, "lyrics": custom_lyrics, "prompt": args.theme}

        suno_title = spec["title"]
        suno_tags = args.suno_tags.strip() or spec["tags"]
        suno_prompt = custom_lyrics or spec["lyrics"] or spec["prompt"]

        staged_suno_dir = Path(args.dest).expanduser() / f"_suno_staging_{int(time.time())}"
        suno_res = suno_music.generate_suno_track(
            music_api_key,
            prompt=suno_prompt,
            tags=suno_tags,
            title=suno_title,
            instrumental=False,
            custom_mode=True,
            mv=suno_mv,
            base_url=m_base_url,
            dest_dir=staged_suno_dir,
            base_name="song",
        )
        raw_song_dur = float(suno_res.get("duration") or 0.0)
        # Upgrade #1: Listen to the generated Suno MP3 with Gemini Audio to get EXACT vocal vs instrumental timestamps
        vocal_timeline: dict = {}
        vocal_scan_sec: float = 0.0
        if gemini_key_s and suno_res.get("path"):
            print("  -> [Vocal Scan] Analyzing Suno track with Gemini Audio for exact vocal vs instrumental timestamps...", flush=True)
            t_vs = time.perf_counter()
            vocal_timeline = suno_music.analyze_song_vocals_gemini(
                gemini_key_s,
                Path(suno_res["path"]),
                target_duration=args.total_duration,
            )
            vocal_scan_sec = round(time.perf_counter() - t_vs, 2)
            if vocal_timeline.get("segments"):
                best_st = float(vocal_timeline.get("best_start_sec") or 0.0)
                if (
                    float(args.audio_start_time or 0.0) == 0.0
                    and args.total_duration
                    and int(args.total_duration) <= 65
                    and best_st > 1.0
                    and raw_song_dur - best_st >= max(12.0, float(args.total_duration) - 4.0)
                ):
                    args.audio_start_time = round(best_st, 1)
                    print(f"  -> [Vocal Scan] Auto-aligned highlight start to {args.audio_start_time:.1f}s (optimal vocal + chorus window)", flush=True)
                print(f"  -> [Vocal Scan] Mapped {len(vocal_timeline['segments'])} vocal/instrumental segments in {vocal_scan_sec:.1f}s:", flush=True)
                for _seg in vocal_timeline["segments"][:10]:
                    _tag = f"SINGING ({_seg.get('singer')})" if _seg.get("is_singing") else "INSTRUMENTAL / CROWD"
                    print(f"       [{float(_seg.get('start_sec') or 0):.1f}s -> {float(_seg.get('end_sec') or 0):.1f}s] {_tag}", flush=True)
                try:
                    _vs_tim = staged_suno_dir / "vocal_scan_timing.json"
                    _vs_tim.write_text(json.dumps({"vocal_timeline_scan": vocal_scan_sec, "segments": len(vocal_timeline["segments"])}), encoding="utf-8")
                except Exception:
                    pass
            else:
                print(f"  -> [Vocal Scan] Completed in {vocal_scan_sec:.1f}s (no segments returned; using default lyrics sync)", flush=True)
        if raw_song_dur > 0:
            avail_dur = max(6.0, raw_song_dur - float(args.audio_start_time or 0.0))
            target_song_dur = (
                min(int(round(avail_dur)), int(args.total_duration))
                if args.total_duration
                else int(round(avail_dur))
            )
            args.total_duration = target_song_dur
            print(f"  -> Locking storyboard duration to Suno song length: {target_song_dur}s (full track: {raw_song_dur:.1f}s)")
        song_context = {
            "title": suno_res.get("title") or suno_title,
            "tags": suno_res.get("tags") or suno_tags,
            "lyrics": suno_res.get("lyrics") or suno_prompt,
            "duration": args.total_duration or raw_song_dur,
            "audio_start_time": float(args.audio_start_time or 0.0),
            "vocal_timeline": vocal_timeline,
            "path": suno_res["path"],
        }
    elif args.audio and not args.storyboard_file and Path(args.audio).expanduser().exists():
        probed_ext = suno_music.probe_audio_duration(Path(args.audio).expanduser())
        if probed_ext > 0:
            avail_ext = max(6.0, probed_ext - float(args.audio_start_time or 0.0))
            if not args.total_duration:
                args.total_duration = int(round(avail_ext))
                print(f"  -> Locking storyboard duration to --audio length: {args.total_duration}s")
            song_context = {
                "title": Path(args.audio).stem,
                "tags": args.suno_tags or args.video_type,
                "lyrics": args.suno_lyrics or "",
                "duration": args.total_duration,
            }

    # Multi-language documentary support: `--language Telugu,Hindi,English` renders GPU video ONCE
    # and generates localized Edge-TTS narration + thumbnail + YouTube packaging + final MP4 per language!
    raw_languages_str = (args.language or "").strip()
    doc_languages = [x.strip() for x in raw_languages_str.split(",") if x.strip()]
    is_multilang_doc = (
        args.video_type.lower().strip() in ("documentary", "tour")
        and args.tts_narrator in ("gemini", "azure", "edge", "elevenlabs")
        and len(doc_languages) > 1
        and not args.audio
    )
    if is_multilang_doc:
        args.language = doc_languages[0]
        print(f"=== Multi-Language {args.video_type.title()} Mode: {', '.join(doc_languages)} (1 GPU render -> {len(doc_languages)} localized final MP4s) ===", flush=True)

    # Raw mode (--raw): skip character sheets, env refs, fact-check, and default directly to Z-Image -> LTX-2.5
    if getattr(args, "raw", False):
        args.no_char_sheets = True
        args.no_env_ref = True
        args.prepend_thumbnail = False
        args.tight_cuts = False
        if "--image-backend" not in sys.argv[1:]:
            args.image_backend = "zimage"

    # Scenic / Non-Character modes (Documentary, Tour, Relaxation, Art & Culture): skip character sheets
    # Divine / Mythological / Spiritual modes KEEP character sheets + 360° Environment Set Sheets for strict face/regalia/set consistency
    # (rendered in full sacred divine attire — NEVER plain gray t-shirt!).
    _vt_low = args.video_type.lower().strip()
    _theme_low = str(args.theme or "").lower()
    _divine_kw = ("vishnu", "shiva", "krishna", "rama", "ramayan", "mahabharat", "bhagavatam", "vedic", "hanuman", "lakshmi", "durga", "devi", "ganesha", "brahma", "jesus", "christ", "buddha", "guru nanak", "divine", "deity")
    _is_divine_prod = (_vt_low in ("devotional", "spiritual") or str(args.style or "").lower() == "mythological_realism" or any(k in _theme_low for k in _divine_kw))
    if _vt_low in ("documentary", "tour", "relaxation", "calm", "ambient", "art_culture") and not _is_divine_prod and not args.webseries and not args.cast_dir and not args.char:
        args.no_char_sheets = True
        args.no_env_ref = True
    if _is_divine_prod:
        print("  -> [Sacred Iconography Mode] Keeping full-attire Sacred Character Reference + 360° Environment Set Sheets for locked divine consistency.", flush=True)

    # 3-Hour Living Motion Loop Broadcast mode: cap GPU renders to 4 hero clips (~$0.10 GPU), then extend on CPU ($0 GPU)!
    if int(getattr(args, "loop_broadcast_sec", 0) or 0) > 0:
        if args.scenes is None or int(args.scenes or 0) > 4:
            args.scenes = 4
        if not args.total_duration or int(args.total_duration or 0) > 30:
            args.total_duration = 24
        print(f"  -> [Living Motion Loop Broadcast] Capping LTX-2.5 renders to {args.scenes} hero clips -> will extend seamlessly to {int(args.loop_broadcast_sec)//60} min with Suno BGM ($0 extra GPU).", flush=True)

    # Smart Chain-Frames Continuity Rule:
    # ONLY chain last frames for full-motion narrative/story/human-continuity productions!
    # For static slideshows / $0 GPU modes OR scenic/BGM-only/non-continuity genres, generate EVERY scene keyframe upfront.
    _eff_out_m = str(getattr(args, "output_mode", "full_motion") or "full_motion").strip().lower()
    _non_continuity_types = {"relaxation", "calm", "ambient", "documentary", "tour", "art_culture", "music", "concert", "devotional", "spiritual", "facts", "news", "diy"}
    if "--chain-frames" not in sys.argv[1:]:
        if _eff_out_m != "full_motion" or bool(getattr(args, "skip_video", False)) or _vt_low in _non_continuity_types:
            args.chain_frames = False
    if (args.days or args.itinerary_type) and args.video_type.lower().strip() in ("documentary", "tour") and args.doc_mode == "auto":
        args.doc_mode = "itinerary"
    if args.video_type.lower().strip() in ("documentary", "tour") and _resolve_doc_mode(args.doc_mode, args.theme) == "top_10" and args.scenes is None:
        args.scenes = 10
        print(f"  -> Top 10 {args.video_type.title()} Mode: locking exact 10 scenes (#1 through #10).", flush=True)

    t_sb = time.perf_counter()
    storyboard = build_storyboard(args, song_context=song_context)
    sb_elapsed = round(time.perf_counter() - t_sb, 2)
    scenes = storyboard.get("scenes", [])
    if not scenes:
        print("Error: storyboard contains no scenes.", file=sys.stderr)
        return 1

    if not args.storyboard_file:
        print(f"  -> Storyboard generated in {sb_elapsed:.1f}s ({len(scenes)} scenes)")

    if args.storyboard_file:
        story_dir = Path(args.storyboard_file).resolve().parent
        sb_path = Path(args.storyboard_file).resolve()
        video_format = str(storyboard.get("format") or args.video_format)
        video_resolution = str(storyboard.get("resolution") or args.resolution)
        # Idempotent audio/BGM auto-discovery on --resume
        if not args.audio and (story_dir / "song.mp3").exists() and (story_dir / "song.mp3").stat().st_size > 0:
            args.audio = str(story_dir / "song.mp3")
        if not args.bgm and (story_dir / "bgm.mp3").exists() and (story_dir / "bgm.mp3").stat().st_size > 0:
            args.bgm = str(story_dir / "bgm.mp3")
    else:
        director_bundle = storyboard.pop("_director_bundle", None)
        video_format = args.video_format
        video_resolution = args.resolution
        storyboard["format"] = video_format
        storyboard["resolution"] = video_resolution
        if series_root is not None:
            raw_ep_title = re.sub(r'[<>:"/\\|?*]+', "", str(storyboard.get("title") or args.theme)).strip()[:48] or "episode"
            story_dir = series_root / f"Episode {series_ep_num:02d} - {raw_ep_title}"
        else:
            story_dir = Path(args.dest).expanduser() / slugify(storyboard.get("title") or args.theme)
        story_dir.mkdir(parents=True, exist_ok=True)
        # Move staged Suno song files into story_dir and wire args.audio
        if staged_suno_dir is not None and staged_suno_dir.exists():
            for sf in staged_suno_dir.iterdir():
                target_sf = story_dir / sf.name
                shutil.move(str(sf), str(target_sf))
            try:
                staged_suno_dir.rmdir()
            except OSError:
                pass
            if (story_dir / "song.mp3").exists():
                args.audio = str(story_dir / "song.mp3")
                storyboard["suno_song"] = {
                    "file": "song.mp3",
                    "title": (song_context or {}).get("title", ""),
                    "tags": (song_context or {}).get("tags", ""),
                    "duration": (song_context or {}).get("duration", 0),
                }

        # Suno Instrumental BGM Mode (idempotent + pooled in cache/bgm/<type>/<bucket>/)
        if want_suno_bgm and not args.bgm:
            existing_bgm = story_dir / "bgm.mp3"
            if existing_bgm.exists() and existing_bgm.stat().st_size > 0:
                args.bgm = str(existing_bgm)
                print(f"  -> Reusing existing Suno instrumental BGM: {existing_bgm.name}")
            else:
                pool_dir = _bgm_pool_dir(
                    dest_root,
                    video_type=args.video_type,
                    doc_mode=args.doc_mode,
                    style=args.style,
                    theme=args.theme,
                )
                pool_mp3s = sorted(p for p in pool_dir.glob("bgm_*.mp3") if p.stat().st_size > 0) if pool_dir.exists() else []
                if len(pool_mp3s) >= max(1, int(args.bgm_pool_size)) and not args.fresh_bgm:
                    chosen_pool_bgm = random.choice(pool_mp3s)
                    shutil.copy2(chosen_pool_bgm, existing_bgm)
                    args.bgm = str(existing_bgm)
                    print(
                        f"  -> Reusing cached Suno BGM from {pool_dir.relative_to(dest_root)} "
                        f"({len(pool_mp3s)} tracks in pool): {chosen_pool_bgm.name}",
                        flush=True,
                    )
                else:
                    cfg_m_key, m_base_url, m_default_mv = suno_music.load_music_config(args.config)
                    music_api_key = args.music_api_key.strip() or cfg_m_key
                    suno_mv = args.suno_model or m_default_mv
                    gemini_key_b, _ = get_llm_keys(args.config)
                    if gemini_key_b and not args.suno_tags.strip():
                        bgm_spec = suno_music.generate_song_spec_gemini(
                            gemini_key_b,
                            f"{args.theme} | Setting: {storyboard.get('setting', '')}",
                            video_type=args.video_type,
                            language=args.language,
                            total_duration=args.total_duration,
                            instrumental=True,
                        )
                    else:
                        bgm_spec = {
                            "title": f"{storyboard.get('title', 'Story')} BGM",
                            "tags": args.suno_tags.strip() or f"{args.video_type}, cinematic instrumental BGM",
                            "prompt": args.theme,
                        }
                    try:
                        bgm_res = suno_music.generate_suno_track(
                            music_api_key,
                            prompt=bgm_spec["prompt"],
                            tags=args.suno_tags.strip() or bgm_spec["tags"],
                            title=bgm_spec["title"],
                            instrumental=True,
                            custom_mode=False,
                            mv=suno_mv,
                            base_url=m_base_url,
                            dest_dir=story_dir,
                            base_name="bgm",
                        )
                        args.bgm = str(bgm_res["path"])
                        # Save both generated takes (primary + alt) into cache/bgm/<type>/<bucket>/ for future reuse
                        pool_dir.mkdir(parents=True, exist_ok=True)
                        next_idx = len(pool_mp3s) + 1
                        for take_p in (bgm_res.get("path"), bgm_res.get("alt_path")):
                            if isinstance(take_p, Path) and take_p.exists() and take_p.stat().st_size > 0:
                                pool_dest = pool_dir / f"bgm_{next_idx:02d}.mp3"
                                shutil.copy2(take_p, pool_dest)
                                next_idx += 1
                        print(
                            f"  -> Cached BGM take(s) in {pool_dir.relative_to(dest_root)} "
                            f"({next_idx - 1}/{args.bgm_pool_size} tracks)",
                            flush=True,
                        )
                    except Exception as suno_exc:
                        fallback_bgm = next(iter(pool_mp3s), None)
                        if not fallback_bgm:
                            cache_root = dest_root / "cache" / "bgm"
                            if cache_root.exists():
                                fallback_bgm = next((p for p in cache_root.rglob("*.mp3") if p.stat().st_size > 5000), None)
                        if fallback_bgm and fallback_bgm.exists():
                            shutil.copy2(fallback_bgm, existing_bgm)
                            args.bgm = str(existing_bgm)
                            print(f"  -> [WARN] Suno BGM API failed ({suno_exc}); gracefully reused cached BGM: {fallback_bgm.name}", flush=True)
                        else:
                            print(f"  -> [WARN] Suno BGM skipped ({suno_exc}); continuing gracefully with native LTX-2.5 audio & TTS voices.", flush=True)

        # Live Google Search Fact-Check Gate for Documentaries & Tours (verifies & auto-fixes any unverified claims before TTS/images/video!)
        if args.video_type.lower().strip() in ("documentary", "tour") and not getattr(args, "raw", False):
            _fc_gemini_key, _ = get_llm_keys(args.config)
            if _fc_gemini_key:
                storyboard = fact_check_documentary_storyboard(_fc_gemini_key, storyboard, story_dir)
                scenes = storyboard["scenes"]

        sb_path = story_dir / "storyboard.json"
        sb_path.write_text(json.dumps(storyboard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        _record_used_theme(
            dest_root,
            theme=args.theme,
            title=str(storyboard.get("title") or ""),
            video_type=args.video_type,
            doc_mode=args.doc_mode,
            style=args.style,
            language=raw_languages_str or args.language,
            webseries=args.webseries,
        )
        # Persist all user CLI inputs so resuming with `--resume "<folder>"` automatically restores every setting
        run_settings = {
            "theme": args.theme,
            "webseries": args.webseries,
            "video_type": args.video_type,
            "style": args.style,
            "video_format": video_format,
            "resolution": video_resolution,
            "total_duration": args.total_duration,
            "deep_auto": bool(getattr(args, "deep_auto", False)),
            "max_duration": int(getattr(args, "max_duration", 1500) or 1500),
            "language": raw_languages_str or args.language,
            "native_script": bool(args.native_script),
            "image_backend": args.image_backend,
            "edit_backend_image": args.edit_backend_image,
            "chain_frames": bool(args.chain_frames),
            "max_chain_hops": args.max_chain_hops,
            "restore_chained_frames": bool(args.restore_chained_frames),
            "end_frames": bool(args.end_frames),
            "prepend_thumbnail": bool(args.prepend_thumbnail),
            "tight_cuts": bool(args.tight_cuts),
            "upscale": args.upscale,
            "audio": args.audio,
            "audio_start_time": args.audio_start_time,
            "bgm": args.bgm,
            "bgm_volume": args.bgm_volume,
            "suno": bool(args.suno),
            "suno_song": bool(args.suno_song),
            "suno_bgm": bool(args.suno_bgm),
            "doc_mode": args.doc_mode,
            "region": args.region,
            "continent": args.continent,
            "country": args.country,
            "city": args.city,
            "days": args.days,
            "itinerary_type": args.itinerary_type,
            "narrator": args.narrator,
            "tts_narrator": args.tts_narrator,
            "tts_dialogue": args.tts_dialogue,
            "auto_production": not bool(getattr(args, "step_by_step", False)),
            "output_mode": str(getattr(args, "output_mode", "full_motion") or "full_motion"),
            "video_backend": str(getattr(args, "video_backend", "vast_ltx25") or "vast_ltx25"),
            "total_duration": getattr(args, "total_duration", None),
            "skip_audio": bool(getattr(args, "skip_audio", False)),
            "skip_images": bool(getattr(args, "skip_images", False)),
            "skip_video": bool(getattr(args, "skip_video", False)),
            "skip_assembly": bool(getattr(args, "skip_assembly", False)),
            "loop_broadcast_sec": int(getattr(args, "loop_broadcast_sec", 0) or 0),
            "static_camera": bool(getattr(args, "static_camera", False)),
            "custom_script_file": str(getattr(args, "custom_script_file", "") or ""),
            "polish_script": bool(getattr(args, "polish_script", False)),
            "tts_voice": args.tts_voice,
            "tts_rate": args.tts_rate,
            "map_transitions": args.map_transitions,
            "map_style": args.map_style,
            "map_overlay": args.map_overlay,
            "no_env_ref": bool(args.no_env_ref),
        }
        (story_dir / "run_settings.json").write_text(json.dumps(run_settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        yt_pkg = storyboard.get("youtube_packaging")
        if isinstance(yt_pkg, dict) and yt_pkg:
            # For 9:16 Shorts / Reels, auto-append top 3 language + culture + genre trending hashtags to the Short title (<= 100 chars)
            if video_format == "short":
                _base_t = str(yt_pkg.get("title") or storyboard.get("title") or "").strip()
                if "#" not in _base_t:
                    _lang_tag = re.sub(r"[^a-zA-Z0-9]", "", str(args.language or "English").split(",")[0].strip().title())
                    _th_low = str(args.theme or "").lower()
                    _is_lip = "lip-sync" in _th_low or "lipsync" in _th_low or bool(getattr(args, "suno", False))
                    _raw_ht = [str(h).strip() for h in (yt_pkg.get("hashtags") or []) if str(h).strip().startswith("#")]
                    if _is_lip:
                        _defaults = [f"#{_lang_tag}Songs" if _lang_tag and _lang_tag != "English" else "#TrendingSong", "#LipSync", "#Shorts"]
                    elif args.webseries:
                        _defaults = [f"#{_lang_tag}Series" if _lang_tag and _lang_tag != "English" else "#NewEpisode", "#Shorts", "#Trending"]
                    else:
                        _defaults = [f"#{_lang_tag}Comedy" if _lang_tag and _lang_tag != "English" else "#Comedy", "#Shorts", "#Trending"]
                    _top3: list[str] = []
                    for _h in (_defaults[:1] + _raw_ht + _defaults[1:]):
                        if _h.lower() not in {x.lower() for x in _top3}:
                            _top3.append(_h)
                        if len(_top3) >= 3:
                            break
                    _suffix = " " + " ".join(_top3)
                    _max_base = max(20, 100 - len(_suffix))
                    yt_pkg["title"] = (_base_t[:_max_base].rstrip() + _suffix)[:100]
                    storyboard["youtube_packaging"] = yt_pkg
                    try:
                        (story_dir / "storyboard.json").write_text(json.dumps(storyboard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    except Exception:
                        pass
            tags_csv = ", ".join(str(t).strip() for t in (yt_pkg.get("tags") or []) if str(t).strip())
            hashtags_str = " ".join(str(h).strip() for h in (yt_pkg.get("hashtags") or []) if str(h).strip())
            alts = "\n".join(f"  - {a}" for a in (yt_pkg.get("alt_titles") or []) if str(a).strip())
            # Build clickable Google Maps route links + distances + verified safest-area hotels for YouTube description
            gmaps_lines: list[str] = []
            sb_stops = [
                sc.get("location")
                for sc in scenes
                if isinstance(sc.get("location"), dict) and sc["location"].get("lat") is not None and sc["location"].get("lon") is not None
            ]
            if len(sb_stops) >= 2:
                import render_map_transition as rmt_gm  # noqa: E402

                glinks = rmt_gm.build_google_maps_itinerary_links(sb_stops)
                if glinks:
                    gmaps_lines.append("\nGOOGLE MAPS ITINERARY ROUTE:")
                    for lbl, gurl in glinks:
                        gmaps_lines.append(f"  {lbl}: {gurl}")
                    gmaps_lines.append("STOPS, DISTANCES & TRANSPORT:")
                    for s_i, stp in enumerate(sb_stops):
                        d_prefix = f"Day {stp['day']} • " if stp.get("day") else ""
                        if s_i > 0:
                            km_v = rmt_gm.haversine_km(sb_stops[s_i - 1]["lat"], sb_stops[s_i - 1]["lon"], stp["lat"], stp["lon"])
                            tr_v = rmt_gm.recommend_transport(km_v, str(stp.get("transport") or ""))
                            gmaps_lines.append(f"  #{s_i + 1} {d_prefix}{stp.get('name')} ({km_v:.1f} km / {km_v * 0.621371:.1f} mi • {tr_v})")
                        else:
                            gmaps_lines.append(f"  #{s_i + 1} {d_prefix}{stp.get('name')} (Start)")
            hotels = storyboard.get("recommended_hotels")
            if isinstance(hotels, list) and hotels:
                gmaps_lines.append("\nBEST HOTELS IN SAFEST TOURIST AREAS:")
                for h in hotels:
                    if isinstance(h, dict) and h.get("name"):
                        gmaps_lines.append(
                            f"  - [{h.get('tier', 'Stay')}] {h.get('name')} ({h.get('neighborhood', '')}) — {h.get('why_safe', '')}"
                        )
            gmaps_extra = ("\n".join(gmaps_lines) + "\n") if gmaps_lines else ""

            yt_txt = (
                f"=== YOUTUBE PACKAGING ({storyboard.get('title', '')}) ===\n\n"
                f"TITLE:\n{yt_pkg.get('title', '')}\n\n"
                f"ALT TITLES:\n{alts or '  (none)'}\n\n"
                f"THUMBNAIL HOOK:\n{storyboard.get('thumbnail_hook', '')}\n\n"
                f"DESCRIPTION:\n{yt_pkg.get('description', '')}\n{gmaps_extra}\n"
                f"HASHTAGS:\n{hashtags_str}\n\n"
                f"TAGS (copy-paste into YouTube Studio):\n{tags_csv}\n\n"
                f"PINNED COMMENT:\n{yt_pkg.get('pinned_comment', '')}\n"
            )
            (story_dir / "youtube_packaging.txt").write_text(yt_txt, encoding="utf-8")
        if isinstance(director_bundle, dict):
            (story_dir / "director_bundle.json").write_text(
                json.dumps(director_bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            if director_bundle.get("screenplay"):
                (story_dir / "screenplay.md").write_text(str(director_bundle["screenplay"]) + "\n", encoding="utf-8")

    print(f"\n=== Storyboard: {storyboard.get('title')} ===")
    print(f"Saved storyboard: {sb_path}\n")
    for sc in scenes:
        print(f"  Scene {sc['scene_number']}: {sc.get('title', '')} ({sc.get('duration', args.duration)}s)")
        print(f"    {sc['prompt']}\n")

    if args.dry_run:
        print("Dry run enabled — edit storyboard.json if desired, then run:")
        print(f'  create_story.bat --storyboard-file "{sb_path}"')
        return 0

    # 0) Upfront CPU/Cloud TTS Stage (runs in parallel with any other production's GPU render!)
    # Universal Voice Rule: enable Studio Narration & Character Dialogue across ALL story/cinema/devotional/spiritual/folktales/educational types
    # (only skip for pure BGM-only relaxation/ambient or pure vocal music-video/concert tracks).
    _vtype_tts = args.video_type.lower().strip()
    _bgm_or_song_only_types = {"relaxation", "calm", "ambient", "music_video", "music", "dance", "concert", "jam_session", "psytrance"}
    use_edge_tts_global = (
        _vtype_tts not in _bgm_or_song_only_types
        and args.tts_narrator in ("gemini", "azure", "edge", "elevenlabs")
        and not args.audio
        and not bool(getattr(args, "suno_song", False))
    )
    prefetched_tts: dict[int, tuple[Path, float, str]] = {}
    active_shots_by_scene: dict[int, list[dict]] = {}
    # Load user production_overrides.json (skip_recreate tombstones + hierarchical custom slots 1.0.1 / 1.1.0)
    _prod_ov: dict[str, Any] = {"skip_recreate": {"video": [], "image": [], "audio": []}, "custom_slots": []}
    _ov_path = story_dir / "production_overrides.json"
    if _ov_path.exists():
        try:
            _loaded_ov = json.loads(_ov_path.read_text(encoding="utf-8"))
            if isinstance(_loaded_ov, dict):
                _prod_ov = _loaded_ov
        except Exception:
            pass
    _skip_map = _prod_ov.get("skip_recreate") if isinstance(_prod_ov.get("skip_recreate"), dict) else {}
    _ov_skip_audio = {int(x) for x in (_skip_map.get("audio") or []) if str(x).isdigit()}
    _ov_skip_images = {int(x) for x in (_skip_map.get("image") or []) if str(x).isdigit()}
    _ov_skip_videos = {int(x) for x in (_skip_map.get("video") or []) if str(x).isdigit()}
    if getattr(args, "skip_audio", False):
        _ov_skip_audio.update(int(s["scene_number"]) for s in scenes)
    if getattr(args, "skip_images", False):
        _ov_skip_images.update(int(s["scene_number"]) for s in scenes)
    if getattr(args, "skip_video", False):
        _ov_skip_videos.update(int(s["scene_number"]) for s in scenes)
    if _ov_skip_audio or _ov_skip_images or _ov_skip_videos:
        print(f"  [Overrides] Do-Not-Recreate tombstones active: audio={sorted(_ov_skip_audio)}, image={sorted(_ov_skip_images)}, video={sorted(_ov_skip_videos)}", flush=True)
    if use_edge_tts_global:
        import tts_narrator as tts_mod  # noqa: E402

        print(f"\n=== Preparing Studio TTS Voiceovers for {len(scenes)} scenes ({args.language}) ===", flush=True)
        dur_updated = False
        for sc_tts in scenes:
            t_num = int(sc_tts["scene_number"])
            if t_num in _ov_skip_audio:
                print(f"  -> Skipping Scene {t_num} TTS (marked 'Do Not Recreate' by user — $0 cost)", flush=True)
                continue
            t_text, _ = tts_mod.extract_and_strip_narration(sc_tts)
            if not t_text:
                continue
            t_path = story_dir / f"scene_{t_num:02d}_narration.mp3"
            existed = t_path.exists() and t_path.stat().st_size > 0
            mp3_p, narr_dur, voice_used = tts_mod.generate_narration_mp3(
                t_text,
                t_path,
                language=args.language,
                narrator=args.narrator,
                custom_voice=args.tts_voice,
                rate=args.tts_rate,
                engine=args.tts_narrator if args.tts_narrator in ("gemini", "azure", "edge", "elevenlabs") else "gemini",
            )
            if mp3_p:
                prefetched_tts[t_num] = (mp3_p, narr_dur, voice_used)
                tag_s = "Reusing" if existed else "Generated"
                print(f"  -> {tag_s} Scene {t_num} TTS ({voice_used}, {narr_dur:.1f}s): {mp3_p.name}", flush=True)
                raw_shots = sc_tts.get("shots") if isinstance(sc_tts.get("shots"), list) else []
                valid_shots = [s for s in raw_shots if isinstance(s, dict) and (s.get("prompt") or s.get("keyframe_prompt"))]
                if len(valid_shots) >= 2 and narr_dur > 7.5:
                    # Audio-driven multi-shot chapter: pick 2-3 varied shots (5-6s each) to cover continuous narration!
                    needed_n = min(len(valid_shots), max(2, int((narr_dur + 0.8 + 5.9) // 6)))
                    active_shots_by_scene[t_num] = valid_shots[:needed_n]
                    print(f"     Multi-shot chapter locked: {needed_n} visual cuts for {narr_dur:.1f}s continuous narration", flush=True)
                if args.duration is None and narr_dur > 0:
                    locked_dur = max(4, min(12, int(narr_dur + 1.0)))
                    if int(sc_tts.get("duration", 6)) != locked_dur:
                        print(f"     Pacing lock: Scene {t_num} motion duration {sc_tts.get('duration', 6)}s -> {locked_dur}s (to match {narr_dur:.1f}s narration)", flush=True)
                        sc_tts["duration"] = locked_dur
                        dur_updated = True
        if dur_updated and (story_dir / "storyboard.json").exists():
            try:
                (story_dir / "storyboard.json").write_text(json.dumps(storyboard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            except Exception:
                pass

    vtype_low = args.video_type.lower().strip()
    is_dialogue_type = vtype_low not in {"documentary", "tour", "relaxation", "calm", "ambient", "music_video", "music", "dance", "concert", "jam_session", "psytrance"}
    _default_dialogue_types = {"shortfilm", "cinema", "webseries", "skit", "devotional", "spiritual", "folktales"}
    if args.tts_dialogue is None:
        use_tts_dialogue_global = bool(is_dialogue_type and (args.webseries or vtype_low in _default_dialogue_types) and not args.audio and not bool(getattr(args, "suno_song", False)))
    else:
        use_tts_dialogue_global = bool(args.tts_dialogue and is_dialogue_type and not args.audio)

    prefetched_dialogue: dict[int, tuple[Path, float]] = {}
    if use_tts_dialogue_global:
        import tts_narrator as tts_mod  # noqa: E402

        existing_voices: dict[str, dict[str, str]] = {}
        series_bible_path: Path | None = None
        if args.webseries:
            series_slug = re.sub(r"[^a-zA-Z0-9]+", "_", args.webseries.strip().lower()).strip("_")
            cand_bible = story_dir.parent / "series_bible.json"
            if not cand_bible.exists():
                cand_bible = Path(args.dest).expanduser() / "webseries" / series_slug / "series_bible.json"
            if cand_bible.exists():
                series_bible_path = cand_bible
                try:
                    sb_data = json.loads(cand_bible.read_text(encoding="utf-8"))
                    if isinstance(sb_data.get("character_voices"), dict):
                        existing_voices.update(sb_data["character_voices"])
                except Exception:
                    pass
        if isinstance(storyboard.get("character_voices"), dict):
            existing_voices.update(storyboard["character_voices"])

        # Apply explicit character-attached voices (--char-voice Name=sample:/path or Name=azure:VoiceName)
        for cv_raw in getattr(args, "char_voice", None) or []:
            if "=" not in str(cv_raw):
                continue
            cname_cv, vspec = str(cv_raw).split("=", 1)
            cname_cv = cname_cv.strip()
            vspec = vspec.strip()
            if not cname_cv or not vspec:
                continue
            if vspec.startswith("sample:"):
                spath_cv = vspec[len("sample:"):].strip()
                existing_voices[cname_cv] = {
                    "voice": tts_mod.resolve_voice(language=args.language, narrator="auto"),
                    "voice_provider": "custom_upload",
                    "voice_sample_path": spath_cv,
                    "pitch": "+0Hz",
                    "gender": "auto",
                }
            elif vspec.startswith("azure:"):
                av_name = vspec[len("azure:"):].strip()
                if av_name and av_name.lower() != "auto":
                    existing_voices[cname_cv] = {
                        "voice": av_name,
                        "voice_provider": "azure",
                        "pitch": "+0Hz",
                        "gender": "female" if any(k in av_name.lower() for k in ("ava", "shruti", "swara", "pallavi", "sapna", "sobhana", "jenny", "aria", "sonia", "nanami", "elvira", "denise")) else "male",
                    }

        chars_list = storyboard.get("characters") if isinstance(storyboard.get("characters"), list) else []
        locked_voices = tts_mod.assign_character_voices(chars_list, language=args.language, existing_map=existing_voices)
        storyboard["character_voices"] = locked_voices
        if series_bible_path and series_bible_path.exists():
            try:
                sb_data = json.loads(series_bible_path.read_text(encoding="utf-8"))
                sb_data["character_voices"] = locked_voices
                series_bible_path.write_text(json.dumps(sb_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            except Exception:
                pass

        print(f"\n=== Studio Character Voice Lock ({args.language}) ===", flush=True)
        for cname, vcfg in locked_voices.items():
            vmode = f"custom:{Path(vcfg['voice_sample_path']).name}" if vcfg.get("voice_sample_path") else f"azure:{vcfg['voice']}"
            print(f"  -> {cname}: {vmode} (pitch={vcfg.get('pitch', '+0Hz')}, {vcfg.get('gender')})", flush=True)

        dlg_dur_updated = False
        for sc_dlg in scenes:
            d_num = int(sc_dlg["scene_number"])
            turns = tts_mod.extract_dialogue_turns(sc_dlg, chars_list)
            if not turns:
                continue
            d_path = story_dir / f"scene_{d_num:02d}_dialogue.mp3"
            existed = d_path.exists() and d_path.stat().st_size > 0
            mp3_d, d_dur = tts_mod.synthesize_scene_dialogue_mp3(
                turns,
                locked_voices,
                d_path,
                language=args.language,
                rate=args.tts_rate,
                engine=args.tts_narrator if args.tts_narrator in ("gemini", "azure", "edge", "elevenlabs") else "azure",
            )
            if mp3_d:
                prefetched_dialogue[d_num] = (mp3_d, d_dur)
                tag_d = "Reusing" if existed else "Generated"
                print(f"  -> {tag_d} Scene {d_num} dialogue ({len(turns)} turns, {d_dur:.1f}s): {mp3_d.name}", flush=True)
                if args.duration is None and d_dur > 0:
                    locked_dur = max(4, min(12, int(d_dur + 1.0)))
                    if int(sc_dlg.get("duration", 6)) != locked_dur:
                        print(f"     Pacing lock: Scene {d_num} motion duration {sc_dlg.get('duration', 6)}s -> {locked_dur}s (to match {d_dur:.1f}s dialogue)", flush=True)
                        sc_dlg["duration"] = locked_dur
                        dlg_dur_updated = True
        if (dlg_dur_updated or locked_voices) and (story_dir / "storyboard.json").exists():
            try:
                (story_dir / "storyboard.json").write_text(json.dumps(storyboard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            except Exception:
                pass

    # Guided Review Mode Checkpoint 1: pause after Pre-Production + BGM + Voices so user can review script & audio ($0 images/GPU!)
    if getattr(args, "step_by_step", False):
        _has_any_visuals = (story_dir / "thumbnail.png").exists() or bool(list(story_dir.glob("scene_*_keyframe.png")))
        if not _has_any_visuals:
            print(
                "\n[STAGE PAUSE] Pre-Production & Audio complete — review script, BGM, and voices, "
                "then click Resume to generate Visual Assets.",
                flush=True,
            )
            return 0

    # 1) Always pre-load any existing per-scene start & end keyframes already saved in story_dir
    use_end_frames = bool(args.end_frames) or any(bool(sc.get("end_keyframe_prompt")) for sc in scenes)
    scene_keyframes: dict[int, Path] = {}
    scene_end_keyframes: dict[int, Path] = {}
    for sc in scenes:
        num = int(sc["scene_number"])
        existing_kf = story_dir / f"scene_{num:02d}_keyframe.png"
        if existing_kf.exists() and existing_kf.stat().st_size > 0:
            print(f"Reusing existing keyframe -> {existing_kf.name}")
            scene_keyframes[num] = existing_kf
        existing_end_kf = story_dir / f"scene_{num:02d}_end_keyframe.png"
        if existing_end_kf.exists() and existing_end_kf.stat().st_size > 0:
            print(f"Reusing existing end keyframe -> {existing_end_kf.name}")
            scene_end_keyframes[num] = existing_end_kf

    # 2) Only generate character sheets & missing keyframes if any scene lacks a start (or end) keyframe
    missing_nums = [
        int(sc["scene_number"])
        for sc in scenes
        if (int(sc["scene_number"]) not in scene_keyframes)
        or (use_end_frames and int(sc["scene_number"]) not in scene_end_keyframes)
    ]
    missing_videos = [
        int(sc["scene_number"])
        for sc in scenes
        if not any(
            p.stat().st_size > 0 and not p.name.endswith("_pip.mp4")
            for p in story_dir.glob(f"scene_{int(sc['scene_number']):02d}_*.mp4")
        )
    ]
    # Resolve Video GPU (RTX 5090 `prod`) & dedicated Image GPU (RTX 3090 `image`, falls back to Video GPU in single-box mode)
    gemini_key, openai_key = get_llm_keys(args.config)
    fal_key, fal_zimage_model = get_fal_api_key(args.config)
    vast_video_api_url = _resolve_vast_api_url(args)
    vast_api_url = _resolve_vast_image_api_url(args, fallback_url=vast_video_api_url)
    is_split_gpu = bool(vast_api_url and vast_video_api_url and vast_api_url != vast_video_api_url)
    if is_split_gpu:
        fal_note = " | Z-Image=fal.ai (zero 3090 swap!)" if fal_key else ""
        print(f"Split-GPU Mode active: Image Box={vast_api_url} (RTX 3090) | Video Box={vast_video_api_url} (RTX 5090){fal_note}", flush=True)

    # Acquire GPU lock before Visual Assets:
    # - Split-GPU mode: acquires `.lumina_image_gpu.lock` (released as soon as images finish -> Video Box runs independently!)
    # - Single-GPU mode: acquires `.lumina_gpu_production.lock` (held across Visual Assets + Video Render)
    _lock_root = Path(os.environ.get("LUMINA_BASE_DIR", str(Path(args.dest).expanduser()))).expanduser()
    _gpu_lock_path: Path | None = None
    if is_split_gpu:
        if missing_nums:
            _gpu_lock_path = _acquire_gpu_production_lock(
                _lock_root,
                story_dir,
                str(storyboard.get("title") or story_dir.name),
                lock_name=".lumina_image_gpu.lock",
                stage_label="Visual Assets (Image GPU)",
            )
    elif missing_nums or missing_videos:
        _gpu_lock_path = _acquire_gpu_production_lock(
            _lock_root,
            story_dir,
            str(storyboard.get("title") or story_dir.name),
        )
    image_backend = args.image_backend
    ref_images: list[Path] = []
    image_timings: list[dict] = []
    img_stage_start = time.perf_counter()

    def _gen_char_sheet(cname: str, prompt_text: str, dest_p: Path, seed_val: int = 42) -> Path | None:
        # 1. Auto-reuse existing character sheet from user's Reference Library by name ($0.00, instant!)
        _cslug_ref = re.sub(r"[^a-zA-Z0-9]+", "_", str(cname or "").lower()).strip("_")
        _ref_lib_dir = Path(args.dest).expanduser() / "_reference_library"
        if _cslug_ref and len(_cslug_ref) >= 3 and _ref_lib_dir.exists():
            for _cand in sorted(_ref_lib_dir.glob("*.png")):
                if _cslug_ref in _cand.stem.lower() and _cand.stat().st_size > 2000:
                    shutil.copy2(_cand, dest_p)
                    print(f"  [Reference Library Reuse $0] Reused existing character sheet '{_cand.name}' for '{cname}' -> {dest_p.name}", flush=True)
                    return dest_p
        # 2. When fal.ai key is configured and using Z-Image, run character turnaround sheets on fal.ai (~$0.01, ~1.5s)
        # so the dedicated RTX 3090 stays 100% locked on FLUX.2-klein-4B with ZERO model switching!
        if fal_key and image_backend in {"zimage", "auto"}:
            print(f"  Generating 3-view turnaround sheet for '{cname}' on fal.ai ({fal_zimage_model}) -> {dest_p.name}", flush=True)
            fal_res = generate_image_fal_zimage(
                fal_key, prompt_text, dest_p, width=1536, height=1024, seed=seed_val, model=fal_zimage_model
            )
            if fal_res and fal_res.exists():
                if _cslug_ref and len(_cslug_ref) >= 3:
                    try:
                        _ref_lib_dir.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(fal_res, _ref_lib_dir / f"char_{_cslug_ref}_sheet.png")
                    except Exception:
                        pass
                return fal_res
        if image_backend in LOCAL_GPU_IMAGE_BACKENDS:
            if not vast_api_url:
                return None
            print(f"  Generating 3-view turnaround sheet for '{cname}' on Vast.ai GPU ({image_backend}) -> {dest_p.name}")
            return generate_image_vast_api(
                vast_api_url, image_backend, prompt_text, dest_p, width=1536, height=1024, seed=seed_val, api_key=args.api_key
            )
        res = None
        if image_backend in {"auto", "gemini"} and gemini_key:
            res = generate_character_sheet_gemini(gemini_key, cname, prompt_text, dest_p)
        if res is None and image_backend in {"auto", "openai"} and openai_key:
            res = generate_reference_image_openai(openai_key, prompt_text, dest_p)
        if res is None and image_backend == "auto" and vast_api_url:
            print(f"  Fallback: generating turnaround sheet for '{cname}' on Vast.ai GPU (flux) -> {dest_p.name}")
            res = generate_image_vast_api(
                vast_api_url, "flux", prompt_text, dest_p, width=1536, height=1024, seed=seed_val, api_key=args.api_key
            )
        return res

    if missing_nums:
        if args.image:
            ref_images.append(Path(args.image).expanduser())
        elif not args.no_auto_image and not args.no_char_sheets:
            characters = storyboard.get("characters")
            if isinstance(characters, list) and characters:
                print("\n=== Generating individual 3-view character turnaround sheets (front / 3/4 side / back) ===")
                cast_by_name = {c["name"].lower(): c["sheet_path"] for c in recurring_cast}
                for idx, ch in enumerate(characters, start=1):
                    cname = str(ch.get("name") or f"character_{idx}").strip()
                    cslug = re.sub(r"[^a-zA-Z0-9]+", "_", cname.lower()).strip("_") or f"char_{idx}"
                    sheet_path = story_dir / f"char_{idx:02d}_{cslug}_sheet.png"
                    if not sheet_path.exists() and cast_by_name:
                        matched_src = cast_by_name.get(cname.lower())
                        if not matched_src:
                            for k, src_p in cast_by_name.items():
                                if k in cname.lower() or cname.lower() in k:
                                    matched_src = src_p
                                    break
                        if matched_src and matched_src.exists():
                            shutil.copy2(matched_src, sheet_path)
                            print(f"  Reusing recurring cast sheet for '{cname}' <- {matched_src.name}")
                            ref_images.append(sheet_path)
                            continue
                    if sheet_path.exists():
                        print(f"  Reusing existing character sheet -> {sheet_path.name}")
                        ref_images.append(sheet_path)
                        continue
                    cdesc = str(ch.get("description") or "").strip()
                    t_raw = str(ch.get("turnaround_prompt") or "").strip()
                    t_prompt = f"{cname} ({cdesc}). {t_raw}".strip() if cdesc else (t_raw or cname)

                    t_img = time.perf_counter()
                    generated = _gen_char_sheet(cname, t_prompt, sheet_path, seed_val=random.randint(1, 999999))
                    img_sec = round(time.perf_counter() - t_img, 2)
                    if generated and generated.exists():
                        try:
                            _at_p = story_dir / "artifact_timings.json"
                            _at_d = json.loads(_at_p.read_text(encoding="utf-8")) if _at_p.exists() else {}
                            _at_d[generated.name] = round(float(img_sec), 1)
                            _at_p.write_text(json.dumps(_at_d, indent=2) + "\n", encoding="utf-8")
                        except Exception:
                            pass
                        print(f"  -> Done in {img_sec:.1f}s ({generated.name})")
                        image_timings.append({"kind": "character", "file": generated.name, "elapsed_sec": img_sec})
                        ref_images.append(generated)
            else:
                existing_ref = story_dir / "character_reference.png"
                if existing_ref.exists():
                    print(f"Reusing existing character reference: {existing_ref}")
                    ref_images.append(existing_ref)
                else:
                    img_prompt = (
                        storyboard.get("character_image_prompt")
                        or f"{args.style} style 16:9 widescreen still frame: {characters or args.theme}"
                    )
                    generated = _gen_char_sheet("Cast", img_prompt, existing_ref)
                    if generated and generated.exists():
                        ref_images.append(generated)

        # Generate or reuse 360-degree 4-angle Environment Set Sheets (env_01_*.png, env_02_*.png, ...)
        # Supports MULTIPLE distinct locations per story (e.g. env_01 = Vegetable Market, env_02 = Home Kitchen)
        # AND auto-matches existing webseries assets when reusing recurring locations!
        env_plate_path: Path | None = None
        env_plates_by_id: dict[str, tuple[Path, str]] = {}
        if not args.no_auto_image and not args.no_env_ref and not args.image:
            raw_envs = storyboard.get("environments")
            env_specs: list[dict] = []
            if isinstance(raw_envs, list) and raw_envs:
                for e_idx, e_item in enumerate(raw_envs[:4], start=1):
                    if not isinstance(e_item, dict):
                        continue
                    eid = str(e_item.get("id") or f"env_{e_idx:02d}").strip().lower()
                    ename = str(e_item.get("name") or f"location_{e_idx}").strip()
                    edesc = str(e_item.get("description") or "").strip()
                    eviews = e_item.get("views") if isinstance(e_item.get("views"), dict) else {}
                    if edesc:
                        env_specs.append({"id": eid, "name": ename, "description": edesc, "views": eviews})
            if not env_specs and storyboard.get("setting"):
                env_specs.append({"id": "env_01", "name": "setting", "description": str(storyboard.get("setting") or "").strip(), "views": {}})

            _, env_frame_style = _style_visual_directives(args.style)
            ew, eh = 1920, 1088
            env_aspect = "16:9 widescreen 2x2 four-panel architectural 360-degree room turnaround sheet"
            env_backend = (
                image_backend
                if "--image-backend" in sys.argv[1:]
                else ("flux" if vast_api_url else image_backend)
            )

            for e_idx, espec in enumerate(env_specs, start=1):
                eid = espec["id"]
                eslug = re.sub(r"[^a-zA-Z0-9]+", "_", espec["name"].lower()).strip("_")[:24] or "setting"
                legacy_env1 = story_dir / "env_01_setting.png"
                dest_env_plate = legacy_env1 if (e_idx == 1 and (legacy_env1.exists() or len(env_specs) == 1)) else (story_dir / f"env_{e_idx:02d}_{eslug}.png")
                cur_env_path: Path | None = None

                if e_idx == 1 and args.env_image:
                    src_env = Path(args.env_image).expanduser()
                    if src_env.exists():
                        if not dest_env_plate.exists():
                            shutil.copy2(src_env, dest_env_plate)
                        cur_env_path = dest_env_plate
                        print(f"  Reusing locked environment set plate <- {src_env.name}")
                elif series_assets_dir and series_cast_dir and (series_cast_dir / "series_bible.json").exists():
                    try:
                        bdata = json.loads((series_cast_dir / "series_bible.json").read_text(encoding="utf-8"))
                        saved_locs = list(bdata.get("locations") or [])
                        if not saved_locs and bdata.get("setting") and (series_assets_dir / "env_01_setting.png").exists():
                            saved_locs = [{"file": "env_01_setting.png", "description": str(bdata.get("setting"))}]
                        stop_w = {"with", "from", "that", "this", "warm", "bright", "natural", "light", "daylight", "morning", "modern", "clean", "soft"}
                        cur_set_words = set(re.findall(r"[a-z]{4,}", espec["description"].lower())) - stop_w
                        best_match: tuple[int, Path] | None = None
                        for loc in saved_locs:
                            lfile = series_assets_dir / str(loc.get("file") or "")
                            if not lfile.exists():
                                continue
                            lwords = set(re.findall(r"[a-z]{4,}", str(loc.get("description") or "").lower())) - stop_w
                            overlap = len(cur_set_words & lwords)
                            if overlap >= 2 and (best_match is None or overlap > best_match[0]):
                                best_match = (overlap, lfile)
                        if best_match is not None:
                            if not dest_env_plate.exists():
                                shutil.copy2(best_match[1], dest_env_plate)
                            cur_env_path = dest_env_plate
                            print(f"  Matched existing webseries location asset ({eid}) <- {best_match[1].name}")
                    except Exception:
                        pass
                elif e_idx == 1 and args.reuse_env and args.cast_dir:
                    cast_env = Path(args.cast_dir).expanduser() / "env_01_setting.png"
                    if cast_env.exists():
                        if not dest_env_plate.exists():
                            shutil.copy2(cast_env, dest_env_plate)
                        cur_env_path = dest_env_plate
                        print(f"  Reusing recurring series environment plate from --cast-dir <- {cast_env.name}")

                if cur_env_path is None:
                    if dest_env_plate.exists() and dest_env_plate.stat().st_size > 0:
                        print(f"  Reusing existing 360-degree environment sheet ({eid}) -> {dest_env_plate.name}")
                        cur_env_path = dest_env_plate
                    else:
                        env_setting_str = espec["description"]
                        eviews = espec.get("views") if isinstance(espec.get("views"), dict) else {}
                        v_front = str(eviews.get("front") or f"main front view of {espec['name']}").strip()
                        v_rev = str(eviews.get("reverse") or f"opposite 180-degree reverse wall facing the front of {espec['name']}").strip()
                        v_left = str(eviews.get("left") or f"left side wall (90 degrees) of {espec['name']}").strip()
                        v_right = str(eviews.get("right") or f"right side wall (270 degrees) of {espec['name']}").strip()
                        t_env = time.perf_counter()

                        if env_backend in LOCAL_GPU_IMAGE_BACKENDS and vast_api_url and eviews:
                            # Local GPU (Z-Image / FLUX): generate ONLY the wall angles actually used by scenes in this
                            # environment (at 1024x576, matching the 960x544 quadrant size) so we NEVER waste GPU time
                            # on unused walls while keeping 100% distinct, physically accurate walls!
                            used_angles: list[str] = []
                            for _sc_e in scenes:
                                _sc_eid = str(_sc_e.get("environment_id") or "").strip().lower()
                                if _sc_eid == eid or (e_idx == 1 and not _sc_eid):
                                    _ang = str(_sc_e.get("camera_angle") or "front").strip().lower().split()[0]
                                    if _ang not in {"front", "reverse", "left", "right"}:
                                        _ang = "front"
                                    if _ang not in used_angles:
                                        used_angles.append(_ang)
                            if not used_angles:
                                used_angles = ["front"]
                            angle_desc_map = {"front": v_front, "reverse": v_rev, "left": v_left, "right": v_right}
                            print(
                                f"\n=== Generating {len(used_angles)} needed 360-degree wall view(s) [{eid}: {espec['name']} -> {', '.join(used_angles)}] ({env_backend}) -> {dest_env_plate.name} ===",
                                flush=True,
                            )
                            views_dir = story_dir / ".env_views"
                            views_dir.mkdir(parents=True, exist_ok=True)
                            base_seed = random.randint(1000, 999999)
                            panel_paths: dict[str, Path] = {}
                            for a_idx, ang_key in enumerate(used_angles):
                                ang_desc = angle_desc_map[ang_key]
                                v_dest = views_dir / f"{dest_env_plate.stem}_{ang_key}.png"
                                wall_prompt = (
                                    f"Wide-angle 16:9 architectural real-estate listing photograph of ONE single empty unoccupied wall/direction ({ang_key} view) "
                                    f"of a {espec['name']}, furniture and architecture only, clean unobstructed foreground. Shared room palette, flooring, ceiling, and lighting: {env_setting_str}. "
                                    f"THIS {ang_key.upper()} WALL SHOWS ONLY: {ang_desc}. "
                                    f"Spacious natural room proportions, physically logical furniture placement, {env_frame_style}, crisp architectural lines, NO text or labels."
                                )
                                vg = None
                                if fal_key and env_backend in {"zimage", "auto"}:
                                    vg = generate_image_fal_zimage(
                                        fal_key, wall_prompt, v_dest, width=1024, height=576, seed=base_seed + a_idx, model=fal_zimage_model
                                    )
                                if vg is None:
                                    vg = generate_image_vast_api(
                                        vast_api_url, env_backend, wall_prompt, v_dest, width=1024, height=576, seed=base_seed + a_idx, api_key=args.api_key
                                    )
                                if vg and vg.exists():
                                    panel_paths[ang_key] = vg
                            env_gen = None
                            if len(panel_paths) == 1:
                                only_p = next(iter(panel_paths.values()))
                                shutil.copy2(only_p, dest_env_plate)
                                env_gen = dest_env_plate
                            elif len(panel_paths) > 1:
                                try:
                                    from PIL import Image

                                    canvas = Image.new("RGB", (ew, eh), (24, 24, 28))
                                    hw, hh = ew // 2, eh // 2
                                    coords = {"front": (0, 0), "reverse": (hw, 0), "left": (0, hh), "right": (hw, hh)}
                                    fallback_p = next(iter(panel_paths.values()))
                                    for ang_key, (cx, cy) in coords.items():
                                        src_p = panel_paths.get(ang_key) or fallback_p
                                        with Image.open(src_p) as pim:
                                            canvas.paste(pim.convert("RGB").resize((hw, hh), Image.LANCZOS), (cx, cy))
                                    canvas.save(dest_env_plate, format="PNG")
                                    env_gen = dest_env_plate
                                except Exception:
                                    shutil.copy2(next(iter(panel_paths.values())), dest_env_plate)
                                    env_gen = dest_env_plate
                        else:
                            # Gemini (Prod Mode) or fallback: single 2x2 360-degree sheet with explicit distinct per-panel wall briefs
                            env_prompt = (
                                f"Clean 2x2 four-angle 360-degree architectural turnaround reference sheet ({env_aspect}) "
                                f"of ONE single spacious, naturally proportioned unoccupied location ({espec['name']}). "
                                f"Shared room style, walls, flooring, and lighting: {env_setting_str}. "
                                f"Top-left panel (0° Front Wall ONLY): {v_front}. "
                                f"Top-right panel (180° Opposite Reverse Wall ONLY, facing the front wall): {v_rev}. "
                                f"Bottom-left panel (90° Left Wall ONLY): {v_left}. "
                                f"Bottom-right panel (270° Right Wall ONLY): {v_right}. "
                                f"Each of the 4 panels MUST show a DIFFERENT wall of the exact same continuous space (NEVER repeat the same wall across panels!), "
                                f"{env_frame_style}, crisp architectural lines, natural lighting, NO text or labels."
                            )
                            print(f"\n=== Generating 360-degree 4-angle environment sheet [{eid}: {espec['name']}] ({env_backend}) -> {dest_env_plate.name} ===")
                            if env_backend in LOCAL_GPU_IMAGE_BACKENDS and vast_api_url:
                                env_gen = generate_image_vast_api(
                                    vast_api_url, env_backend, env_prompt, dest_env_plate, width=ew, height=eh, seed=random.randint(1, 999999), api_key=args.api_key
                                )
                            else:
                                env_gen = _gen_char_sheet(f"Environment {espec['name']}", env_prompt, dest_env_plate, seed_val=random.randint(1, 999999))
                        env_sec = round(time.perf_counter() - t_env, 2)
                        if env_gen and env_gen.exists():
                            print(f"  -> Done in {env_sec:.1f}s ({env_gen.name})")
                            image_timings.append({"kind": "env_plate", "file": env_gen.name, "elapsed_sec": env_sec})
                            cur_env_path = env_gen

                if cur_env_path and cur_env_path.exists():
                    env_plates_by_id[eid] = (cur_env_path, espec["description"])
                    if env_plate_path is None:
                        env_plate_path = cur_env_path

        # Sync newly created cast sheets into <webseries>/cast/ and environment plates into <webseries>/assets/
        if series_cast_dir is not None and series_assets_dir is not None:
            series_cast_dir.mkdir(parents=True, exist_ok=True)
            series_assets_dir.mkdir(parents=True, exist_ok=True)
            existing_cast_stems = {p.stem.lower() for p in series_cast_dir.glob("char_*_sheet.png")}
            next_cast_idx = len(existing_cast_stems) + 1
            for sheet_p in sorted(story_dir.glob("char_*_sheet.png")):
                # Avoid colliding char_03_... with existing filenames when adding guest characters
                cname_slug = re.sub(r"^char_\d+_", "", sheet_p.stem.lower())
                already_present = any(st.endswith(f"_{cname_slug}") for st in existing_cast_stems)
                if not already_present:
                    dst_name = sheet_p.name if not (series_cast_dir / sheet_p.name).exists() else f"char_{next_cast_idx:02d}_{cname_slug}.png"
                    shutil.copy2(sheet_p, series_cast_dir / dst_name)
                    existing_cast_stems.add(Path(dst_name).stem.lower())
                    next_cast_idx += 1
            saved_env_filename: str | None = None
            if env_plate_path and env_plate_path.exists():
                existing_envs = sorted(series_assets_dir.glob("env_*.png"))
                if not existing_envs:
                    saved_env_filename = "env_01_setting.png"
                    shutil.copy2(env_plate_path, series_assets_dir / saved_env_filename)
                else:
                    # Only save a new asset file if this episode generated a brand-new location (different byte size from all saved assets)
                    cur_size = env_plate_path.stat().st_size
                    if not any(p.stat().st_size == cur_size for p in existing_envs):
                        set_slug = re.sub(r"[^a-zA-Z0-9]+", "_", str(storyboard.get("setting") or "location").lower()).strip("_")[:24] or "set"
                        saved_env_filename = f"env_{len(existing_envs) + 1:02d}_{set_slug}.png"
                        shutil.copy2(env_plate_path, series_assets_dir / saved_env_filename)
                        print(f"  Saved new location asset -> {series_assets_dir.name}/{saved_env_filename}")
            bible_p = series_cast_dir / "series_bible.json"
            if not bible_p.exists():
                bible_payload = {
                    "webseries": args.webseries,
                    "video_type": args.video_type,
                    "style": args.style,
                    "language": args.language,
                    "format": video_format,
                    "native_script": bool(args.native_script),
                    "total_duration": args.total_duration,
                    "resolution": video_resolution,
                    "image_backend": args.image_backend,
                    "edit_backend_image": args.edit_backend_image,
                    "llm_backend": args.llm_backend,
                    "llm_model": args.llm_model,
                    "setting": storyboard.get("setting", ""),
                    "locations": (
                        [{"file": saved_env_filename, "description": storyboard.get("setting", "")}]
                        if saved_env_filename
                        else []
                    ),
                    "characters": storyboard.get("characters", []),
                }
                bible_p.write_text(json.dumps(bible_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                print(f"  Saved shared series cast -> {series_cast_dir} & assets -> {series_assets_dir}")
            else:
                # Merge any brand-new guest characters AND any brand-new location assets into series_bible.json
                try:
                    bible_data = json.loads(bible_p.read_text(encoding="utf-8"))
                    known = {str(c.get("name") or "").strip().lower() for c in (bible_data.get("characters") or [])}
                    added_names: list[str] = []
                    for ch in storyboard.get("characters") or []:
                        cn = str(ch.get("name") or "").strip()
                        if cn and cn.lower() not in known:
                            bible_data.setdefault("characters", []).append(ch)
                            known.add(cn.lower())
                            added_names.append(cn)
                    changed = bool(added_names)
                    if saved_env_filename:
                        bible_data.setdefault("locations", []).append(
                            {"file": saved_env_filename, "description": storyboard.get("setting", "")}
                        )
                        changed = True
                    if changed:
                        bible_p.write_text(json.dumps(bible_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                        if added_names:
                            print(f"  Added new guest character(s) to {series_cast_dir.name}/series_bible.json: {', '.join(added_names)}")
                except Exception:
                    pass

        # Build explicit "Reference Image 1 is Name (description)" labels so multi-image editors NEVER swap male/female heads
        ref_labels: list[str] = []
        raw_chars = storyboard.get("characters")
        if isinstance(raw_chars, list):
            for ch in raw_chars:
                cname = str(ch.get("name") or "").strip()
                cdesc = str(ch.get("description") or "").strip()
                if cname:
                    ref_labels.append(f"{cname} ({cdesc})" if cdesc else cname)

        # Generate missing per-scene keyframes:
        #   - Direct prompt-only mode (--no-char-sheets): uses --image-backend (e.g. zimage) with no character sheet refs
        #   - Character-consistent edit mode (default): uses --edit-backend-image with actor turnaround sheets
        has_img_backend = bool(gemini_key or openai_key or vast_api_url or fal_key)
        if args.no_char_sheets and not args.image and not args.no_auto_image and has_img_backend:
            explicit_img_flag = "--image-backend" in sys.argv[1:]
            if getattr(args, "raw", False):
                direct_backend = image_backend if image_backend != "auto" else "zimage"
            elif image_backend == "zimage" and fal_key:
                direct_backend = "fal_zimage"
            elif image_backend and image_backend != "auto":
                direct_backend = image_backend
            elif args.studio_mode == "test":
                direct_backend = "fal_zimage" if fal_key else "zimage"
            elif gemini_key:
                # Prod mode default: Gemini 3.1 Flash Image (with automatic fal.ai fallback on 402/error)
                direct_backend = "gemini"
            elif fal_key:
                direct_backend = "fal_zimage"
            elif vast_api_url:
                # FLUX produces rich architectural, interior & scenery visuals locally
                direct_backend = "flux"
            else:
                direct_backend = "gemini" if gemini_key else "openai"
            width, height = (1088, 1920) if video_format == "short" else (1920, 1088)
            aspect_desc = "tall 9:16 vertical frame" if video_format == "short" else "16:9 widescreen frame"
            setting_str = str(storyboard.get("setting") or "").strip()
            print(f"\n=== Skipping character sheets (--no-char-sheets) — generating per-scene keyframes from prompts ({direct_backend}) ===")
            _fal_parallel_tasks: list = []
            for sc in scenes:
                num = int(sc["scene_number"])
                if num in _ov_skip_images:
                    print(f"  -> Skipping Scene {num} keyframe (marked 'Do Not Recreate' by user — $0 cost)", flush=True)
                    continue
                if num in scene_keyframes:
                    continue
                _is_doc_only = args.video_type.lower().strip() == "documentary"
                _is_doc_or_tour = args.video_type.lower().strip() in ("documentary", "tour")
                if num > 1 and args.chain_frames and not _is_doc_or_tour and (
                    bool(sc.get("continue_from_previous_frame", False))
                    or bool(sc.get("same_outfit_as_previous", True))
                ):
                    print(f"  Scene {num}: will chain from Scene {num - 1}'s last video frame at render time.")
                    continue
                kf_dest = story_dir / f"scene_{num:02d}_keyframe.png"
                kf_prompt = sc.get("keyframe_prompt") or sc["prompt"]
                outfits = str(sc.get("outfits") or "").strip()

                # Documentaries: pure observational per-shot isolation — NEVER bleed global setting
                # (e.g. canals/greenhouses/ports) or recurring presenter outfits into individual shots!
                char_descs: list[str] = []
                kf_low = kf_prompt.lower()
                _is_aerial_shot = any(k in kf_low for k in ("aerial", "drone", "helicopter", "bird's-eye", "panoramic", "skyline", "flyover"))
                if not _is_doc_only and isinstance(raw_chars, list) and not _is_aerial_shot:
                    for ch in raw_chars:
                        cn = str(ch.get("name") or "").strip()
                        cd = str(ch.get("description") or "").strip()
                        if cn and cn.lower() in kf_low:
                            char_descs.append(f"{cn} ({cd})" if cd else cn)
                    if not char_descs and not _is_doc_or_tour:
                        for ch in raw_chars:
                            cn = str(ch.get("name") or "").strip()
                            cd = str(ch.get("description") or "").strip()
                            if cn:
                                char_descs.append(f"{cn} ({cd})" if cd else cn)
                cast_line = ("Characters: " + "; ".join(char_descs) + ". ") if char_descs else ""
                outfit_line = "" if (_is_doc_only or _is_aerial_shot) else (f"Outfits: {outfits}. " if outfits else "")
                setting_line = "" if _is_doc_only else (f"Environment: {setting_str}. " if setting_str else "")
                eyeline_line = (
                    "Follow the exact natural posture, seating/standing blocking, and camera framing described in the scene "
                    "with authentic expressions and crisp sharp focus on faces. "
                    if len(char_descs) >= 2
                    else ""
                )
                _, direct_frame_style = _style_visual_directives(str(sc.get("style") or args.style))
                _is_zimage_backend = direct_backend in ("fal_zimage", "zimage")
                if _is_doc_only and str(sc.get("style") or args.style).lower().strip() in ("realistic", "default"):
                    if _is_zimage_backend:
                        # Z-Image-Turbo (CFG-free 8-step DiT): positive-only photographic descriptors, NO negative phrasing, NO Kelvin numbers
                        direct_frame_style = (
                            "National Geographic 65mm documentary photograph, crisp bright natural daylight, "
                            "true-to-life natural colors, deep cinematic contrast, razor-sharp architectural and environmental texture, "
                            "layered foreground-to-background depth, subtle 35mm film grain"
                        )
                    else:
                        direct_frame_style = (
                            "Award-winning National Geographic / BBC 65mm cinema still, ultra-rich dynamic range, "
                            "crisp bright natural white daylight (NO yellowish, amber, sepia, or golden-hour wash), "
                            "deep cinematic contrast, vibrant true-to-life color grading, razor-sharp architectural & environmental "
                            "texture, layered foreground-to-background depth, clean unobstructed hero composition, subtle film grain"
                        )
                elif _is_doc_or_tour and str(sc.get("style") or args.style).lower().strip() in ("realistic", "default"):
                    direct_frame_style = (
                        "Award-winning National Geographic / Netflix IMAX 65mm cinema still, ultra-rich dynamic range, "
                        "crisp bright neutral natural daylight, deep cinematic contrast, vibrant true-to-life color grading, "
                        "razor-sharp architectural & environmental texture, layered foreground-to-background depth, subtle film grain"
                    )
                if getattr(args, "raw", False):
                    direct_prompt = kf_prompt
                elif _is_zimage_backend:
                    # Z-Image-Turbo heavily weights the FIRST 25 tokens -> front-load kf_prompt FIRST, positive-only cues AFTER
                    direct_prompt = f"{kf_prompt.rstrip('.')}. {cast_line}{outfit_line}{setting_line}{aspect_desc}, {direct_frame_style}."
                else:
                    direct_prompt = (
                        f"Single {aspect_desc} {direct_frame_style} with "
                        f"lighting and color temperature strictly matching the scene's mood and setting, "
                        f"anatomically natural hands and grounded props, NO text or watermarks. "
                        f"{cast_line}{outfit_line}{setting_line}{eyeline_line}{kf_prompt}"
                    )

                if direct_backend == "fal_zimage" and fal_key:
                    # Collect scene + multi-shot keyframes for 8-way parallel fal.ai execution below
                    if not (kf_dest.exists() and kf_dest.stat().st_size > 0):
                        _fal_parallel_tasks.append((num, True, direct_prompt, kf_dest))
                    if num in active_shots_by_scene:
                        for sh_idx, sh_obj in enumerate(active_shots_by_scene[num][1:], start=2):
                            sh_kf_dest = story_dir / f"scene_{num:02d}_shot_{sh_idx:02d}_keyframe.png"
                            if sh_kf_dest.exists() and sh_kf_dest.stat().st_size > 0:
                                continue
                            sh_kf_raw = str(sh_obj.get("keyframe_prompt") or sh_obj.get("prompt") or kf_prompt).strip()
                            sh_direct_prompt = (
                                f"{sh_kf_raw.rstrip('.')}. {setting_line}{aspect_desc}, {direct_frame_style}."
                            )
                            _fal_parallel_tasks.append((num, False, sh_direct_prompt, sh_kf_dest))
                    continue

                t_img = time.perf_counter()
                kf: Path | None = None
                if direct_backend in LOCAL_GPU_IMAGE_BACKENDS and vast_api_url:
                    print(f"  Generating scene keyframe on Vast.ai GPU ({direct_backend}, {width}x{height}) -> {kf_dest.name}", flush=True)
                    kf = generate_image_vast_api(
                        vast_api_url,
                        direct_backend,
                        direct_prompt,
                        kf_dest,
                        ref_images=None,
                        width=width,
                        height=height,
                        seed=random.randint(1, 999999),
                        api_key=args.api_key,
                    )
                elif direct_backend == "gemini" and gemini_key:
                    kf = generate_scene_image_gemini(gemini_key, direct_prompt, kf_dest, video_format=video_format)
                    if kf is None and fal_key:
                        print(f"  -> Gemini image unavailable; falling back to fal.ai ({fal_zimage_model}) for {kf_dest.name}", flush=True)
                        _fw = min(width, 1536) if width >= height else min(width, 1024)
                        _fh = min(height, 1024) if width >= height else min(height, 1536)
                        kf = generate_image_fal_zimage(
                            fal_key, direct_prompt, kf_dest, width=_fw, height=_fh,
                            seed=random.randint(1, 999999), model=fal_zimage_model,
                        )
                elif direct_backend == "openai" and openai_key:
                    kf = generate_reference_image_openai(openai_key, direct_prompt, kf_dest)
                img_sec = round(time.perf_counter() - t_img, 2)
                if kf and kf.exists():
                    try:
                        _at_p = story_dir / "artifact_timings.json"
                        _at_d = json.loads(_at_p.read_text(encoding="utf-8")) if _at_p.exists() else {}
                        _at_d[kf.name] = round(float(img_sec), 1)
                        _at_p.write_text(json.dumps(_at_d, indent=2) + "\n", encoding="utf-8")
                    except Exception:
                        pass
                if kf and kf.exists():
                    print(f"  -> Done in {img_sec:.1f}s ({kf.name})")
                    image_timings.append({"kind": "keyframe", "file": kf.name, "elapsed_sec": img_sec})
                    scene_keyframes[num] = kf
                # Generate additional keyframes for multi-shot documentary/tour chapters (Shot 2, Shot 3...)
                if num in active_shots_by_scene:
                    for sh_idx, sh_obj in enumerate(active_shots_by_scene[num][1:], start=2):
                        sh_kf_dest = story_dir / f"scene_{num:02d}_shot_{sh_idx:02d}_keyframe.png"
                        if sh_kf_dest.exists() and sh_kf_dest.stat().st_size > 0:
                            continue
                        sh_kf_raw = str(sh_obj.get("keyframe_prompt") or sh_obj.get("prompt") or kf_prompt).strip()
                        sh_direct_prompt = (
                            f"{sh_kf_raw.rstrip('.')}. {setting_line}{aspect_desc}, {direct_frame_style}."
                            if _is_zimage_backend
                            else (
                                f"Single {aspect_desc} {direct_frame_style} with "
                                f"lighting and color temperature strictly matching the scene's mood and setting, "
                                f"anatomically natural hands and grounded props, NO text or watermarks. "
                                f"{setting_line}{sh_kf_raw}"
                            )
                        )
                        t_sh = time.perf_counter()
                        sh_kf: Path | None = None
                        if direct_backend in LOCAL_GPU_IMAGE_BACKENDS and vast_api_url:
                            sh_kf = generate_image_vast_api(
                                vast_api_url, direct_backend, sh_direct_prompt, sh_kf_dest,
                                ref_images=None, width=width, height=height,
                                seed=random.randint(1, 999999), api_key=args.api_key,
                            )
                        elif direct_backend == "gemini" and gemini_key:
                            sh_kf = generate_scene_image_gemini(gemini_key, sh_direct_prompt, sh_kf_dest, video_format=video_format)
                            if sh_kf is None and fal_key:
                                _fw = min(width, 1536) if width >= height else min(width, 1024)
                                _fh = min(height, 1024) if width >= height else min(height, 1536)
                                sh_kf = generate_image_fal_zimage(
                                    fal_key, sh_direct_prompt, sh_kf_dest, width=_fw, height=_fh,
                                    seed=random.randint(1, 999999), model=fal_zimage_model,
                                )
                        elif direct_backend == "openai" and openai_key:
                            sh_kf = generate_reference_image_openai(openai_key, sh_direct_prompt, sh_kf_dest)
                        sh_sec = round(time.perf_counter() - t_sh, 2)
                        if sh_kf and sh_kf.exists():
                            print(f"  -> Multi-shot keyframe done in {sh_sec:.1f}s ({sh_kf.name})", flush=True)
                            try:
                                _at_p = story_dir / "artifact_timings.json"
                                _at_d = json.loads(_at_p.read_text(encoding="utf-8")) if _at_p.exists() else {}
                                _at_d[sh_kf.name] = round(float(sh_sec), 1)
                                _at_p.write_text(json.dumps(_at_d, indent=2) + "\n", encoding="utf-8")
                            except Exception:
                                pass

            # Execute queued fal.ai Z-Image keyframes with 8-way concurrency
            if _fal_parallel_tasks:
                import concurrent.futures as _cf
                import threading as _th
                _fal_w = min(width, 1536) if width >= height else min(width, 1024)
                _fal_h = min(height, 1024) if width >= height else min(height, 1536)
                _at_lock = _th.Lock()
                print(
                    f"  Launching {len(_fal_parallel_tasks)} keyframes in parallel on fal.ai "
                    f"({fal_zimage_model}, {_fal_w}x{_fal_h}, concurrency=8)...",
                    flush=True,
                )

                def _run_one_fal(item):
                    sc_n, is_primary, prm, dest_p = item
                    t0_f = time.perf_counter()
                    res_p = generate_image_fal_zimage(
                        fal_key,
                        prm,
                        dest_p,
                        width=_fal_w,
                        height=_fal_h,
                        seed=random.randint(1, 999999),
                        model=fal_zimage_model,
                    )
                    if res_p is None and vast_api_url:
                        res_p = generate_image_vast_api(
                            vast_api_url,
                            "zimage",
                            prm,
                            dest_p,
                            ref_images=None,
                            width=width,
                            height=height,
                            seed=random.randint(1, 999999),
                            api_key=args.api_key,
                        )
                    el_s = round(time.perf_counter() - t0_f, 2)
                    if res_p and res_p.exists():
                        with _at_lock:
                            try:
                                _at_p = story_dir / "artifact_timings.json"
                                _at_d = json.loads(_at_p.read_text(encoding="utf-8")) if _at_p.exists() else {}
                                _at_d[res_p.name] = round(float(el_s), 1)
                                _at_p.write_text(json.dumps(_at_d, indent=2) + "\n", encoding="utf-8")
                            except Exception:
                                pass
                            image_timings.append({"kind": "keyframe", "file": res_p.name, "elapsed_sec": el_s})
                            if is_primary:
                                scene_keyframes[sc_n] = res_p
                        print(f"  -> fal.ai done in {el_s:.1f}s ({res_p.name})", flush=True)
                    return res_p

                with _cf.ThreadPoolExecutor(max_workers=8) as _pool:
                    list(_pool.map(_run_one_fal, _fal_parallel_tasks))
        elif ref_images and not args.no_auto_image and has_img_backend:
            edit_backend = args.edit_backend_image
            # Smart <=2 min vs >2 min Image-Edit Auto-Router:
            # - <= 2 min (short): Gemini / Fal (zero GPU boot wait, ~$0.16 total)
            # - > 2 min (long): Dedicated RTX 3090 / 4090 local FLUX (~$0.002/img, 20x cheaper!) when image GPU is available
            _est_dur_s = float(args.total_duration or 0) or sum(float(sc.get("duration") or 5.0) for sc in scenes)
            if edit_backend in ("auto", "") or (edit_backend == "gemini" and _est_dur_s > 120.0 and is_split_gpu and "--edit-backend-image" not in sys.argv[1:]):
                if _est_dur_s > 120.0 and is_split_gpu:
                    edit_backend = "flux"
                    print(f"  -> [Smart Image-Edit Router] Long production ({_est_dur_s:.0f}s > 2 min) -> routing to RTX 3090/4090 local FLUX (~$0.002/img).", flush=True)
                elif edit_backend in ("auto", ""):
                    edit_backend = "gemini" if gemini_key else ("flux" if is_split_gpu else "auto")
            mode_label = "start+end boundary keyframes (K0->K1->K2...)" if use_end_frames else "per-scene keyframes"
            print(f"\n=== Generating character-consistent {mode_label} (edit backend: {edit_backend}) ===")
            last_keyframe: Path | None = None
            char_keyframe_history: list[tuple[set[str], Path]] = []
            upfront_color_anchor: Path | None = None
            max_hops = int(args.max_chain_hops) if args.max_chain_hops is not None else (0 if video_format == "short" else 2)
            chain_hops = 0
            for sc in scenes:
                num = int(sc["scene_number"])
                carry_outfit = bool(sc.get("same_outfit_as_previous", num > 1))
                outfits = str(sc.get("outfits") or "").strip()

                # In --end-frames mode, Scene N (same location) starts from Scene N-1's exact end keyframe!
                if use_end_frames and num > 1 and carry_outfit and (num - 1) in scene_end_keyframes and num not in scene_keyframes:
                    scene_keyframes[num] = scene_end_keyframes[num - 1]
                    last_keyframe = scene_keyframes[num]
                    print(f"  Scene {num}: start frame linked seamlessly to Scene {num - 1} end frame -> {scene_keyframes[num].name}")

                prev_env_id = str(scenes[num - 2].get("environment_id") or "env_01").strip().lower() if num > 1 else ""
                cur_env_id = str(sc.get("environment_id") or "env_01").strip().lower()
                same_env = (num == 1) or (cur_env_id == prev_env_id)
                static_same_setup = bool(getattr(args, "static_camera", False) and same_env and carry_outfit)
                should_chain = (
                    not use_end_frames
                    and num > 1
                    and args.chain_frames
                    and carry_outfit
                    and same_env
                    and (bool(sc.get("continue_from_previous_frame", False)) or static_same_setup)
                    and (max_hops <= 0 or chain_hops < max_hops)
                )
                if num in scene_keyframes:
                    last_keyframe = scene_keyframes[num]
                    chain_hops = 0
                    if num == 1 or not carry_outfit:
                        upfront_color_anchor = scene_keyframes[num]
                elif should_chain:
                    chain_hops += 1
                    print(f"  Scene {num}: will chain from Scene {num - 1}'s ending frame at render time (hop {chain_hops}/{max_hops or '∞'}).")
                    continue
                else:
                    if not use_end_frames and num > 1 and carry_outfit and args.chain_frames and max_hops > 0 and chain_hops >= max_hops:
                        print(f"  Scene {num}: auto re-anchoring after {chain_hops} chained hops -> generating fresh crisp keyframe from cast sheets + set plate.")
                    chain_hops = 0
                    kf_dest = story_dir / f"scene_{num:02d}_keyframe.png"
                    kf_prompt = sc.get("keyframe_prompt") or sc["prompt"]

                    # Filter reference sheets to ONLY characters visible on-screen, and sort them in left-to-right / prompt order
                    scene_refs = list(ref_images)
                    scene_labels = list(ref_labels)
                    if isinstance(raw_chars, list) and len(ref_images) == len(raw_chars) and len(ref_images) > 1:
                        kf_low = kf_prompt.lower()
                        matched: list[tuple[int, Path, str]] = []
                        for r_img, r_lbl, ch in zip(ref_images, ref_labels, raw_chars):
                            cn = str(ch.get("name") or "").strip().lower()
                            if not cn:
                                continue
                            offscreen = any(
                                pat in kf_low
                                for pat in (
                                    f"{cn} not visible",
                                    f"{cn} is not visible",
                                    f"{cn} off-screen",
                                    f"{cn} is off-screen",
                                    f"{cn} off-frame",
                                    f"{cn} just off-frame",
                                    f"{cn} off frame",
                                    f"{cn} off-camera",
                                    f"{cn} off camera",
                                    f"without {cn}",
                                )
                            )
                            pos = kf_low.find(cn)
                            if not offscreen and pos != -1:
                                side_rank = 1
                                if re.search(rf"on the left[^.\n]{{0,40}}\b{re.escape(cn)}\b|\b{re.escape(cn)}\b[^.\n]{{0,25}}on the left|\b{re.escape(cn)}\s*\(left\)", kf_low):
                                    side_rank = 0
                                elif re.search(rf"on the right[^.\n]{{0,40}}\b{re.escape(cn)}\b|\b{re.escape(cn)}\b[^.\n]{{0,25}}on the right|\b{re.escape(cn)}\s*\(right\)", kf_low):
                                    side_rank = 2
                                matched.append((side_rank * 100000 + pos, r_img, r_lbl))
                        if matched:
                            matched.sort(key=lambda item: item[0])
                            scene_refs = [m[1] for m in matched]
                            scene_labels = [m[2] for m in matched]

                    # Only pass a previous keyframe that shares at least one on-screen character (prevents reverse-shot
                    # face contamination where Scene 2's solo character bleeds into Scene 3's different characters!)
                    prev_ref: Path | None = None
                    if carry_outfit:
                        cur_char_set = {lbl.lower() for lbl in scene_labels}
                        for prev_chars, prev_kf_p in reversed(char_keyframe_history):
                            if not cur_char_set or not prev_chars or (cur_char_set & prev_chars):
                                prev_ref = prev_kf_p
                                break
                        if prev_ref is None and not char_keyframe_history:
                            prev_ref = last_keyframe

                    # Zero-Cost Keyframe Deduplication Cache: if an identical (env + actors + normalized prompt)
                    # keyframe was already generated in this production, reuse it in 0.0s for $0!
                    if "_kf_prompt_cache" not in locals():
                        _kf_prompt_cache: dict[str, Path] = {}
                    _norm_kf_base = re.sub(r"\s+", " ", re.sub(r"\[[^\]]*\]", "", kf_prompt)).strip().lower()
                    _kf_cache_key = f"{cur_env_id}|{'|'.join(sorted(lbl.lower() for lbl in scene_labels))}|{_norm_kf_base}"
                    _cached_kf = _kf_prompt_cache.get(_kf_cache_key)
                    if _cached_kf and _cached_kf.exists() and _cached_kf.stat().st_size > 1000:
                        shutil.copy2(_cached_kf, kf_dest)
                        scene_keyframes[num] = kf_dest
                        last_keyframe = kf_dest
                        char_keyframe_history.append(({lbl.lower() for lbl in scene_labels}, kf_dest))
                        print(f"  [CACHE HIT — $0] Scene {num}: identical keyframe prompt -> reusing {_cached_kf.name} as {kf_dest.name}", flush=True)
                        continue

                    t_img = time.perf_counter()
                    kf = None
                    qa_note = ""
                    max_qa_attempts = 3 if (args.qa_images and gemini_key) else 1
                    for qa_try in range(1, max_qa_attempts + 1):
                        cur_prompt = f"{kf_prompt} {qa_note}".strip() if qa_note else kf_prompt
                        # Smart Auto-Escalation: if a local GPU model (flux/qwen/zimage) fails Continuity/Anatomy QA twice
                        # on a tricky shot, escalate just this 1 frame to Gemini (passing the full 360° env collage) for rock-solid lock!
                        escalate_to_gemini = (
                            qa_try == max_qa_attempts
                            and qa_try > 1
                            and edit_backend in ("flux", "qwen", "zimage")
                            and bool(gemini_key)
                        )
                        cur_edit_backend = "gemini" if escalate_to_gemini else edit_backend
                        if escalate_to_gemini:
                            print(
                                f"  [QA ESCALATE] {kf_dest.name} drifted on '{edit_backend}' after {qa_try - 1} tries "
                                "— auto-escalating this single frame to Gemini for strict face & background lock...",
                                flush=True,
                            )

                        # Resolve this scene's exact environment (multi-location aware!) + exact 360-degree camera angle quadrant
                        sc_env_id = str(sc.get("environment_id") or "").strip().lower()
                        sc_angle = str(sc.get("camera_angle") or "front").strip().lower().split()[0]
                        scene_env_sheet: Path | None = None
                        scene_env_desc = ""
                        if sc_env_id and sc_env_id in env_plates_by_id:
                            scene_env_sheet, scene_env_desc = env_plates_by_id[sc_env_id]
                        elif (num == 1 or carry_outfit) and env_plate_path:
                            scene_env_sheet = env_plate_path
                            scene_env_desc = str(storyboard.get("setting") or "").strip()

                        # UNIVERSAL ZERO-HALLUCINATION ENV SLICING:
                        # Always slice the 2x2 360-degree environment collage into 4 clean single-view angle plates
                        # (front/reverse/left/right) and pass ONLY the exact matching camera angle plate for EVERY backend
                        # (Gemini, FLUX, Qwen, OpenAI) so split-screen grids can NEVER bleed into scenes!
                        scene_env_view: Path | None = None
                        if scene_env_sheet and scene_env_sheet.exists():
                            scene_env_view = _crop_env_angle_quadrant(scene_env_sheet, sc_angle, story_dir / ".env_views")
                        # Filter `outfits` to ONLY characters actually on-screen in `scene_labels` so off-screen
                        # characters' outfit descriptions NEVER trick FLUX/Gemini into hallucinating an extra
                        # unreferenced person into a solo close-up (which caused fake faces & standing/sitting jumps!).
                        filtered_outfits = outfits
                        if outfits and isinstance(raw_chars, list) and len(raw_chars) > 1 and scene_labels:
                            on_screen_names = {
                                lbl.split("(")[0].strip().lower() for lbl in scene_labels if lbl.strip()
                            }
                            off_screen_names = [
                                str(ch.get("name") or "").strip().lower()
                                for ch in raw_chars
                                if str(ch.get("name") or "").strip().lower() not in on_screen_names
                            ]
                            if off_screen_names:
                                kept_sents = [
                                    s.strip()
                                    for s in re.split(r"(?<=[.!?])\s+", outfits)
                                    if s.strip() and not any(re.search(rf"\b{re.escape(off_n)}\b", s.lower()) for off_n in off_screen_names)
                                ]
                                filtered_outfits = " ".join(kept_sents).strip()
                            if len(scene_refs) == 1:
                                solo_name = scene_labels[0].split("(")[0].strip()
                                cur_prompt = f"SOLO SINGLE-PERSON SHOT featuring ONLY {solo_name} in frame. {cur_prompt}"

                        kf = generate_scene_keyframe(
                            gemini_key,
                            openai_key,
                            scene_refs,
                            cur_prompt,
                            kf_dest,
                            outfits=filtered_outfits,
                            prev_keyframe=prev_ref,
                            video_format=video_format,
                            image_backend=cur_edit_backend,
                            vast_api_url=vast_api_url,
                            vast_api_key=args.api_key,
                            seed=random.randint(1, 999999),
                            setting=scene_env_desc,
                            ref_labels=scene_labels,
                            style=str(sc.get("style") or args.style),
                            env_image=scene_env_view,
                        )
                        if not (kf and kf.exists()):
                            break
                        if args.qa_images and gemini_key and qa_try < max_qa_attempts:
                            qa_ok, qa_issues = validate_image_anatomy_gemini(
                                gemini_key,
                                kf,
                                char_refs=scene_refs,
                                env_ref=scene_env_view,
                                scene_summary=f"{sc.get('title', '')}: {kf_prompt}",
                            )
                            if qa_ok:
                                print(f"  [QA PASS] {kf.name} anatomy & continuity verified clean.", flush=True)
                                break
                            issue_str = "; ".join(qa_issues) or "anatomy/continuity defect"
                            print(
                                f"  [QA REJECT] {kf.name} failed QA ({issue_str}) "
                                f"— auto-regenerating ({qa_try + 1}/{max_qa_attempts})...",
                                flush=True,
                            )
                            qa_note = (
                                f"CRITICAL QA FIX (fix these exact issues: {issue_str}): strictly match the reference character faces, "
                                "keep ONE unified single-frame photograph matching the target environment (NO 2x2 grid, NO wrong location, ZERO floating text or watermarks), "
                                "enforce strictly accurate human anatomy with EXACTLY two arms and two natural 5-finger hands per person, "
                                "and if holding a microphone keep it cleanly below the chin with zero mouth-to-mic merging."
                            )
                        else:
                            break
                    img_sec = round(time.perf_counter() - t_img, 2)
                    if kf and kf.exists():
                        try:
                            _at_p = story_dir / "artifact_timings.json"
                            _at_d = json.loads(_at_p.read_text(encoding="utf-8")) if _at_p.exists() else {}
                            _at_d[kf.name] = round(float(img_sec), 1)
                            _at_p.write_text(json.dumps(_at_d, indent=2) + "\n", encoding="utf-8")
                        except Exception:
                            pass
                        if num == 1 or not carry_outfit:
                            upfront_color_anchor = kf
                        elif upfront_color_anchor:
                            _match_color_balance(kf, upfront_color_anchor)
                        print(f"  -> Done in {img_sec:.1f}s ({kf.name})")
                        image_timings.append({"kind": "keyframe", "file": kf.name, "elapsed_sec": img_sec})
                        scene_keyframes[num] = kf
                        last_keyframe = kf
                        char_keyframe_history.append(({lbl.lower() for lbl in scene_labels}, kf))
                        if "_kf_prompt_cache" in locals() and "_kf_cache_key" in locals():
                            _kf_prompt_cache[_kf_cache_key] = kf
                    else:
                        scene_keyframes[num] = ref_images[0]

                # Generate ending keyframe (KN) when --end-frames is active
                if use_end_frames and num not in scene_end_keyframes:
                    end_kf_prompt = str(sc.get("end_keyframe_prompt") or sc.get("keyframe_prompt") or sc["prompt"]).strip()
                    end_kf_dest = story_dir / f"scene_{num:02d}_end_keyframe.png"
                    end_refs = list(ref_images)
                    end_labels = list(ref_labels)
                    if isinstance(raw_chars, list) and len(ref_images) == len(raw_chars) and len(ref_images) > 1:
                        ekf_low = end_kf_prompt.lower()
                        e_matched: list[tuple[int, Path, str]] = []
                        for r_img, r_lbl, ch in zip(ref_images, ref_labels, raw_chars):
                            cn = str(ch.get("name") or "").strip().lower()
                            if not cn:
                                continue
                            pos = ekf_low.find(cn)
                            if pos != -1:
                                side_rank = 1
                                if re.search(rf"on the left[^.\n]{{0,40}}\b{re.escape(cn)}\b|\b{re.escape(cn)}\b[^.\n]{{0,25}}on the left|\b{re.escape(cn)}\s*\(left\)", ekf_low):
                                    side_rank = 0
                                elif re.search(rf"on the right[^.\n]{{0,40}}\b{re.escape(cn)}\b|\b{re.escape(cn)}\b[^.\n]{{0,25}}on the right|\b{re.escape(cn)}\s*\(right\)", ekf_low):
                                    side_rank = 2
                                e_matched.append((side_rank * 100000 + pos, r_img, r_lbl))
                        if e_matched:
                            e_matched.sort(key=lambda item: item[0])
                            end_refs = [m[1] for m in e_matched]
                            end_labels = [m[2] for m in e_matched]

                    t_eimg = time.perf_counter()
                    start_anchor_note = (
                        "EXACT LAYOUT LOCK: Keep the EXACT same table position (in front or behind), furniture placement, "
                        "camera angle, shot scale, and background from the LAST attached reference image (the start frame "
                        "of this exact shot) — NEVER teleport the table or move furniture; ONLY adjust the characters' "
                        "expressions and subtle hand/arm gestures to reach this ending beat: "
                    )
                    ekf = generate_scene_keyframe(
                        gemini_key,
                        openai_key,
                        end_refs,
                        f"{start_anchor_note}{end_kf_prompt}",
                        end_kf_dest,
                        outfits=outfits,
                        prev_keyframe=scene_keyframes.get(num),
                        video_format=video_format,
                        image_backend=edit_backend,
                        vast_api_url=vast_api_url,
                        vast_api_key=args.api_key,
                        seed=random.randint(1, 999999),
                        setting=str(storyboard.get("setting") or "").strip(),
                        ref_labels=end_labels,
                        style=str(sc.get("style") or args.style),
                        anchor_prev_for_flux=True,
                    )
                    e_sec = round(time.perf_counter() - t_eimg, 2)
                    if ekf and ekf.exists():
                        if upfront_color_anchor and _match_color_balance(ekf, upfront_color_anchor):
                            print(f"  -> Color-matched {ekf.name} white balance to {upfront_color_anchor.name}")
                        print(f"  -> Done in {e_sec:.1f}s ({ekf.name})")
                        image_timings.append({"kind": "end_kf", "file": ekf.name, "elapsed_sec": e_sec})
                        scene_end_keyframes[num] = ekf
                        last_keyframe = ekf
        elif ref_images:
            for sc in scenes:
                num = int(sc["scene_number"])
                if num not in scene_keyframes and (num == 1 or args.image_all):
                    scene_keyframes[num] = ref_images[0]

    if not args.no_auto_image and not scene_keyframes:
        print(
            "\nError: No character sheets or scene keyframes were generated (check Gemini/OpenAI image API errors above).\n"
            "Aborting before video rendering so GPU credits are not wasted on text-only scenes.\n"
            "Pass --no-auto-image if you intentionally want text-only video generation.",
            file=sys.stderr,
        )
        return 1

    if image_timings:
        total_img_sec = round(time.perf_counter() - img_stage_start, 2)
        print("\n--- Image Generation Timing ---")
        for it in image_timings:
            print(f"  [{it['kind']:<9}] {it['file']:<36} {it['elapsed_sec']:>6.1f}s")
        print(f"  Total image time ({len(image_timings)} images): {total_img_sec:.1f}s ({total_img_sec/60:.1f} min)")

    # Generate Shorts/Reels thumbnail.png with native-script curiosity hook burned onto Scene 1 keyframe
    if not args.no_thumbnail and 1 in scene_keyframes and scene_keyframes[1].exists():
        hook_txt = (args.thumbnail_text or str(storyboard.get("thumbnail_hook") or "")).strip()
        if not hook_txt:
            # Fallback for older storyboards without `thumbnail_hook`: use Scene 1's first spoken line or story title
            s1_prompt = str(scenes[0].get("prompt") or "")
            q_match = re.search(r"['\"]([^'\"]{4,90})['\"]", s1_prompt)
            hook_txt = q_match.group(1).strip() if q_match else str(storyboard.get("title") or "").strip()
        thumb_path = story_dir / "thumbnail.png"
        if hook_txt and (not thumb_path.exists() or args.thumbnail_text):
            try:
                from render_thumbnail import render_thumbnail as _render_thumb

                if _render_thumb(scene_keyframes[1], hook_txt, thumb_path, position="bottom"):
                    print(f"Generated thumbnail with hook -> {thumb_path.name} ({hook_txt})")
            except Exception as exc:
                print(f"Note: thumbnail generation skipped ({exc})", file=sys.stderr)

    if args.keyframes_only:
        print(f"\nKeyframes generated in: {story_dir}")
        print("Inspect the keyframes, then render the videos with:")
        print(f'  create_story.bat --storyboard-file "{sb_path}"')
        return 0

    client_script = PROJECT_ROOT / "api" / "test_api_client.py"
    scene_mp4s: list[Path] = []
    timings: list[dict] = []
    overall_start = time.perf_counter()
    audio_offset = float(args.audio_start_time)

    ssh_alias = f"vast-video-{args.env}"
    last_rendered_mp4: Path | None = None
    scene_color_anchor: Path | None = None
    # Collect original plain-clothing actor turnaround sheets in story_dir for identity-restored last-frame chaining
    actor_sheets = sorted(story_dir.glob("char_*_sheet.png"))
    if not actor_sheets and (story_dir / "character_reference.png").exists():
        actor_sheets = [story_dir / "character_reference.png"]
    if not actor_sheets and ref_images:
        actor_sheets = list(ref_images)

    # (Upfront TTS narrations & character dialogues already completed in parallel before acquiring the GPU lock.)
    # In Split-GPU mode: release the Image GPU lock now so another production can immediately build images on the 3090,
    # and acquire the dedicated Video GPU lock on the RTX 5090!
    if is_split_gpu:
        _release_gpu_production_lock(_gpu_lock_path)
        _gpu_lock_path = None
        if missing_videos:
            _gpu_lock_path = _acquire_gpu_production_lock(
                _lock_root,
                story_dir,
                str(storyboard.get("title") or story_dir.name),
                lock_name=".lumina_video_gpu.lock",
                stage_label="Video Render (RTX 5090)",
            )

    # Guided Review Mode Checkpoint 2: pause after Visual Assets so user can review/edit images BEFORE billing GPU!
    if getattr(args, "step_by_step", False) and missing_videos:
        _existing_mp4s = [p for p in story_dir.glob("scene_*.mp4") if p.stat().st_size > 0]
        if image_timings and not _existing_mp4s:
            _release_gpu_production_lock(_gpu_lock_path)
            _gpu_lock_path = None
            print(
                "\n[STAGE PAUSE] Visual Assets complete — review cast, keyframes, and thumbnail, "
                "then click Resume to start Motion Video Render on GPU.",
                flush=True,
            )
            return 0

    # Zero-GPU Fast-Track for Static Image + VFX / Static + VFX + Lyrics / Audio + Lyrics modes ($0 GPU!)
    eff_output_mode = str(getattr(args, "output_mode", "full_motion") or "full_motion").strip().lower()
    if eff_output_mode in ("static_vfx", "static_slideshow", "static_vfx_lyrics", "audio_lyrics"):
        _release_gpu_production_lock(_gpu_lock_path)
        _gpu_lock_path = None
        cand_audio: Path | None = None
        for ap in (
            Path(args.audio).expanduser() if args.audio else None,
            story_dir / "song.mp3",
            story_dir / "bgm.mp3",
            next(iter(sorted(story_dir.glob("scene_*_dialogue.mp3"))), None),
            next(iter(sorted(story_dir.glob("scene_*_narration*.mp3"))), None),
        ):
            if ap and ap.exists() and ap.stat().st_size > 200:
                cand_audio = ap
                break
        if cand_audio:
            art_list = [p for p in sorted(story_dir.glob("scene_*_keyframe.png")) if p.exists()]
            for extra_art in (story_dir / "thumbnail.png", story_dir / "env_01_setting.png"):
                if extra_art.exists() and extra_art not in art_list:
                    art_list.append(extra_art)
            out_final = story_dir / "final_story.mp4"
            print(f"\n=== [$0 GPU Fast-Track] Rendering '{eff_output_mode}' -> {out_final.name} (audio={cand_audio.name}) ===", flush=True)
            t_zg = time.perf_counter()
            if _render_zero_gpu_static_or_lyric_video(
                story_dir,
                storyboard,
                cand_audio,
                art_list,
                out_final,
                mode=eff_output_mode,
                video_format=video_format,
                language=str(args.language or "English"),
                resolution=str(getattr(args, "resolution", "1080p") or "1080p"),
                target_duration=float(args.total_duration) if getattr(args, "total_duration", None) else None,
            ):
                print(f"  -> [$0 GPU Fast-Track] Completed {out_final.name} + final_audio.mp3 in {time.perf_counter() - t_zg:.1f}s!", flush=True)
                return 0

    # Parallel GPU Provisioning gate: ONLY hold right here before Motion Video Render if GPU is still booting!
    _gpu_wait_file = os.environ.get("GPU_PROVISION_WAIT_FILE", "").strip()
    if missing_videos and _gpu_wait_file:
        _wf = Path(_gpu_wait_file)
        if not _wf.exists():
            print("[MOTION HOLD] Waiting for parallel cloud GPU provisioning to finish before Motion Video Render...", flush=True)
        while not _wf.exists():
            time.sleep(3.0)
        try:
            _wdata = json.loads(_wf.read_text(encoding="utf-8"))
        except Exception:
            _wdata = {"status": "ready"}
        if str(_wdata.get("status") or "").lower() == "failed":
            raise RuntimeError(f"GPU provisioning failed before Motion Render: {_wdata.get('error', 'unknown error')}")
        print("[MOTION RESUME] Cloud GPU READY — refreshing Vast.ai endpoint and starting Motion Video Render!", flush=True)
        vast_video_api_url = _resolve_vast_api_url(args)
        if not is_split_gpu:
            vast_api_url = vast_video_api_url

    for sc in scenes:
        num = int(sc["scene_number"])
        title = sc.get("title", f"Scene {num}")
        if num in _ov_skip_videos:
            print(f"\nSkipping Scene {num}/{len(scenes)}: {title} (marked 'Do Not Recreate' by user — $0 GPU cost)", flush=True)
            continue
        raw_dur = args.duration if args.duration is not None else int(sc.get("duration", 6))
        # Auto-bump duration if dialogue word count would cause rushed speech or mid-word cutoffs (~2 words/sec + 2s buffer)
        prompt = sc["prompt"]
        # Strip accidental LLM meta-labels & negative audio tokens that activate singing/shouting under CFG=1 distilled LTX-2.5
        prompt = re.sub(r"\bLTX-2\.5\s+audio\b", "Spoken dialogue", prompt, flags=re.IGNORECASE)
        if args.video_type.lower().strip() not in {"music_video", "dance", "concert", "jam_session", "devotional", "documentary"} and not args.audio:
            prompt = re.sub(r",?\s*\b(?:NOT|NO|NEVER)\s+(?:singing|singing melody|singing vocals|shouting|yelling|background music)\b", "", prompt, flags=re.IGNORECASE)
            if "everyday spoken conversation" not in prompt.lower():
                prompt = prompt.rstrip() + " Casual everyday spoken conversation, quiet natural room ambience."
        foley_sfx = str(sc.get("foley_sfx") or "").strip()
        if foley_sfx and not args.audio and foley_sfx.lower()[:25] not in prompt.lower():
            prompt = prompt.rstrip() + f" Crisp realistic synchronized foley sound effects: {foley_sfx}."
        use_edge_tts = use_edge_tts_global
        scene_narration_mp3: Path | None = None
        if use_edge_tts:
            import tts_narrator as tts_mod  # noqa: E402

            _, clean_visual_prompt = tts_mod.extract_and_strip_narration(sc)
            prompt = clean_visual_prompt
            if foley_sfx and foley_sfx.lower()[:25] not in prompt.lower():
                prompt = prompt.rstrip() + f" Crisp realistic synchronized foley sound effects: {foley_sfx}."
            if num in prefetched_tts:
                mp3_p, narr_dur, voice_used = prefetched_tts[num]
                scene_narration_mp3 = mp3_p
                if args.duration is None and narr_dur > 0:
                    min_narr_dur = int(narr_dur + 1.0)
                    if min_narr_dur > raw_dur:
                        print(f"  Narration pacing: bumping Scene {num} duration {raw_dur}s -> {min(12, min_narr_dur)}s to fit studio voiceover.")
                        raw_dur = min(12, min_narr_dur)
        elif args.video_type.lower().strip() in ("documentary", "tour") and args.tts_narrator == "ltx" and args.narrator in ("male", "female") and not args.audio:
            narr_lang = args.language.strip() or "English"
            if f"{args.narrator} documentary" not in prompt.lower() and f"{args.narrator} voiceover" not in prompt.lower():
                prompt = prompt.rstrip() + f" Consistent {narr_lang} {args.narrator} documentary voiceover narrator."
        if args.bgm and "quiet natural room ambience" not in prompt.lower() and not foley_sfx:
            prompt = prompt.rstrip() + " Clean spoken speech and quiet natural room ambience."
        # Ignore mid-word English apostrophes like "Deepthi's" so stage directions are NEVER counted as spoken words!
        quoted_chunks = [m[1] for m in re.findall(r"(?:^|[\s:(])(['\"])([^'\"]{4,})\1", prompt)]
        spoken_words = sum(len(chunk.split()) for chunk in quoted_chunks)
        if args.duration is None and not args.audio and spoken_words >= 7:
            # ~2.0 words/sec + 1s reaction buffer: avoids clipping without inflating 6s clips into dead-air padding
            min_speech_dur = int(spoken_words / 2.0) + 1
            if min_speech_dur > raw_dur:
                print(f"  Pacing guard: bumping Scene {num} duration {raw_dur}s -> {min(12, min_speech_dur)}s for {spoken_words} spoken words.")
                raw_dur = min_speech_dur
        dur = max(1, min(12, raw_dur))
        expected_name = story_dir / f"scene_{num:02d}_{re.sub(r'[^a-zA-Z0-9]+', '_', title.lower()).strip('_')}.mp4"
        if expected_name.exists() and expected_name.stat().st_size > 0:
            print(f"\nSkipping Scene {num}/{len(scenes)} (already rendered): {expected_name.name}")
            scene_mp4s.append(expected_name)
            last_rendered_mp4 = expected_name
            existing_kf_p = scene_keyframes.get(num)
            if existing_kf_p and (num == 1 or not bool(sc.get("same_outfit_as_previous", True))):
                scene_color_anchor = existing_kf_p
            timings.append({"scene": num, "title": title, "file": expected_name.name, "duration_sec": dur, "total_sec": 0.0})
            continue

        scene_img = scene_keyframes.get(num)
        scene_end_img = scene_end_keyframes.get(num)
        if use_end_frames and num > 1 and bool(sc.get("same_outfit_as_previous", True)) and (num - 1) in scene_end_keyframes:
            scene_img = scene_end_keyframes[num - 1]
        if scene_img and (num == 1 or not bool(sc.get("same_outfit_as_previous", True))):
            scene_color_anchor = scene_img
        exact_continue = bool(sc.get("continue_from_previous_frame", False))
        _r_prev_env = str(scenes[num - 2].get("environment_id") or "env_01").strip().lower() if num > 1 else ""
        _r_cur_env = str(sc.get("environment_id") or "env_01").strip().lower()
        chain_continue = bool(
            args.chain_frames
            and num > 1
            and bool(sc.get("same_outfit_as_previous", True))
            and (_r_cur_env == _r_prev_env)
            and exact_continue
        )
        if not use_end_frames and num > 1 and (exact_continue or chain_continue) and last_rendered_mp4 is not None and (scene_img is None or exact_continue):
            raw_lf = story_dir / f"scene_{num - 1:02d}_end_raw.png"
            print(f"\nPreparing Scene {num}/{len(scenes)} ({title}): extracting ending frame from {last_rendered_mp4.name} -> {raw_lf.name}")
            extracted = extract_last_frame(last_rendered_mp4, raw_lf, ssh_alias=ssh_alias)
            if not extracted and raw_lf.exists() and raw_lf.stat().st_size > 0:
                print(f"  Warning: live last-frame extraction failed; reusing existing {raw_lf.name}")
                extracted = raw_lf
            if not extracted and scene_color_anchor and scene_color_anchor.exists():
                print(f"  Warning: last-frame extraction failed; falling back to {scene_color_anchor.name} (never rendering text-only!).")
                scene_img = scene_color_anchor
            if extracted:
                if args.qa_images and gemini_key and actor_sheets and not args.no_auto_image:
                    ext_ok, ext_issues = validate_image_anatomy_gemini(gemini_key, extracted)
                    if not ext_ok:
                        print(
                            f"  [QA REJECT] {extracted.name} has anatomy defect ({'; '.join(ext_issues) or 'duplicate limb'}) "
                            f"— rebuilding clean Scene {num} keyframe instead of propagating defect into motion!",
                            flush=True,
                        )
                        rebuilt_dest = story_dir / f"scene_{num:02d}_keyframe.png"
                        rebuilt_kf = generate_scene_keyframe(
                            gemini_key,
                            openai_key,
                            actor_sheets,
                            f"{str(sc.get('keyframe_prompt') or sc['prompt']).strip()} CRITICAL ANATOMY FIX: strictly exactly two arms and two hands per person, ZERO extra hands or duplicate limbs.",
                            rebuilt_dest,
                            outfits=str(sc.get("outfits") or "").strip(),
                            prev_keyframe=scene_color_anchor,
                            video_format=video_format,
                            image_backend=args.edit_backend_image,
                            vast_api_url=vast_api_url,
                            vast_api_key=args.api_key,
                            seed=random.randint(1, 999999),
                            setting=str(storyboard.get("setting") or "").strip(),
                            style=str(sc.get("style") or args.style),
                        )
                        if rebuilt_kf and rebuilt_kf.exists():
                            extracted = rebuilt_kf
                            print(f"  -> Rebuilt clean anatomy-verified keyframe: {rebuilt_kf.name}", flush=True)
                scene_img = extracted
                chained_kf = story_dir / (
                    f"scene_{num:02d}_lastframe_restored.png" if exact_continue else f"scene_{num:02d}_keyframe.png"
                )
                if chained_kf.exists() and chained_kf.stat().st_size > 0 and args.restore_chained_frames:
                    scene_img = chained_kf
                    print(f"  Reusing chained keyframe -> {chained_kf.name}")
                elif args.restore_chained_frames and not args.no_auto_image:
                    w_lf, h_lf = (1088, 1920) if video_format == "short" else (1920, 1088)
                    outfits = str(sc.get("outfits") or "").strip()
                    kf_prompt = str(sc.get("keyframe_prompt") or sc["prompt"]).strip()
                    chain_mood = f"{storyboard.get('setting', '')} {kf_prompt}".lower()
                    chain_is_dark = any(
                        k in chain_mood
                        for k in ("night", "midnight", "sunset", "sunrise", "golden hour", "candle", "neon", "moonlight", "dimly lit", "evening lamp")
                    )
                    chain_light_cue = (
                        "matching the exact lighting and color temperature of Reference Image 2"
                        if chain_is_dark
                        else "clean, bright, crisp natural white daylight matching Reference Image 2 (accurate neutral 5500K white balance, NO yellow, amber, or golden glow shift)"
                    )
                    _, chain_frame_style = _style_visual_directives(str(sc.get("style") or args.style))
                    setting_lock = str(storyboard.get("setting") or "").strip()

                    # IMPORTANT: Put `extracted` FIRST (Reference Image 1 = base canvas/pose for FLUX!) and
                    # `scene_color_anchor` SECOND (Reference Image 2 = crisp faces, complete outfits, sleeve lengths & room!)
                    use_anchor_pair = bool(scene_color_anchor and scene_color_anchor.exists())
                    if use_anchor_pair:
                        chain_refs = [extracted, scene_color_anchor]  # type: ignore[list-item]
                        chain_desc = f"{last_rendered_mp4.name} last frame (Ref 1: exact pose) + {scene_color_anchor.name} (Ref 2: faces/outfits)"
                        chain_prompt = (
                            "Reference Image 1 is the EXACT base video frame to preserve: keep its EXACT camera angle, "
                            "camera distance, shot scale (DO NOT zoom in, zoom out, or crop), body poses, arm/hand "
                            "positions, held props, and facial expressions — DO NOT copy the standing pose from Reference Image 2! "
                            "Reference Image 2 is ONLY the crisp identity and wardrobe reference showing each character's "
                            "exact face, hair, COMPLETE outfit (exact sleeve lengths, fabric, embroidery, colors, watch, "
                            "earrings, bangles), and real room background. "
                            f"Edit Reference Image 1 ONLY to restore crisp full-resolution {chain_frame_style} sharpness, "
                            "exact faces from Reference Image 2, and COMPLETE outfits from Reference Image 2 (strictly keep "
                            "exact sleeve lengths, embroidery, colors, watch, and jewelry — NEVER turn sleeved kurtis/shirts "
                            "sleeveless or drop accessories even if partially cropped in Reference Image 1!). "
                            f"Environment: {setting_lock or 'matching Reference Image 1 and 2'}. "
                            f"Outfits: {outfits or 'identical to Reference Image 2'}. {chain_light_cue}. "
                            "NO pose change from Reference Image 1, NO extra limbs/hands, NO plastic blur."
                        )
                    else:
                        raw_chars_list = storyboard.get("characters") if isinstance(storyboard.get("characters"), list) else []
                        label_parts = []
                        for idx_c, ch in enumerate(raw_chars_list[: len(actor_sheets)], start=1):
                            cn = str(ch.get("name") or "").strip()
                            cd = str(ch.get("description") or "").strip()
                            if cn:
                                label_parts.append(f"Reference Image {idx_c} is {cn} ({cd})." if cd else f"Reference Image {idx_c} is {cn}.")
                        label_parts.append(
                            f"Reference Image {len(actor_sheets) + 1} is the exact last video frame from the previous shot."
                        )
                        mapping_prefix = " ".join(label_parts) + " "
                        bg_lock_note = (
                            f"CRITICAL BACKGROUND LOCK: Strictly keep the EXACT real environment/background from the LAST "
                            f"attached video frame ({setting_lock}) — COMPLETELY IGNORE the plain gray/white studio wall "
                            f"of the earlier character turnaround reference sheets! "
                            if setting_lock
                            else "CRITICAL BACKGROUND LOCK: Strictly keep the EXACT real environment/background from the LAST attached video frame — COMPLETELY IGNORE the plain gray/white studio wall of the earlier character turnaround reference sheets! "
                        )
                        chain_refs = actor_sheets + [extracted]
                        chain_desc = f"{last_rendered_mp4.name} last frame + {len(actor_sheets)} actor sheet(s)"
                        chain_prompt = (
                            f"{mapping_prefix}"
                            f"{bg_lock_note}"
                            "IDENTITY-RESTORATION CONTINUATION FRAME: Keep the EXACT camera angle, camera distance, shot scale "
                            "(DO NOT zoom in, zoom out, or crop), framing, body poses, "
                            "arm and hand positions, props, outfits, room background, and lighting from the LAST attached "
                            f"video frame — DO NOT move any arms, hands, cups, or furniture! Restore crisp {chain_frame_style} "
                            "quality and 100% exact facial likeness from the earlier character "
                            f"reference sheet(s) (NEVER swap heads or faces). Outfits: {outfits or 'unchanged'}. "
                            f"{chain_light_cue}. NO pose change, NO new hands/props, NO background change."
                        )

                    edit_be = "flux" if args.edit_backend_image == "zimage" else args.edit_backend_image
                    restored = None
                    t_cf = time.perf_counter()
                    if edit_be in LOCAL_GPU_IMAGE_BACKENDS and vast_api_url:
                        print(f"  Restoring Scene {num} chained keyframe from {chain_desc} ({edit_be}) -> {chained_kf.name}")
                        restored = generate_image_vast_api(
                            vast_api_url,
                            edit_be,
                            chain_prompt,
                            chained_kf,
                            ref_images=chain_refs,
                            width=w_lf,
                            height=h_lf,
                            seed=random.randint(1, 999999),
                            api_key=args.api_key,
                        )
                    elif gemini_key:
                        restored = edit_scene_keyframe_gemini(
                            gemini_key, chain_refs[:-1], chain_prompt, chained_kf, outfits=outfits, prev_keyframe=extracted, video_format=video_format
                        )
                    elif openai_key:
                        restored = edit_scene_keyframe_openai(
                            openai_key, chain_refs[:-1], chain_prompt, chained_kf, outfits=outfits, prev_keyframe=extracted, video_format=video_format
                        )
                    cf_sec = round(time.perf_counter() - t_cf, 2)
                    if restored and restored.exists():
                        if scene_color_anchor and _match_color_balance(restored, scene_color_anchor):
                            print(f"  -> Color-matched {restored.name} white balance to {scene_color_anchor.name}")
                        scene_img = restored
                        print(f"  -> Chained keyframe done in {cf_sec:.1f}s ({restored.name})")
                    else:
                        print(f"  Chaining Scene {num} from raw last frame -> {extracted.name}")
                else:
                    print(f"  Chaining Scene {num} from exact last frame of {last_rendered_mp4.name} -> {extracted.name}")
        style = "none" if scene_img is not None else sc.get("style", args.style)
        scene_audio_start = audio_offset
        # Note: audio_offset is advanced AFTER rendering by the ACTUAL rendered MP4 video duration
        # (probed via ffprobe) so LTX-2.5's 8k+1 frame quantization NEVER accumulates 292ms/scene lip-sync drift!

        # Option 1: Multi-Shot Chapter / Stop Rendering (2-3 varied 5-6s cuts stitched under 1 continuous narration!)
        chapter_shots = active_shots_by_scene.get(num) if (use_edge_tts and not args.audio) else None
        if chapter_shots and len(chapter_shots) >= 2:
            narr_len = prefetched_tts[num][1] if num in prefetched_tts else float(dur)
            per_shot_dur = max(4, min(8, int(round((narr_len + 0.7) / len(chapter_shots)))))
            shot_mp4s: list[Path] = []
            t_chap = time.perf_counter()
            print(f"\n==================================================================")
            print(f"Rendering Multi-Shot Scene {num}/{len(scenes)}: {title} ({len(chapter_shots)} cuts x {per_shot_dur}s for {narr_len:.1f}s narration)")
            print(f"==================================================================", flush=True)
            for sh_i, sh_obj in enumerate(chapter_shots, start=1):
                sh_mp4 = story_dir / f"scene_{num:02d}_shot_{sh_i:02d}.mp4"
                if sh_mp4.exists() and sh_mp4.stat().st_size > 0:
                    print(f"  Skipping existing Shot {sh_i}/{len(chapter_shots)}: {sh_mp4.name}", flush=True)
                    shot_mp4s.append(sh_mp4)
                    continue
                sh_img = scene_img if sh_i == 1 else (story_dir / f"scene_{num:02d}_shot_{sh_i:02d}_keyframe.png")
                if sh_img and not sh_img.exists():
                    sh_img = scene_img
                sh_prompt = str(sh_obj.get("prompt") or prompt).strip()
                sh_foley = str(sh_obj.get("foley_sfx") or foley_sfx).strip()
                if sh_foley and sh_foley.lower()[:25] not in sh_prompt.lower():
                    sh_prompt = sh_prompt.rstrip() + f" Crisp realistic synchronized foley sound effects: {sh_foley}."
                sh_before = set(story_dir.glob("*.mp4"))
                t_sh0 = time.perf_counter()
                _vbe = str(getattr(args, "video_backend", "vast_ltx25") or "vast_ltx25").strip().lower()
                _fal_done = None
                if _vbe.startswith("fal_") and fal_key:
                    _fal_done = generate_video_via_fal(
                        fal_key, _vbe, sh_prompt, sh_mp4,
                        image_path=sh_img, duration=per_shot_dur, video_format=video_format,
                    )
                if _fal_done is None:
                    sh_cmd = [
                        sys.executable, str(client_script),
                        "--env", args.env, "--config", args.config, "--model", args.model,
                        "--style", "none" if sh_img is not None else style,
                        "--format", video_format, "--resolution", video_resolution,
                        "--duration", str(per_shot_dur), "--prompt", sh_prompt, "--dest", str(story_dir),
                    ]
                    if args.url:
                        sh_cmd.extend(["--url", args.url])
                    if args.api_key:
                        sh_cmd.extend(["--api-key", args.api_key])
                    if sh_img is not None:
                        sh_cmd.extend(["--image", str(sh_img), "--image-strength", str(args.image_strength)])
                    subprocess.run(sh_cmd, check=True)
                sh_elapsed = round(time.perf_counter() - t_sh0, 2)
                sh_after = sorted(set(story_dir.glob("*.mp4")) - sh_before, key=lambda p: p.stat().st_mtime)
                if sh_after:
                    sh_after[-1].rename(sh_mp4)
                    shot_mp4s.append(sh_mp4)
                    print(f"  -> Shot {sh_i}/{len(chapter_shots)} done in {sh_elapsed:.1f}s ({sh_mp4.name}, {per_shot_dur}s)", flush=True)
                    try:
                        _at_p = story_dir / "artifact_timings.json"
                        _at_d = json.loads(_at_p.read_text(encoding="utf-8")) if _at_p.exists() else {}
                        _at_d[sh_mp4.name] = round(float(sh_elapsed), 1)
                        _at_p.write_text(json.dumps(_at_d, indent=2) + "\n", encoding="utf-8")
                    except Exception:
                        pass
            ordered_name = story_dir / f"scene_{num:02d}_{re.sub(r'[^a-zA-Z0-9]+', '_', title.lower()).strip('_')}.mp4"
            if len(shot_mp4s) >= 2 and stitch_videos(shot_mp4s, ordered_name, ssh_alias=f"vast-video-{args.env}"):
                pass
            elif shot_mp4s:
                shutil.copy2(shot_mp4s[0], ordered_name)
            elapsed = round(time.perf_counter() - t_chap, 2)
            if ordered_name.exists() and ordered_name.stat().st_size > 0:
                _is_doc_chap_start = (
                    args.video_type.lower().strip() == "documentary"
                    and bool(sc.get("is_chapter_start"))
                )
                _chap_num = int(sc.get("chapter_number") or 0)
                _chap_title = str(sc.get("chapter_title") or "").strip()
                if scene_narration_mp3 is not None and scene_narration_mp3.exists() and not is_multilang_doc:
                    import tts_narrator as tts_mod  # noqa: E402

                    # BBC breathing beat: 1.9s visual + BGM/Foley reset on new chapter openings (Chapter 2+)
                    _lead_ms = 1900 if (_is_doc_chap_start and _chap_num > 1) else 250
                    if tts_mod.mix_narration_onto_video(ordered_name, scene_narration_mp3, foley_volume=0.45, lead_delay_ms=_lead_ms):
                        print(f"  -> Mixed continuous narration across {len(shot_mp4s)} cuts (lead={_lead_ms}ms) -> {ordered_name.name}", flush=True)
                if _is_doc_chap_start and _chap_num >= 1 and _chap_title:
                    import tts_narrator as tts_mod  # noqa: E402

                    _loc_obj = sc.get("location") if isinstance(sc.get("location"), dict) else {}
                    _loc_sub = str(_loc_obj.get("name") or _loc_obj.get("region") or "").strip()
                    if tts_mod.apply_bbc_chapter_card(ordered_name, _chap_num, _chap_title, subtitle=_loc_sub):
                        print(f"  -> Applied BBC chapter card (Ch {_chap_num:02d}: {_chap_title}) -> {ordered_name.name}", flush=True)
                elif args.video_type.lower().strip() == "documentary" and not _is_doc_chap_start:
                    import tts_narrator as tts_mod  # noqa: E402

                    _loc_obj = sc.get("location") if isinstance(sc.get("location"), dict) else {}
                    _lm_name = str(_loc_obj.get("name") or title or "").strip()
                    _lm_reg = str(_loc_obj.get("region") or _loc_obj.get("subtitle") or "").strip()
                    if _lm_name and tts_mod.apply_bbc_landmark_slug(ordered_name, _lm_name, region_subtitle=_lm_reg):
                        print(f"  -> Applied BBC landmark slug ({_lm_name}) -> {ordered_name.name}", flush=True)
                scene_mp4s.append(ordered_name)
                _notify_qa_gate_async(story_dir, ordered_name.name)
                last_rendered_mp4 = ordered_name
                timings.append({"scene": num, "title": title, "file": ordered_name.name, "duration_sec": per_shot_dur * len(shot_mp4s), "total_sec": elapsed})
                try:
                    _at_p = story_dir / "artifact_timings.json"
                    _at_d = json.loads(_at_p.read_text(encoding="utf-8")) if _at_p.exists() else {}
                    _at_d[ordered_name.name] = round(float(elapsed), 1)
                    _at_p.write_text(json.dumps(_at_d, indent=2) + "\n", encoding="utf-8")
                except Exception:
                    pass
                continue

        # HARD GUARDRAIL: Never feed a 3-view gray-background character turnaround sheet into LTX-2.5 video!
        if scene_img and scene_img.name.startswith("char_") and scene_img.name.endswith("_sheet.png"):
            print(f"  -> [GUARDRAIL] Blocked 3-view turnaround sheet ({scene_img.name}) from entering video render!", flush=True)
            scene_img = None

        print(f"\n==================================================================")
        print(f"Rendering Scene {num}/{len(scenes)}: {title} ({dur}s, {video_format} {video_resolution}, style={style})")
        if scene_img:
            print(f"Using start keyframe: {scene_img.name} (strength={args.image_strength})")
        if scene_end_img and not args.audio:
            print(f"Using end keyframe:   {scene_end_img.name} (strength={args.end_image_strength})")
        if args.audio:
            print(f"Using audio slice: {args.audio} [{scene_audio_start:.1f}s -> {scene_audio_start + dur:.1f}s]")
        print(f"==================================================================")

        before_files = set(story_dir.glob("*.mp4"))
        t0 = time.perf_counter()

        cmd = [
            sys.executable,
            str(client_script),
            "--env",
            args.env,
            "--config",
            args.config,
            "--model",
            args.model,
            "--style",
            style,
            "--format",
            video_format,
            "--resolution",
            video_resolution,
            "--duration",
            str(dur),
            "--prompt",
            prompt,
            "--dest",
            str(story_dir),
        ]
        if args.url:
            cmd.extend(["--url", args.url])
        if args.api_key:
            cmd.extend(["--api-key", args.api_key])
        if scene_img is not None:
            cmd.extend(["--image", str(scene_img), "--image-strength", str(args.image_strength)])
        if scene_end_img is not None and not args.audio:
            cmd.extend(["--end-image", str(scene_end_img), "--end-image-strength", str(args.end_image_strength)])
        scene_dialogue_mp3 = prefetched_dialogue[num][0] if num in prefetched_dialogue else None
        if args.audio:
            cmd.extend(["--audio", args.audio, "--audio-start-time", str(scene_audio_start)])
        elif scene_dialogue_mp3 is not None and scene_dialogue_mp3.exists():
            cmd.extend(["--audio", str(scene_dialogue_mp3), "--audio-start-time", "0"])
        elif args.no_audio:
            cmd.append("--no-audio")

        _vbe_single = str(getattr(args, "video_backend", "vast_ltx25") or "vast_ltx25").strip().lower()
        _fal_single_out = None
        if _vbe_single.startswith("fal_") and fal_key:
            _fal_tmp_mp4 = story_dir / f"_fal_tmp_scene_{num:02d}.mp4"
            _fal_single_out = generate_video_via_fal(
                fal_key, _vbe_single, prompt, _fal_tmp_mp4,
                image_path=scene_img, duration=dur, video_format=video_format,
            )
        if _fal_single_out is None:
            subprocess.run(cmd, check=True)
        elapsed = round(time.perf_counter() - t0, 2)

        after_files = sorted(set(story_dir.glob("*.mp4")) - before_files, key=lambda p: p.stat().st_mtime)
        if after_files:
            newest = after_files[-1]
            ordered_name = story_dir / f"scene_{num:02d}_{re.sub(r'[^a-zA-Z0-9]+', '_', title.lower()).strip('_')}.mp4"
            newest.rename(ordered_name)
            if scene_narration_mp3 is not None and scene_narration_mp3.exists() and not is_multilang_doc:
                import tts_narrator as tts_mod  # noqa: E402

                if tts_mod.mix_narration_onto_video(ordered_name, scene_narration_mp3, foley_volume=0.45):
                    print(f"  -> Mixed studio Edge-TTS narration over LTX Foley -> {ordered_name.name}")
            elif not use_edge_tts and args.tight_cuts and args.video_type.lower().strip() not in {"music_video", "dance", "concert", "jam_session", "devotional"}:
                tail_buf = 0.45 if num == len(scenes) else 0.35
                trim_trailing_silence(
                    ordered_name,
                    tail_sec=tail_buf,
                    lead_sec=0.15,
                    trim_leading=(num > 1),
                    ssh_alias=ssh_alias,
                )
            scene_mp4s.append(ordered_name)
            last_rendered_mp4 = ordered_name
            file_name = ordered_name.name
            # Advance audio_offset by the EXACT rendered video duration so consecutive Suno/audio slices
            # align to the millisecond with the master stitched timeline (0.0ms cumulative lip-sync drift!)
            _actual_clip_dur = float(dur)
            try:
                _pr = subprocess.check_output(
                    ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(ordered_name)],
                    timeout=10,
                ).decode("utf-8", errors="ignore").strip()
                if _pr and float(_pr) > 0.5:
                    _actual_clip_dur = float(_pr)
            except Exception:
                pass
            audio_offset += _actual_clip_dur
        else:
            file_name = "unknown.mp4"
            audio_offset += dur

        timings.append({"scene": num, "title": title, "file": file_name, "duration_sec": dur, "total_sec": elapsed})
        print(f"  -> MP4 done in {elapsed:.1f}s ({file_name}, {dur}s clip)")
        try:
            _at_p = story_dir / "artifact_timings.json"
            _at_d = json.loads(_at_p.read_text(encoding="utf-8")) if _at_p.exists() else {}
            _at_d[file_name] = round(float(elapsed), 1)
            _at_p.write_text(json.dumps(_at_d, indent=2) + "\n", encoding="utf-8")
        except Exception:
            pass

    # All GPU image + video rendering is finished -> release the GPU lock immediately so any queued
    # production can start its Visual Assets while we finish local CPU Assembly & Mix!
    _release_gpu_production_lock(_gpu_lock_path)
    _gpu_lock_path = None

    # Animated 1080p GPS Maps for documentaries & tours (Option C Smart Hybrid):
    #   - `--map-overlay auto`: larger 5.5s PiP for short tours (<=120s), animated point-to-point slides for
    #     longer tours (>120s) and multi-day itineraries, plus a Complete End-of-Tour Overview Map at the finale!
    #   - `--map-overlay pip`: larger 5.5s Picture-in-Picture mini-map + lower-third + end-of-tour overview map
    #   - `--map-overlay slide`: full-screen animated map slides between scenes + end-of-tour overview map
    if getattr(args, "skip_assembly", False):
        print("\n=== Skipping Final Assembly (--skip-assembly selected by user) ===", flush=True)
        return
    stitch_list = list(scene_mp4s)
    # Merge hierarchical user-added video slots (e.g. 0.1.0, 1.0.1, 1.1.0, 2.0.1) in exact mathematical order!
    _custom_slots = _prod_ov.get("custom_slots") if isinstance(_prod_ov.get("custom_slots"), list) else []
    _slot_vids = [s for s in _custom_slots if isinstance(s, dict) and str(s.get("kind") or "").lower() == "video"]
    if _slot_vids:
        _ordered_entries: list[tuple[tuple[int, int, int], Path]] = []
        _seen_resolved: set[Path] = set()
        for _mp in stitch_list:
            _m_num = re.match(r"scene_0*(\d+)_", _mp.name, re.I)
            _s_n = int(_m_num.group(1)) if _m_num else 999
            _ordered_entries.append(((_s_n, 0, 0), _mp))
            _seen_resolved.add(_mp.resolve())
        for _sv in _slot_vids:
            _fn = Path(str(_sv.get("filename") or "")).name
            _fp = story_dir / _fn
            if _fn and _fp.exists() and _fp.stat().st_size > 0 and _fp.resolve() not in _seen_resolved:
                _key = (int(_sv.get("scene") or 0), int(_sv.get("subscene") or 0), int(_sv.get("shot") or 0))
                _ordered_entries.append((_key, _fp))
                _seen_resolved.add(_fp.resolve())
        _ordered_entries.sort(key=lambda x: x[0])
        if len(_ordered_entries) != len(stitch_list):
            print(f"  -> Ordered {len(_ordered_entries)} total video clip(s) (AI scenes + hierarchical user slots) for Assembly.", flush=True)
        stitch_list = [p for _, p in _ordered_entries]
    # Also support legacy custom_video_inserts.json if present
    _ins_manifest = story_dir / "custom_video_inserts.json"
    if _ins_manifest.exists():
        try:
            _ins_items = json.loads(_ins_manifest.read_text(encoding="utf-8"))
            if isinstance(_ins_items, list) and _ins_items:
                _starts: list[Path] = []
                _after_map: dict[int, list[Path]] = {}
                _ends: list[Path] = []
                for _it in _ins_items:
                    if not isinstance(_it, dict):
                        continue
                    _fn = Path(str(_it.get("filename") or "")).name
                    _fp = story_dir / _fn
                    if not _fn or not _fp.exists() or _fp.stat().st_size <= 0:
                        continue
                    _pos = str(_it.get("position") or "end").strip().lower()
                    if _pos == "start":
                        _starts.append(_fp)
                    elif _pos == "after_scene":
                        _sc_n = int(_it.get("after_scene") or 1)
                        _after_map.setdefault(_sc_n, []).append(_fp)
                    else:
                        _ends.append(_fp)
                _existing_set = {p.resolve() for p in stitch_list}
                _merged: list[Path] = [p for p in _starts if p.resolve() not in _existing_set]
                for _mp in stitch_list:
                    _merged.append(_mp)
                    _m_num = re.match(r"scene_0*(\d+)_", _mp.name, re.I)
                    if _m_num:
                        _n = int(_m_num.group(1))
                        for _ap in _after_map.pop(_n, []):
                            if _ap.resolve() not in _existing_set:
                                _merged.append(_ap)
                for _rem in _after_map.values():
                    for _ap in _rem:
                        if _ap.resolve() not in _existing_set:
                            _merged.append(_ap)
                for _ep in _ends:
                    if _ep.resolve() not in _existing_set:
                        _merged.append(_ep)
                if len(_merged) != len(stitch_list):
                    print(f"  -> Spliced {len(_merged) - len(stitch_list)} custom inserted video clip(s) into assembly order.", flush=True)
                stitch_list = _merged
        except Exception as _ins_exc:
            print(f"  Warning: could not apply custom_video_inserts.json ({_ins_exc})", flush=True)
    vtype_low = args.video_type.lower().strip()
    eff_doc_mode, _, _ = prompt_loader.load_doc_mode_directive(args.doc_mode, args.theme)
    # GPS route maps & End-of-Tour overview maps are enabled by default ONLY for Tours & Travel (not Documentaries)
    default_wants_map = vtype_low == "tour"
    use_map_transitions = (
        args.map_transitions
        if args.map_transitions is not None
        else default_wants_map
    )
    est_total_dur = int(args.total_duration or sum(int(s.get("duration") or 6) for s in scenes))
    eff_map_overlay = args.map_overlay
    if eff_map_overlay == "auto":
        if vtype_low == "tour" and (est_total_dur > 120 or eff_doc_mode == "itinerary" or bool(args.days)):
            eff_map_overlay = "slide"
        else:
            eff_map_overlay = "pip"
    gps_stops: list[dict] = []
    stop_to_scene_idx: list[int] = []
    if use_map_transitions and eff_map_overlay != "none" and len(scene_mp4s) == len(scenes):
        for idx_sc, sc_item in enumerate(scenes):
            loc = sc_item.get("location")
            if isinstance(loc, dict) and loc.get("lat") is not None and loc.get("lon") is not None:
                try:
                    gps_stops.append(
                        {
                            "name": str(loc.get("name") or sc_item.get("title") or f"Stop {len(gps_stops) + 1}"),
                            "subtitle": str(loc.get("subtitle") or ""),
                            "transport": str(loc.get("transport") or ""),
                            "day": int(loc.get("day") or 1),
                            "lat": float(loc["lat"]),
                            "lon": float(loc["lon"]),
                        }
                    )
                    stop_to_scene_idx.append(idx_sc)
                except (TypeError, ValueError):
                    pass
        if len(gps_stops) >= 2 and eff_map_overlay == "slide":
            import render_map_transition as rmt  # noqa: E402

            print(f"\n=== Preparing {len(gps_stops)} full-screen animated GPS map slides ({args.map_style} theme) ===", flush=True)
            interleaved: list[Path] = []
            stop_map_by_scene = {sc_idx: s_idx for s_idx, sc_idx in enumerate(stop_to_scene_idx)}
            new_maps_rendered = 0
            for idx_sc, mp4_p in enumerate(scene_mp4s):
                if idx_sc in stop_map_by_scene:
                    s_idx = stop_map_by_scene[idx_sc]
                    map_mp4 = story_dir / f"map_{s_idx:02d}_to_{s_idx + 1:02d}.mp4"
                    if map_mp4.exists() and map_mp4.stat().st_size > 0:
                        print(f"  -> Skipping existing map transition: {map_mp4.name} ({gps_stops[s_idx]['name']})", flush=True)
                        interleaved.append(map_mp4)
                    else:
                        t_mp = time.perf_counter()
                        ok_map = rmt.render_map_transition(
                            gps_stops,
                            s_idx,
                            map_mp4,
                            video_format=video_format,
                            resolution=video_resolution,
                            duration_sec=3.0,
                            map_style=args.map_style,
                            tour_title=str(storyboard.get("title") or ""),
                        )
                        if ok_map:
                            new_maps_rendered += 1
                            print(f"  -> Map transition {map_mp4.name} ({gps_stops[s_idx]['name']}) in {time.perf_counter() - t_mp:.1f}s", flush=True)
                            interleaved.append(map_mp4)
                interleaved.append(mp4_p)
            stitch_list = interleaved
        elif len(gps_stops) >= 2 and eff_map_overlay == "pip" and not is_multilang_doc:
            import render_map_transition as rmt  # noqa: E402

            print(f"\n=== Applying 5.5s Large PiP animated mini-map + GPS/distance/transport overlays ({args.map_style} theme) ===", flush=True)
            stop_map_by_scene = {sc_idx: s_idx for s_idx, sc_idx in enumerate(stop_to_scene_idx)}
            overlaid_list: list[Path] = []
            new_maps_rendered = 0
            for idx_sc, mp4_p in enumerate(scene_mp4s):
                if idx_sc in stop_map_by_scene:
                    s_idx = stop_map_by_scene[idx_sc]
                    ov_mp4 = story_dir / f"scene_{idx_sc + 1:02d}_pip.mp4"
                    if ov_mp4.exists() and ov_mp4.stat().st_size > 0:
                        overlaid_list.append(ov_mp4)
                    elif rmt.apply_documentary_overlays(
                        mp4_p, ov_mp4, gps_stops, s_idx,
                        localized_title=gps_stops[s_idx]["name"],
                        video_format=video_format, map_style=args.map_style,
                    ):
                        new_maps_rendered += 1
                        overlaid_list.append(ov_mp4)
                    else:
                        overlaid_list.append(mp4_p)
                else:
                    overlaid_list.append(mp4_p)
            stitch_list = overlaid_list

        # End-of-Tour Complete Overview Map (all points, Day-colored routes, km/mi distances, transport icons & recommendation)
        if len(gps_stops) >= 2:
            import render_map_transition as rmt  # noqa: E402

            summary_map_mp4 = story_dir / "map_tour_summary.mp4"
            if summary_map_mp4.exists() and summary_map_mp4.stat().st_size > 0:
                print(f"  -> Skipping existing Complete Tour Map: {summary_map_mp4.name}", flush=True)
                stitch_list.append(summary_map_mp4)
            else:
                t_sm = time.perf_counter()
                ok_sum = rmt.render_full_tour_summary_map(
                    gps_stops,
                    summary_map_mp4,
                    video_format=video_format,
                    resolution=video_resolution,
                    duration_sec=5.0,
                    map_style=args.map_style,
                    tour_title=str(storyboard.get("title") or ""),
                    recommendation=str(storyboard.get("travel_recommendation") or ""),
                    hotel_stop=None,
                )
                if ok_sum:
                    new_maps_rendered = locals().get("new_maps_rendered", 0) + 1
                    print(f"  -> Complete Tour Overview Map {summary_map_mp4.name} rendered in {time.perf_counter() - t_sm:.1f}s", flush=True)
                    stitch_list.append(summary_map_mp4)

    any_new_renders = any(float(t.get("total_sec") or 0.0) > 0.0 for t in timings) or (locals().get("new_maps_rendered", 0) > 0)
    # Guided Review Mode Checkpoint 3: pause after Motion Video Render so user can review every clip before Final Assembly!
    if getattr(args, "step_by_step", False) and any_new_renders and not (story_dir / "final_story.mp4").exists():
        print(
            "\n[STAGE PAUSE] Motion Video Render complete — review every scene clip, "
            "then click Resume to run Final Assembly & Mix.",
            flush=True,
        )
        return 0
    total_elapsed = round(time.perf_counter() - overall_start, 2)
    final_mp4 = story_dir / "final_story.mp4"
    ssh_alias = f"vast-video-{args.env}"
    if final_mp4.exists() and final_mp4.stat().st_size > 0 and not any_new_renders:
        print(f"\nSkipping final assembly (all scenes/maps unchanged and {final_mp4.name} already exists).", flush=True)
        stitched = True
    else:
        print(f"\nAssembling {len(stitch_list)} clips -> {final_mp4.name}...", flush=True)
        t_st = time.perf_counter()
        stitched = stitch_videos(stitch_list, final_mp4, ssh_alias=ssh_alias)
        if stitched:
            print(f"  -> Assembled {final_mp4.name} in {time.perf_counter() - t_st:.1f}s", flush=True)
            # In Song-Driven Mode (--suno / --audio), mux the original studio-quality song over the stitched cut
            # so transitions have zero audio seams while staying 100% lip- & beat-synced to the Suno track!
            if args.audio and Path(args.audio).expanduser().exists():
                tmp_mux = final_mp4.with_suffix(".studio_audio.mp4")
                t_mx = time.perf_counter()
                if suno_music.replace_video_audio(
                    final_mp4,
                    Path(args.audio).expanduser(),
                    tmp_mux,
                    start_time=float(args.audio_start_time or 0.0),
                ):
                    tmp_mux.replace(final_mp4)
                    print(
                        f"  -> Muxed studio-quality audio ({Path(args.audio).name}) with -14.0 LUFS broadcast mastering in {time.perf_counter() - t_mx:.1f}s",
                        flush=True,
                    )
            thumb_cover = story_dir / "thumbnail.png"
            # Shorts default to frame-0 live motion + instant spoken hook (no static cover frame unless explicitly requested)
            if args.prepend_thumbnail and ("--prepend-thumbnail" in sys.argv[1:] or video_format != "short") and thumb_cover.exists() and thumb_cover.stat().st_size > 0:
                print(f"Prepending {thumb_cover.name} cover frame at 0:00 (encoding 1080p)...", flush=True)
                t_th = time.perf_counter()
                if prepend_thumbnail_frame(final_mp4, thumb_cover, duration_sec=0.12):
                    print(
                        f"  -> Prepended {thumb_cover.name} as 0.12s cover frame at 0:00 in {time.perf_counter() - t_th:.1f}s",
                        flush=True,
                    )

    # Always verify & remove dead air on Shorts during assembly / reassemble / resume (idempotent: skips if 0 silences!)
    dead_air_modified = False
    if stitched and video_format == "short" and getattr(args, "tight_cuts", True) and not args.audio and final_mp4.exists():
        for _pass in range(1, 3):
            chk_dur, chk_silences = _detect_silences(final_mp4, noise_db=-32, min_silence_sec=0.28)
            if not chk_silences:
                print(f"  -> [Shorts Retention] Dead-air verify PASS (pass {_pass}): 0 silences > 0.28s ({chk_dur:.1f}s).", flush=True)
                break
            tight_tmp = final_mp4.with_suffix(".tight.mp4")
            t_tc = time.perf_counter()
            trimmed, old_d, new_d = trim_dead_air_for_shorts(final_mp4, tight_tmp)
            if trimmed:
                tight_tmp.replace(final_mp4)
                dead_air_modified = True
                print(
                    f"  -> [Shorts Retention] Pass {_pass} removed {len(chk_silences)} dead-air gap(s): "
                    f"{old_d:.1f}s -> {new_d:.1f}s (saved {old_d - new_d:.1f}s) in {time.perf_counter() - t_tc:.1f}s",
                    flush=True,
                )
            else:
                try:
                    tight_tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                print(f"  -> [Shorts Retention] Dead-air verify: {len(chk_silences)} minor gap(s) below trim threshold ({chk_dur:.1f}s).", flush=True)
                break
        else:
            rem_dur, rem_sil = _detect_silences(final_mp4, noise_db=-32, min_silence_sec=0.28)
            if rem_sil:
                print(f"  -> [Shorts Retention] [WARN] {len(rem_sil)} silence gap(s) remain after 2 passes ({rem_dur:.1f}s).", flush=True)
            else:
                print(f"  -> [Shorts Retention] Dead-air verify PASS: 0 silences > 0.28s ({rem_dur:.1f}s).", flush=True)
    active_final = final_mp4

    bgm_mixed_mp4: Path | None = None
    if stitched and args.bgm:
        bgm_file = Path(args.bgm).expanduser()
        if bgm_file.exists():
            bgm_out = story_dir / "final_story_with_bgm.mp4"
            if bgm_out.exists() and bgm_out.stat().st_size > 0 and not any_new_renders and not dead_air_modified:
                print(f"Skipping BGM mix (already exists): {bgm_out.name}", flush=True)
                bgm_mixed_mp4 = bgm_out
                active_final = bgm_out
            else:
                eff_bgm_vol = min(float(args.bgm_volume), 0.08) if (getattr(args, "static_camera", False) and str(args.video_type or "").lower() == "skit") else args.bgm_volume
                print(f"Mixing continuous BGM ({bgm_file.name}, vol={eff_bgm_vol}) -> {bgm_out.name}...", flush=True)
                t_bg = time.perf_counter()
                if mix_bgm_audio(active_final, bgm_file, bgm_out, volume=eff_bgm_vol, ssh_alias=ssh_alias):
                    print(f"  -> BGM mix done in {time.perf_counter() - t_bg:.1f}s ({bgm_out.name})", flush=True)
                    bgm_mixed_mp4 = bgm_out
                    active_final = bgm_out
        else:
            print(f"Warning: --bgm file not found: {bgm_file}", file=sys.stderr)

    # Seamless Living Motion Broadcast Extension (e.g. 15m / 30m / 1hr / 3hr from 3-4 LTX-2.5 hero clips + Suno BGM, $0 extra GPU!)
    loop_bcast_sec = int(getattr(args, "loop_broadcast_sec", 0) or 0)
    if stitched and loop_bcast_sec > 0 and active_final.exists():
        lbl_b = f"{loop_bcast_sec // 3600}hr" if loop_bcast_sec >= 3600 else f"{loop_bcast_sec // 60}min"
        bcast_out = story_dir / f"final_story_broadcast_{lbl_b}.mp4"
        t_bc = time.perf_counter()
        print(f"\n=== [Living Motion Loop Broadcast] Extending {active_final.name} -> {bcast_out.name} ({lbl_b}, $0 extra GPU) ===", flush=True)
        # Build a seamless forward+fade loop cycle, then stream-copy repeat video to target broadcast duration
        bgm_src = next((p for p in (story_dir / "bgm.mp3", story_dir / "song.mp3") if p.exists() and p.stat().st_size > 1000), None)
        bc_cmd = [
            "ffmpeg", "-y",
            "-stream_loop", "-1", "-i", str(active_final),
        ]
        if bgm_src:
            bc_cmd += [
                "-stream_loop", "-1", "-i", str(bgm_src),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k",
            ]
        else:
            bc_cmd += ["-map", "0:v:0", "-map", "0:a:0?", "-c", "copy"]
        bc_cmd += ["-t", str(loop_bcast_sec), "-movflags", "+faststart", str(bcast_out)]
        bc_res = subprocess.run(bc_cmd, capture_output=True, text=True)
        if bc_res.returncode == 0 and bcast_out.exists() and bcast_out.stat().st_size > 1000:
            print(f"  -> [Living Motion Loop Broadcast] Built {bcast_out.name} ({bcast_out.stat().st_size / (1024*1024):.1f} MB) in {time.perf_counter() - t_bc:.1f}s!", flush=True)
            active_final = bcast_out
        else:
            print(f"  -> [WARN] Broadcast loop extension failed: {(bc_res.stderr or '')[-240:]}", file=sys.stderr)

    # Export Shorts Frame-0 native-language hook variant (keeps final_story.mp4 100% clean for dubbing;
    # Frame 0 doubles as a custom YouTube Shorts thumbnail frame without requiring phone verification!)
    if stitched and video_format == "short":
        hook_txt = str(storyboard.get("thumbnail_hook") or "").strip()
        if not hook_txt:
            yp_file = story_dir / "youtube_packaging.txt"
            if yp_file.exists():
                m_hk = re.search(r"THUMBNAIL HOOK:\s*\n([^\n]+)", yp_file.read_text(encoding="utf-8", errors="ignore"))
                if m_hk:
                    hook_txt = m_hk.group(1).strip()
        if not hook_txt:
            hook_txt = str(storyboard.get("title") or "").strip()
        if hook_txt:
            shorts_hook_out = story_dir / "final_story_shorts_hook.mp4"
            t_sh = time.perf_counter()
            if burn_shorts_hook_title(active_final, shorts_hook_out, hook_txt, language=str(args.language or "")):
                print(
                    f"  -> [Shorts Hook Variant] Burned '{hook_txt}' on Frame 0-2.5s -> {shorts_hook_out.name} "
                    f"in {time.perf_counter() - t_sh:.1f}s (pick Frame 0 as thumbnail on YouTube Shorts!)",
                    flush=True,
                )

    upscaled_mp4s: list[tuple[str, Path]] = []
    if stitched and args.upscale != "none":
        targets = ("1080p", "4k") if args.upscale == "both" else (args.upscale,)
        for up_res in targets:
            up_out = story_dir / f"final_story_{up_res}.mp4"
            if up_out.exists() and up_out.stat().st_size > 0 and not any_new_renders:
                print(f"Skipping upscale (already exists): {up_out.name}", flush=True)
                upscaled_mp4s.append((up_res, up_out))
            else:
                print(f"Upscaling {active_final.name} -> {up_out.name} ({up_res})...", flush=True)
                t_up = time.perf_counter()
                if upscale_final_video(active_final, up_out, up_res, video_format, ssh_alias=ssh_alias):
                    print(f"  -> Upscaled {up_out.name} in {time.perf_counter() - t_up:.1f}s", flush=True)
                    upscaled_mp4s.append((up_res, up_out))

    multilang_outputs: list[tuple[str, Path]] = []
    if is_multilang_doc and len(scene_mp4s) == len(scenes):
        import tts_narrator as tts_mod  # noqa: E402

        gemini_key_ml, _ = get_llm_keys(args.config)
        base_narrations = [tts_mod.extract_and_strip_narration(sc)[0] for sc in scenes]
        base_hook = str(storyboard.get("thumbnail_hook") or "").strip()
        base_pkg = storyboard.get("youtube_packaging") if isinstance(storyboard.get("youtube_packaging"), dict) else {}
        base_kf0 = scene_keyframes.get(1) or (story_dir / "scene_01_keyframe.png")

        print(f"\n=== Building {len(doc_languages)} localized documentary cuts ({', '.join(doc_languages)}) ===", flush=True)
        for lang_idx, lang_name in enumerate(doc_languages):
            lang_slug = re.sub(r"[^a-zA-Z0-9]+", "_", lang_name.lower()).strip("_") or f"lang_{lang_idx + 1}"
            lang_final = story_dir / f"final_story_{lang_slug}.mp4"
            lang_bgm_out = story_dir / f"final_story_{lang_slug}_with_bgm.mp4"
            if lang_idx == 0:
                loc_data = {
                    "narrations": base_narrations,
                    "thumbnail_hook": base_hook,
                    "youtube_packaging": base_pkg,
                }
            else:
                loc_cache = story_dir / f"localization_{lang_slug}.json"
                if loc_cache.exists() and loc_cache.stat().st_size > 0:
                    loc_data = json.loads(loc_cache.read_text(encoding="utf-8"))
                elif gemini_key_ml:
                    print(f"  Translating narration, thumbnail hook & YouTube packaging -> {lang_name}...", flush=True)
                    loc_data = tts_mod.translate_doc_localization_gemini(
                        gemini_key_ml,
                        narrations=base_narrations,
                        thumbnail_hook=base_hook,
                        youtube_packaging=base_pkg,
                        target_language=lang_name,
                        native_script=True,
                        stop_names=[s["name"] for s in gps_stops] if gps_stops else None,
                    )
                    loc_cache.write_text(json.dumps(loc_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                else:
                    loc_data = {"narrations": base_narrations, "thumbnail_hook": base_hook, "youtube_packaging": base_pkg}

            # Save localized YouTube packaging
            pkg_ml = loc_data.get("youtube_packaging") if isinstance(loc_data.get("youtube_packaging"), dict) else {}
            pkg_ml_path = story_dir / f"youtube_packaging_{lang_slug}.txt"
            if pkg_ml and not pkg_ml_path.exists():
                pkg_ml_lines = [
                    f"=== YOUTUBE PACKAGING ({lang_name.upper()}) ===",
                    f"Title: {pkg_ml.get('title', '')}",
                    f"Thumbnail Hook: {loc_data.get('thumbnail_hook', '')}",
                    "",
                    "Description:",
                    str(pkg_ml.get("description", "")),
                    "",
                    "Tags: " + ", ".join(str(t) for t in (pkg_ml.get("tags") or [])),
                    "Hashtags: " + " ".join(str(h) for h in (pkg_ml.get("hashtags") or [])),
                    f"Pinned Comment: {pkg_ml.get('pinned_comment', '')}",
                ]
                pkg_ml_path.write_text("\n".join(pkg_ml_lines) + "\n", encoding="utf-8")

            # Render localized thumbnail_<lang>.png
            thumb_ml = story_dir / f"thumbnail_{lang_slug}.png"
            hook_ml = str(loc_data.get("thumbnail_hook") or base_hook).strip()
            if hook_ml and base_kf0.exists() and (not thumb_ml.exists() or thumb_ml.stat().st_size == 0):
                try:
                    import render_thumbnail as rt_mod  # noqa: E402

                    rt_mod.render_curiosity_thumbnail(base_kf0, thumb_ml, hook_ml, video_format=video_format)
                except Exception:
                    pass

            # Mix localized Edge-TTS narration over clean Foley clips (idempotent)
            lang_narrs = loc_data.get("narrations") or base_narrations
            lang_scene_mp4s: list[Path] = []
            for idx_s, raw_mp4 in enumerate(scene_mp4s):
                narr_txt = str(lang_narrs[idx_s]).strip() if idx_s < len(lang_narrs) else ""
                if not narr_txt:
                    lang_scene_mp4s.append(raw_mp4)
                    continue
                narr_mp3 = story_dir / f"scene_{idx_s + 1:02d}_narration_{lang_slug}.mp3"
                narr_scene_mp4 = story_dir / f"scene_{idx_s + 1:02d}_{lang_slug}.mp4"
                if narr_scene_mp4.exists() and narr_scene_mp4.stat().st_size > 0 and not any_new_renders:
                    lang_scene_mp4s.append(narr_scene_mp4)
                    continue
                mp3_p, _, voice_ml = tts_mod.generate_narration_mp3(
                    narr_txt,
                    narr_mp3,
                    language=lang_name,
                    narrator=args.narrator,
                    rate=args.tts_rate,
                    engine=args.tts_narrator if args.tts_narrator in ("gemini", "azure", "edge", "elevenlabs") else "gemini",
                )
                # If this documentary was originally rendered single-language, `raw_mp4` already has the primary
                # language narration baked in — use foley_volume=0.0 so the old narration is cleanly REPLACED
                # (zero double-voice bleed!), while continuous Suno BGM still mixes cleanly underneath!
                already_baked_single = (story_dir / f"scene_{idx_s + 1:02d}_narration.mp3").exists()
                dub_foley_vol = 0.0 if (already_baked_single and lang_idx > 0) else 0.45
                sc_cur = scenes[idx_s] if idx_s < len(scenes) else {}
                sc_shots = sc_cur.get("shots") if isinstance(sc_cur.get("shots"), list) else []
                broll_hint = str(
                    (sc_shots[-1].get("keyframe_prompt") if sc_shots and isinstance(sc_shots[-1], dict) else "")
                    or sc_cur.get("keyframe_prompt")
                    or sc_cur.get("title")
                    or ""
                ).strip()
                if mp3_p and tts_mod.mix_narration_onto_video(
                    raw_mp4,
                    mp3_p,
                    output_path=narr_scene_mp4,
                    foley_volume=dub_foley_vol,
                    broll_prompt=broll_hint,
                    gemini_key=gemini_key_ml or "",
                    broll_cache_png=story_dir / f"scene_{idx_s + 1:02d}_broll.png",
                ):
                    # In PiP mode, apply PiP mini-map + localized attraction lower-third GPS/distance/transport card!
                    if len(gps_stops) >= 2 and eff_map_overlay == "pip" and idx_s in {sc_i: s_i for s_i, sc_i in enumerate(stop_to_scene_idx)}:
                        import render_map_transition as rmt  # noqa: E402

                        stop_idx_ml = {sc_i: s_i for s_i, sc_i in enumerate(stop_to_scene_idx)}[idx_s]
                        loc_stop_names = loc_data.get("stop_names") if isinstance(loc_data.get("stop_names"), list) else []
                        disp_title = str(loc_stop_names[stop_idx_ml]) if stop_idx_ml < len(loc_stop_names) else gps_stops[stop_idx_ml]["name"]
                        pip_lang_mp4 = story_dir / f"scene_{idx_s + 1:02d}_{lang_slug}_pip.mp4"
                        if pip_lang_mp4.exists() and pip_lang_mp4.stat().st_size > 0:
                            lang_scene_mp4s.append(pip_lang_mp4)
                        elif rmt.apply_documentary_overlays(
                            narr_scene_mp4, pip_lang_mp4, gps_stops, stop_idx_ml,
                            localized_title=disp_title, video_format=video_format, map_style=args.map_style,
                        ):
                            lang_scene_mp4s.append(pip_lang_mp4)
                        else:
                            lang_scene_mp4s.append(narr_scene_mp4)
                    else:
                        lang_scene_mp4s.append(narr_scene_mp4)
                else:
                    lang_scene_mp4s.append(raw_mp4)

            # Build localized stitch list (preserving any animated GPS map transitions!)
            scene_to_lang_mp4 = {scene_mp4s[i]: lang_scene_mp4s[i] for i in range(len(scene_mp4s))}
            lang_stitch_list = [scene_to_lang_mp4.get(item, item) for item in stitch_list]

            if lang_final.exists() and lang_final.stat().st_size > 0 and not any_new_renders:
                print(f"  -> Skipping existing {lang_final.name}", flush=True)
                lang_ok = True
            else:
                lang_ok = stitch_videos(lang_stitch_list, lang_final, ssh_alias=ssh_alias)
                if lang_ok and args.prepend_thumbnail and video_format == "short" and thumb_ml.exists() and thumb_ml.stat().st_size > 0:
                    prepend_thumbnail_frame(lang_final, thumb_ml, duration_sec=0.12)
                if lang_ok:
                    print(f"  -> Built {lang_final.name} ({lang_name})", flush=True)

            if lang_ok:
                out_primary = lang_final
                if args.bgm and Path(args.bgm).expanduser().exists():
                    if not (lang_bgm_out.exists() and lang_bgm_out.stat().st_size > 0 and not any_new_renders):
                        if mix_bgm_audio(lang_final, Path(args.bgm).expanduser(), lang_bgm_out, volume=args.bgm_volume, ssh_alias=ssh_alias):
                            print(f"  -> Mixed BGM -> {lang_bgm_out.name}", flush=True)
                    if lang_bgm_out.exists() and lang_bgm_out.stat().st_size > 0:
                        out_primary = lang_bgm_out
                multilang_outputs.append((lang_name, out_primary))

    # Auto-create 20s vertical 9:16 Highlight Short(s) from the assembled 16:9 Long video(s) when --create-short is enabled
    # Burns persistent native-language TOP title ("<Title> 👇") and BOTTOM CTA ("Click link in description for full video 👇")
    # across the full duration of every language's Reel!
    short_outputs: list[Path] = []
    if args.create_short and video_format == "long":
        ffmpeg_s = _find_ffmpeg()
        if ffmpeg_s:
            _SHORT_BOTTOM_CTA: dict[str, str] = {
                "english": "Click link in description for full video 👇",
                "telugu": "పూర్తి వీడియో కోసం డిస్క్రిప్షన్‌లోని లింక్ క్లిక్ చేయండి 👇",
                "hindi": "पूरा वीडियो देखने के लिए डिस्क्रिप्शन में लिंक पर क्लिक करें 👇",
                "tamil": "முழு வீடியோவைப் பார்க்க டிஸ்கிரிப்ஷனில் உள்ள லிங்கை கிளிக் செய்யவும் 👇",
                "kannada": "ಪೂರ್ತಿ ವೀಡಿಯೊಗಾಗಿ ಡಿಸ್ಕ್ರಿಪ್ಷನ್‌ನಲ್ಲಿರುವ ಲಿಂಕ್ ಕ್లిక్ ಮಾಡಿ 👇",
                "malayalam": "പൂർണ്ണ വീഡിയോ കാണാൻ ഡിസ്ക്രിപ്ഷനിലെ ലിങ്ക് ക്లిക്ക് ചെയ്യുക 👇",
                "spanish": "Haz clic en el enlace de la descripción para el video completo 👇",
                "french": "Cliquez sur le lien en description pour la vidéo complète 👇",
                "japanese": "フル動画は概要欄のリンクをクリック 👇",
                "korean": "전체 영상은 설명란 링크를 클릭하세요 👇",
                "german": "Link in der Beschreibung für das volle Video anklicken 👇",
                "arabic": "اضغط على الرابط في الوصف لمشاهدة الفيديو الكامل 👇",
            }

            def _make_short_banner_png(out_png: Path, top_title: str, lang_name: str) -> Path | None:
                try:
                    from PIL import Image, ImageDraw, ImageFont
                    W, H = 1088, 1920
                    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                    draw = ImageDraw.Draw(img)
                    lkey = str(lang_name or "english").strip().lower()
                    cta_txt = _SHORT_BOTTOM_CTA.get(lkey, _SHORT_BOTTOM_CTA["english"])
                    top_txt = f"{top_title.strip()} 👇" if top_title.strip() else "Watch Full Story 👇"

                    # Pick Noto font matching script (Indic/CJK/Arabic/Latin) for crisp HarfBuzz shaping
                    font_cands = [
                        "/usr/share/fonts/truetype/noto/NotoSansTelugu-Bold.ttf" if "telugu" in lkey else "",
                        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf" if "hindi" in lkey else "",
                        "/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf" if "tamil" in lkey else "",
                        "/usr/share/fonts/truetype/noto/NotoSansKannada-Bold.ttf" if "kannada" in lkey else "",
                        "/usr/share/fonts/truetype/noto/NotoSansMalayalam-Bold.ttf" if "malayalam" in lkey else "",
                        "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf" if "arabic" in lkey else "",
                        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
                        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                    ]
                    fpath = next((fp for fp in font_cands if fp and Path(fp).exists()), None)
                    f_top = ImageFont.truetype(fpath, 44) if fpath else ImageFont.load_default()
                    f_bot = ImageFont.truetype(fpath, 34) if fpath else ImageFont.load_default()

                    def _wrap(txt: str, font, max_w: int) -> list[str]:
                        words = txt.split()
                        out_l, cur = [], ""
                        for w in words:
                            cand = f"{cur} {w}".strip()
                            bb = draw.textbbox((0, 0), cand, font=font)
                            if (bb[2] - bb[0]) <= max_w or not cur:
                                cur = cand
                            else:
                                out_l.append(cur)
                                cur = w
                        if cur:
                            out_l.append(cur)
                        return out_l[:2]

                    def _draw_pill(lines_t: list[str], font, y_center: int, fill_rgba: tuple[int, int, int, int]) -> None:
                        if not lines_t:
                            return
                        line_hs, line_ws = [], []
                        for ln in lines_t:
                            bb = draw.textbbox((0, 0), ln, font=font)
                            line_ws.append(bb[2] - bb[0])
                            line_hs.append((bb[3] - bb[1]) + 10)
                        box_w = min(W - 80, max(line_ws) + 64)
                        box_h = sum(line_hs) + 32
                        x0 = (W - box_w) // 2
                        y0 = y_center - box_h // 2
                        draw.rounded_rectangle([x0, y0, x0 + box_w, y0 + box_h], radius=24, fill=fill_rgba, outline=(255, 255, 255, 95), width=2)
                        cy = y0 + 16
                        for ln, lh, lw in zip(lines_t, line_hs, line_ws):
                            draw.text(((W - lw) // 2, cy), ln, font=font, fill=(255, 255, 255, 255))
                            cy += lh

                    _draw_pill(_wrap(top_txt, f_top, W - 160), f_top, 185, (15, 23, 42, 205))
                    _draw_pill(_wrap(cta_txt, f_bot, W - 160), f_bot, 1585, (79, 70, 229, 220))
                    img.save(out_png)
                    return out_png
                except Exception as exc_o:
                    print(f"  -> [WARN] Short banner overlay skipped: {exc_o}", flush=True)
                    return None

            def _build_highlight_short(src_mp4: Path, dest_short: Path, target_sec: float = 20.0, lang_name: str = "English", short_title: str = "") -> bool:
                if dest_short.exists() and dest_short.stat().st_size > 0 and not any_new_renders:
                    print(f"  -> Skipping existing highlight short: {dest_short.name}", flush=True)
                    return True
                # Probe source duration
                pr = subprocess.run([ffmpeg_s, "-i", str(src_mp4)], capture_output=True, text=True, check=False)
                m_d = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", pr.stderr or "")
                total_s = (int(m_d.group(1)) * 3600 + int(m_d.group(2)) * 60 + float(m_d.group(3))) if m_d else 30.0
                if total_s <= target_sec + 1.0:
                    segs = [(0.15, max(1.0, total_s - 0.15))]
                else:
                    # Pick 4 engaging ~5s highlight beats spread across hook, rising action, peak & payoff
                    n_beats = 4
                    beat_len = round(target_sec / n_beats, 2)
                    anchors = [0.02, 0.30, 0.58, 0.80]
                    segs = []
                    for frac in anchors:
                        st_t = round(max(0.15, min(total_s - beat_len - 0.1, total_s * frac)), 2)
                        segs.append((st_t, round(min(total_s, st_t + beat_len), 2)))
                ov_png = _make_short_banner_png(story_dir / f"_short_ov_{dest_short.stem}.png", short_title or str(storyboard.get("title") or ""), lang_name)
                v_parts, a_parts, concat_in = [], [], []
                for idx_s, (st_t, en_t) in enumerate(segs):
                    v_parts.append(
                        f"[0:v]trim=start={st_t}:end={en_t},setpts=PTS-STARTPTS,"
                        f"scale=-2:1920:flags=lanczos,crop=1088:1920:(iw-1088)/2:0,fps=24,setsar=1[v{idx_s}];"
                    )
                    a_parts.append(
                        f"[0:a]atrim=start={st_t}:end={en_t},asetpts=PTS-STARTPTS,"
                        f"aresample=48000,aformat=channel_layouts=stereo[a{idx_s}];"
                    )
                    concat_in.append(f"[v{idx_s}][a{idx_s}]")
                if ov_png and ov_png.exists():
                    fc = "".join(v_parts + a_parts) + "".join(concat_in) + f"concat=n={len(segs)}:v=1:a=1[vcat][aout];[vcat][1:v]overlay=0:0[vout]"
                    ff_in = ["-i", str(src_mp4), "-i", str(ov_png)]
                else:
                    fc = "".join(v_parts + a_parts) + "".join(concat_in) + f"concat=n={len(segs)}:v=1:a=1[vout][aout]"
                    ff_in = ["-i", str(src_mp4)]
                res_s = subprocess.run(
                    [
                        ffmpeg_s, "-y", "-nostdin", "-loglevel", "error",
                        *ff_in,
                        "-filter_complex", fc,
                        "-map", "[vout]", "-map", "[aout]",
                        "-c:v", "libx264", "-crf", "18", "-preset", "fast", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                        str(dest_short),
                    ],
                    capture_output=True,
                    check=False,
                    timeout=180,
                )
                if ov_png:
                    ov_png.unlink(missing_ok=True)
                return res_s.returncode == 0 and dest_short.exists() and dest_short.stat().st_size > 0

            short_sec = max(10.0, min(58.0, float(args.short_duration or 20.0)))
            print(f"\n=== Auto-creating {int(short_sec)}s vertical 9:16 Highlight Short(s) with persistent Top Title + Bottom CTA ===", flush=True)
            targets_for_short: list[tuple[str, Path, str, str]] = []
            if multilang_outputs:
                for ml_lang, ml_p in multilang_outputs:
                    l_slug = re.sub(r"[^a-zA-Z0-9]+", "_", ml_lang.lower()).strip("_")
                    loc_t = str(storyboard.get("title") or "")
                    loc_p = story_dir / f"localization_{l_slug}.json"
                    if loc_p.exists():
                        try:
                            loc_j = json.loads(loc_p.read_text(encoding="utf-8"))
                            loc_t = str((loc_j.get("youtube_packaging") or {}).get("title") or loc_j.get("title") or loc_t).strip()
                        except Exception:
                            pass
                    targets_for_short.append((f"final_short_{int(short_sec)}s_{l_slug}.mp4", ml_p, ml_lang, loc_t))
            else:
                src_main = bgm_mixed_mp4 if (bgm_mixed_mp4 and bgm_mixed_mp4.exists()) else final_mp4
                if src_main.exists():
                    base_lang = str(args.language or "English").split(",")[0].strip() or "English"
                    base_t = str((storyboard.get("youtube_packaging") or {}).get("title") or storyboard.get("title") or "").strip()
                    targets_for_short.append((f"final_short_{int(short_sec)}s.mp4", src_main, base_lang, base_t))
            for out_name, src_p, sh_lang, sh_title in targets_for_short:
                out_sp = story_dir / out_name
                if _build_highlight_short(src_p, out_sp, target_sec=short_sec, lang_name=sh_lang, short_title=sh_title):
                    short_outputs.append(out_sp)
                    print(f"  -> Built {int(short_sec)}s Highlight Short ({sh_lang}): {out_sp.name}", flush=True)

    lines = [
        f"Story Report: {storyboard.get('title')}",
        f"Folder: {story_dir}",
        "",
        f"{'Scene':<7} {'Title':<28} {'File':<36} {'Total Time':>10}",
        "-" * 85,
    ]
    for t in timings:
        lines.append(f"{t['scene']:<7} {t['title'][:28]:<28} {t['file'][:36]:<36} {t['total_sec']:>9.1f}s")
    lines.append("-" * 85)
    lines.append(f"Total end-to-end time ({len(timings)} scenes): {total_elapsed:.1f}s ({total_elapsed/60:.1f} min)")
    if stitched:
        lines.append(f"Stitched final video: {final_mp4}")
    if bgm_mixed_mp4:
        lines.append(f"With continuous BGM:  {bgm_mixed_mp4}")
    for up_res, up_p in upscaled_mp4s:
        lines.append(f"Upscaled ({up_res}):     {up_p}")
    for ml_lang, ml_path in multilang_outputs:
        lines.append(f"Localized ({ml_lang}):   {ml_path}")
    report = "\n".join(lines) + "\n"
    (story_dir / "story_timing.txt").write_text(report, encoding="utf-8")
    print("\n" + report)
    return 0


def _cancel_remote_gpu(args: argparse.Namespace) -> None:
    """Best-effort call to POST /gpu/cancel on Ctrl+C so orphaned GPU work releases VRAM & _gpu_lock immediately."""
    base_url = _resolve_vast_api_url(args)
    if not base_url:
        return
    headers = {"Accept": "application/json"}
    if args.api_key:
        headers["Authorization"] = f"Bearer {args.api_key}"
    req = urllib.request.Request(f"{base_url}/gpu/cancel", data=b"", headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        print(f"\nCancelled remote GPU job on {base_url}: {data}", file=sys.stderr)
    except Exception:
        pass


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nInterrupted (Ctrl+C) — cancelling active Vast.ai GPU job and freeing VRAM...", file=sys.stderr)
        try:
            _cancel_remote_gpu(parse_args())
        except Exception:
            pass
        raise SystemExit(130)
