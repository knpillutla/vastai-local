#!/usr/bin/env python3
"""Suno / Sonic AI music generation client for MusicAPI.ai.

Supports:
  - Full vocal songs in any language (Telugu, Hindi, Tamil, English, Japanese, etc.)
  - Mood-matched instrumental BGM for skits, documentaries, shortfilms, and commercials
  - Gemini-assisted lyrics + Suno style tag generation
  - Exact audio duration probing via bundled imageio-ffmpeg
  - Seamless lossless audio muxing onto stitched music videos
  - Standalone CLI usage via generate_music.bat
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from vast_client import DEFAULT_CONFIG_PATH, load_config  # noqa: E402

DEFAULT_MUSICAPI_BASE = "https://api.musicapi.ai/api/v1"
DEFAULT_SUNO_MV = "sonic-v4-5"


def _find_ffmpeg() -> str | None:
    import shutil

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
    """Return exact duration in seconds of an MP3/WAV file using local ffmpeg."""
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


def replace_video_audio(
    video_path: Path,
    audio_path: Path,
    output_path: Path,
    *,
    start_time: float = 0.0,
) -> bool:
    """Mux the original studio-quality Suno audio track seamlessly over a stitched music video."""
    if not video_path.exists() or not audio_path.exists():
        return False
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return False
    try:
        cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", str(video_path)]
        if start_time > 0:
            cmd += ["-ss", f"{start_time:.3f}"]
        cmd += [
            "-i", str(audio_path),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=7",
            "-c:a", "aac", "-b:a", "256k", "-ar", "48000",
            "-shortest", "-movflags", "+faststart",
            str(output_path),
        ]
        subprocess.run(cmd, check=True, capture_output=True)
        return output_path.exists() and output_path.stat().st_size > 0
    except Exception:
        return False


def load_music_config(config_path: str | Path = DEFAULT_CONFIG_PATH) -> tuple[str, str, str]:
    """Return (api_key, base_url, default_mv) from env vars and config.toml [music]."""
    api_key = os.environ.get("MUSIC_API_KEY", "").strip() or os.environ.get("MUSICAPI_KEY", "").strip()
    base_url = os.environ.get("MUSIC_API_BASE_URL", "").strip() or DEFAULT_MUSICAPI_BASE
    default_mv = DEFAULT_SUNO_MV
    try:
        cfg = load_config(Path(config_path))
        music_cfg = cfg.get("music") or {}
        if not api_key:
            api_key = str(music_cfg.get("api_key") or "").strip()
        if music_cfg.get("api_base_url"):
            base_url = str(music_cfg["api_base_url"]).strip().rstrip("/")
        if music_cfg.get("model"):
            default_mv = str(music_cfg["model"]).strip()
    except Exception:
        pass
    return api_key, base_url.rstrip("/"), default_mv


def generate_song_spec_gemini(
    gemini_key: str,
    theme: str,
    *,
    video_type: str = "music_video",
    language: str = "",
    total_duration: int | None = None,
    instrumental: bool = False,
) -> dict:
    """Use Gemini to craft Suno title, style tags, and structured lyrics (or instrumental prompt)."""
    lang_note = language.strip() or "the language implied by the theme (default English)"
    if instrumental:
        instruction = (
            f"You are an award-winning film composer designing a Suno instrumental background music (BGM) prompt "
            f"for a '{video_type}' video about:\n\"{theme}\"\n\n"
            f"Cultural/regional flavor: {lang_note}.\n"
            "Return ONLY valid JSON (no markdown fences) with:\n"
            '{\n'
            '  "title": "Short evocative track title (3-5 words)",\n'
            '  "tags": "Comma-separated Suno style tags: genre, tempo BPM, exact instruments, mood (<= 120 chars, e.g. \'cinematic documentary, 85 BPM, warm piano, soft cello, ambient pads, emotional\')",\n'
            '  "prompt": "Concise 1-2 sentence instrumental mood & arrangement description (NO vocals, purely instrumental)",\n'
            '  "lyrics": ""\n'
            '}\n'
        )
    else:
        length_hint = (
            f"Keep lyrics concise and punchy (~4-8 lines total: 1 short [Verse] + 1 catchy [Chorus]) so the vocal hook fits tightly inside ~{total_duration}s."
            if total_duration and total_duration <= 45
            else "Write a rich, catchy song structure with [Verse 1], [Pre-Chorus], [Chorus], [Verse 2], [Chorus], [Outro] (~14-24 lines total)."
        )
        instruction = (
            f"You are a hit lyricist and music producer writing a Suno song for a '{video_type}' video about:\n\"{theme}\"\n\n"
            f"Language: {lang_note}. Write authentic, singable, rhythmic lyrics in **{lang_note}** "
            "(use native script for Telugu/Hindi/Tamil/Japanese/Korean OR clean rhythmic phrasing that Suno sings naturally). "
            f"{length_hint}\n"
            "Include clear Suno structure tags like [Intro], [Verse], [Chorus], [Drop], [Outro] so the song has strong beat changes.\n"
            "Return ONLY valid JSON (no markdown fences) with:\n"
            '{\n'
            '  "title": "Catchy song title (2-5 words)",\n'
            '  "tags": "Comma-separated Suno style tags: genre, language/region, exact BPM, key instruments, vocal gender/style, energy (<= 120 chars)",\n'
            '  "lyrics": "Full formatted Suno lyrics with [Verse] / [Chorus] section tags",\n'
            '  "prompt": "Short 1-sentence summary of the musical mood and tempo"\n'
            '}\n'
        )

    for model_name in ("gemini-flash-latest", "gemini-2.5-flash", "gemini-2.0-flash"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={gemini_key}"
        body = {
            "contents": [{"parts": [{"text": instruction}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.85},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            raw = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            if raw.startswith("```"):
                raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
                raw = re.sub(r"\s*```$", "", raw).strip()
            spec = json.loads(raw)
            return {
                "title": str(spec.get("title") or theme[:40]).strip(),
                "tags": str(spec.get("tags") or "").strip(),
                "lyrics": str(spec.get("lyrics") or "").strip(),
                "prompt": str(spec.get("prompt") or theme).strip(),
            }
        except Exception:
            continue

    # Fallback if Gemini is unavailable
    return {
        "title": theme[:40].strip() or "AI Track",
        "tags": f"{video_type}, {language or 'cinematic'}, high quality".strip(", "),
        "lyrics": "" if instrumental else f"[Verse]\n{theme}\n\n[Chorus]\n{theme}",
        "prompt": theme,
    }


def _http_json(url: str, *, method: str = "GET", headers: dict[str, str], body: dict | None = None, timeout: int = 60) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            raw = resp.read().decode("utf-8", errors="replace")
            return status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw.strip() else {}
        except Exception:
            parsed = {"raw_error": raw}
        return exc.code, parsed


def _download_file(url: str, dest: Path) -> bool:
    req = urllib.request.Request(url, headers={"User-Agent": "vast-cinema-studio/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        dest.write_bytes(resp.read())
    return dest.exists() and dest.stat().st_size > 0


def generate_suno_track(
    api_key: str,
    *,
    prompt: str,
    tags: str = "",
    title: str = "",
    instrumental: bool = False,
    custom_mode: bool = True,
    mv: str = DEFAULT_SUNO_MV,
    base_url: str = DEFAULT_MUSICAPI_BASE,
    dest_dir: Path,
    base_name: str = "song",
    timeout_sec: int = 360,
    poll_interval: int = 5,
) -> dict:
    """Submit a Suno/Sonic track to MusicAPI.ai, poll until ready, download MP3(s), and probe exact duration."""
    if not api_key:
        raise RuntimeError(
            "MusicAPI.ai key not found. Set MUSIC_API_KEY env var or add [music] api_key = \"...\" in config.toml."
        )

    dest_dir.mkdir(parents=True, exist_ok=True)
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    if instrumental:
        desc_prompt = f"{prompt}. Style: {tags}".strip(". ") if tags else prompt
        payload: dict = {
            "custom_mode": False,
            "mv": mv,
            "make_instrumental": True,
            "gpt_description_prompt": desc_prompt[:400],
        }
    else:
        payload = {
            "custom_mode": bool(custom_mode),
            "mv": mv,
            "make_instrumental": False,
        }
        if custom_mode:
            payload["prompt"] = prompt
            if title:
                payload["title"] = title[:80]
            if tags:
                payload["tags"] = tags[:180]
        else:
            desc_prompt = f"{prompt}. Style: {tags}".strip(". ") if tags else prompt
            payload["gpt_description_prompt"] = desc_prompt[:400]

    create_url = f"{base_url.rstrip('/')}/sonic/create"
    mode_lbl = "instrumental BGM" if instrumental else "vocal song"
    print(f"\n=== Generating Suno {mode_lbl} via MusicAPI.ai ({mv}) ===", flush=True)
    if title:
        print(f"  Title: {title}", flush=True)
    if tags:
        print(f"  Tags:  {tags}", flush=True)

    t0 = time.perf_counter()
    status, resp = _http_json(create_url, method="POST", headers=headers, body=payload, timeout=60)
    if status not in (200, 201, 202):
        raise RuntimeError(f"MusicAPI.ai /sonic/create failed (HTTP {status}): {resp}")

    task_id = str(resp.get("task_id") or (resp.get("data") or {}).get("task_id") or "").strip()
    if not task_id:
        raise RuntimeError(f"MusicAPI.ai did not return a task_id: {resp}")
    print(f"  Submitted task_id={task_id} — waiting for Suno render...", flush=True)

    poll_url = f"{base_url.rstrip('/')}/sonic/task/{task_id}"
    deadline = time.time() + timeout_sec
    tracks: list[dict] = []
    last_state = ""

    while time.time() < deadline:
        time.sleep(poll_interval)
        p_status, p_resp = _http_json(poll_url, method="GET", headers=headers, timeout=45)
        if p_status == 202 or p_resp.get("type") == "not_ready":
            continue
        if p_status >= 400:
            raise RuntimeError(f"MusicAPI.ai poll failed (HTTP {p_status}): {p_resp}")

        raw_data = p_resp.get("data")
        items = raw_data if isinstance(raw_data, list) else ([raw_data] if isinstance(raw_data, dict) else [])
        if not items:
            continue

        states = [str(it.get("state") or it.get("status") or "").lower() for it in items if isinstance(it, dict)]
        state_summary = ",".join(states)
        if state_summary != last_state:
            elapsed_s = int(time.perf_counter() - t0)
            print(f"  [{elapsed_s}s] Suno status: {state_summary}", flush=True)
            last_state = state_summary

        if any(s in ("failed", "error") for s in states) and not any(s in ("succeeded", "complete", "completed") for s in states):
            raise RuntimeError(f"MusicAPI.ai generation failed: {items}")

        ready = [
            it for it in items
            if isinstance(it, dict)
            and str(it.get("state") or it.get("status") or "").lower() in ("succeeded", "complete", "completed")
            and (it.get("audio_url") or it.get("stream_audio_url"))
        ]
        # Wait until all items finish (or at least 1 has a final non-null audio_url)
        all_done = all(s in ("succeeded", "complete", "completed", "failed", "error") for s in states if s)
        if ready and (all_done or any(it.get("audio_url") for it in ready)):
            tracks = ready
            break

    if not tracks:
        raise TimeoutError(f"Timed out waiting for MusicAPI.ai task {task_id} after {timeout_sec}s.")

    primary = tracks[0]
    primary_url = str(primary.get("audio_url") or primary.get("stream_audio_url"))
    primary_path = dest_dir / f"{base_name}.mp3"
    _download_file(primary_url, primary_path)

    alt_path: Path | None = None
    if len(tracks) > 1:
        alt_url = str(tracks[1].get("audio_url") or tracks[1].get("stream_audio_url") or "")
        if alt_url:
            alt_candidate = dest_dir / f"{base_name}_alt.mp3"
            try:
                if _download_file(alt_url, alt_candidate):
                    alt_path = alt_candidate
            except Exception:
                pass

    probed_dur = probe_audio_duration(primary_path)
    api_dur = float(primary.get("duration") or 0.0)
    duration = probed_dur if probed_dur > 0 else api_dur
    elapsed_total = round(time.perf_counter() - t0, 1)

    result = {
        "task_id": task_id,
        "clip_id": str(primary.get("clip_id") or ""),
        "title": str(primary.get("title") or title or base_name),
        "tags": str(primary.get("tags") or tags),
        "lyrics": str(primary.get("lyrics") or ("" if instrumental else prompt)),
        "duration": round(duration, 2),
        "path": primary_path,
        "alt_path": alt_path,
        "audio_url": primary_url,
        "instrumental": instrumental,
        "mv": mv,
    }
    meta_path = dest_dir / f"{base_name}_meta.json"
    meta_serializable = {k: (str(v) if isinstance(v, Path) else v) for k, v in result.items()}
    meta_path.write_text(json.dumps(meta_serializable, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"  -> Suno audio ready in {elapsed_total:.1f}s: {primary_path.name} ({duration:.1f}s)", flush=True)
    if alt_path:
        print(f"  -> Alternate take also saved: {alt_path.name}", flush=True)
    return result


def analyze_song_vocals_gemini(
    api_key: str,
    mp3_path: Path,
    *,
    target_duration: int | None = None,
) -> dict:
    """Use Gemini 2.5 Flash native audio understanding to map exact vocal vs instrumental timestamps in song.mp3.

    Returns:
      {
        "best_start_sec": float,
        "segments": [
          {"start_sec": 0.0, "end_sec": 6.5, "is_singing": False, "singer": "instrumental", "lyrics": "", "energy": "intro"},
          ...
        ]
      }
    """
    import base64
    if not api_key or not mp3_path.exists() or mp3_path.stat().st_size < 1000:
        return {}
    ffmpeg = _find_ffmpeg()
    sample_path = mp3_path
    tmp_clip: Path | None = None
    try:
        # Trim to first 90s at 96kbps mono so payload stays small & fast (~1 MB)
        if ffmpeg:
            tmp_clip = mp3_path.with_suffix(".vocal_scan.mp3")
            subprocess.run(
                [ffmpeg, "-y", "-nostdin", "-loglevel", "error", "-i", str(mp3_path), "-t", "90", "-ac", "1", "-b:a", "96k", str(tmp_clip)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
            )
            if tmp_clip.exists() and tmp_clip.stat().st_size > 1000:
                sample_path = tmp_clip
        b64_audio = base64.b64encode(sample_path.read_bytes()).decode("ascii")
        win_note = (
            f"Also choose `best_start_sec`: pick a timestamp **4.0 to 5.0 seconds BEFORE** the first strong vocal/verse enters "
            f"(clamped >= 0.0) so a {target_duration}-second concert ALWAYS opens with 4–5 seconds of real instrumental beat/riff "
            f"(for the singer to walk on stage, wave to the crowd, groove to the beat, and ready their mic) BEFORE singing begins, "
            f"followed by the vocal verse & chorus!"
            if target_duration and target_duration <= 65
            else "Set `best_start_sec` to 0.0."
        )
        prompt = (
            "Listen carefully to this music track and segment it chronologically with accurate timestamps (in seconds).\n"
            "For EVERY segment, determine whether human vocals are ACTUALLY singing (`is_singing`: true/false), "
            "who is singing (`singer`: 'instrumental' | 'male' | 'female' | 'duet'), the heard `lyrics` snippet (empty string if instrumental/crowd only), "
            "and `energy` ('intro' | 'verse' | 'chorus' | 'instrumental_drop' | 'outro').\n"
            "Be STRICT: guitar riffs, drum fills, synth drops, and crowd cheering with NO singing MUST have `is_singing: false` and `singer: 'instrumental'`.\n"
            f"{win_note}\n"
            'Return ONLY valid JSON: {"best_start_sec": 0.0, "segments": [{"start_sec": 0.0, "end_sec": 5.0, "is_singing": false, "singer": "instrumental", "lyrics": "", "energy": "intro"}]}'
        )
        body = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inline_data": {"mime_type": "audio/mp3", "data": b64_audio}},
                    ]
                }
            ],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
        }
        for model_name in ("gemini-2.5-flash", "gemini-flash-latest"):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=45) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                raw = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                if raw.startswith("```"):
                    raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
                    raw = re.sub(r"\s*```$", "", raw).strip()
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and isinstance(parsed.get("segments"), list):
                    return parsed
            except Exception:
                continue
    except Exception:
        pass
    finally:
        if tmp_clip is not None:
            try:
                tmp_clip.unlink(missing_ok=True)
            except Exception:
                pass
    return {}


def parse_args() -> argparse.Namespace:
    default_dest = str(Path.home() / "Downloads" / "vast-music")
    parser = argparse.ArgumentParser(description="Generate Suno vocal songs or instrumental BGM via MusicAPI.ai.")
    parser.add_argument("--prompt", required=True, help="Song theme/description or custom lyrics.")
    parser.add_argument("--tags", default="", help="Suno style tags (e.g. '140 BPM Telugu folk-pop, energetic dholak, male and female vocals').")
    parser.add_argument("--title", default="", help="Optional song title.")
    parser.add_argument("--language", default="", help="Language for Gemini-generated lyrics (e.g. Telugu, Hindi, Tamil, English).")
    parser.add_argument("--instrumental", action="store_true", help="Generate instrumental BGM with no vocals.")
    parser.add_argument("--auto-lyrics", action="store_true", help="Use Gemini to expand --prompt into structured Suno lyrics + tags.")
    parser.add_argument("--mv", default=None, help="Suno/Sonic model version (default from config.toml or sonic-v4-5).")
    parser.add_argument("--name", default="song", help="Output base filename without extension (default: song -> song.mp3).")
    parser.add_argument("--dest", default=default_dest, help=f"Output folder (default: {default_dest}).")
    parser.add_argument("-c", "--config", default=str(DEFAULT_CONFIG_PATH), help="Path to config.toml.")
    parser.add_argument("--api-key", default="", help="Optional MusicAPI.ai Bearer key override.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    cfg_key, base_url, default_mv = load_music_config(args.config)
    api_key = args.api_key.strip() or cfg_key
    mv = args.mv or default_mv

    prompt = args.prompt
    tags = args.tags
    title = args.title

    if args.auto_lyrics:
        gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not gemini_key:
            try:
                cfg = load_config(Path(args.config))
                gemini_key = str((cfg.get("llm") or {}).get("gemini_api_key") or "").strip()
            except Exception:
                pass
        if gemini_key:
            spec = generate_song_spec_gemini(
                gemini_key,
                args.prompt,
                language=args.language,
                instrumental=args.instrumental,
            )
            title = title or spec["title"]
            tags = tags or spec["tags"]
            prompt = spec["prompt"] if args.instrumental else (spec["lyrics"] or spec["prompt"])

    slug = re.sub(r"[^a-zA-Z0-9]+", "_", (title or args.name).lower()).strip("_")[:40] or "track"
    out_dir = Path(args.dest).expanduser() / f"{slug}_{time.strftime('%Y%m%d_%H%M%S')}"
    res = generate_suno_track(
        api_key,
        prompt=prompt,
        tags=tags,
        title=title,
        instrumental=args.instrumental,
        custom_mode=not args.instrumental,
        mv=mv,
        base_url=base_url,
        dest_dir=out_dir,
        base_name=args.name,
    )
    print(f"\nSaved: {res['path']} ({res['duration']:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
