# Lumina Studio — Production Go-Live Deployment Guide

## 1. Prerequisites
- Linux server (Ubuntu 22.04+, 8+ vCPU, 16–32 GB RAM, 200 GB NVMe) with Docker & Docker Compose v2, **or** a Kubernetes cluster using [lumina-platform.yaml](file:///c:/neel-1/projects/vast-ai-setup/infra/k8s/lumina-platform.yaml).
- A registered domain pointing 4 A-records (`studio`, `room`, `portal`, `api`) to your server IP.

## 2. Configure Secrets
1. Copy `.env.production.example` to `.env` and fill in your real keys (Stripe Live, PayPal Live, Gemini, Vast.ai, Cloudflare R2, Amazon Associate Tag, and `AUTH_JWT_SECRET`).
2. Update `yourdomain.com` in [infra/caddy/Caddyfile](file:///c:/neel-1/projects/vast-ai-setup/infra/caddy/Caddyfile).

## 3. Launch All 27 Microservices + PostgreSQL
```bash
docker compose up -d --build
```

## 4. Verify Health & Run E2E Suite
```bash
python tests/test_platform_e2e.py
```
Expected: **`30 PASSED, 0 FAILED`** and **`27/27 healthy`** at `https://api.yourdomain.com/status`.

## 5. Public Entrypoints
- **Public SaaS Landing & Signup:** `https://studio.yourdomain.com/welcome`
- **Creator Studio Workspace:** `https://studio.yourdomain.com/`
- **Mobile Quick-Capture PWA:** `https://studio.yourdomain.com/mobile`
- **Lumina Room AI Decorator (Desktop & Mobile PWA):** `https://room.yourdomain.com/` & `https://room.yourdomain.com/mobile`
- **Enterprise Multi-Org Analytics Portal:** `https://portal.yourdomain.com/`
- **Public API Gateway & Health Matrix:** `https://api.yourdomain.com/status`
