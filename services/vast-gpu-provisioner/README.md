# vast-gpu-provisioner

100% self-contained **Vast.ai GPU Cloud Provisioning Adapter** (port `8768`).

Can be extracted directly into its own standalone Git repository and built with `docker build -t vast-gpu-provisioner .` with zero external dependencies.

## Contents
- `Dockerfile` — Self-contained Python 3.12 + OpenSSH image
- `requirements.txt` — Service Python dependencies
- `app.py` — FastAPI HTTP adapter implementing the Lumina GPU Provider contract:
  - `GET /health`
  - `GET /workers`
  - `POST /provision` (idempotent)
  - `GET /provision/{provision_job_id}`
  - `POST /destroy`
  - `POST /heartbeat`
- `scripts/` — All Vast.ai provisioning, R2 sync, API deployment, and warm LTX-2.5 daemon scripts
- `api/` — Remote GPU worker FastAPI server (`server.py`, `llm_router.py`, `requirements.txt`)
