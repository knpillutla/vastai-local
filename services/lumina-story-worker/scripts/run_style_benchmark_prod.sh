#!/usr/bin/env bash
set -euo pipefail

export PATH="$HOME/.local/bin:$PATH"
PROMPTS_FILE="${1:-/workspace/style_prompts.json}"
OUT_DIR="${2:-/workspace/outputs/benchmark}"
DURATION_SEC=8

mkdir -p "$OUT_DIR"

python3 - "$PROMPTS_FILE" "$OUT_DIR" "$DURATION_SEC" <<'PY'
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

prompts_path = Path(sys.argv[1])
out_dir = Path(sys.argv[2])
duration_sec = int(sys.argv[3])
prompts = json.loads(prompts_path.read_text(encoding="utf-8"))

results = []
bench_start = time.time()

for idx, item in enumerate(prompts, start=1):
    style = item["style"]
    prompt = item["prompt"]
    out_path = out_dir / f"prod_{style}.mp4"
    print(f"\n[{idx}/{len(prompts)}] Generating LTX-2.5 1080p {duration_sec}s style '{style}' -> {out_path.name}")
    start_wall = datetime.now()
    t0 = time.time()
    subprocess.run(
        ["bash", "/workspace/run_ltx25.sh", prompt, str(duration_sec), str(out_path)],
        check=True,
    )
    elapsed = time.time() - t0
    end_wall = datetime.now()
    results.append(
        {
            "style": style,
            "file": out_path.name,
            "model": "Lightricks/LTX-2.5 (distilled, fp8-cast)",
            "resolution": "1920x1088",
            "duration_sec": duration_sec,
            "start_time": start_wall.strftime("%Y-%m-%d %H:%M:%S"),
            "end_time": end_wall.strftime("%Y-%m-%d %H:%M:%S"),
            "generation_time_sec": round(elapsed, 2),
        }
    )

total_sec = time.time() - bench_start
summary = {
    "env": "prod",
    "model": "Lightricks/LTX-2.5 (distilled, fp8-cast)",
    "resolution": "1920x1088",
    "target_duration_sec": duration_sec,
    "total_generation_sec": round(total_sec, 2),
    "videos": results,
}
(out_dir / "benchmark_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

lines = [
    f"PROD Benchmark Summary (Lightricks/LTX-2.5 1080p, {duration_sec}s clips)",
    "",
    f"{'Style':<20} {'File':<28} {'Gen Time':>10}",
    "-" * 62,
]
for r in results:
    lines.append(f"{r['style']:<20} {r['file']:<28} {r['generation_time_sec']:>9.1f}s")
lines.append("-" * 62)
lines.append(f"Total generation time ({len(results)} videos): {total_sec:.1f}s ({total_sec/60:.1f} min)")
report = "\n".join(lines) + "\n"
(out_dir / "benchmark_summary.txt").write_text(report, encoding="utf-8")
print("\n" + report)
PY
