# Lumina Studio — Cost-Reduction, Ephemeral GPU & Idempotency Architecture

> **Decision Record (ADR):** Always **destroy** idle Vast.ai GPU instances and spin up fresh instances on demand, pulling the lean ~80 GB model archive from **Cloudflare R2** (`$0` egress, `~$1.20/mo` storage) over high-speed low/free-ingress links in **~2–4 minutes**. All production metadata, sessions, and historical `MAX` ETA/cost benchmarks live in **PostgreSQL 17** (`lumina-postgres`), making every workflow stage 100% async, crash-safe, and idempotent.

---

## 0. Why We Made These Decisions (Real Problems Solved & Trade-Offs)

| Decision | Problem We Experienced | Why This Choice Won |
| :--- | :--- | :--- |
| **Destroy on Idle + Cloudflare R2 (`~$1.20/mo`, `$0` egress)** | Spot instances got outbid 3× (charging storage + re-download bandwidth each time); paused instances still charge disk storage and can get stuck in `scheduling` state when restarting; Hugging Face CDN throttled 80 GB downloads to 15–30+ min even on fast links. | R2 costs `~$1.20/mo` total with `$0` egress and saturates datacenter links via 16-stream `rclone` (~2–3 min for 80 GB ≈ `$0.03` GPU time). Destroying when idle guarantees **`$0` Vast.ai idle cost** and zero stale/evicted host risk. |
| **On-Demand Default (`max_dph`, `min_inet_down`, `max_inet_down_cost`)** | Cheap spot bids were repeatedly outbid mid-download/mid-render, burning balance on wasted downloads and partial boots. | On-Demand hosts (`~$0.60–$0.72/hr`) cannot be outbid mid-render; showing `DL$/TB` and `80GB$` in the offer table lets us balance `$/hr` vs. ingress cost instead of overpaying `$0.95+/hr` just to save `$0.05` on bandwidth. |
| **Lean 3-Model Archive (~80 GB Only)** | Pulling unused Ollama LLMs, Qwen-Image-Edit, and extra LoRAs bloated disk requirements to 320 GB and doubled boot times. | Keeping only `LTX-2.5` distilled + `FLUX.2-klein-4B` + `Z-Image-Turbo` fits comfortably in `160 GB` disk and cuts boot pull time in half. |
| **Warm In-Memory `ltx_daemon.py` (`ltx_daemon_warm=true`)** | Cold-spawning `run_ltx25.sh` reloaded ~35 GB from disk on every single 5–6s clip (`4m 35s–5m 53s` per shot). | Keeping `DistilledPipeline` hot in RTX 5090 VRAM eliminates ~45s–4m of reload overhead per shot, cutting a 45-shot documentary by ~30–60+ minutes. |
| **Test Mode (`fal.ai` 8x Parallel) vs. Prod Mode (`Gemini 3.1 Flash`)** | Local Z-Image cold-loaded 25.9 GB (~4 min first image) and `gemini-3-pro-image` (`$0.14–$0.24/img`) burned API credits quickly on 30–50 shot documentaries. | `fal.ai Z-Image-Turbo` (`$0.008/img`, 8-way parallel) renders 30–50 draft images in seconds with zero GPU VRAM swap; `Gemini 3.1 Flash Image` (`$0.039/img`) gives 4–5× cheaper photorealism in Prod Mode with automatic `fal.ai` fallback. |
| **Fail-Fast Pre-Production Guard** | When Gemini returned `HTTP 402 Payment Required`, the pipeline silently fell back to generic placeholder scenes (`Opening Setup` / `Inciting Moment`) and wasted Suno + GPU credits rendering them. | Aborting immediately with a clear billing/API error guarantees zero wasted GPU or Suno spend on broken storyboards. |
| **PostgreSQL 17 Single Source of Truth + Decoupled Worker** | Restarting `lumina-ui` wiped in-memory `_ACTIVE_JOBS` (hiding running jobs), scanning 257+ files on Windows Docker mount took 3.6s per Dashboard load, and multi-user SaaS requires persistent sessions, channels, and history. | `lumina-postgres` serves `/api/dashboard` in ~220ms (16× faster), tracks 30-day `user_sessions`, persists `stage_timing_history` (`MAX` ETAs & cost benchmarks), and `lumina-ui` auto-rehydrates running jobs from `lumina-story-worker` across restarts/refreshes. |
| **Per-Stage Idempotency + Ephemeral Resume** | Destroying/re-provisioning a GPU or switching image models mid-production previously risked losing completed work or re-running Pre-Production/TTS/BGM. | Every completed artifact is persisted on disk and indexed in Postgres; destroying a GPU mid-render and resuming on a fresh R2-booted RTX 5090 picks up at the exact next incomplete shot. |

---

## 1. Cost-Reduction Architecture (Vast.ai + Cloudflare R2)

### Decision: Ephemeral Destroy-on-Idle + Cloudflare R2 Model Archive
Instead of leaving Vast.ai RTX 5090 instances paused overnight (paying recurring disk storage and risking host eviction) or re-downloading ~80 GB slowly from Hugging Face on every boot:

1. **Single Lean Model Archive (~80 GB) in Cloudflare R2 (`r2://lumina-models/models`):**
   - Contains **only** the 3 active production models:
     - `ltx-2.5/` (distilled 22B transformer, Gemma4-12B text encoder, video/audio VAE, spatial upscaler, distilled LoRA)
     - `flux2-klein-4b/` (local reference-preserving image edit)
     - `z-image-turbo/` (local fast still generation)
   - **Idle Storage Cost:** `80 GB × $0.015/GB/mo` ≈ **`$1.20/month`** (`$0.0016/hr`).
   - **Egress Cost:** **`$0.00`** (Cloudflare R2 has zero egress fees).
2. **Vast.ai Offer Filtering (`config.toml` `[env.prod.search]` & `scripts/vast_client.py`):**
   - Filters verified On-Demand RTX 5090 hosts by `max_dph`, `min_inet_down_mbps`, and `max_inet_down_cost_per_tb` (`0.0` for strictly free ingress, or `<= 0.5–2.0` when cheaper `$/hr` hosts beat `$0.95/hr` free-ingress hosts on total 1-hour cost).
   - Offer table (`scripts/create_instance.py`) explicitly displays **`Down(Mb)`**, **`~MB/s`**, **`~80GB`** (estimated pull time), **`DL$/TB`**, and **`80GB$`** (exact ingress cost for the 80 GB pull).
3. **16-Stream Parallel R2 Boot Pull (`scripts/remote_setup_prod.sh` + `scripts/setup_worker_bg.py`):**
   - Uses `rclone copy --transfers=16 --checkers=16 --multi-thread-streams=8 --multi-thread-cutoff=64M --fast-list`.
   - Automatically verifies core LTX-2.5 weights and skips Hugging Face downloads completely once present (with automatic Hugging Face fallback if R2 is empty or any file is missing).
4. **Warm In-Memory LTX-2.5 Daemon (`scripts/ltx_daemon.py`):**
   - Keeps LTX-2.5 hot in RTX 5090 VRAM on `127.0.0.1:8085` (`"ltx_daemon_warm": true`), eliminating the ~45s–4m cold-load per shot.
5. **Per-Second Multi-GPU Scaling (1–4× RTX 5090):**
   - Because Vast.ai bills per second, **4× RTX 5090s for 15 minutes** costs the **same `~$0.65`** as **1× RTX 5090 for 60 minutes** — cutting render wall-clock time by 4×.
6. **2-Tier Idle Watchdog:**
   - `scripts/idle_watchdog.sh` auto-pauses an instance after **1 hour** of inactivity.
   - `studio/app.py` (`_paused_instance_reaper_loop`) auto-destroys any instance paused for **> 8 hours**.
   - Best practice: run `.\vast.bat prod destroy` whenever done for the day so idle cost is `$0` on Vast.ai (`~$1.20/mo` R2 only).

### Expected Boot-to-Ready Timeline (Fresh Instance + R2)

| Phase | 5–7 Gbps Host (`$0/TB`) | 1.8–2.2 Gbps Host (`$0–$0.14`) | Notes |
| :--- | :---: | :---: | :--- |
| Vast.ai container boot & SSH ready | ~30–45s | ~30–45s | Custom Docker image `knpillutla/vast-video-prod:cu128` |
| `rclone` 16-stream pull (~80 GB from R2) | **~2–3 min** | **~5–8 min** | `$0` R2 egress; `~$0.03–$0.08` GPU time |
| `deploy_api.py` + `ltx_daemon.py` warm-load | ~40s | ~40s | API healthy + LTX-2.5 hot in VRAM |
| **Total Fresh Boot-to-Ready** | **~3–4 min** | **~6–9 min** | Ready for immediate 1080p LTX-2.5 rendering |

### Studio Model Cost Controls & CFO Unit Economics (50% True Net Profit)
- **Upfront Credit Deduction + Zero-Refund Policy (`services/lumina-ui/studio/app.py`):**
  - `POST /api/productions/create` computes `(Artifact Provider COGS + 20% Infra/Stripe/Storage Overhead + $0.03) ÷ (1 - 0.50)` and **deducts upfront** (`HTTP 402 Insufficient AI credits` if wallet is underfunded; `$0` Layout-Only skips deduction).
  - Both `Infra/Stripe Overhead %` (default `20%`) and `Target Net Profit Margin %` (default `50%`) are live-configurable by Admins via `POST /api/billing/margin` and the `📊 Revenue & Profit` dashboard tab.
  - **Free Idempotent Resume (`0 cr`):** Resuming a failed/paused run never double-charges. Explicit single-artifact recreation (`POST /api/productions/{prod_id}/regenerate-artifact`) charges upfront per clip using the same loaded-price formula.
- **Smart `≤ 2 min` vs. `> 2 min` Image-Edit Router & Reference Library Reuse (`$0`):**
  - Short productions (`≤ 2 min`) route image edits to cloud (`Gemini` / `FLUX`) for zero GPU boot wait; longer productions (`> 2 min`) and automated E2E tests (`tests/lumina_testing_agent.py`) route to an on-demand 24GB RTX 3090/4090 FLUX worker (`[env.image.search]` in `config.toml`: `min_gpu_ram_gb = 24`, `max_dph = 0.38`, `min_inet_down_mbps = 500`, `min_cuda_version = 12.0`).
  - Characters and environments found in the Reference Library are auto-reused at `$0` image cost.
- **Universal 2×2 Environment Collage Slicing & Smart `chain_frames`:**
  - All 360° environment set sheets are cropped to single-angle plates (`_crop_env_angle_quadrant`) across every image backend (Gemini, FLUX, Qwen, OpenAI), and `char_*_sheet.png` turnaround sheets are hard-blocked from entering video clips.
  - Frame chaining (`chain_frames`) automatically turns OFF for non-full-motion modes and scenic/BGM/relaxation genres, staying ON only for narrative/character continuity.
- **3-Hour Living Motion Loop Broadcast (`--loop-broadcast-sec`):** Relaxation & Calm caps LTX-2.5 to 4 hero motion clips and loops them seamlessly with Suno BGM via FFmpeg stream-copy (`$0` extra GPU cost for 15m / 30m / 1hr / 3hr broadcasts).
- **`Test Mode` (Default Draft):** `fal.ai Z-Image-Turbo` (`$0.008/img`, 8-way parallel) + `720p` LTX-2.5.
- **`Prod Mode` (Final Quality):** `Gemini 3.1 Flash Image` (`$0.039/img`, ~4–5× cheaper than Gemini Pro Image, automatic `fal.ai` fallback on error) + `1080p` LTX-2.5.
- **Fail-Fast Pre-Production Guard (`scripts/create_story.py`):** If LLM storyboard generation fails (e.g., `HTTP 402 Payment Required`), Pre-Production aborts immediately instead of falling back to generic placeholder scenes and wasting Suno/GPU credits.

---

## 2. End-to-End Idempotency & Multi-User SaaS Persistence

### Decoupled 3-Container Architecture (`docker-compose.yml`)
1. **`lumina-postgres` (`postgres:17-alpine`, port `5433:5432`, volume `lumina_pgdata`):**
   - Single source of truth for multi-user SaaS metadata:
     - `users`, `user_sessions` (cookie-backed 30-day sessions), `channels`
     - `productions`, `artifacts` (`storage_backend='local'`, Azure Blob / S3 ready)
     - `jobs`, `publish_records`, `media_studio_items`
     - `stage_timing_history` (per-type, mode, model, artifact-count **`MAX`** ETA & cost benchmarks)
2. **`lumina-story-worker` (`:8766`):**
   - Runs all long-running pipelines (`create_story.py`, Gemini LLM, Suno BGM, TTS, 8-way parallel `fal.ai` images, Vast.ai GPU video jobs, FFmpeg assembly) asynchronously in the background.
   - Writes `.pending_gpu_job.json` for crash/restart recovery.
3. **`lumina-ui` (`:8765`):**
   - Lightweight, stateless FastAPI + SPA control plane.
   - Automatically re-hydrates active jobs from `lumina-story-worker` (`_sync_running_worker_jobs`) after any UI restart or browser refresh.
   - Navigating between screens or closing the browser never interrupts Pre-Production, image generation, video rendering, or multi-language dubbing.

### Stage-Level Idempotency & Safe Re-Runs
Every pipeline stage checks for existing non-empty artifacts before executing:
- **Pre-Production:** Reuses `storyboard.json` & `youtube_packaging*.txt`.
- **Suno / BGM:** Reuses `bgm.mp3` / `song.mp3` (plus pooled genre cache).
- **TTS / Voices:** Reuses `scene_*_narration*.mp3` / `scene_*_dialogue*.mp3`.
- **Visual Assets:** Skips existing `scene_*_keyframe*.png` (8-way parallel on `fal.ai` for missing frames).
- **Video Render:** Skips existing `scene_*.mp4` / `scene_*_shot_*.mp4` and resumes directly from the next incomplete shot on a freshly provisioned Vast.ai instance.
- **Mid-Production Model Switching:** Click **Stop** → **Clear All Images / Videos** (stage toolbar; automatically preserves any **`✅ Approved`** clips!) → **⚙ Settings** (updates PostgreSQL + `run_settings.json`) → **Resume**.
- **Hierarchical User Slots (`1.0.1` / `1.1.0` / `0.1.0`) & `🚫 Do Not Recreate` Tombstones (`production_overrides.json`):** User-uploaded images, videos, and audio clips live in zero-padded sequential slots (`slot_SS_BB_TT_custom.*`) that are never overwritten on Resume and stitch in exact mathematical order during Assembly. Deleted AI scenes marked `Do Not Recreate` are skipped at `$0` GPU/API cost on Resume.
- **Zero-GPU Fast-Track & Modular AI Stages:** Unchecking `Video Motion` (`--skip-video`), selecting `Layout Only ($0)`, using `$0 GPU` output modes (`static_slideshow`, `static_vfx`, `static_vfx_lyrics`, `audio_lyrics`), or choosing Fast Cloud Motion (`fal_kling`, `fal_veo3`, `fal_hailuo`, `fal_seedance`) skips Vast.ai GPU provisioning completely (`$0` idle GPU spend).
- **Live GPU Telemetry & 429 Self-Healing:** `.\vast.bat prod status` reports live SSH `nvidia-smi` telemetry (Util%, VRAM, Temp, Power) + `/health` status; `vast_client.py` retries `HTTP 429/502-504` with `retry_after` backoff; the idle reaper honors a 10-minute grace window from `created_at` so manually provisioned GPUs are never prematurely reaped.

---

## 3. Operational Runbook

```powershell
# 1. One-time: Archive ~80 GB models from a running prod instance to Cloudflare R2
.\sync_models_to_r2.bat

# 2. Provision fresh RTX 5090 worker(s) (automatically pulls from R2 in ~2-4 min)
.\vast.bat prod provision --workers 1
.\check_provision_status.bat

# 3. Deploy API + warm LTX-2.5 daemon
.\vast.bat prod deploy --workers 1

# 4. Always destroy when idle ($0 Vast.ai cost; ~$1.20/mo R2 only)
.\vast.bat prod destroy
```
