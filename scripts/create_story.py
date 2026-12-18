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
        default="romantic funny skit between wife and husband in telugu with south indian male and female in mid 20s",
        help="High-level theme/concept for the short film or web-series episode.",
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
        default="720p",
        help="Video resolution: '720p' (default, ~2.5x faster: 1280x768 long / 768x1280 short) or '1080p' (1920x1088 / 1088x1920).",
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
        default="auto",
        help="Image generation backend for character sheets (and scene keyframes unless --edit-backend-image is set).",
    )
    parser.add_argument(
        "--edit-backend-image",
        choices=["auto", "flux", "qwen", "omnigen2", "zimage", "gemini", "openai"],
        default="flux",
        help="Backend for multi-reference scene keyframe editing (default: flux on Vast.ai GPU).",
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
        "--restore-chained-frames",
        action="store_true",
        help="Run FLUX/Qwen identity-restoration pass on chained last frames (useful for very long 8+ hop continuous scenes; off by default since -sseof -0.20 frames are already crisp).",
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
        "--upscale",
        choices=["none", "1080p", "4k"],
        default="none",
        help="Optional fast Lanczos+sharpen upscale of the final stitched video ('1080p' or '4k').",
    )
    parser.add_argument(
        "--tight-cuts",
        action="store_true",
        help="Trim excess trailing silence beyond ~1.2s after speech ends on middle shots (~1.8s on final shot) for snappy Shorts pacing.",
    )
    parser.add_argument("--storyboard-file", default=None, help="Use an existing storyboard.json instead of generating one.")
    parser.add_argument("--dry-run", action="store_true", help="Generate and save storyboard.json without calling the video API.")
    parser.add_argument("--dest", default=default_dest, help=f"Base output folder (default: {default_dest}).")
    return parser.parse_args()


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", text.lower()).strip("_")
    return (slug[:40] or "story") + "_" + datetime.now().strftime("%Y%m%d_%H%M%S")


TYPE_DIRECTIVES: dict[str, tuple[str, str]] = {
    "dance": (
        "world-class film choreographer and dance director",
        "CHOREOGRAPHY IS #1: Design a continuous, flowing multi-scene dance sequence! For EVERY scene, describe "
        "specific, vivid dance choreography (synchronized footwork, hand mudras/gestures, graceful front-facing or "
        "3/4-angle partner turns — NEVER full 360-degree back-turning spins that hide faces from the camera, expressive "
        "torso/head movements, flowing fabric motion), smooth camera moves (arcs <= 45 degrees), and energetic "
        "musical/percussion audio cues (beats, drums, ankle bells, melody). Keep ONE clear continuous dance groove per "
        "clip so faces, limbs, and outfits stay rock-solid. Do NOT force spoken dialogue unless the theme asks for it.",
    ),
    "music_video": (
        "visionary music video director and choreographer",
        "VISUAL RHYTHM & CHOREOGRAPHY ARE #1: Blend stylized performance shots, rhythmic front-facing/3/4-angle dance "
        "choreography, dramatic lighting/VFX synced to the beat, expressive close-ups matching the exact mood of the "
        "theme (fierce/intense/focused for epic/Tandav/action themes — NEVER smiling or laughing unless the theme is "
        "explicitly joyful or romantic), and smooth cinematic camera movement (push-ins, pull-backs, gentle arcs <= 45 "
        "degrees — NEVER 360-degree back-turning spins or full camera orbits behind the subject). Use ONE continuous "
        "pose/action per clip (never jump from standing dance to seated meditation mid-clip) and lock exact skin tone, "
        "markings, and held props across every scene.",
    ),
    "skit": (
        "award-winning rom-com & comedy skit writer-director",
        "DIALOGUE QUALITY IS #1: Every line must feel like real, snappy, flirty banter — packed with witty everyday "
        "spoken slang, playful teasing, comedic timing, expressive facial reactions (eye-rolls, smirks, laughs), "
        "and punchy comebacks (1-2 short lines per scene so speech fits comfortably inside the clip duration).",
    ),
    "shortfilm": (
        "acclaimed cinematic short-film writer and director",
        "STORY ARC & CINEMA ARE #1: Craft a compelling emotional mini-arc (setup -> tension/twist -> climax -> "
        "memorable payoff) with natural, punchy dialogue, rich cinematography, motivated camera moves, and immersive "
        "ambient sound design.",
    ),
    "mythology": (
        "epic mythological film director",
        "GRANDEUR & AUTHENTICITY ARE #1: Preserve exact traditional iconography, sacred ornaments, costumes, skin tone, "
        "sacred markings, and held props (e.g., Trishul, Damaru) across every scene; keep the deity's face visible "
        "(front or 3/4 angle, camera arcs <= 45 degrees — NEVER 360-degree back-turning spins); enforce authentic "
        "emotional expressions (fierce, intense, deeply focused, or serenely divine — NEVER casual smiling, grinning, "
        "or laughing); use ONE majestic continuous pose/action per clip with slow cinematic camera moves, luminous "
        "divine VFX/lighting, and resonant orchestral or traditional percussion soundscapes.",
    ),
    "commercial": (
        "luxury commercial & brand film director",
        "VISUAL IMPACT IS #1: Use ultra-crisp hero framing, slow-motion kinetic reveals, dramatic studio lighting, "
        "and punchy sound design.",
    ),
    "concert": (
        "world-class live concert & festival film director",
        "LIVE STAGE ENERGY & LIGHTING ARE #1: Direct electrifying live concert cinematography — soaring wide stage "
        "reveals, tight performer/DJ/vocalist close-ups with passionate expressions, synchronized volumetric laser "
        "beams, crowd silhouettes, smoke/haze, and booming live music/vocals/crowd acoustics synced to the beat. "
        "Do NOT force spoken conversation unless requested.",
    ),
    "jam_session": (
        "acclaimed live-studio music & acoustic jam-session director",
        "CASUAL BAND / FRIENDS MUSICAL CHEMISTRY & GROOVE ARE #1: Capture a band or group of friends casually hanging out, "
        "singing together, and jamming live with acoustic/live instruments (acoustic guitar, tabla/cajon, bamboo flute, "
        "keyboard, percussion) in a cozy studio, living room, or terrace — musicians locking eyes, smiling, nodding to the "
        "rhythm, sharing chorus vocals, expressive natural singing, authentic live room acoustics, and smooth cinematic "
        "slider moves. Keep instruments and hand positions physically grounded and consistent across scenes.",
    ),
    "devotional": (
        "reverent spiritual, devotional & mythological music video director",
        "SACRED DEVOTION & SPIRITUAL AWE ARE #1: Blend authentic devotional/spiritual reverence with epic mythological "
        "imagery — glowing temple oil lamps (diyas), rising incense smoke, sacred chants/bhajans/mantras/devotional "
        "singing vocals, serene or transcendent expressions (NEVER casual goofy grinning), luminous divine rays, "
        "sacred iconography, flowing silk garments, and slow majestic camera movements synced to resonant devotional music.",
    ),
}


def _style_visual_directives(style: str) -> tuple[str, str]:
    """Return (turnaround_sheet_style, scene_frame_style) tailored to --style (anime, 3d_pixar, realistic, etc.)."""
    s = (style or "realistic").lower().strip()
    if s == "anime":
        return (
            "high-budget Japanese 2D cel-shaded anime character turnaround sheet, crisp clean ink lineart, vibrant anime shading, expressive anime eyes, Makoto Shinkai / Studio Ghibli quality, NOT live-action photo or 3D CGI",
            "high-budget Japanese 2D cel-shaded anime film still, crisp clean ink lineart, rich hand-painted anime backgrounds, expressive anime faces, Makoto Shinkai / Studio Ghibli quality, NOT live-action photo or 3D CGI",
        )
    if s == "cartoon":
        return (
            "vibrant 2D animated series character model sheet, bold clean ink outlines, expressive cartoon proportions, crisp cel shading, NOT live-action photo",
            "vibrant 2D animated cartoon film still, bold clean ink outlines, expressive cartoon styling, rich colorful painted backgrounds, NOT live-action photo",
        )
    if s == "3d_pixar":
        return (
            "high-end 3D animated feature film character turnaround sheet, Pixar / DreamWorks stylized 3D rendering, soft subsurface scattering, appealing expressive stylized proportions",
            "high-end 3D animated feature film still, Pixar / DreamWorks cinematic 3D rendering, rich global illumination, expressive stylized characters",
        )
    if s == "claymation":
        return (
            "handcrafted stop-motion claymation character turnaround sheet, tactile sculpted clay textures, miniature studio lighting, Aardman / Laika style",
            "handcrafted stop-motion claymation film still, tactile sculpted clay characters, miniature handcrafted sets, Aardman / Laika stop-motion lighting",
        )
    if s == "watercolor":
        return (
            "hand-painted watercolor illustration character turnaround sheet, delicate ink outlines, luminous watercolor washes on textured paper",
            "hand-painted watercolor storybook film still, delicate ink outlines, luminous watercolor washes, textured watercolor paper",
        )
    if s == "mythological_realism":
        return (
            "epic live-action mythological cinema character turnaround sheet, IMAX 65mm photography, photorealistic natural skin texture, noble commanding physique and presence, subtle film grain, NOT plastic or video-game CGI",
            "epic live-action mythological IMAX 65mm cinema still (Baahubali / Dune production scale), photorealistic natural skin texture, monumental ancient stone architecture, volumetric god-rays, dramatic fire/ash/mist atmosphere, commanding posture, rich film grain, NOT plastic or video-game CGI",
        )
    if s == "cyberpunk_scifi":
        return (
            "cinematic live-action cyberpunk sci-fi character turnaround sheet, 35mm anamorphic photography, sharp natural skin texture, subtle film grain, NOT plastic or CGI",
            "cinematic live-action cyberpunk sci-fi IMAX film still, 35mm anamorphic lens, rich neon reflections, rain-slicked futuristic streets, atmospheric haze, sharp natural skin texture, subtle film grain, NOT plastic",
        )
    if s == "psytrance_concert":
        return (
            "cinematic live-action festival performer character turnaround sheet, 35mm photography, sharp natural skin texture, vibrant UV neon rim light, subtle film grain, NOT plastic or CGI",
            "epic live psytrance music festival concert film still, 35mm anamorphic lens, colossal neon laser beams, volumetric stage haze, holographic geometric visuals, glowing crowd silhouettes, sharp natural skin texture, subtle film grain, NOT plastic",
        )
    if s == "noir":
        return (
            "classic black-and-white 35mm film noir character turnaround sheet, crisp natural skin texture, monochrome contrast, subtle film grain",
            "classic black-and-white 35mm film noir cinema still, dramatic chiaroscuro lighting, crisp monochrome film grain",
        )
    return (
        "raw candid 35mm DSLR photograph, natural skin pores and texture, subtle film grain, NOT airbrushed or 3D CGI",
        "raw candid 35mm cinema still photograph shot on a 50mm eye-level lens, natural skin pores, accurate realistic human head-to-shoulder proportions (NO oversized heads or wide-angle distortion), subtle film grain, NOT plastic or CGI",
    )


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
) -> str:
    role_desc, type_focus = TYPE_DIRECTIVES.get(
        video_type.lower().strip(),
        (
            f"award-winning {video_type} director and writer",
            f"Craft an engaging, visually cohesive {video_type} with vivid action, natural pacing, expressive visuals, and rich audio.",
        ),
    )

    if duration is not None:
        dur_rule = f"Each scene will be rendered as a {duration}-second video clip by LTX-2.5 (native video + audio).\n"
        dur_schema = f"{duration}"
    else:
        target_note = (
            f" Aim for the sum of all scene durations to be close to ~{total_duration} seconds total."
            if total_duration
            else ""
        )
        dur_rule = (
            "Choose a NATURAL integer duration (between 3 and 12 seconds) for EACH scene independently based on "
            "cinematic pacing (e.g., 3-5s for quick reactions/cutaways, 6-9s for dialogue/groove beats, 10-12s for "
            f"extended continuous dance/action/emotional takes).{target_note}\n"
        )
        dur_schema = "<integer 3..12 chosen naturally for this scene>"

    if video_type.lower().strip() in {"dance", "music_video", "concert", "jam_session", "devotional"}:
        lang_line = (
            f"4. Music, vocals & chants: Incorporate authentic {language} musical/rhythmic vibes, live instruments, and devotional/song vocals if applicable.\n"
            if language
            else "4. Include vivid musical, rhythmic, live instrument, vocal, and ambient sound cues synced to the performance.\n"
        )
    elif language:
        script_rule = (
            f"Write ALL spoken dialogue quotes in NATIVE {language} SCRIPT (e.g., తెలుగు for Telugu, हिन्दी for Hindi, தமிழ் for Tamil — NEVER Romanized English letters inside dialogue quotes!) "
            f"using 100% MODERN COLLOQUIAL AT-HOME SPOKEN SLANG across EVERY SINGLE SCENE from Scene 1 to the end (not just the punchline! "
            f"Use relaxed home-spoken contractions, teasing fillers, and transliterated everyday English words — e.g., in Telugu write "
            f"'షుగర్' NOT 'పంచదార', 'మొహం/ఫేస్' NOT 'ముఖం', relaxed home phrasing like 'అబ్బా చా', 'అయ్యో', 'పొద్దున్నే', 'బావుందిలే', "
            f"'మర్చిపోయావా ఏంటి', 'ఓవరాక్షన్ ఆపు', 'సరే లే', 'నిజంగానా', 'డైలాగ్', 'లవ్' — NEVER stiff textbook verb endings or formal lines in Scene 1/2!)"
            if native_script
            else "Write in clear Romanized phonetics using 100% modern colloquial everyday spoken slang (real young-couple Tenglish/Hinglish/Tanglish — NEVER textbook/literary words!)"
        )
        lang_line = (
            f"4. ALL spoken dialogue MUST be in natural, modern, colloquial everyday spoken **{language}** — NEVER formal, literary, or textbook {language}! "
            f"Use witty, funny, flirty everyday spoken slang, playful teasing, and punchy comebacks (e.g., if Telugu: "
            f"authentic conversational Hyderabad/Andhra youthful banter like 'Ayyo', 'Overaction aapu', 'Nijanga na?', 'Abba cha', 'Sare le', using 'sugar' not 'panchadara'). "
            f"{script_rule} so LTX-2.5 pronounces it naturally AND explicitly mention 'speaks in soft, warm, flirty conversational {language}' in each scene.\n"
        )
    else:
        lang_line = (
            "4. Write sharp, natural, witty everyday spoken dialogue (NEVER stiff or textbook phrasing). "
            "If a regional language (like Telugu, Hindi, Tamil) is mentioned in the theme, use authentic youthful "
            "conversational slang in clear Romanized phonetics AND note the language & tone.\n"
        )

    if num_scenes is not None:
        scene_intro = f"creating a {num_scenes}-scene '{video_type}' video"
    elif total_duration is not None:
        scene_intro = (
            f"creating a ~{total_duration}-second '{video_type}' video — YOU decide the optimal number of scenes "
            f"(each 3..12s) so the sum of all scene durations closely matches ~{total_duration} seconds"
        )
    else:
        scene_intro = (
            f"creating a '{video_type}' video — YOU decide the optimal number of scenes (typically 3 to 6 scenes) "
            f"that best fits the story arc and pacing"
        )

    format_line = (
        "VERTICAL 9:16 FORMAT (YouTube Shorts / Reels, 768x1280 / 1088x1920): Compose tight waist-up medium close-ups "
        "or over-the-shoulder shots on a 50mm eye-level lens (avoid squeezing two full-body/knees-up people side-by-side "
        "into a narrow vertical frame, which distorts head-to-body proportions).\n"
        if video_format == "short"
        else "WIDESCREEN 16:9 FORMAT (YouTube / Cinema, 1280x768 / 1920x1088): Compose rich horizontal cinematic framing.\n"
    )

    sheet_style_desc, _ = _style_visual_directives(style)
    rand_letters = ", ".join(random.sample("BCDGHJKLMNPQRSTVY", 3))
    return (
        f"You are a {role_desc} {scene_intro} for the theme:\n"
        f'"{theme}"\n\n'
        f"{format_line}"
        f"{dur_rule}"
        "Strict rules:\n"
        "1. Define each character's permanent physical identity in the 'characters' list — EXPLICITLY specify their "
        "exact regional & cultural ethnicity, facial features, skin tone, age, height/build, and hairstyle matching the "
        "language, country, and culture of the story (e.g., 'South Indian Telugu man/woman from Hyderabad', 'North "
        "Indian Hindi-speaking man/woman from Delhi', 'Japanese woman from Tokyo', 'Korean man from Seoul', 'Mexican "
        "man from Mexico City', 'French woman from Paris', 'Nigerian woman from Lagos', 'American man', etc. — NEVER "
        "generic nationality/ethnicity). Pick RANDOM, fresh, culturally authentic everyday names for that exact region "
        f"& language (try starting names with letters like {rand_letters} — NEVER reuse cliché AI names like Aarav, "
        "Arjun, Karthik, Rohan, Aditya, Sameer, Rahul, Priya, Ananya, Meera, Riya, Pooja, Elena, Marcus). "
        "Their turnaround sheets MUST wear plain neutral studio clothing (fitted plain gray t-shirt and dark fitted "
        "pants) ONLY to lock face and body composition, NOT story costumes.\n"
        "2. OUTFIT, APPEARANCE, SET DESIGN & COLOR PALETTE (COLORFUL, ELEGANT, STYLISH, ATTRACTIVE — OVERRIDABLE BY THEME): "
        "Unless the theme explicitly requests gritty/plain/specific attire, make BOTH male and female leads look "
        "naturally attractive, charming, cute, well-groomed, elegant, and stylish like top-budget cinema stars! "
        "Dress them in VIBRANT, COLORFUL, fashionable outfits with tasteful accessories (e.g., jewel-toned or pastel "
        "embroidered kurtis, stylish tailored shirts/jackets/kurtas, chic modern wear, statement earrings/jhumkas, "
        "delicate bangles, sleek wristwatches, subtle necklaces — NEVER bland plain white/gray/beige t-shirts or dull "
        "sweatpants unless the theme asks for it; vary colors widely across stories and avoid defaulting to yellow/gold). "
        "Choose lighting and color temperature that genuinely match the scene's mood, time of day, and context — for daytime "
        "scenes, write 'crisp bright natural white daylight' (NEVER write 'golden morning sunlight', 'warm golden light', "
        "or 'golden hour' on daytime skits, and avoid defaulting to mustard-yellow/gold outfits!). Use warm lamps/moonlight "
        "ONLY for night/intimate scenes, golden hour ONLY when sunset is requested, and neon ONLY for cyberpunk/concerts. "
        "Fill indoor home settings with warm, lived-in homely decor (colorful cushions, framed art, brass/copper accents, "
        "fresh flowers, curtains, mugs, books, kitchen jars, lush plants) and flattering front/side lighting "
        "(avoid harsh backlighting that washes out faces). Carry the EXACT same outfits, room decor, active props, and "
        "the exact lighting/color temperature established in the first shot of that scene whenever the storyline continues "
        "in the same time/event (set 'same_outfit_as_previous': true) — keep BOTH characters in the EXACT SAME physical "
        "posture and at the SAME furniture across all shots of that scene (e.g., if seated at a balcony table in Scene 1, "
        "stay seated at that exact table in Scenes 2-4 — NEVER jump from standing in Scene 1 to sitting on a bench in "
        "Scene 2, and keep exact watches/jewelry/props unchanged!), do NOT accidentally shift color balance mid-scene, "
        "NEVER make active props vanish (e.g., if someone puts down a coffee cup to hold hands, explicitly place the cup "
        "resting on the table!), and ONLY change outfits/lighting when the story moves to a new day/event/location "
        "(set 'same_outfit_as_previous': false).\n"
        f"3. {type_focus}\n"
        "4. PACING, BLOCKING, EYE-LINE, BODY LANGUAGE, EXPRESSION & IDENTITY LOCK: "
        "BODY LANGUAGE, POSTURE, GESTURES & FACIAL EXPRESSIONS MUST STRICTLY MATCH THE SCENE, CONTEXT, AND CONTENT "
        "(e.g., powerful grounded stance, commanding mudras, and fierce/intense/serene focus for mythology or Tandav — "
        "NEVER casual smiling, laughing, or relaxed slouching; warm/playful posture and expressive teasing for rom-com "
        "skits; tense/controlled posture for drama/thriller). Use smooth, readable physical blocking and avoid sudden "
        "fast lunges or grappling that cause motion blur. "
        "EYE-LINE & NO FOURTH-WALL BREAKING: In 2-character dialogue/interaction scenes, BOTH `keyframe_prompt` AND `prompt` "
        "MUST explicitly position characters angled toward EACH OTHER (natural 3/4 conversational angle) making warm, direct "
        "eye contact with the person they are speaking or listening to — NEVER standing side-by-side facing straight into "
        "the camera, NEVER staring into the camera lens unless explicitly requested as a direct-to-camera vlog/monologue. "
        "In 2-character shots, keep BOTH characters in frame and BOTH faces in crisp, sharp focus (f/5.6 deep focus — "
        "NEVER blur or soft-focus either actor's face in a skit/comedy, because both reactions are essential!) — "
        "NEVER push in past one character into a solo straight-to-lens close-up. "
        "VOCAL TONE & LANGUAGE LOCK (CFG=1 POSITIVE PHRASING ONLY): For romantic, comedy, and everyday conversational skits, "
        "keep the chemistry warm, flirty, affectionate, witty, and loving. In EVERY spoken scene's `prompt`, EXPLICITLY name "
        "BOTH the speaker AND the spoken language using ONLY positive spoken cues — e.g., '<Name> says in casual, soft, warm, "
        "flirty everyday spoken <language> conversation with quiet indoor room ambience'. CRITICAL FOR LTX-2.5 (CFG=1): NEVER "
        "put the words 'singing', 'melody', 'vocals', 'shouting', 'yelling', 'LTX-2.5 audio', or '[Audio:]' inside `prompt` "
        "(even after 'NOT'/'NO', because CFG=1 activates those words!). Match dialogue length to duration (~7-12 witty words "
        "for a 6-7s clip; avoid ultra-short 3-word lines in a 7s clip) and use '.', ',', or '?' instead of '!'. "
        "CLEAN KEYFRAME POSES & PROPS: In `keyframe_prompt` (the still starting frame), ALWAYS use simple, physically "
        "grounded poses with hands clearly visible and separated from patterned clothing (e.g., holding one simple steaming "
        "cup or resting hands naturally on a table). NEVER freeze complex mid-air liquid pouring or multi-piece vessels "
        "inside `keyframe_prompt` (put pouring/sipping action in the video `prompt` instead). "
        "Keep characters' faces clearly visible and angled toward EACH OTHER from the first frame to the very last frame "
        "of every clip (3/4 conversational view, camera arcs <= 45 degrees) — NEVER write full 360-degree spins, turning "
        "their back, walking away, theatrical bows, or rapid standing-to-sitting switches inside one clip, because turning "
        "away causes ghost shadows on the next chained frame and face/prop morphing. Lock exact skin tone, facial markings, "
        "and held props across every scene. "
        "1 SPEAKER PER SHOT, DIALOGUE PACING & LAST-FRAME CONTINUATION (ZERO SPEAKER SWAPS OR CUTOFFS): Write natural, witty, "
        "expressive dialogue spoken at normal human conversational speed. STRICTLY USE ONLY 1 SPEAKER PER 5-8s SHOT (the other "
        "character listens, smiles, or reacts naturally — NEVER cram 2 back-and-forth speakers into one clip, which causes "
        "LTX-2.5 to swap voices or clip the final syllable!). For post-dialogue reaction beats in skits, prefer subtle, "
        "natural, charming reactions (a soft blushing smile, shy smirk, playful eyebrow raise, or warm quiet smile — do NOT "
        "write loud wide-open-mouth 'hearty laughter' at the end of every scene unless a big punchline truly calls for it!). "
        "Anchor the speaker by BOTH screen side AND outfit (e.g., "
        "'On the left, Nikhila (woman in teal kurti) speaks softly... while on the right, Rishi (man in beige shirt) listens "
        "silently with a warm smile.') so every line PLUS a ~1s natural smile beat finish comfortably! "
        "When Shot N+1 is an unbroken direct continuation of Shot N in the exact same camera angle & moment (e.g., "
        "Character B immediately replying right after Character A finishes), set `\"continue_from_previous_frame\": true` "
        "so Shot N+1 starts seamlessly from the exact last frame of Shot N's video. When Shot N+1 changes camera angle, "
        "framing, or location, set `\"continue_from_previous_frame\": false` so a fresh keyframe image is generated. "
        "Keep ambient audio consistent across consecutive scenes of the same conversation: for dialogue skits/shortfilms, "
        "use ONLY clean spoken dialogue and consistent quiet natural room ambience (do NOT add per-clip acoustic guitar, "
        "violin, ukulele, or background music cues in individual scenes so cuts blend seamlessly; continuous BGM is added "
        "separately in post via --bgm).\n"
        "5. Anchor characters clearly by screen position (e.g. 'On the left, ... On the right, ...').\n"
        f"{lang_line}"
        "6. Include one clear camera movement, expressive body language/reactions, and consistent natural room ambience "
        "(no per-clip background music cues for dialogue skits/shortfilms).\n\n"
        "Return ONLY valid JSON with this exact schema (no markdown fences):\n"
        "{\n"
        '  "title": "Short title",\n'
        '  "setting": "Main setting & lighting description",\n'
        '  "characters": [\n'
        "    {\n"
        '      "name": "Character first name (e.g. Karthik)",\n'
        '      "description": "Exact age, ethnicity, height/body composition, facial features, skin tone, and hairstyle (NO story costume here)",\n'
        f'      "turnaround_prompt": "Full-body character turnaround reference sheet of this single person on a neutral light-gray background, wearing plain form-fitting light-gray t-shirt and plain dark fitted trousers so exact body shape, proportions, height, face, and hairstyle are clearly visible across 3 crisp views side-by-side: full-body front, full-body 3/4 side profile, and full-body back view, {sheet_style_desc}, NO text or labels"\n'
        "    }\n"
        "  ],\n"
        '  "scenes": [\n'
        "    {\n"
        '      "scene_number": 1,\n'
        '      "title": "Scene title",\n'
        f'      "duration": {dur_schema},\n'
        f'      "style": "{style}",\n'
        '      "same_outfit_as_previous": false,\n'
        '      "continue_from_previous_frame": false,\n'
        '      "outfits": "MANDATORY exact color, fabric, pattern, sleeve length, and accessories (earrings, bangles, watch) for EVERY character — NEVER vague outfits without color/accessories; copy VERBATIM from previous scene when same_outfit_as_previous is true",\n'
        '      "keyframe_prompt": "Starting still frame for this scene (exact camera angle, pose, setting, lighting, and exact story outfits for frame 0, NO text/watermarks)",\n'
        + (
            '      "end_keyframe_prompt": "Ending still frame for this scene at the EXACT SAME camera scale, room, lighting, and outfits showing the natural ending pose/expression after this clip finishes (will seamlessly serve as Scene N+1 start frame when same_outfit_as_previous is true — keep pose transition smooth and physically grounded, NO text/watermarks)",\n'
            if end_frames
            else ""
        )
        + '      "prompt": "Complete self-contained LTX-2.5 video + audio prompt"\n'
        "    }\n"
        "  ]\n"
        "}"
    )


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
) -> dict:
    prompt_text = _llm_prompt_instructions(
        theme, num_scenes, duration, style, language, total_duration, video_type, video_format, native_script=native_script, end_frames=end_frames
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
            return json.loads(raw_text)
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
                    theme, num_scenes, duration, style, language, total_duration, video_type, video_format, native_script=native_script, end_frames=end_frames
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
    return json.loads(raw_text)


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
) -> Path | None:
    """Generate a character-consistent scene keyframe using selected cloud or local Vast.ai GPU backend."""
    width, height = (1024, 1536) if video_format == "short" else (1536, 1024)
    aspect_desc = "9:16 vertical portrait" if video_format == "short" else "16:9 widescreen"
    # For FLUX.2-klein, pass ONLY character sheets for fresh scenes (prevents pose cloning),
    # EXCEPT when generating a matching end_keyframe where we MUST lock the exact table/furniture/camera layout of start_keyframe!
    use_prev = prev_keyframe and prev_keyframe.exists() and (image_backend != "flux" or anchor_prev_for_flux)
    local_refs = list(ref_images) + ([prev_keyframe] if use_prev else [])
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
        "Both characters are angled naturally toward EACH OTHER in a 3/4 conversational pose making warm, direct eye "
        "contact with each other (NEVER standing stiffly side-by-side facing straight into the camera lens), with BOTH "
        "characters' faces in crisp, sharp focus (f/5.6 deep focus — NEVER blur or soft-focus either person's face). "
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


def build_storyboard(args: argparse.Namespace) -> dict:
    if args.storyboard_file:
        return json.loads(Path(args.storyboard_file).read_text(encoding="utf-8"))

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
                gemini_key, args.theme, args.scenes, args.duration, args.style, args.language, args.total_duration, args.video_type, args.video_format, native_script=bool(args.native_script), end_frames=bool(args.end_frames)
            )
        except Exception as exc:
            print(f"Warning: Gemini API failed ({exc}); trying next backend...", file=sys.stderr)

    if llm_backend in {"auto", "openai"} and openai_key:
        print(f"Generating '{args.video_type}' storyboard using OpenAI API...")
        try:
            return generate_storyboard_openai(
                openai_key, args.theme, args.scenes, args.duration, args.style, args.language, args.total_duration, args.video_type, args.video_format, native_script=bool(args.native_script), end_frames=bool(args.end_frames)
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


def extract_last_frame(mp4_path: Path, dest_png: Path, ssh_alias: str | None = None) -> Path | None:
    """Extract a crisp frame ~4-5 frames (0.20s) before EOF of an MP4 clip (avoids LTX-2.5's soft final-frame VAE tail)."""
    if not mp4_path.exists() or mp4_path.stat().st_size == 0:
        return None
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        try:
            subprocess.run(
                [ffmpeg, "-y", "-sseof", "-0.20", "-i", str(mp4_path), "-frames:v", "1", "-q:v", "2", str(dest_png)],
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
            subprocess.run(
                [
                    "ssh",
                    *ssh_opts,
                    "-T",
                    ssh_alias,
                    f"ffmpeg -y -loglevel error -sseof -0.20 -i {remote_tmp}/in.mp4 -frames:v 1 -q:v 2 {remote_tmp}/last.png",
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
    tail_sec: float = 1.2,
    ssh_alias: str | None = None,
) -> bool:
    """Optionally trim excess trailing silence beyond `tail_sec` after the last spoken audio."""
    if not mp4_path.exists() or mp4_path.stat().st_size == 0:
        return False
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        try:
            probe = subprocess.run(
                [ffmpeg, "-i", str(mp4_path), "-af", "silencedetect=n=-32dB:d=0.4", "-f", "null", "-"],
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
            trailing_start = starts[-1]
            if len(ends) >= len(starts) and (total_dur - ends[-1]) > 0.35:
                return False
            cut_at = round(trailing_start + tail_sec, 2)
            if trailing_start >= 1.5 and (total_dur - cut_at) >= 0.35:
                tmp_out = mp4_path.with_suffix(".tight.mp4")
                subprocess.run(
                    [ffmpeg, "-y", "-loglevel", "error", "-i", str(mp4_path), "-t", str(cut_at), "-c", "copy", str(tmp_out)],
                    check=True,
                    capture_output=True,
                )
                if tmp_out.exists() and tmp_out.stat().st_size > 0:
                    tmp_out.replace(mp4_path)
                    print(f"  -> Tight cut: trimmed {mp4_path.name} ({total_dur:.1f}s -> {cut_at:.1f}s)")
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
            "p = subprocess.run(['ffmpeg','-i',sys.argv[1],'-af','silencedetect=n=-32dB:d=0.4','-f','null','-'], capture_output=True, text=True)\n"
            "log = p.stderr or ''\n"
            "dm = re.search(r'Duration:\\s*(\\d+):(\\d+):(\\d+(?:\\.\\d+)?)', log)\n"
            "if not dm: sys.exit(0)\n"
            "tot = int(dm.group(1))*3600 + int(dm.group(2))*60 + float(dm.group(3))\n"
            "starts = [float(x) for x in re.findall(r'silence_start:\\s*([0-9.]+)', log)]\n"
            "ends = [float(x) for x in re.findall(r'silence_end:\\s*([0-9.]+)', log)]\n"
            "if not starts or (len(ends) >= len(starts) and (tot - ends[-1]) > 0.35): sys.exit(0)\n"
            "cut = round(starts[-1] + tail, 2)\n"
            "if starts[-1] >= 1.5 and (tot - cut) >= 0.35:\n"
            "  subprocess.run(['ffmpeg','-y','-loglevel','error','-i',sys.argv[1],'-t',str(cut),'-c','copy',sys.argv[2]], check=True)\n"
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
    ffmpeg = shutil.which("ffmpeg")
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
    ffmpeg = shutil.which("ffmpeg")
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


def stitch_videos(scene_files: list[Path], output_file: Path, ssh_alias: str | None = None) -> bool:
    if len(scene_files) < 2:
        return False

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        concat_list = output_file.parent / "concat_list.txt"
        lines = [f"file '{p.resolve().as_posix()}'" for p in scene_files]
        concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")
        try:
            subprocess.run(
                [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(output_file)],
                check=True,
                capture_output=True,
            )
            return True
        except subprocess.CalledProcessError:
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


def main() -> int:
    args = parse_args()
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
            f"RECURRING SERIES CAST LOCK (MANDATORY): Use ONLY these exact recurring lead characters with their "
            f"exact names and physical descriptions (do NOT rename them or invent different leads): {cast_summary}."
        )

    t_sb = time.perf_counter()
    storyboard = build_storyboard(args)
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
    else:
        director_bundle = storyboard.pop("_director_bundle", None)
        video_format = args.video_format
        video_resolution = args.resolution
        storyboard["format"] = video_format
        storyboard["resolution"] = video_resolution
        story_dir = Path(args.dest).expanduser() / slugify(storyboard.get("title") or args.theme)
        story_dir.mkdir(parents=True, exist_ok=True)
        sb_path = story_dir / "storyboard.json"
        sb_path.write_text(json.dumps(storyboard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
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
            direct_backend = image_backend if image_backend != "auto" else (
                "gemini" if gemini_key else ("openai" if openai_key else "zimage")
            )
            width, height = (1024, 1536) if video_format == "short" else (1536, 1024)
            aspect_desc = "9:16 vertical portrait" if video_format == "short" else "16:9 widescreen"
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
                    "Both characters are angled naturally toward EACH OTHER in a 3/4 conversational pose making warm, "
                    "direct eye contact with each other (NEVER standing stiffly side-by-side facing straight into the camera lens). "
                    if len(char_descs) >= 2
                    else ""
                )
                _, direct_frame_style = _style_visual_directives(str(sc.get("style") or args.style))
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
                    kf = generate_character_sheet_gemini(gemini_key, f"Scene {num}", direct_prompt, kf_dest)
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
            for sc in scenes:
                num = int(sc["scene_number"])
                carry_outfit = bool(sc.get("same_outfit_as_previous", num > 1))
                outfits = str(sc.get("outfits") or "").strip()

                # In --end-frames mode, Scene N (same location) starts from Scene N-1's exact end keyframe!
                if use_end_frames and num > 1 and carry_outfit and (num - 1) in scene_end_keyframes and num not in scene_keyframes:
                    scene_keyframes[num] = scene_end_keyframes[num - 1]
                    last_keyframe = scene_keyframes[num]
                    print(f"  Scene {num}: start frame linked seamlessly to Scene {num - 1} end frame -> {scene_keyframes[num].name}")

                if num in scene_keyframes:
                    last_keyframe = scene_keyframes[num]
                    if num == 1 or not carry_outfit:
                        upfront_color_anchor = scene_keyframes[num]
                elif not use_end_frames and num > 1 and (
                    bool(sc.get("continue_from_previous_frame", False))
                    or (args.chain_frames and carry_outfit)
                ):
                    print(f"  Scene {num}: will chain from Scene {num - 1}'s last video frame at render time.")
                    continue
                else:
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

    for sc in scenes:
        num = int(sc["scene_number"])
        title = sc.get("title", f"Scene {num}")
        raw_dur = args.duration if args.duration is not None else int(sc.get("duration", 6))
        # Auto-bump duration if dialogue word count would cause rushed speech or mid-word cutoffs (~2 words/sec + 2s buffer)
        prompt = sc["prompt"]
        # Strip accidental LLM meta-labels & negative audio tokens that activate singing/shouting under CFG=1 distilled LTX-2.5
        prompt = re.sub(r"\bLTX-2\.5\s+audio\b", "Spoken dialogue", prompt, flags=re.IGNORECASE)
        if args.video_type.lower().strip() not in {"music_video", "dance", "concert", "jam_session", "devotional"}:
            prompt = re.sub(r",?\s*\b(?:NOT|NO|NEVER)\s+(?:singing|singing melody|singing vocals|shouting|yelling|background music)\b", "", prompt, flags=re.IGNORECASE)
            if "everyday spoken conversation" not in prompt.lower():
                prompt = prompt.rstrip() + " Casual everyday spoken conversation, quiet natural room ambience."
            if len(storyboard.get("characters") or []) >= 2 and "eyes naturally on each other" not in prompt.lower():
                prompt = prompt.rstrip() + " Both characters stay angled toward each other keeping their eyes naturally on each other through the entire clip."
        if args.bgm and "quiet natural room ambience" not in prompt.lower():
            prompt = prompt.rstrip() + " Clean spoken speech and quiet natural room ambience."
        quoted_chunks = re.findall(r"['\"]([^'\"]{4,})['\"]", prompt)
        spoken_words = sum(len(chunk.split()) for chunk in quoted_chunks)
        if args.duration is None and spoken_words >= 5:
            # ~1.7 words/sec + 2s reaction buffer: prevents clipped syllables WITHOUT over-stretching clips into slow-motion
            min_speech_dur = int(spoken_words / 1.7) + 2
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
            raw_lf = story_dir / f"scene_{num:02d}_raw_lastframe.png"
            extracted = extract_last_frame(last_rendered_mp4, raw_lf, ssh_alias=ssh_alias)
            if extracted:
                scene_img = extracted
                chained_kf = story_dir / (
                    f"scene_{num:02d}_lastframe_restored.png" if exact_continue else f"scene_{num:02d}_keyframe.png"
                )
                if chained_kf.exists() and chained_kf.stat().st_size > 0 and args.restore_chained_frames:
                    scene_img = chained_kf
                    print(f"  Reusing chained keyframe -> {chained_kf.name}")
                elif args.restore_chained_frames and not args.no_auto_image:
                    w_lf, h_lf = (1024, 1536) if video_format == "short" else (1536, 1024)
                    outfits = str(sc.get("outfits") or "").strip()
                    kf_prompt = str(sc.get("keyframe_prompt") or sc["prompt"]).strip()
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
                    chain_mood = f"{storyboard.get('setting', '')} {kf_prompt}".lower()
                    chain_is_dark = any(
                        k in chain_mood
                        for k in ("night", "midnight", "sunset", "sunrise", "golden hour", "candle", "neon", "moonlight", "dimly lit", "evening lamp")
                    )
                    chain_light_cue = (
                        "matching the exact lighting and color temperature of the previous frame"
                        if chain_is_dark
                        else "clean, bright, crisp natural white daylight matching the previous frame (accurate neutral 5500K white balance, NO yellow, amber, or golden glow shift)"
                    )
                    _, chain_frame_style = _style_visual_directives(str(sc.get("style") or args.style))
                    setting_lock = str(storyboard.get("setting") or "").strip()
                    bg_lock_note = (
                        f"CRITICAL BACKGROUND LOCK: Strictly keep the EXACT real environment/background from the LAST "
                        f"attached video frame ({setting_lock}) — COMPLETELY IGNORE the plain gray/white studio wall "
                        f"of the earlier character turnaround reference sheets! "
                        if setting_lock
                        else "CRITICAL BACKGROUND LOCK: Strictly keep the EXACT real environment/background from the LAST attached video frame — COMPLETELY IGNORE the plain gray/white studio wall of the earlier character turnaround reference sheets! "
                    )
                    if actor_sheets:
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
                    else:
                        chain_prompt = (
                            f"{mapping_prefix}"
                            "IDENTITY-RESTORATION CONTINUATION FRAME: Keep the EXACT camera angle, camera distance, shot scale "
                            "(DO NOT zoom in, zoom out, or crop), framing, body poses, "
                            "arm and hand positions, faces, identities, props, outfits, room background, and lighting from "
                            f"Reference Image 1 — DO NOT move any arms, hands, cups, or furniture! Restore crisp {chain_frame_style} "
                            f"quality. Outfits: {outfits or 'unchanged'}. "
                            f"{chain_light_cue}. NO pose change, NO new hands/props, NO background change."
                        )
                    edit_be = "flux" if args.edit_backend_image == "zimage" else args.edit_backend_image
                    restored = None
                    t_cf = time.perf_counter()
                    if edit_be in LOCAL_GPU_IMAGE_BACKENDS and vast_api_url:
                        print(
                            f"  Chaining Scene {num} keyframe from {last_rendered_mp4.name} last frame + "
                            f"{len(actor_sheets)} actor sheet(s) ({edit_be}) -> {chained_kf.name}"
                        )
                        restored = generate_image_vast_api(
                            vast_api_url,
                            edit_be,
                            chain_prompt,
                            chained_kf,
                            ref_images=actor_sheets + [extracted],
                            width=w_lf,
                            height=h_lf,
                            seed=random.randint(1, 999999),
                            api_key=args.api_key,
                        )
                    elif gemini_key:
                        restored = edit_scene_keyframe_gemini(
                            gemini_key, actor_sheets, chain_prompt, chained_kf, outfits=outfits, prev_keyframe=extracted, video_format=video_format
                        )
                    elif openai_key:
                        restored = edit_scene_keyframe_openai(
                            openai_key, actor_sheets, chain_prompt, chained_kf, outfits=outfits, prev_keyframe=extracted, video_format=video_format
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
        if args.audio:
            cmd.extend(["--audio", args.audio, "--audio-start-time", str(scene_audio_start)])
        elif args.no_audio:
            cmd.append("--no-audio")

        subprocess.run(cmd, check=True)
        elapsed = round(time.perf_counter() - t0, 2)

        after_files = sorted(set(story_dir.glob("*.mp4")) - before_files, key=lambda p: p.stat().st_mtime)
        if after_files:
            newest = after_files[-1]
            ordered_name = story_dir / f"scene_{num:02d}_{re.sub(r'[^a-zA-Z0-9]+', '_', title.lower()).strip('_')}.mp4"
            newest.rename(ordered_name)
            if args.tight_cuts and args.video_type.lower().strip() not in {"music_video", "dance", "concert", "jam_session", "devotional"}:
                tail_buf = 1.8 if num == len(scenes) else 1.2
                trim_trailing_silence(ordered_name, tail_sec=tail_buf, ssh_alias=ssh_alias)
            scene_mp4s.append(ordered_name)
            last_rendered_mp4 = ordered_name
            file_name = ordered_name.name
        else:
            file_name = "unknown.mp4"

        timings.append({"scene": num, "title": title, "file": file_name, "duration_sec": dur, "total_sec": elapsed})
        print(f"  -> MP4 done in {elapsed:.1f}s ({file_name}, {dur}s clip)")

    total_elapsed = round(time.perf_counter() - overall_start, 2)
    final_mp4 = story_dir / "final_story.mp4"
    ssh_alias = f"vast-video-{args.env}"
    stitched = stitch_videos(scene_mp4s, final_mp4, ssh_alias=ssh_alias)
    active_final = final_mp4

    bgm_mixed_mp4: Path | None = None
    if stitched and args.bgm:
        bgm_file = Path(args.bgm).expanduser()
        if bgm_file.exists():
            bgm_out = story_dir / "final_story_with_bgm.mp4"
            if mix_bgm_audio(active_final, bgm_file, bgm_out, volume=args.bgm_volume, ssh_alias=ssh_alias):
                bgm_mixed_mp4 = bgm_out
                active_final = bgm_out
        else:
            print(f"Warning: --bgm file not found: {bgm_file}", file=sys.stderr)

    upscaled_mp4: Path | None = None
    if stitched and args.upscale != "none":
        up_out = story_dir / f"final_story_{args.upscale}.mp4"
        if upscale_final_video(active_final, up_out, args.upscale, video_format, ssh_alias=ssh_alias):
            upscaled_mp4 = up_out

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
    if upscaled_mp4:
        lines.append(f"Upscaled ({args.upscale}):     {upscaled_mp4}")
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
