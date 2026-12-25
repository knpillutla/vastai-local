# Lumina Platform — Complete URL & Port Directory (`32` Microservices + PostgreSQL 17)

Quick reference for every live Web App, Mobile PWA, Portal, Public API Gateway, and Microservice endpoint across the Lumina Platform.

---

## 1. User-Facing Web Apps & Installable Mobile PWAs

| App / Experience | Local URL | Production Domain (Caddy) | Description |
|---|---|---|---|
| **Public SaaS Landing & Signup** | http://127.0.0.1:8765/welcome | `https://studio.yourdomain.com/welcome` | Public homepage, 30 Studios showcase, 5-tier pricing & Enterprise plans, Email/Password Signup |
| **Lumina Studio (Main Workspace)** | http://127.0.0.1:8765/ | `https://studio.yourdomain.com/` | Personal Home, All 38 Built-In AI Studios (16 Categories) + Zero-Code AI Studio Tab Builder (`Draft → Test → Approve`, `NEW` badge, Hide/Show tabs), Strict Language & Culture Filtering, Production Pipeline, Timeline Studio, Creator Marketplace, Billing & Revenue/Profit Analytics |
| **Lumina Mobile Quick-Capture PWA** | http://127.0.0.1:8765/mobile | `https://studio.yourdomain.com/mobile` | Phone-native 3-tap camera capture → `$0` GPU enhance → 1-tap publish to Shorts/Reels/TikTok |
| **Lumina Family (Household PWA)** | http://127.0.0.1:8793/ | `https://family.yourdomain.com/` | Bedtime Stories starring your kids, Restore & Animate Old Photos + Grandparent Voice, 1-Tap Memory Movies, Video Greeting Cards |
| **Lumina Business Autopilot PWA** | http://127.0.0.1:8794/ | `https://business.yourdomain.com/` | 1-Tap Daily Promo Reels (`$0` GPU), Memo/URL → 3-in-1 Video Pack (Social + Slack Briefing + FAQ), Weekly Autopilot |
| **Lumina Room AI Decorator (Desktop)** | http://127.0.0.1:8791/ | `https://room.yourdomain.com/` | Upload room photo → strict budget slider → compare AI redesigns → 1-Click Amazon Bundle Cart |
| **Lumina Room AI Decorator (Mobile PWA)** | http://127.0.0.1:8791/mobile | `https://room.yourdomain.com/mobile` | Live phone camera snap → under-budget room makeover → 1-Tap Amazon Bundle Cart |
| **Enterprise Multi-Org Analytics Portal** | http://127.0.0.1:8780/ | `https://portal.yourdomain.com/` | Executive Enterprise → Multi-Org → Recursive Nested Divisions spend & budget rollup |
| **Public API Gateway & 30-Service Health Matrix** | http://127.0.0.1:8080/status | `https://api.yourdomain.com/status` | Live parallel health & latency dashboard for all 30 microservices |

---

## 2. All `30` Microservices — Ports & Health Endpoints

| # | Service | Port | Health / Status URL | Purpose |
|---|---|---|---|---|
| 1 | `lumina-gateway` | `8080` | http://127.0.0.1:8080/api/matrix | Unified Public API Gateway (`/api/v1/*`), Rate Limiter, Idempotency & 30s Self-Healing Watchdog (`/api/self-heal/status`) |
| 2 | `lumina-ui` | `8765` | http://127.0.0.1:8765/api/meta | Main Web UI, BFF Gateway, `/welcome`, `/mobile` |
| 3 | `lumina-story-worker` | `8766` | http://127.0.0.1:8766/health | Async Story, Audio, Visuals, Motion & FFmpeg Assembly Worker |
| 4 | `lumina-gpu-provisioner` | `8767` | http://127.0.0.1:8767/health | Multi-Cloud GPU Orchestrator & 10m Idle Auto-Destroy Reaper |
| 5 | `vast-gpu-provisioner` | `8768` | http://127.0.0.1:8768/health | Isolated Vast.ai GPU Provider Adapter |
| 6 | `lumina-billing` | `8769` | http://127.0.0.1:8769/health | Wallets (USD + AI Credits), Ledger, Cost Matrix, Plans, Promos |
| 7 | `lumina-analytics` | `8770` | http://127.0.0.1:8770/health | Per-Clip Metering, Benchmarks, Hourly/Daily/Weekly Usage |
| 8 | `stripe-payments` | `8771` | http://127.0.0.1:8771/health | Isolated Stripe Checkout & Signed Webhook Adapter |
| 9 | `paypal-payments` | `8772` | http://127.0.0.1:8772/health | Isolated PayPal Orders v2 Adapter |
| 10 | `lumina-brand-voice` | `8773` | http://127.0.0.1:8773/health | Org Brand Kit, 30s Voice Cloning Registry & SFX Library |
| 11 | `lumina-publishing` | `8774` | http://127.0.0.1:8774/health | Multi-Platform Social Scheduler (YouTube, TikTok, Instagram) |
| 12 | `lumina-collab` | `8775` | http://127.0.0.1:8775/health | Shareable Review Links, API Keys, Webhooks & Audit Logs |
| 13 | `lumina-storage` | `8776` | http://127.0.0.1:8776/health | Per-Org BYOS Multi-Cloud Object Storage Orchestrator |
| 14 | `r2-storage` | `8777` | http://127.0.0.1:8777/health | Cloudflare R2 Storage Adapter |
| 15 | `aws-s3-storage` | `8778` | http://127.0.0.1:8778/health | AWS S3 Storage Adapter |
| 16 | `azure-blob-storage` | `8779` | http://127.0.0.1:8779/health | Azure Blob Storage Adapter |
| 17 | `lumina-enterprise-portal` | `8780` | http://127.0.0.1:8780/health | Standalone Enterprise → Multi-Org → Nested Divisions Portal |
| 18 | `lumina-repurposer` | `8781` | http://127.0.0.1:8781/health | 16:9 → 9:16 Shorts Repurposer & OpusClip Long-Form Auto-Clipper |
| 19 | `lumina-notifications` | `8782` | http://127.0.0.1:8782/health | In-App Notification Bell + Slack/Email Alert Channels |
| 20 | `lumina-auth` | `8783` | http://127.0.0.1:8783/health | Email/Password + Signed Token Auth, SAML/OIDC SSO & Team Invites |
| 21 | `lumina-ingest-dub` | `8784` | http://127.0.0.1:8784/health | Audio/Video Upload → Auto-Script & Multi-Language Lip-Sync Dubbing |
| 22 | `lumina-footage-enhancer` | `8785` | http://127.0.0.1:8785/health | Universal Video/Photo/Audio Auto-Enhancer (Slow-Mo, LUTs, `-14 LUFS`) |
| 23 | `lumina-video-router` | `8786` | http://127.0.0.1:8786/health | Hybrid Multi-Model Video Router (Vast LTX, Hailuo, Kling, Runway, Veo 3) |
| 24 | `lumina-personalization` | `8787` | http://127.0.0.1:8787/health | 2-Min Digital Twin Avatar Clone & Bulk CSV/CRM Personalized Videos |
| 25 | `lumina-marketplace` | `8788` | http://127.0.0.1:8788/health | White-Label Agency Portal, Creator Marketplace (70/30) & Viral Loop |
| 26 | `lumina-governance` | `8789` | http://127.0.0.1:8789/health | Timestamped Review Comments, Approval Gates & C2PA Shield |
| 27 | `lumina-cloud-media` | `8790` | http://127.0.0.1:8790/health | Google Photos / iCloud / Drive / Dropbox + News & Public Footage Importer |
| 28 | `lumina-room-studio` | `8791` | http://127.0.0.1:8791/health | Standalone Room AI Decorator (Desktop + Mobile + 1-Click Amazon Bundle) |
| 29 | `lumina-cinema-director` | `8792` | http://127.0.0.1:8792/health | Pro Filmmaker Suite (Shot List, Art Lookbook, Multi-Take, FCPXML/EDL) |
| 30 | `lumina-family` | `8793` | http://127.0.0.1:8793/health | Lumina Family Everyday Memories, Bedtime Stories & Living Old Photos |
| 31 | `lumina-business` | `8794` | http://127.0.0.1:8794/health | Lumina Business Daily Promo Reel, 3-in-1 Memo Pack & Weekly Autopilot |
| 32 | `lumina-qa-gate` | `8795` | http://127.0.0.1:8795/health | Vision QA Gate (Automated Frame & Character Consistency Verification) |
| DB | `lumina-postgres` | `5432` | `postgresql://lumina@127.0.0.1:5432/lumina_studio` | PostgreSQL 17 Single Source of Truth |

---

## 3. Automated Verification Command
```bash
python tests/test_platform_e2e.py
```
Expected: **`35 PASSED, 0 FAILED`** (`30/30` services healthy).
