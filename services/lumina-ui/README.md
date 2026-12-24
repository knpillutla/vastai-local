# lumina-ui

100% self-contained **Lumina Studio Web UI & Control Plane** (port `8765`).

Can be extracted directly into its own standalone Git repository and built with `docker build -t lumina-ui .`.

## Responsibilities
- Multi-tenant SaaS UI (Organizations, RBAC Roles, Culture/Language Presets, Ask Lumina Copilot, Timeline Studio, Live Workflow)
- Dispatches production jobs to `lumina-story-worker` (`STORY_WORKER_URL`)
- Backed by PostgreSQL (`DATABASE_URL`)
