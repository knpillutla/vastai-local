# Vast.ai Cinema Studio & Video Generation API Specification

> Machine- & UI-orchestrator-readable catalog of every REST endpoint exposed by `api/server.py` (port `8080`, live OpenAPI JSON also available at `GET /openapi.json` and Swagger UI at `GET /docs`).

## Base URL & Authentication
- **Base URL:** `http://<VAST_PUBLIC_IP>:<MAPPED_PORT>` (or `http://127.0.0.1:8080` via SSH tunnel)
- **Auth (optional):** If `VIDEO_API_KEY` is configured on the server, pass `Authorization: Bearer <TOKEN>` on every request except `GET /health`.
- **GPU Memory Guarantee:** Every LLM call uses Ollama `"keep_alive": 0`, every image edit runs in a child subprocess, and every LTX-2.5 video render runs in a child subprocess — all serialized by `_gpu_lock` so **100% of VRAM is freed between steps**.

---

## Orchestrator Decision Guide

| Content Length | Recommended Pre-Production Flow |
|---|---|
| **Shorts / Skits / Music Videos (≤ 4 min)** | Call **`POST /studio/produce`** once (returns Concept + Screenplay + Cinematography + Storyboard in one JSON). |
| **30-Min Episodes / 3-Hour Movies** | Call **`POST /studio/project`** (async `202 Accepted`) → poll `GET /studio/project/{project_id}` → fetch each ready scene via `GET /studio/project/{project_id}/scenes/{scene_number}`. |
| **Interactive Human-in-the-Loop UI** | Call Stages 1–4 independently (`/studio/concept` → `/studio/screenplay` or `/studio/scene` → `/studio/cinematography` → `/studio/storyboard`) so the user can edit between stages. |

---

## 1. Health & Discovery

### `GET /health`
Check server liveness and video job queue size.
- **Response (`200`):** `{"status": "ok", "queue_size": 0, "jobs_dir": "/workspace/outputs/jobs"}`

### `GET /styles`
List supported video models (`ltx-2.5`, `ltx-2.5-dev`, `wan-2.1`) and style presets.

### `GET /director/models`
List installed local Ollama LLM models available to the Multi-LLM Router (`qwen3`, `gemma4`, `sarvam-m`, etc.).
- **Response (`200`):** `{"ollama_url": "http://127.0.0.1:11434", "models": ["qwen3:30b", "gemma4:26b", "sarvam-m"]}`

---

## 2. Studio Pre-Production Pipeline (Pure JSON)

### Stage 1 — `POST /studio/concept`
Create the permanent **Concept & Story Bible** (logline, story arc, `scene_outline`, `world_and_palette`, `music_and_sound_direction`, and plain-clothing `characters` turnaround prompts).
- **Content-Type:** `application/json`
- **Request:**
  ```json
  {
    "theme": "Funny romantic skit between husband and wife over filter coffee",
    "video_type": "shortfilm | skit | music_video | dance | concert | mythology | movie | commercial",
    "genre": "rom-com",
    "language": "Telugu",
    "video_format": "long | short",
    "total_duration": 45,
    "existing_script": "",
    "model": null
  }
  ```
- **Response (`200`):** `{ "stage": "concept", "model": "...", "routing_plan": {...}, "concept": {...}, "elapsed_sec": 7.2 }`

### Stage 2 — `POST /studio/screenplay`
Write scene-by-scene screenplay (**1 shot vs. multiple shots per scene**, each 3–12s) + authentic spoken dialogue (native + Romanized) or Suno-ready song lyrics. Auto-routes to **Sarvam** for Indian/South Indian languages.
- **Request:** `{ "concept": {...}, "language": "Telugu", "video_type": "skit", "total_duration": 45, "model": null }`
- **Response (`200`):** `{ "stage": "screenplay", "model": "...", "screenplay": { "screenplay_text": "...", "scene_recap": "...", "lyrics": {...}, "scenes": [...] }, "elapsed_sec": 12.4 }`

### Stage 3 — `POST /studio/cinematography`
Direct shot-by-shot lens/framing (`16:9` or `9:16`), camera moves (≤ 45° arcs, face-visible), actor blocking / dance choreography / concert light choreography, mood-locked expressions, and sound cues. Auto-routes to **Gemma 4**.
- **Request:** `{ "concept": {...}, "screenplay": {...}, "video_type": "music_video", "style": "realistic", "video_format": "long", "model": null }`
- **Response (`200`):** `{ "stage": "cinematography", "model": "...", "cinematography": { "shot_list": [...] }, "elapsed_sec": 11.0 }`

### Stage 4 — `POST /studio/storyboard`
Compile Stages 1–3 into the final render-ready `storyboard.json` (each shot = 1 LTX-2.5 clip 3–12s with `keyframe_prompt` + `prompt` + `outfits` + `same_outfit_as_previous`).
- **Request:** `{ "concept": {...}, "screenplay": {...}, "cinematography": {...}, "style": "realistic", "video_format": "long", "model": null }`
- **Response (`200`):** `{ "stage": "storyboard", "model": "...", "storyboard": { "title": "...", "format": "long", "characters": [...], "scenes": [...] }, "elapsed_sec": 9.8 }`

### Master One-Click (≤ 4 Min) — `POST /studio/produce`
Runs **Stage 1 → 2 → 3 → 4** synchronously and returns ONE JSON bundle.
- **Request:** Same fields as `POST /studio/concept` + `"style": "realistic"`.
- **Response (`200`):** `{ "routing_plan": {...}, "stage_timings_sec": {...}, "concept": {...}, "screenplay": {...}, "cinematography": {...}, "storyboard": {...} }`

---

## 3. Long-Form Per-Scene Chunking (30-Min Episodes & 3-Hour Movies)

### Synchronous Single-Scene Chunk — `POST /studio/scene`
Run Stages **2 → 3 → 4** for **ONE scene** from `concept.scene_outline`, carrying forward `previous_scene_summary` and `previous_outfits`.
- **Request:**
  ```json
  {
    "concept": { "...": "Master Concept Bible" },
    "scene_outline_item": { "scene_number": 4, "title": "...", "location": "...", "summary": "...", "approx_duration_sec": 45 },
    "previous_scene_summary": "2-sentence recap from Scene 3",
    "previous_outfits": "Exact outfits from Scene 3",
    "video_type": "movie",
    "style": "realistic",
    "language": "Telugu",
    "video_format": "long"
  }
  ```
- **Response (`200`):** `{ "scene_number": 4, "title": "...", "scene_recap": "...", "last_outfits": "...", "stage_timings_sec": {...}, "screenplay": {...}, "cinematography": {...}, "storyboard": {...} }`

### Async Long-Form Project — `POST /studio/project` (`202 Accepted`)
Starts a background worker that builds `concept_bible.json` once, then automatically chunks **every scene in `scene_outline`** one by one, carrying recaps & outfits across scenes.
- **Request:** `{ "theme": "...", "video_type": "movie", "genre": "...", "style": "realistic", "language": "Telugu", "video_format": "long", "total_duration": 1800, "existing_script": "" }`
- **Response (`202`):** `{ "project_id": "proj_abc1234567", "status": "queued", "total_scenes": 0, "completed_scenes": 0, "ready_scenes": [] }`

### Poll Project Status — `GET /studio/project/{project_id}`
- **Response (`200`):** Includes `status` (`queued | running_concept | running_scenes | completed | failed`), `completed_scenes`, `total_scenes`, `concept`, and `ready_scenes: [{ "scene_number": 1, "title": "...", "url": "/studio/project/{project_id}/scenes/1" }]`.

### Fetch Ready Scene JSON — `GET /studio/project/{project_id}/scenes/{scene_number}`
- **Response (`200`):** Full per-scene JSON (`screenplay`, `cinematography`, `storyboard`, `scene_recap`, `last_outfits`).

---

## 4. Independent Specialist LLM Endpoints (Pure JSON)

| Endpoint | Purpose |
|---|---|
| `POST /director/route` | Preview which Ollama specialist models the router picks (`theme`, `language`, `video_type`) |
| `POST /director/dialogue` | Generate authentic spoken dialogue only (native + Romanized + English) |
| `POST /director/lyrics` | Generate Suno-ready & LTX-2.5-ready song lyrics (`suno_style_prompt`, `bpm`, `native_lyrics`, `romanized_lyrics`, `sections`) |
| `POST /director/cinematography` | Generate shot list & camera/choreography notes only |
| `POST /director/storyboard` | Fast 1-pass multi-LLM storyboard + screenplay + lyrics bundle |
| `POST /director/llm` | Direct call to any installed Ollama model (`prompt`, `model`, `system_prompt`, `json_mode`, `temperature`) |

---

## 5. Open-Source Local GPU Image Generation & Multi-Ref Editing

### `POST /images/edit` (`multipart/form-data` → returns `image/png`)
Generate character turnaround sheets (0 reference images) or multi-reference character-consistent scene keyframes (1+ reference images) on the local RTX 5090.
- **Form Fields:**
  - `prompt` (required, string)
  - `model`: `flux` (`FLUX.2-klein-4B`, default) | `qwen` (`Qwen-Image-Edit-2511`) | `omnigen2` (`OmniGen2`) | `zimage` (`Z-Image-Turbo`)
  - `width`: `1536` (`long` 16:9) or `1024` (`short` 9:16)
  - `height`: `1024` (`long` 16:9) or `1536` (`short` 9:16)
  - `seed`: integer (default `42`)
  - `negative_prompt`: string (optional)
  - `images`: repeatable file upload (`char_01_sheet.png`, `char_02_sheet.png`, `prev_keyframe.png`)
- **Response (`200`):** Binary `image/png`.

---

## 6. LTX-2.5 / Wan2.1 Video Generation Jobs (Async Queue)

> Automatically retains the latest **20 finished jobs** on disk (`MAX_RETAINED_JOBS=20`) and cleans up older artifacts. Max duration: **12 seconds** (`289` frames @ 24fps).
> Formats: **Long (`16:9`)** = `width=1920, height=1088`; **Short (`9:16`)** = `width=1088, height=1920`.

### `POST /jobs` (`application/json` → `202 Accepted`)
Text-to-video job (`model`, `prompt`, `negative_prompt`, `duration` 1..12, `style`, `width`, `height`, `seed`, `disable_audio`).

### `POST /jobs/image` (`multipart/form-data` → `202 Accepted`)
Image-to-video job anchored on a keyframe (`image` file, `prompt`, `style`, `duration` 1..12, `image_strength` 0.1..1.0, `width`, `height`, `seed`, `disable_audio`).

### `POST /jobs/audio` (`multipart/form-data` → `202 Accepted`)
Audio-to-video job for music beat-sync or speech lip-sync (`audio` file, optional `image` file, `prompt`, `negative_prompt`, `style`, `duration` 1..12, `audio_start_time`, `width`, `height`, `seed`).

### `GET /jobs`
List recent jobs sorted newest-first.

### `GET /jobs/{job_id}`
Poll job status (`queued | running | completed | failed`), `generation_time_sec`, `download_url`, and `error`.

### `GET /jobs/{job_id}/download`
Download the rendered `video/mp4` once `status == "completed"`.
