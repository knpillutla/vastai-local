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
- **9 Built-in Enterprise RBAC Roles + 3-Tier Multi-Tenant Governance (`super_admin` / Corporate `org_admin` / `org_individuals` Pool):**
  - **Global Super Admin (`super_admin`):** Platform-wide control over CFO Cost/COGS/Overhead/Net Profit metrics (`/api/billing/revenue-ledger`, `/api/billing/margin`), Global Studio Tabs (`✨ AI Studio Builder`), Global Hide/Show Tabs, Global Languages & Cultures, and Subscription Plan Entitlements (`/api/admin/plans/entitlements`, `/api/admin/assign-plan` for both individuals and enterprise orgs).
  - **Corporate Org Admin (`org_admin`):** Scoped strictly to their own Enterprise org (`org_<company>`) for Org-Private Studio Tabs, Org Hide/Show Tabs, **Custom Org Roles Builder** (`/api/org/roles` — attach exact Studio Tabs, exact Languages, and granular `Can Produce` / `Can Edit & Contribute` / `View Only` / `Can Publish` / `Can Approve` permissions), brand kit, and voices — zero access to Lumina's internal provider COGS or other orgs.
  - **Shared Consumer Pool (`org_individuals` — "Lumina Individual Creators"):** All non-corporate signups (Google/Facebook/Apple OAuth and consumer email domains like `gmail.com`, `yahoo.com`, `outlook.com`, `icloud.com`) automatically join `org_individuals` (`org_type='individual_pool'`) with strictly private per-user data/wallets and zero Org Admin privileges inside the pool, while corporate email domains auto-route to their Enterprise org.

### Multimodal Ingest, Dubbing, Universal Enhancement & Platform Moats
22. **`lumina-ingest-dub` (`:8784`)** — Upload any Audio or Video → Gemini 2.5 Flash auto-transcript & scene script → Produce a full new AI video OR Dub into any language (Fast `$0` GPU Dub + Preserve Original BGM + GPU Lip-Sync toggle).
23. **`lumina-footage-enhancer` (`:8785`)** — Upload **ANY** Video, Photo, or Audio (Weddings, Events, Travel, Vlogs, Portraits, Voice) → `$0` GPU FFmpeg enhancement (0.5x/0.75x Slow-Mo, Smooth Push-In Zoom, Film Color Grading LUTs, Studio Audio Cleanup `-14 LUFS`, BGM mixing, 16:9 / 9:16 framing, and Photo → 6s Ken Burns Video animation).
24. **`lumina-video-router` (`:8786`)** — Hybrid Multi-Model Video Router (*Budget / Balanced / Cinema Max* across Vast LTX-2.5, Hailuo, Kling 2.0, Runway Gen-4, Veo 3 + Start→End Keyframe Transitions).
25. **`lumina-personalization` (`:8787`)** — 2-Minute Personal Digital Twin Cloner + Bulk CSV/CRM Personalized Video Engine (`{{name}}`, `{{company}}`, `{{offer}}`).
26. **`lumina-marketplace` (`:8788`)** — White-Label Agency Portals (custom domain, logo, markup %), Creator Marketplace (Storyboard Blueprints, Cinematic FX, Camera Controls, Luxury Photoshoots, Viral Ad Packs with 70/30 rev-share), and Post-Publish Viral Feedback Loop (CTR/Retention → AI Director tuning).
27. **`lumina-governance` (`:8789`)** — Frame-Accurate Timestamped Review Comments, Enterprise Approval Gates (*Draft → Brand → Legal → Approved → Published*), and SHA-256 C2PA Content Credentials & Commercial Copyright Shield.
28. **`lumina-cloud-media` (`:8790`)** — Cloud Photo & Video Provider Integrations (**Google Photos, Apple iCloud Photos, Google Drive, Dropbox, OneDrive**) + **News Article URL / Newspaper Clipping & Wikimedia Public-Domain Archival Footage Importer**.

---

## 3. All `38` Built-In Production Studios Across `16` Categories (+ Unlimited Zero-Code AI-Built Studios)
Every built-in studio has its own isolated `prompts/types/<video_type>.md` directive, and Admins can create unlimited new studios at runtime (stored in `_custom_studios.json` + `_custom_type_prompts/<id>.md` with zero restart!):

1. **Cinema & Viral (6):** `Cinema` (14 Netflix-style genres + `⚔️ IMAX Epic Grandeur` style inspired by Baahubali / Red Cliff / Avatar / Dune), `Short Film` (incl. Mythological), `Web Series` (16:9 Episodes + 9:16 Series Reel + Zero-Prompt Builder), `Reel` (`skit` — including **🎙️ Off-Screen Partner POV** with On-Screen/Off-Camera role pickers + **🎤 Solo Lip-Sync Song** with Female/Male picker & Copyright-Safe YouTube Charts Trending Vibe + automatic Top-3 Language/Culture Trending Hashtags), `Documentaries` (`documentary` + World Parks/Heritage GPS), `Tours & Travel` (`tour` + GPS Route Maps)
2. **Music (2):** `Music` (`music`), `Concerts / Psytrance` (`concert`)
3. **Dance (1):** `Dance` (`dance` — separated from Music for classical, folk, hip-hop & contemporary forms)
4. **Faith & Spiritual (2):** `Spiritual & Faith` (`spiritual` — 7 faith traditions + Religion-Adaptive Sacred Scripture Pills like Shrimad Bhagavatam, Ramayana, Mahabharata, Bhagavad Gita, Vedas + Moral/Life Message toggle + `$0 GPU` modes), `Devotional & Mythology` (`devotional` — full-attire Sacred Divine Character Sheets + 360° Environment Set Sheets)
5. **Astrology (1):** `Astrology & Horoscopes` (`astrology` — culture- & language-adaptive Vedic Jyotish / Rashi Phalalu / Nakshatra / Panchangam, Western Zodiac & Transits, Chinese Zodiac / Bazi / Feng Shui, Mayan Tzolkin, Celtic Tree, Tarot & Numerology)
6. **Calm & Yoga (2):** `Relaxation & Sleep` (`relaxation` — 432Hz, 528Hz, Binaural Delta Sleep + 28 World Parks/Fjords GPS + **3-Hour Living Motion Loop Broadcast** via 4 LTX-2.5 hero clips + seamless FFmpeg stream-copy loop at `$0` extra GPU), `Yoga & Fitness` (`yoga_fitness` — guided postures, breathing & mobility routines)
7. **Health & Nutrition (1):** `Health & Nutrition` (`health_nutrition` — diabetic-friendly recipes, heart-healthy diets, strength nutrition, regional home cooking with responsible wellness disclaimers)
8. **Senior Care (1):** `Senior Care & Mobility` (`senior_wellness` — joint pain relief stretches, chair-supported mobility, gentle nutrition & caregiver-friendly pacing)
9. **Science, Space & Eng (4):** `Manufacturing` (`manufacturing` — How It's Made precision factory docs), `Mega Engineering` (`mega_engineering` — IMAX MegaStructures), `Medical Education` (`medical_edu` — 3D anatomical explainers), `Space & Cosmos` (`space_cosmos` — IMAX astrophysics & missions)
10. **Art (1):** `Fine Art` (`art_culture` — separated from World Culture for paintings, sculpture, museum curator tours & `$0 GPU` gallery slideshows)
11. **Culture (2):** `World Culture` (`culture` — festivals, cuisine, handloom textiles, UNESCO heritage), `Folk Tales & Classics` (`folktales` — language-specific cultural collections like Telugu `Chandamama Kathalu`, `Tenali Rama`, `Panchatantra` in `folktales_presets.json`, with user-manageable presets)
12. **Creator & Media (5):** `Podcast` (`podcast`), `Product Review` (`product_review`), `Advertising` (`advertising`), `DIY / How-To` (`diy`), `News Briefing` (`news_briefing`)
13. **Learning & Ed (5):** `Education` (`education`), `Virtual Teacher` (`virtual_teacher`), `Tutoring` (`tutoring`), `Tutorials` (`tutorial`), `Tech Training` (`tech_training`)
14. **Business & B2B (3):** `Training & HR` (`training_hr`), `SaaS Explainer` (`explainer`), `Real Estate` (`real_estate`)
15. **Events & Enhancer (2):** `Weddings & Events` (`event_film`), `Raw Footage Enhancer` (`footage_enhance`)
16. **Audio & Dubbing (2):** `Audio → Video` (`audio_to_video`), `Video Dub & Lip-Sync` (`video_dub`)

---

## 4. Platform-Wide Differentiators Built (Latest Additions)
- **Personal Lumina Home:** Time-of-day personal greeting, centered Master Quick-Composer, *"Pick Up Where You Left Off"* strip, pinnable (`★`) Studio Worlds, and serene `.home-hero-aura` aesthetic across all 5 themes (Studio Daylight, Warm Editorial, DaVinci, Midnight, Obsidian) with translucent modal backdrops.
- **Production Pipeline (Hybrid AI + CapCut/Manual Control):**
  - **6-Stage Modular AI Checklist (`All AI` | `Layout Only ($0)`):** Check/uncheck `Storyboard`, `Music/BGM`, `Voices/TTS`, `Scene Images`, `Video Motion` (`$0 GPU` skip when unchecked), and `Assembly` on every studio tab.
  - **Guided Stage-by-Stage Review (Default) + `⚡ Auto-Production`:** Pauses cleanly after each major stage for review/edits unless hands-free Auto-Production is checked.
  - **Manual Pre-Production Upload:** Upload or paste your own **Storyboard**, **Screenplay**, or **Cinematography Shot List** (`.json`, `.pdf`, `.docx`, `.txt`, `.fountain`, `.csv`) with automatic AI backup (`storyboard.ai_backup.json`).
  - **Hierarchical `Scene.SubScene.Shot` Addressing (`1.0.0`, `1.0.1`, `1.1.0`, `0.1.0`):** Insert or replace Images, Videos, and Audio/TTS at the beginning, inside a scene, between scenes, or at the end — 100% idempotent on Resume and stitched in exact mathematical order on Assembly.
  - **`🚫 Delete & Do Not Recreate` Tombstones:** Skip deleted AI slots permanently on Resume (`$0` wasted GPU/API cost) with 1-click `↺ Re-enable`.
  - **`✅ Approve` + `🔍 Needs Review Only` Filter:** Mark approved shots (protected from `Clear All`) and hide them to focus strictly on remaining clips.
  - **Per-Video Timeline Edit + Protected Original (`v0`) + Plan-Tiered Version History:** Locked `Original (v0)` + up to **10 saved versions** (Standard/Plus/Pro) or **20 saved versions** (Ultra/Ultimate/Enterprise) with rolling FIFO cleanup and 1-click `✓ Use as Version`.
- **20 Curated Visual Styles + SaaS Admin Visual Styles Manager:** Per-tab curated styles + zero-restart Admin manager (`⚙️ Manage Styles`) to customize per-tab style lists or add new global visual styles live.
- **Hybrid Motion Engine Router & `$0 GPU` Output Modes:** Choose `Vast.ai LTX-2.5` (`~$0.65/hr` default) or Fast Cloud Motion (`Kling 2.1`, `Veo 3 Fast`, `Hailuo 02`, `Seedance Pro` via Fal, zero Vast GPU spin-up), plus `$0 GPU` `Multi-Image Scenic Slideshow`, `Static + VFX`, `Static + VFX + Lyrics`, and `Audio + Lyrics`.
- **Creator Marketplace (80% Rev Share) + Separate Purchased Vault & 🔒 Safety Lock:** Sell/buy Scripts, Art/Thumbnails, Music/Audio, Video Clips & Cast; bought assets land in **Purchased Vault** (strictly separate from created **Reference Library**); **`🔒 Safety Lock`** permanently blocks sharing/publishing for private family/business media; **`🤝 Share Free`** lets friends, family & coworkers share unlocked assets freely into **Shared With Me**.
- **5-Tier Subscription Plans (`Standard`, `Plus`, `Pro`, `Ultra`, `Ultimate`) + Enterprise Plan (`Contact Sales`) — Tied to Languages, Pick-Your-N Studios & On-Demand Credit Top-Ups:**
  - **Languages & Studios Ladder (Admin-Editable via `/api/admin/plans/entitlements`):** `Standard` (**1 language / 5 studios**), `Plus` (**3 languages / 12 studios**), `Pro` (**5 languages / 22 studios**), `Ultra` (**10 languages / 38 studios**), `Ultimate` & `Enterprise` (**Unlimited languages + All Studios + AI Studio Builder**).
  - Users can pick/swap their active Languages & Studio slots anytime via `POST /api/me/studio-selection` (`🎯 Plan` modal), while locked tabs display `🔒` with 1-click upgrade.
  - **1-Click Additional Credit Top-Ups (`⚡ + Add Credits`):** If a user runs out of plan credits (`HTTP 402`), the Buy Additional Credits modal opens automatically with non-expiring packs (`250 / 500 / 1,000 / 2,500 / 5,000 / 10,000 cr`) via Stripe or PayPal (`POST /api/billing/topup`).
- **Global Personalization & Grounding:** Reference Material upload (PDF/DOCX/TXT/SRT/Article URL/YouTube link), Character Voice Binding (Custom upload or Azure Neural), 28 World Parks/Fjords/UNESCO Heritage GPS presets, per-user & Admin-Global `+ Add` presets, remembered last-used settings & `⭐ Save Default`.
- **Shorts Retention & Dead-Air Verification:** 2-pass verified dead-air trimming on Assembly, native-language Frame-0 Shorts hook export (`final_story_shorts_hook.mp4` while keeping `final_story.mp4` clean), keyframe deduplication, and `5.5s` Shorts shot cap.
- **Creator Export Toolkit (`$0` GPU) & Pre-Flight Transparency:** Live Credit & Render-Time Estimator right above `Create Production`, 1-click `.SRT` subtitle download + burned-in `final_story_captioned.mp4`, persistent Channel/Business Logo Watermark (`final_story_branded.mp4`), 1-click `♻️ Remix / Duplicate` on any production, Multi-Ratio Social Export (`9:16`, `1:1`, `4:5`, `16:9`), and TikTok/Reels/Shorts Safe-Zone preview overlay in Timeline Studio.
- **Self-Learning Dynamic Languages:** Users can type any custom language in any of the 23 studio tabs; languages used 3+ times automatically promote into the permanent Languages list across the platform.
- **Image Studio 2.0 (Competitor Presets + Storyboard → Motion):** 12 one-click visual presets (*Anime Cinematic, Pixar 3D, 35mm Cinema, Ghibli, Luxury Product, Viral Thumbnail, Cyberpunk, Comic, Indian Heritage, Oil Painting, Watercolor, Architecture 3D*) + **Visual Storyboard Builder** (Theme or Full Script → generate/perfect still frames first → 1-click **Feed Storyboard → Produce Motion Video**).
- **Dedicated Mobile Quick-Capture UI (`/mobile`):** Phone-native 3-tap workflow (*Snap/Pick Photo or Video → Tap Preset → Enhance at `$0` GPU → Publish directly to YouTube Shorts / Instagram Reels / TikTok*).
- **Agentic "Ask Lumina" Producer (Drawer + Dedicated Full-Page Tab):** Upload photos, videos, or paste news article URLs directly into Ask Lumina, plan the video conversationally, and kick off a full production in 1 click.
- **Standalone Lumina Room AI Decorator (`lumina-room-studio`, `:8791` — Desktop `/` + Mobile Camera App `/mobile`):** Open phone camera or upload a room photo → set a strict room budget (`$300–$15,000`) → generate multiple AI interior design options → get an itemized, strictly under-budget shoppable product list with individual Amazon/Wayfair/IKEA links + **1-Click Add Entire Room Bundle to Amazon Cart**.
- **Pro Filmmaker & Influencer Cinema Director Suite (`lumina-cinema-director`, `:8792`):** Screenplay → Scene/Shot List Breakdown (`1A`, `1B`, `2A` with Lens, Camera Move, Lighting), locked Art Department Lookbook (Characters, 360° Background Plates, Costumes, Props), Multi-Take Shot Auditioning (Take 1/2/3 + Star Winning Take), and **FCPXML / CMX 3600 EDL** export for DaVinci Resolve, Premiere Pro & Final Cut.
- **Lumina Family — Everyday Household Living Memories App (`lumina-family`, `:8793` — Web + Installable Mobile PWA):** Zero-learning-curve consumer app for every family member: *🌙 Bedtime Stories Starring Your Own Kids*, *👴 Restore & Animate Old Family Photos + Grandparents' Voice Memories*, *🎉 1-Tap Family Memory Movies* (ready for WhatsApp/iMessage), and *🎂 Instant Video Greeting Cards* (Birthdays, Diwali, Christmas, Anniversaries).
- **Lumina Business Daily Autopilot (`lumina-business`, `:8794` — Web + Installable Mobile PWA):** Everyday B2B/SMB app: *📸 1-Tap Daily Promo Reel (`$0` GPU)* from any photo or website URL, *📄 Memo / Release Notes / URL → 3-in-1 Video Pack* (External Social + Internal Slack/Teams Briefing + Customer FAQ), and *📅 Weekly Autopilot Calendar*.
- **Zero-Code AI Studio Tab Builder (`Draft → Test → Tweak → Approve`) + Hide/Show Tabs + Configurable `NEW` Badge:**
  - Global Super Admins (Global scope) and Org Admins (Org-private scope) can prompt Gemini in plain English (`✨ AI Studio Builder`) to auto-generate a complete new Studio Tab (presets, visual styles, default audio mode, live zero-restart Markdown director prompt).
  - Unapproved tabs stay in **`DRAFT` (Admin Testing Only)** — completely invisible to regular users — until the admin tests, tweaks, and clicks **`✅ Approve & Publish`**.
  - Once approved, tabs display a crisp green **`NEW`** badge for an admin-configurable duration (default **60 days**, `0` to disable, persisted via `POST /api/admin/custom-studios/config`).
  - Global Admins and Org Admins can also **Hide or Restore ANY Studio Tab** (built-in or AI-created) globally or per-organization (`POST /api/admin/custom-studios/visibility`).
- **Strict Language & Culture Filtering:** When a user selects their content language(s) (e.g. `Telugu`), language pills and cultural/astrology/diet/region/folktale presets across every tab strictly filter to that language and culture — hiding unrelated foreign cultures unless the user opts into `Show All Global`.
- **Universal 3-Mode Audio & Voice Selector (`🗣️ Story` | `🎙️ Narration` | `🎵 Song`):** Available across applicable studios with culture/language-adaptive Song sub-styles (e.g. Bhajan, Carnatic/Hindustani, Folk, Pop, Lo-Fi) and automatic narration/dialogue lip-sync across all story, cinema, devotional, spiritual, folktale, and educational genres.
- **Long → Multi-Language Shorts Growth Funnel:** Shorts derived from long-form videos burn persistent native-language Top Title (`<Title> 👇`) + Bottom CTA (`Click link in description for full video 👇` localized across 12 languages), append Top-3 trending language/culture hashtags, and automatically inject each language's published 16:9 YouTube URL into that language's Short description.
- **Assembly, Visual Assets & Executive Sidebar Polish:** Green `✓ Main Master (Upload)` & distinct Pink/Rose `🔥 Shorts Hook Cover (9:16)` badges, visual video thumbnail picker & visual Channel Cards in Publish Channel, `All / Active / Done / Queued` + `🎭 Cast (N)` filter bar in Visual Assets, collapsible 4-group Executive Left Sidebar, browser-refresh route persistence (`localStorage` + URL hash), and Vision QA Gate (`lumina-qa-gate`, `:8795`).
- **CI/CD, Kubernetes & Automated E2E Testing:** `.github/workflows/ci-services.yml`, `infra/k8s/lumina-platform.yaml`, `tests/test_platform_e2e.py`, and `tests/lumina_testing_agent.py` (with automated RTX 3090 FLUX / RTX 5090 LTX-2.5 E2E validation).
