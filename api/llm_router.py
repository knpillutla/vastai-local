#!/usr/bin/env python3
"""Multi-LLM Router & Creative Director Orchestrator powered by local Ollama.

Routes each request to the best specialist open-source LLM(s) based on language,
content type, and visual complexity — then assembles everything into ONE JSON
response (storyboard, screenplay, native+Romanized dialogue, and routing_plan).

Always sends `"keep_alive": 0` to Ollama so 100% of GPU VRAM is freed immediately
after every LLM call (allowing FLUX/Qwen-Image-Edit and LTX-2.5 to use the full
32 GB RTX 5090 with zero OOM collisions).
"""

from __future__ import annotations

import json
import os
import random
import re
import time
import urllib.error
import urllib.request
from typing import Any

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")

INDIAN_LANGUAGES = {
    "telugu",
    "tamil",
    "hindi",
    "kannada",
    "malayalam",
    "marathi",
    "bengali",
    "gujarati",
    "punjabi",
    "odia",
    "urdu",
    "sanskrit",
    "indian",
    "south indian",
}

VISUAL_HEAVY_TYPES = {"music_video", "dance", "mythology", "commercial", "shortfilm"}


def list_ollama_models(ollama_url: str = OLLAMA_URL) -> list[str]:
    """Return installed Ollama model names (e.g. ['qwen3:30b', 'gemma4:26b', ...])."""
    req = urllib.request.Request(f"{ollama_url}/api/tags", method="GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [str(m.get("name", "")) for m in data.get("models", []) if m.get("name")]
    except Exception:
        return []


def _pick_installed(installed: list[str], preferred_prefixes: list[str]) -> str | None:
    for pref in preferred_prefixes:
        low_pref = pref.lower()
        for name in installed:
            if name.lower() == low_pref or name.lower().startswith(low_pref):
                return name
    return installed[0] if installed else None


def plan_routing(
    theme: str,
    language: str,
    video_type: str,
    installed: list[str],
) -> dict[str, Any]:
    """Choose the best specialist models based on language, video_type, and installed Ollama tags."""
    combined_text = f"{language} {theme}".lower()
    is_indian = any(lang in combined_text for lang in INDIAN_LANGUAGES)
    is_visual_heavy = video_type.lower().strip() in VISUAL_HEAVY_TYPES

    qwen_model = _pick_installed(
        installed,
        ["qwen3:30b", "qwen3:32b", "qwen3:14b", "qwen3:8b", "qwen3", "qwen2.5"],
    )
    gemma_model = _pick_installed(
        installed,
        ["gemma4:26b", "gemma4:31b", "gemma4:12b", "gemma4", "gemma3:27b", "gemma3:12b", "gemma3"],
    )
    sarvam_model = _pick_installed(
        installed,
        ["sarvam-m", "frob/sarvam"],
    )

    assembler_model = qwen_model or gemma_model or sarvam_model
    dialogue_model = (sarvam_model or qwen_model or gemma_model) if is_indian else (qwen_model or gemma_model)
    cinematography_model = (gemma_model or qwen_model) if is_visual_heavy else (qwen_model or gemma_model)

    reasons: list[str] = []
    if is_indian:
        reasons.append(f"Detected Indian/South Indian context -> dialogue routed to '{dialogue_model}'.")
    else:
        reasons.append(f"Global language context -> dialogue routed to '{dialogue_model}'.")
    if is_visual_heavy:
        reasons.append(f"Visual/cinematography-heavy type '{video_type}' -> cinematography routed to '{cinematography_model}'.")
    else:
        reasons.append(f"Dialogue-focused type '{video_type}' -> cinematography handled by '{cinematography_model}'.")
    reasons.append(f"Master JSON storyboard & screenplay assembly handled by '{assembler_model}'.")

    return {
        "language": language or ("Indian/auto" if is_indian else "English/auto"),
        "video_type": video_type,
        "is_indian_context": is_indian,
        "installed_models": installed,
        "dialogue_model": dialogue_model,
        "cinematography_model": cinematography_model,
        "assembler_model": assembler_model,
        "reason": " ".join(reasons),
    }


def _ollama_chat(
    model: str,
    system_prompt: str,
    user_prompt: str,
    *,
    json_mode: bool = False,
    temperature: float = 0.75,
    max_tokens: int = 3072,
    ollama_url: str = OLLAMA_URL,
) -> str:
    payload: dict[str, Any] = {
        "model": model,
        "stream": False,
        "think": False,  # Skip lengthy hidden reasoning tokens so Qwen3/Gemma4 return JSON in ~5-10s
        "keep_alive": "2m",  # Avoid Gemma 4 llama-server keep_alive=0 'Stopping...' deadlock; server.py frees VRAM before image/video jobs
        "options": {"temperature": temperature, "num_ctx": 8192, "num_predict": max_tokens},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    if json_mode:
        payload["format"] = "json"

    req = urllib.request.Request(
        f"{ollama_url}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    content = str(data.get("message", {}).get("content", "")).strip()
    # Strip optional <think>...</think> reasoning blocks (Qwen3 thinking mode)
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
    return content


def _extract_json(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _sheet_style_for(style: str) -> str:
    s = (style or "realistic").lower().strip()
    if s == "anime":
        return "high-budget Japanese 2D cel-shaded anime character turnaround sheet, crisp clean ink lineart, vibrant anime shading, NOT live-action photo or 3D CGI"
    if s == "cartoon":
        return "vibrant 2D animated cartoon character model sheet, bold clean ink outlines, crisp cel shading, NOT live-action photo"
    if s == "3d_pixar":
        return "high-end Pixar/DreamWorks 3D animated character turnaround sheet, stylized 3D rendering, soft subsurface scattering"
    if s == "claymation":
        return "handcrafted stop-motion claymation character turnaround sheet, sculpted clay textures, miniature studio lighting"
    if s == "watercolor":
        return "hand-painted watercolor illustration character turnaround sheet, delicate ink outlines, luminous watercolor washes"
    if s == "mythological_realism":
        return "epic live-action mythological cinema character turnaround sheet, IMAX 65mm photography, photorealistic natural skin texture, noble commanding presence, subtle film grain, NOT plastic or CGI"
    if s == "cyberpunk_scifi":
        return "cinematic live-action cyberpunk sci-fi character turnaround sheet, 35mm anamorphic photography, sharp natural skin texture, subtle film grain, NOT plastic"
    if s == "psytrance_concert":
        return "cinematic live-action festival performer character turnaround sheet, 35mm photography, sharp natural skin texture, vibrant UV neon rim light, subtle film grain, NOT plastic"
    if s == "noir":
        return "classic black-and-white 35mm film noir character turnaround sheet, crisp monochrome skin texture, film grain"
    return "raw candid 35mm DSLR photograph, natural skin pores, subtle film grain, NOT airbrushed or CGI"


def run_multi_llm_director(
    *,
    theme: str,
    video_type: str = "skit",
    style: str = "realistic",
    language: str = "",
    video_format: str = "long",
    num_scenes: int | None = None,
    duration: int | None = None,
    total_duration: int | None = None,
    model_override: str | None = None,
    native_script: bool = False,
    end_frames: bool = False,
    cast: list[dict[str, Any]] | None = None,
    ollama_url: str = OLLAMA_URL,
) -> dict[str, Any]:
    """Execute the Multi-LLM Router pipeline and return ONE unified JSON bundle."""
    if cast:
        cast_summary = "; ".join(
            f"{c.get('name', '')} ({c.get('description', '')})" if c.get("description") else str(c.get("name", ""))
            for c in cast
            if c.get("name")
        )
        if cast_summary:
            theme = (
                f"{theme}\n\nRECURRING SERIES CAST LOCK (MANDATORY): Use ONLY these exact recurring lead characters "
                f"with their exact names and physical descriptions (do NOT rename them): {cast_summary}."
            )
    installed = list_ollama_models(ollama_url)
    if not installed:
        raise RuntimeError(
            f"No Ollama models found at {ollama_url}. Ensure `ollama serve` is running and models are pulled "
            "(e.g. `ollama pull qwen3:30b`, `ollama pull gemma4:26b`, `ollama pull sarvam-m`)."
        )

    plan = plan_routing(theme, language, video_type, installed)
    if model_override:
        chosen = _pick_installed(installed, [model_override]) or model_override
        plan["dialogue_model"] = chosen
        plan["cinematography_model"] = chosen
        plan["assembler_model"] = chosen
        plan["reason"] = f"Explicit user model override -> '{chosen}'."
    timings: dict[str, float] = {}
    dialogue_notes = ""
    cinema_notes = ""

    # Specialist Pass 1: Authentic dialogue / lyrics (when distinct specialist like Sarvam is available)
    d_model = plan["dialogue_model"]
    a_model = plan["assembler_model"]
    c_model = plan["cinematography_model"]

    if d_model and d_model != a_model:
        t0 = time.perf_counter()
        dialogue_notes = _ollama_chat(
            d_model,
            (
                "You are an acclaimed Indian & world cinema dialogue writer and lyricist. "
                "Write authentic, witty, natural conversational dialogue or song lines matching the exact language, "
                "slang, idioms, and emotional tone — NEVER stiff textbook translations. For romantic/comedy skits, "
                "keep the chemistry warm, flirty, affectionate, loving, witty, and playfully teasing (NEVER hostile arguing or shouting), "
                "and avoid exclamation marks ('!') on soft/romantic lines (use '.', '...', or '?' so the voice stays "
                "gentle and conversational). Provide BOTH native script and clear Romanized phonetics for every spoken line."
            ),
            (
                f"Theme: {theme}\nType: {video_type}\nLanguage: {language or 'match theme'}\n"
                f"Write sharp character bios and scene-by-scene spoken dialogue/lyrics beats (1-2 punchy lines per scene)."
            ),
            ollama_url=ollama_url,
        )
        timings["dialogue_pass_sec"] = round(time.perf_counter() - t0, 2)

    # Specialist Pass 2: Cinematography & visual directing (when distinct specialist like Gemma 4 is available)
    if c_model and c_model != a_model:
        t0 = time.perf_counter()
        aspect_hint = "9:16 vertical mobile framing (YouTube Shorts)" if video_format == "short" else "16:9 widescreen cinema"
        cinema_notes = _ollama_chat(
            c_model,
            (
                "You are an award-winning film cinematographer, choreographer, and LTX-2.5 visual director. "
                "Design vivid lighting, color palettes, wardrobe continuity, camera movements (arcs <= 45 degrees, "
                "keep faces visible, NO 360-degree back-turning spins), body language, and facial expressions strictly "
                "matched to the scene's emotional mood."
            ),
            (
                f"Theme: {theme}\nType: {video_type}\nStyle: {style}\nFormat: {aspect_hint}\n"
                f"Dialogue/beat notes:\n{dialogue_notes or '(derive directly from theme)'}\n\n"
                "Provide concise scene-by-scene visual direction, outfits, blocking, choreography, lighting, and sound cues."
            ),
            ollama_url=ollama_url,
        )
        timings["cinematography_pass_sec"] = round(time.perf_counter() - t0, 2)

    # Final Master Assembly Pass: Strict JSON containing storyboard + screenplay + native dialogue
    scene_rule = (
        f"Create EXACTLY {num_scenes} scenes."
        if num_scenes
        else (
            f"Choose the optimal number of scenes (each 3..12s) summing close to ~{total_duration}s."
            if total_duration
            else "Choose the optimal number of scenes (typically 3 to 6, each 3..12s)."
        )
    )
    dur_rule = f"Every scene duration MUST be {duration} seconds." if duration else "Each scene duration must be an integer between 3 and 12 seconds."
    aspect_desc = "9:16 vertical portrait (1088x1920)" if video_format == "short" else "16:9 widescreen (1920x1088)"

    is_musical = video_type.lower().strip() in {"music_video", "dance", "concert", "jam_session", "devotional"}
    vocal_rule = (
        "- MUSICAL / PERFORMANCE AUDIO: Preserve authentic singing vocals, devotional chants/mantras, live instruments, crowd energy, and rhythmic beats synced to the performance (NEVER force spoken skit dialogue unless requested).\n"
        if is_musical
        else (
            "- VOCAL TONE & LANGUAGE LOCK (CFG=1 POSITIVE PHRASING ONLY): Describe speech using ONLY positive everyday spoken cues — e.g., '<Name> says in casual, soft, warm, flirty everyday spoken " + (language or "natural") + " conversation with quiet indoor room ambience' — EXPLICITLY name BOTH the speaker AND the language '" + (language or "matching theme") + "' in EVERY scene's `prompt`. CRITICAL FOR LTX-2.5 (CFG=1): NEVER write words like 'singing', 'melody', 'music', 'vocals', 'shouting', 'yelling', 'LTX-2.5 audio', or '[Audio:]' inside `prompt` (even preceded by 'NOT' or 'NO', because CFG=1 activates those exact words!). "
            + (
                "Write ALL spoken dialogue quotes inside `prompt` in NATIVE SCRIPT (e.g., తెలుగు for Telugu, हिन्दी for Hindi, தமிழ் for Tamil — NEVER Romanized English letters inside dialogue quotes!) using 100% MODERN COLLOQUIAL AT-HOME SPOKEN SLANG across EVERY SINGLE SCENE from Scene 1 to the end (not just the last scene! Use relaxed home-spoken contractions, casual fillers, and transliterated everyday English words — e.g., in Telugu write 'షుగర్' NOT 'పంచదార', 'మొహం/ఫేస్' NOT 'ముఖం', 'అబ్బా చా', 'అయ్యో', 'పొద్దున్నే', 'బావుందిలే', 'మర్చిపోయావా ఏంటి', 'సరే లే', 'ఓవరాక్షన్' — NEVER formal textbook verb endings in Scene 1/2!) in natural 7-12 word witty lines. "
                if native_script
                else "In spoken dialogue quotes inside `prompt`, use clear Romanized phonetics with 100% modern colloquial everyday spoken slang (real young-couple Tenglish/Hinglish/Tanglish — NEVER bookish/textbook words!) in natural 7-12 word witty lines. "
            )
            + "Use periods ('.'), commas (','), or question marks ('?') instead of exclamation marks ('!') so the voice stays warm and conversational. For dialogue skits/shortfilms, keep audio to clean spoken speech + consistent quiet natural room ambience ONLY (do NOT add per-clip guitar/violin/BGM cues so cuts blend seamlessly).\n"
        )
    )
    rand_letters = ", ".join(random.sample("BCDGHJKLMNPQRSTVY", 3))
    assembler_prompt = (
        f"Theme: {theme}\n"
        f"Type: {video_type} | Style: {style} | Language: {language or 'auto'} | Format: {aspect_desc}\n"
        f"{scene_rule} {dur_rule}\n\n"
        f"Specialist Dialogue/Lyrics Notes:\n{dialogue_notes or '(write authentic, natural dialogue/lyrics/audio cues yourself)'}\n\n"
        f"Specialist Cinematography Notes:\n{cinema_notes or '(direct vivid cinematography, lighting & blocking yourself)'}\n\n"
        "Strict filmmaking rules:\n"
        "- Characters list MUST explicitly specify regional & cultural ethnicity/features matching the exact language, country, and culture (e.g., South Indian Telugu, North Indian Hindi, Japanese, Korean, Spanish/Latin American, French, Arab, African, American, etc. — never generic), pick RANDOM fresh everyday names (try starting letters like " + rand_letters + "; NEVER reuse Sameer/Riya, Rahul/Pooja, Aarav/Ananya, Arjun/Priya, Rohan/Meera, Aditya/Kavya), vary outfits across stories, and use plain neutral gray studio clothing in turnaround_prompt ONLY to lock face/body.\n"
        "- Unless the theme overrides it, make BOTH male and female characters naturally attractive, charming, cute, elegant, well-groomed, and stylish in VIBRANT, COLORFUL outfits with tasteful accessories (statement earrings/jhumkas, bangles, sleek watches, chic embroidered kurtis, tailored shirts/jackets — NEVER bland plain white/gray t-shirts or dull sweatpants; avoid overusing mustard-yellow/gold!). Choose lighting that genuinely matches the story's mood and time of day — for daytime scenes, prefer bright, crisp natural white daylight (do NOT default to 'golden hour' unless the theme explicitly asks for sunset/evening!). For 9:16 vertical Shorts, frame waist-up medium close-ups / over-the-shoulder shots on a 50mm lens to keep realistic head-to-body proportions.\n"
        "- CONTINUITY FLAGS, POSTURE, LIGHTING & PROP LOCK: Set `same_outfit_as_previous: true` whenever a scene continues in the SAME location, lighting, and outfits as the previous scene (and `false` when moving to a brand-new location, day, or outfit). When `same_outfit_as_previous: true`, keep BOTH characters in the EXACT SAME physical posture and at the SAME furniture across all shots of that scene (e.g., if seated at a table in Scene 1, stay seated at that same table in Scenes 2-4 — NEVER jump from standing to sitting mid-conversation!), strictly keep the EXACT same lighting, watches/jewelry, and color temperature established in the first shot of that scene, and ALWAYS account for every active prop from the previous scene (e.g., if a character puts down a coffee cup to hold hands, explicitly place the cup resting on the table — NEVER let props vanish!). Set `continue_from_previous_frame: true` ONLY when a scene is an unbroken, exact-same-camera-angle continuation of the previous shot, and `false` whenever the camera angle, framing, or location changes.\n"
        "- Body language, posture, and facial expressions MUST match the scene's mood (never casual smiling in serious/mythological/devotional scenes; for romantic comedies/skits, keep chemistry warm, flirty, affectionate, loving, witty, and playfully teasing with soft smiles and romantic spark — NEVER angry arguing, glaring, or shouting).\n"
        + vocal_rule
        + "- CLEAN KEYFRAME POSES & PROPS (NO GLITCHY HANDS/POURING): In `keyframe_prompt` (the still start frame), ALWAYS use simple, physically grounded poses with hands cleanly separated from patterned clothing (e.g., holding one simple steaming ceramic/steel coffee mug or resting hands naturally on a table). NEVER freeze complex mid-air liquid pouring or multi-piece exotic vessels (like pouring from a brass dabara in mid-air) inside `keyframe_prompt` — put any pouring/sipping motion in the video `prompt` instead.\n"
        "- EYE-LINE & SHARP FOCUS ON BOTH ACTORS: In 2-character dialogue/skit scenes, BOTH `keyframe_prompt` AND `prompt` MUST explicitly place characters angled toward EACH OTHER (3/4 conversational angle) making warm, direct eye contact with each other, with BOTH actors' faces in crisp, sharp focus (f/5.6 deep focus — NEVER blur or soft-focus either character's face, NEVER stand side-by-side facing straight at the camera, and NEVER stare into the camera lens).\n"
        "- Keep faces visible and angled toward EACH OTHER from the first frame to the very last frame of every clip (3/4 conversational view, camera arcs <= 45 degrees — NO turning away, NO backs turned, NO theatrical bows or 360-degree spins) and one continuous pose/action per clip.\n"
        "- 1 SPEAKER PER SHOT & DIALOGUE PACING (ZERO SPEAKER SWAPS OR CUTOFFS): Strictly use ONLY ONE speaker per 5-7s shot (the other character listens with a subtle, natural reaction — a soft blushing smile, shy smirk, or playful eyebrow raise; do NOT force loud wide-open-mouth 'hearty laughter' at the end of every scene unless a big punchline truly calls for it!). Anchor the speaker by BOTH screen side AND outfit (e.g., 'On the left, Nikhila (woman in teal kurti) speaks softly... while on the right, Rishi (man in beige shirt) listens silently with a warm smile.'). Size `duration` cleanly (6-8s) so the single line PLUS a ~1s natural smile beat finish comfortably.\n\n"
        "Return ONLY valid JSON with this exact top-level schema:\n"
        "{\n"
        '  "storyboard": {\n'
        '    "title": "Short title",\n'
        '    "thumbnail_hook": "Punchy 3-6 word SPOILER-FREE curiosity question in the exact story language that creates suspense WITHOUT revealing the twist, secret, or answer",\n'
        '    "youtube_packaging": {\n'
        '      "title": "High-CTR YouTube title (<= 70 chars, native+English mix + 1-2 emojis)",\n'
        '      "alt_titles": ["Alt title 1", "Alt title 2"],\n'
        '      "description": "2-3 sentence engaging YouTube description with comment CTA + hashtags",\n'
        '      "tags": ["12 high-volume SEO tags"],\n'
        '      "hashtags": ["#Shorts", "#Tag2", "#Tag3", "#Tag4", "#Tag5"],\n'
        '      "pinned_comment": "Short funny engagement-boosting pinned comment in the story language"\n'
        '    },\n'
        f'    "format": "{video_format}",\n'
        '    "setting": "Main setting & lighting",\n'
        '    "characters": [\n'
        '      {\n'
        '        "name": "Name",\n'
        '        "description": "Age, ethnicity, build, face, skin tone, hair (no story outfit)",\n'
        '        "turnaround_prompt": "Full-body 3-view turnaround sheet (front, 3/4 side profile, back) on neutral light-gray background in plain fitted gray t-shirt and dark pants, ' + _sheet_style_for(style) + ', NO text"\n'
        '      }\n'
        '    ],\n'
        '    "scenes": [\n'
        '      {\n'
        '        "scene_number": 1,\n'
        '        "title": "Scene title",\n'
        '        "duration": 8,\n'
        f'        "style": "{style}",\n'
        '        "same_outfit_as_previous": false,\n'
        '        "continue_from_previous_frame": false,\n'
        '        "outfits": "MANDATORY exact color, fabric, pattern, sleeve length, and accessories (earrings, bangles, watch) for EVERY character (e.g. crisp sky-blue rolled-sleeve linen shirt + navy jeans + leather watch; coral-pink white-embroidered cotton kurti + silver jhumkas + thin silver bangles) — NEVER vague outfits without color/accessories; copy VERBATIM across scenes when same_outfit_as_previous=true",\n'
        '        "keyframe_prompt": "Starting still frame (exact angle, pose, outfits, lighting, expression, NO text)",\n'
        + (
            '        "end_keyframe_prompt": "Ending still frame at the EXACT SAME camera scale, room, and outfits showing the natural end pose/expression after this clip finishes (will seamlessly serve as Scene N+1 start frame when same_outfit_as_previous=true; keep pose transition physically smooth, NO text)",\n'
            if end_frames
            else ""
        )
        + '        "prompt": "Complete self-contained LTX-2.5 video + audio prompt with ' + ('native script' if native_script else 'Romanized') + ' dialogue/lyrics if any"\n'
        '      }\n'
        '    ]\n'
        '  },\n'
        '  "screenplay": "Formatted screenplay text with INT/EXT headings, action lines, and dialogue",\n'
        '  "dialogue_native": [\n'
        '    {"scene_number": 1, "speaker": "Name", "native": "Native script line", "romanized": "Romanized phonetics", "english": "Meaning"}\n'
        '  ],\n'
        '  "lyrics": {\n'
        '    "suno_style_prompt": "Genre, instruments, mood, vocal type, BPM (for music_video/dance; empty string otherwise)",\n'
        '    "bpm": 128,\n'
        '    "native": "Full song lyrics in native script with [Verse]/[Chorus]/[Bridge] tags (or empty string)",\n'
        '    "romanized": "Full song lyrics in Romanized phonetics ready to paste into Suno/LTX-2.5 (or empty string)"\n'
        '  }\n'
        "}"
    )

    t0 = time.perf_counter()
    raw_json = _ollama_chat(
        a_model,
        "You are a master film director and JSON producer. Output strictly valid JSON only — no markdown fences, no commentary.",
        assembler_prompt,
        json_mode=True,
        temperature=0.85,
        ollama_url=ollama_url,
    )
    timings["assembly_pass_sec"] = round(time.perf_counter() - t0, 2)

    assembled = _extract_json(raw_json)
    storyboard = assembled.get("storyboard") or assembled
    screenplay = str(assembled.get("screenplay") or "")
    dialogue_native = assembled.get("dialogue_native") or []
    lyrics = assembled.get("lyrics") or {}

    plan["timings_sec"] = timings
    return {
        "routing_plan": plan,
        "storyboard": storyboard,
        "screenplay": screenplay,
        "dialogue_native": dialogue_native,
        "lyrics": lyrics,
    }


def run_dialogue_specialist(
    *,
    theme: str,
    language: str = "",
    video_type: str = "skit",
    model_override: str | None = None,
    ollama_url: str = OLLAMA_URL,
) -> dict[str, Any]:
    installed = list_ollama_models(ollama_url)
    if not installed:
        raise RuntimeError(f"No Ollama models found at {ollama_url}.")
    plan = plan_routing(theme, language, video_type, installed)
    model = model_override or plan["dialogue_model"]
    t0 = time.perf_counter()
    raw = _ollama_chat(
        model,
        (
            "You are an acclaimed Indian & world cinema dialogue writer and lyricist. "
            "Write authentic, witty, natural conversational dialogue or song lyrics matching the exact language, "
            "slang, idioms, and emotional tone — NEVER stiff textbook translations. Return strictly valid JSON."
        ),
        (
            f"Theme: {theme}\nType: {video_type}\nLanguage: {language or 'auto'}\n"
            "Return JSON with schema:\n"
            '{"characters": [{"name": "...", "voice_style": "..."}], '
            '"lines": [{"scene_number": 1, "speaker": "...", "native": "...", "romanized": "...", "english": "...", "delivery": "..."}]}'
        ),
        json_mode=True,
        ollama_url=ollama_url,
    )
    elapsed = round(time.perf_counter() - t0, 2)
    return {"model": model, "language": plan["language"], "result": _extract_json(raw), "elapsed_sec": elapsed}


def run_cinematography_specialist(
    *,
    theme: str,
    video_type: str = "skit",
    style: str = "realistic",
    video_format: str = "long",
    dialogue_context: str = "",
    model_override: str | None = None,
    ollama_url: str = OLLAMA_URL,
) -> dict[str, Any]:
    installed = list_ollama_models(ollama_url)
    if not installed:
        raise RuntimeError(f"No Ollama models found at {ollama_url}.")
    plan = plan_routing(theme, "", video_type, installed)
    model = model_override or plan["cinematography_model"]
    aspect_hint = "9:16 vertical mobile framing (YouTube Shorts, 1088x1920)" if video_format == "short" else "16:9 widescreen cinema (1920x1088)"
    t0 = time.perf_counter()
    raw = _ollama_chat(
        model,
        (
            "You are an award-winning film cinematographer, choreographer, and LTX-2.5 visual director. "
            "Keep faces visible (front/3-4 angle, camera arcs <= 45 degrees, NO 360-degree spins), match body language "
            "and facial expressions strictly to the scene mood, and maintain outfit/lighting continuity. Return strictly valid JSON."
        ),
        (
            f"Theme: {theme}\nType: {video_type}\nStyle: {style}\nFormat: {aspect_hint}\n"
            f"Dialogue/context:\n{dialogue_context or '(derive from theme)'}\n"
            "Return JSON with schema:\n"
            '{"visual_style": "...", "lighting_palette": "...", '
            '"shots": [{"scene_number": 1, "camera": "...", "lighting": "...", "blocking_and_choreography": "...", "expression_and_body_language": "...", "outfits": "...", "audio_cues": "..."}]}'
        ),
        json_mode=True,
        ollama_url=ollama_url,
    )
    elapsed = round(time.perf_counter() - t0, 2)
    return {"model": model, "video_type": video_type, "video_format": video_format, "result": _extract_json(raw), "elapsed_sec": elapsed}


def run_direct_llm(
    *,
    prompt: str,
    model: str | None = None,
    system_prompt: str = "You are a helpful, concise creative assistant.",
    json_mode: bool = False,
    temperature: float = 0.7,
    ollama_url: str = OLLAMA_URL,
) -> dict[str, Any]:
    installed = list_ollama_models(ollama_url)
    if not installed:
        raise RuntimeError(f"No Ollama models found at {ollama_url}.")
    chosen = model or _pick_installed(installed, ["qwen3:30b", "qwen3:14b", "gemma4:26b", "sarvam-m"]) or installed[0]
    t0 = time.perf_counter()
    raw = _ollama_chat(
        chosen,
        system_prompt,
        prompt,
        json_mode=json_mode,
        temperature=temperature,
        ollama_url=ollama_url,
    )
    elapsed = round(time.perf_counter() - t0, 2)
    parsed = _extract_json(raw) if json_mode else raw
    return {"model": chosen, "response": parsed, "elapsed_sec": elapsed}


def run_lyrics_specialist(
    *,
    theme: str,
    language: str = "",
    genre: str = "cinematic",
    mood: str = "energetic",
    bpm: int | None = None,
    duration_sec: int = 45,
    model_override: str | None = None,
    ollama_url: str = OLLAMA_URL,
) -> dict[str, Any]:
    """Generate Suno-ready & LTX-2.5-ready song lyrics (native + Romanized + style tags) via local Ollama."""
    installed = list_ollama_models(ollama_url)
    if not installed:
        raise RuntimeError(f"No Ollama models found at {ollama_url}.")
    plan = plan_routing(theme, language, "music_video", installed)
    model = model_override or plan["dialogue_model"]
    bpm_line = f"Target BPM: {bpm}" if bpm else "Choose a fitting BPM for the genre."
    t0 = time.perf_counter()
    raw = _ollama_chat(
        model,
        (
            "You are a hit film lyricist & music producer for South Indian (Tollywood/Kollywood), Indian (Bollywood), "
            "and global music videos. Write catchy, rhythmic, singable lyrics with authentic poetic rhythm, rhyme, "
            "and cultural flavor — NEVER stiff literal translations. Output strictly valid JSON."
        ),
        (
            f"Theme: {theme}\nLanguage: {language or 'auto'}\nGenre: {genre}\nMood: {mood}\n"
            f"{bpm_line}\nTarget song duration: ~{duration_sec} seconds.\n\n"
            "Return JSON with schema:\n"
            '{"title": "...", "suno_style_prompt": "genre, instruments, vocal style, tempo, mood", "bpm": 128, '
            '"native_lyrics": "[Verse 1]\\n...\\n[Chorus]\\n...", '
            '"romanized_lyrics": "[Verse 1]\\n...\\n[Chorus]\\n...", '
            '"english_translation": "...", '
            '"sections": [{"section": "Verse 1", "approx_sec": 12, "native": "...", "romanized": "...", "visual_hook": "..."}]}'
        ),
        json_mode=True,
        ollama_url=ollama_url,
    )
    elapsed = round(time.perf_counter() - t0, 2)
    return {"model": model, "language": plan["language"], "result": _extract_json(raw), "elapsed_sec": elapsed}


# ==============================================================================
# 4-STAGE PROFESSIONAL CINEMA STUDIO PIPELINE (Concept -> Screenplay -> Cinematography -> Storyboard)
# ==============================================================================

def run_studio_concept(
    *,
    theme: str,
    video_type: str = "shortfilm",
    genre: str = "",
    style: str = "realistic",
    language: str = "",
    video_format: str = "long",
    total_duration: int | None = None,
    existing_script: str = "",
    cast: list[dict[str, Any]] | None = None,
    model_override: str | None = None,
    ollama_url: str = OLLAMA_URL,
) -> dict[str, Any]:
    """Stage 1: Identify concept, storyline arc, character bible, and world/production design."""
    if cast:
        cast_summary = "; ".join(
            f"{c.get('name', '')} ({c.get('description', '')})" if c.get("description") else str(c.get("name", ""))
            for c in cast
            if c.get("name")
        )
        if cast_summary:
            theme = (
                f"{theme}\n\nRECURRING SERIES CAST LOCK (MANDATORY): Use ONLY these exact recurring lead characters "
                f"with their exact names and physical descriptions: {cast_summary}."
            )
    installed = list_ollama_models(ollama_url)
    if not installed:
        raise RuntimeError(f"No Ollama models found at {ollama_url}.")
    plan = plan_routing(theme, language, video_type, installed)
    model = model_override or plan["assembler_model"]
    t0 = time.perf_counter()
    raw = _ollama_chat(
        model,
        (
            "You are an IMAX & global cinema showrunner and creative producer. Given a theme, genre, or rough script, "
            "establish the master Concept & Story Bible: logline, narrative/musical arc, permanent character bible "
            "(plain neutral studio clothing in turnaround_prompt ONLY for face/body lock), visual world bible, and "
            "sound/music direction. Return strictly valid JSON."
        ),
        (
            f"Theme: {theme}\nType: {video_type} | Genre: {genre or 'auto'} | Language: {language or 'auto'}\n"
            f"Format: {video_format} | Target total duration: {total_duration or 'natural'}s\n"
            f"Existing user script (if any):\n{existing_script or '(none - originate from theme)'}\n\n"
            "Return JSON with schema:\n"
            '{"title": "...", "logline": "...", "genre": "...", "video_type": "...", "language": "...", '
            '"format": "long|short", "story_arc": [{"act": "Act 1 / Intro", "beat": "...", "emotion": "..."}], '
            '"world_and_palette": {"locations": ["..."], "color_palette": "...", "lighting_mood": "...", "production_design": "..."}, '
            '"music_and_sound_direction": {"style": "...", "bpm": 120, "suno_style_prompt": "..."}, '
            '"scene_outline": [{"scene_number": 1, "title": "...", "location": "...", "time_of_day": "...", "approx_duration_sec": 30, "summary": "..."}], '
            '"characters": [{"name": "...", "role": "...", "description": "age, ethnicity, build, face, skin tone, hair (NO story outfit)", '
            '"turnaround_prompt": "Full-body 3-view turnaround sheet (front, 3/4 side profile, back) on neutral light-gray background in plain fitted gray t-shirt and dark pants, ' + _sheet_style_for(style) + ', NO text"}]}'
        ),
        json_mode=True,
        ollama_url=ollama_url,
    )
    return {"stage": "concept", "model": model, "routing_plan": plan, "concept": _extract_json(raw), "elapsed_sec": round(time.perf_counter() - t0, 2)}


def run_studio_screenplay(
    *,
    concept: dict[str, Any],
    language: str = "",
    video_type: str = "shortfilm",
    total_duration: int | None = None,
    scene_focus: dict[str, Any] | None = None,
    previous_scene_summary: str = "",
    previous_outfits: str = "",
    native_script: bool = False,
    model_override: str | None = None,
    ollama_url: str = OLLAMA_URL,
) -> dict[str, Any]:
    """Stage 2: Write screenplay (full short OR single chunked scene for episodes/movies) + authentic dialogue/lyrics."""
    installed = list_ollama_models(ollama_url)
    if not installed:
        raise RuntimeError(f"No Ollama models found at {ollama_url}.")
    theme_hint = str(concept.get("title") or concept.get("logline") or "")
    lang = language or str(concept.get("language") or "")
    vtype = video_type or str(concept.get("video_type") or "shortfilm")
    plan = plan_routing(theme_hint, lang, vtype, installed)
    model = model_override or plan["dialogue_model"]
    is_music = vtype.lower().strip() in {"music_video", "dance", "concert", "jam_session", "devotional"}
    chunk_instructions = ""
    if scene_focus:
        chunk_instructions = (
            f"\nPER-SCENE CHUNK MODE: Write ONLY Scene {scene_focus.get('scene_number', 1)} from the outline:\n"
            f"{json.dumps(scene_focus, ensure_ascii=False)}\n"
            f"Previous scene summary (for story continuity): {previous_scene_summary or '(opening scene)'}\n"
            f"Previous scene outfits (carry verbatim if same time/event): {previous_outfits or '(none yet)'}\n"
            "Return ONLY this single scene inside the `scenes` array (broken into 1 or multiple 3..12s shots), plus a "
            "concise 2-sentence `scene_recap` field for passing to the next scene.\n"
        )
    t0 = time.perf_counter()
    raw = _ollama_chat(
        model,
        (
            "You are an acclaimed global & Indian cinema screenwriter and hit lyricist. "
            "Write a complete scene-by-scene screenplay from the Concept Bible. Decide naturally whether each scene "
            "needs 1 continuous shot or multiple shots (each shot 3..12 seconds for LTX-2.5). "
            "For dialogue scenes, write witty, natural 100% modern colloquial local-language spoken slang (native script + "
            "Romanized phonetics — just how real young locals talk, including natural everyday loanwords transliterated "
            "into native script; NEVER formal, literary, news-anchor, or textbook phrasing!) spoken at normal human "
            "conversational speed, sizing each shot's duration generously (up to 12s, splitting long exchanges across "
            "multiple shots rather than rushing or cutting off). For music/dance/concert videos, write rhythmic "
            "Suno-ready lyrics + song sections. Return strictly valid JSON."
        ),
        (
            f"Concept Bible:\n{json.dumps(concept, ensure_ascii=False)}\n\n"
            f"Type: {vtype} | Language: {lang or 'auto'} | Target duration: {total_duration or 'natural'}s | Music/Dance mode: {is_music}\n"
            f"{chunk_instructions}\n"
            "Return JSON with schema:\n"
            '{"screenplay_text": "Formatted screenplay with INT./EXT. headings, action, dialogue/lyrics", '
            '"scene_recap": "2-sentence summary of what happened & where characters ended up for next-scene continuity", '
            '"lyrics": {"suno_style_prompt": "...", "bpm": 128, "native": "...", "romanized": "..."}, '
            '"scenes": [{"scene_number": 1, "slugline": "INT. LOCATION - TIME", "summary": "...", '
            '"same_outfit_as_previous": false, "outfits": "exact outfits for every character in this scene", '
            '"shots": [{"shot_number": 1, "duration": 8, "beat_action": "...", '
            '"dialogue_or_lyric": {"speaker": "...", "native": "...", "romanized": "...", "english": "...", "delivery": "..."}}]}]}'
        ),
        json_mode=True,
        ollama_url=ollama_url,
    )
    return {"stage": "screenplay", "model": model, "screenplay": _extract_json(raw), "elapsed_sec": round(time.perf_counter() - t0, 2)}


def run_studio_cinematography(
    *,
    concept: dict[str, Any],
    screenplay: dict[str, Any],
    video_type: str = "shortfilm",
    style: str = "realistic",
    video_format: str = "long",
    model_override: str | None = None,
    ollama_url: str = OLLAMA_URL,
) -> dict[str, Any]:
    """Stage 3: Direct shot-by-shot cinematography, camera moves, dance/concert light choreography, and expressions."""
    installed = list_ollama_models(ollama_url)
    if not installed:
        raise RuntimeError(f"No Ollama models found at {ollama_url}.")
    theme_hint = str(concept.get("title") or "")
    vtype = video_type or str(concept.get("video_type") or "shortfilm")
    plan = plan_routing(theme_hint, "", vtype, installed)
    model = model_override or plan["cinematography_model"]
    aspect_hint = "9:16 vertical mobile framing (1088x1920)" if video_format == "short" else "16:9 IMAX widescreen (1920x1088)"
    t0 = time.perf_counter()
    raw = _ollama_chat(
        model,
        (
            "You are an IMAX Director of Photography, dance choreographer, and concert lighting designer. "
            "For EVERY shot in the screenplay, specify exact lens/framing, smooth camera movement (front or 3/4 angles, "
            "arcs <= 45 degrees, NO 360-degree back-turning spins so faces stay locked), natural character-to-character "
            "eye contact (in dialogue scenes keep BOTH actors framed or use an over-the-shoulder shot so characters look "
            "at EACH OTHER, NEVER zooming past one actor into a solo straight-to-lens close-up), actor blocking OR dance "
            "choreography (for dance/music videos) OR concert light choreography (for concert/jam sessions), "
            "body language & facial expressions strictly matching the scene mood, and sound/music cues. "
            "Return strictly valid JSON."
        ),
        (
            f"Style: {style} | Format: {aspect_hint} | Type: {vtype}\n"
            f"World & Palette:\n{json.dumps(concept.get('world_and_palette', {}), ensure_ascii=False)}\n"
            f"Screenplay Scenes & Shots:\n{json.dumps(screenplay.get('scenes', []), ensure_ascii=False)}\n\n"
            "Return JSON with schema:\n"
            '{"shot_list": [{"scene_number": 1, "shot_number": 1, "duration": 8, "lens_and_framing": "...", '
            '"camera_movement": "...", "blocking_or_choreography": "...", "lighting_and_light_choreography": "...", '
            '"expression_and_body_language": "...", "sound_and_music_cue": "..."}]}'
        ),
        json_mode=True,
        ollama_url=ollama_url,
    )
    return {"stage": "cinematography", "model": model, "cinematography": _extract_json(raw), "elapsed_sec": round(time.perf_counter() - t0, 2)}


def run_studio_storyboard(
    *,
    concept: dict[str, Any],
    screenplay: dict[str, Any],
    cinematography: dict[str, Any],
    style: str = "realistic",
    video_format: str = "long",
    native_script: bool = False,
    model_override: str | None = None,
    ollama_url: str = OLLAMA_URL,
) -> dict[str, Any]:
    """Stage 4: Compile Concept + Screenplay + Cinematography into render-ready storyboard.json for FLUX/Qwen + LTX-2.5."""
    installed = list_ollama_models(ollama_url)
    if not installed:
        raise RuntimeError(f"No Ollama models found at {ollama_url}.")
    plan = plan_routing(str(concept.get("title") or ""), str(concept.get("language") or ""), str(concept.get("video_type") or "shortfilm"), installed)
    model = model_override or plan["assembler_model"]
    script_note = (
        "Write all spoken dialogue quotes inside `prompt` in NATIVE SCRIPT using modern colloquial spoken slang."
        if native_script
        else "Write spoken dialogue quotes inside `prompt` in clear Romanized colloquial spoken slang."
    )
    t0 = time.perf_counter()
    raw = _ollama_chat(
        model,
        (
            "You are a supervising film producer compiling the final render-ready storyboard JSON for image keyframe "
            "generation and LTX-2.5 video rendering. Flatten all scenes and shots in exact order into sequential "
            "storyboard entries (each 3..12s) preserving character descriptions, outfits, same_outfit_as_previous, "
            "continue_from_previous_frame, keyframe_prompt (frame 0 still), and complete self-contained LTX-2.5 "
            f"video+audio prompt. {script_note} Return strictly valid JSON."
        ),
        (
            f"Format: {video_format} | Style: {style}\n"
            f"Concept:\n{json.dumps(concept, ensure_ascii=False)}\n"
            f"Screenplay:\n{json.dumps(screenplay.get('scenes', []), ensure_ascii=False)}\n"
            f"Cinematography:\n{json.dumps(cinematography.get('shot_list', []), ensure_ascii=False)}\n\n"
            "Return JSON with exact create_story.py schema:\n"
            '{"title": "...", "format": "' + video_format + '", "setting": "...", '
            '"characters": [{"name": "...", "description": "...", "turnaround_prompt": "..."}], '
            '"scenes": [{"scene_number": 1, "source_scene": 1, "source_shot": 1, "title": "...", "duration": 8, '
            '"style": "' + style + '", "same_outfit_as_previous": false, "continue_from_previous_frame": false, "outfits": "...", '
            '"keyframe_prompt": "...", "prompt": "..."}]}'
        ),
        json_mode=True,
        temperature=0.5,
        ollama_url=ollama_url,
    )
    return {"stage": "storyboard", "model": model, "storyboard": _extract_json(raw), "elapsed_sec": round(time.perf_counter() - t0, 2)}


def run_studio_produce(
    *,
    theme: str,
    video_type: str = "shortfilm",
    genre: str = "",
    style: str = "realistic",
    language: str = "",
    video_format: str = "long",
    total_duration: int | None = None,
    existing_script: str = "",
    native_script: bool = False,
    cast: list[dict[str, Any]] | None = None,
    ollama_url: str = OLLAMA_URL,
) -> dict[str, Any]:
    """Master One-Click Studio Pipeline: Concept -> Screenplay/Lyrics -> Cinematography -> Render Storyboard (all JSON)."""
    s1 = run_studio_concept(
        theme=theme,
        video_type=video_type,
        genre=genre,
        style=style,
        language=language,
        video_format=video_format,
        total_duration=total_duration,
        existing_script=existing_script,
        cast=cast,
        ollama_url=ollama_url,
    )
    s2 = run_studio_screenplay(
        concept=s1["concept"],
        language=language,
        video_type=video_type,
        total_duration=total_duration,
        native_script=native_script,
        ollama_url=ollama_url,
    )
    s3 = run_studio_cinematography(
        concept=s1["concept"],
        screenplay=s2["screenplay"],
        video_type=video_type,
        style=style,
        video_format=video_format,
        ollama_url=ollama_url,
    )
    s4 = run_studio_storyboard(
        concept=s1["concept"],
        screenplay=s2["screenplay"],
        cinematography=s3["cinematography"],
        style=style,
        video_format=video_format,
        native_script=native_script,
        ollama_url=ollama_url,
    )
    return {
        "routing_plan": s1["routing_plan"],
        "stage_timings_sec": {
            "concept": s1["elapsed_sec"],
            "screenplay": s2["elapsed_sec"],
            "cinematography": s3["elapsed_sec"],
            "storyboard": s4["elapsed_sec"],
        },
        "concept": s1["concept"],
        "screenplay": s2["screenplay"],
        "cinematography": s3["cinematography"],
        "storyboard": s4["storyboard"],
    }


def run_studio_scene_chunk(
    *,
    concept: dict[str, Any],
    scene_outline_item: dict[str, Any],
    previous_scene_summary: str = "",
    previous_outfits: str = "",
    video_type: str = "shortfilm",
    style: str = "realistic",
    language: str = "",
    video_format: str = "long",
    native_script: bool = False,
    ollama_url: str = OLLAMA_URL,
) -> dict[str, Any]:
    """Run Stages 2 -> 3 -> 4 for ONE single scene (ideal for 30-min episodes & 3-hour movies)."""
    approx_dur = scene_outline_item.get("approx_duration_sec")
    s2 = run_studio_screenplay(
        concept=concept,
        language=language,
        video_type=video_type,
        total_duration=int(approx_dur) if approx_dur else None,
        scene_focus=scene_outline_item,
        previous_scene_summary=previous_scene_summary,
        previous_outfits=previous_outfits,
        native_script=native_script,
        ollama_url=ollama_url,
    )
    s3 = run_studio_cinematography(
        concept=concept,
        screenplay=s2["screenplay"],
        video_type=video_type,
        style=style,
        video_format=video_format,
        ollama_url=ollama_url,
    )
    s4 = run_studio_storyboard(
        concept=concept,
        screenplay=s2["screenplay"],
        cinematography=s3["cinematography"],
        style=style,
        video_format=video_format,
        native_script=native_script,
        ollama_url=ollama_url,
    )
    scenes_list = s2["screenplay"].get("scenes") or []
    last_outfits = str(scenes_list[-1].get("outfits") or previous_outfits) if scenes_list else previous_outfits
    scene_recap = str(s2["screenplay"].get("scene_recap") or scene_outline_item.get("summary") or "")
    return {
        "scene_number": int(scene_outline_item.get("scene_number", 1)),
        "title": str(scene_outline_item.get("title") or f"Scene {scene_outline_item.get('scene_number', 1)}"),
        "scene_recap": scene_recap,
        "last_outfits": last_outfits,
        "stage_timings_sec": {
            "screenplay": s2["elapsed_sec"],
            "cinematography": s3["elapsed_sec"],
            "storyboard": s4["elapsed_sec"],
        },
        "screenplay": s2["screenplay"],
        "cinematography": s3["cinematography"],
        "storyboard": s4["storyboard"],
    }
