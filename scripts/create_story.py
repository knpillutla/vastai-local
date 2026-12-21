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
import base64
import json
import os
import random
import re
import shutil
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
        choices=["auto", "flux", "qwen", "omnigen2", "zimage", "gemini", "openai"],
        default="zimage",
        help="First-pass image generation backend for character sheets, env plates, and standalone keyframes (default: zimage on Vast.ai GPU; override with flux, qwen, gemini, or openai).",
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
        choices=["edge", "ltx", "none"],
        default="edge",
        help="Documentary voiceover engine: 'edge' (default — free Microsoft Azure/Edge Neural TTS for 100%% consistent studio voice over LTX Foley), 'ltx' (native LTX-2.5 narration), or 'none' (pure visuals + Foley/BGM).",
    )
    parser.add_argument(
        "--tts-dialogue",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Lock a permanent Edge-TTS studio voice per character across every scene & web-series episode, synthesize scene_XX_dialogue.mp3 upfront, lock motion duration to dialogue length, and feed to LTX-2.5 for lip sync (auto-ON for --webseries & shortfilm; use --no-tts-dialogue to use native LTX-2.5 audio).",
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
        choices=["pip", "slide", "none"],
        default="pip",
        help="How to display GPS route maps on documentaries: 'pip' (default — sleek Picture-in-Picture animated mini-map + localized lower-third GPS/distance/transport overlay directly over live footage), 'slide' (full-screen map transitions between scenes), or 'none'.",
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


def _style_visual_directives(style: str) -> tuple[str, str]:
    """Load (turnaround_sheet_style, keyframe_style) from prompts/common/styles.json."""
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
) -> dict:
    prompt_text = _llm_prompt_instructions(
        theme, num_scenes, duration, style, language, total_duration, video_type, video_format, native_script=native_script, end_frames=end_frames, song_context=song_context, doc_mode=doc_mode, narrator=narrator, itinerary_days=itinerary_days, itinerary_type=itinerary_type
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
            return _parse_json_lenient(raw_text)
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
                    theme, num_scenes, duration, style, language, total_duration, video_type, video_format, native_script=native_script, end_frames=end_frames, song_context=song_context, doc_mode=doc_mode, narrator=narrator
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
    for model_name in ("gemini-3.1-flash-image", "gemini-nano-banana-3", "gemini-3-pro-image"):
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
    for model_name in ("gemini-3.1-flash-image", "gemini-nano-banana-3", "gemini-3-pro-image"):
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
    for model_name in ("gemini-3.1-flash-image", "gemini-nano-banana-3", "gemini-3-pro-image"):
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
        "lighting, body language, posture, and facial expression of this scene:\n"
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
        setting_line = (
            f"Reference Image {env_idx} is the EXACT empty location/environment set plate ({setting or 'story set'}): "
            "place the characters naturally INSIDE this exact room/location, strictly preserving its walls, windows, "
            "furniture, plants, decor, and lighting (COMPLETELY IGNORE the plain gray studio wall in the character sheets!). "
        )
    else:
        setting_line = f"Environment (IGNORE the plain gray studio wall in the reference sheets): {setting}. " if setting else ""
    mood_check = f"{setting} {scene_prompt}".lower()
    is_dark_or_warm = (
        (style or "").lower().strip() in {"mythological_realism", "cyberpunk_scifi", "noir", "psytrance_concert"}
        or any(
            k in mood_check
            for k in ("night", "midnight", "sunset", "sunrise", "golden hour", "candle", "neon", "moonlight", "dimly lit", "evening lamp", "temple", "fire", "torch", "storm", "divine")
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
        if not vast_api_url:
            print("  Error: Cannot reach Vast.ai API URL for local GPU image editing.", file=sys.stderr)
            return None
        print(f"  Creating scene keyframe on Vast.ai GPU ({image_backend}, {width}x{height}) -> {dest_path.name}")
        return generate_image_vast_api(
            vast_api_url, image_backend, local_prompt, dest_path, ref_images=local_refs, width=width, height=height, seed=seed, api_key=vast_api_key
        )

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

    gemini_key, openai_key = get_llm_keys(args.config)
    llm_backend = "local" if args.llm_model else args.llm_backend

    if llm_backend == "local":
        print(f"Generating '{args.video_type}' storyboard using Vast.ai local Ollama Multi-LLM Router...")
        sb = generate_storyboard_local_router(args)
        if sb:
            return sb
        raise RuntimeError("Local Ollama Multi-LLM Router failed or Vast.ai API URL could not be reached.")

    if llm_backend in {"auto", "gemini"} and gemini_key:
        print(f"Generating '{args.video_type}' storyboard using Gemini API...")
        try:
            return generate_storyboard_gemini(
                gemini_key, args.theme, args.scenes, args.duration, args.style, args.language, args.total_duration, args.video_type, args.video_format, native_script=bool(args.native_script), end_frames=bool(args.end_frames), song_context=song_context, doc_mode=args.doc_mode, narrator=args.narrator, itinerary_days=args.days, itinerary_type=args.itinerary_type
            )
        except Exception as exc:
            print(f"Warning: Gemini API failed ({exc}); trying next backend...", file=sys.stderr)

    if llm_backend in {"auto", "openai"} and openai_key:
        print(f"Generating '{args.video_type}' storyboard using OpenAI API...")
        try:
            return generate_storyboard_openai(
                openai_key, args.theme, args.scenes, args.duration, args.style, args.language, args.total_duration, args.video_type, args.video_format, native_script=bool(args.native_script), end_frames=bool(args.end_frames), song_context=song_context, doc_mode=args.doc_mode, narrator=args.narrator
            )
        except Exception as exc:
            print(f"Warning: OpenAI API failed ({exc}); trying next backend...", file=sys.stderr)

    if llm_backend == "auto":
        try:
            print(f"Trying Vast.ai local Ollama Multi-LLM Router for '{args.video_type}' storyboard...")
            sb = generate_storyboard_local_router(args)
            if sb:
                return sb
        except Exception as exc:
            print(f"Warning: Local Ollama router unavailable ({exc}); falling back to built-in storyboard.", file=sys.stderr)

    fallback_dur = args.duration or 8
    fallback_scenes = args.scenes or (max(2, round(args.total_duration / fallback_dur)) if args.total_duration else 4)
    return generate_storyboard_fallback(f"{args.theme} {args.language}".strip(), fallback_scenes, fallback_dur, args.style)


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
    volume: float = 0.15,
    ssh_alias: str | None = None,
) -> bool:
    """Mix one continuous instrumental BGM track softly underneath LTX-2.5 spoken dialogue + SFX."""
    if not video_path.exists() or not bgm_path.exists():
        return False
    filter_complex = (
        f"[1:a]volume={volume:.3f}[bgm];"
        f"[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
    )
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        try:
            subprocess.run(
                [
                    ffmpeg, "-y",
                    "-i", str(video_path),
                    "-stream_loop", "-1", "-i", str(bgm_path),
                    "-filter_complex", filter_complex,
                    "-map", "0:v:0", "-map", "[aout]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest",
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
        return False
    return False


def stitch_videos(scene_files: list[Path], output_file: Path, ssh_alias: str | None = None) -> bool:
    if len(scene_files) < 2:
        return False

    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        concat_list = output_file.parent / "concat_list.txt"
        lines = [f"file '{p.resolve().as_posix()}'" for p in scene_files]
        concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")
        # Mixed sources (e.g., animated GPS map_*.mp4 + LTX scene_*.mp4) can have different timebases/sample rates;
        # normalize cleanly so downstream filters (thumbnail prepend, BGM mix) never stall on DTS mismatches!
        has_mixed_sources = any(p.name.startswith("map_") for p in scene_files)
        try:
            if has_mixed_sources:
                cmd_st = [
                    ffmpeg, "-y", "-nostdin", "-loglevel", "error",
                    "-f", "concat", "-safe", "0", "-i", str(concat_list),
                    "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-r", "24", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                    "-movflags", "+faststart",
                    str(output_file),
                ]
            else:
                cmd_st = [
                    ffmpeg, "-y", "-nostdin", "-loglevel", "error",
                    "-f", "concat", "-safe", "0", "-i", str(concat_list),
                    "-c", "copy", str(output_file),
                ]
            subprocess.run(cmd_st, check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=240)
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
    if vt_slug == "documentary":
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
    sub_bucket = _slug(doc_mode if vt_slug == "documentary" else style, "default")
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
    dmode = args.doc_mode if vtype == "documentary" else ""
    lang = args.language.strip() or "English"
    ws_note = f" for recurring web-series '{args.webseries}'" if args.webseries else ""
    mode_note = f" (documentary sub-mode: {dmode})" if dmode and dmode != "auto" else ""
    mode_brief = ""
    if vtype == "documentary" and dmode and dmode != "auto":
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
                    "tts_voice": ("--tts-voice",),
                    "tts_rate": ("--tts-rate",),
                    "map_transitions": ("--map-transitions", "--no-map-transitions"),
                    "map_style": ("--map-style",),
                    "map_overlay": ("--map-overlay",),
                    "create_short": ("--create-short",),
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

        if gemini_key_s and (not custom_lyrics or not args.suno_tags.strip()):
            spec = suno_music.generate_song_spec_gemini(
                gemini_key_s,
                args.theme,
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
        args.video_type.lower().strip() == "documentary"
        and args.tts_narrator == "edge"
        and len(doc_languages) > 1
        and not args.audio
    )
    if is_multilang_doc:
        args.language = doc_languages[0]
        print(f"=== Multi-Language Documentary Mode: {', '.join(doc_languages)} (1 GPU render -> {len(doc_languages)} localized final MP4s) ===", flush=True)

    # Documentary mode: skip human turnaround sheets & single-room env-plate lock unless explicit cast/webseries is used
    if args.video_type.lower().strip() == "documentary" and not args.webseries and not args.cast_dir and not args.char:
        args.no_char_sheets = True
        args.no_env_ref = True
    if (args.days or args.itinerary_type) and args.video_type.lower().strip() == "documentary" and args.doc_mode == "auto":
        args.doc_mode = "itinerary"
    if args.video_type.lower().strip() == "documentary" and _resolve_doc_mode(args.doc_mode, args.theme) == "top_10" and args.scenes is None:
        args.scenes = 10
        print("  -> Top 10 Documentary Mode: locking exact 10 scenes (#1 through #10).", flush=True)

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
    gemini_key, openai_key = get_llm_keys(args.config)
    vast_api_url = _resolve_vast_api_url(args)
    image_backend = args.image_backend
    ref_images: list[Path] = []
    image_timings: list[dict] = []
    img_stage_start = time.perf_counter()

    def _gen_char_sheet(cname: str, prompt_text: str, dest_p: Path, seed_val: int = 42) -> Path | None:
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

        # Generate or reuse a clean empty Environment Set Plate (env_*.png) — auto-matches existing webseries assets
        # when the storyboard stays in a recurring location, OR creates & saves a new asset plate for a brand-new location!
        env_plate_path: Path | None = None
        if not args.no_auto_image and not args.no_char_sheets and not args.no_env_ref and not args.image:
            dest_env_plate = story_dir / "env_01_setting.png"
            if args.env_image:
                src_env = Path(args.env_image).expanduser()
                if src_env.exists():
                    if not dest_env_plate.exists():
                        shutil.copy2(src_env, dest_env_plate)
                    env_plate_path = dest_env_plate
                    print(f"  Reusing locked environment set plate <- {src_env.name}")
            elif series_assets_dir and series_cast_dir and (series_cast_dir / "series_bible.json").exists():
                # Auto-match storyboard['setting'] against saved locations in series_bible.json
                try:
                    bdata = json.loads((series_cast_dir / "series_bible.json").read_text(encoding="utf-8"))
                    saved_locs = list(bdata.get("locations") or [])
                    if not saved_locs and bdata.get("setting") and (series_assets_dir / "env_01_setting.png").exists():
                        saved_locs = [{"file": "env_01_setting.png", "description": str(bdata.get("setting"))}]
                    cur_set_words = set(re.findall(r"[a-z]{4,}", str(storyboard.get("setting") or "").lower())) - {"with", "from", "that", "this", "warm", "bright", "natural", "light", "daylight", "morning", "modern", "clean", "soft"}
                    best_match: tuple[int, Path] | None = None
                    for loc in saved_locs:
                        lfile = series_assets_dir / str(loc.get("file") or "")
                        if not lfile.exists():
                            continue
                        lwords = set(re.findall(r"[a-z]{4,}", str(loc.get("description") or "").lower())) - {"with", "from", "that", "this", "warm", "bright", "natural", "light", "daylight", "morning", "modern", "clean", "soft"}
                        overlap = len(cur_set_words & lwords)
                        if overlap >= 2 and (best_match is None or overlap > best_match[0]):
                            best_match = (overlap, lfile)
                    if best_match is not None:
                        if not dest_env_plate.exists():
                            shutil.copy2(best_match[1], dest_env_plate)
                        env_plate_path = dest_env_plate
                        print(f"  Matched existing webseries location asset <- {best_match[1].name}")
                except Exception:
                    pass
            elif args.reuse_env and args.cast_dir:
                cast_env = Path(args.cast_dir).expanduser() / "env_01_setting.png"
                if cast_env.exists():
                    if not dest_env_plate.exists():
                        shutil.copy2(cast_env, dest_env_plate)
                    env_plate_path = dest_env_plate
                    print(f"  Reusing recurring series environment plate from --cast-dir <- {cast_env.name}")
            if env_plate_path is None:
                if dest_env_plate.exists() and dest_env_plate.stat().st_size > 0:
                    print(f"  Reusing existing environment plate -> {dest_env_plate.name}")
                    env_plate_path = dest_env_plate
                elif storyboard.get("setting"):
                    env_setting_str = str(storyboard.get("setting") or "").strip()
                    _, env_frame_style = _style_visual_directives(args.style)
                    ew, eh = (1088, 1920) if video_format == "short" else (1920, 1088)
                    env_aspect = "tall 9:16 vertical architectural frame" if video_format == "short" else "16:9 widescreen architectural frame"
                    # Distilled image models (Z-Image-Turbo / FLUX) attend to nouns even after "NO/ZERO" —
                    # NEVER write "portrait", "people", "humans", or "characters" in an empty-room prompt!
                    env_prompt = (
                        f"Wide-angle architectural interior photography of an unoccupied, vacant space ({env_aspect}), "
                        f"real-estate listing photo showing only furniture, walls, windows, floor, plants, and decor, "
                        f"{env_frame_style}, strictly matching: {env_setting_str}. "
                        f"Clean unobstructed center space, crisp architectural lines, natural lighting."
                    )
                    env_backend = (
                        image_backend
                        if "--image-backend" in sys.argv[1:]
                        else ("flux" if vast_api_url else image_backend)
                    )
                    print(f"\n=== Generating empty environment set plate ({env_backend}) -> {dest_env_plate.name} ===")
                    t_env = time.perf_counter()
                    if env_backend in LOCAL_GPU_IMAGE_BACKENDS and vast_api_url:
                        env_gen = generate_image_vast_api(
                            vast_api_url, env_backend, env_prompt, dest_env_plate, width=ew, height=eh, seed=random.randint(1, 999999), api_key=args.api_key
                        )
                    else:
                        env_gen = _gen_char_sheet("Environment", env_prompt, dest_env_plate, seed_val=random.randint(1, 999999))
                    env_sec = round(time.perf_counter() - t_env, 2)
                    if env_gen and env_gen.exists():
                        print(f"  -> Done in {env_sec:.1f}s ({env_gen.name})")
                        image_timings.append({"kind": "env_plate", "file": env_gen.name, "elapsed_sec": env_sec})
                        env_plate_path = env_gen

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
        has_img_backend = bool(gemini_key or openai_key or vast_api_url)
        if args.no_char_sheets and not args.image and not args.no_auto_image and has_img_backend:
            explicit_img_flag = "--image-backend" in sys.argv[1:]
            if explicit_img_flag and image_backend != "auto":
                direct_backend = image_backend
            elif args.video_type.lower().strip() == "documentary" and gemini_key:
                # Gemini has far superior real-world monument, landmark, city & historical accuracy
                direct_backend = "gemini"
            elif vast_api_url:
                # FLUX produces rich architectural, interior & scenery visuals locally
                direct_backend = "flux"
            else:
                direct_backend = "gemini" if gemini_key else "openai"
            width, height = (1088, 1920) if video_format == "short" else (1920, 1088)
            aspect_desc = "tall 9:16 vertical frame" if video_format == "short" else "16:9 widescreen frame"
            setting_str = str(storyboard.get("setting") or "").strip()
            print(f"\n=== Skipping character sheets (--no-char-sheets) — generating per-scene keyframes from prompts ({direct_backend}) ===")
            for sc in scenes:
                num = int(sc["scene_number"])
                if num in scene_keyframes:
                    continue
                if num > 1 and (
                    bool(sc.get("continue_from_previous_frame", False))
                    or (args.chain_frames and bool(sc.get("same_outfit_as_previous", True)))
                ):
                    print(f"  Scene {num}: will chain from Scene {num - 1}'s last video frame at render time.")
                    continue
                kf_dest = story_dir / f"scene_{num:02d}_keyframe.png"
                kf_prompt = sc.get("keyframe_prompt") or sc["prompt"]
                outfits = str(sc.get("outfits") or "").strip()

                # Include descriptions of on-screen characters so prompt-only generation stays consistent
                char_descs: list[str] = []
                if isinstance(raw_chars, list):
                    kf_low = kf_prompt.lower()
                    for ch in raw_chars:
                        cn = str(ch.get("name") or "").strip()
                        cd = str(ch.get("description") or "").strip()
                        if cn and cn.lower() in kf_low:
                            char_descs.append(f"{cn} ({cd})" if cd else cn)
                    if not char_descs:
                        for ch in raw_chars:
                            cn = str(ch.get("name") or "").strip()
                            cd = str(ch.get("description") or "").strip()
                            if cn:
                                char_descs.append(f"{cn} ({cd})" if cd else cn)
                cast_line = ("Characters: " + "; ".join(char_descs) + ". ") if char_descs else ""
                outfit_line = f"Outfits: {outfits}. " if outfits else ""
                setting_line = f"Environment: {setting_str}. " if setting_str else ""
                eyeline_line = (
                    "Follow the exact natural posture, seating/standing blocking, and camera framing described in the scene "
                    "with authentic expressions and crisp sharp focus on faces. "
                    if len(char_descs) >= 2
                    else ""
                )
                _, direct_frame_style = _style_visual_directives(str(sc.get("style") or args.style))
                if args.video_type.lower().strip() == "documentary" and str(sc.get("style") or args.style).lower().strip() in ("realistic", "default"):
                    direct_frame_style = (
                        "National Geographic / Netflix IMAX 65mm documentary cinema still, breathtaking rich dynamic "
                        "range, vibrant natural colors, crisp architectural & environmental detail, clean unobstructed "
                        "hero composition (no random blurry foreground photobombers), dramatic golden/daylight depth, subtle film grain"
                    )
                direct_prompt = (
                    f"Single {aspect_desc} {direct_frame_style} with "
                    f"lighting and color temperature strictly matching the scene's mood and setting, "
                    f"anatomically natural hands and grounded props, NO text or watermarks. "
                    f"{cast_line}{outfit_line}{setting_line}{eyeline_line}{kf_prompt}"
                )

                t_img = time.perf_counter()
                kf: Path | None = None
                if direct_backend in LOCAL_GPU_IMAGE_BACKENDS and vast_api_url:
                    print(f"  Generating scene keyframe on Vast.ai GPU ({direct_backend}, {width}x{height}) -> {kf_dest.name}")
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
                elif direct_backend == "openai" and openai_key:
                    kf = generate_reference_image_openai(openai_key, direct_prompt, kf_dest)
                img_sec = round(time.perf_counter() - t_img, 2)
                if kf and kf.exists():
                    print(f"  -> Done in {img_sec:.1f}s ({kf.name})")
                    image_timings.append({"kind": "keyframe", "file": kf.name, "elapsed_sec": img_sec})
                    scene_keyframes[num] = kf
        elif ref_images and not args.no_auto_image and has_img_backend:
            edit_backend = args.edit_backend_image
            mode_label = "start+end boundary keyframes (K0->K1->K2...)" if use_end_frames else "per-scene keyframes"
            print(f"\n=== Generating character-consistent {mode_label} (edit backend: {edit_backend}) ===")
            last_keyframe: Path | None = None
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

                should_chain = (
                    not use_end_frames
                    and num > 1
                    and (bool(sc.get("continue_from_previous_frame", False)) or (args.chain_frames and carry_outfit))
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
                    prev_ref = last_keyframe if carry_outfit else None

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
                                for pat in (f"{cn} not visible", f"{cn} is not visible", f"{cn} off-screen", f"{cn} is off-screen", f"without {cn}")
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

                    t_img = time.perf_counter()
                    kf = generate_scene_keyframe(
                        gemini_key,
                        openai_key,
                        scene_refs,
                        kf_prompt,
                        kf_dest,
                        outfits=outfits,
                        prev_keyframe=prev_ref,
                        video_format=video_format,
                        image_backend=edit_backend,
                        vast_api_url=vast_api_url,
                        vast_api_key=args.api_key,
                        seed=random.randint(1, 999999),
                        setting=str(storyboard.get("setting") or "").strip(),
                        ref_labels=scene_labels,
                        style=str(sc.get("style") or args.style),
                        env_image=env_plate_path if (num == 1 or carry_outfit) else None,
                    )
                    img_sec = round(time.perf_counter() - t_img, 2)
                    if kf and kf.exists():
                        if num == 1 or not carry_outfit:
                            upfront_color_anchor = kf
                        elif upfront_color_anchor:
                            _match_color_balance(kf, upfront_color_anchor)
                        print(f"  -> Done in {img_sec:.1f}s ({kf.name})")
                        image_timings.append({"kind": "keyframe", "file": kf.name, "elapsed_sec": img_sec})
                        scene_keyframes[num] = kf
                        last_keyframe = kf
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

    # Pre-generate ALL Studio Edge-TTS narrations upfront in one CPU batch BEFORE GPU video rendering starts
    # so the entire TTS Narration stage completes 100% green and locks exact scene durations before spending GPU time.
    use_edge_tts_global = (
        args.video_type.lower().strip() == "documentary"
        and args.tts_narrator == "edge"
        and not args.audio
    )
    prefetched_tts: dict[int, tuple[Path, float, str]] = {}
    if use_edge_tts_global:
        import tts_narrator as tts_mod  # noqa: E402

        print(f"\n=== Preparing Studio Edge-TTS Voiceovers for {len(scenes)} scenes ({args.language}) ===", flush=True)
        dur_updated = False
        for sc_tts in scenes:
            t_num = int(sc_tts["scene_number"])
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
            )
            if mp3_p:
                prefetched_tts[t_num] = (mp3_p, narr_dur, voice_used)
                tag_s = "Reusing" if existed else "Generated"
                print(f"  -> {tag_s} Scene {t_num} Edge-TTS ({voice_used}, {narr_dur:.1f}s): {mp3_p.name}", flush=True)
                # Lock scene motion duration directly to actual voiceover pacing (+1s breathing room, clamped 4..12s)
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

    # Studio Character Voice Lock (--tts-dialogue): assign permanent per-character voices (persisted in
    # storyboard.json + series_bible.json) and synthesize scene_XX_dialogue.mp3 upfront before GPU render
    # so the SAME character ALWAYS has the EXACT same voice across every scene & web-series episode!
    vtype_low = args.video_type.lower().strip()
    is_dialogue_type = vtype_low not in {"documentary", "music_video", "dance", "concert", "jam_session", "devotional", "psytrance"}
    if args.tts_dialogue is None:
        use_tts_dialogue_global = bool(is_dialogue_type and (args.webseries or vtype_low == "shortfilm") and not args.audio)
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
            print(f"  -> {cname}: {vcfg['voice']} (pitch={vcfg.get('pitch', '+0Hz')}, {vcfg.get('gender')})", flush=True)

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

    for sc in scenes:
        num = int(sc["scene_number"])
        title = sc.get("title", f"Scene {num}")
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
        elif args.video_type.lower().strip() == "documentary" and args.tts_narrator == "ltx" and args.narrator in ("male", "female") and not args.audio:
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
        chain_continue = bool(args.chain_frames and bool(sc.get("same_outfit_as_previous", True)))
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
        audio_offset += dur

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
        else:
            file_name = "unknown.mp4"

        timings.append({"scene": num, "title": title, "file": file_name, "duration_sec": dur, "total_sec": elapsed})
        print(f"  -> MP4 done in {elapsed:.1f}s ({file_name}, {dur}s clip)")

    # Animated 1080p GPS Maps for documentaries:
    #   - `--map-overlay pip` (default): Picture-in-Picture animated mini-map (top-right) + localized lower-third
    #     GPS/distance(km+mi)/transport card (bottom-left) overlaid directly on live footage (zero silent cutaways!)
    #   - `--map-overlay slide`: full-screen animated map clips interleaved between scenes
    stitch_list = list(scene_mp4s)
    eff_doc_mode, _, default_wants_map = prompt_loader.load_doc_mode_directive(args.doc_mode, args.theme)
    use_map_transitions = (
        args.map_transitions
        if args.map_transitions is not None
        else (args.video_type.lower().strip() == "documentary" and default_wants_map)
    )
    gps_stops: list[dict] = []
    stop_to_scene_idx: list[int] = []
    if use_map_transitions and args.map_overlay != "none" and len(scene_mp4s) == len(scenes):
        for idx_sc, sc_item in enumerate(scenes):
            loc = sc_item.get("location")
            if isinstance(loc, dict) and loc.get("lat") is not None and loc.get("lon") is not None:
                try:
                    gps_stops.append(
                        {
                            "name": str(loc.get("name") or sc_item.get("title") or f"Stop {len(gps_stops) + 1}"),
                            "subtitle": str(loc.get("subtitle") or ""),
                            "transport": str(loc.get("transport") or ""),
                            "lat": float(loc["lat"]),
                            "lon": float(loc["lon"]),
                        }
                    )
                    stop_to_scene_idx.append(idx_sc)
                except (TypeError, ValueError):
                    pass
        if len(gps_stops) >= 2 and args.map_overlay == "slide":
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
                            duration_sec=2.6,
                            map_style=args.map_style,
                            tour_title=str(storyboard.get("title") or ""),
                        )
                        if ok_map:
                            new_maps_rendered += 1
                            print(f"  -> Map transition {map_mp4.name} ({gps_stops[s_idx]['name']}) in {time.perf_counter() - t_mp:.1f}s", flush=True)
                            interleaved.append(map_mp4)
                interleaved.append(mp4_p)
            stitch_list = interleaved
        elif len(gps_stops) >= 2 and args.map_overlay == "pip" and not is_multilang_doc:
            import render_map_transition as rmt  # noqa: E402

            print(f"\n=== Applying PiP animated mini-map + GPS/distance/transport overlays ({args.map_style} theme) ===", flush=True)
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

    any_new_renders = any(float(t.get("total_sec") or 0.0) > 0.0 for t in timings) or (locals().get("new_maps_rendered", 0) > 0)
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
                        f"  -> Muxed studio-quality audio ({Path(args.audio).name}) seamlessly in {time.perf_counter() - t_mx:.1f}s",
                        flush=True,
                    )
            thumb_cover = story_dir / "thumbnail.png"
            if args.prepend_thumbnail and thumb_cover.exists() and thumb_cover.stat().st_size > 0:
                print(f"Prepending {thumb_cover.name} cover frame at 0:00 (encoding 1080p)...", flush=True)
                t_th = time.perf_counter()
                if prepend_thumbnail_frame(final_mp4, thumb_cover, duration_sec=0.12):
                    print(
                        f"  -> Prepended {thumb_cover.name} as 0.12s cover frame at 0:00 in {time.perf_counter() - t_th:.1f}s",
                        flush=True,
                    )
    active_final = final_mp4

    bgm_mixed_mp4: Path | None = None
    if stitched and args.bgm:
        bgm_file = Path(args.bgm).expanduser()
        if bgm_file.exists():
            bgm_out = story_dir / "final_story_with_bgm.mp4"
            if bgm_out.exists() and bgm_out.stat().st_size > 0 and not any_new_renders:
                print(f"Skipping BGM mix (already exists): {bgm_out.name}", flush=True)
                bgm_mixed_mp4 = bgm_out
                active_final = bgm_out
            else:
                print(f"Mixing continuous BGM ({bgm_file.name}, vol={args.bgm_volume}) -> {bgm_out.name}...", flush=True)
                t_bg = time.perf_counter()
                if mix_bgm_audio(active_final, bgm_file, bgm_out, volume=args.bgm_volume, ssh_alias=ssh_alias):
                    print(f"  -> BGM mix done in {time.perf_counter() - t_bg:.1f}s ({bgm_out.name})", flush=True)
                    bgm_mixed_mp4 = bgm_out
                    active_final = bgm_out
        else:
            print(f"Warning: --bgm file not found: {bgm_file}", file=sys.stderr)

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
                )
                if mp3_p and tts_mod.mix_narration_onto_video(raw_mp4, mp3_p, output_path=narr_scene_mp4, foley_volume=0.45):
                    # In PiP mode, apply PiP mini-map + localized attraction lower-third GPS/distance/transport card!
                    if len(gps_stops) >= 2 and args.map_overlay == "pip" and idx_s in {sc_i: s_i for s_i, sc_i in enumerate(stop_to_scene_idx)}:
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
                if lang_ok and args.prepend_thumbnail and thumb_ml.exists() and thumb_ml.stat().st_size > 0:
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
    short_outputs: list[Path] = []
    if args.create_short and video_format == "long":
        ffmpeg_s = _find_ffmpeg()
        if ffmpeg_s:
            def _build_highlight_short(src_mp4: Path, dest_short: Path, target_sec: float = 20.0) -> bool:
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
                fc = "".join(v_parts + a_parts) + "".join(concat_in) + f"concat=n={len(segs)}:v=1:a=1[vout][aout]"
                res_s = subprocess.run(
                    [
                        ffmpeg_s, "-y", "-nostdin", "-loglevel", "error",
                        "-i", str(src_mp4),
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
                return res_s.returncode == 0 and dest_short.exists() and dest_short.stat().st_size > 0

            short_sec = max(10.0, min(58.0, float(args.short_duration or 20.0)))
            print(f"\n=== Auto-creating {int(short_sec)}s vertical 9:16 Highlight Short(s) from 16:9 Long ===", flush=True)
            targets_for_short: list[tuple[str, Path]] = []
            if multilang_outputs:
                for ml_lang, ml_p in multilang_outputs:
                    l_slug = re.sub(r"[^a-zA-Z0-9]+", "_", ml_lang.lower()).strip("_")
                    targets_for_short.append((f"final_short_{int(short_sec)}s_{l_slug}.mp4", ml_p))
            else:
                src_main = bgm_mixed_mp4 if (bgm_mixed_mp4 and bgm_mixed_mp4.exists()) else final_mp4
                if src_main.exists():
                    targets_for_short.append((f"final_short_{int(short_sec)}s.mp4", src_main))
            for out_name, src_p in targets_for_short:
                out_sp = story_dir / out_name
                if _build_highlight_short(src_p, out_sp, target_sec=short_sec):
                    short_outputs.append(out_sp)
                    print(f"  -> Built {int(short_sec)}s Highlight Short: {out_sp.name}", flush=True)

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
