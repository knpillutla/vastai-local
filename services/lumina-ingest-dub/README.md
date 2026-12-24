# Lumina Audio/Video Ingest, Auto-Script & Lip-Sync Dubbing Service (`lumina-ingest-dub`)

Standalone microservice (port `8784`) for:
- Uploading raw audio (`.mp3`, `.wav`, `.m4a`) or video (`.mp4`, `.mov`, `.webm`)
- Automatic transcription & scene-by-scene storyboard script generation via Gemini 2.5 Flash
- Exporting the generated script directly into any of Lumina's 22 production studios
- Multi-language video/audio dubbing (`edge-tts` + FFmpeg BGM preservation) with optional GPU Lip-Sync dispatch
