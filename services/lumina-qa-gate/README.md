# `lumina-qa-gate` (`:8795`)

Dedicated, non-blocking **Vision + Audio + Spec QA Gate** microservice for Lumina Studio.

## Responsibilities
- **Real-Time Per-Artifact QA (`POST /qa/inspect-artifact`):** Invoked asynchronously right after every scene image or rendered video clip completes — extracts video midpoint frames via FFmpeg, compares against locked `char_*_sheet.png` references via Gemini 2.5 Flash Vision to catch anatomy hallucinations (duplicate limbs, extra fingers, floating shoulders, duplicated watches, twisted bodies) and character consistency drift, and atomically writes `qa_results.json`.
- **Full-Stage & Final-Master Audit (`POST /qa/inspect-production`):** Scans all images, all video clips, and the final assembled `final_story*.mp4` (`ffprobe` resolution, audio quality, duration, and Vision QA).
