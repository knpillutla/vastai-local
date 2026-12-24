# Lumina Hybrid Multi-Model Video Router (`lumina-video-router`)

Standalone microservice (port `8786`) providing:
- Multi-model video provider registry (`vast_ltx`, `veo3`, `kling2`, `runway_gen4`, `hailuo`)
- Org-level routing policies (`budget`, `balanced`, `cinema_max`)
- Per-shot smart routing (`POST /route-shot`) + Start-Frame → End-Frame keyframe interpolation plans
