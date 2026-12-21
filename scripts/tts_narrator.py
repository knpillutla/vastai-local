#!/usr/bin/env python3
"""Studio documentary narration via Microsoft Edge Neural TTS (`edge-tts`).

Features:
  - 100% free, zero API key, studio-consistent male & female neural voices across 15+ languages
    (Telugu, Hindi, Tamil, Kannada, Malayalam, British BBC English, US English, Japanese, Korean, etc.)
  - Exact audio duration probing via bundled imageio-ffmpeg so video clips never cut off narration
  - Clean 2-layer audio mixing (crisp Edge-TTS narration over softly ducked LTX-2.5 environmental Foley)
"""

from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
from pathlib import Path

# Curated broadcast-quality neural voices: language_key -> (female_voice, male_voice, most_natural_default_gender)
VOICE_MAP: dict[str, tuple[str, str, str]] = {
    "telugu": ("te-IN-ShrutiNeural", "te-IN-MohanNeural", "female"),
    "hindi": ("hi-IN-SwaraNeural", "hi-IN-MadhurNeural", "male"),
    "tamil": ("ta-IN-PallaviNeural", "ta-IN-ValluvarNeural", "female"),
    "kannada": ("kn-IN-SapnaNeural", "kn-IN-GaganNeural", "female"),
    "malayalam": ("ml-IN-SobhanaNeural", "ml-IN-MidhunNeural", "female"),
    "bengali": ("bn-IN-TanishaaNeural", "bn-IN-BashkarNeural", "female"),
    "marathi": ("mr-IN-AarohiNeural", "mr-IN-ManoharNeural", "female"),
    "gujarati": ("gu-IN-DhwaniNeural", "gu-IN-NiranjanNeural", "female"),
    "english": ("en-US-AvaMultilingualNeural", "en-US-AndrewMultilingualNeural", "male"),
    "english_uk": ("en-GB-SoniaNeural", "en-GB-RyanNeural", "male"),
    "japanese": ("ja-JP-NanamiNeural", "ja-JP-KeitaNeural", "female"),
    "korean": ("ko-KR-SunHiNeural", "ko-KR-InJoonNeural", "female"),
    "spanish": ("es-ES-ElviraNeural", "es-ES-AlvaroNeural", "male"),
    "french": ("fr-FR-DeniseNeural", "fr-FR-HenriNeural", "male"),
    "german": ("de-DE-KatjaNeural", "de-DE-ConradNeural", "male"),
    "italian": ("it-IT-ElsaNeural", "it-IT-DiegoNeural", "male"),
    "portuguese": ("pt-BR-FranciscaNeural", "pt-BR-AntonioNeural", "male"),
    "arabic": ("ar-SA-ZariyahNeural", "ar-SA-HamedNeural", "male"),
    "chinese": ("zh-CN-XiaoxiaoNeural", "zh-CN-YunxiNeural", "male"),
}


def _find_ffmpeg() -> str | None:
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


def probe_audio_duration(audio_path: Path) -> float:
    if not audio_path.exists() or audio_path.stat().st_size == 0:
        return 0.0
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return 0.0
    try:
        proc = subprocess.run([ffmpeg, "-i", str(audio_path)], capture_output=True, text=True, check=False)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
        if m:
            return round(int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)), 2)
    except Exception:
        pass
    return 0.0


def resolve_voice(language: str = "", narrator: str = "auto", custom_voice: str = "") -> str:
    """Resolve the Edge-TTS neural voice name from language + narrator gender (or explicit override)."""
    if custom_voice and custom_voice.strip():
        return custom_voice.strip()
    lang_key = (language or "english").lower().strip()
    pair = VOICE_MAP.get(lang_key)
    if pair is None:
        for k, v in VOICE_MAP.items():
            if k in lang_key:
                pair = v
                break
    if pair is None:
        pair = VOICE_MAP["english"]
    # entry = (female_voice, male_voice, most_natural_default_gender)
    fem_v, male_v, best_gender = pair
    eff_gender = best_gender if narrator == "auto" else narrator
    return fem_v if eff_gender == "female" else male_v


async def _synth_edge_tts(text: str, voice: str, dest_mp3: Path, rate: str = "+0%", pitch: str = "+0Hz") -> None:
    import edge_tts  # type: ignore

    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    await comm.save(str(dest_mp3))


def generate_narration_mp3(
    text: str,
    dest_mp3: Path,
    *,
    language: str = "",
    narrator: str = "auto",
    custom_voice: str = "",
    rate: str = "+0%",
) -> tuple[Path | None, float, str]:
    """Generate (or reuse if existing) a studio Edge-TTS narration MP3 with retries & multilingual fallback.

    Returns `(mp3_path, duration_sec, voice_used)`.
    """
    import time

    clean_text = re.sub(r"\.{2,}", ", ", (text or "").strip())
    clean_text = re.sub(r"[\u200b-\u200f\ufeff]", "", clean_text).strip()
    voice = resolve_voice(language=language, narrator=narrator, custom_voice=custom_voice)
    if not clean_text:
        return None, 0.0, voice
    dest_mp3.parent.mkdir(parents=True, exist_ok=True)
    if dest_mp3.exists() and dest_mp3.stat().st_size > 200:
        return dest_mp3, probe_audio_duration(dest_mp3), voice

    fallback_voice = "en-US-AvaMultilingualNeural" if narrator == "female" else "en-US-AndrewMultilingualNeural"
    alt_gender = "male" if narrator == "female" else "female"
    alt_voice = resolve_voice(language=language, narrator=alt_gender)
    candidate_voices = [voice, voice, alt_voice, fallback_voice]
    last_exc: Exception | None = None
    for attempt, v_try in enumerate(candidate_voices, start=1):
        try:
            if attempt > 1:
                time.sleep(1.5 * attempt)
            asyncio.run(_synth_edge_tts(clean_text, v_try, dest_mp3, rate=rate))
            if dest_mp3.exists() and dest_mp3.stat().st_size > 200:
                return dest_mp3, probe_audio_duration(dest_mp3), v_try
        except Exception as exc:
            last_exc = exc
            if dest_mp3.exists():
                dest_mp3.unlink(missing_ok=True)
    if last_exc:
        raise last_exc
    return None, 0.0, voice


def extract_and_strip_narration(scene_dict: dict) -> tuple[str, str]:
    """Return `(narration_text, visual_foley_prompt)` for a documentary scene.

    Uses `scene_dict['narration']` when present; otherwise extracts quoted narrator speech from
    `scene_dict['prompt']` and strips the off-screen voiceover clause so LTX-2.5 renders pure
    visuals + environmental Foley with zero duplicate mumbling!
    """
    raw_prompt = str(scene_dict.get("prompt") or "").strip()
    narration = str(scene_dict.get("narration") or "").strip()

    if not narration:
        quoted = [m[1].strip() for m in re.findall(r"(?:^|[\s:(])(['\"])([^'\"]{6,})\1", raw_prompt)]
        if quoted:
            narration = " ".join(quoted).strip()

    # Strip voiceover/narrator sentence(s) from the LTX-2.5 prompt so LTX focuses 100% on visuals + Foley
    cleaned = raw_prompt
    cleaned = re.sub(
        r"[^.?!\n]*\b(?:narrator|voiceover|voice-over)\b[^.?!\n]*(?:['\"][^'\"]+['\"][^.?!\n]*)?[.?!]?",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    if narration:
        cleaned = cleaned.replace(f"'{narration}'", "").replace(f'"{narration}"', "")
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    if "ambient" not in cleaned.lower() and "foley" not in cleaned.lower():
        cleaned = cleaned.rstrip(".") + ". Pure environmental foley and natural ambient soundscape, no spoken speech."
    return narration, cleaned


def mix_narration_onto_video(
    video_path: Path,
    narration_mp3: Path,
    *,
    output_path: Path | None = None,
    foley_volume: float = 0.45,
    narration_volume: float = 1.0,
    lead_delay_ms: int = 250,
) -> bool:
    """Layer studio Edge-TTS narration cleanly over a scene MP4's LTX-2.5 Foley audio.

    Writes to `output_path` if provided, otherwise replaces `video_path` in-place.
    """
    if not video_path.exists() or not narration_mp3.exists() or narration_mp3.stat().st_size == 0:
        return False
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return False
    in_place = output_path is None
    tmp_out = video_path.with_suffix(".narrated.mp4") if in_place else output_path
    assert tmp_out is not None
    fc = (
        f"[0:a]volume={foley_volume:.3f}[foley];"
        f"[1:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,"
        f"adelay={lead_delay_ms}|{lead_delay_ms},volume={narration_volume:.3f}[vo];"
        f"[foley][vo]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
    )
    try:
        subprocess.run(
            [
                ffmpeg, "-y", "-loglevel", "error",
                "-i", str(video_path),
                "-i", str(narration_mp3),
                "-filter_complex", fc,
                "-map", "0:v:0", "-map", "[aout]",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                str(tmp_out),
            ],
            check=True,
            capture_output=True,
        )
        if tmp_out.exists() and tmp_out.stat().st_size > 0:
            if in_place:
                tmp_out.replace(video_path)
            return True
    except Exception:
        return False
    return False


def translate_doc_localization_gemini(
    gemini_key: str,
    *,
    narrations: list[str],
    thumbnail_hook: str,
    youtube_packaging: dict,
    target_language: str,
    native_script: bool = True,
    stop_names: list[str] | None = None,
) -> dict:
    """Translate documentary scene narrations, attraction names, thumbnail hook, and YouTube packaging."""
    import json
    import urllib.request

    script_note = (
        f"in authentic native {target_language} script (natural spoken documentary tone, concise matching length)"
        if native_script
        else f"in natural spoken {target_language}"
    )
    payload_in: dict = {
        "narrations": narrations,
        "thumbnail_hook": thumbnail_hook,
        "youtube_packaging": youtube_packaging,
    }
    if stop_names:
        payload_in["stop_names"] = stop_names
    prompt = (
        f"Translate and culturally adapt this documentary package into **{target_language}** ({script_note}).\n"
        f"Keep `narrations` the EXACT same array length ({len(narrations)} items) and roughly the same spoken duration "
        "so each line fits its video clip cleanly. Keep `thumbnail_hook` punchy (3-6 words, spoiler-free curiosity question). "
        + (f"Also translate `stop_names` ({len(stop_names)} items) into crisp {target_language} landmark display names (e.g. 'చార్మినార్ (Charminar)' for Telugu).\n" if stop_names else "\n")
        + f"Input JSON:\n{json.dumps(payload_in, ensure_ascii=False)}\n\n"
        "Return ONLY valid JSON with the exact same keys as input."
    )
    for model_name in ("gemini-flash-latest", "gemini-2.5-flash", "gemini-2.0-flash"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={gemini_key}"
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
        }
        req = urllib.request.Request(
            url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            raw = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            if raw.startswith("```"):
                raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
                raw = re.sub(r"\s*```$", "", raw).strip()
            parsed = json.loads(raw)
            if isinstance(parsed.get("narrations"), list) and len(parsed["narrations"]) == len(narrations):
                return parsed
        except Exception:
            continue
    return payload_in


# Extra distinct neural voices per gender for multi-character dialogues
EXTRA_VOICES: dict[str, dict[str, list[str]]] = {
    "english": {
        "female": ["en-US-AvaMultilingualNeural", "en-US-EmmaMultilingualNeural", "en-GB-SoniaNeural", "en-IN-NeerjaNeural"],
        "male": ["en-US-AndrewMultilingualNeural", "en-US-BrianMultilingualNeural", "en-GB-RyanNeural", "en-IN-PrabhatNeural"],
    },
    "telugu": {
        "female": ["te-IN-ShrutiNeural"],
        "male": ["te-IN-MohanNeural"],
    },
    "hindi": {
        "female": ["hi-IN-SwaraNeural"],
        "male": ["hi-IN-MadhurNeural"],
    },
    "tamil": {
        "female": ["ta-IN-PallaviNeural"],
        "male": ["ta-IN-ValluvarNeural"],
    },
}


def _infer_char_gender(ch: dict) -> str:
    blob = f"{ch.get('name', '')} {ch.get('role', '')} {ch.get('description', '')} {ch.get('appearance', '')}".lower()
    fem_hits = len(re.findall(r"\b(woman|female|wife|girl|lady|mother|mom|aunt|auntie|sister|daughter|girlfriend|bride|she|her|saree|sari|kurti|salwar)\b", blob))
    male_hits = len(re.findall(r"\b(man|male|husband|boy|gentleman|father|dad|uncle|brother|son|boyfriend|groom|he|him|his|beard|mustache|kurta|dhoti)\b", blob))
    if fem_hits > male_hits:
        return "female"
    if male_hits > fem_hits:
        return "male"
    return "male"


def assign_character_voices(
    characters: list[dict],
    language: str = "English",
    existing_map: dict[str, dict[str, str]] | None = None,
) -> dict[str, dict[str, str]]:
    """Assign a permanent, distinct Edge-TTS voice + pitch to every character so the same character
    ALWAYS has the exact same voice across every scene and every web-series episode."""
    lang_key = (language or "english").lower().strip()
    extras = EXTRA_VOICES.get(lang_key) or {}
    voice_map: dict[str, dict[str, str]] = {}
    if isinstance(existing_map, dict):
        for k, v in existing_map.items():
            if isinstance(v, dict) and v.get("voice"):
                voice_map[k] = dict(v)

    pitch_cycle = ["+0Hz", "+8Hz", "-8Hz", "+14Hz", "-14Hz"]
    gender_counts = {"female": 0, "male": 0}
    for v in voice_map.values():
        g = v.get("gender", "male")
        if g in gender_counts:
            gender_counts[g] += 1

    for ch in characters or []:
        name = str(ch.get("name") or "").strip()
        if not name or name in voice_map:
            continue
        g = _infer_char_gender(ch)
        idx = gender_counts[g]
        gender_counts[g] += 1
        pool = extras.get(g) or [resolve_voice(language=language, narrator=g)]
        chosen_voice = pool[idx % len(pool)]
        chosen_pitch = "+0Hz" if idx < len(pool) else pitch_cycle[(idx // len(pool)) % len(pitch_cycle)]
        voice_map[name] = {"voice": chosen_voice, "pitch": chosen_pitch, "gender": g}
    return voice_map


def extract_dialogue_turns(scene_dict: dict, characters: list[dict]) -> list[tuple[str, str]]:
    """Extract ordered `[(speaker_name, spoken_line), ...]` turns from a scene."""
    turns: list[tuple[str, str]] = []
    # 1) Structured dialogue list if provided by storyboard
    raw_dlg = scene_dict.get("dialogue")
    if isinstance(raw_dlg, list) and raw_dlg:
        for item in raw_dlg:
            if isinstance(item, dict):
                sp = str(item.get("speaker") or item.get("character") or "").strip()
                ln = str(item.get("line") or item.get("text") or "").strip()
                if ln:
                    turns.append((sp, ln))
        if turns:
            return turns

    # 2) Parse quoted lines from prompt and match nearest character name before each quote
    prompt = str(scene_dict.get("prompt") or "")
    char_names = [str(c.get("name") or "").strip() for c in (characters or []) if str(c.get("name") or "").strip()]
    last_speaker = char_names[0] if char_names else "Speaker"
    for m in re.finditer(r"(?:^|[\s:(,])(['\"])([^'\"]{3,})\1", prompt):
        line_txt = m.group(2).strip()
        # Look back up to 90 chars before the quote for a character name
        prefix = prompt[max(0, m.start() - 90):m.start()]
        matched_sp = ""
        best_pos = -1
        for cname in char_names:
            first_tok = cname.split()[0]
            pos = max(prefix.lower().rfind(cname.lower()), prefix.lower().rfind(first_tok.lower()))
            if pos > best_pos:
                best_pos = pos
                matched_sp = cname
        speaker = matched_sp or last_speaker
        last_speaker = speaker
        turns.append((speaker, line_txt))
    return turns


def synthesize_scene_dialogue_mp3(
    turns: list[tuple[str, str]],
    voice_map: dict[str, dict[str, str]],
    dest_mp3: Path,
    *,
    language: str = "English",
    rate: str = "+0%",
) -> tuple[Path | None, float]:
    """Synthesize a multi-speaker scene dialogue track using each character's locked voice.

    Idempotent: reuses existing `dest_mp3` if already generated.
    Returns `(dest_mp3, duration_sec)`.
    """
    import tempfile
    import time

    if not turns:
        return None, 0.0
    dest_mp3.parent.mkdir(parents=True, exist_ok=True)
    if dest_mp3.exists() and dest_mp3.stat().st_size > 200:
        return dest_mp3, probe_audio_duration(dest_mp3)

    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return None, 0.0

    with tempfile.TemporaryDirectory(prefix="lumina_dlg_") as td:
        tmp = Path(td)
        seg_files: list[Path] = []
        gap_mp3 = tmp / "gap.mp3"
        subprocess.run(
            [ffmpeg, "-y", "-nostdin", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", "0.22", "-c:a", "libmp3lame", "-b:a", "128k", str(gap_mp3)],
            capture_output=True,
            check=False,
        )

        for idx, (speaker, line_txt) in enumerate(turns):
            clean_txt = re.sub(r"\.{2,}", ", ", (line_txt or "").strip())
            clean_txt = re.sub(r"[\u200b-\u200f\ufeff]", "", clean_txt).strip()
            if not clean_txt:
                continue
            v_cfg = voice_map.get(speaker)
            if not v_cfg:
                # Match by first name
                for k, v in voice_map.items():
                    if speaker and (k.lower() == speaker.lower() or k.split()[0].lower() == speaker.split()[0].lower()):
                        v_cfg = v
                        break
            voice = (v_cfg or {}).get("voice") or resolve_voice(language=language, narrator="auto")
            pitch = (v_cfg or {}).get("pitch") or "+0Hz"
            seg = tmp / f"turn_{idx:02d}.mp3"
            for attempt in range(1, 4):
                try:
                    if attempt > 1:
                        time.sleep(1.5 * attempt)
                    asyncio.run(_synth_edge_tts(clean_txt, voice, seg, rate=rate, pitch=pitch))
                    if seg.exists() and seg.stat().st_size > 200:
                        break
                except Exception:
                    if seg.exists():
                        seg.unlink(missing_ok=True)
            if seg.exists() and seg.stat().st_size > 200:
                if seg_files and gap_mp3.exists():
                    seg_files.append(gap_mp3)
                seg_files.append(seg)

        if not seg_files:
            return None, 0.0
        if len(seg_files) == 1:
            shutil.copy2(seg_files[0], dest_mp3)
        else:
            list_txt = tmp / "concat.txt"
            list_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_files) + "\n", encoding="utf-8")
            subprocess.run(
                [ffmpeg, "-y", "-nostdin", "-f", "concat", "-safe", "0", "-i", str(list_txt), "-c:a", "libmp3lame", "-ar", "48000", "-ac", "1", "-b:a", "192k", str(dest_mp3)],
                capture_output=True,
                check=False,
            )
    if dest_mp3.exists() and dest_mp3.stat().st_size > 200:
        return dest_mp3, probe_audio_duration(dest_mp3)
    return None, 0.0
