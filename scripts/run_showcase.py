#!/usr/bin/env python3
"""Run 30-second sample stories across every content type and visual style."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
CREATE_STORY_PY = SCRIPT_DIR / "create_story.py"

SHOWCASE_PRESETS: list[dict] = [
    {
        "key": "skit_realistic",
        "type": "skit",
        "style": "realistic",
        "format": "short",
        "language": "Telugu",
        "native_script": True,
        "theme": "Funny flirty romantic skit between husband and wife over morning filter coffee on a sunny balcony",
    },
    {
        "key": "anime_episode",
        "type": "episode",
        "style": "anime",
        "format": "long",
        "language": "Japanese",
        "native_script": True,
        "theme": "A young samurai girl encounters a glowing spirit fox at a rain-kissed Kyoto shrine at twilight",
    },
    {
        "key": "mythology_realism",
        "type": "mythology",
        "style": "mythological_realism",
        "format": "long",
        "language": "Telugu",
        "native_script": True,
        "theme": "Lord Shiva performing fierce cosmic Tandav on Mount Kailash amid swirling sacred ash, volumetric god-rays, and firelight",
    },
    {
        "key": "devotional_mv",
        "type": "devotional",
        "style": "mythological_realism",
        "format": "long",
        "language": "Telugu",
        "native_script": True,
        "theme": "Sacred devotional Shiva Tandava Stotram music video at an ancient Himalayan stone temple glowing with brass diyas and rising incense",
    },
    {
        "key": "concert_psytrance",
        "type": "concert",
        "style": "psytrance_concert",
        "format": "long",
        "language": "",
        "native_script": False,
        "theme": "Electrifying night psytrance music festival with colossal neon laser beams, holographic mandala stage visuals, DJ performer, and cheering crowd",
    },
    {
        "key": "jam_session_realistic",
        "type": "jam_session",
        "style": "realistic",
        "format": "long",
        "language": "",
        "native_script": False,
        "theme": "A group of friends casually hanging out and singing together in a soulful late-night acoustic jam session with guitar, flute, and tabla in a cozy warm studio",
    },
    {
        "key": "music_video_tollywood",
        "type": "music_video",
        "style": "tollywood_cinema",
        "format": "short",
        "language": "Telugu",
        "native_script": True,
        "theme": "High-energy festive Telugu celebration music video on a colorful lantern-lit rooftop at dusk",
    },
    {
        "key": "dance_realistic",
        "type": "dance",
        "style": "realistic",
        "format": "short",
        "language": "",
        "native_script": False,
        "theme": "Graceful classical Bharatanatyam fusion dance in a sunlit ancient temple courtyard with flowing silk costume",
    },
    {
        "key": "shortfilm_imax",
        "type": "shortfilm",
        "style": "imax_cinema",
        "format": "long",
        "language": "English",
        "native_script": False,
        "theme": "A lone astronaut discovers a mysterious glowing monolith buried beneath red Martian canyon sands at dawn",
    },
    {
        "key": "shortfilm_3d_pixar",
        "type": "shortfilm",
        "style": "3d_pixar",
        "format": "long",
        "language": "English",
        "native_script": False,
        "theme": "A tiny curious rusty robot discovers a single blooming sunflower inside an abandoned glass greenhouse",
    },
    {
        "key": "shortfilm_cartoon",
        "type": "shortfilm",
        "style": "cartoon",
        "format": "long",
        "language": "English",
        "native_script": False,
        "theme": "A mischievous street cat and a clumsy golden retriever team up to steal a warm blueberry pie from a bakery window",
    },
    {
        "key": "shortfilm_claymation",
        "type": "shortfilm",
        "style": "claymation",
        "format": "long",
        "language": "English",
        "native_script": False,
        "theme": "A cheerful miniature clay baker tries to stop a giant rising sourdough loaf from taking over his cozy kitchen",
    },
    {
        "key": "shortfilm_watercolor",
        "type": "shortfilm",
        "style": "watercolor",
        "format": "long",
        "language": "English",
        "native_script": False,
        "theme": "A young child sails a folded paper boat down a shimmering moonlit river lined with glowing fireflies",
    },
    {
        "key": "shortfilm_cyberpunk",
        "type": "shortfilm",
        "style": "cyberpunk_scifi",
        "format": "long",
        "language": "English",
        "native_script": False,
        "theme": "A cybernetic courier races through rain-slicked neon Neo-Tokyo alleys delivering an encrypted holographic chip",
    },
    {
        "key": "shortfilm_noir",
        "type": "shortfilm",
        "style": "noir",
        "format": "long",
        "language": "English",
        "native_script": False,
        "theme": "A rain-soaked 1940s detective meets a mysterious informant under a flickering streetlamp outside a jazz club",
    },
    {
        "key": "commercial_product",
        "type": "commercial",
        "style": "product_commercial",
        "format": "short",
        "language": "",
        "native_script": False,
        "no_chars": True,
        "theme": "Ultra-crisp macro slow-motion luxury espresso pour into a crystal glass with velvety golden crema and dramatic studio rim lighting",
    },
]


def parse_args() -> argparse.Namespace:
    default_dest = str(Path.home() / "Downloads" / "vast-showcase")
    parser = argparse.ArgumentParser(
        description="Run 30-second sample stories across every content type and visual style."
    )
    parser.add_argument("--list", action="store_true", help="List all available showcase presets and exit.")
    parser.add_argument(
        "--only",
        default="",
        help="Comma-separated preset keys to run (e.g. 'skit_realistic,anime_episode,devotional_mv'). Default: all presets.",
    )
    parser.add_argument("--total-duration", type=int, default=30, help="Target total duration per story in seconds (default: 30).")
    parser.add_argument("--resolution", choices=["720p", "1080p"], default="720p", help="Video resolution (default: 720p).")
    parser.add_argument("--image-backend", default="zimage", help="Character sheet / T2I backend (default: zimage).")
    parser.add_argument("--edit-backend-image", default="flux", help="Keyframe edit backend (default: flux).")
    parser.add_argument("--llm-model", default=None, help="Optional local Ollama LLM model override (default: Gemini API).")
    parser.add_argument("--keyframes-only", action="store_true", help="Generate storyboards + keyframes only (skip MP4 rendering).")
    parser.add_argument("--end-frames", action="store_true", help="Enable start->end keyframe interpolation (K0->K1, K1->K2, ...) for every preset.")
    parser.add_argument("--dry-run", action="store_true", help="Generate only storyboard.json files (skip images & videos).")
    parser.add_argument("-e", "--env", default="prod", help="Vast.ai environment (default: prod).")
    parser.add_argument("--dest", default=default_dest, help=f"Base output folder (default: {default_dest}).")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.list:
        print(f"{'#':<3} {'Key':<24} {'Type':<13} {'Style':<22} {'Fmt':<6} {'Lang'}")
        print("-" * 80)
        for idx, p in enumerate(SHOWCASE_PRESETS, start=1):
            print(f"{idx:<3} {p['key']:<24} {p['type']:<13} {p['style']:<22} {p['format']:<6} {p['language'] or '-'}")
        return 0

    selected = list(SHOWCASE_PRESETS)
    if args.only.strip():
        wanted = {k.strip().lower() for k in args.only.split(",") if k.strip()}
        selected = [p for p in SHOWCASE_PRESETS if p["key"].lower() in wanted]
        if not selected:
            print(f"Error: No presets matched --only '{args.only}'. Run with --list to see valid keys.", file=sys.stderr)
            return 2

    base_dest = Path(args.dest).expanduser()
    base_dest.mkdir(parents=True, exist_ok=True)
    results: list[tuple[str, int, float]] = []
    t_all = time.perf_counter()

    for idx, preset in enumerate(selected, start=1):
        key = preset["key"]
        preset_dest = base_dest / key
        print("\n" + "=" * 78)
        print(
            f"[{idx}/{len(selected)}] {key} | type={preset['type']} | style={preset['style']} "
            f"| format={preset['format']} | {args.total_duration}s"
        )
        print("=" * 78)

        cmd = [
            sys.executable,
            str(CREATE_STORY_PY),
            "--env",
            args.env,
            "--type",
            preset["type"],
            "--style",
            preset["style"],
            "--format",
            preset["format"],
            "--resolution",
            args.resolution,
            "--total-duration",
            str(args.total_duration),
            "--image-backend",
            args.image_backend,
            "--edit-backend-image",
            args.edit_backend_image,
            "--dest",
            str(preset_dest),
            "--theme",
            preset["theme"],
        ]
        if preset.get("language"):
            cmd.extend(["--language", preset["language"]])
        if preset.get("native_script"):
            cmd.append("--native-script")
        if preset.get("no_chars"):
            cmd.append("--no-chars")
        if args.llm_model:
            cmd.extend(["--llm-model", args.llm_model])
        if args.keyframes_only:
            cmd.append("--keyframes-only")
        if args.end_frames:
            cmd.append("--end-frames")
        if args.dry_run:
            cmd.append("--dry-run")

        t0 = time.perf_counter()
        proc = subprocess.run(cmd, check=False)
        elapsed = time.perf_counter() - t0
        results.append((key, proc.returncode, elapsed))
        if proc.returncode == 130:
            print("\nShowcase interrupted by user (Ctrl+C).")
            break

    total_sec = time.perf_counter() - t_all
    print("\n" + "=" * 78)
    print(f"Showcase Summary ({len(results)}/{len(selected)} run, total {total_sec:.1f}s / {total_sec/60:.1f} min)")
    print("=" * 78)
    for key, rc, sec in results:
        status = "OK" if rc == 0 else f"FAILED (rc={rc})"
        print(f"  {key:<24} {status:<16} {sec:>7.1f}s")
    print(f"\nOutputs saved under: {base_dest}")
    return 0 if all(rc == 0 for _, rc, _ in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
