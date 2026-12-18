# Vast.ai AI Cinema Studio — CLI & REST API Examples

Copy-pasteable examples covering every content type, visual style, recurring web-series cast workflow, standalone image/folder animation, and REST API endpoint.

---

## 1. Instance Lifecycle, Monitoring & Deployment

```powershell
# Build & push the latest prod Docker image to Docker Hub
.\build_image.bat --env prod

# Provision a fresh RTX 5090 prod instance (auto-starts Ollama + REST API + 1h idle watchdog)
.\vast.bat prod up

# Check active Vast.ai instances & public API URL
.\status.bat

# Push updated api/ & scripts/ to a running instance over SSH (no Docker rebuild, ~18s)
.\deploy_api.bat --env prod

# Live GPU utilization, VRAM, loaded Ollama models, running processes & API queue
.\gpu_status.bat
.\gpu_status.bat --watch 5

# Immediately cancel any stuck/running GPU job and free VRAM
.\stop_gpu.bat

# Destroy prod instance when done (stops billing completely)
.\vast.bat prod destroy
```

---

## 2. Quick Reference — Content Types & Visual Styles

| Parameter | Supported Values |
|---|---|
| `--type` (`video_type`) | `skit`, `shortfilm`, `episode`, `movie`, `music_video`, `dance`, `concert`, `jam_session`, `devotional`, `mythology`, `commercial` |
| `--style` | `realistic`, `imax_cinema`, `mythological_realism`, `tollywood_cinema`, `psytrance_concert`, `anime`, `cartoon`, `3d_pixar`, `claymation`, `watercolor`, `cyberpunk_scifi`, `noir`, `product_commercial`, `none` |
| `--format` | `long` (16:9 widescreen — default) or `short` (9:16 vertical Shorts/Reels) |
| `--resolution` | `720p` (default, ~2.5× faster) or `1080p` |
| `--image-backend` | `zimage` (fast T2I for 3-view sheets / `--no-chars`), `flux`, `qwen`, `omnigen2`, `gemini`, `openai`, `auto` |
| `--edit-backend-image` | `flux` (default, ~15–19s/img), `qwen` (4-bit NF4 + negative prompts), `omnigen2`, `gemini`, `openai` |
| `--llm-backend` / `--llm-model` | Default `auto` (Gemini API, ~4s) · Local Ollama: `--llm-model gemma4:26b` or `--llm-model qwen3:30b` |

---

## 3. `create_story.bat` — CLI Recipes by Genre & Style

### A. Viral 25-Second Telugu / Hindi Rom-Com Skit (YouTube Shorts)
```powershell
# Step 1: Preview storyboard + 3-view character sheets + Scene 1 keyframe (~60s)
.\create_story.bat --format short --resolution 720p --total-duration 25 --image-backend zimage --edit-backend-image flux --native-script --type skit --language Telugu --keyframes-only --theme "Funny romantic skit between husband and wife over filter coffee"

# Step 2: Render all scenes (auto-chains continuing frames + color-matches white balance + stitches final_story.mp4)
.\create_story.bat --storyboard-file "C:\Users\Krishna Pillutla\Downloads\vast-stories\<story_folder>\storyboard.json"

# Optional: Mix one continuous Suno/instrumental track softly underneath + upscale final cut to 1080p
.\create_story.bat --storyboard-file "C:\Users\Krishna Pillutla\Downloads\vast-stories\<story_folder>\storyboard.json" --bgm "C:\music\soft_romcom_guitar.mp3" --bgm-volume 0.15 --upscale 1080p
```

**Hindi version (local Ollama LLM, \$0 external API cost):**
```powershell
.\create_story.bat --format short --resolution 720p --total-duration 25 --llm-model gemma4:26b --image-backend zimage --edit-backend-image flux --native-script --type skit --language Hindi --theme "Funny flirty romantic skit between husband and wife in Delhi metro"
```

---

### B. Multi-Episode Web Series (Same Recurring Characters Across Episodes)
```powershell
# Episode 1 (generates recurring 3-view character turnaround sheets)
.\create_story.bat --format short --resolution 720p --total-duration 25 --image-backend zimage --edit-backend-image flux --native-script --type skit --language Telugu --theme "Episode 1: Husband boasts about making degree filter coffee for his wife"

# Episode 2 (reuses Episode 1's exact cast names, descriptions & character sheets via --cast-dir)
.\create_story.bat --cast-dir "C:\Users\Krishna Pillutla\Downloads\vast-stories\<episode_1_folder>" --format short --resolution 720p --total-duration 25 --edit-backend-image flux --native-script --type skit --language Telugu --theme "Episode 2: Husband forgets wedding anniversary and tries to flirt his way out"

# Alternative: Mix & match individual character sheet files with --char
.\create_story.bat --char "Lavanya=C:\cast\char_01_lavanya_sheet.png" --char "Tarun=C:\cast\char_02_tarun_sheet.png" --format short --resolution 720p --total-duration 25 --edit-backend-image flux --native-script --type skit --language Telugu --theme "Episode 3: Late-night ice cream craving debate"
```

---

### C. Anime Series (`--style anime`)
```powershell
# Episode 1 (2D cel-shaded Japanese anime character sheets & keyframes)
.\create_story.bat --style anime --type episode --format long --resolution 720p --image-backend zimage --edit-backend-image flux --language Japanese --native-script --keyframes-only --theme "Episode 1: A young samurai girl discovers a glowing spirit fox at a rain-soaked Kyoto shrine"

# Episode 2 (same recurring anime cast)
.\create_story.bat --cast-dir "C:\Users\Krishna Pillutla\Downloads\vast-stories\<anime_ep1_folder>" --style anime --type episode --format long --resolution 720p --edit-backend-image flux --language Japanese --native-script --keyframes-only --theme "Episode 2: Training under cherry blossoms at dawn"
```

---

### D. Mythological Realism (`--style mythological_realism`)
```powershell
.\create_story.bat --style mythological_realism --type mythology --format long --resolution 720p --image-backend zimage --edit-backend-image flux --language Telugu --native-script --keyframes-only --theme "Lord Shiva performing fierce Tandav on Mount Kailash amid swirling ash, volumetric god-rays, and firelight"
```

---

### E. Devotional / Spiritual Mythological Music Video (`--type devotional`)
```powershell
.\create_story.bat --type devotional --style mythological_realism --format long --resolution 720p --image-backend zimage --edit-backend-image flux --audio "C:\music\shiva_stotram.mp3" --theme "Sacred devotional Shiva Tandava Stotram music video at an ancient Himalayan stone temple glowing with brass diyas and incense smoke"
```

---

### F. Psytrance / Live Concert (`--type concert --style psytrance_concert`)
```powershell
.\create_story.bat --type concert --style psytrance_concert --format long --resolution 720p --image-backend zimage --edit-backend-image flux --audio "C:\music\psytrance_set.mp3" --theme "Electrifying night psytrance music festival with neon laser beams, holographic mandala stage visuals, DJ performer, and cheering crowd"
```

---

### G. Studio / Acoustic Jam Session (`--type jam_session`)
```powershell
.\create_story.bat --type jam_session --style realistic --format long --resolution 720p --image-backend zimage --edit-backend-image flux --audio "C:\music\acoustic_jam.mp3" --theme "Soulful late-night acoustic guitar, bamboo flute, and tabla jam session in a warm candlelit recording studio"
```

---

### H. Music Video & Dance (`--type music_video` / `--type dance`)
```powershell
# Tollywood-style music video synced to Suno MP3
.\create_story.bat --type music_video --style tollywood_cinema --format short --resolution 720p --image-backend zimage --edit-backend-image flux --audio "C:\music\telugu_beat.mp3" --theme "Vibrant festive Telugu celebration dance sequence on a decorated rooftop at sunset"

# Pure dance choreography (no spoken dialogue)
.\create_story.bat --type dance --style realistic --format short --resolution 720p --image-backend zimage --edit-backend-image flux --audio "C:\music\bharatanatyam_fusion.mp3" --theme "Graceful classical Bharatanatyam fusion dance in an ancient sunlit courtyard"
```

---

### I. Other Visual Styles (3D Pixar, Cartoon, Claymation, Watercolor, Cyberpunk, Noir, Commercial)
```powershell
# 3D Pixar animated short
.\create_story.bat --style 3d_pixar --type shortfilm --format long --resolution 720p --image-backend zimage --edit-backend-image flux --theme "A tiny curious robot discovers a blooming sunflower in an abandoned greenhouse"

# Cyberpunk Sci-Fi
.\create_story.bat --style cyberpunk_scifi --type shortfilm --format long --resolution 720p --image-backend zimage --edit-backend-image flux --theme "A cybernetic courier races through rain-slicked neon Neo-Tokyo alleys"

# Watercolor Storybook
.\create_story.bat --style watercolor --type shortfilm --format long --resolution 720p --image-backend zimage --edit-backend-image flux --theme "A young girl sails a paper boat down a magical moonlit river"

# Luxury Product Commercial (prompt-only with zimage, no character sheets)
.\create_story.bat --style product_commercial --type commercial --format short --resolution 720p --image-backend zimage --no-chars --theme "Macro slow-motion luxury espresso pour into a crystal glass with golden crema"
```

---

## 4. `generate_image.bat` — Standalone Images & Folder-to-Video Animation

Default aspect ratio is **landscape `long` (1536×1024)**; pass `--format short` for 9:16 portrait (1024×1536) or `--format square` (1024×1024).

```powershell
# 1. Generate a standalone landscape image with zimage (no storyboard, no LLM)
.\generate_image.bat --prompt "Epic ancient Himalayan temple at dawn with glowing brass oil lamps and volumetric god-rays, IMAX 65mm photograph"

# 2. Generate 3 vertical 9:16 variations at once
.\generate_image.bat --format short --count 3 --prompt "2D cel-shaded Japanese anime heroine standing on a Tokyo train platform at sunset, Makoto Shinkai style"

# 3. Generate an image, inspect it first, then press [y/N] to animate with LTX-2.5
.\generate_image.bat --ask-video --duration 6 --resolution 720p --prompt "Attractive Telugu couple smiling warmly over filter coffee on a sunlit balcony, 50mm DSLR"

# 4. Generate image + immediately animate with LTX-2.5 in one command
.\generate_image.bat --format short --video --duration 6 --resolution 720p --prompt "Stylized Pixar 3D baby dragon sneezing tiny sparks" --video-prompt "The cute baby dragon inhales, sneezes tiny glowing sparks, and giggles happily"

# 5. Animate ALL existing images in a folder with LTX-2.5 (auto-detects portrait vs landscape, skips existing MP4s)
.\generate_image.bat --image-folder "C:\Users\Krishna Pillutla\Downloads\vast-images" --prompt "Slow cinematic dolly push-in, gentle breeze moving hair and foliage, realistic natural motion" --duration 6 --resolution 720p

# 6. Animate ONE specific image (or glob pattern) in a folder
.\generate_image.bat --image-folder "C:\Users\Krishna Pillutla\Downloads\vast-images" --image-name "hero_shot.png" --prompt "Subtle dramatic camera arc, flickering firelight and rising embers" --duration 7 --resolution 720p
```

---

## 5. REST API Sample URLs & `curl` / PowerShell Calls

Replace `$BASE` with your active Vast.ai public API URL (run `.\status.bat` to see it, e.g. `http://47.203.160.48:52011`). Swagger interactive docs are always available at **`$BASE/docs`**.

```powershell
$BASE = "http://<VAST_PUBLIC_IP>:<PORT>"
```

### A. Health, Styles & Instant GPU Cancel
```powershell
# Health & active GPU worker count
Invoke-RestMethod "$BASE/health"

# List all supported video models, image models, 11 video types, and 14 visual styles
Invoke-RestMethod "$BASE/styles"

# Cancel any active GPU job & free VRAM immediately
Invoke-RestMethod -Method Post "$BASE/gpu/cancel"
```

---

### B. Direct Video Generation (`POST /jobs`, `/jobs/image`, `/jobs/audio`)

**1. Text-to-Video (`POST /jobs`):**
```powershell
$job = Invoke-RestMethod -Method Post "$BASE/jobs" -ContentType "application/json" -Body (@{
    model      = "ltx-2.5"
    style      = "mythological_realism"
    format     = "long"
    resolution = "720p"
    duration   = 6
    prompt     = "Lord Shiva performing fierce Tandav on Mount Kailash, swirling ash, volumetric god-rays, deep temple drums"
} | ConvertTo-Json)
$job

# Poll status until status == "completed"
Invoke-RestMethod "$BASE/jobs/$($job.job_id)"

# Download finished MP4
Invoke-WebRequest "$BASE/jobs/$($job.job_id)/download" -OutFile "output.mp4"
```

**2. Image-to-Video (`POST /jobs/image`):**
```bash
curl -X POST "$BASE/jobs/image" \
  -F "model=ltx-2.5" \
  -F "style=none" \
  -F "format=short" \
  -F "resolution=720p" \
  -F "duration=6" \
  -F "image_strength=1.0" \
  -F "prompt=She smiles warmly and takes a slow sip of filter coffee, natural morning balcony breeze" \
  -F "image=@scene_01_keyframe.png"
```

**3. Audio-to-Video / Beat & Lip-Sync (`POST /jobs/audio`):**
```bash
curl -X POST "$BASE/jobs/audio" \
  -F "style=psytrance_concert" \
  -F "format=long" \
  -F "resolution=720p" \
  -F "duration=8" \
  -F "audio_start_time=0.0" \
  -F "prompt=DJ raising hands in front of colossal neon laser stage, synced to the beat" \
  -F "audio=@psytrance_track.mp3" \
  -F "image=@stage_keyframe.png"
```

---

### C. Local GPU Image Generation & Multi-Reference Editing (`POST /images/edit`)
```bash
# Pure Text-to-Image with Z-Image-Turbo
curl -X POST "$BASE/images/edit" \
  -F "model=zimage" \
  -F "width=1536" \
  -F "height=1024" \
  -F "prompt=2D cel-shaded anime samurai standing under glowing cherry blossoms at dusk, Makoto Shinkai quality" \
  -o anime_still.png

# Multi-Reference Character-Consistent Edit with FLUX.2-klein-4B (or model=qwen for negative prompting)
curl -X POST "$BASE/images/edit" \
  -F "model=flux" \
  -F "width=1024" \
  -F "height=1536" \
  -F "prompt=Reference Image 1 is Lavanya. Reference Image 2 is Tarun. Both smiling warmly over filter coffee on a sunlit balcony." \
  -F "images=@char_01_lavanya_sheet.png" \
  -F "images=@char_02_tarun_sheet.png" \
  -o scene_01_keyframe.png
```

---

### D. Director Multi-LLM Endpoints (`/director/*`)
```powershell
# List installed local Ollama models
Invoke-RestMethod "$BASE/director/models"

# Generate full storyboard + screenplay + native Telugu dialogue (with recurring cast lock)
Invoke-RestMethod -Method Post "$BASE/director/storyboard" -ContentType "application/json" -Body (@{
    theme          = "Funny romantic skit over filter coffee"
    video_type     = "skit"
    style          = "realistic"
    language       = "Telugu"
    video_format   = "short"
    total_duration = 25
    native_script  = $true
    model          = "gemma4:26b"
    cast           = @(
        @{ name = "Lavanya"; description = "26yo South Indian Telugu woman, warm honey skin, wavy black hair" },
        @{ name = "Tarun";   description = "28yo South Indian Telugu man, light stubble, athletic build" }
    )
} | ConvertTo-Json -Depth 5)

# Generate Suno-ready lyrics (native + Romanized + Suno style tags)
Invoke-RestMethod -Method Post "$BASE/director/lyrics" -ContentType "application/json" -Body (@{
    theme        = "Devotional Shiva Tandava cosmic energy"
    language     = "Telugu"
    genre        = "devotional psytrance fusion"
    mood         = "fierce"
    bpm          = 138
    duration_sec = 60
} | ConvertTo-Json)
```

---

### E. 4-Stage Cinema Studio Pipeline (`/studio/*`)

**1. One-Click Pre-Production (`POST /studio/produce`, for ≤ 4 min shorts, music videos, concerts, devotionals):**
```powershell
Invoke-RestMethod -Method Post "$BASE/studio/produce" -ContentType "application/json" -Body (@{
    theme          = "Sacred devotional Shiva Tandava music video at an ancient Himalayan temple"
    video_type     = "devotional"
    genre          = "devotional mythological"
    style          = "mythological_realism"
    language       = "Telugu"
    video_format   = "long"
    total_duration = 60
    native_script  = $true
} | ConvertTo-Json)
```

**2. Step-by-Step Control (`/studio/concept` → `/studio/screenplay` → `/studio/cinematography` → `/studio/storyboard`):**
```powershell
# Stage 1: Concept & Character Bible (anime / mythological / realistic / psytrance_concert)
$s1 = Invoke-RestMethod -Method Post "$BASE/studio/concept" -ContentType "application/json" -Body (@{
    theme        = "A samurai girl and a spirit fox protect a hidden mountain village"
    video_type   = "episode"
    genre        = "fantasy anime"
    style        = "anime"
    language     = "Japanese"
    video_format = "long"
} | ConvertTo-Json)

# Stage 2: Screenplay & Dialogue/Lyrics
$s2 = Invoke-RestMethod -Method Post "$BASE/studio/screenplay" -ContentType "application/json" -Body (@{
    concept       = $s1.concept
    language      = "Japanese"
    video_type    = "episode"
    native_script = $true
} | ConvertTo-Json -Depth 10)

# Stage 3: Cinematography & Shot List
$s3 = Invoke-RestMethod -Method Post "$BASE/studio/cinematography" -ContentType "application/json" -Body (@{
    concept      = $s1.concept
    screenplay   = $s2.screenplay
    video_type   = "episode"
    style        = "anime"
    video_format = "long"
} | ConvertTo-Json -Depth 10)

# Stage 4: Final Render-Ready Storyboard
$s4 = Invoke-RestMethod -Method Post "$BASE/studio/storyboard" -ContentType "application/json" -Body (@{
    concept        = $s1.concept
    screenplay     = $s2.screenplay
    cinematography = $s3.cinematography
    style          = "anime"
    video_format   = "long"
    native_script  = $true
} | ConvertTo-Json -Depth 10)
```

**3. Async Long-Form 30-Min Episodes & 3-Hour Feature Movies (`POST /studio/project`):**
```powershell
# Start async multi-scene project (HTTP 202 Accepted)
$proj = Invoke-RestMethod -Method Post "$BASE/studio/project" -ContentType "application/json" -Body (@{
    theme          = "Epic 30-minute mythological web-series Episode 1: The Awakening of Rudra"
    video_type     = "episode"
    genre          = "mythology"
    style          = "mythological_realism"
    language       = "Telugu"
    video_format   = "long"
    total_duration = 1800
    native_script  = $true
} | ConvertTo-Json)

# Poll progress (returns concept_bible + ready_scenes as each scene completes)
Invoke-RestMethod "$BASE/studio/project/$($proj.project_id)"

# Fetch Scene 1's render-ready storyboard immediately while Scenes 2..N are still generating
Invoke-RestMethod "$BASE/studio/project/$($proj.project_id)/scene/1"
```
