# lumina-gpu-provisioner

Cloud-agnostic **Multi-Cloud GPU Provisioning Orchestrator** (port `8767`).

Routes provisioning requests across pluggable cloud adapter containers (`vast-gpu-provisioner`, and future `azure-gpu-provisioner`, `aws-gpu-provisioner`) with:
- Idempotent `POST /provision` (deduplicates concurrent requests by `idempotency_key` or role)
- Automatic failover across configured providers (`GPU_PROVIDERS`)
- Centralized inactivity auto-destroy reaper (`idle_destroy_minutes`, default 10 min)
- Zero cloud SDKs or cloud credentials inside this container

## Environment Variables
- `ORCHESTRATOR_PORT` (default `8767`)
- `GPU_PROVIDERS` (default `vast=http://vast-gpu-provisioner:8768`, comma-separated `name=url` in priority order)
- `STORY_WORKER_URL` (default `http://lumina-story-worker:8766`)
- `CONFIG_PATH` (default `/app/config.toml`)
