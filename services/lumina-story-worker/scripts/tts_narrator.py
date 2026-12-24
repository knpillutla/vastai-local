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


GEMINI_FEMALE_VOICES = ["Aoede", "Kore", "Leda", "Zephyr"]
GEMINI_MALE_VOICES = ["Charon", "Puck", "Fenrir", "Orus"]


def _resolve_gemini_api_key() -> str:
    import os
    import tomllib

    k = os.environ.get("GEMINI_API_KEY", "").strip()
    if k:
        return k
    for cand in (Path(__file__).resolve().parent.parent / "config.toml", Path("/app/config.toml")):
        if cand.exists():
            try:
                cfg = tomllib.loads(cand.read_text(encoding="utf-8"))
                k = str((cfg.get("llm") or {}).get("gemini_api_key") or "").strip()
                if k:
                    return k
            except Exception:
                pass
    return ""


def _resolve_gemini_voice(language: str = "", narrator: str = "auto", custom_voice: str = "") -> str:
    if custom_voice and custom_voice.strip() in (GEMINI_FEMALE_VOICES + GEMINI_MALE_VOICES):
        return custom_voice.strip()
    lang_key = (language or "english").lower().strip()
    pair = VOICE_MAP.get(lang_key) or VOICE_MAP["english"]
    eff_gender = pair[2] if narrator == "auto" else narrator
    return GEMINI_FEMALE_VOICES[0] if eff_gender == "female" else GEMINI_MALE_VOICES[0]


def _synth_gemini_tts(
    text: str,
    voice_name: str,
    dest_mp3: Path,
    *,
    language: str = "English",
    style_hint: str = "documentary",
) -> bool:
    """Generate natural, expressive human-like spoken audio via Gemini 2.5 Flash Native TTS and encode to MP3."""
    import base64
    import json
    import urllib.request

    api_key = _resolve_gemini_api_key()
    ffmpeg = _find_ffmpeg()
    if not api_key or not ffmpeg:
        return False

    lang_lbl = (language or "English").strip() or "English"
    if style_hint == "dialogue":
        direction = (
            f"Speak naturally in casual, warm, expressive everyday spoken {lang_lbl} like a real human actor "
            "(authentic conversational rhythm, natural intonation, never robotic or formal):"
        )
    else:
        direction = (
            f"Speak in warm, engaging, natural everyday spoken {lang_lbl} like an acclaimed storyteller and narrator "
            "(smooth human pacing, clear natural pronunciation, never robotic):"
        )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-tts:generateContent?key={api_key}"
    body = {
        "contents": [{"parts": [{"text": f"{direction}\n{text}"}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": voice_name}
                }
            },
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
    pcm_bytes = b""
    sample_rate = 24000
    for part in parts:
        inline = part.get("inlineData") or part.get("inline_data") or {}
        if inline.get("data"):
            pcm_bytes = base64.b64decode(inline["data"])
            m_sr = re.search(r"rate=(\d+)", str(inline.get("mimeType") or ""))
            if m_sr:
                sample_rate = int(m_sr.group(1))
            break
    if not pcm_bytes or len(pcm_bytes) < 400:
        return False

    dest_mp3.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            ffmpeg, "-y", "-nostdin", "-loglevel", "error",
            "-f", "s16le", "-ar", str(sample_rate), "-ac", "1", "-i", "pipe:0",
            "-c:a", "libmp3lame", "-ar", "48000", "-ac", "1", "-b:a", "192k",
            str(dest_mp3),
        ],
        input=pcm_bytes,
        capture_output=True,
        check=False,
    )
    return proc.returncode == 0 and dest_mp3.exists() and dest_mp3.stat().st_size > 200


def _load_tts_config() -> dict[str, str]:
    import os
    import tomllib

    out: dict[str, str] = {
        "azure_key": os.environ.get("AZURE_SPEECH_KEY", "").strip(),
        "azure_region": os.environ.get("AZURE_SPEECH_REGION", "").strip() or "eastus",
        "elevenlabs_api_key": os.environ.get("ELEVENLABS_API_KEY", "").strip(),
        "elevenlabs_voice_female": os.environ.get("ELEVENLABS_VOICE_FEMALE", "").strip() or "EXAVITQu4vr4xnSDxMaL",
        "elevenlabs_voice_male": os.environ.get("ELEVENLABS_VOICE_MALE", "").strip() or "pNInz6obpgDQGcFmaJgB",
    }
    for cand in (Path(__file__).resolve().parent.parent / "config.toml", Path("/app/config.toml")):
        if cand.exists():
            try:
                cfg = tomllib.loads(cand.read_text(encoding="utf-8"))
                tcfg = cfg.get("tts") or {}
                for k in list(out.keys()):
                    val = str(tcfg.get(k) or "").strip()
                    if val:
                        out[k] = val
                break
            except Exception:
                pass
    return out


def _synth_azure_tts(
    text: str,
    voice: str,
    dest_mp3: Path,
    *,
    style_hint: str = "documentary",
) -> bool:
    """Synthesize expressive SSML speech via official Azure AI Speech REST API."""
    import urllib.request
    from xml.sax.saxutils import escape as xml_escape

    tcfg = _load_tts_config()
    key = tcfg.get("azure_key", "")
    region = tcfg.get("azure_region", "eastus")
    if not key:
        return False
    lang_code = "-".join(voice.split("-")[:2]) if "-" in voice else "en-US"
    style = "chat" if style_hint == "dialogue" else "narration-professional"
    ssml = (
        f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' "
        f"xmlns:mstts='https://www.w3.org/2001/mstts' xml:lang='{lang_code}'>"
        f"<voice name='{voice}'><mstts:express-as style='{style}'>"
        f"{xml_escape(text)}</mstts:express-as></voice></speak>"
    )
    url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
    req = urllib.request.Request(
        url,
        data=ssml.encode("utf-8"),
        headers={
            "Ocp-Apim-Subscription-Key": key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "audio-24khz-96kbitrate-mono-mp3",
            "User-Agent": "LuminaStudio/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=35) as resp:
        audio_bytes = resp.read()
    if audio_bytes and len(audio_bytes) > 200:
        dest_mp3.parent.mkdir(parents=True, exist_ok=True)
        dest_mp3.write_bytes(audio_bytes)
        return True
    return False


def _synth_elevenlabs_tts(text: str, dest_mp3: Path, *, gender: str = "female") -> bool:
    """Synthesize expressive multilingual speech via ElevenLabs REST API (`eleven_multilingual_v2`)."""
    import json
    import urllib.request

    tcfg = _load_tts_config()
    key = tcfg.get("elevenlabs_api_key", "")
    if not key:
        return False
    voice_id = tcfg["elevenlabs_voice_female"] if gender == "female" else tcfg["elevenlabs_voice_male"]
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
    body = {
        "text": text,
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {"stability": 0.45, "similarity_boost": 0.78, "style": 0.35, "use_speaker_boost": True},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "xi-api-key": key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        audio_bytes = resp.read()
    if audio_bytes and len(audio_bytes) > 200:
        dest_mp3.parent.mkdir(parents=True, exist_ok=True)
        dest_mp3.write_bytes(audio_bytes)
        return True
    return False


def generate_narration_mp3(
    text: str,
    dest_mp3: Path,
    *,
    language: str = "",
    narrator: str = "auto",
    custom_voice: str = "",
    rate: str = "+0%",
    engine: str = "gemini",
) -> tuple[Path | None, float, str]:
    """Generate (or reuse if existing) a natural studio narration MP3.

    Uses Gemini 2.5 Flash Native Expressive TTS by default (`engine='gemini'`) for natural human spoken
    delivery across Telugu, Hindi, Tamil, English, etc., with automatic fallback to Edge-TTS (`engine='edge'`).
    Returns `(mp3_path, duration_sec, voice_used)`.
    """
    import time

    clean_text = re.sub(r"\.{2,}", ", ", (text or "").strip())
    clean_text = re.sub(r"[\u200b-\u200f\ufeff]", "", clean_text).strip()
    edge_voice = resolve_voice(language=language, narrator=narrator, custom_voice=custom_voice)
    g_voice = _resolve_gemini_voice(language=language, narrator=narrator, custom_voice=custom_voice)
    if not clean_text:
        return None, 0.0, (f"gemini:{g_voice}" if engine == "gemini" else edge_voice)
    dest_mp3.parent.mkdir(parents=True, exist_ok=True)
    if dest_mp3.exists() and dest_mp3.stat().st_size > 200:
        return dest_mp3, probe_audio_duration(dest_mp3), (f"gemini:{g_voice}" if engine == "gemini" else edge_voice)

    # 1) Requested engine: Azure Speech SSML / ElevenLabs / Gemini 2.5 Native Expressive TTS
    eff_gender = (VOICE_MAP.get((language or "english").lower().strip()) or VOICE_MAP["english"])[2] if narrator == "auto" else narrator
    if engine == "azure":
        try:
            if _synth_azure_tts(clean_text, edge_voice, dest_mp3, style_hint="documentary"):
                return dest_mp3, probe_audio_duration(dest_mp3), f"azure:{edge_voice}"
        except Exception:
            if dest_mp3.exists():
                dest_mp3.unlink(missing_ok=True)
    elif engine == "elevenlabs":
        try:
            if _synth_elevenlabs_tts(clean_text, dest_mp3, gender=eff_gender):
                return dest_mp3, probe_audio_duration(dest_mp3), f"elevenlabs:{eff_gender}"
        except Exception:
            if dest_mp3.exists():
                dest_mp3.unlink(missing_ok=True)
    elif engine in ("gemini", "auto", ""):
        for attempt in range(1, 3):
            try:
                if attempt > 1:
                    time.sleep(2.0)
                if _synth_gemini_tts(clean_text, g_voice, dest_mp3, language=language, style_hint="documentary"):
                    return dest_mp3, probe_audio_duration(dest_mp3), f"gemini:{g_voice}"
            except Exception:
                if dest_mp3.exists():
                    dest_mp3.unlink(missing_ok=True)

    # 2) Fallback (or explicit engine='edge'): Microsoft Edge Neural TTS
    fallback_voice = "en-US-AvaMultilingualNeural" if narrator == "female" else "en-US-AndrewMultilingualNeural"
    alt_gender = "male" if narrator == "female" else "female"
    alt_voice = resolve_voice(language=language, narrator=alt_gender)
    candidate_voices = [edge_voice, edge_voice, alt_voice, fallback_voice]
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
    return None, 0.0, edge_voice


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


def _generate_broll_ken_burns_mp4(
    broll_prompt: str,
    gemini_key: str,
    dest_png: Path,
    dest_mp4: Path,
    *,
    width: int,
    height: int,
    duration_sec: float,
    fps: float = 24.0,
    ffmpeg: str = "ffmpeg",
) -> bool:
    """Option 2 ($0 GPU): Generate a complementary-angle still via Gemini (cached at `dest_png`)
    and animate a silky 24fps Ken Burns slow zoom-in MP4 for seamless dub B-roll extension."""
    import base64 as _b64

    if not dest_png.exists() or dest_png.stat().st_size == 0:
        aspect_str = "9:16" if height > width else "16:9"
        full_prompt = (
            f"Single {aspect_str} cinematic documentary/travel photograph showing a complementary secondary "
            f"angle, nearby street detail, or atmospheric close-up for this scene (NO text, NO watermarks): {broll_prompt}"
        )
        saved = False
        for model_name in ("gemini-2.5-flash-image", "gemini-2.0-flash-exp-image-generation"):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={gemini_key}"
            body = {
                "contents": [{"parts": [{"text": full_prompt}]}],
                "generationConfig": {"responseModalities": ["IMAGE"]},
            }
            try:
                req = urllib.request.Request(
                    url,
                    data=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                for cand in data.get("candidates") or []:
                    for part in (cand.get("content") or {}).get("parts") or []:
                        inline = part.get("inlineData") or part.get("inline_data")
                        if inline and inline.get("data"):
                            dest_png.write_bytes(_b64.b64decode(inline["data"]))
                            saved = dest_png.exists() and dest_png.stat().st_size > 1000
                            break
                    if saved:
                        break
                if saved:
                    break
            except Exception:
                continue
        if not saved:
            return False

    dur = max(1.5, min(8.0, float(duration_sec)))
    frames = max(24, int(round(dur * fps)))
    # Silky Ken Burns slow zoom-in (1.00 -> 1.08) at exact target resolution & fps
    vf = (
        f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,"
        f"crop={width * 2}:{height * 2},"
        f"zoompan=z='min(zoom+0.0008,1.08)':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps:.2f},"
        f"format=yuv420p"
    )
    try:
        subprocess.run(
            [
                ffmpeg, "-y", "-nostdin", "-loglevel", "error",
                "-i", str(dest_png),
                "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
                "-vf", vf,
                "-map", "0:v:0", "-map", "1:a:0",
                "-t", f"{dur:.3f}",
                "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
                str(dest_mp4),
            ],
            check=True,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=90,
        )
        return dest_mp4.exists() and dest_mp4.stat().st_size > 0
    except Exception:
        return False


def mix_narration_onto_video(
    video_path: Path,
    narration_mp3: Path,
    *,
    output_path: Path | None = None,
    foley_volume: float = 0.45,
    narration_volume: float = 1.0,
    lead_delay_ms: int = 250,
    broll_prompt: str = "",
    gemini_key: str = "",
    broll_cache_png: Path | None = None,
) -> bool:
    """Layer studio TTS narration cleanly over a scene MP4's LTX-2.5 Foley audio.

    AUDIO-DRIVEN PACING:
      - If narration is >2.0s longer than video AND `broll_prompt` + `gemini_key` are provided
        (Option 2), automatically appends a $0-GPU 1080p Ken Burns B-roll cut of the same landmark
        so the narration plays naturally across an extra visual angle instead of slow-mo!
      - If narration is slightly longer (0.08s..2.0s), smoothly slows the video (<=1.30x) +
        subtle tail hold so 100% of the narration finishes cleanly with ZERO mid-sentence cutoffs.
    """
    if not video_path.exists() or not narration_mp3.exists() or narration_mp3.stat().st_size == 0:
        return False
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return False
    in_place = output_path is None
    tmp_out = video_path.with_suffix(".narrated.mp4") if in_place else output_path
    assert tmp_out is not None

    def _probe_info(p: Path) -> tuple[float, int, int, float]:
        try:
            r = subprocess.run([ffmpeg, "-i", str(p)], capture_output=True, text=True, check=False)
            log = r.stderr or ""
            m_d = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", log)
            dur = (int(m_d.group(1)) * 3600 + int(m_d.group(2)) * 60 + float(m_d.group(3))) if m_d else 0.0
            m_wh = re.search(r"Video:.*?,\s*(\d{3,4})x(\d{3,4})", log)
            w, h = (int(m_wh.group(1)), int(m_wh.group(2))) if m_wh else (1920, 1088)
            m_fps = re.search(r"(\d+(?:\.\d+)?)\s*fps", log)
            fps = float(m_fps.group(1)) if m_fps else 24.0
            return dur, w, h, fps
        except Exception:
            return 0.0, 1920, 1088, 24.0

    vid_dur, vid_w, vid_h, vid_fps = _probe_info(video_path)
    narr_dur, _, _, _ = _probe_info(narration_mp3)
    target_dur = (narr_dur + (lead_delay_ms / 1000.0) + 0.35) if narr_dur > 0 else 0.0

    # Option 2: If dub narration is >2.0s longer than video, append a $0-GPU Ken Burns B-roll cut!
    src_video = video_path
    tmp_broll_mp4: Path | None = None
    tmp_concat_mp4: Path | None = None
    if vid_dur > 0.5 and (target_dur - vid_dur) > 2.0 and broll_prompt and gemini_key:
        extra_needed = target_dur - vid_dur
        cache_png = broll_cache_png or (video_path.parent / f"{video_path.stem}_broll.png")
        tmp_broll_mp4 = video_path.parent / f"_{video_path.stem}_broll_kb.mp4"
        tmp_concat_mp4 = video_path.parent / f"_{video_path.stem}_with_broll.mp4"
        if _generate_broll_ken_burns_mp4(
            broll_prompt, gemini_key, cache_png, tmp_broll_mp4,
            width=vid_w, height=vid_h, duration_sec=extra_needed, fps=vid_fps, ffmpeg=ffmpeg,
        ):
            try:
                fc_cat = (
                    f"[0:v]scale={vid_w}:{vid_h}:force_original_aspect_ratio=decrease,"
                    f"pad={vid_w}:{vid_h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={vid_fps:.2f},format=yuv420p,setpts=PTS-STARTPTS[v0];"
                    f"[1:v]scale={vid_w}:{vid_h}:force_original_aspect_ratio=decrease,"
                    f"pad={vid_w}:{vid_h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={vid_fps:.2f},format=yuv420p,setpts=PTS-STARTPTS[v1];"
                    f"[0:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,asetpts=PTS-STARTPTS[a0];"
                    f"[1:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,asetpts=PTS-STARTPTS[a1];"
                    f"[v0][a0][v1][a1]concat=n=2:v=1:a=1[vout][aout]"
                )
                subprocess.run(
                    [
                        ffmpeg, "-y", "-nostdin", "-loglevel", "error",
                        "-i", str(video_path), "-i", str(tmp_broll_mp4),
                        "-filter_complex", fc_cat,
                        "-map", "[vout]", "-map", "[aout]",
                        "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                        str(tmp_concat_mp4),
                    ],
                    check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
                )
                if tmp_concat_mp4.exists() and tmp_concat_mp4.stat().st_size > 0:
                    src_video = tmp_concat_mp4
                    vid_dur, _, _, _ = _probe_info(src_video)
                    print(f"  -> Extended {video_path.name} with +{extra_needed:.1f}s Ken Burns B-roll cut ($0 GPU) for full dub!", flush=True)
            except Exception:
                pass

    need_extend = vid_dur > 0.5 and target_dur > (vid_dur + 0.08)

    try:
        if need_extend:
            pts_scale = min(1.30, target_dur / vid_dur)
            stretched_dur = vid_dur * pts_scale
            extra_pad = max(0.0, target_dur - stretched_dur)
            v_chain = f"[0:v]setpts={pts_scale:.4f}*PTS"
            if extra_pad > 0.02:
                v_chain += f",tpad=stop_mode=clone:stop_duration={extra_pad:.3f}"
            v_chain += "[vout];"
            fc = (
                v_chain
                + f"[0:a]volume={foley_volume:.3f},apad=whole_dur={target_dur:.3f},atrim=0:{target_dur:.3f}[foley];"
                + f"[1:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,"
                + f"adelay={lead_delay_ms}|{lead_delay_ms},volume={narration_volume:.3f}[vo];"
                + f"[foley][vo]amix=inputs=2:duration=longest:dropout_transition=2:normalize=0[aout]"
            )
            cmd = [
                ffmpeg, "-y", "-nostdin", "-loglevel", "error",
                "-i", str(src_video),
                "-i", str(narration_mp3),
                "-filter_complex", fc,
                "-map", "[vout]", "-map", "[aout]",
                "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                str(tmp_out),
            ]
        else:
            fc = (
                f"[0:a]volume={foley_volume:.3f}[foley];"
                f"[1:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,"
                f"adelay={lead_delay_ms}|{lead_delay_ms},volume={narration_volume:.3f}[vo];"
                f"[foley][vo]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
            )
            cmd = [
                ffmpeg, "-y", "-nostdin", "-loglevel", "error",
                "-i", str(src_video),
                "-i", str(narration_mp3),
                "-filter_complex", fc,
                "-map", "0:v:0", "-map", "[aout]",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                str(tmp_out),
            ]
        subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL, capture_output=True)
        if tmp_out.exists() and tmp_out.stat().st_size > 0:
            if in_place:
                tmp_out.replace(video_path)
            return True
    except Exception:
        return False
    finally:
        if tmp_broll_mp4:
            tmp_broll_mp4.unlink(missing_ok=True)
        if tmp_concat_mp4:
            tmp_concat_mp4.unlink(missing_ok=True)
    return False


def apply_bbc_chapter_card(
    video_path: Path,
    chapter_number: int,
    chapter_title: str,
    subtitle: str = "",
) -> bool:
    """Burn a refined 3.6-second BBC / National Geographic broadcast chapter lower-third on a chapter opening shot.

    Design: smoked obsidian translucent matte (58% opacity), razor-thin 3px warm champagne-gold vertical rule,
    uppercase letter-spaced eyebrow (CHAPTER XX · LOCATION), crisp broadcast white title with subtle drop shadow,
    auto-fitted width, smooth 0.5s fade-in and 0.6s fade-out. Strictly editorial chapter ID (NOT subtitles).
    """
    if not video_path.exists() or not chapter_title.strip():
        return False
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return False
    bold_candidates = [
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ]
    reg_candidates = [
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Medium.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ]
    font_bold = next((f for f in bold_candidates if Path(f).exists()), "")
    font_reg = next((f for f in reg_candidates if Path(f).exists()), "") or font_bold
    fb_arg = f":fontfile={font_bold}" if font_bold else ""
    fr_arg = f":fontfile={font_reg}" if font_reg else ""

    def _clean(s: str) -> str:
        s = re.sub(r"[\r\n\t]+", " ", str(s or "")).strip()
        return re.sub(r"^chapter\s+\d+\s*[:\-–—\.]\s*", "", s, flags=re.IGNORECASE).strip()

    def _esc(s: str) -> str:
        for ch, rep in (("\\", "\\\\"), (":", "\\:"), ("'", "\\'"), ("%", "\\%")):
            s = s.replace(ch, rep)
        return s

    title_raw = _clean(chapter_title)[:54]
    sub_raw = _clean(subtitle).upper()[:32]
    eyebrow_raw = f"CHAPTER {int(chapter_number):02d}" + (f"   |   {sub_raw}" if sub_raw else "")
    eyebrow = _esc(eyebrow_raw)
    title_clean = _esc(title_raw)

    # Dynamic compact card width (26%..54% of frame width) based on longest line
    max_chars = max(len(title_raw), int(len(eyebrow_raw) * 0.70))
    box_w_ratio = min(0.54, max(0.26, 0.08 + max_chars * 0.0115))

    # Smooth broadcast fade: in 0.40s..0.90s, hold 0.90s..3.40s, out 3.40s..4.00s
    alpha_expr = (
        "if(lt(t,0.40),0,"
        "if(lt(t,0.90),(t-0.40)/0.50,"
        "if(lt(t,3.40),1,"
        "if(lt(t,4.00),(4.00-t)/0.60,0))))"
    )
    box_enable = "between(t,0.40,4.00)"
    vf = (
        f"drawbox=x=iw*0.045:y=ih*0.805:w=iw*{box_w_ratio:.3f}:h=ih*0.118:color=0x0a0d12@0.58:t=fill:enable='{box_enable}',"
        f"drawbox=x=iw*0.045:y=ih*0.805:w=3:h=ih*0.118:color=0xe5c16c@0.95:t=fill:enable='{box_enable}',"
        f"drawtext=text='{eyebrow}'{fr_arg}:x=w*0.045+20:y=h*0.822:fontsize=h*0.019:"
        f"fontcolor=0xe5c16c:shadowcolor=0x000000@0.55:shadowx=1:shadowy=1:alpha='{alpha_expr}',"
        f"drawtext=text='{title_clean}'{fb_arg}:x=w*0.045+20:y=h*0.858:fontsize=h*0.032:"
        f"fontcolor=0xf8fafc:shadowcolor=0x000000@0.65:shadowx=1:shadowy=2:alpha='{alpha_expr}'"
    )
    tmp_out = video_path.with_suffix(".chapter_card.mp4")
    try:
        res = subprocess.run(
            [
                ffmpeg, "-y", "-nostdin", "-loglevel", "error", "-i", str(video_path),
                "-vf", vf,
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                "-c:a", "copy",
                "-movflags", "+faststart",
                str(tmp_out),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0 and tmp_out.exists() and tmp_out.stat().st_size > 0:
            tmp_out.replace(video_path)
            return True
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
        return False
    except Exception:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
        return False


def apply_bbc_landmark_slug(
    video_path: Path,
    landmark_name: str,
    region_subtitle: str = "",
) -> bool:
    """Burn an ultra-minimalist 3.5-second BBC / National Geographic Location/Landmark Slug (Tier 2).

    Used on non-chapter-start documentary scenes to identify famous real-world landmarks without heavy boxes:
    razor-thin 2px warm champagne-gold vertical bar + crisp uppercase landmark title + subtle region subtitle
    with clean broadcast drop shadow, fading in 0.40s..0.85s and out 3.35s..3.90s.
    """
    if not video_path.exists() or not landmark_name.strip():
        return False
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return False
    bold_candidates = [
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    reg_candidates = [
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    font_bold = next((f for f in bold_candidates if Path(f).exists()), "")
    font_reg = next((f for f in reg_candidates if Path(f).exists()), "") or font_bold
    fb_arg = f":fontfile={font_bold}" if font_bold else ""
    fr_arg = f":fontfile={font_reg}" if font_reg else ""

    def _esc(s: str) -> str:
        s = re.sub(r"[\r\n\t]+", " ", str(s or "")).strip()
        for ch, rep in (("\\", "\\\\"), (":", "\\:"), ("'", "\\'"), ("%", "\\%")):
            s = s.replace(ch, rep)
        return s

    name_clean = _esc(landmark_name.strip().upper()[:48])
    reg_clean = _esc(region_subtitle.strip()[:44])
    alpha_expr = (
        "if(lt(t,0.40),0,"
        "if(lt(t,0.85),(t-0.40)/0.45,"
        "if(lt(t,3.35),1,"
        "if(lt(t,3.90),(3.90-t)/0.55,0))))"
    )
    bar_enable = "between(t,0.40,3.90)"
    bar_h = "ih*0.072" if reg_clean else "ih*0.042"
    parts = [
        f"drawbox=x=iw*0.045:y=ih*0.845:w=2:h={bar_h}:color=0xe5c16c@0.92:t=fill:enable='{bar_enable}'",
        f"drawtext=text='{name_clean}'{fb_arg}:x=w*0.045+14:y=h*0.848:fontsize=h*0.025:"
        f"fontcolor=0xf8fafc:shadowcolor=0x000000@0.80:shadowx=1:shadowy=2:alpha='{alpha_expr}'",
    ]
    if reg_clean:
        parts.append(
            f"drawtext=text='{reg_clean}'{fr_arg}:x=w*0.045+14:y=h*0.882:fontsize=h*0.019:"
            f"fontcolor=0xe2e8f0:shadowcolor=0x000000@0.80:shadowx=1:shadowy=1:alpha='{alpha_expr}'"
        )
    vf = ",".join(parts)
    tmp_out = video_path.with_suffix(".landmark_slug.mp4")
    try:
        res = subprocess.run(
            [
                ffmpeg, "-y", "-nostdin", "-loglevel", "error", "-i", str(video_path),
                "-vf", vf,
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                "-c:a", "copy",
                "-movflags", "+faststart",
                str(tmp_out),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0 and tmp_out.exists() and tmp_out.stat().st_size > 0:
            tmp_out.replace(video_path)
            return True
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
        return False
    except Exception:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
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
        g_pool = GEMINI_FEMALE_VOICES if g == "female" else GEMINI_MALE_VOICES
        chosen_gemini = g_pool[idx % len(g_pool)]
        voice_map[name] = {"voice": chosen_voice, "gemini_voice": chosen_gemini, "pitch": chosen_pitch, "gender": g}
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
    if re.search(r"\b(zero\s+spoken\s+dialogue|no\s+spoken\s+dialogue|zero\s+dialogue|no\s+dialogue|silent\s+visual)\b", prompt, re.I):
        return []
    char_names = [str(c.get("name") or "").strip() for c in (characters or []) if str(c.get("name") or "").strip()]
    last_speaker = char_names[0] if char_names else "Speaker"
    for m in re.finditer(r"(?:^|[\s:(,])(['\"])([^'\"]{3,})\1", prompt):
        line_txt = m.group(2).strip()
        # Search the entire prompt before this quote and pick the closest (rightmost) character name
        prefix = prompt[:m.start()]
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
    engine: str = "gemini",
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
            g_voice = (v_cfg or {}).get("gemini_voice") or _resolve_gemini_voice(language=language, narrator=(v_cfg or {}).get("gender") or "auto")
            pitch = (v_cfg or {}).get("pitch") or "+0Hz"
            seg = tmp / f"turn_{idx:02d}.mp3"
            seg_gender = (v_cfg or {}).get("gender") or "female"
            v_provider = str((v_cfg or {}).get("voice_provider") or "").strip().lower()
            v_sample_path = str((v_cfg or {}).get("voice_sample_path") or "").strip()

            # Priority 1: Attached custom character voice sample (routes via ElevenLabs clone / brand-voice if configured, else falls back cleanly to Azure Neural)
            if v_provider == "custom_upload" and v_sample_path and Path(v_sample_path).exists():
                try:
                    _synth_elevenlabs_tts(clean_txt, seg, gender=seg_gender)
                except Exception:
                    if seg.exists():
                        seg.unlink(missing_ok=True)
                if not (seg.exists() and seg.stat().st_size > 200):
                    try:
                        _synth_azure_tts(clean_txt, voice, seg, style_hint="dialogue")
                    except Exception:
                        if seg.exists():
                            seg.unlink(missing_ok=True)
            # Priority 2: Character-locked Azure Neural Voice (default when no custom voice attached)
            elif v_provider == "azure" or engine == "azure":
                try:
                    _synth_azure_tts(clean_txt, voice, seg, style_hint="dialogue")
                except Exception:
                    if seg.exists():
                        seg.unlink(missing_ok=True)
            elif engine == "elevenlabs":
                try:
                    _synth_elevenlabs_tts(clean_txt, seg, gender=seg_gender)
                except Exception:
                    if seg.exists():
                        seg.unlink(missing_ok=True)
            elif engine in ("gemini", "auto", ""):
                # Prefer Azure Neural first when configured, then Gemini TTS, then Edge Neural fallback
                try:
                    _synth_azure_tts(clean_txt, voice, seg, style_hint="dialogue")
                except Exception:
                    if seg.exists():
                        seg.unlink(missing_ok=True)
                if not (seg.exists() and seg.stat().st_size > 200):
                    for attempt in range(1, 3):
                        try:
                            if attempt > 1:
                                time.sleep(2.0)
                            if _synth_gemini_tts(clean_txt, g_voice, seg, language=language, style_hint="dialogue"):
                                break
                        except Exception:
                            if seg.exists():
                                seg.unlink(missing_ok=True)
            if not (seg.exists() and seg.stat().st_size > 200):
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
