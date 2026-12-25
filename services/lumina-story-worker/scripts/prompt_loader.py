#!/usr/bin/env python3
"""Modular prompt loader for Vast.ai Cinema Studio.

Loads editable prompt files dynamically from `prompts/`:
  - prompts/common/base_rules.md
  - prompts/common/styles.json
  - prompts/common/song_sync.md
  - prompts/types/<video_type>.md
  - prompts/documentary/<doc_mode>.md

Adding a new video type or documentary sub-mode only requires dropping a new `.md` file
into `prompts/types/` or `prompts/documentary/` — no Python changes needed.
"""

from __future__ import annotations

import json
import os
import random
from pathlib import Path

PROMPTS_ROOT = Path(__file__).resolve().parent.parent / "prompts"


def _parse_frontmatter_md(path: Path) -> tuple[dict[str, str], str]:
    """Parse optional `key: value` header lines separated by `---` from Markdown body."""
    text = path.read_text(encoding="utf-8").strip()
    meta: dict[str, str] = {}
    if "\n---\n" in text:
        head, body = text.split("\n---\n", 1)
        for line in head.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip().lower()] = v.strip()
        return meta, body.strip()
    return meta, text


def get_style_visual_directives(style: str) -> tuple[str, str]:
    """Return `(turnaround_sheet_style, keyframe_style)` from `prompts/common/styles.json`."""
    styles_path = PROMPTS_ROOT / "common" / "styles.json"
    s = (style or "realistic").lower().strip()
    try:
        data = json.loads(styles_path.read_text(encoding="utf-8"))
        entry = data.get(s) or data.get("default") or {}
        if entry.get("sheet") and entry.get("frame"):
            return str(entry["sheet"]), str(entry["frame"])
    except Exception:
        pass
    return (
        "raw candid 35mm DSLR photograph, natural skin pores and texture, subtle film grain, NOT airbrushed or 3D CGI",
        "raw candid 35mm cinema still photograph shot on a 50mm eye-level lens, natural skin pores, subtle film grain, NOT plastic or CGI",
    )


def load_type_directive(video_type: str) -> tuple[str, str]:
    """Return `(role_desc, type_focus)` loaded from `prompts/types/<video_type>.md`."""
    vt = (video_type or "skit").lower().strip()
    if vt == "psytrance":
        vt = "concert"
    # Check live Admin/Org AI-generated custom studio prompts on shared volume first (zero-restart!)
    _custom_dir = Path(os.environ.get("LUMINA_BASE_DIR", "/data/vast-stories")).expanduser() / "_custom_type_prompts"
    _custom_md = _custom_dir / f"{vt}.md"
    if _custom_md.exists():
        meta, body = _parse_frontmatter_md(_custom_md)
        role = meta.get("role") or f"award-winning {vt} director and writer"
        return role, body
    md_path = PROMPTS_ROOT / "types" / f"{vt}.md"
    if md_path.exists():
        meta, body = _parse_frontmatter_md(md_path)
        role = meta.get("role") or f"award-winning {vt} director and writer"
        return role, body
    return (
        f"award-winning {vt} director and writer",
        f"Craft an engaging, visually cohesive {vt} with vivid action, natural pacing, expressive visuals, and rich audio.",
    )


def list_doc_modes() -> list[str]:
    """Dynamically list all available documentary modes from `prompts/documentary/*.md`."""
    doc_dir = PROMPTS_ROOT / "documentary"
    modes = sorted(p.stem for p in doc_dir.glob("*.md")) if doc_dir.exists() else []
    return ["auto"] + modes


def resolve_doc_mode(doc_mode: str, theme: str) -> str:
    """Resolve `doc_mode='auto'` from keywords in `theme`."""
    if doc_mode and doc_mode != "auto":
        return doc_mode
    t = (theme or "").lower()
    if any(k in t for k in ("safe areas", "unsafe", "areas to avoid", "nightlife", "night life", "shopping centers", "shopping areas", "hidden gems", "before you visit", "city tourism")):
        return "city_tourism_guide"
    if any(k in t for k in ("rural", "village", "countryside", "villages of", "farm life")):
        return "rural_life"
    if any(k in t for k in ("mountain", "highland", "alpine", "himalaya", "andes", "alps", "peaks")):
        return "mountains_highlands"
    if any(k in t for k in ("beach", "coast", "coastline", "island", "islands", "seaside")):
        return "beaches_coasts"
    if any(k in t for k in ("unspoiled", "untouched nature", "hidden wilderness", "pristine", "remote valleys")):
        return "unspoiled_nature"
    if any(k in t for k in ("resort", "eco-lodge", "luxury hotel", "tourism", "retreat", "vacation spots")):
        return "resorts_tourism"
    if any(k in t for k in ("culture", "tradition", "custom", "marriage", "festival", "tribal", "heritage of")):
        return "culture_traditions"
    if any(k in t for k in ("economy", "economic", "policy", "policies", "industries", "commerce", "exports", "gdp")):
        return "economy_policy"
    if any(k in t for k in ("population", "demographic", "immigration", "migration", "diaspora", "society")):
        return "demographics_society"
    if any(k in t for k in ("encyclopedia", "complete guide", "everything about", "explained")):
        return "encyclopedia"
    if any(k in t for k in ("countries in", "continent", "asia", "europe", "africa", "south america", "north america", "middle east", "southeast asia", "scandinavia", "world wonders", "around the world")):
        return "region_tour"
    if any(k in t for k in ("itinerary", "1 day", "2 day", "3 day", "5 day", "7 day", "10 day", "days in", "day trip")):
        return "itinerary"
    if any(k in t for k in ("top 10", "top ten", "10 best", "10 must")):
        return "top_10"
    if any(k in t for k in ("top ", "best ", "attractions", "places to visit", "must visit")):
        return "top_attractions"
    if any(k in t for k in ("city tour", "walking tour", "24 hours in", "48 hours in", "tour of", "itinerary", "explore ")):
        return "city_tour"
    if any(k in t for k in ("street food", "food tour", "culinary", "dishes", "biryani", "ramen", "tacos")):
        return "food_street"
    if any(k in t for k in ("wildlife", "bbc earth", "sanctuary", "safari", "tiger", "lion", "elephant", "eagle", "whale", "jungle")):
        return "wildlife"
    if any(k in t for k in ("product review", "unboxing", "hands-on", "review of", "iphone", "camera", "car review", "gadget")):
        return "product_review"
    if any(k in t for k in ("space", "black hole", "mars", "galaxy", "jwst", "universe", "planet", "cosmos", "nasa", "isro")):
        return "space"
    if any(k in t for k in ("mega engineering", "megastructure", "bridge", "burj", "bullet train", "dam", "tunnel", "skyscraper", "gigafactory", "rocket engine")):
        return "mega_engineering"
    if any(k in t for k in ("history", "ancient", "empire", "civilization", "kingdom", "war", "dynasty", "medieval", "pharaoh", "roman")):
        return "historical"
    if any(k in t for k in ("science", "quantum", "physics", "biology", "how ", "dna", "atom", "brain", "chemistry")):
        return "science"
    if any(k in t for k in ("mystery", "unsolved", "bermuda", "lost city", "atlantis", "secret of", "disappeared")):
        return "mystery"
    if any(k in t for k in ("business", "how apple", "how nvidia", "brand", "startup", "empire", "rivalry", "billion dollar")):
        return "business_case"
    if any(k in t for k in ("survival", "extreme", "everest", "arctic", "deep sea", "rescue", "dangerous job")):
        return "survival_extreme"
    if any(k in t for k in ("country", "nation", "travel guide", "japan", "india", "italy", "iceland", "switzerland")):
        return "country"
    return "nature"


def load_doc_mode_directive(doc_mode: str, theme: str = "") -> tuple[str, str, bool]:
    """Return `(resolved_mode, guidance_text, wants_gps_map)` from `prompts/documentary/<mode>.md`."""
    eff_mode = resolve_doc_mode(doc_mode, theme)
    md_path = PROMPTS_ROOT / "documentary" / f"{eff_mode}.md"
    if not md_path.exists():
        md_path = PROMPTS_ROOT / "documentary" / "nature.md"
    if md_path.exists():
        meta, body = _parse_frontmatter_md(md_path)
        wants_map = meta.get("wants_gps_map", "false").lower() in ("true", "1", "yes")
        return eff_mode, body, wants_map
    return eff_mode, "Cinematic documentary cinematography, clear narration, and authentic environmental Foley.", False


def build_storyboard_prompt(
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
    """Assemble the complete LLM storyboard instruction prompt from modular files under `prompts/`."""
    role_desc, type_focus = load_type_directive(video_type)
    sheet_style_desc, _ = get_style_visual_directives(style)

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

    if language:
        script_rule = (
            f"Write the quoted spoken lines in native {language} script (e.g. తెలుగు for Telugu, हिन्दी for Hindi, தமிழ் for Tamil) with natural pronunciation"
            if native_script
            else f"Write the quoted spoken lines in clear phonetic Romanized {language} (using English letters)"
        )
        lang_line = (
            f"4b. ALL spoken dialogue MUST be in natural, modern, colloquial everyday spoken **{language}** — NEVER formal, literary, or textbook {language}! "
            f"Use witty, funny, flirty everyday spoken slang, playful teasing, and punchy comebacks (e.g., if Telugu: "
            f"authentic conversational Hyderabad/Andhra youthful banter like 'Ayyo', 'Overaction aapu', 'Nijanga na?', 'Abba cha', 'Sare le', using 'sugar' not 'panchadara'). "
            f"{script_rule} so LTX-2.5 pronounces it naturally AND explicitly mention the spoken language & tone in each scene.\n"
        )
    else:
        lang_line = (
            "4b. Write sharp, natural, witty everyday spoken dialogue (NEVER stiff or textbook phrasing). "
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
        "or vertical cinematic framing on a 50mm eye-level lens.\n"
        if video_format == "short"
        else "WIDESCREEN 16:9 FORMAT (YouTube / Cinema, 1280x768 / 1920x1088): Compose rich horizontal cinematic framing.\n"
    )

    song_block = ""
    if song_context:
        song_tpl_path = PROMPTS_ROOT / "common" / "song_sync.md"
        sc_dur = int(round(float(song_context.get("duration") or total_duration or 30)))
        sc_title = str(song_context.get("title") or "").strip()
        sc_tags = str(song_context.get("tags") or "").strip()
        sc_lyrics = str(song_context.get("lyrics") or "").strip() or "(Instrumental / rhythmic performance)"
        if song_tpl_path.exists():
            song_block = "\n" + song_tpl_path.read_text(encoding="utf-8").format(
                song_title=sc_title, song_tags=sc_tags, song_duration=sc_dur, song_lyrics=sc_lyrics
            ).strip() + "\n\n"
        vt = song_context.get("vocal_timeline") if isinstance(song_context.get("vocal_timeline"), dict) else {}
        vt_segs = vt.get("segments") if isinstance(vt.get("segments"), list) else []
        if vt_segs:
            st_off = float(song_context.get("audio_start_time") or 0.0)
            end_lim = st_off + float(sc_dur)
            lines_vt = []
            for seg in vt_segs:
                s0 = float(seg.get("start_sec") or 0.0)
                s1 = float(seg.get("end_sec") or 0.0)
                if s1 <= st_off or s0 >= end_lim:
                    continue
                rel0 = max(0.0, s0 - st_off)
                rel1 = min(float(sc_dur), s1 - st_off)
                is_sg = bool(seg.get("is_singing"))
                sgr = str(seg.get("singer") or ("vocalist" if is_sg else "instrumental"))
                lyr = str(seg.get("lyrics") or "").strip()
                lines_vt.append(
                    f"  - [{rel0:.1f}s -> {rel1:.1f}s] {'SINGING (' + sgr + ')' if is_sg else 'INSTRUMENTAL / CROWD ONLY (NO SINGING)'}"
                    + (f": \"{lyr[:120]}\"" if lyr else "")
                )
            if lines_vt:
                song_block += (
                    "EXACT MEASURED AUDIO TIMELINE (MANDATORY — NEVER MAKE SINGERS SING DURING INSTRUMENTAL SECTIONS!):\n"
                    + "\n".join(lines_vt) + "\n"
                    "- SYNCHRONIZE BOTH `keyframe_prompt` (starting image) AND `prompt` (video motion) to each measured audio segment so frame 0 matches the audio from the very first millisecond.\n"
                    "- Whenever a scene falls in an `INSTRUMENTAL / CROWD ONLY` window (opening intro, mid-song guitar/drum break, or closing outro): in BOTH `keyframe_prompt` and `prompt`, the vocalist(s) MUST hold their microphones DOWN at waist/chest level with mouths CLOSED — walking across the stage, waving to the audience, bouncing/dancing to the beat, hyping the crowd, or cutting to the guitarist/drummer — NEVER holding the mic to their lips!\n"
                    "- Whenever a scene falls in a `SINGING (male)` or `SINGING (female)` window: in BOTH `keyframe_prompt` and `prompt`, ONLY that specific singer holds the mic near their mouth with active lip movement; any non-singing partner keeps their mic DOWN and lips CLOSED.\n"
                    "- Only during `SINGING (duet)` do both singers sing into their microphones together.\n\n"
                )

    doc_block = ""
    wants_gps_map = False
    vtype_low = video_type.lower().strip()
    is_tour = vtype_low == "tour"
    is_doc = vtype_low in ("documentary", "tour")
    if is_doc:
        eff_doc_mode, doc_guidance, _ = load_doc_mode_directive(
            "itinerary" if itinerary_days and doc_mode == "auto" else doc_mode, theme
        )
        # GPS point-to-point route maps are exclusively for Tours & Travel (not Documentaries)
        wants_gps_map = is_tour
        itype_txt = f" with a **{itinerary_type}** travel vibe/focus" if itinerary_type else ""
        default_days = itinerary_days or 4
        days_note = (
            f"- ITINERARY LENGTH & STYLE: Plan a complete, realistic **{default_days}-day** itinerary{itype_txt} "
            f"(Day 1 through Day {default_days}), grouping nearby attractions logically by day with realistic travel times.\n"
            if (itinerary_days or itinerary_type or eff_doc_mode == "itinerary")
            else ""
        )
        narr_lang = language.strip() or "English"
        if is_tour:
            narr_gender = (
                "warm, enthusiastic female travel-host" if narrator == "female"
                else ("warm, enthusiastic male travel-host" if narrator == "male" else "warm, enthusiastic, friendly travel-guide host")
            )
            mode_header = f"TRAVEL TOUR GUIDE MODE ({eff_doc_mode.upper()})"
            narr_rule = (
                f"- TRAVEL-HOST VOICEOVER NARRATION (`narration` FIELD — MANDATORY IN EVERY SCENE): Write lively, warm, "
                f"practical travel-guide narration in {narr_lang} ({'native script' if native_script else 'clear natural phrasing'}, "
                f"tone suited for a {narr_gender}, ~10-18 words per 6-8s scene) inside each scene's `narration` field. "
                "Sound like an insider travel host guiding a viewer on vacation — give practical tips (best time to visit, "
                "must-try local food/dish, how to get to the next stop, what makes this spot unforgettable) rather than "
                "dry encyclopedic documentary lecture! Keep `prompt` focused 100% on inviting travel visuals, smooth camera "
                "movement, and crisp on-location environmental Foley (do NOT put narration inside `prompt`).\n"
            )
        else:
            narr_gender = (
                "female" if narrator == "female"
                else ("male" if narrator == "male" else "warm, clear authoritative documentary")
            )
            mode_header = f"DOCUMENTARY MODE ({eff_doc_mode.upper()})"
            narr_rule = (
                f"- STUDIO VOICEOVER NARRATION (`narration` FIELD — MANDATORY IN EVERY SCENE): Write crisp, engaging, "
                f"natural documentary narration in {narr_lang} ({'native script' if native_script else 'clear natural phrasing'}, "
                f"tone suited for a {narr_gender} narrator, ~8-15 words per 6-8s scene) inside each scene's `narration` field "
                "(rendered via studio Edge-TTS neural voiceover for 100% consistent voice across the entire film). "
                "Keep the scene's `prompt` focused 100% on jaw-dropping visuals, camera movement, and realistic synchronized "
                "environmental Foley (do NOT write voiceover/narrator dialogue inside `prompt` when using studio TTS!).\n"
            )
        doc_block = (
            f"\n{mode_header}:\n"
            f"- {doc_guidance}\n"
            f"{days_note}"
            "- ZERO HALLUCINATIONS / REAL-WORLD ENTITIES & FACTS ONLY (MANDATORY): Every monument, city, country, "
            "species, product, historical figure, date, statistic, GPS coordinate, and architectural detail MUST be "
            "100% real and factually accurate. NEVER fabricate facts, fake numbers, or non-existent landmarks.\n"
            f"{narr_rule}"
            "- MULTI-SHOT CHAPTER / STOP VISUAL VARIETY (MANDATORY — BBC / NATGEO / TRAVEL SHOW EDITING): "
            "Whenever discussing a landmark, neighborhood, or chapter (e.g. Eiffel Tower in Paris), DO NOT hold one static clip for the entire narration! "
            "Include a `\"shots\"` array of **2 to 3 distinct visual cuts** (each 5-6s) of that SAME location/subject so the camera cuts naturally every 5-6 seconds while your continuous `narration` flows smoothly across all shots "
            "(e.g., Shot 1: sweeping wide establishing aerial -> Shot 2: lively street-level / nearby local detail -> Shot 3: atmospheric close-up or golden-hour hero angle). "
            "Keep top-level `keyframe_prompt` and `prompt` equal to Shot 1.\n"
            "- LOCATION & SHOT VARIETY: Set `\"same_outfit_as_previous\": false` and `\"continue_from_previous_frame\": false` "
            "whenever moving to a new attraction, animal, monument, or topic so each scene renders a fresh crisp 1080p establishing shot! "
            "Leave `\"characters\": []` empty unless the film specifically follows a recurring human host.\n"
            + (
                "- GPS ROUTE METADATA (MANDATORY FOR POINT-TO-POINT TOUR MAPS): For EVERY scene, include accurate real-world "
                "`\"location\": {\"name\": \"Exact Landmark/City Name\", \"subtitle\": \"Punchy 3-6 word travel highlight\", \"day\": <integer Day 1..N>, \"transport\": \"Train / Metro / Bus / Ferry / Flight / Cab / Walk\", \"lat\": <accurate float latitude>, \"lon\": <accurate float longitude>}` "
                "ordered in a logical geographic point-to-point route, plus a concise 1-sentence `travel_recommendation` tip for the best overall experience!\n"
                if wants_gps_map
                else ""
            )
            + "\n"
        )

    rand_letters = ", ".join(random.sample("BCDGHJKLMNPQRSTVY", 3))
    base_rules_path = PROMPTS_ROOT / "common" / "base_rules.md"
    base_rules = base_rules_path.read_text(encoding="utf-8").format(
        rand_letters=rand_letters,
        type_focus=type_focus,
        lang_line=lang_line,
    ).strip()

    return (
        f"You are a {role_desc} {scene_intro} for the theme:\n"
        f'"{theme}"\n\n'
        f"{song_block}"
        f"{doc_block}"
        f"{format_line}"
        f"{dur_rule}"
        f"{base_rules}\n\n"
        + (
            "\n\nAUTHENTIC STATIC SMARTPHONE REEL MODE (MANDATORY — REAL-LIFE REEL FRAMING):\n"
            "- ZERO camera movement inside EVERY scene clip: NEVER write dolly, push-in, zoom, pan, tilt, track, crane, glide, or camera sweep in ANY `prompt` or `keyframe_prompt`.\n"
            "- Every scene's `prompt` MUST explicitly start with: 'Locked-off static smartphone camera on counter/tripod, zero camera movement.'\n"
            "- STATIC 2-ANGLE REEL EDIT (Option B): Use ONLY clean editorial cuts between scenes with two locked static angles: (1) eye-level medium two-shot showing both characters + the hero prop for setup/banter, and (2) locked slightly closer medium reaction shot on the punchline/deadpan face — keeping the EXACT same room wall, lighting, and 180-degree character positions (never popping back out awkwardly from a zoom).\n"
            "- SMARTPHONE OPTICS & REAL HOME LIGHTING: 26mm smartphone wide lens with deep focus (natural lived-in background clearly visible, NO shallow DSLR cinema bokeh, NO dramatic golden-hour rim light or teal/orange movie grading). Use everyday indoor tubelight + natural window daylight.\n"
            "- PHYSICAL BUSINESS CARRIES THE SCENE: Since the camera is static, characters MUST be mid-action from second 1 (gesturing with spatula/ladle, holding the dish, leaning on counter, eyebrow raise, deadpan stare, side-eye) with expressive facial acting and natural lip-sync.\n"
            if static_camera and video_type == "skit"
            else ""
        )
        + (
            (
                "\n\nUSER-PROVIDED CUSTOM SCRIPT / LYRICS (POLISH & MAKE PRODUCTION-READY MODE):\n"
                "The user provided the draft script/lyrics below. PRESERVE their exact story, characters, facts, punchlines, and language, "
                "while fixing grammar, tightening comedic/broadcast pacing, and refining line lengths for crisp natural voiceover/dialogue/singing delivery:\n"
                f"\"\"\"\n{custom_script.strip()[:6000]}\n\"\"\"\n"
                if polish_script
                else "\n\nUSER-PROVIDED CUSTOM SCRIPT / LYRICS (STRICT VERBATIM MODE — MANDATORY):\n"
                "The user provided the exact script/lyrics below. You MUST honor their exact dialogue, narration, or song lyrics WORD-FOR-WORD without rewriting, paraphrasing, or inventing replacement lines. "
                "Your job is ONLY to divide it naturally into scenes and craft matching visual blocking, camera framing, expressions, lighting, and keyframes around their exact words:\n"
                f"\"\"\"\n{custom_script.strip()[:6000]}\n\"\"\"\n"
            )
            if (custom_script or "").strip()
            else ""
        )
        + "\nReturn ONLY valid JSON with this exact schema (no markdown fences):\n"
        "{\n"
        '  "title": "Short title",\n'
        '  "thumbnail_hook": "Punchy 3-6 word SPOILER-FREE curiosity question in the exact story language that creates suspense WITHOUT revealing the twist, secret, or answer to burn onto thumbnail.png",\n'
        '  "youtube_packaging": {\n'
        f'    "title": "High-CTR YouTube {"Short" if video_format == "short" else "video"} title (<= 70 chars, catchy native+English mix with 1-2 emojis)",\n'
        '    "alt_titles": ["Alternative catchy title 1", "Alternative catchy title 2"],\n'
        '    "description": "Engaging 2-3 sentence YouTube description with a fun comment-trigger question and 5-7 relevant hashtags",\n'
        '    "tags": ["tag1", "tag2", "tag3", "tag4", "tag5", "tag6", "tag7", "tag8", "tag9", "tag10", "tag11", "tag12"],\n'
        f'    "hashtags": [{"\"#Shorts\", " if video_format == "short" else ""}"#Tag1", "#Tag2", "#Tag3", "#Tag4", "#Tag5"],\n'
        '    "pinned_comment": "Short engagement-boosting pinned comment in the story language"\n'
        '  },\n'
        '  "setting": "Main setting & lighting description",\n'
        '  "environments": [\n'
        '    {"id": "env_01", "name": "Short Location Name (e.g. Bedroom or Living Room)", "description": "Overall room architecture, wall color, flooring, and lighting (list EVERY distinct location used in the story, e.g. env_01, env_02)", "views": {"front": "What is ONLY on the 0-deg front wall (e.g. bed headboard & nightstands)", "reverse": "What is ONLY on the opposite 180-deg wall facing front (e.g. large wall-mounted TV & console table)", "left": "What is ONLY on the 90-deg left wall (e.g. window with curtains)", "right": "What is ONLY on the 270-deg right wall (e.g. wardrobe & doorway)"}}\n'
        '  ],\n'
        + (
            '  "travel_recommendation": "One practical insider tip (best transit pass, timing, or local experience advice) for an unforgettable trip",\n'
            if is_doc and (itinerary_days or doc_mode == "itinerary" or is_tour)
            else ""
        )
        + '  "characters": [\n'
        "    {\n"
        '      "name": "Character first name",\n'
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
        '      "environment_id": "env_01",\n'
        '      "camera_angle": "front (choose: front | reverse | left | right — pick the wall/direction the camera faces inside this environment)",\n'
        '      "outfits": "MANDATORY exact color, fabric, pattern, sleeve length, and accessories for EVERY character (empty string for pure landscape/wildlife documentaries)",\n'
        '      "keyframe_prompt": "Starting still frame for this scene (exact camera angle, pose, setting, lighting, NO text/watermarks)",\n'
        + (
            '      "end_keyframe_prompt": "Ending still frame for this scene at the EXACT SAME camera scale, room, lighting, and outfits (NO text/watermarks)",\n'
            if end_frames
            else ""
        )
        + (
            '      "location": {"name": "Exact Landmark or Stop Name", "subtitle": "Short 3-6 word hook", "lat": 17.3616, "lon": 78.4747},\n'
            if wants_gps_map
            else ""
        )
        + (
            '      "narration": "Crisp studio voiceover narration for this chapter/stop in the target language (14-26 words so it flows naturally across 2-3 visual cuts)",\n'
            '      "shots": [\n'
            '        {"shot_number": 1, "duration": 6, "keyframe_prompt": "Shot 1 wide establishing still of this landmark/subject (NO text/watermarks)", "foley_sfx": "Synced ambient Foley", "prompt": "Shot 1 LTX-2.5 cinematic motion prompt (no voiceover dialogue)"},\n'
            '        {"shot_number": 2, "duration": 6, "keyframe_prompt": "Shot 2 complementary nearby street-level or local-life angle of the SAME landmark/area (NO text/watermarks)", "foley_sfx": "Synced ambient Foley", "prompt": "Shot 2 LTX-2.5 cinematic motion prompt (no voiceover dialogue)"},\n'
            '        {"shot_number": 3, "duration": 5, "keyframe_prompt": "Shot 3 dramatic close-up or golden-hour detail angle of the SAME landmark/subject (NO text/watermarks)", "foley_sfx": "Synced ambient Foley", "prompt": "Shot 3 LTX-2.5 cinematic motion prompt (no voiceover dialogue)"}\n'
            '      ],\n'
            if is_doc
            else ""
        )
        + '      "foley_sfx": "Concrete, physically grounded environmental Foley & SFX synced to on-screen actions (leave empty string for pure music-video clips)",\n'
        + '      "prompt": "Complete self-contained LTX-2.5 video + audio prompt"\n'
        "    }\n"
        "  ]\n"
        "}"
    )
