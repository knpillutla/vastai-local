# Lumina Studio — Master Ideas, Product Vision & Architecture Catalog

This document captures the complete chronological catalog of every product idea, studio vertical, architectural decision, and microservice we designed and built for **Lumina Studio — The AI Cinema & Media SaaS Platform**.

---

## 1. Core Creative Engine & Timeline Studio
- **Continuous End-to-End Video Player & Scrubbing Timeline:** Smooth continuous master playback (`final_story.mp4`) with a live synchronized vertical playhead line across the timeline (no jarring per-clip refresh), YouTube-style frame scrubbing, plus non-destructive **Split, Cut, Trim, Reorder, Add Clip, Add Sound/BGM, Lip-Sync Offset**, and frame-accurate FFmpeg re-export.
- **Natural Concert & Lip-Sync Realism:**
  - Strict separation of **instrumental intros/outros/interludes** vs. **active vocal singing** so singers wave, groove, and move naturally on stage instead of awkwardly singing into mics during silence.
  - Dynamic, non-hardcoded concert mannerisms instructed cleanly to Gemini per concert genre/culture.
  - Pre-production quality gates and stage metrics (elapsed/expected ETA, pipeline logs, per-stage duration benchmarks).
- **Zero Burned-In Subtitles on Raw Masters:** Clean video masters (`final_story.mp4`) with optional soft/platform captions.
- **Cast & Reference Library Picker Popup:** Full uncropped `object-contain` thumbnails, automatic name deduplication (`Hide duplicate names`), and multi-facet search/filters by webseries, production, language, culture, and tags.

---

## 2. Repo-Ready Microservices Architecture (`26` Independent Services + PostgreSQL 17)
Every major domain is isolated in its own `services/<service-name>/` directory with its own `Dockerfile`, `requirements.txt`, `app.py`, and `README.md` so any service can be extracted into its own repository independently:

### Core Production & GPU Infrastructure
1. **`lumina-ui` (`:8765`)** — Web UI & Thin BFF Gateway + Dedicated `/mobile` Quick-Capture UI.
2. **`lumina-story-worker` (`:8766`)** — Async Story, Audio, Visuals, Motion & FFmpeg Assembly Worker with GPU provisioning hold state (`provisioning_gpu`) and real-time billing pre-flight checks.
3. **`lumina-gpu-provisioner` (`:8767`)** — Cloud-agnostic Multi-Cloud GPU Orchestrator (zero cloud keys/SDKs; idempotent `/provision`, failover routing, centralized 10-minute idle auto-destroy reaper).
4. **`vast-gpu-provisioner` (`:8768`)** — Isolated Vast.ai GPU provider adapter (with all Vast provisioning scripts, remote GPU `api/`, and cached health probe — extensible to Azure/AWS/RunPod adapters).

### Billing, Payments & Usage Analytics
5. **`lumina-billing` (`:8769`)** — Dual USD + AI Credits (`100 cr = $1.00`) wallet, immutable ledger, 9-model Cost Matrix, Subscriptions, Auto-Top-Up, Monthly Spend Caps, Referrals, Promo Codes (`LAUNCH500`, `CREATOR250`, `ENTERPRISE1000`), and pre-flight balance checks.
6. **`lumina-analytics` (`:8770`)** — Per-clip & per-stage metering (model, provider, GPU minutes, cost/sec, artifact type, publishing destination), Hourly/Daily/Weekly usage analytics, and Per-Production Drill-Down Cost Screen.
7. **`stripe-payments` (`:8771`)** — Isolated Stripe payment adapter (`live` / `sandbox`).
8. **`paypal-payments` (`:8772`)** — Isolated PayPal payment adapter (`live` / `sandbox`).
9. **AI Credit Estimator & Pack Planner UI:** Interactive matrix across durations (`15s–2m`), genres, resolutions (`720p / 1080p / 4K`), and credit packs (`250 / 500 / 1,000 / 2,500 / 5,000 / 10,000 cr`).

### Brand, Social Distribution, Collaboration & Multi-Cloud Storage
10. **`lumina-brand-voice` (`:8773`)** — Org Brand Kit, 30-second Voice Cloning registry, and built-in SFX library.
11. **`lumina-publishing` (`:8774`)** — Multi-platform scheduler (`YouTube Long`, `YouTube Shorts`, `TikTok`, `Instagram Reels`).
12. **`lumina-collab` (`:8775`)** — Shareable zero-login Client Review Links (`/review/{token}`), Public API Keys (`lum_live_...`), Webhooks, and Immutable Audit Logs.
13. **`lumina-storage` (`:8776`)** — Per-org BYOS Multi-Cloud Object Storage Orchestrator.
14. **`r2-storage` (`:8777`)** — Isolated Cloudflare R2 storage adapter.
15. **`aws-s3-storage` (`:8778`)** — Isolated AWS S3 storage adapter.
16. **`azure-blob-storage` (`:8779`)** — Isolated Azure Blob Storage adapter.

### Enterprise Hierarchy, Repurposing, Alerts, SSO & Gateway
17. **`lumina-enterprise-portal` (`:8780`)** — Standalone multi-org Executive Analytics Portal featuring **Enterprise → Multi-Org → Recursive Nested Divisions** with bottom-up budget & spend rollups.
18. **`lumina-repurposer` (`:8781`)** — 1-Click `16:9 → 9:16` Viral Shorts Repurposer (`$0` GPU local FFmpeg).
19. **`lumina-notifications` (`:8782`)** — In-App Notification Bell + Slack/Email alert channels.
20. **`lumina-auth` (`:8783`)** — Enterprise SAML/OIDC SSO domain routing & Team Invite links.
21. **`lumina-gateway` (`:8080`)** — Unified Public API Gateway (`/api/v1/*` with `X-API-Key` + rate limiting) and live parallel Service Health Matrix (`/status`).
- **9 Built-in Enterprise RBAC Roles:** `super_admin`, `owner`, `org_admin`, `super_user`, `contributor`, `user`, `billing_admin`, `billing_reader`, `monitor` across 7 permission domains.

### Multimodal Ingest, Dubbing, Universal Enhancement & Platform Moats
22. **`lumina-ingest-dub` (`:8784`)** — Upload any Audio or Video → Gemini 2.5 Flash auto-transcript & scene script → Produce a full new AI video OR Dub into any language (Fast `$0` GPU Dub + Preserve Original BGM + GPU Lip-Sync toggle).
23. **`lumina-footage-enhancer` (`:8785`)** — Upload **ANY** Video, Photo, or Audio (Weddings, Events, Travel, Vlogs, Portraits, Voice) → `$0` GPU FFmpeg enhancement (0.5x/0.75x Slow-Mo, Smooth Push-In Zoom, Film Color Grading LUTs, Studio Audio Cleanup `-14 LUFS`, BGM mixing, 16:9 / 9:16 framing, and Photo → 6s Ken Burns Video animation).
24. **`lumina-video-router` (`:8786`)** — Hybrid Multi-Model Video Router (*Budget / Balanced / Cinema Max* across Vast LTX-2.5, Hailuo, Kling 2.0, Runway Gen-4, Veo 3 + Start→End Keyframe Transitions).
25. **`lumina-personalization` (`:8787`)** — 2-Minute Personal Digital Twin Cloner + Bulk CSV/CRM Personalized Video Engine (`{{name}}`, `{{company}}`, `{{offer}}`).
26. **`lumina-marketplace` (`:8788`)** — White-Label Agency Portals (custom domain, logo, markup %), Creator Marketplace (Storyboard Blueprints, Cinematic FX, Camera Controls, Luxury Photoshoots, Viral Ad Packs with 70/30 rev-share), and Post-Publish Viral Feedback Loop (CTR/Retention → AI Director tuning).
27. **`lumina-governance` (`:8789`)** — Frame-Accurate Timestamped Review Comments, Enterprise Approval Gates (*Draft → Brand → Legal → Approved → Published*), and SHA-256 C2PA Content Credentials & Commercial Copyright Shield.
28. **`lumina-cloud-media` (`:8790`)** — Cloud Photo & Video Provider Integrations (**Google Photos, Apple iCloud Photos, Google Drive, Dropbox, OneDrive**) + **News Article URL / Newspaper Clipping & Wikimedia Public-Domain Archival Footage Importer**.

---

## 3. All `23` Production Studios (Each with Isolated `prompts/types/*.md`)
1. **Documentaries** (`documentary`)
2. **Tours & Travel** (`tour`)
3. **Web Series** (`webseries`)
4. **Short Films** (`shortfilm`)
5. **Reels / Skits** (`skit`)
6. **Music Videos** (`music`)
7. **Dance** (`dance`)
8. **Concerts / Psytrance** (`concert`)
9. **Devotional & Mythology** (`devotional`)
10. **Podcast Studio** (`podcast`) — Upload host/guest photos + genre presets
11. **Product Reviews** (`product_review`) — On-Camera Presenter vs. **Faceless Hands-Only** toggle + product photo upload
12. **Advertising & Commercials** (`advertising`) — UGC, Luxury, Flash Sale, Brand Story
13. **DIY & How-To** (`diy`) — Cooking, Crafts, Home Improvement, Tech Repairs
14. **Corporate Training & HR** (`training_hr`) — Onboarding, Compliance, Safety, Leadership
15. **Real Estate & Property Tours** (`real_estate`) — Agent On-Camera vs. Faceless Architectural Walkthrough
16. **SaaS Explainers & Sales Pitch** (`explainer`) — Product Demos, Investor Pitch, B2B Outreach
17. **News & Executive Briefings** (`news_briefing`) — Broadcast Anchor Desk + Editorial Cutaways
18. **Education & Micro-Lessons** (`education`) — STEM, History, Language, Kids Stories
19. **Virtual Teacher & Classroom Lessons** (`virtual_teacher`) — Persistent AI Teacher across entire courses/curricula
20. **1-on-1 Tutoring & Exam Prep** (`tutoring`) — On-Camera Tutor vs. Faceless Whiteboard/Tablet (Khan Academy style)
21. **Step-by-Step Software & App Tutorials** (`tutorial`) — Instructor + Visuals vs. Faceless Walkthrough
22. **Technical & Engineering Training** (`tech_training`) — Cloud/DevOps, Industrial SOP, Field Repair, Medical/Lab
23. **Weddings, Celebrations & Event Films** (`event_film`) — Indian & Western Weddings, Save-the-Date, Anniversaries, Birthdays, Galas

---

## 4. Platform-Wide Differentiators Built
- **Self-Learning Dynamic Languages:** Users can type any custom language in any of the 23 studio tabs; languages used 3+ times automatically promote into the permanent Languages list across the platform.
- **Image Studio 2.0 (Competitor Presets + Storyboard → Motion):** 12 one-click visual presets (*Anime Cinematic, Pixar 3D, 35mm Cinema, Ghibli, Luxury Product, Viral Thumbnail, Cyberpunk, Comic, Indian Heritage, Oil Painting, Watercolor, Architecture 3D*) + **Visual Storyboard Builder** (Theme or Full Script → generate/perfect still frames first → 1-click **Feed Storyboard → Produce Motion Video**).
- **Dedicated Mobile Quick-Capture UI (`/mobile`):** Phone-native 3-tap workflow (*Snap/Pick Photo or Video → Tap Preset → Enhance at `$0` GPU → Publish directly to YouTube Shorts / Instagram Reels / TikTok*).
- **Agentic "Ask Lumina" Producer (Drawer + Dedicated Full-Page Tab):** Upload photos, videos, or paste news article URLs directly into Ask Lumina, plan the video conversationally, and kick off a full production in 1 click.
- **Standalone Lumina Room AI Decorator (`lumina-room-studio`, `:8791` — Desktop `/` + Mobile Camera App `/mobile`):** Open phone camera or upload a room photo → set a strict room budget (`$300–$15,000`) → generate multiple AI interior design options → get an itemized, strictly under-budget shoppable product list with individual Amazon/Wayfair/IKEA links + **1-Click Add Entire Room Bundle to Amazon Cart**.
- **Pro Filmmaker & Influencer Cinema Director Suite (`lumina-cinema-director`, `:8792`):** Screenplay → Scene/Shot List Breakdown (`1A`, `1B`, `2A` with Lens, Camera Move, Lighting), locked Art Department Lookbook (Characters, 360° Background Plates, Costumes, Props), Multi-Take Shot Auditioning (Take 1/2/3 + Star Winning Take), and **FCPXML / CMX 3600 EDL** export for DaVinci Resolve, Premiere Pro & Final Cut.
- **Lumina Family — Everyday Household Living Memories App (`lumina-family`, `:8793` — Web + Installable Mobile PWA):** Zero-learning-curve consumer app for every family member: *🌙 Bedtime Stories Starring Your Own Kids*, *👴 Restore & Animate Old Family Photos + Grandparents' Voice Memories*, *🎉 1-Tap Family Memory Movies* (ready for WhatsApp/iMessage), and *🎂 Instant Video Greeting Cards* (Birthdays, Diwali, Christmas, Anniversaries).
- **Lumina Business Daily Autopilot (`lumina-business`, `:8794` — Web + Installable Mobile PWA):** Everyday B2B/SMB app: *📸 1-Tap Daily Promo Reel (`$0` GPU)* from any photo or website URL, *📄 Memo / Release Notes / URL → 3-in-1 Video Pack* (External Social + Internal Slack/Teams Briefing + Customer FAQ), and *📅 Weekly Autopilot Calendar*.
- **CI/CD, Kubernetes & Automated E2E Testing:** `.github/workflows/ci-services.yml`, `infra/k8s/lumina-platform.yaml`, and `tests/test_platform_e2e.py`.
