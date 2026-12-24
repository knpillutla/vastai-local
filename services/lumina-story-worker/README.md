# lumina-story-worker

100% self-contained **Lumina Studio Production Worker** (port `8766`).

Can be extracted directly into its own standalone Git repository and built with `docker build -t lumina-story-worker .`.

## Responsibilities
- Runs `scripts/create_story.py` (Documentaries, Concerts, Reels/Skits, Web Series, TTS, Suno BGM, GPS Maps, FFmpeg Assembly)
- Calls `lumina-gpu-provisioner` (`GPU_PROVISIONER_URL`) before rendering: holds job in `provisioning_gpu` until GPUs are online and sends periodic heartbeats
- Streams live logs and status over HTTP to `lumina-ui`
