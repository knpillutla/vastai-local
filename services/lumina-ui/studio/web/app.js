import { UI_LOCALES, detectUserLocale } from "/static/i18n.js";

function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

const state = {
  locale: detectUserLocale(),
  view: "dashboard",
  meta: null,
  dashboard: null,
  gpu: { online: false },
  createTab: "documentary",
  selectedLangs: ["English"],
  selectedFormat: "long",
  selectedDuration: 30,
  selectedDurAuto: false,
  selectedDurCustom: false,
  customDurVal: "12",
  customDurUnit: "min",
  selectedMusicGenre: "Light Music",
  customMusicGenre: "",
  selectedDanceType: "Movie / Cinematic Dance",
  customDanceType: "",
  selectedConcertType: "Indoor Concert",
  customConcertType: "",
  selectedConcertGenre: "Rock-Pop Fusion",
  selectedConcertEnergy: "high_energy",
  selectedConcertPerformer: "male_vocalist",
  concertEnglishFusion: true,
  selectedReelCategory: "couple",
  selectedReelSetting: "kitchen",
  selectedReelTone: "satire",
  customReelLocale: "",
  selectedCulture: "auto",
  culturePresets: null,
  userAccess: null,
  rbacData: null,
  previewRoleCode: null,
  askLuminaOpen: false,
  askLuminaLoading: false,
  askLuminaMessages: [],
  selectedStyle: "realistic",
  selectedDocMode: "nature",
  selectedTourGenre: "city_tour",
  createContinent: "",
  createRegion: "",
  createCountry: "",
  createCity: "",
  createDays: "4",
  createItinType: "classic",
  showCustomScript: false,
  createCustomScript: "",
  createPolishScript: false,
  showAdvanced: false,
  activeJobId: null,
  activeProductionId: null,
  workflowData: null,
  workflowTimer: null,
  timelineProdId: null,
  timelineData: null,
  selectedClipIdx: 0,
  timelineSearch: "",
  exporting: false,
  tlZoom: 55,
  tlPlayheadSec: 0,
  tlUndoStack: [],
  tlRedoStack: [],
  tlWaveCache: {},
  infraData: null,
  wfSearch: "",
  wfFilterStatus: "all",
  wfFilterType: "all",
  wfSceneFilter: "",
  wfSelectedStageIdx: 0,
  wfAutoPickStage: true,
  wfDetailTab: "artifacts",
  lightboxItems: [],
  lightboxIdx: 0,
  refLibData: { items: [], webseries: [], all_tags: [] },
  refSearch: "",
  refSeriesFilter: "all",
  refTagFilter: "all",
  refLightboxItems: [],
  refLightboxIdx: 0,
  createCharMode: "create",
  createSelectedRefIds: [],
  createRefSearch: "",
  createWebseriesName: "",
  createTheme: "",
  createRefMaterials: [],
  userPresets: {},
  userPrefs: { last_tab: "", last_used: {}, defaults: {} },
  userPrefsLoaded: false,
  autoProduction: false,
  outputMode: "full_motion",
  createSunoTags: "",
  imgStudioPrompt: "",
  imgStudioStyle: "realistic",
  imgStudioModel: "zimage",
  imgStudioAspect: "16:9",
  imgStudioCount: 1,
  imgStudioBusy: false,
  imgStudioItems: [],
  musicStudioTitle: "",
  musicStudioPrompt: "",
  musicStudioGenre: "classical",
  musicStudioInstrumental: true,
  musicStudioLang: "English",
  musicStudioLyrics: "",
  musicStudioBusy: false,
  musicStudioItems: [],
  dubProdId: "",
  dubWorkflow: null,
  dubSelectedLangs: ["Telugu", "Hindi"],
  dubTtsEngine: "gemini",
  dubBusy: false,
  dubPublishBusy: {},
  dubPublishResults: {},
  dubSearch: "",
  dubSelectedLangIdx: 0,
  dubDetailTab: "artifacts",
  dubTimer: null,
  wfCastOpen: false,
  castingCharIdx: null,
  wfProdListCollapsed: localStorage.getItem("lumina_wf_prod_collapsed") === "1",
  wfViewMode: localStorage.getItem("lumina_wf_view_mode") || "cards",
  wfStatusTab: "all",
  wfPillsExpanded: false,
  wfTableSortKey: "scene",
  wfTableSortDir: "asc",
  studioMode: localStorage.getItem("lumina_studio_mode") || "test",
  advSettings: {
    image_backend: (localStorage.getItem("lumina_studio_mode") || "test") === "test" ? "fal_zimage" : "gemini",
    edit_backend_image: "gemini",
    resolution: (localStorage.getItem("lumina_studio_mode") || "test") === "test" ? "720p" : "1080p",
    narrator: "auto",
    tts_narrator: "gemini",
    map_overlay: "auto",
    map_style: "dark",
    upscale: "none",
    suno: true,
    suno_tags: "",
    style: "",
    studio_mode: localStorage.getItem("lumina_studio_mode") || "prod",
    create_short: true,
  },
  settingsModal: {
    open: false,
    mode: "create",
    prodId: "",
    prodTitle: "",
    tab: "visuals",
    draft: {},
    saving: false,
  },
};

const t = (key) => (UI_LOCALES[state.locale] || UI_LOCALES.en)[key] || UI_LOCALES.en[key] || key;

function showToast(message, kind = "info") {
  const host = document.getElementById("app-toast-host");
  if (!host) return;
  const cls =
    kind === "success" ? "bg-emerald-600 text-white border-emerald-400/40"
    : kind === "error" ? "bg-rose-600 text-white border-rose-400/40"
    : "bg-slate-900 text-white border-indigo-400/40";
  const el = document.createElement("div");
  el.className = `pointer-events-auto px-4 py-2.5 rounded-xl border shadow-xl text-xs font-semibold max-w-sm ${cls}`;
  el.textContent = message;
  host.appendChild(el);
  setTimeout(() => { el.style.opacity = "0"; el.style.transition = "opacity 250ms"; setTimeout(() => el.remove(), 260); }, 3400);
}

function showConfirmModal({ title = "Confirm Action", message = "", confirmText = "Confirm", danger = true } = {}) {
  return new Promise((resolve) => {
    const modal = document.getElementById("app-confirm-modal");
    const titleEl = document.getElementById("acm-title");
    const msgEl = document.getElementById("acm-message");
    const btnOk = document.getElementById("acm-confirm");
    const btnCancel = document.getElementById("acm-cancel");
    const iconWrap = document.getElementById("acm-icon-wrap");
    if (!modal) { resolve(true); return; }

    titleEl.textContent = title;
    msgEl.textContent = message;
    btnOk.textContent = confirmText;
    btnOk.className = danger
      ? "px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-500 text-xs font-bold text-white shadow-md transition"
      : "px-4 py-2 rounded-xl lumina-grad text-xs font-bold text-white shadow-md transition";
    iconWrap.className = danger
      ? "w-10 h-10 rounded-xl bg-rose-500/15 text-rose-500 flex items-center justify-center shrink-0"
      : "w-10 h-10 rounded-xl bg-indigo-500/15 text-indigo-400 flex items-center justify-center shrink-0";

    const cleanup = (val) => {
      modal.classList.add("hidden");
      btnOk.onclick = null;
      btnCancel.onclick = null;
      modal.onclick = null;
      resolve(val);
    };
    btnOk.onclick = () => cleanup(true);
    btnCancel.onclick = () => cleanup(false);
    modal.onclick = (e) => { if (e.target === modal) cleanup(false); };
    modal.classList.remove("hidden");
    lucide.createIcons();
  });
}

function fmtSec(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  if (h > 0) return m > 0 ? `${h}h ${m}m` : `${h}h`;
  return m > 0 ? `${m}m ${r}s` : `${r}s`;
}

function fmtRuntime(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  if (!s) return "";
  if (s >= 3600) {
    const hrs = Math.round((s / 3600) * 10) / 10;
    return `${hrs} hr`;
  }
  const m = Math.floor(s / 60);
  const r = s % 60;
  if (m > 0) return r > 0 ? `${m}m ${r}s` : `${m}m`;
  return `${r}s`;
}

function initLocaleSelector() {
  const sel = document.getElementById("locale-select");
  sel.innerHTML = Object.entries(UI_LOCALES)
    .map(([code, v]) => `<option value="${code}" ${code === state.locale ? "selected" : ""}>${v.flag} ${v.label}</option>`)
    .join("");
  applyNavI18n();
}

function applyNavI18n() {
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.getAttribute("data-i18n"));
  });
}

window.setLocale = (code) => {
  state.locale = code;
  localStorage.setItem("lumina_locale", code);
  applyNavI18n();
  render();
};

function renderAuthArea() {
  const box = document.getElementById("auth-area");
  const user = state.dashboard?.user;
  if (user) {
    const initials = (user.name || user.email || "L").slice(0, 2).toUpperCase();
    const eff = _getEffectiveAccess();
    const roleBadge = state.previewRoleCode
      ? `👁 Preview: ${eff.role_name}`
      : (eff.role_name || user.plan || "Pro Creator");
    box.innerHTML = `
      <div class="flex items-center gap-2 bg-slate-900 border border-slate-700/80 rounded-full pl-1.5 pr-3 py-1">
        <button onclick="openAccountRbacModal('prefs')" title="My Culture, Languages &amp; Role Settings" class="flex items-center gap-2 text-left hover:opacity-90">
          <div class="w-7 h-7 rounded-full lumina-grad flex items-center justify-center text-xs font-bold text-white">${initials}</div>
          <div class="hidden lg:block leading-tight">
            <div class="text-xs font-semibold text-white">${user.name}</div>
            <div class="text-[10px] ${state.previewRoleCode ? "text-emerald-400 font-bold" : "text-amber-400"}">${roleBadge}</div>
          </div>
        </button>
        ${eff.can_manage_users || state.userAccess?.can_manage_users ? `<button onclick="openAccountRbacModal('roles')" title="Admin: Roles &amp; Users" class="px-1.5 py-0.5 rounded-md bg-indigo-500/20 text-indigo-400 hover:bg-indigo-500/30 text-[10px] font-bold">🛡️</button>` : ""}
        <button onclick="signOut()" title="${t("sign_out")}" class="text-slate-400 hover:text-rose-400 ml-0.5"><i data-lucide="log-out" class="w-3.5 h-3.5"></i></button>
      </div>`;
  } else {
    box.innerHTML = `
      <button onclick="openAuthModal()" class="px-3.5 py-1.5 rounded-xl bg-white text-slate-900 font-semibold text-xs flex items-center gap-2 hover:bg-slate-100 transition shadow">
        <svg class="w-4 h-4" viewBox="0 0 24 24"><path fill="#4285F4" d="M23.745 12.27c0-.79-.07-1.54-.19-2.27h-11.3v4.51h6.47c-.29 1.48-1.14 2.73-2.4 3.58v3h3.86c2.26-2.09 3.56-5.17 3.56-8.82z"/><path fill="#34A853" d="M12.255 24c3.24 0 5.95-1.08 7.93-2.91l-3.86-3c-1.08.72-2.45 1.16-4.07 1.16-3.13 0-5.78-2.11-6.73-4.96h-3.98v3.09C3.515 21.3 7.565 24 12.255 24z"/><path fill="#FBBC05" d="M5.525 14.29c-.25-.72-.38-1.49-.38-2.29s.14-1.57.38-2.29V6.62h-3.98a11.86 11.86 0 000 10.76l3.98-3.09z"/><path fill="#EA4335" d="M12.255 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C18.205 1.19 15.495 0 12.255 0c-4.69 0-8.74 2.7-10.71 6.62l3.98 3.09c.95-2.85 3.6-4.96 6.73-4.96z"/></svg>
        <span>${t("sign_in_google")}</span>
      </button>`;
  }
  lucide.createIcons();
}

window.openAuthModal = () => document.getElementById("auth-modal").classList.remove("hidden");
window.closeAuthModal = () => document.getElementById("auth-modal").classList.add("hidden");
window.openChannelModal = () => navigate("channels");
window.closeChannelModal = () => document.getElementById("channel-modal").classList.add("hidden");

window.quickGoogleSignIn = async (emailInput) => {
  const email = (emailInput || "creator@luminastudio.ai").trim();
  const name = email.split("@")[0].replace(/[._-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  await fetch("/api/auth/google", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, email, provider: "google" }),
  });
  closeAuthModal();
  await loadDashboard();
};

window.signOut = async () => {
  await fetch("/api/auth/signout", { method: "POST" });
  await loadDashboard();
};

window.submitChannel = async () => {
  const platform = document.getElementById("ch-platform").value;
  const name = document.getElementById("ch-name").value.trim() || `${platform} Channel`;
  const handle = document.getElementById("ch-handle").value.trim();
  const language = document.getElementById("ch-lang").value.trim() || "English";
  await fetch("/api/channels", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ platform, name, handle, language }),
  });
  closeChannelModal();
  await loadDashboard();
};

async function refreshGpu() {
  try {
    const r = await fetch("/api/gpu/status");
    state.gpu = await r.json();
  } catch {
    state.gpu = { online: false };
  }
  const dot = document.getElementById("gpu-dot");
  const lbl = document.getElementById("gpu-label");
  if (state.gpu.online) {
    dot.className = "w-2 h-2 rounded-full bg-emerald-400 animate-pulse";
    lbl.textContent = state.gpu.image_gpu?.online
      ? "Split GPU (5090 + 5090)"
      : `${t("gpu_online")} (RTX 5090)`;
  } else {
    dot.className = "w-2 h-2 rounded-full bg-amber-500";
    lbl.textContent = t("gpu_offline");
  }
  updateAutoscalerPill();
}

async function updateAutoscalerPill() {
  try {
    const r = await fetch("/api/autoscaler/status");
    if (!r.ok) return;
    const as = await r.json();
    state.autoscaler = as;
    const lbl = document.getElementById("autoscaler-label");
    const btn = document.getElementById("autoscaler-btn");
    const sub = document.getElementById("autoscaler-sub");
    if (!lbl || !btn || !sub) return;
    if (!as.enabled) {
      lbl.textContent = "⚡ Autoscaler: Off";
      btn.classList.add("hidden");
      sub.classList.add("hidden");
      return;
    }
    btn.classList.remove("hidden");
    if (as.paused) {
      lbl.textContent = "⏸ Autoscaler Paused";
      btn.textContent = "Resume";
      btn.onclick = () => autoscalerAction("resume");
      sub.classList.add("hidden");
      return;
    }
    const spend = as.hourly_spend_usd ? `$${Number(as.hourly_spend_usd).toFixed(2)}/hr` : "$0/hr";
    const s4h = as.spend_4h_usd ? ` · $${Number(as.spend_4h_usd).toFixed(2)}/4h` : "";
    const spawning = as.image_pool?.spawning ? "Spawning Img 5090..." : as.video_pool?.spawning ? "Spawning Vid 5090..." : "";
    lbl.textContent = as.budget_cap_hit
      ? `🛑 Cap Hit ($${Number(as.spend_4h_usd || 0).toFixed(2)}/4h)`
      : (spawning ? `⚡ ${spawning}` : `⚡ ${spend}${s4h}`);
    btn.textContent = "Pause";
    btn.onclick = () => autoscalerAction("pause");
    const imgCd = as.image_pool?.idle_destroy_in_sec;
    const vidCd = as.video_pool?.idle_destroy_in_sec;
    const activeCd = imgCd !== null && imgCd !== undefined
      ? { role: "image", label: "Img GPU", sec: imgCd }
      : (vidCd !== null && vidCd !== undefined ? { role: "video", label: "Vid GPU", sec: vidCd } : null);
    if (activeCd) {
      sub.classList.remove("hidden");
      sub.innerHTML = `<span class="truncate">⏱ ${activeCd.label} destroy in ${fmtSec(activeCd.sec)}</span><button onclick="autoscalerAction('cancel_destroy','${activeCd.role}')" class="px-1.5 py-0.5 rounded bg-amber-500/20 hover:bg-amber-500/40 text-amber-300 font-bold shrink-0">Cancel</button>`;
    } else {
      sub.classList.add("hidden");
    }
  } catch {}
}

window.autoscalerAction = async (action, role = "all") => {
  try {
    const r = await fetch("/api/autoscaler/action", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, role, hold_minutes: 30 }),
    });
    if (r.ok) {
      const msg = action === "pause" ? "Autoscaler paused"
        : action === "resume" ? "Autoscaler resumed"
        : action === "cancel_destroy" ? `Auto-destroy cancelled for ${role} GPU (held 30m)`
        : "Autoscaler checked";
      showToast(msg, "success");
      await updateAutoscalerPill();
    }
  } catch {}
};

async function loadDashboard() {
  const [mRes, dRes] = await Promise.all([fetch("/api/meta"), fetch("/api/dashboard")]);
  state.meta = await mRes.json();
  state.dashboard = await dRes.json();
  renderAuthArea();
  render();
}

window.navigate = (view, opts = {}) => {
  state.view = view;
  if (opts.createTab) {
    state.createTab = opts.createTab;
    state.selectedFormat = opts.createTab === "skit" ? "short" : "long";
  }
  if (opts.jobId) {
    state.activeJobId = opts.jobId;
    state.activeProductionId = null;
    state.wfAutoPickStage = true;
  }
  if (opts.prodId && view === "workflow") {
    state.activeProductionId = opts.prodId;
    state.activeJobId = null;
    state.wfAutoPickStage = true;
  }
  if (view === "timeline") {
    const targetId = opts.prodId || state.timelineProdId || state.activeProductionId || state.dashboard?.productions?.[0]?.id;
    if (targetId) {
      state.timelineProdId = targetId;
      loadTimeline(targetId);
    }
  }
  document.querySelectorAll(".side-btn").forEach((b) => {
    const active = b.id === `side-${view}`;
    b.className = `side-btn side-item w-full px-3 py-2 rounded-xl text-sm font-medium flex items-center gap-2.5 transition ${
      active ? "bg-indigo-600 text-white shadow-md shadow-indigo-600/30" : "text-slate-300 hover:bg-slate-800/60"
    }`;
  });
  if (state.workflowTimer) {
    clearInterval(state.workflowTimer);
    state.workflowTimer = null;
  }
  if (view === "workflow") {
    fetch("/api/dashboard").then((dr) => dr.ok ? dr.json() : null).then((dd) => {
      if (dd) { state.dashboard = dd; if (state.view === "workflow" && !isAnyMediaPlaying()) render(); }
    }).catch(() => {});
    pollWorkflow(true);
    state.workflowTimer = setInterval(() => pollWorkflow(false), 2500);
  }
  if (view === "status") {
    loadInfraStatus();
  }
  if (view === "benchmarks") {
    loadBenchmarks();
  }
  if (view === "billing") {
    if (opts.billingTab) state.billingTab = opts.billingTab;
    refreshWallet();
    loadCostMatrix();
    loadBillingPlans();
    loadBillingReferrals();
    loadUsageAnalytics(state.usageGranularity || "daily");
  }
  if (view === "templates") {
    if (!state.refLibData?.items?.length) loadReferenceLibrary();
  }
  if (view === "estimator") {
    if (!state.costMatrix?.length) loadCostMatrix();
  }
  if (view === "ingest_dub") {
    loadIngestDubJobs();
  }
  if (view === "enhancer") {
    loadEnhancerJobs();
  }
  if (view === "platform_hub") {
    loadPlatformHub();
  }
  if (view === "ask_producer") {
    loadPlatformHub();
  }
  if (view === "cinema_director") {
    loadCinemaProjects();
  }
  if (view === "brand") {
    loadBrandOverview();
  }
  if (view === "scheduler") {
    loadScheduledPosts();
  }
  if (view === "enterprise") {
    loadCollabOverview();
  }
  if (view === "trash") {
    loadTrash();
  }
  if (view === "references" || view === "create") {
    loadReferenceLibrary();
  loadUserPresets();
  loadUserPreferences();
  }
  if (view === "images") {
    loadImageStudio();
  }
  if (opts.prodId && view === "dubbing") {
    state.dubProdId = opts.prodId;
  }
  if (view === "dubbing") {
    loadDubbingScreen();
  }
  if (view === "music") {
    loadMusicStudio();
  }
  if (view === "dashboard") loadDashboard();
  else render();
};

function isAnyMediaPlaying() {
  return Array.from(document.querySelectorAll("audio, video")).some((el) => !el.paused && !el.ended);
}

function _pickDefaultStageIdx(stages) {
  if (!Array.isArray(stages) || !stages.length) return 0;
  let idx = stages.findIndex((s) => s.status === "in_progress");
  if (idx >= 0) return idx;
  idx = stages.findIndex((s) => s.status === "partial" && s.id !== "publish_channel");
  if (idx >= 0) return idx;
  idx = stages.findIndex((s) => s.status === "not_started");
  if (idx >= 0) return idx;
  const asm = stages.findIndex((s) => s.id === "assembly");
  return asm >= 0 ? asm : stages.length - 1;
}

function _workflowStructuralSig(d) {
  if (!d) return "";
  return JSON.stringify({
    job_id: d.job_id,
    production_id: d.production_id,
    status: d.status,
    progress_pct: d.progress_pct,
    stages: (d.stages || []).map((s) => ({
      id: s.id,
      status: s.status,
      steps: (s.steps || []).map((st) => [st.name, st.status]),
      artifacts: (s.artifacts || []).map((a) => a.name),
    })),
    publish_len: (d.publish_records || []).length,
    cast_len: (d.cast_sheets || []).map((c) => [c.active_sheet?.name || "", (c.variations || []).length]),
  });
}

async function pollWorkflow(forceRender = false) {
  try {
    let url = null;
    if (state.activeJobId) url = `/api/workflow/job/${encodeURIComponent(state.activeJobId)}`;
    else if (state.activeProductionId) url = `/api/workflow/production/${state.activeProductionId}`;
    else if (state.dashboard?.in_progress?.length) {
      state.activeJobId = state.dashboard.in_progress[0].job_id;
      url = `/api/workflow/job/${encodeURIComponent(state.activeJobId)}`;
    } else if (state.dashboard?.productions?.length) {
      state.activeProductionId = state.dashboard.productions[0].id;
      url = `/api/workflow/production/${state.activeProductionId}`;
    }
    if (!url) return;
    const r = await fetch(url);
    if (r.ok) {
      const nextData = await r.json();
      const prevSig = _workflowStructuralSig(state.workflowData);
      const prevStatus = state.workflowData?.status || "";
      const nextSig = _workflowStructuralSig(nextData);
      state.workflowData = nextData;
      if (state.wfAutoPickStage && nextData.stages?.length) {
        state.wfSelectedStageIdx = _pickDefaultStageIdx(nextData.stages);
        state.wfAutoPickStage = false;
      }
      // Only re-render DOM when a stage/step/artifact actually changes (NEVER on elapsed_sec or log ticks!)
      if (state.view === "workflow") {
        const newlyCreatedProd = nextData.production_id && !(state.dashboard?.productions || []).some((p) => p.id === nextData.production_id);
        const isLiveNow = nextData.status === "running" || nextData.status === "provisioning_gpu";
        const wasLive = prevStatus === "running" || prevStatus === "provisioning_gpu";
        const justFinished = wasLive && !isLiveNow;
        if (newlyCreatedProd || justFinished) {
          fetch("/api/dashboard").then((dr) => dr.ok ? dr.json() : null).then((dd) => {
            if (dd) { state.dashboard = dd; if (state.view === "workflow" && !isAnyMediaPlaying()) render(); }
          }).catch(() => {});
        }
        if (forceRender || (nextSig !== prevSig && !isAnyMediaPlaying() && document.activeElement?.id !== "wf-scene-search-input")) {
          render();
        } else {
          // Update elapsed timer and live logs in-place with zero image/video flicker
          const elEl = document.getElementById("wf-elapsed");
          if (elEl) elEl.textContent = fmtSec(nextData.elapsed_sec);
          const sideEl = document.getElementById("wf-side-elapsed-active");
          if (sideEl) sideEl.textContent = fmtSec(nextData.elapsed_sec);
          (nextData.stages || []).forEach((sg) => {
            const stEl = document.getElementById(`wf-stage-elapsed-${sg.id}`);
            if (stEl && (sg.elapsed_sec > 0 || sg.status === "in_progress")) {
              stEl.textContent = fmtSec(sg.elapsed_sec || 0);
            }
          });
          document.querySelectorAll("#wf-active-shot-elapsed, [data-wf-active-shot-elapsed]").forEach((shotEl) => {
            if (nextData.active_shot) {
              const kind = shotEl.getAttribute("data-kind") || "video";
              const secVal = kind === "video" ? nextData.active_shot.video_elapsed_sec : nextData.active_shot.image_elapsed_sec;
              shotEl.textContent = fmtSec(secVal || 0);
            }
          });
          const cntEl = document.getElementById("wf-logs-tab-cnt");
          if (cntEl) cntEl.textContent = String((nextData.logs || []).length);
          const preEl = document.getElementById("wf-logs-pre");
          if (preEl) {
            preEl.textContent = (nextData.logs || ["No live logs for completed archived production."]).join("\n");
            preEl.scrollTop = preEl.scrollHeight;
          }
        }
      }
      // Keep activeJobId synced if a production auto-resumed under a new job_id
      const wfActiveNow = nextData.status === "running" || nextData.status === "provisioning_gpu";
      if (wfActiveNow && nextData.job_id && state.activeJobId !== nextData.job_id) {
        state.activeJobId = nextData.job_id;
      }
      // Pause background polling once idle/completed, and ALWAYS re-arm it whenever a production is active
      if (wfActiveNow) {
        if (!state.workflowTimer && state.view === "workflow") {
          state.workflowTimer = setInterval(() => pollWorkflow(false), 2500);
        }
      } else if (state.workflowTimer) {
        clearInterval(state.workflowTimer);
        state.workflowTimer = null;
      }
    }
  } catch {}
}

window.togglePublish = async (prodId, current) => {
  await fetch(`/api/productions/${prodId}/publish`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ published: !current, platforms: ["youtube"] }),
  });
  await loadDashboard();
};

// ============================================================================
// SCREEN 1: DASHBOARD
// ============================================================================
function renderDashboard() {
  const d = state.dashboard;
  if (!d) return `<div class="text-slate-400 py-16 text-center">Loading Lumina Studio...</div>`;
  const s = d.stats;
  const langEntries = Object.entries(s.total_by_language || {});
  const chPlats = s.channels_by_platform || {};

  return `
    <div class="space-y-4">
      <!-- Top Welcome & 1-Click CTA -->
      <div class="flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div>
          <h1 class="text-xl md:text-2xl font-extrabold tracking-tight text-white">Studio Dashboard</h1>
          <p class="text-xs text-slate-400 mt-0.5">${t("hero_subtitle")}</p>
        </div>
        <div class="flex items-center gap-2.5">
          <button onclick="openChannelModal()" class="px-3.5 py-2 rounded-xl glass glass-hover text-xs font-semibold flex items-center gap-2">
            <i data-lucide="plug" class="w-4 h-4 text-indigo-400"></i> ${t("connect_channel")}
          </button>
          <button onclick="navigate('create')" class="px-4 py-2 rounded-xl lumina-grad text-xs font-bold text-white shadow-lg shadow-indigo-500/25 flex items-center gap-2 hover:opacity-95 transition">
            <i data-lucide="plus" class="w-4 h-4"></i> ${t("nav_create")}
          </button>
        </div>
      </div>

      <!-- KPI Stat Tiles -->
      <div class="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div class="glass rounded-2xl p-3.5">
          <div class="flex items-center justify-between text-slate-400 text-xs font-medium mb-1">
            <span>${t("stat_total")}</span><i data-lucide="film" class="w-4 h-4 text-indigo-400"></i>
          </div>
          <div class="text-2xl font-extrabold text-white">${s.total_productions}</div>
          <div class="text-[11px] text-emerald-400 mt-0.5">1080p Studio Library</div>
        </div>

        <div class="glass rounded-2xl p-3.5">
          <div class="flex items-center justify-between text-slate-400 text-xs font-medium mb-1">
            <span>${t("stat_published")}</span><i data-lucide="globe" class="w-4 h-4 text-emerald-400"></i>
          </div>
          <div class="text-2xl font-extrabold text-white">${s.total_published}</div>
          <div class="flex flex-wrap gap-1 mt-1">
            ${Object.entries(s.published_by_language || {}).map(([lg, cnt]) => `<span class="px-1.5 py-0.5 rounded-md bg-emerald-500/15 text-emerald-300 text-[10px] font-medium">${lg}: ${cnt}</span>`).join("") || `<span class="text-[11px] text-slate-500">Mark videos published below</span>`}
          </div>
        </div>

        <div class="glass rounded-2xl p-3.5">
          <div class="flex items-center justify-between text-slate-400 text-xs font-medium mb-1">
            <span>${t("stat_channels")}</span><i data-lucide="radio" class="w-4 h-4 text-amber-400"></i>
          </div>
          <div class="text-2xl font-extrabold text-white">${s.connected_channels_total}</div>
          <div class="flex items-center gap-2 mt-1 text-[11px] text-slate-300">
            <span class="px-1.5 py-0.5 rounded bg-rose-500/15 text-rose-300">YT: ${chPlats.youtube || 0}</span>
            <span class="px-1.5 py-0.5 rounded bg-pink-500/15 text-pink-300">IG: ${chPlats.instagram || 0}</span>
            <span class="px-1.5 py-0.5 rounded bg-blue-500/15 text-blue-300">FB: ${chPlats.facebook || 0}</span>
          </div>
        </div>

        <div class="glass rounded-2xl p-3.5">
          <div class="flex items-center justify-between text-slate-400 text-xs font-medium mb-1">
            <span>${t("stat_in_progress")}</span><i data-lucide="activity" class="w-4 h-4 text-violet-400"></i>
          </div>
          <div class="text-2xl font-extrabold text-white">${s.in_progress_count}</div>
          <div class="mt-1">
            ${d.in_progress.length
              ? `<button onclick="navigate('workflow',{jobId:'${d.in_progress[0].job_id}'})" class="text-[11px] text-indigo-400 hover:underline font-medium">View live render (${fmtSec(d.in_progress[0].elapsed_sec)}) &rarr;</button>`
              : `<span class="text-[11px] text-slate-500">GPU ready for next job</span>`}
          </div>
        </div>
      </div>

      <!-- Language Distribution & Quick-Launch Cards -->
      <div class="grid grid-cols-1 lg:grid-cols-3 gap-3">
        <div class="glass rounded-2xl p-4">
          <h3 class="text-xs font-bold text-white mb-2.5 flex items-center gap-2"><i data-lucide="languages" class="w-4 h-4 text-indigo-400"></i> ${t("published_by_lang")} & Library</h3>
          <div class="space-y-2">
            ${langEntries.length ? langEntries.map(([lg, cnt]) => {
              const pct = Math.min(100, Math.round((cnt / Math.max(1, s.total_productions)) * 100));
              return `
                <div>
                  <div class="flex justify-between text-[11px] mb-0.5"><span class="text-slate-200 font-medium">${lg}</span><span class="text-slate-400">${cnt} videos</span></div>
                  <div class="h-1.5 rounded-full bg-slate-800 overflow-hidden"><div class="h-full lumina-grad rounded-full" style="width:${pct}%"></div></div>
                </div>`;
            }).join("") : `<div class="text-xs text-slate-500">No productions yet.</div>`}
          </div>
        </div>

        <div class="lg:col-span-2 glass rounded-2xl p-4">
          <h3 class="text-xs font-bold text-white mb-2.5 flex items-center gap-2"><i data-lucide="zap" class="w-4 h-4 text-amber-400"></i> ${t("quick_create")} (1-Click Studio Presets)</h3>
          <div class="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
            ${[
              ["documentary", "globe-2", "World Documentary", "GPS Maps + Multi-Lang TTS", "from-indigo-500/20 to-cyan-500/10"],
              ["webseries", "users", "Web Series Episode", "Auto-Reuses Cast & Assets", "from-violet-500/20 to-fuchsia-500/10"],
              ["shortfilm", "clapperboard", "Short Film", "Cinematic 16:9 Story Arc", "from-sky-500/20 to-indigo-500/10"],
              ["skit", "smartphone", "Reel / Short", "9:16 Vertical Viral Reel", "from-amber-500/20 to-orange-500/10"],
              ["music", "music", "Music Video", "Light, Classical, Fusion & More", "from-emerald-500/20 to-teal-500/10"],
              ["dance", "sparkles", "Dance Video", "Movie, Folk & Regional Styles", "from-fuchsia-500/20 to-pink-500/10"],
              ["concert", "radio", "Live Concerts", "Jam, Beach, Classical & Festival", "from-pink-500/20 to-purple-500/10"],
              ["devotional", "flame", "Devotional / Myth", "IMAX Sacred Cinema", "from-orange-500/20 to-red-500/10"],
            ].map(([tab, icon, title, sub, bg]) => `
              <button onclick="navigate('create',{createTab:'${tab}'})" class="text-left p-2.5 rounded-xl bg-gradient-to-br ${bg} border border-slate-700/60 hover:border-indigo-400/70 transition group flex items-center gap-2.5">
                <i data-lucide="${icon}" class="w-4 h-4 text-white shrink-0 group-hover:scale-110 transition"></i>
                <div class="min-w-0">
                  <div class="font-bold text-xs text-white truncate">${title}</div>
                  <div class="text-[10px] text-slate-400 truncate">${sub}</div>
                </div>
              </button>`).join("")}
          </div>
        </div>
      </div>

      <!-- Recent Productions Library -->
      <div>
        <div class="flex items-center justify-between mb-2">
          <h2 class="text-sm font-bold text-white">${t("recent_productions")}</h2>
          <span class="text-xs text-slate-400">${d.productions.length} items</span>
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-5 gap-3.5">
          ${d.productions.slice(0, 12).map((p) => `
            <div class="glass rounded-xl overflow-hidden flex flex-col glass-hover transition">
              <div onclick="navigate('workflow',{prodId:'${p.id}'})" title="Open Workflow: ${p.title}" class="relative aspect-video bg-slate-900/90 overflow-hidden cursor-pointer group flex items-center justify-center">
                ${p.thumbnail_url ? `
                  <img src="${p.thumbnail_url}" aria-hidden="true" class="absolute inset-0 w-full h-full object-cover blur-md opacity-30 scale-110 pointer-events-none" />
                  <img src="${p.thumbnail_url}" class="relative z-10 max-w-full max-h-full w-full h-full object-contain group-hover:scale-[1.03] transition duration-200" />
                ` : `<div class="w-full h-full flex items-center justify-center text-slate-600"><i data-lucide="film" class="w-7 h-7"></i></div>`}
              </div>
              <div class="p-2.5 flex-1 flex flex-col justify-between">
                <div>
                  <div class="flex items-center justify-between gap-1.5 mb-1.5">
                    <div class="flex items-center gap-1 min-w-0">
                      <span class="px-1.5 py-0.5 rounded text-[9px] font-bold uppercase bg-indigo-500/15 text-indigo-500 border border-indigo-500/25 shrink-0">${p.video_type}</span>
                      <span class="px-1.5 py-0.5 rounded text-[9px] font-bold uppercase shrink-0 ${p.status === "completed" ? "bg-emerald-500/15 text-emerald-600 border border-emerald-500/30" : p.status === "in_progress" ? "bg-indigo-500/15 text-indigo-500 border border-indigo-500/30" : "bg-amber-500/15 text-amber-600 border border-amber-500/30"}">${p.status.replace("_", " ")}</span>
                    </div>
                    <button onclick="event.stopPropagation(); togglePublish('${p.id}', ${p.published})" class="px-1.5 py-0.5 rounded text-[9px] font-bold shrink-0 border transition ${p.published ? "bg-emerald-500/20 text-emerald-600 border-emerald-500/35" : "bg-slate-500/10 text-slate-500 border-slate-500/25 hover:bg-indigo-500/15 hover:text-indigo-500"}">
                      ${p.published ? "Published ✓" : "Mark Published"}
                    </button>
                  </div>
                  <button onclick="navigate('workflow',{prodId:'${p.id}'})" class="text-left w-full font-bold text-xs text-white hover:text-indigo-400 truncate block" title="${p.title}">${p.title}</button>
                  <div class="flex flex-wrap gap-1 mt-1">
                    ${p.languages.map((l) => `<span class="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 text-[9px]">${l}</span>`).join("")}
                    <span class="px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 text-[9px]">${p.rendered_scenes}/${p.scene_count} scenes</span>
                  </div>
                </div>
                <div class="flex items-center gap-1.5 mt-2 pt-2 border-t border-slate-800/80">
                  <button onclick="navigate('workflow',{prodId:'${p.id}'})" class="flex-1 py-1 rounded-lg bg-slate-800/90 hover:bg-slate-700 text-[11px] font-semibold text-slate-200 flex items-center justify-center gap-1">
                    <i data-lucide="git-branch" class="w-3 h-3 text-indigo-400"></i> Workflow
                  </button>
                  <button onclick="navigate('timeline',{prodId:'${p.id}'})" class="flex-1 py-1 rounded-lg bg-indigo-600/90 hover:bg-indigo-500 text-[11px] font-semibold text-white flex items-center justify-center gap-1">
                    <i data-lucide="scissors" class="w-3 h-3"></i> Timeline
                  </button>
                  <button onclick="event.stopPropagation(); deleteProduction('${p.id}', '${String(p.title || p.id).replace(/'/g, "\\'")}')" title="Delete production & all artifacts" class="p-1.5 rounded-lg bg-rose-500/15 hover:bg-rose-500/30 text-rose-500 transition shrink-0">
                    <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
                  </button>
                </div>
              </div>
            </div>`).join("")}
        </div>
      </div>
    </div>`;
}

// ============================================================================
// SCREEN 2: PRODUCTION STUDIO (Minimal Clicks + Collapsed Advanced)
// ============================================================================
const TAB_ALLOWED_STYLES = {
  documentary: ["realistic", "vintage_35mm", "watercolor", "oil_painting", "ink_wash", "renaissance_fresco", "noir", "miniature_diorama"],
  tour: ["realistic", "vintage_35mm", "watercolor", "ghibli_anime", "oil_painting", "miniature_diorama", "noir"],
  webseries: ["realistic", "anime", "ghibli_anime", "3d_pixar", "cartoon", "comic_book", "storybook", "mythological_realism", "cyberpunk_scifi", "neon_synthwave", "vintage_35mm", "noir", "claymation", "papercraft"],
  cinema: ["realistic", "vintage_35mm", "mythological_realism", "cyberpunk_scifi", "neon_synthwave", "noir", "anime", "ghibli_anime", "3d_pixar", "comic_book", "oil_painting", "watercolor", "renaissance_fresco", "miniature_diorama"],
  spiritual: ["realistic", "mythological_realism", "watercolor", "oil_painting", "renaissance_fresco", "ink_wash", "ghibli_anime", "storybook", "3d_pixar", "anime"],
  relaxation: ["realistic", "watercolor", "ghibli_anime", "oil_painting", "ink_wash", "storybook", "miniature_diorama", "vintage_35mm", "3d_pixar", "anime"],
  art_culture: ["realistic", "oil_painting", "watercolor", "renaissance_fresco", "ink_wash", "vintage_35mm", "mythological_realism", "storybook", "comic_book", "ghibli_anime", "miniature_diorama", "papercraft", "claymation", "noir"],
  audio_to_video: ["realistic", "anime", "ghibli_anime", "3d_pixar", "storybook", "comic_book", "oil_painting", "watercolor", "mythological_realism", "neon_synthwave", "cyberpunk_scifi", "vintage_35mm"],
  video_dub: ["realistic"],
  footage_enhance: ["realistic"],
  shortfilm: ["realistic", "vintage_35mm", "anime", "ghibli_anime", "3d_pixar", "storybook", "comic_book", "cartoon", "watercolor", "oil_painting", "claymation", "miniature_diorama", "papercraft", "cyberpunk_scifi", "neon_synthwave", "noir", "mythological_realism"],
  skit: ["realistic", "anime", "ghibli_anime", "3d_pixar", "cartoon", "comic_book", "storybook", "claymation", "papercraft"],
  music: ["realistic", "anime", "ghibli_anime", "3d_pixar", "cyberpunk_scifi", "neon_synthwave", "psytrance_concert", "watercolor", "oil_painting", "vintage_35mm", "comic_book", "noir"],
  dance: ["realistic", "anime", "3d_pixar", "cyberpunk_scifi", "neon_synthwave", "psytrance_concert", "cartoon", "comic_book"],
  concert: ["psytrance_concert", "realistic", "neon_synthwave", "cyberpunk_scifi", "vintage_35mm", "anime"],
  devotional: ["mythological_realism", "realistic", "oil_painting", "renaissance_fresco", "watercolor", "ink_wash", "ghibli_anime", "3d_pixar", "anime"],
};

const TOUR_GENRES = [
  ["city_tour", "City Tour"],
  ["top_10", "Top 10 Attractions"],
  ["itinerary", "Multi-Day Itinerary"],
  ["city_tourism_guide", "Tourism & Landmarks"],
  ["culture_traditions", "Culture & Heritage Tour"],
  ["wildlife", "History & Wildlife Tour"],
  ["nature", "Nature & Scenic Tour"],
  ["tranquil_escapes", "Wellness, Retreats & Relaxation"],
  ["food_street", "Nightlife & Food Trail"],
  ["spiritual_tour", "Spiritual & Pilgrimage Tour"],
  ["romantic_tour", "Romantic / Honeymoon Tour"],
];

const WORLD_LANDMARK_PRESETS = [
  // National Parks & Nature Trails
  { id: "yosemite", cat: "parks", name: "Yosemite National Park", country: "USA", continent: "North America", region: "California", gps: "37.8651° N, 119.5383° W" },
  { id: "yellowstone", cat: "parks", name: "Yellowstone National Park", country: "USA", continent: "North America", region: "Wyoming", gps: "44.4280° N, 110.5885° W" },
  { id: "grand_canyon", cat: "parks", name: "Grand Canyon National Park", country: "USA", continent: "North America", region: "Arizona", gps: "36.1069° N, 112.1129° W" },
  { id: "banff", cat: "parks", name: "Banff & Lake Louise", country: "Canada", continent: "North America", region: "Alberta", gps: "51.4254° N, 116.1773° W" },
  { id: "patagonia", cat: "parks", name: "Torres del Paine", country: "Chile", continent: "South America", region: "Patagonia", gps: "50.9423° S, 73.4068° W" },
  { id: "dolomites", cat: "parks", name: "Dolomites Alpine Trails", country: "Italy", continent: "Europe", region: "South Tyrol", gps: "46.5405° N, 12.1357° E" },
  { id: "lauterbrunnen", cat: "parks", name: "Swiss Alps — Lauterbrunnen", country: "Switzerland", continent: "Europe", region: "Bernese Oberland", gps: "46.5935° N, 7.9091° E" },
  { id: "serengeti", cat: "parks", name: "Serengeti National Park", country: "Tanzania", continent: "Africa", region: "East Africa", gps: "2.3333° S, 34.8333° E" },
  { id: "zhangjiajie", cat: "parks", name: "Zhangjiajie National Forest", country: "China", continent: "Asia", region: "Hunan", gps: "29.3249° N, 110.4343° E" },
  { id: "valley_flowers", cat: "parks", name: "Valley of Flowers & Jim Corbett", country: "India", continent: "Asia", region: "Uttarakhand", gps: "30.7280° N, 79.6053° E" },
  // Fjords, Coasts & Waterfalls
  { id: "geirangerfjord", cat: "fjords", name: "Geirangerfjord", country: "Norway", continent: "Europe", region: "Western Norway", gps: "62.1008° N, 7.2059° E" },
  { id: "lofoten", cat: "fjords", name: "Lofoten Islands", country: "Norway", continent: "Europe", region: "Arctic Norway", gps: "68.2086° N, 13.8825° E" },
  { id: "milford_sound", cat: "fjords", name: "Milford Sound", country: "New Zealand", continent: "Oceania", region: "Fiordland", gps: "44.6414° S, 167.8974° E" },
  { id: "halong_bay", cat: "fjords", name: "Ha Long Bay", country: "Vietnam", continent: "Asia", region: "Quang Ninh", gps: "20.9101° N, 107.1839° E" },
  { id: "iguazu", cat: "fjords", name: "Iguazu Falls", country: "Argentina / Brazil", continent: "South America", region: "Misiones", gps: "25.6953° S, 54.4367° W" },
  { id: "plitvice", cat: "fjords", name: "Plitvice Lakes", country: "Croatia", continent: "Europe", region: "Lika", gps: "44.8654° N, 15.5820° E" },
  { id: "amalfi", cat: "fjords", name: "Amalfi Coast", country: "Italy", continent: "Europe", region: "Campania", gps: "40.6333° N, 14.6029° E" },
  { id: "maldives", cat: "fjords", name: "Maldives Coral Lagoon", country: "Maldives", continent: "Asia", region: "Indian Ocean", gps: "3.2028° N, 73.2207° E" },
  // UNESCO World Heritage & Structures
  { id: "taj_mahal", cat: "heritage", name: "Taj Mahal, Agra", country: "India", continent: "Asia", region: "Uttar Pradesh", gps: "27.1751° N, 78.0421° E" },
  { id: "hampi", cat: "heritage", name: "Hampi Vijayanagara Ruins", country: "India", continent: "Asia", region: "Karnataka", gps: "15.3350° N, 76.4600° E" },
  { id: "machu_picchu", cat: "heritage", name: "Machu Picchu", country: "Peru", continent: "South America", region: "Cusco", gps: "13.1631° S, 72.5450° W" },
  { id: "petra", cat: "heritage", name: "Petra Treasury", country: "Jordan", continent: "Asia", region: "Ma'an", gps: "30.3285° N, 35.4444° E" },
  { id: "angkor_wat", cat: "heritage", name: "Angkor Wat", country: "Cambodia", continent: "Asia", region: "Siem Reap", gps: "13.4125° N, 103.8670° E" },
  { id: "colosseum", cat: "heritage", name: "Colosseum, Rome", country: "Italy", continent: "Europe", region: "Lazio", gps: "41.8902° N, 12.4922° E" },
  { id: "alhambra", cat: "heritage", name: "Alhambra, Granada", country: "Spain", continent: "Europe", region: "Andalusia", gps: "37.1761° N, 3.5881° W" },
  { id: "acropolis", cat: "heritage", name: "Acropolis of Athens", country: "Greece", continent: "Europe", region: "Attica", gps: "37.9715° N, 23.7257° E" },
  { id: "kyoto_arashiyama", cat: "heritage", name: "Kyoto Arashiyama & Kinkaku-ji", country: "Japan", continent: "Asia", region: "Kansai", gps: "35.0394° N, 135.7292° E" },
  { id: "giza_pyramids", cat: "heritage", name: "Great Pyramids of Giza", country: "Egypt", continent: "Africa", region: "Giza", gps: "29.9792° N, 31.1342° E" },
];

function _renderWorldLandmarkPicker(tabId) {
  const defaultCat = tabId === "art_culture" ? "heritage" : "parks";
  const curCat = state.landmarkFilter || defaultCat;
  const curVal = state.selectedLandmark || "";
  const items = WORLD_LANDMARK_PRESETS.filter((x) => x.cat === curCat);
  return `
    <div class="p-3.5 rounded-2xl bg-slate-900/40 border border-emerald-500/25 space-y-2.5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <span class="text-[11px] font-bold uppercase tracking-wider text-emerald-400">🌍 World Parks, Trails &amp; Heritage Backdrops (Name + GPS)</span>
          ${curVal ? `<span class="px-2 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-500/30 text-[10px] font-semibold text-emerald-300">${escapeHtml(curVal)}</span>
          <button type="button" onclick="clearWorldLandmark()" class="text-[10px] text-slate-400 hover:text-rose-400 font-semibold">✕ Clear</button>` : ""}
        </div>
        <div class="flex flex-wrap gap-1">
          ${[
            ["parks", "🏞️ Parks & Trails"],
            ["fjords", "🌊 Fjords & Water"],
            ["heritage", "🏛️ UNESCO Heritage"],
          ].map(([cid, lbl]) => `
            <button type="button" onclick="setLandmarkFilter('${cid}')" class="px-2 py-0.5 rounded-lg text-[10px] font-bold border transition ${curCat === cid ? "chip-active border-transparent" : "border-slate-700/80 bg-slate-900/70 text-slate-400 hover:text-white"}">${lbl}</button>`).join("")}
        </div>
      </div>
      <div class="flex flex-wrap gap-1.5">
        ${items.map((lm) => {
          const full = `${lm.name}, ${lm.country} (${lm.gps})`;
          const act = curVal === full;
          return `<button type="button" onclick="selectWorldLandmark('${lm.id}')" title="${escapeHtml(full)}" class="chip px-2.5 py-1 rounded-lg text-[11px] font-semibold border border-slate-700/80 ${act ? "chip-active" : "bg-slate-900/70 text-slate-300 hover:text-white"}">
            <span>${escapeHtml(lm.name)}</span>
            <span class="ml-1 text-[9px] font-mono ${act ? "text-white/80" : "text-slate-400"}">${escapeHtml(lm.gps)}</span>
          </button>`;
        }).join("")}
        ${_renderUserPresetChips("world_landmarks", "landmark_gps", curVal, "selectCustomWorldLandmark", "Park / Trail / Heritage + GPS", false)}
      </div>
    </div>`;
}


const REGIONAL_MUSIC_GENRES = {
  Telugu: ["Carnatic Classical", "Tollywood Melody", "Telugu Janapada Folk", "Hindustani Classical"],
  Tamil: ["Carnatic Classical", "Kollywood Melody", "Tamil Gaana / Folk", "Hindustani Classical"],
  Hindi: ["Hindustani Classical", "Ghazal", "Bollywood Retro", "Punjabi Sufi", "Carnatic Classical"],
  Kannada: ["Carnatic Classical", "Sandalwood Melody", "Bhavageethe", "Hindustani Classical"],
  Malayalam: ["Carnatic Classical", "Mappila / Folk", "Mollywood Melody", "Sopana Sangeetham"],
  Spanish: ["Flamenco", "Latin Jazz", "Bossa Nova", "Reggaeton / Latin Pop"],
  French: ["Chanson Française", "French Jazz / Gypsy", "French Electronic"],
  Japanese: ["Japanese City Pop", "Koto & Shakuhachi Traditional", "Anime Orchestral OST"],
  English: ["Western Classical", "Country / Folk", "Rock Ballad", "Blues / Soul"],
};

const REGIONAL_DANCE_TYPES = {
  Telugu: ["Kuchipudi", "Tollywood Mass / Melody", "Perini / Lambadi Folk", "Bharatanatyam"],
  Tamil: ["Bharatanatyam", "Kollywood Kuthu", "Karagattam / Kavadi Folk"],
  Hindi: ["Kathak", "Bollywood", "Garba / Dandiya", "Bhangra", "Odissi"],
  Kannada: ["Bharatanatyam", "Yakshagana / Dollu Kunitha", "Sandalwood Cinematic"],
  Malayalam: ["Mohiniyattam", "Kathakali", "Thiruvathira Folk"],
  Spanish: ["Flamenco", "Salsa / Bachata", "Tango"],
  French: ["Classical Ballet", "French Contemporary", "Cabaret Jazz"],
  Japanese: ["Yosakoi", "Nihon Buyo / Traditional", "J-Pop Choreography"],
  English: ["Ballroom / Waltz", "Jazz / Tap", "Broadway / Musical", "Freestyle"],
};

const LONG_DURATION_PRESETS = [
  [30, "30s"], [60, "1m"], [120, "2m"], [180, "3m"], [240, "4m"], [300, "5m"],
  [360, "6m"], [420, "7m"], [480, "8m"], [540, "9m"], [600, "10m"],
  [900, "15m"], [1200, "20m"], [1500, "25m"], [1800, "30m"],
  [3600, "1 hr"], [5400, "1.5 hr"], [7200, "2 hr"], [9000, "2.5 hr"], [10800, "3 hr"],
];

window.selectCreateTab = (tab) => {
  if (state.userPrefsLoaded && state.createTab && state.createTab !== tab) {
    _persistUserTabPrefs("last_used", state.createTab);
  }
  state.createTab = tab;
  state.selectedFormat = tab === "skit" ? "short" : "long";
  if (tab === "skit" && state.selectedDuration > 90) {
    state.selectedDuration = 30;
    state.selectedDurCustom = false;
  }
  const savedForTab = state.userPrefs?.last_used?.[tab] || state.userPrefs?.defaults?.[tab];
  if (savedForTab) {
    _applyCreateTabSettings(savedForTab, tab);
  }
  const allowed = TAB_ALLOWED_STYLES[tab] || ["realistic"];
  if (tab === "concert" && !savedForTab?.selectedStyle) {
    const isPsy = state.selectedConcertType === "Festival Concert" || state.selectedConcertGenre === "EDM / Festival";
    state.selectedStyle = isPsy ? "psytrance_concert" : "realistic";
  }
  else if (tab === "devotional" && !savedForTab?.selectedStyle) state.selectedStyle = "mythological_realism";
  else if (!allowed.includes(state.selectedStyle)) state.selectedStyle = allowed[0];
  render();
};
window.setStyleChip = (st) => {
  const allowed = TAB_ALLOWED_STYLES[state.createTab] || ["realistic"];
  if (!allowed.includes(st)) return;
  state.selectedStyle = st;
  render();
};
window.setMusicGenreChip = (g) => { state.selectedMusicGenre = g; render(); };
window.onCustomMusicGenreInput = (v) => { state.customMusicGenre = v; };
window.setDanceTypeChip = (d) => { state.selectedDanceType = d; render(); };
window.onCustomDanceTypeInput = (v) => { state.customDanceType = v; };
window.setConcertTypeChip = (c) => {
  state.selectedConcertType = c;
  state.customConcertType = "";
  if (c === "Festival Concert") state.selectedStyle = "psytrance_concert";
  else if (["Indoor Concert", "Jam Session", "Classical Concert", "Unplugged / Rooftop Live", "Outdoor Concert", "Beach Concert"].includes(c) || c.includes("Cultural")) {
    state.selectedStyle = "realistic";
  }
  render();
};
window.onCustomConcertTypeInput = (v) => { state.customConcertType = v; };
window.setConcertGenreChip = (g) => {
  state.selectedConcertGenre = g;
  if (g === "EDM / Festival") state.selectedStyle = "psytrance_concert";
  else if (state.selectedStyle === "psytrance_concert") state.selectedStyle = "realistic";
  render();
};
window.setConcertEnergyChip = (e) => {
  state.selectedConcertEnergy = e;
  if (e === "club_drop") state.selectedStyle = "psytrance_concert";
  render();
};
window.setConcertPerformerChip = (p) => { state.selectedConcertPerformer = p; render(); };
window.toggleConcertEnglishFusion = (checked) => { state.concertEnglishFusion = Boolean(checked); render(); };
window.toggleCustomScriptBox = () => { state.showCustomScript = !state.showCustomScript; render(); };
window.onCreateCustomScriptInput = (v) => { state.createCustomScript = v; };
window.toggleCreatePolishScript = (checked) => { state.createPolishScript = Boolean(checked); };
window.setReelCategoryChip = (v) => { state.selectedReelCategory = v; render(); };
window.setReelSettingChip = (v) => { state.selectedReelSetting = v; render(); };
window.setReelToneChip = (v) => { state.selectedReelTone = v; render(); };
window.onCustomReelLocaleInput = (v) => { state.customReelLocale = v; };
window.setCultureChip = (c) => {
  state.selectedCulture = c;
  const pack = _getActiveCulturePack();
  if (pack?.reel_categories?.length && !pack.reel_categories.some((x) => x.id === state.selectedReelCategory)) {
    state.selectedReelCategory = pack.reel_categories[0].id;
  }
  if (pack?.reel_settings?.length && !pack.reel_settings.some((x) => x.id === state.selectedReelSetting)) {
    state.selectedReelSetting = pack.reel_settings[0].id;
  }
  if (pack?.concert?.genres?.length && !pack.concert.genres.includes(state.selectedConcertGenre)) {
    state.selectedConcertGenre = pack.concert.genres[0];
  }
  render();
};

function _resolveCultureCode() {
  const presets = state.culturePresets || {};
  if (state.selectedCulture && state.selectedCulture !== "auto" && presets.cultures?.[state.selectedCulture]) {
    return state.selectedCulture;
  }
  const primLang = state.selectedLangs?.[0] || "English";
  return (presets.language_to_culture || {})[primLang] || "western";
}

function _getActiveCulturePack() {
  const presets = state.culturePresets || {};
  const code = _resolveCultureCode();
  return (presets.cultures || {})[code] || (presets.cultures || {}).western || null;
}

function _getEffectiveAccess() {
  const base = state.userAccess || {
    role_code: "super_admin",
    role_name: "Super Admin",
    max_cultures: 0,
    max_languages: 0,
    allowed_tabs: ["documentary", "tour", "webseries", "shortfilm", "skit", "music", "dance", "concert", "devotional"],
    can_manage_presets: true,
    can_manage_users: true,
    permissions: {
      productions: ["read", "create", "delete"],
      publishing: ["read", "create", "delete"],
      media_studio: ["read", "create", "delete"],
      presets: ["read", "create", "delete"],
      admin: ["read", "create", "delete"],
    },
    selected_cultures: [],
    selected_languages: [],
  };
  if (state.previewRoleCode && state.rbacData?.roles) {
    const pr = state.rbacData.roles.find((r) => r.code === state.previewRoleCode);
    if (pr) {
      const allT = ["documentary", "tour", "webseries", "shortfilm", "skit", "music", "dance", "concert", "devotional"];
      const tabs = (pr.allowed_tabs || []).includes("*") ? allT : (pr.allowed_tabs || []);
      return {
        ...base,
        role_code: pr.code,
        role_name: pr.name,
        max_cultures: pr.max_cultures || 0,
        max_languages: pr.max_languages || 0,
        allowed_tabs: tabs.length ? tabs : ["skit"],
        can_manage_presets: Boolean(pr.can_manage_presets),
        can_manage_users: Boolean(pr.can_manage_users),
        permissions: pr.permissions || {},
      };
    }
  }
  return base;
}

function _getVisibleCultures() {
  const presets = state.culturePresets?.cultures || {};
  const allCodes = Object.keys(presets);
  const eff = _getEffectiveAccess();
  if (eff.selected_cultures && eff.selected_cultures.length > 0) {
    const filtered = allCodes.filter((c) => eff.selected_cultures.includes(c));
    if (filtered.length) return filtered;
  }
  return allCodes;
}

function _getVisibleLanguages(allLangs) {
  const eff = _getEffectiveAccess();
  if (eff.selected_languages && eff.selected_languages.length > 0) {
    const filtered = allLangs.filter((l) => eff.selected_languages.includes(l));
    if (filtered.length) return filtered;
  }
  return allLangs;
}

function _renderCulturePillBar() {
  const presets = state.culturePresets;
  if (!presets || !presets.cultures) return "";
  const eff = _getEffectiveAccess();
  const visCodes = _getVisibleCultures();
  const resolved = visCodes.includes(_resolveCultureCode()) ? _resolveCultureCode() : visCodes[0];
  const srcBadge = presets.source === "postgres" ? "DB" : "JSON";
  if (visCodes.length <= 1 && !eff.can_manage_presets) return "";
  return `
    <div class="flex flex-wrap items-center justify-between gap-1.5 pb-1.5 border-b border-slate-800/70">
      <div class="flex flex-wrap items-center gap-1.5">
        <span class="text-[10px] font-bold uppercase tracking-wider text-slate-400 mr-1">Region / Culture:</span>
        ${visCodes.length > 1 ? `<button onclick="setCultureChip('auto')" class="chip px-2 py-1 rounded-md text-[11px] font-semibold border border-slate-700/80 ${state.selectedCulture === "auto" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">✨ Auto (${presets.cultures[resolved]?.label || resolved})</button>` : ""}
        ${visCodes.map((code) => `
          <button onclick="setCultureChip('${code}')" class="chip px-2 py-1 rounded-md text-[11px] font-semibold border border-slate-700/80 ${(state.selectedCulture === code || visCodes.length === 1) ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${presets.cultures[code]?.label || code}</button>
        `).join("")}
      </div>
      ${eff.can_manage_presets ? `<button type="button" onclick="openPresetManager()" class="px-2 py-1 rounded-md text-[10px] font-bold bg-indigo-500/15 text-indigo-400 border border-indigo-500/30 hover:bg-indigo-500/25 shrink-0">⚙️ Manage Presets (${srcBadge})</button>` : ""}
    </div>`;
}

window.openAccountRbacModal = async (activeTab = "prefs", editRoleCode = null) => {
  const isAdmin = Boolean(state.userAccess?.can_manage_users);
  if (isAdmin && !state.rbacData) {
    try {
      const r = await fetch("/api/admin/rbac");
      if (r.ok) state.rbacData = await r.json();
    } catch {}
  }
  let modal = document.getElementById("account-rbac-modal");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "account-rbac-modal";
    modal.className = "fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4";
    document.body.appendChild(modal);
  }
  modal.classList.remove("hidden");
  const acc = state.userAccess || _getEffectiveAccess();
  const presets = state.culturePresets || { cultures: {}, language_to_culture: {} };
  const allCultureCodes = Object.keys(presets.cultures || {});
  const allLangs = ["English", "Telugu", "Hindi", "Tamil", "Kannada", "Malayalam", "Spanish", "French", "Japanese", "Korean", "German", "Arabic"];
  const allTabsMeta = [
    ["documentary", "Documentaries"], ["tour", "Tours & Travel"], ["webseries", "Web Series"],
    ["shortfilm", "Short Film"], ["skit", "Reel"], ["music", "Music"],
    ["dance", "Dance"], ["concert", "Concerts"], ["devotional", "Devotional"],
  ];
  const permScreens = [
    ["productions", "Productions & Workflow"],
    ["publishing", "Channels & Publishing"],
    ["media_studio", "Image / Music / Timeline"],
    ["billing", "Billing & Credits (Stripe/PayPal)"],
    ["analytics", "Usage Analytics & Benchmarks"],
    ["presets", "Culture Presets"],
    ["admin", "Roles & User Admin"],
  ];

  let bodyHtml = "";
  if (activeTab === "prefs") {
    const selC = acc.selected_cultures || [];
    const selL = acc.selected_languages || [];
    const maxCTxt = acc.max_cultures > 0 ? `max ${acc.max_cultures}` : "Unlimited (leave empty for All)";
    const maxLTxt = acc.max_languages > 0 ? `max ${acc.max_languages}` : "Unlimited (leave empty for All)";
    bodyHtml = `
      <div class="space-y-4">
        <div class="p-3 rounded-xl bg-slate-900/70 border border-slate-800 flex flex-wrap items-center justify-between gap-2">
          <div>
            <div class="text-xs font-bold text-white">Your Role: <span class="text-indigo-400">${acc.role_name}</span></div>
            <div class="text-[11px] text-slate-400">Select the cultures &amp; languages you want visible across all Studio tabs.</div>
          </div>
          ${isAdmin ? `
          <div class="flex items-center gap-1.5">
            <span class="text-[10px] font-bold uppercase text-slate-400">Preview as Role:</span>
            <select onchange="setPreviewRole(this.value)" class="bg-slate-950 border border-slate-700 rounded-lg px-2 py-1 text-xs text-white">
              <option value="" ${!state.previewRoleCode ? "selected" : ""}>My Real Role (${acc.role_name})</option>
              ${(state.rbacData?.roles || []).map((r) => `<option value="${r.code}" ${state.previewRoleCode === r.code ? "selected" : ""}>${r.name}</option>`).join("")}
            </select>
          </div>` : ""}
        </div>
        <div>
          <div class="text-[11px] font-bold uppercase text-slate-400 mb-2">Preferred Cultures <span class="font-normal normal-case text-slate-500">(${maxCTxt})</span></div>
          <div class="flex flex-wrap gap-2">
            ${allCultureCodes.map((c) => `
              <label class="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-700 bg-slate-900 text-xs text-white cursor-pointer">
                <input type="checkbox" name="pref-culture" value="${c}" ${selC.includes(c) ? "checked" : ""} class="accent-indigo-500" />
                <span>${presets.cultures[c]?.label || c}</span>
              </label>
            `).join("")}
          </div>
        </div>
        <div>
          <div class="text-[11px] font-bold uppercase text-slate-400 mb-2">Preferred Languages <span class="font-normal normal-case text-slate-500">(${maxLTxt})</span></div>
          <div class="flex flex-wrap gap-2">
            ${allLangs.map((lg) => `
              <label class="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-700 bg-slate-900 text-xs text-white cursor-pointer">
                <input type="checkbox" name="pref-lang" value="${lg}" ${selL.includes(lg) ? "checked" : ""} class="accent-indigo-500" />
                <span>${lg}</span>
              </label>
            `).join("")}
          </div>
        </div>
        <div class="flex justify-end gap-2 pt-2 border-t border-slate-800">
          <button type="button" onclick="saveMyPreferences(true)" class="px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-800 text-slate-300 hover:bg-slate-700">Show All (Reset)</button>
          <button type="button" onclick="saveMyPreferences(false)" class="px-4 py-1.5 rounded-lg text-xs font-bold bg-indigo-600 hover:bg-indigo-500 text-white">💾 Save My Preferences</button>
        </div>
      </div>`;
  } else if (activeTab === "roles" && isAdmin) {
    const roles = state.rbacData?.roles || [];
    const rCode = editRoleCode || roles[0]?.code || "__new__";
    const isNew = rCode === "__new__";
    const curR = isNew
      ? { code: "reels_creator", name: "Reels Creator", max_cultures: 1, max_languages: 2, allowed_tabs: ["skit"], can_manage_presets: false, can_manage_users: false, permissions: { productions: ["read", "create"], publishing: ["read"], media_studio: ["read"], presets: ["read"], admin: [] } }
      : (roles.find((r) => r.code === rCode) || roles[0]);
    const rTabs = (curR.allowed_tabs || []).includes("*") ? allTabsMeta.map(([k]) => k) : (curR.allowed_tabs || []);
    const rPerms = curR.permissions || {};
    bodyHtml = `
      <div class="space-y-3.5">
        <div class="flex flex-wrap items-center gap-1.5 pb-2 border-b border-slate-800">
          ${roles.map((r) => `
            <button type="button" onclick="openAccountRbacModal('roles','${r.code}')" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700 ${rCode === r.code ? "chip-active" : "bg-slate-900 text-slate-300"}">${r.name}</button>
          `).join("")}
          <button type="button" onclick="openAccountRbacModal('roles','__new__')" class="px-2.5 py-1 rounded-lg text-xs font-bold border border-emerald-500/50 ${isNew ? "bg-emerald-600 text-white" : "bg-emerald-500/15 text-emerald-400"}">+ New Custom Role</button>
        </div>
        <div class="grid grid-cols-2 md:grid-cols-4 gap-3">
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Role Code</label>
            <input id="rb-code" value="${curR.code || ""}" ${isNew ? "" : "readonly"} class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white ${isNew ? "" : "opacity-60"}" />
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Role Name</label>
            <input id="rb-name" value="${curR.name || ""}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white" />
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Max Cultures (0=All)</label>
            <input id="rb-max-c" type="number" min="0" value="${curR.max_cultures ?? 2}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white" />
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Max Languages (0=All)</label>
            <input id="rb-max-l" type="number" min="0" value="${curR.max_languages ?? 3}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white" />
          </div>
        </div>
        <div>
          <div class="text-[10px] font-bold uppercase text-slate-400 mb-1.5">Visible Studio Tabs (What this role can see &amp; create)</div>
          <div class="flex flex-wrap gap-2">
            ${allTabsMeta.map(([tid, tlbl]) => `
              <label class="flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-slate-700 bg-slate-900 text-xs text-white cursor-pointer">
                <input type="checkbox" name="rb-tab" value="${tid}" ${rTabs.includes(tid) ? "checked" : ""} class="accent-indigo-500" />
                <span>${tlbl}</span>
              </label>
            `).join("")}
          </div>
        </div>
        <div>
          <div class="text-[10px] font-bold uppercase text-slate-400 mb-1.5">Screen Permissions Matrix (Read / Create / Delete)</div>
          <div class="rounded-xl border border-slate-800 overflow-hidden">
            <table class="w-full text-xs text-left">
              <thead class="bg-slate-900 text-slate-400 text-[10px] uppercase">
                <tr><th class="px-3 py-2">Screen / Module</th><th class="px-3 py-2 text-center">Read</th><th class="px-3 py-2 text-center">Create / Edit</th><th class="px-3 py-2 text-center">Delete</th></tr>
              </thead>
              <tbody class="divide-y divide-slate-800/80">
                ${permScreens.map(([scId, scLbl]) => {
                  const arr = rPerms[scId] || [];
                  return `
                    <tr class="bg-slate-950/60">
                      <td class="px-3 py-2 font-semibold text-white">${scLbl}</td>
                      ${["read", "create", "delete"].map((act) => `
                        <td class="px-3 py-2 text-center"><input type="checkbox" name="rb-perm-${scId}" value="${act}" ${arr.includes(act) ? "checked" : ""} class="accent-indigo-500 w-3.5 h-3.5" /></td>
                      `).join("")}
                    </tr>`;
                }).join("")}
              </tbody>
            </table>
          </div>
        </div>
        <div class="flex items-center justify-between pt-2 border-t border-slate-800">
          <div>
            ${!isNew && !["super_admin", "super_user", "user"].includes(curR.code) ? `<button type="button" onclick="deleteAdminRole('${curR.code}')" class="px-3 py-1.5 rounded-lg text-xs font-bold bg-rose-500/15 text-rose-400 border border-rose-500/30">🗑 Delete Role</button>` : ""}
          </div>
          <button type="button" onclick="saveAdminRole()" class="px-4 py-1.5 rounded-lg text-xs font-bold bg-indigo-600 hover:bg-indigo-500 text-white">💾 Save Role to PostgreSQL</button>
        </div>
      </div>`;
  } else if (activeTab === "orgs" && isAdmin) {
    const orgs = state.rbacData?.organizations || [];
    const roles = state.rbacData?.roles || [];
    const oId = editRoleCode || orgs[0]?.id || "__new__";
    const isNew = oId === "__new__";
    const curO = isNew
      ? { id: "org_acme_media", name: "Acme Media Studios", org_type: "enterprise", plan: "enterprise", domain: "acmemedia.com", sso_provider: "google_workspace", default_role_code: "user" }
      : (orgs.find((o) => o.id === oId) || orgs[0] || {});
    bodyHtml = `
      <div class="space-y-3.5">
        <div class="flex flex-wrap items-center gap-1.5 pb-2 border-b border-slate-800">
          ${orgs.map((o) => `
            <button type="button" onclick="openAccountRbacModal('orgs','${o.id}')" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700 ${oId === o.id ? "chip-active" : "bg-slate-900 text-slate-300"}">${o.org_type === "enterprise" ? "🏢" : "👤"} ${o.name} (${o.user_count || 0})</button>
          `).join("")}
          <button type="button" onclick="openAccountRbacModal('orgs','__new__')" class="px-2.5 py-1 rounded-lg text-xs font-bold border border-emerald-500/50 ${isNew ? "bg-emerald-600 text-white" : "bg-emerald-500/15 text-emerald-400"}">+ New Enterprise Org</button>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Organization ID</label>
            <input id="org-id" value="${curO.id || ""}" ${isNew ? "" : "readonly"} class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white ${isNew ? "" : "opacity-60"}" />
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Organization Name</label>
            <input id="org-name" value="${curO.name || ""}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white" />
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Account Type</label>
            <select id="org-type" ${curO.id === "org_personal" ? "disabled" : ""} class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white">
              <option value="enterprise" ${curO.org_type === "enterprise" ? "selected" : ""}>🏢 Enterprise Organization</option>
              <option value="personal" ${curO.org_type === "personal" ? "selected" : ""}>👤 Personal Creators Pool</option>
            </select>
          </div>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">SSO Email Domain (Auto-Route)</label>
            <input id="org-domain" value="${curO.domain || ""}" placeholder="e.g. acmemedia.com" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white" />
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Enterprise SSO Provider (Future-Ready)</label>
            <select id="org-sso" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white">
              ${[["none", "None (Standard Login)"], ["google_workspace", "Google Workspace SSO"], ["azure_ad", "Microsoft Entra ID (Azure AD)"], ["okta", "Okta SAML / OIDC"], ["oidc", "Generic OIDC"], ["saml", "Generic SAML 2.0"]].map(([v, l]) => `<option value="${v}" ${(curO.sso_provider || "none") === v ? "selected" : ""}>${l}</option>`).join("")}
            </select>
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Default Role for New Members</label>
            <select id="org-def-role" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white">
              ${roles.map((r) => `<option value="${r.code}" ${(curO.default_role_code || "user") === r.code ? "selected" : ""}>${r.name}</option>`).join("")}
            </select>
          </div>
        </div>
        <div class="flex items-center justify-between pt-2 border-t border-slate-800">
          <div>
            ${!isNew && curO.id !== "org_personal" ? `<button type="button" onclick="deleteAdminOrg('${curO.id}')" class="px-3 py-1.5 rounded-lg text-xs font-bold bg-rose-500/15 text-rose-400 border border-rose-500/30">🗑 Delete Organization</button>` : ""}
          </div>
          <button type="button" onclick="saveAdminOrg()" class="px-4 py-1.5 rounded-lg text-xs font-bold bg-indigo-600 hover:bg-indigo-500 text-white">💾 Save Organization</button>
        </div>
      </div>`;
  } else if (activeTab === "users" && isAdmin) {
    const roles = state.rbacData?.roles || [];
    const orgs = state.rbacData?.organizations || [];
    const users = state.rbacData?.users || [];
    bodyHtml = `
      <div class="space-y-3">
        <div class="text-xs text-slate-400">Assign any organization (Personal vs Enterprise) and built-in or custom role to each user. Changes persist immediately in PostgreSQL.</div>
        <div class="rounded-xl border border-slate-800 overflow-hidden">
          <table class="w-full text-xs text-left">
            <thead class="bg-slate-900 text-slate-400 text-[10px] uppercase">
              <tr><th class="px-3 py-2">User</th><th class="px-3 py-2">Organization</th><th class="px-3 py-2">Assigned Role</th><th class="px-3 py-2">Cultures / Languages</th><th class="px-3 py-2 text-right">Action</th></tr>
            </thead>
            <tbody class="divide-y divide-slate-800">
              ${users.map((u, idx) => `
                <tr class="bg-slate-950/60">
                  <td class="px-3 py-2.5"><div class="font-bold text-white">${u.name || u.email}</div><div class="text-[10px] text-slate-400">${u.email}</div></td>
                  <td class="px-3 py-2.5">
                    <select id="admin-u-org-${idx}" class="bg-slate-900 border border-slate-700 rounded-lg px-2 py-1 text-xs text-white">
                      ${orgs.map((o) => `<option value="${o.id}" ${(u.org_id || "org_personal") === o.id ? "selected" : ""}>${o.org_type === "enterprise" ? "🏢" : "👤"} ${o.name}</option>`).join("")}
                    </select>
                  </td>
                  <td class="px-3 py-2.5">
                    <select id="admin-u-role-${idx}" class="bg-slate-900 border border-slate-700 rounded-lg px-2 py-1 text-xs text-white">
                      ${roles.map((r) => `<option value="${r.code}" ${u.role_code === r.code ? "selected" : ""}>${r.name}</option>`).join("")}
                    </select>
                  </td>
                  <td class="px-3 py-2.5 text-[11px] text-slate-300">
                    <div>Cultures: ${(u.selected_cultures || []).join(", ") || "All"}</div>
                    <div>Languages: ${(u.selected_languages || []).join(", ") || "All"}</div>
                  </td>
                  <td class="px-3 py-2.5 text-right">
                    <button type="button" onclick="saveAdminUserRole('${u.email}', ${idx})" class="px-3 py-1 rounded-lg text-[11px] font-bold bg-indigo-600 hover:bg-indigo-500 text-white">Save</button>
                  </td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>`;
  }

  modal.innerHTML = `
    <div class="w-full max-w-4xl max-h-[90vh] rounded-2xl bg-slate-950 border border-slate-700 shadow-2xl flex flex-col overflow-hidden">
      <div class="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between">
        <div class="flex flex-wrap items-center gap-2">
          <button type="button" onclick="openAccountRbacModal('prefs')" class="px-3 py-1.5 rounded-lg text-xs font-bold ${activeTab === "prefs" ? "bg-indigo-600 text-white" : "bg-slate-900 text-slate-300"}">🌍 My Culture &amp; Languages</button>
          ${isAdmin ? `<button type="button" onclick="openAccountRbacModal('orgs')" class="px-3 py-1.5 rounded-lg text-xs font-bold ${activeTab === "orgs" ? "bg-indigo-600 text-white" : "bg-slate-900 text-slate-300"}">🏢 Organizations &amp; SSO</button>` : ""}
          ${isAdmin ? `<button type="button" onclick="openAccountRbacModal('roles')" class="px-3 py-1.5 rounded-lg text-xs font-bold ${activeTab === "roles" ? "bg-indigo-600 text-white" : "bg-slate-900 text-slate-300"}">🛡️ Roles &amp; Permissions</button>` : ""}
          ${isAdmin ? `<button type="button" onclick="openAccountRbacModal('users')" class="px-3 py-1.5 rounded-lg text-xs font-bold ${activeTab === "users" ? "bg-indigo-600 text-white" : "bg-slate-900 text-slate-300"}">👥 Users</button>` : ""}
        </div>
        <button type="button" onclick="closeAccountRbacModal()" class="px-2.5 py-1 rounded-lg text-xs font-bold bg-slate-800 text-slate-300 hover:bg-slate-700">✕ Close</button>
      </div>
      <div class="p-5 overflow-y-auto">${bodyHtml}</div>
    </div>`;
};

window.closeAccountRbacModal = () => {
  const m = document.getElementById("account-rbac-modal");
  if (m) m.classList.add("hidden");
};

window.setPreviewRole = (code) => {
  state.previewRoleCode = code || null;
  const eff = _getEffectiveAccess();
  if (eff.allowed_tabs?.length && !eff.allowed_tabs.includes(state.createTab)) {
    state.createTab = eff.allowed_tabs[0];
  }
  renderAuthArea();
  render();
};

window.saveMyPreferences = async (resetAll = false) => {
  const cultures = resetAll ? [] : Array.from(document.querySelectorAll('input[name="pref-culture"]:checked')).map((el) => el.value);
  const languages = resetAll ? [] : Array.from(document.querySelectorAll('input[name="pref-lang"]:checked')).map((el) => el.value);
  const r = await fetch("/api/me/preferences", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ selected_cultures: cultures, selected_languages: languages }),
  });
  if (r.ok) {
    const d = await r.json();
    if (d.access) state.userAccess = d.access;
    if (d.access?.selected_languages?.length && !d.access.selected_languages.includes(state.selectedLangs[0])) {
      state.selectedLangs = [d.access.selected_languages[0]];
    }
    closeAccountRbacModal();
    renderAuthArea();
    render();
  }
};

window.saveAdminRole = async () => {
  const code = (document.getElementById("rb-code")?.value || "").trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_");
  const name = (document.getElementById("rb-name")?.value || "").trim() || code;
  const max_cultures = parseInt(document.getElementById("rb-max-c")?.value || "2", 10) || 0;
  const max_languages = parseInt(document.getElementById("rb-max-l")?.value || "3", 10) || 0;
  const allowed_tabs = Array.from(document.querySelectorAll('input[name="rb-tab"]:checked')).map((el) => el.value);
  const permissions = {};
  ["productions", "publishing", "media_studio", "billing", "analytics", "presets", "admin"].forEach((sc) => {
    permissions[sc] = Array.from(document.querySelectorAll(`input[name="rb-perm-${sc}"]:checked`)).map((el) => el.value);
  });
  const r = await fetch("/api/admin/roles", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      code, name, max_cultures, max_languages, allowed_tabs, permissions,
      can_manage_presets: (permissions.presets || []).includes("create"),
      can_manage_users: (permissions.admin || []).includes("create"),
    }),
  });
  if (r.ok) {
    const d = await r.json();
    if (state.rbacData && d.roles) state.rbacData.roles = d.roles;
    openAccountRbacModal("roles", code);
  }
};

window.deleteAdminRole = async (code) => {
  if (!confirm(`Delete custom role "${code}"?`)) return;
  const r = await fetch(`/api/admin/roles/${encodeURIComponent(code)}`, { method: "DELETE" });
  if (r.ok) {
    const d = await r.json();
    if (state.rbacData && d.roles) state.rbacData.roles = d.roles;
    openAccountRbacModal("roles");
  }
};

window.saveAdminOrg = async () => {
  const id = (document.getElementById("org-id")?.value || "").trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_");
  const name = (document.getElementById("org-name")?.value || "").trim() || id;
  const org_type = document.getElementById("org-type")?.value || "enterprise";
  const domain = (document.getElementById("org-domain")?.value || "").trim().toLowerCase();
  const sso_provider = document.getElementById("org-sso")?.value || "none";
  const default_role_code = document.getElementById("org-def-role")?.value || "user";
  const r = await fetch("/api/admin/organizations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id, name, org_type, plan: org_type === "enterprise" ? "enterprise" : "pro", domain, sso_provider, default_role_code }),
  });
  if (r.ok) {
    const d = await r.json();
    if (state.rbacData && d.organizations) state.rbacData.organizations = d.organizations;
    openAccountRbacModal("orgs", id);
  }
};

window.deleteAdminOrg = async (orgId) => {
  if (!confirm(`Delete organization "${orgId}"? Members will move back to Personal Workspace.`)) return;
  const r = await fetch(`/api/admin/organizations/${encodeURIComponent(orgId)}`, { method: "DELETE" });
  if (r.ok) {
    const d = await r.json();
    if (state.rbacData && d.organizations) state.rbacData.organizations = d.organizations;
    openAccountRbacModal("orgs");
  }
};

window.saveAdminUserRole = async (email, idx) => {
  const role_code = document.getElementById(`admin-u-role-${idx}`)?.value || "user";
  const org_id = document.getElementById(`admin-u-org-${idx}`)?.value || "org_personal";
  const r = await fetch(`/api/admin/users/${encodeURIComponent(email)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ role_code, org_id }),
  });
  if (r.ok) {
    const d = await r.json();
    if (state.rbacData && d.users) state.rbacData.users = d.users;
    const accR = await fetch("/api/me/access");
    if (accR.ok) state.userAccess = await accR.json();
    openAccountRbacModal("users");
    renderAuthArea();
    render();
  }
};

window.openPresetManager = (editCode = null) => {
  const presets = state.culturePresets || { cultures: {}, language_to_culture: {} };
  const codes = Object.keys(presets.cultures || {});
  const activeCode = editCode || (codes.includes(_resolveCultureCode()) ? _resolveCultureCode() : codes[0] || "new");
  let modal = document.getElementById("preset-manager-modal");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "preset-manager-modal";
    modal.className = "fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4";
    document.body.appendChild(modal);
  }
  modal.classList.remove("hidden");
  const isNew = activeCode === "__new__";
  const cur = isNew
    ? {
        label: "🇧🇷 Latin America",
        languages: ["Spanish", "Portuguese"],
        default_locale: "a vibrant modern Latin American neighborhood",
        locale_placeholder: "Auto: Modern Latin American home (or type e.g. Mexico City, Sao Paulo...)",
        reel_categories: [{ id: "family", label: "👨‍👩‍👧 Family Comedy", prompt: "relatable warm Latin family banter" }],
        reel_settings: [{ id: "kitchen", label: "🏡 Home Kitchen", prompt: "a bright lived-in family kitchen" }],
        reel_tones: [{ id: "satire", label: "😂 Playful Satire", prompt: "playful satire and sharp comebacks" }],
        concert: {
          instruments_visual: "acoustic guitar, brass horns, percussion, and live bass",
          instruments_suno: "Latin pop fusion, live percussion, brass section",
          venues: ["Indoor Concert", "Outdoor Concert", "Festival Concert"],
          genres: ["Latin Pop", "Reggaeton Fusion", "Salsa / Acoustic"],
        },
      }
    : (presets.cultures[activeCode] || {});
  const curLangs = (cur.languages || Object.entries(presets.language_to_culture || {}).filter(([, c]) => c === activeCode).map(([l]) => l)).join(", ");
  const fmtLines = (arr) => (arr || []).map((x) => `${x.id} | ${x.label} | ${x.prompt}`).join("\n");
  const escV = (s) => String(s || "").replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

  modal.innerHTML = `
    <div class="w-full max-w-4xl max-h-[90vh] rounded-2xl bg-slate-950 border border-slate-700 shadow-2xl flex flex-col overflow-hidden">
      <div class="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between gap-3">
        <div>
          <div class="text-sm font-extrabold text-white">🌍 Culture &amp; Audience Preset Manager</div>
          <div class="text-[11px] text-slate-400">Stored in PostgreSQL (auto-fallback to culture_presets.json) — changes go live immediately</div>
        </div>
        <div class="flex items-center gap-2">
          <button type="button" onclick="resetPresetsFromJson()" class="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold bg-slate-800 text-slate-300 hover:bg-slate-700 border border-slate-700">↺ Reset Defaults</button>
          <button type="button" onclick="closePresetManager()" class="px-2.5 py-1.5 rounded-lg text-xs font-bold bg-slate-800 text-slate-300 hover:bg-slate-700">✕ Close</button>
        </div>
      </div>
      <div class="px-5 py-2.5 border-b border-slate-800 bg-slate-900/50 flex flex-wrap items-center gap-1.5">
        ${codes.map((c) => `
          <button type="button" onclick="openPresetManager('${c}')" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700 ${activeCode === c ? "chip-active" : "bg-slate-900 text-slate-300"}">${presets.cultures[c]?.label || c}</button>
        `).join("")}
        <button type="button" onclick="openPresetManager('__new__')" class="px-2.5 py-1 rounded-lg text-xs font-bold border border-emerald-500/50 ${isNew ? "bg-emerald-600 text-white" : "bg-emerald-500/15 text-emerald-400 hover:bg-emerald-500/25"}">+ Add New Culture</button>
      </div>
      <div class="p-5 overflow-y-auto space-y-3.5 text-xs">
        <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Culture Code (ID)</label>
            <input id="pm-code" value="${escV(isNew ? "latin_america" : activeCode)}" ${isNew ? "" : "readonly"} class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-white ${isNew ? "" : "opacity-60"}" />
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Display Label</label>
            <input id="pm-label" value="${escV(cur.label)}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-white" />
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Auto-Match Languages (comma-separated)</label>
            <input id="pm-langs" value="${escV(curLangs)}" placeholder="e.g. English, Spanish, French" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-white" />
          </div>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Default Everyday Locale</label>
            <input id="pm-locale" value="${escV(cur.default_locale)}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-white" />
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Locale Input Placeholder</label>
            <input id="pm-locale-ph" value="${escV(cur.locale_placeholder)}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-white" />
          </div>
        </div>
        <div>
          <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Reel Categories <span class="font-normal normal-case text-slate-500">(one per line: id | Emoji Label | Prompt description)</span></label>
          <textarea id="pm-reel-cats" rows="4" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-white font-mono text-[11px]">${escV(fmtLines(cur.reel_categories))}</textarea>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Reel Settings <span class="font-normal normal-case text-slate-500">(id | Label | Prompt)</span></label>
            <textarea id="pm-reel-sets" rows="4" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-white font-mono text-[11px]">${escV(fmtLines(cur.reel_settings))}</textarea>
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Reel Tones <span class="font-normal normal-case text-slate-500">(id | Label | Prompt)</span></label>
            <textarea id="pm-reel-tones" rows="4" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-white font-mono text-[11px]">${escV(fmtLines(cur.reel_tones))}</textarea>
          </div>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Concert Venues (comma-separated)</label>
            <input id="pm-c-venues" value="${escV((cur.concert?.venues || []).join(", "))}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-white" />
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Concert Genres (comma-separated)</label>
            <input id="pm-c-genres" value="${escV((cur.concert?.genres || []).join(", "))}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-white" />
          </div>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Concert Stage Instruments (Visual)</label>
            <input id="pm-c-instr-v" value="${escV(cur.concert?.instruments_visual)}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-white" />
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Concert Suno Music Tags (Instruments)</label>
            <input id="pm-c-instr-s" value="${escV(cur.concert?.instruments_suno)}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-white" />
          </div>
        </div>
      </div>
      <div class="px-5 py-3 border-t border-slate-800 flex items-center justify-between gap-2 bg-slate-900/60">
        <div>
          ${!isNew ? `<button type="button" onclick="deleteCulturePreset('${activeCode}')" class="px-3 py-1.5 rounded-lg text-xs font-bold bg-rose-500/15 text-rose-400 border border-rose-500/30 hover:bg-rose-500/25">🗑 Delete Culture</button>` : ""}
        </div>
        <div class="flex items-center gap-2">
          <button type="button" onclick="closePresetManager()" class="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-slate-800 text-slate-300 hover:bg-slate-700">Cancel</button>
          <button type="button" onclick="saveCulturePreset()" class="px-4 py-1.5 rounded-lg text-xs font-bold bg-indigo-600 hover:bg-indigo-500 text-white">💾 Save to PostgreSQL</button>
        </div>
      </div>
    </div>`;
};

window.closePresetManager = () => {
  const m = document.getElementById("preset-manager-modal");
  if (m) m.classList.add("hidden");
};

window.saveCulturePreset = async () => {
  const parseLines = (txt) => String(txt || "").split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
    const parts = l.split("|").map((p) => p.trim());
    return { id: parts[0] || "item", label: parts[1] || parts[0] || "Item", prompt: parts.slice(2).join(" | ") || parts[1] || "" };
  });
  const code = (document.getElementById("pm-code")?.value || "").trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_");
  const label = (document.getElementById("pm-label")?.value || "").trim() || code;
  const languages = (document.getElementById("pm-langs")?.value || "").split(",").map((s) => s.trim()).filter(Boolean);
  if (Array.isArray(state.createRefMaterials) && state.createRefMaterials.length > 0) {
    const refBlocks = state.createRefMaterials.map((rm, idx) => {
      const hdr = `[SOURCE ${idx + 1} (${String(rm.source_type || "ref").toUpperCase()}): ${rm.label}]`;
      return `${hdr}\n${String(rm.text || "").slice(0, 4500)}`;
    }).join("\n\n");
    finalTheme = `${finalTheme ? finalTheme + "\n\n" : ""}REFERENCE MATERIAL (use these facts, talking points, and context accurately):\n${refBlocks}`;
  }
  const payload = {
    label,
    default_locale: (document.getElementById("pm-locale")?.value || "").trim(),
    locale_placeholder: (document.getElementById("pm-locale-ph")?.value || "").trim(),
    reel_categories: parseLines(document.getElementById("pm-reel-cats")?.value),
    reel_settings: parseLines(document.getElementById("pm-reel-sets")?.value),
    reel_tones: parseLines(document.getElementById("pm-reel-tones")?.value),
    concert: {
      instruments_visual: (document.getElementById("pm-c-instr-v")?.value || "").trim(),
      instruments_suno: (document.getElementById("pm-c-instr-s")?.value || "").trim(),
      venues: (document.getElementById("pm-c-venues")?.value || "").split(",").map((s) => s.trim()).filter(Boolean),
      genres: (document.getElementById("pm-c-genres")?.value || "").split(",").map((s) => s.trim()).filter(Boolean),
    },
  };
  const r = await fetch("/api/presets", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code, label, languages, payload }),
  });
  if (r.ok) {
    const d = await r.json();
    if (d.presets) state.culturePresets = d.presets;
    closePresetManager();
    render();
  } else {
    alert("Failed to save preset to PostgreSQL.");
  }
};

window.deleteCulturePreset = async (code) => {
  if (!confirm(`Delete culture preset "${code}" from PostgreSQL?`)) return;
  const r = await fetch(`/api/presets/${encodeURIComponent(code)}`, { method: "DELETE" });
  if (r.ok) {
    const d = await r.json();
    if (d.presets) state.culturePresets = d.presets;
    if (state.selectedCulture === code) state.selectedCulture = "auto";
    closePresetManager();
    render();
  }
};

window.resetPresetsFromJson = async () => {
  if (!confirm("Reset all culture presets in PostgreSQL back to defaults from culture_presets.json?")) return;
  const r = await fetch("/api/presets/reset", { method: "POST" });
  if (r.ok) {
    const d = await r.json();
    if (d.presets) state.culturePresets = d.presets;
    openPresetManager();
    render();
  }
};
window.setCustomDurMode = () => {
  state.selectedDurAuto = false;
  state.selectedDurCustom = true;
  const n = Math.max(0.5, parseFloat(state.customDurVal || "12") || 12);
  state.selectedDuration = Math.round(n * (state.customDurUnit === "hr" ? 3600 : 60));
  render();
};
window.onCustomDurValInput = (v) => {
  state.customDurVal = v;
  const n = parseFloat(v);
  if (!Number.isNaN(n) && n > 0) {
    state.selectedDuration = Math.round(n * (state.customDurUnit === "hr" ? 3600 : 60));
  }
};
window.setCustomDurUnit = (u) => {
  state.customDurUnit = u;
  const n = parseFloat(state.customDurVal || "12");
  if (!Number.isNaN(n) && n > 0) {
    state.selectedDuration = Math.round(n * (u === "hr" ? 3600 : 60));
  }
  render();
};
window.onCreateThemeInput = (val) => { state.createTheme = val; };
window.onCreateSunoTagsInput = (val) => { state.createSunoTags = val; };
window.onCreateGeoInput = (field, val) => { state[field] = val; };
window.toggleLangChip = (lg) => {
  if (state.createTab === "documentary" || state.createTab === "tour") {
    if (state.selectedLangs.includes(lg)) {
      if (state.selectedLangs.length > 1) state.selectedLangs = state.selectedLangs.filter((x) => x !== lg);
    } else {
      state.selectedLangs.push(lg);
    }
  } else {
    state.selectedLangs = [lg];
  }
  render();
};
window.setFormatChip = (f) => {
  state.selectedFormat = f;
  if (f === "short" && state.selectedDuration > 90) {
    state.selectedDuration = 30;
    state.selectedDurCustom = false;
    state.selectedDurAuto = false;
  }
  render();
};
window.setDurChip = (d) => { state.selectedDurCustom = false; state.selectedDurAuto = false; state.selectedDuration = d; render(); };
window.setAutoDeepDur = () => { state.selectedDurCustom = false; state.selectedDurAuto = true; render(); };
window.setDocMode = (m) => { state.selectedDocMode = m; render(); };
window.setTourGenre = (g) => { state.selectedTourGenre = g; render(); };
window.toggleAdvanced = () => { state.showAdvanced = !state.showAdvanced; render(); };
window.setStudioMode = (m) => {
  state.studioMode = m === "test" ? "test" : "prod";
  localStorage.setItem("lumina_studio_mode", state.studioMode);
  state.advSettings.studio_mode = state.studioMode;
  state.advSettings.resolution = state.studioMode === "test" ? "720p" : "1080p";
  state.advSettings.image_backend = state.studioMode === "test" ? "fal_zimage" : "gemini";
  render();
};

window.submitCreateProduction = async () => {
  if (state.createTab === "video_dub") {
    return await _submitTransformVideoDub();
  }
  if (state.createTab === "footage_enhance" || (state.createTab === "event_film" && state.evMode === "enhance")) {
    return await _submitTransformFootageEnhance();
  }
  const tabMap = {
    documentary: { video_type: "documentary", style: "realistic", suno: true },
    tour: { video_type: "tour", style: "realistic", suno: true },
    webseries: { video_type: "skit", style: "realistic", suno: true },
    cinema: { video_type: "cinema", style: "realistic", suno: true },
    spiritual: { video_type: "spiritual", style: "realistic", suno: true },
    relaxation: { video_type: "relaxation", style: "realistic", suno: true },
    art_culture: { video_type: "art_culture", style: "realistic", suno: true },
    audio_to_video: { video_type: "music", style: "realistic", suno: false },
    video_dub: { video_type: "video_dub", style: "realistic", suno: false },
    footage_enhance: { video_type: "footage_enhance", style: "realistic", suno: false },
    shortfilm: { video_type: "shortfilm", style: "realistic", suno: true },
    skit: { video_type: "skit", style: "realistic", suno: true },
    music: { video_type: "music_video", style: "realistic", suno: true },
    dance: { video_type: "dance", style: "realistic", suno: true },
    concert: { video_type: "concert", style: "psytrance_concert", suno: true },
    devotional: { video_type: "devotional", style: "mythological_realism", suno: true },
  };
  const preset = tabMap[state.createTab] || tabMap.documentary;
  const val = (id) => (document.getElementById(id)?.value || "").trim();

  let effVideoType = val("adv-subtype") || preset.video_type;
  let extraTags = "";
  let extraThemeHint = "";
  const primLang = state.selectedLangs[0] || "English";
  if (state.createTab === "music") {
    const mg = (state.customMusicGenre || "").trim() || state.selectedMusicGenre || "Light Music";
    extraTags = `${mg}, ${primLang} music`;
    extraThemeHint = `Music Genre: ${mg} (${primLang})`;
  } else if (state.createTab === "dance") {
    const dt = (state.customDanceType || "").trim() || state.selectedDanceType || "Movie / Cinematic Dance";
    extraTags = `${dt}, ${primLang} dance rhythm`;
    extraThemeHint = `Dance Style: ${dt} (${primLang})`;
  } else if (state.createTab === "concert") {
    const cPack = _getActiveCulturePack();
    const ct = (state.customConcertType || "").trim() || state.selectedConcertType || "Indoor Concert";
    if (ct.toLowerCase().includes("jam")) effVideoType = "jam_session";
    const cGenre = state.selectedConcertGenre || cPack?.concert?.genres?.[0] || "Rock-Pop Fusion";
    const cEnergy = state.selectedConcertEnergy || "high_energy";
    const cPerf = state.selectedConcertPerformer || "male_vocalist";
    const useBi = Boolean(state.concertEnglishFusion) && primLang !== "English";
    const langTag = useBi ? `${primLang} English fusion` : primLang;
    const regInstr = cPack?.concert?.instruments_visual || "electric guitar, live drums, bass, and keys";
    const regTag = cPack?.concert?.instruments_suno || "live band drums, electric guitar";
    const perfVisual = {
      male_vocalist: `charismatic young ${primLang} male lead vocalist singing passionately into a handheld microphone`,
      female_vocalist: `charismatic young ${primLang} female lead vocalist singing passionately into a handheld microphone`,
      duet: `energetic young ${primLang} male and female lead vocalists singing a live duet with handheld microphones`,
      band_dj: `electrifying live ${primLang} band and stage performer commanding the crowd`,
    }[cPerf] || `charismatic ${primLang} lead vocalist singing into a handheld microphone`;
    const perfTag = {
      male_vocalist: "powerful male lead vocals",
      female_vocalist: "powerful female lead vocals",
      duet: "energetic male and female duet vocals",
      band_dj: "live full band anthemic vocals",
    }[cPerf] || "powerful lead vocals";
    const energyVisual = {
      high_energy: "high-energy dramatic warm gold and electric blue stage spotlights, packed cheering crowd with glowing phone flashlights",
      soulful: "intimate warm amber and soft spotlight stage glow, emotional close-ups, swaying captivated audience",
      club_drop: "electrifying volumetric laser beams, atmospheric stage haze, synchronized strobe peaks, roaring festival crowd",
    }[cEnergy] || "dramatic warm gold and electric blue stage spotlights, cheering crowd";
    const energyTag = {
      high_energy: "energetic anthemic chorus, 128 BPM",
      soulful: "soulful melodic, expressive live acoustics, 92 BPM",
      club_drop: "high-voltage festival drop, driving bassline, 140 BPM",
    }[cEnergy] || "energetic live concert, 128 BPM";
    const biVisual = useBi ? `, bilingual ${primLang} and English chorus lyrics` : "";
    const biTag = useBi ? `, bilingual ${primLang} English chorus` : "";
    extraThemeHint = `${ct} (${cGenre}, ${langTag}): ${perfVisual}, backed by ${regInstr} under ${energyVisual}${biVisual}`;
    extraTags = `${langTag} ${cGenre.toLowerCase()}, live ${ct.toLowerCase()}, ${perfTag}, ${regTag}, ${energyTag}${biTag}`;
  } else if (state.createTab === "skit" || state.createTab === "webseries") {
    const cPack = _getActiveCulturePack();
    const allCats = [...(cPack?.reel_categories || []), ..._getUserPresets("skit", "reel_category")];
    const allSets = [...(cPack?.reel_settings || []), ..._getUserPresets("skit", "everyday_setting")];
    const allTones = [...(cPack?.reel_tones || []), ..._getUserPresets("skit", "humor_tone")];
    const catObj = allCats.find((x) => x.id === state.selectedReelCategory) || allCats[0];
    const setObj = allSets.find((x) => x.id === state.selectedReelSetting) || allSets[0];
    const toneObj = allTones.find((x) => x.id === state.selectedReelTone) || allTones[0];
    const effLocale = (state.customReelLocale || "").trim() || cPack?.default_locale || `an authentic everyday ${primLang} setting`;
    const catDesc = catObj?.prompt || "relatable everyday characters";
    const setDesc = setObj?.prompt || "a lived-in everyday home setting";
    const toneDesc = toneObj?.prompt || "playful relatable humor";
    const _fmtKind = state.createTab === "webseries" ? (state.selectedFormat === "short" ? "9:16 Web Series Reel episode" : "Web Series episode") : "viral Reel";
    extraThemeHint = `Authentic ${primLang} ${_fmtKind} featuring ${catDesc} in ${setDesc} in ${effLocale}, tone: ${toneDesc}`;
  } else if (state.createTab === "cinema") {
    const cPack = _getActiveCulturePack();
    const cGenre = state.cinGenre || "Action Thriller";
    const cLook = state.cinLook || "35mm Anamorphic Theatrical";
    const cArc = state.cinArc || "3-Act Feature Scene";
    const cLocale = (state.customCinLocale || "").trim() || cPack?.default_locale || `an authentic ${primLang} cinematic world`;
    extraThemeHint = `${primLang} Theatrical 16:9 Feature Cinema (${cGenre} • ${cArc}) shot in ${cLook} cinematography set in ${cLocale}, with dramatic motivated lighting, expressive character performances, and immersive cinematic soundscape`;
  } else if (state.createTab === "spiritual") {
    const spRel = state.spReligion || "Hinduism";
    const spFmt = state.spFormat || "Morning Prayer & Reflection";
    const spAtm = state.spAtmosphere || "Warm Dawn Sacred Light";
    const fmtTag = state.selectedFormat === "short" ? "9:16 Spiritual Short" : "16:9 Spiritual Film";
    const iconGuard = spRel.toLowerCase().includes("islam") ? " Strictly respect Islamic aniconic tradition: use glowing Arabic calligraphy, lantern-lit mosque courtyards, geometric light, and serene nature with zero figurative prophet depictions." : "";
    extraThemeHint = `Reverent ${primLang} ${fmtTag} rooted in ${spRel} (${spFmt}) set in ${spAtm}, with soothing narration, peaceful sacred ambience, and authentic cultural reverence.${iconGuard}`;
  } else if (state.createTab === "relaxation") {
    const rPurp = state.relPurpose || "Deep Sleep Music";
    const rScene = state.relScene || "Ocean Views & Sunset Coast";
    const rLoc = (state.relLocation || "").trim();
    const fmtTag = state.selectedFormat === "short" ? "9:16 Calm Reel" : "16:9 Ambient Scenic Video";
    extraThemeHint = `Tranquil ${fmtTag} for ${rPurp} featuring ultra-crisp scenic visuals of ${rScene}${rLoc ? ` in ${rLoc}` : ""}, with soothing uninterrupted ambient music, gentle natural atmosphere, zero jarring cuts, and museum-grade nature photography.`;
  } else if (state.createTab === "art_culture") {
    const aFoc = state.artFocus || "Fine Art & Painting";
    const aReg = state.artRegion || "Auto / Global";
    const aSty = state.artStyle || "Museum Curator Tour";
    const aSub = (state.artSubject || "").trim();
    const fmtTag = state.selectedFormat === "short" ? "9:16 Art & Culture Reel" : "16:9 Art & Culture Feature";
    extraThemeHint = `Museum-grade ${primLang} ${fmtTag} exploring ${aFoc} (${aReg} heritage) presented as a ${aSty}${aSub ? `, spotlighting ${aSub}` : ""}, with tactile visual detail, culturally authentic instrumental underscore, and rich curatorial storytelling.`;
  } else if (state.createTab === "podcast") {
    const pGenre = state.podGenre || "Tech & AI";
    const pSet = state.podStudio || "Warm Brick Loft";
    const pFmt = state.podFormat || "2-Host Conversation";
    extraThemeHint = `${primLang} Video Podcast (${pGenre}, ${pFmt}) filmed in a ${pSet} studio with broadcast boom mics and locked-off static 3-angle tripod podcast cameras (Host CU / Guest CU / Wide 2-shot)`;
  } else if (state.createTab === "product_review") {
    const rCat = state.revCategory || "Tech & Gadgets";
    const rStyle = state.revStyle || "Unboxing & First Impressions";
    const rDesk = state.revDesk || "Matte Dark Tech Desk";
    const rMode = state.revPresenterMode || "faceless";
    const rProd = (state.revProductName || "").trim() || `a flagship ${rCat.toLowerCase()} product`;
    const modePrompt = rMode === "faceless"
      ? "FACELESS HANDS-ONLY REVIEW: NEVER show any human face or head; strictly overhead top-down and 45-degree macro desk angles showing natural 5-finger hands unboxing, rotating, pressing buttons, and demonstrating the product with voiceover narration"
      : "ON-CAMERA REVIEWER: presenter holding and demonstrating the product clearly at chest level in crisp medium close-ups alternating with macro product B-roll";
    extraThemeHint = `${primLang} Product Review of ${rProd} (${rCat} • ${rStyle}) on a ${rDesk}. ${modePrompt}`;
  } else if (state.createTab === "advertising") {
    const aStyle = state.adStyle || "UGC Smartphone Testimonial";
    const aCta = state.adCta || "Shop Now";
    const aProd = (state.adProductName || "").trim() || "the featured product";
    extraThemeHint = `${primLang} Commercial Advertisement (${aStyle}) for ${aProd} with scroll-stopping 3-second hook, tactile real-world demonstration, aspirational payoff, and clean visuals ready for '${aCta}' CTA`;
  } else if (state.createTab === "diy") {
    const dCat = state.diyCategory || "Cooking & Recipes";
    const dCam = state.diyCamera || "Overhead Top-Down Step-by-Step";
    extraThemeHint = `${primLang} DIY & How-To Tutorial (${dCat}) shot in ${dCam} style showing materials laid out, clear chronological hands-on steps, and final finished result reveal`;
  } else if (state.createTab === "training_hr") {
    const tTopic = state.hrTopic || "New Employee Onboarding";
    const tSet = state.hrSet || "Modern Corporate Office";
    extraThemeHint = `${primLang} Corporate Training & HR Video (${tTopic}) filmed in a ${tSet} with a warm professional presenter speaking directly to a static studio camera alternating with clear workplace scenario B-roll`;
  } else if (state.createTab === "real_estate") {
    const reType = state.rePropType || "Luxury Villa Showcase";
    const reMode = state.reMode || "faceless";
    const reModeDesc = reMode === "faceless"
      ? "FACELESS ARCHITECTURAL WALKTHROUGH: steady smooth gimbal glides through rooms, kitchen, and outdoor views with warm voiceover"
      : "ON-CAMERA REALTOR TOUR: welcoming realtor introducing the property alternating with steady architectural room reveals";
    extraThemeHint = `${primLang} Real Estate Property Video (${reType}). ${reModeDesc}`;
  } else if (state.createTab === "explainer") {
    const exStyle = state.exStyle || "SaaS Product Demo";
    extraThemeHint = `${primLang} B2B Explainer & Sales Video (${exStyle}) opening with executive pain point, demonstrating solution impact in a clean sunlit modern tech studio, closing with confident CTA`;
  } else if (state.createTab === "news_briefing") {
    const nbBeat = state.nbBeat || "Daily Tech & AI Briefing";
    const nbDesk = state.nbDesk || "Broadcast Newsroom Desk";
    extraThemeHint = `${primLang} Broadcast News Briefing (${nbBeat}) anchored from a ${nbDesk} with locked-off static television camera, authoritative front-facing anchor delivery, and editorial cutaway B-roll`;
  } else if (state.createTab === "education") {
    const edSub = state.edSubject || "Science & Concept Explainer";
    const edStyle = state.edStyle || "Engaging Visual Storytelling";
    extraThemeHint = `${primLang} Educational Micro-Lesson (${edSub}, ${edStyle}) structured with hook question, clear visual demonstration/analogy, and memorable takeaway`;
  } else if (state.createTab === "virtual_teacher") {
    const vtTrack = state.vtTrack || "K-12 Classroom Lesson";
    const vtRoom = state.vtRoom || "Modern Bright Classroom";
    extraThemeHint = `${primLang} Virtual Teacher Educational Lesson (${vtTrack}) delivered by a consistent warm virtual teacher in a ${vtRoom} with static eye-level camera, engaging visual analogies, and a quick recap check-in`;
  } else if (state.createTab === "tutoring") {
    const tuSub = state.tuSubject || "Math & Calculus Step-by-Step";
    const tuMode = state.tuMode || "on_camera";
    const tuModeDesc = tuMode === "faceless"
      ? "FACELESS OVERHEAD WHITEBOARD/TABLET TUTORING: strictly no faces, clean hands writing step-by-step equations and diagrams with calm encouraging voiceover"
      : "ON-CAMERA 1-ON-1 TUTOR: friendly tutor beside a clean whiteboard breaking down the problem step by step with close-up visual derivations";
    extraThemeHint = `${primLang} 1-on-1 Tutoring & Exam Prep (${tuSub}). ${tuModeDesc}`;
  } else if (state.createTab === "tutorial") {
    const tutCat = state.tutCategory || "Software & SaaS How-To";
    const tutMode = state.tutMode || "instructor";
    const tutModeDesc = tutMode === "faceless"
      ? "FACELESS CLEAN WALKTHROUGH: strictly no faces, crisp workspace/screen over-the-shoulder shots and hands-on steps from goal to final result"
      : "INSTRUCTOR + VISUALS TUTORIAL: friendly instructor at a modern desk alternating with clean workspace step-by-step demonstrations";
    extraThemeHint = `${primLang} Step-by-Step Tutorial (${tutCat}). ${tutModeDesc}`;
  } else if (state.createTab === "tech_training") {
    const ttDom = state.ttDomain || "Cloud / DevOps & Architecture";
    const ttMode = state.ttMode || "instructor";
    const ttModeDesc = ttMode === "faceless"
      ? "FACELESS TECHNICAL CUTAWAY & HANDS-ON BENCH: strictly no faces, macro hands-on component/equipment steps, safety checks, and crisp system diagrams"
      : "TECHNICAL INSTRUCTOR SOP: authoritative engineer/specialist in appropriate lab/site attire alternating with precise hands-on procedure steps and pass/fail verification";
    extraThemeHint = `${primLang} Technical & Engineering Training (${ttDom}). ${ttModeDesc}`;
  } else if (state.createTab === "event_film") {
    const evType = state.evType || "Indian Wedding Film";
    const evMood = state.evMood || "Warm Romantic Golden Hour";
    extraThemeHint = `${primLang} Cinematic Celebration & Event Film (${evType}, ${evMood} mood) featuring heartfelt candid moments, smooth romantic gimbal slow-motion glides, rich cultural venue details, and emotional soaring soundtrack`;
  }
  const rawTheme = val("prod-theme") || (state.createTheme || "").trim();
  const _lmAnchor = (["documentary", "tour", "relaxation", "art_culture"].includes(state.createTab) && (state.selectedLandmark || "").trim())
    ? ` [LOCATION & GPS ANCHOR: ${state.selectedLandmark.trim()} — use exact real-world geography, iconic landmarks, and accurate GPS map coordinates]`
    : "";
  let finalTheme = (extraThemeHint ? (rawTheme ? `${rawTheme} [${extraThemeHint}]` : extraThemeHint) : rawTheme) + _lmAnchor;
  const rawSunoTags = val("adv-suno-tags") || (state.createSunoTags || "").trim();
  const finalSunoTags = [rawSunoTags, extraTags].filter(Boolean).join(", ");

  const effContinent = val("geo-continent") || (state.createContinent || "").trim();
  const effRegion = val("geo-region") || (state.createRegion || "").trim();
  const effCountry = val("geo-country") || (state.createCountry || "").trim();
  const effCity = val("geo-city") || (state.createCity || "").trim();
  const effWs = val("prod-webseries") || (state.createWebseriesName || "").trim();
  const isItin = state.createTab === "tour" && state.selectedTourGenre === "itinerary";
  const effDays = isItin
    ? (document.getElementById("doc-days")?.value ? parseInt(document.getElementById("doc-days").value, 10) : parseInt(state.createDays || "4", 10))
    : null;
  const effItinType = isItin ? (val("doc-itin-type") || (state.createItinType || "classic")) : "";

  if (Array.isArray(state.createRefMaterials) && state.createRefMaterials.length > 0) {
    const refBlocks = state.createRefMaterials.map((rm, idx) => {
      const hdr = `[SOURCE ${idx + 1} (${String(rm.source_type || "ref").toUpperCase()}): ${rm.label}]`;
      return `${hdr}\n${String(rm.text || "").slice(0, 4500)}`;
    }).join("\n\n");
    finalTheme = `${finalTheme ? finalTheme + "\n\n" : ""}REFERENCE MATERIAL (use these facts, talking points, and context accurately):\n${refBlocks}`;
  }
  const payload = {
    video_type: effVideoType,
    doc_mode: state.createTab === "documentary" ? state.selectedDocMode : (state.createTab === "tour" ? (state.selectedTourGenre || "city_tour") : "auto"),
    theme: finalTheme,
    webseries: (state.createTab === "webseries" || state.createTab === "spiritual" || state.createTab === "relaxation" || state.createTab === "art_culture" || state.createTab === "audio_to_video") ? (effWs || "MySeries") : "",
    languages: state.selectedLangs,
    native_script: true,
    video_format: state.selectedFormat,
    resolution: state.advSettings.resolution || "1080p",
    total_duration: (state.selectedDurAuto && ["documentary", "tour"].includes(state.createTab)) ? null : state.selectedDuration,
    deep_auto: Boolean(state.selectedDurAuto && ["documentary", "tour"].includes(state.createTab)),
    max_duration: 1500,
    style: state.selectedStyle || state.advSettings.style || preset.style,
    continent: effContinent,
    region: effRegion,
    country: effCountry,
    city: effCity,
    days: effDays,
    itinerary_type: effItinType,
    suno: ["skit", "webseries", "shortfilm"].includes(state.createTab) ? false : Boolean(state.advSettings.suno ?? preset.suno),
    suno_bgm: ["skit", "webseries", "shortfilm", "cinema", "spiritual", "relaxation", "art_culture"].includes(state.createTab) ? Boolean(state.advSettings.suno ?? true) : false,
    suno_tags: (state.advSettings.suno_tags || state.createSunoTags || finalSunoTags || "").trim(),
    narrator: state.advSettings.narrator || "auto",
    tts_narrator: state.advSettings.tts_narrator || "gemini",
    tts_dialogue: document.getElementById("create-tts-dialogue") ? document.getElementById("create-tts-dialogue").checked : null,
    static_camera: (state.createTab === "skit" || (state.createTab === "webseries" && state.selectedFormat === "short")) ? Boolean(document.getElementById("create-static-camera")?.checked ?? true) : false,
    custom_script: (document.getElementById("prod-custom-script")?.value || state.createCustomScript || "").trim(),
    polish_script: Boolean(document.getElementById("create-polish-script")?.checked ?? state.createPolishScript),
    auto_production: Boolean(document.getElementById("create-auto-production")?.checked ?? state.autoProduction),
    output_mode: ["spiritual", "devotional", "music", "relaxation", "art_culture", "audio_to_video"].includes(state.createTab) ? (state.outputMode || (state.createTab === "relaxation" ? "static_slideshow" : "full_motion")) : "full_motion",
    video_backend: state.videoBackend || "vast_ltx25",
    studio_mode: state.studioMode || state.advSettings.studio_mode || "prod",
    create_short: state.selectedFormat === "long" ? Boolean(document.getElementById("create-auto-short")?.checked ?? state.advSettings.create_short ?? true) : false,
    character_mode: state.createCharMode,
    ref_character_ids: state.createCharMode === "reuse" ? state.createSelectedRefIds : [],
    image_backend: state.advSettings.image_backend || "fal_zimage",
    edit_backend_image: state.advSettings.edit_backend_image || "gemini",
    map_style: state.advSettings.map_style || "dark",
    map_overlay: state.advSettings.map_overlay || "auto",
    upscale: state.advSettings.upscale || "none",
  };

  const r = await fetch("/api/productions/create", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await r.json();
  if (data.ok) {
    state.createTheme = "";
    state.createRefMaterials = [];
    state.createCustomScript = "";
    state.createPolishScript = false;
    state.showCustomScript = false;
    state.createSunoTags = "";
    state.createContinent = "";
    state.createRegion = "";
    state.createCountry = "";
    state.createCity = "";
    navigate("workflow", { jobId: data.job_id });
  }
};

function renderCreate() {
  const effAccess = _getEffectiveAccess();
  const allowedTabSet = new Set(effAccess.allowed_tabs || []);
  const allTabs = [
    ["cinema", "film", "Cinema"],
    ["documentary", "globe-2", t("tab_documentary")],
    ["tour", "map-pin", "Tours & Travel"],
    ["webseries", "users", t("tab_webseries")],
    ["shortfilm", "clapperboard", "Short Film"],
    ["skit", "smartphone", "Reel"],
    ["music", "music", "Music"],
    ["dance", "sparkles", "Dance"],
    ["concert", "radio", "Concerts"],
    ["devotional", "flame", t("tab_devotional")],
    ["spiritual", "sun", "Spiritual & Faith"],
    ["relaxation", "trees", "Relaxation & Sleep"],
    ["art_culture", "palette", "Art & Culture"],
    ["podcast", "mic", "Podcast"],
    ["product_review", "package-check", "Product Review"],
    ["advertising", "megaphone", "Advertising"],
    ["diy", "wrench", "DIY / How-To"],
    ["training_hr", "graduation-cap", "Training & HR"],
    ["real_estate", "building-2", "Real Estate"],
    ["explainer", "presentation", "SaaS Explainer"],
    ["news_briefing", "newspaper", "News Briefing"],
    ["education", "book-open", "Education"],
    ["virtual_teacher", "user-check", "Virtual Teacher"],
    ["tutoring", "pencil-ruler", "Tutoring"],
    ["tutorial", "monitor-play", "Tutorials"],
    ["tech_training", "cpu", "Tech Training"],
    ["event_film", "heart", "Weddings & Events"],
    ["audio_to_video", "file-audio-2", "Audio → Video"],
    ["video_dub", "languages", "Video Dub & Lip-Sync"],
    ["footage_enhance", "wand-2", "Raw Footage Enhancer"],
  ];
  const tabs = allowedTabSet.size ? allTabs.filter(([id]) => allowedTabSet.has(id)) : allTabs;
  if (tabs.length && !tabs.some(([id]) => id === state.createTab)) {
    state.createTab = tabs[0][0];
  }
  const tabMap = Object.fromEntries(tabs.map((item) => [item[0], item]));
  const studioCategories = [
    { id: "cinema", label: "Cinema & Viral", icon: "clapperboard", tabs: ["cinema", "shortfilm", "webseries", "skit", "documentary", "tour"] },
    { id: "music", label: "Music", icon: "music", tabs: ["music", "dance", "concert"] },
    { id: "faith", label: "Faith & Spiritual", icon: "sun", tabs: ["spiritual", "devotional"] },
    { id: "calm", label: "Calm & Relaxation", icon: "trees", tabs: ["relaxation"] },
    { id: "art_culture", label: "Art & Culture", icon: "palette", tabs: ["art_culture"] },
    { id: "creator", label: "Creator & Media", icon: "mic", tabs: ["podcast", "product_review", "advertising", "diy", "news_briefing"] },
    { id: "learning", label: "Learning & Ed", icon: "graduation-cap", tabs: ["education", "virtual_teacher", "tutoring", "tutorial", "tech_training"] },
    { id: "business", label: "Business & B2B", icon: "briefcase", tabs: ["training_hr", "explainer", "real_estate"] },
    { id: "events_enhance", label: "Events & Enhancer", icon: "wand-2", tabs: ["event_film", "footage_enhance"] },
    { id: "audio_dub", label: "Audio & Dubbing", icon: "languages", tabs: ["audio_to_video", "video_dub"] },
  ]
    .map((c) => ({ ...c, tabs: c.tabs.filter((id) => tabMap[id]) }))
    .filter((c) => c.tabs.length > 0);
  const activeCat = studioCategories.find((c) => c.tabs.includes(state.createTab)) || studioCategories[0];
  const activeTabInfo = tabMap[state.createTab] || tabs[0] || ["skit", "smartphone", "Reel"];
  const hasBlueprintSection = !["shortfilm", "devotional"].includes(state.createTab);
  const hasCastSection = (
    ["cinema", "webseries", "shortfilm", "skit", "devotional", "spiritual", "art_culture", "music", "dance", "concert", "podcast", "advertising", "diy", "training_hr", "explainer", "news_briefing", "education", "virtual_teacher", "event_film"].includes(state.createTab)
    || (state.createTab === "product_review" && state.revPresenterMode === "on_camera")
    || (state.createTab === "real_estate" && state.reMode === "on_camera")
    || (state.createTab === "tutoring" && (state.tuMode || "on_camera") === "on_camera")
    || (state.createTab === "tutorial" && (state.tutMode || "instructor") === "instructor")
    || (state.createTab === "tech_training" && (state.ttMode || "instructor") === "instructor")
  );
  const stepNum = (idx) => String(idx).padStart(2, "0");
  let _secCounter = 0;
  const blueprintStep = hasBlueprintSection ? stepNum(++_secCounter) : null;
  const castStep = hasCastSection ? stepNum(++_secCounter) : null;
  const storyStep = stepNum(++_secCounter);
  const outputStep = stepNum(++_secCounter);
  const TOUR_ONLY_MODES = new Set([
    "city_tour", "city_tourism_guide", "itinerary", "region_tour",
    "resorts_tourism", "romantic_tour", "spiritual_tour", "top_10",
    "top_attractions", "tranquil_escapes",
  ]);
  const docModes = (state.meta?.doc_modes || ["nature", "encyclopedia", "wildlife", "historical", "science", "space", "culture_traditions"]).filter(
    (m) => m !== "auto" && !TOUR_ONLY_MODES.has(m)
  );
  if (state.createTab === "documentary" && TOUR_ONLY_MODES.has(state.selectedDocMode)) {
    state.selectedDocMode = docModes[0] || "nature";
  }
  const langs = state.meta?.languages || ["English", "Telugu", "Hindi", "Tamil", "Spanish", "French", "Japanese"];
  const seriesList = state.meta?.webseries || [];
  const durLabel = state.selectedFormat === "short"
    ? `${state.selectedDuration}s`
    : (state.selectedDurAuto && ["documentary", "tour"].includes(state.createTab)
      ? "Auto (up to 25m)"
      : (state.selectedDuration >= 3600
        ? `${(state.selectedDuration / 3600).toFixed(state.selectedDuration % 3600 ? 1 : 0)} hr`
        : state.selectedDuration >= 60
          ? `${Math.round(state.selectedDuration / 60)} min`
          : `${state.selectedDuration}s`));

  return `
    <div class="w-full max-w-full overflow-x-hidden space-y-5">
      <!-- Top Studio Header -->
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div>
          <div class="flex items-center gap-2.5">
            <h1 class="text-2xl font-extrabold text-white tracking-tight">Create New Production</h1>
            <span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-indigo-500/15 text-indigo-400 border border-indigo-500/30">${activeTabInfo[2]}</span>
          </div>
          <p class="text-xs text-slate-400 mt-1">Choose a studio category, configure your creative brief, and launch — Lumina handles script, cast, visuals, voiceover, and mastering.</p>
        </div>
        <!-- 1-Click Gear Settings + Save Default + Test / Prod Mode Switch -->
        <div class="flex flex-wrap items-center gap-2 shrink-0">
          <button type="button" onclick="saveCurrentTabAsDefault()" title="Save all current options on this tab as your personal default" class="px-2.5 py-2 rounded-xl bg-slate-900/80 hover:bg-slate-800 border border-slate-700/80 hover:border-amber-400 text-amber-400 text-xs font-bold transition flex items-center gap-1.5 shadow-sm cursor-pointer">
            <span>⭐ Save Default</span>
          </button>
          ${state.userPrefs?.defaults?.[state.createTab] ? `
          <button type="button" onclick="applyCurrentTabDefault()" title="Reset this tab to your saved default values" class="px-2.5 py-2 rounded-xl bg-slate-900/80 hover:bg-slate-800 border border-slate-700/80 hover:border-indigo-400 text-slate-300 hover:text-white text-xs font-semibold transition cursor-pointer">
            ↺ Default
          </button>` : ""}
          <button type="button" onclick="openSettingsModal('create')" title="Advanced Production Settings (Models, Audio, Maps, Resolution)" class="p-2.5 rounded-xl bg-slate-900/80 hover:bg-slate-800 border border-slate-700/80 hover:border-indigo-400 text-indigo-400 hover:text-indigo-300 transition flex items-center justify-center shadow-sm cursor-pointer">
            <i data-lucide="settings" class="w-4 h-4"></i>
          </button>
          <div class="inline-flex items-center p-1 rounded-xl bg-slate-900/80 border border-slate-700/80">
            <button onclick="setStudioMode('test')" class="px-3 py-1.5 rounded-lg text-xs font-bold transition ${state.studioMode === "test" ? "bg-amber-500 text-slate-950 shadow" : "text-slate-400 hover:text-white"}">
              🧪 Test Mode <span class="font-normal opacity-80">(720p)</span>
            </button>
            <button onclick="setStudioMode('prod')" class="px-3 py-1.5 rounded-lg text-xs font-bold transition ${state.studioMode === "prod" ? "lumina-grad text-white shadow" : "text-slate-400 hover:text-white"}">
              🚀 Prod Mode <span class="font-normal opacity-80">(1080p)</span>
            </button>
          </div>
        </div>
      </div>

      <!-- Categorized Studio Selector (Clean 2-Tier Navigation) -->
      <div class="glass rounded-2xl p-3 space-y-2.5">
        <div class="flex flex-wrap items-center gap-1.5 border-b border-slate-800/70 pb-2.5">
          ${studioCategories.map((cat) => {
            const isAct = activeCat && activeCat.id === cat.id;
            return `
              <button onclick="selectCreateTab('${cat.tabs[0]}')" class="px-3 py-1.5 rounded-xl text-xs font-bold flex items-center gap-1.5 transition ${
                isAct
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "text-slate-400 hover:text-white hover:bg-slate-800/60"
              }">
                <i data-lucide="${cat.icon}" class="w-3.5 h-3.5"></i>
                <span>${cat.label}</span>
                <span class="text-[10px] px-1.5 py-0.2 rounded-full ${isAct ? "bg-white/20 text-white" : "bg-slate-800 text-slate-400"}">${cat.tabs.length}</span>
              </button>`;
          }).join("")}
        </div>
        <div class="flex flex-wrap items-center gap-2">
          ${(activeCat ? activeCat.tabs : []).map((id) => {
            const [, icon, label] = tabMap[id];
            const isSel = state.createTab === id;
            return `
              <button onclick="selectCreateTab('${id}')" class="px-3.5 py-2 rounded-xl text-xs font-semibold flex items-center gap-2 border transition ${
                isSel
                  ? "lumina-grad text-white border-transparent shadow-md shadow-indigo-500/20"
                  : "bg-slate-900/60 text-slate-300 hover:text-white border-slate-700/70 hover:border-indigo-400/60"
              }">
                <i data-lucide="${icon}" class="w-3.5 h-3.5"></i> ${label}
              </button>`;
          }).join("")}
        </div>
      </div>

      <!-- Balanced 2-Column Studio Workspace -->
      <div class="grid grid-cols-1 xl:grid-cols-12 gap-5 items-start min-w-0">
        <!-- LEFT MAIN COLUMN: Blueprint -> Cast -> Story & Script -->
        <div class="xl:col-span-8 min-w-0 space-y-5">
          ${hasBlueprintSection ? `
          <section class="glass rounded-2xl overflow-hidden">
            <div class="px-5 py-3.5 border-b border-slate-800/70 flex items-center justify-between gap-2 bg-slate-900/30">
              <div class="flex items-center gap-2.5">
                <span class="w-6 h-6 rounded-lg bg-indigo-500/20 text-indigo-400 text-[11px] font-extrabold flex items-center justify-center border border-indigo-500/30">${blueprintStep}</span>
                <div>
                  <h2 class="text-sm font-bold text-white leading-tight">${activeTabInfo[2]} Studio Setup</h2>
                  <p class="text-[11px] text-slate-400">Configure genre, setting, presets, and optional reference uploads</p>
                </div>
              </div>
              <div class="flex items-center gap-2 shrink-0">
                <button type="button" onclick="openManageUserPresetsModal('${state.createTab}', '${activeTabInfo[2].replace(/'/g, "\\'")}')" title="Add or manage your personal 1-click presets for ${activeTabInfo[2]}" class="px-2.5 py-1 rounded-lg bg-indigo-500/15 hover:bg-indigo-500/25 border border-indigo-500/35 text-indigo-400 text-[11px] font-bold transition">✨ My Presets</button>
                <i data-lucide="${activeTabInfo[1]}" class="w-4 h-4 text-indigo-400 shrink-0"></i>
              </div>
            </div>
            <div class="p-5 space-y-4">` : ""}
        ${state.createTab === "cinema" ? (() => {
          const cPack = _getActiveCulturePack();
          const cinGenres = ["Action Thriller", "Sci-Fi Epic", "Romantic Drama", "Crime Noir", "Historical / Period Epic", "Fantasy / Mythology", "Psychological Thriller", "Family Drama", "Comedy-Drama"];
          const cinLooks = ["35mm Anamorphic Theatrical", "IMAX Grand Scale", "Neo-Noir Moody Shadows", "Golden Hour Naturalism", "Handheld Indie Realism", "Stylized High-Contrast"];
          const cinArcs = ["3-Act Feature Scene", "High-Tension Climax", "Theatrical Teaser / Trailer", "Dramatic Confrontation", "Emotional Montage"];
          const localeHint = cPack?.locale_placeholder || "Auto: Authentic theatrical location (or type e.g. Neo-Tokyo, Hyderabad 1980s, London Rain...)";
          return `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-indigo-500/30 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <label class="text-xs font-bold uppercase tracking-wider text-indigo-400">🎬 Feature Cinema Builder (Global Zero-Prompt • 16:9 Only)</label>
              <span class="text-[10px] text-slate-400">Driven by global presets — auto-adapts to Region &amp; Language</span>
            </div>
            ${_renderCulturePillBar()}
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">1. Cinema Genre</div>
              <div class="flex flex-wrap gap-1.5">
                ${cinGenres.map((g) => `
                  <button onclick="setCinGenreCustom('${g.replace(/'/g, "\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.cinGenre || "Action Thriller") === g ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${g}</button>`).join("")}
                ${_renderUserPresetChips("cinema", "cin_genre", state.cinGenre || "Action Thriller", "setCinGenreCustom", "Cinema Genre", false)}
              </div>
            </div>
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">2. Cinematography &amp; Visual Look</div>
              <div class="flex flex-wrap gap-1.5">
                ${cinLooks.map((l) => `
                  <button onclick="setCinLookCustom('${l.replace(/'/g, "\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.cinLook || "35mm Anamorphic Theatrical") === l ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${l}</button>`).join("")}
                ${_renderUserPresetChips("cinema", "cin_look", state.cinLook || "35mm Anamorphic Theatrical", "setCinLookCustom", "Cinematography Look", false)}
              </div>
            </div>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div class="space-y-1.5">
                <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">3. Story Structure / Scene Type</div>
                <div class="flex flex-wrap gap-1.5">
                  ${cinArcs.map((a) => `
                    <button onclick="setCinArcCustom('${a.replace(/'/g, "\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.cinArc || "3-Act Feature Scene") === a ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${a}</button>`).join("")}
                  ${_renderUserPresetChips("cinema", "cin_arc", state.cinArc || "3-Act Feature Scene", "setCinArcCustom", "Story Structure", false)}
                </div>
              </div>
              <div class="space-y-1.5">
                <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">4. World / Setting Flavor (Optional)</div>
                <input value="${String(state.customCinLocale || "").replace(/"/g, "&quot;")}" oninput="state.customCinLocale=this.value" placeholder="${localeHint}" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500" />
              </div>
            </div>
          </div>`;
        })() : ""}

        ${state.createTab === "documentary" ? `
          <div>
            <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-2">Documentary Format (${docModes.length} Built-In Modes)</label>
            <div class="flex flex-wrap gap-2 max-h-36 overflow-y-auto pr-1">
              ${docModes.map((m) => `
                <button onclick="setDocMode('${m}')" class="chip px-3 py-1.5 rounded-lg text-xs font-medium border border-slate-700/80 ${state.selectedDocMode === m ? "chip-active" : "bg-slate-900/70 text-slate-300 hover:text-white"}">
                  ${m.replace(/_/g, " ")}
                </button>`).join("")}
            </div>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-4 gap-3">
            <div>
              <label class="text-xs text-slate-400 block mb-1">Continent (optional)</label>
              <input id="geo-continent" value="${String(state.createContinent || "").replace(/"/g, "&quot;")}" oninput="onCreateGeoInput('createContinent', this.value)" placeholder="e.g. Asia, Europe" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500" />
            </div>
            <div>
              <label class="text-xs text-slate-400 block mb-1">Region (optional)</label>
              <input id="geo-region" value="${String(state.createRegion || "").replace(/"/g, "&quot;")}" oninput="onCreateGeoInput('createRegion', this.value)" placeholder="e.g. South India" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500" />
            </div>
            <div>
              <label class="text-xs text-slate-400 block mb-1">Country (optional)</label>
              <input id="geo-country" value="${String(state.createCountry || "").replace(/"/g, "&quot;")}" oninput="onCreateGeoInput('createCountry', this.value)" placeholder="e.g. India, Japan" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500" />
            </div>
            <div>
              <label class="text-xs text-slate-400 block mb-1">City (optional)</label>
              <input id="geo-city" value="${String(state.createCity || "").replace(/"/g, "&quot;")}" oninput="onCreateGeoInput('createCity', this.value)" placeholder="e.g. Hyderabad, Ubud" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500" />
            </div>
          </div>
          ${_renderWorldLandmarkPicker("documentary")}
          ${state.selectedDocMode === "itinerary" ? `
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 p-3.5 rounded-xl bg-indigo-500/10 border border-indigo-500/30">
              <div>
                <label class="text-xs font-semibold text-indigo-400 block mb-1">Itinerary Length (Days)</label>
                <input id="doc-days" type="number" min="1" max="14" value="${String(state.createDays || "4").replace(/"/g, "&quot;")}" oninput="onCreateGeoInput('createDays', this.value)" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white" />
              </div>
              <div>
                <label class="text-xs font-semibold text-indigo-400 block mb-1">Itinerary Vibe / Type</label>
                <select id="doc-itin-type" onchange="onCreateGeoInput('createItinType', this.value)" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white">
                  ${(state.meta?.itinerary_types || ["classic", "spiritual", "relaxation", "tranquil_escapes", "romantic", "adventure", "family", "budget", "luxury", "foodie", "solo"]).map((it) => `<option value="${it}" ${state.createItinType === it ? "selected" : ""}>${it.replace(/_/g, " ")}</option>`).join("")}
                </select>
              </div>
            </div>` : ""}
        ` : ""}

        ${state.createTab === "tour" ? (() => {
          const curTour = state.selectedTourGenre || "city_tour";
          const cityReq = curTour === "city_tour" || curTour === "itinerary";
          return `
          <div class="space-y-4">
            <div>
              <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-2">Tour &amp; Travel Genre (Travel-Host Narration + Point-to-Point GPS Maps + End-of-Tour Full Route Map)</label>
              <div class="flex flex-wrap gap-2">
                ${TOUR_GENRES.map(([id, label]) => `
                  <button onclick="setTourGenre('${id}')" class="chip px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${curTour === id ? "chip-active" : "bg-slate-900/70 text-slate-300 hover:text-white"}">
                    ${label}
                  </button>`).join("")}
              </div>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-4 gap-3">
              <div>
                <label class="text-xs text-slate-400 block mb-1">Continent (optional)</label>
                <input id="geo-continent" value="${String(state.createContinent || "").replace(/"/g, "&quot;")}" oninput="onCreateGeoInput('createContinent', this.value)" placeholder="e.g. Asia, Europe" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500" />
              </div>
              <div>
                <label class="text-xs text-slate-400 block mb-1">Region (optional)</label>
                <input id="geo-region" value="${String(state.createRegion || "").replace(/"/g, "&quot;")}" oninput="onCreateGeoInput('createRegion', this.value)" placeholder="e.g. South India, Tuscany" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500" />
              </div>
              <div>
                <label class="text-xs text-slate-400 block mb-1">Country (optional)</label>
                <input id="geo-country" value="${String(state.createCountry || "").replace(/"/g, "&quot;")}" oninput="onCreateGeoInput('createCountry', this.value)" placeholder="e.g. India, Japan, Italy" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500" />
              </div>
              <div>
                <label class="text-xs text-slate-400 block mb-1">City / Destination (optional)</label>
                <input id="geo-city" value="${String(state.createCity || "").replace(/"/g, "&quot;")}" oninput="onCreateGeoInput('createCity', this.value)" placeholder="e.g. Chennai, Kyoto, Paris" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500" />
              </div>
            </div>
            ${_renderWorldLandmarkPicker("tour")}
            ${curTour === "itinerary" ? `
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 p-3.5 rounded-xl bg-indigo-500/10 border border-indigo-500/30">
                <div>
                  <label class="text-xs font-semibold text-indigo-400 block mb-1">Number of Days (Default: 4 Days — Day-colored route map!)</label>
                  <input id="doc-days" type="number" min="1" max="14" value="${String(state.createDays || "4").replace(/"/g, "&quot;")}" oninput="onCreateGeoInput('createDays', this.value)" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white" />
                </div>
                <div>
                  <label class="text-xs font-semibold text-indigo-400 block mb-1">Itinerary Style / Vibe</label>
                  <select id="doc-itin-type" onchange="onCreateGeoInput('createItinType', this.value)" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white">
                    ${(state.meta?.itinerary_types || ["classic", "spiritual", "relaxation", "tranquil_escapes", "romantic", "adventure", "family", "budget", "luxury", "foodie", "solo"]).map((it) => `<option value="${it}" ${state.createItinType === it ? "selected" : ""}>${it.replace(/_/g, " ")}</option>`).join("")}
                  </select>
                </div>
              </div>` : ""}
          </div>`;
        })() : ""}

        ${state.createTab === "webseries" ? `
          <div>
            <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">Web Series Name (auto-picks existing cast &amp; assets)</label>
            <input id="prod-webseries" list="series-datalist" value="${String(state.createWebseriesName || "").replace(/"/g, "&quot;")}" oninput="onCreateWebseriesInput(this.value)" placeholder="Type new series name or pick existing..." class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-indigo-500" />
            <datalist id="series-datalist">${seriesList.map((s) => `<option value="${s}"></option>`).join("")}</datalist>
          </div>
        ` : ""}

        ${state.createTab === "music" ? (() => {
          const primLg = state.selectedLangs[0] || "English";
          const regList = REGIONAL_MUSIC_GENRES[primLg] || ["Carnatic Classical", "Hindustani Classical", "Western Classical", "World Folk"];
          const coreList = ["Light Music", "Classical", "Instrumental", "Modern / Pop", "Fusion", "Acoustic / Indie", "Film Soundtrack", "Jazz / Lo-Fi", "Electronic / EDM"];
          const allGenres = [...new Set([...coreList, ...regList])];
          return `
          <div class="p-3.5 rounded-2xl bg-slate-900/40 border border-slate-800 space-y-2.5">
            <div class="flex items-center justify-between gap-2">
              <label class="text-xs font-bold uppercase tracking-wider text-indigo-400">Music Genre (${primLg} &amp; Global)</label>
              <span class="text-[10px] text-slate-400">Region-specific genres adapt automatically to Language</span>
            </div>
            <div class="flex flex-wrap gap-1.5">
              ${allGenres.map((g) => `
                <button onclick="setMusicGenreChip('${g.replace(/'/g, "\\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.selectedMusicGenre === g && !state.customMusicGenre ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${g}</button>
              `).join("")}
            </div>
            <input value="${String(state.customMusicGenre || "").replace(/"/g, "&quot;")}" oninput="onCustomMusicGenreInput(this.value)" placeholder="Or specify a custom music genre (e.g. Carnatic Veena Fusion, Sufi Qawwali, 90s Synthwave)..." class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500" />
          </div>`;
        })() : ""}

        ${state.createTab === "dance" ? (() => {
          const primLg = state.selectedLangs[0] || "English";
          const regList = REGIONAL_DANCE_TYPES[primLg] || ["Kuchipudi", "Bharatanatyam", "Kathak", "Flamenco", "Ballroom"];
          const coreList = ["Movie / Cinematic Dance", "Folk Dance", "Classical Dance", "Contemporary / Modern", "Street / Hip-Hop", "Fusion Choreography"];
          const allDances = [...new Set([...coreList, ...regList])];
          return `
          <div class="p-3.5 rounded-2xl bg-slate-900/40 border border-slate-800 space-y-2.5">
            <div class="flex items-center justify-between gap-2">
              <label class="text-xs font-bold uppercase tracking-wider text-indigo-400">Dance Style (${primLg} &amp; Regional)</label>
              <span class="text-[10px] text-slate-400">Culture-specific dances adapt automatically to Language</span>
            </div>
            <div class="flex flex-wrap gap-1.5">
              ${allDances.map((d) => `
                <button onclick="setDanceTypeChip('${d.replace(/'/g, "\\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.selectedDanceType === d && !state.customDanceType ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${d}</button>
              `).join("")}
            </div>
            <input value="${String(state.customDanceType || "").replace(/"/g, "&quot;")}" oninput="onCustomDanceTypeInput(this.value)" placeholder="Or specify a custom dance style (e.g. Perini Sivatandavam, Salsa Fusion, Semi-Classical)..." class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500" />
          </div>`;
        })() : ""}

        ${state.createTab === "concert" ? (() => {
          const primLg = state.selectedLangs[0] || "English";
          const cPack = _getActiveCulturePack();
          const concertTypes = cPack?.concert?.venues || [
            "Indoor Concert",
            "Outdoor Concert",
            "Festival Concert",
            "Jam Session",
            "Beach Concert",
            "Unplugged / Rooftop Live",
          ];
          const concertGenres = cPack?.concert?.genres || [
            "Rock-Pop Fusion",
            "Indie Acoustic",
            "EDM / Festival",
            "Hip-Hop / Rap",
            "Jazz / Soul",
          ];
          const concertEnergies = [
            ["high_energy", "🔥 High-Energy Anthem"],
            ["soulful", "✨ Soulful & Intimate"],
            ["club_drop", "⚡ Club / Festival Drop"],
          ];
          const concertPerformers = [
            ["male_vocalist", "🎤 Male Vocalist"],
            ["female_vocalist", "🎤 Female Vocalist"],
            ["duet", "🎤 Male + Female Duet"],
            ["band_dj", "🎸 Band / DJ"],
          ];
          return `
          <div class="p-3.5 rounded-2xl bg-slate-900/40 border border-slate-800 space-y-3">
            <div class="flex items-center justify-between gap-2">
              <label class="text-xs font-bold uppercase tracking-wider text-indigo-400">Concert Builder (Zero-Prompt Auto-Compose)</label>
              <span class="text-[10px] text-slate-400">Driven by culture_presets.json — Theme &amp; Suno tags auto-composed</span>
            </div>
            ${_renderCulturePillBar()}
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">1. Venue &amp; Stage</div>
              <div class="flex flex-wrap gap-1.5">
                ${concertTypes.map((c) => `
                  <button onclick="setConcertTypeChip('${c.replace(/'/g, "\\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.selectedConcertType === c && !state.customConcertType ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${c}</button>
                `).join("")}
              </div>
              <input value="${String(state.customConcertType || "").replace(/"/g, "&quot;")}" oninput="onCustomConcertTypeInput(this.value)" placeholder="Optional custom venue (e.g. Temple Courtyard Sabha, Red Rocks Amphitheatre, Tokyo Dome)..." class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500" />
            </div>
            <div class="space-y-1.5">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">2. Music Genre &amp; Fusion</div>
                ${primLg !== "English" ? `
                <label class="flex items-center gap-1.5 text-xs text-indigo-300 font-semibold cursor-pointer">
                  <input type="checkbox" ${state.concertEnglishFusion ? "checked" : ""} onchange="toggleConcertEnglishFusion(this.checked)" class="accent-indigo-500 w-3.5 h-3.5" />
                  <span>+ English Fusion Lyrics (${primLg} + English)</span>
                </label>` : ""}
              </div>
              <div class="flex flex-wrap gap-1.5">
                ${concertGenres.map((g) => `
                  <button onclick="setConcertGenreChip('${g.replace(/'/g, "\\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.selectedConcertGenre === g ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${g}</button>
                `).join("")}
              </div>
            </div>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div class="space-y-1.5">
                <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">3. Energy &amp; Vibe</div>
                <div class="flex flex-wrap gap-1.5">
                  ${concertEnergies.map(([id, lbl]) => `
                    <button onclick="setConcertEnergyChip('${id}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.selectedConcertEnergy === id ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${lbl}</button>
                  `).join("")}
                </div>
              </div>
              <div class="space-y-1.5">
                <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">4. Lead Performer</div>
                <div class="flex flex-wrap gap-1.5">
                  ${concertPerformers.map(([id, lbl]) => `
                    <button onclick="setConcertPerformerChip('${id}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.selectedConcertPerformer === id ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${lbl}</button>
                  `).join("")}
                </div>
              </div>
            </div>
          </div>`;
        })() : ""}

        ${(state.createTab === "skit" || state.createTab === "webseries") ? (() => {
          const cPack = _getActiveCulturePack();
          const reelCats = cPack?.reel_categories || [
            { id: "pets", label: "🐾 Pets & Animals (Cats / Dogs)" },
            { id: "weather_nature", label: "🌦️ Weather & Cozy Nature" },
            { id: "couple", label: "💑 Couple / Relationship" },
            { id: "office", label: "💼 Office / WFH" },
          ];
          const reelSets = cPack?.reel_settings || [
            { id: "kitchen", label: "🏡 Kitchen" },
            { id: "living_room", label: "🛋️ Living Room" },
            { id: "auto", label: "✨ Auto-Pick Setting" },
          ];
          const reelTones = cPack?.reel_tones || [
            { id: "wholesome", label: "❤️ Wholesome & Cozy" },
            { id: "satire", label: "😂 Playful Satire" },
            { id: "deadpan", label: "😏 Deadpan Twist" },
            { id: "dramatic", label: "😱 Dramatic" },
          ];
          const localeHint = cPack?.locale_placeholder || "Auto: Authentic everyday setting (or type a specific city/neighborhood...)";
          return `
          <div class="p-3.5 rounded-2xl bg-slate-900/40 border border-slate-800 space-y-3">
            <div class="flex items-center justify-between gap-2">
              <label class="text-xs font-bold uppercase tracking-wider text-indigo-400">${state.createTab === "webseries" ? "Web Series Episode Builder (Zero-Prompt Auto-Compose)" : "Reel Builder (Global Zero-Prompt Auto-Compose)"}</label>
              <span class="text-[10px] text-slate-400">Driven by culture_presets.json — auto-adapts to Region &amp; Language</span>
            </div>
            ${_renderCulturePillBar()}
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">${state.createTab === "webseries" ? "1. Series Category" : "1. Reel Category"}</div>
              <div class="flex flex-wrap gap-1.5">
                ${reelCats.map((it) => `
                  <button onclick="setReelCategoryChip('${it.id}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.selectedReelCategory === it.id ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${it.label}</button>
                `).join("")}
                ${_renderUserPresetChips("skit", "reel_category", state.selectedReelCategory, "setReelCategoryChip", "Reel Category", true)}
              </div>
            </div>
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">2. Everyday Setting</div>
              <div class="flex flex-wrap gap-1.5">
                ${reelSets.map((it) => `
                  <button onclick="setReelSettingChip('${it.id}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.selectedReelSetting === it.id ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${it.label}</button>
                `).join("")}
                ${_renderUserPresetChips("skit", "everyday_setting", state.selectedReelSetting, "setReelSettingChip", "Everyday Setting", true)}
              </div>
            </div>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div class="space-y-1.5">
                <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">3. Humor / Story Tone</div>
                <div class="flex flex-wrap gap-1.5">
                  ${reelTones.map((it) => `
                    <button onclick="setReelToneChip('${it.id}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.selectedReelTone === it.id ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${it.label}</button>
                  `).join("")}
                  ${_renderUserPresetChips("skit", "humor_tone", state.selectedReelTone, "setReelToneChip", "Humor / Story Tone", true)}
                </div>
              </div>
              <div class="space-y-1.5">
                <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">4. Local / Cultural Flavor (Optional)</div>
                <input value="${String(state.customReelLocale || "").replace(/"/g, "&quot;")}" oninput="onCustomReelLocaleInput(this.value)" placeholder="${localeHint}" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500" />
              </div>
            </div>
          </div>`;
        })() : ""}

        ${state.createTab === "spiritual" ? (() => {
          const SPIRITUAL_PRESETS = {
            "Hinduism": ["Bhajans & Kirtan", "Vedic Mantras & Chants", "Suprabhatam & Aarti", "Bhagavad Gita Wisdom", "Stotra & Sloka Meaning", "Temple Darshan", "Meditation & Om Chanting", "Puranic Devotional Story"],
            "Christianity": ["Gospel Songs & Choir", "Worship Hymns", "Daily Bible Verse & Devotional", "Guided Prayer & Reflection", "Biblical Parables", "Sermon Highlight", "Psalms & Peace"],
            "Islam": ["Nasheeds & Spiritual Poetry", "Sufi Qasida & Hamd", "Quranic Reflections & Tafsir", "Daily Dua & Morning Adhkar", "Stories of the Prophets", "Ramadan / Jummah Reminder", "Gratitude & Sabr"],
            "Buddhism": ["Meditation Tracks & Bowls", "Monastery Chants & Sutras", "Dhammapada & Zen Teachings", "Guided Vipassana Meditation", "Buddhist Parables", "Compassion & Inner Stillness"],
            "Sikhism": ["Shabad Kirtan & Gurbani", "Morning Nitnem & Simran", "Sikh History & Sakhi", "Gurdwara Seva & Teachings", "Peaceful Waheguru Meditation"],
            "Judaism": ["Cantorial Psalms & Niggun", "Shabbat Blessings & Songs", "Torah Portion / Parasha", "Jewish Heritage & Wisdom", "Talmudic Parable"],
            "Universal Mindfulness": ["Meditation Tracks (432Hz)", "Guided Breathwork & Calm", "Morning Gratitude & Peace", "Stoic & Inner Wisdom", "Sleep & Healing Affirmations"],
          };
          const relList = Object.keys(SPIRITUAL_PRESETS);
          const curRel = state.spReligion || "Hinduism";
          const fmtList = SPIRITUAL_PRESETS[curRel] || SPIRITUAL_PRESETS["Universal Mindfulness"];
          const curFmt = state.spFormat || fmtList[0];
          const atmList = ["Warm Dawn Sacred Light", "Temple Brass Lamps & Incense", "Sunlit Cathedral Stained Glass", "Lantern-Lit Mosque Courtyard", "Mountain Monastery at Sunrise", "Golden Gurdwara Sarovar", "Candlelit Peaceful Study", "Serene Nature & Flowing River"];
          const curAtm = state.spAtmosphere || atmList[0];
          const relSlug = curRel.toLowerCase().replace(/[^a-z0-9]+/g, "_");
          return `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-amber-500/30 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <label class="text-xs font-bold uppercase tracking-wider text-amber-400">🙏 Spiritual &amp; Faith Builder (Multi-Religion Presets • 16:9 &amp; 9:16)</label>
              <span class="text-[10px] text-slate-400">Presets auto-adapt per faith — click + Add for your own custom traditions &amp; formats</span>
            </div>
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">1. Faith / Religion Tradition</div>
              <div class="flex flex-wrap gap-1.5">
                ${relList.map((r) => `
                  <button onclick="setSpReligionCustom('${r.replace(/'/g, "\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${curRel === r ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${r}</button>`).join("")}
                ${_renderUserPresetChips("spiritual", "sp_religion", curRel, "setSpReligionCustom", "Faith / Religion", false)}
              </div>
            </div>
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">2. ${escapeHtml(curRel)} Content Format</div>
              <div class="flex flex-wrap gap-1.5">
                ${fmtList.map((f) => `
                  <button onclick="setSpFormatCustom('${f.replace(/'/g, "\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${curFmt === f ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${f}</button>`).join("")}
                ${_renderUserPresetChips("spiritual", "sp_format_" + relSlug, curFmt, "setSpFormatCustom", curRel + " Format", false)}
              </div>
            </div>
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">3. Sacred Setting &amp; Atmosphere</div>
              <div class="flex flex-wrap gap-1.5">
                ${atmList.map((a) => `
                  <button onclick="setSpAtmosphereCustom('${a.replace(/'/g, "\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${curAtm === a ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${a}</button>`).join("")}
                ${_renderUserPresetChips("spiritual", "sp_atmosphere", curAtm, "setSpAtmosphereCustom", "Sacred Atmosphere", false)}
              </div>
            </div>
          </div>`;
        })() : ""}

        ${state.createTab === "relaxation" ? (() => {
          const purpList = ["Deep Sleep Music", "Evening Wind-Down", "432Hz Healing Frequency", "528Hz Solfeggio Calm", "Binaural Delta Sleep", "Meditation & Mindfulness", "Soothing Piano & Strings", "Rain & Gentle Thunder", "Ocean Waves & Breeze", "Lo-Fi Study & Focus", "Spa & Wellness Retreat", "Cozy Fireplace & Night"];
          const sceneList = ["Ocean Views & Sunset Coast", "Misty Forests & Waterfalls", "Mountains & Emerald Valleys", "Rainy Window & Cozy Cabin", "Zen Retreats & Luxury Spas", "Peaceful Wildlife & Meadows", "Rainy Cities & Night Skylines", "Scenic Countries & Villages", "Starry Sky & Aurora"];
          const curPurp = state.relPurpose || purpList[0];
          const curScene = state.relScene || sceneList[0];
          return `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-teal-500/30 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <label class="text-xs font-bold uppercase tracking-wider text-teal-400">🌿 Relaxation, Meditation &amp; Sleep Builder ($0 GPU Scenic Slideshow Ready)</label>
              <span class="text-[10px] text-slate-400">1 or more scenic images + soothing music — click + Add to save your own presets</span>
            </div>
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">1. Soundscape / Purpose</div>
              <div class="flex flex-wrap gap-1.5">
                ${purpList.map((pr) => `
                  <button onclick="setRelPurposeCustom('${pr.replace(/'/g, "\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${curPurp === pr ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${pr}</button>`).join("")}
                ${_renderUserPresetChips("relaxation", "rel_purpose", curPurp, "setRelPurposeCustom", "Soundscape / Purpose", false)}
              </div>
            </div>
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">2. Scenic Visual Theme (Nature, Ocean, Mountains, Cities, Retreats...)</div>
              <div class="flex flex-wrap gap-1.5">
                ${sceneList.map((sc) => `
                  <button onclick="setRelSceneCustom('${sc.replace(/'/g, "\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${curScene === sc ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${sc}</button>`).join("")}
                ${_renderUserPresetChips("relaxation", "rel_scene", curScene, "setRelSceneCustom", "Scenic Visual Theme", false)}
              </div>
            </div>
            ${_renderWorldLandmarkPicker("relaxation")}
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">3. Specific Place / Country / Mood Hint (Optional)</div>
              <input value="${String(state.relLocation || "").replace(/"/g, "&quot;")}" oninput="state.relLocation=this.value" placeholder="e.g. Kyoto bamboo forest in soft rain, Swiss Alps chalet at twilight, Maldives sunset lagoon..." class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-1.5 text-xs text-white focus:outline-none focus:border-teal-500" />
            </div>
          </div>`;
        })() : ""}

        ${state.createTab === "art_culture" ? (() => {
          const focusList = ["Fine Art & Painting", "Architecture & Monuments", "Cultural Festivals & Traditions", "Folk Crafts & Textiles", "Classical Performing Arts", "Culinary Heritage", "Museum Gallery Tour", "Poetry & Literature", "Sculpture & Ceramics"];
          const regionList = ["Auto / Global", "Indian & South Asian", "East Asian", "European & Renaissance", "Middle Eastern", "African Heritage", "Latin American & Indigenous", "Ancient Civilizations"];
          const styleList = ["Museum Curator Tour", "Cinematic Cultural Mini-Doc", "Poetic Visual Essay", "Festival Street Immersion", "Art Technique Breakdown", "Heritage Kids Story"];
          const curFoc = state.artFocus || focusList[0];
          const curReg = state.artRegion || regionList[0];
          const curSty = state.artStyle || styleList[0];
          return `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-rose-500/30 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <label class="text-xs font-bold uppercase tracking-wider text-rose-400">🎨 Art &amp; Culture Studio Builder (Gallery &amp; Heritage Presets)</label>
              <span class="text-[10px] text-slate-400">Supports Full Motion or $0 GPU Museum Slideshow — click + Add to save your own presets</span>
            </div>
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">1. Art &amp; Culture Focus</div>
              <div class="flex flex-wrap gap-1.5">
                ${focusList.map((fc) => `
                  <button onclick="setArtFocusCustom('${fc.replace(/'/g, "\\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${curFoc === fc ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${fc}</button>`).join("")}
                ${_renderUserPresetChips("art_culture", "art_focus", curFoc, "setArtFocusCustom", "Art & Culture Focus", false)}
              </div>
            </div>
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">2. Cultural Region / Era</div>
              <div class="flex flex-wrap gap-1.5">
                ${regionList.map((rg) => `
                  <button onclick="setArtRegionCustom('${rg.replace(/'/g, "\\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${curReg === rg ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${rg}</button>`).join("")}
                ${_renderUserPresetChips("art_culture", "art_region", curReg, "setArtRegionCustom", "Cultural Region / Era", false)}
              </div>
            </div>
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">3. Storytelling Style</div>
              <div class="flex flex-wrap gap-1.5">
                ${styleList.map((st) => `
                  <button onclick="setArtStyleCustom('${st.replace(/'/g, "\\'")}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${curSty === st ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${st}</button>`).join("")}
                ${_renderUserPresetChips("art_culture", "art_style", curSty, "setArtStyleCustom", "Storytelling Style", false)}
              </div>
            </div>
            ${_renderWorldLandmarkPicker("art_culture")}
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">4. Specific Artist, Monument, Festival or Craft (Optional)</div>
              <input value="${String(state.artSubject || "").replace(/"/g, "&quot;")}" oninput="state.artSubject=this.value" placeholder="e.g. Chola bronze sculptures, Van Gogh Starry Night, Kyoto Kintsugi pottery, Diwali Rangoli..." class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-1.5 text-xs text-white focus:outline-none focus:border-rose-500" />
            </div>
          </div>`;
        })() : ""}

        ${state.createTab === "audio_to_video" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-fuchsia-500/30 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-bold uppercase tracking-wider text-fuchsia-400">🎙️ Audio → Video Converter (Auto-Transcribe → Live Workflow)</span>
              <span class="text-[10px] text-slate-400">Powered by lumina-ingest-dub (:8784) → runs in Live Workflow</span>
            </div>
            <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-2">
              <label class="text-[11px] font-bold text-white block">1. Upload Audio File (.mp3, .wav, .m4a, .ogg)</label>
              <div class="flex items-center gap-2">
                <input id="tf-a2v-file" type="file" accept="audio/*,.mp3,.wav,.m4a,.ogg" onchange="uploadTransformAudioToScript()" class="flex-1 text-xs text-slate-300" />
                <button type="button" onclick="uploadTransformAudioToScript()" class="px-3 py-1.5 rounded-lg bg-fuchsia-600 hover:bg-fuchsia-500 text-white text-xs font-bold shrink-0">Auto-Transcribe</button>
              </div>
              ${state.tfA2vFileName ? `<div class="text-[11px] text-emerald-400 font-semibold">✓ Transcribed "${escapeHtml(state.tfA2vFileName)}" into Custom Script below — pick an Output Mode ($0 GPU Static+VFX/Lyrics or Full Motion) and click Create Production!</div>` : `<div class="text-[10px] text-slate-400">Uploads to lumina-ingest-dub, extracts the exact script/lyrics into Section 03, and launches directly in Live Workflow.</div>`}
            </div>
          </div>` : ""}

        ${state.createTab === "video_dub" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-sky-500/30 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-bold uppercase tracking-wider text-sky-400">🌍 Video Dubbing &amp; Lip-Sync Studio (Bridged to Live Workflow)</span>
              <span class="text-[10px] text-slate-400">Powered by lumina-ingest-dub (:8784) • auto-opens in Live Workflow</span>
            </div>
            <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-2">
              <label class="text-[11px] font-bold text-white block">1. Upload Video to Dub (.mp4, .mov, .mkv)</label>
              <input id="tf-dub-file" type="file" accept="video/*,.mp4,.mov,.mkv" class="w-full text-xs text-slate-300" />
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
              <div>
                <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Voice Gender</label>
                <select id="tf-dub-gender" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">
                  <option value="auto">Auto-Match Speaker</option>
                  <option value="female">Female Neural Voice</option>
                  <option value="male">Male Neural Voice</option>
                </select>
              </div>
              <label class="flex items-center gap-2 p-2.5 rounded-xl bg-slate-950/60 border border-slate-800 text-xs text-white cursor-pointer">
                <input id="tf-dub-lipsync" type="checkbox" checked class="accent-indigo-500 w-3.5 h-3.5" />
                <span><strong>Lip-Sync Alignment</strong></span>
              </label>
              <label class="flex items-center gap-2 p-2.5 rounded-xl bg-slate-950/60 border border-slate-800 text-xs text-white cursor-pointer">
                <input id="tf-dub-bgm" type="checkbox" checked class="accent-indigo-500 w-3.5 h-3.5" />
                <span><strong>Preserve Original BGM</strong></span>
              </label>
            </div>
            <div class="text-[11px] text-slate-400">Pick your target language in <strong>04 Output &amp; Delivery</strong> on the right, then click <strong>Create Production</strong> — the dubbed video automatically opens in <strong>Live Workflow</strong>!</div>
          </div>` : ""}

        ${state.createTab === "footage_enhance" ? (() => {
          const enhPresets = [
            ["wedding_cinema", "💍 Wedding Cinema Highlight (Slow-Mo + Warm Grade + Audio)"],
            ["cinematic_grade", "🎬 Cinematic Color Grade & Audio Polish"],
            ["slowmo_dreamy", "✨ Dreamy Slow-Motion & Zooms"],
            ["social_pop", "📱 Viral Social Reel Pop (Sharpen + Punchy Audio)"],
            ["audio_master", "🎙️ Studio Audio Cleanup & -14 LUFS Master"],
          ];
          const curEnh = state.tfEnhPreset || "wedding_cinema";
          return `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-amber-500/30 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-bold uppercase tracking-wider text-amber-400">💍 Wedding &amp; Raw Footage Enhancer (Bridged to Live Workflow)</span>
              <span class="text-[10px] text-slate-400">Powered by lumina-footage-enhancer (:8785) • auto-opens in Live Workflow</span>
            </div>
            <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-2">
              <label class="text-[11px] font-bold text-white block">1. Upload Raw Wedding / Event / Phone Footage (.mp4, .mov, .jpg, .png)</label>
              <input id="tf-enh-file" type="file" accept="video/*,image/*,audio/*" class="w-full text-xs text-slate-300" />
            </div>
            <div class="space-y-1.5">
              <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">2. Enhancement Preset</div>
              <div class="flex flex-wrap gap-1.5">
                ${enhPresets.map(([id, lbl]) => `
                  <button type="button" onclick="state.tfEnhPreset='${id}'; render();" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${curEnh === id ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${lbl}</button>`).join("")}
                ${_renderUserPresetChips("footage_enhance", "enh_preset", curEnh, "setTfEnhPresetCustom", "Enhancement Preset", false)}
              </div>
            </div>
            <div class="text-[11px] text-slate-400">Click <strong>Create Production</strong> — enhances your raw footage and automatically opens the finished master inside <strong>Live Workflow</strong> for preview &amp; publishing!</div>
          </div>`;
        })() : ""}

        ${state.createTab === "podcast" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-indigo-500/30 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-bold uppercase tracking-wider text-indigo-400">🎙️ AI Video Podcast Studio Builder (Zero-Prompt + Photo Upload)</span>
              <span class="text-[10px] text-slate-400">Static 3-angle broadcast rig for crisp lip-sync</span>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5">
                <div class="text-[11px] font-bold text-white">📷 Upload Host Photo (Optional)</div>
                <input id="pod-host-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('pod-host-file', 'Podcast Host', 'podcast,host')" class="text-[11px] text-slate-300 w-full" />
              </div>
              <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5">
                <div class="text-[11px] font-bold text-white">📷 Upload Guest Photo (Optional)</div>
                <input id="pod-guest-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('pod-guest-file', 'Podcast Guest', 'podcast,guest')" class="text-[11px] text-slate-300 w-full" />
              </div>
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Podcast Genre</label>
              <div class="flex flex-wrap gap-1.5">
                ${["Tech & AI", "Business & Founders", "Comedy & Pop Culture", "Health & Wellness", "Personal Finance", "True Crime", "Sports Talk"].map((g) => `
                  <button onclick="state.podGenre='${g}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.podGenre || "Tech & AI") === g ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${g}</button>`).join("")}
                ${_renderUserPresetChips("podcast", "pod_genre", state.podGenre || "Tech & AI", "setPodGenreCustom", "Podcast Genre", false)}
              </div>
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Studio Set</label>
              <div class="flex flex-wrap gap-1.5">
                ${["Warm Brick Loft", "Late-Night Neon Desk", "Minimalist White Studio", "Cozy Lounge Couch", "Executive Boardroom"].map((s) => `
                  <button onclick="state.podStudio='${s}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.podStudio || "Warm Brick Loft") === s ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${s}</button>`).join("")}
                ${_renderUserPresetChips("podcast", "pod_studio", state.podStudio || "Warm Brick Loft", "setPodStudioCustom", "Studio Set", false)}
              </div>
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Format</label>
              <div class="flex flex-wrap gap-1.5">
                ${["2-Host Conversation", "Host + Guest Interview", "Solo Video Podcast"].map((f) => `
                  <button onclick="state.podFormat='${f}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.podFormat || "2-Host Conversation") === f ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${f}</button>`).join("")}
              </div>
            </div>
          </div>` : ""}

        ${state.createTab === "product_review" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-emerald-500/30 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-bold uppercase tracking-wider text-emerald-400">📦 Product Review Builder (On-Camera OR Faceless Hands-Only)</span>
              <div class="inline-flex p-0.5 rounded-xl bg-slate-950 border border-slate-800">
                <button onclick="state.revPresenterMode='faceless'; render();" class="px-3 py-1 rounded-lg text-xs font-bold ${(state.revPresenterMode || "faceless") === "faceless" ? "bg-emerald-600 text-white" : "text-slate-400"}">🙌 Faceless Hands-Only</button>
                <button onclick="state.revPresenterMode='on_camera'; render();" class="px-3 py-1 rounded-lg text-xs font-bold ${state.revPresenterMode === "on_camera" ? "bg-indigo-600 text-white" : "text-slate-400"}">👤 On-Camera Reviewer</button>
              </div>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
              <div>
                <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Product Name</label>
                <input value="${escapeHtml(state.revProductName || "")}" oninput="state.revProductName=this.value" placeholder="e.g. Sony WH-1000XM6, Espresso Maker..." class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
              </div>
              <div class="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800">
                <div class="text-[10px] font-bold text-emerald-400 mb-1">📷 Upload Product Photo</div>
                <input id="rev-prod-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('rev-prod-file', state.revProductName || 'Reviewed Product', 'product_review,product')" class="text-[11px] text-slate-300 w-full" />
              </div>
              ${state.revPresenterMode === "on_camera" ? `
              <div class="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800">
                <div class="text-[10px] font-bold text-indigo-400 mb-1">📷 Upload Reviewer Photo (or pick Cast below)</div>
                <input id="rev-person-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('rev-person-file', 'Product Reviewer', 'product_review,reviewer')" class="text-[11px] text-slate-300 w-full" />
              </div>` : `
              <div class="p-2.5 rounded-xl bg-emerald-500/10 border border-emerald-500/30 flex items-center text-[11px] text-emerald-300">
                🙌 Faceless Mode: Zero faces shown — overhead &amp; macro hands unboxing, tapping &amp; testing with voiceover!
              </div>`}
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Product Category</label>
              <div class="flex flex-wrap gap-1.5">
                ${["Tech & Gadgets", "Skincare & Beauty", "Home & Kitchen", "Fitness Gear", "Fashion", "Automotive", "SaaS / App"].map((c) => `
                  <button onclick="state.revCategory='${c}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.revCategory || "Tech & Gadgets") === c ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${c}</button>`).join("")}
              </div>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div>
                <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Review Format</label>
                <div class="flex flex-wrap gap-1.5">
                  ${["Unboxing & First Impressions", "Hands-On Pros & Cons", "30-Day Verdict", "Versus Comparison"].map((s) => `
                    <button onclick="state.revStyle='${s}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.revStyle || "Unboxing & First Impressions") === s ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${s}</button>`).join("")}
                </div>
              </div>
              <div>
                <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Studio Desk / Setting</label>
                <div class="flex flex-wrap gap-1.5">
                  ${["Matte Dark Tech Desk", "Bright Daylight Vanity", "Kitchen Countertop", "Outdoor Field Test"].map((d) => `
                    <button onclick="state.revDesk='${d}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.revDesk || "Matte Dark Tech Desk") === d ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${d}</button>`).join("")}
                </div>
              </div>
            </div>
          </div>` : ""}

        ${state.createTab === "advertising" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-rose-500/30 space-y-3">
            <span class="text-xs font-bold uppercase tracking-wider text-rose-400">📣 Advertising &amp; Commercial Builder</span>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div>
                <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Brand / Product Name</label>
                <input value="${escapeHtml(state.adProductName || "")}" oninput="state.adProductName=this.value" placeholder="e.g. Aura Coffee Roasters, GlowDrop Serum..." class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
              </div>
              <div class="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800">
                <div class="text-[10px] font-bold text-rose-400 mb-1">📷 Upload Product / Brand Photo</div>
                <input id="ad-prod-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('ad-prod-file', state.adProductName || 'Ad Product', 'advertising,product')" class="text-[11px] text-slate-300 w-full" />
              </div>
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Commercial Format</label>
              <div class="flex flex-wrap gap-1.5">
                ${["UGC Smartphone Testimonial", "Luxury Cinematic Hero Spot", "Problem → Solution Hook", "SaaS / App Promo", "Flash Sale Commercial"].map((s) => `
                  <button onclick="state.adStyle='${s}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.adStyle || "UGC Smartphone Testimonial") === s ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${s}</button>`).join("")}
              </div>
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Call-to-Action Goal</label>
              <div class="flex flex-wrap gap-1.5">
                ${["Shop Now", "Start Free Trial", "Link in Bio", "Limited Time Offer"].map((c) => `
                  <button onclick="state.adCta='${c}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.adCta || "Shop Now") === c ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${c}</button>`).join("")}
              </div>
            </div>
          </div>` : ""}

        ${state.createTab === "diy" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-amber-500/30 space-y-3">
            <span class="text-xs font-bold uppercase tracking-wider text-amber-400">🛠️ DIY &amp; How-To Tutorial Builder</span>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">DIY Category</label>
              <div class="flex flex-wrap gap-1.5">
                ${["Cooking & Recipes", "Home Improvement & Woodwork", "Electronics & Maker", "Gardening & Plants", "Arts & Crafts", "Fitness Form Guide", "Car Maintenance"].map((c) => `
                  <button onclick="state.diyCategory='${c}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.diyCategory || "Cooking & Recipes") === c ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${c}</button>`).join("")}
              </div>
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Camera Framing</label>
              <div class="flex flex-wrap gap-1.5">
                ${["Overhead Top-Down Step-by-Step", "Over-the-Shoulder Workbench", "Host Demo + Macro Cutaways"].map((cam) => `
                  <button onclick="state.diyCamera='${cam}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.diyCamera || "Overhead Top-Down Step-by-Step") === cam ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${cam}</button>`).join("")}
              </div>
            </div>
            <div class="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800">
              <div class="text-[10px] font-bold text-amber-400 mb-1">📷 Optional Finished Project / Reference Photo</div>
              <input id="diy-ref-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('diy-ref-file', 'DIY Reference', 'diy,reference')" class="text-[11px] text-slate-300 w-full" />
            </div>
          </div>` : ""}

        ${state.createTab === "training_hr" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-indigo-500/30 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-bold uppercase tracking-wider text-indigo-400">🎓 Corporate Training &amp; HR Studio (Synthesia-Style Multi-Language)</span>
              <span class="text-[10px] text-slate-400">Paste SOP/policy in Custom Script below + dub into 10 languages ($0 extra GPU)</span>
            </div>
            <div class="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800">
              <div class="text-[10px] font-bold text-indigo-400 mb-1">📷 Upload HR Leader / Trainer Photo (or pick Cast below)</div>
              <input id="hr-person-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('hr-person-file', 'Corporate Trainer', 'training_hr,presenter')" class="text-[11px] text-slate-300 w-full" />
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Training Module</label>
              <div class="flex flex-wrap gap-1.5">
                ${["New Employee Onboarding", "Cybersecurity & Phishing", "Workplace Safety / OSHA", "DEI & Compliance", "HR Policy & Benefits", "Software SOP Walkthrough"].map((m) => `
                  <button onclick="state.hrTopic='${m}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.hrTopic || "New Employee Onboarding") === m ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${m}</button>`).join("")}
                ${_renderUserPresetChips("training_hr", "hr_topic", state.hrTopic || "New Employee Onboarding", "setHrTopicCustom", "Training Module", false)}
              </div>
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Workplace Environment</label>
              <div class="flex flex-wrap gap-1.5">
                ${["Modern Corporate Office", "Minimalist Training Studio", "Warehouse / Factory Floor", "Hospital / Clinical", "Executive Boardroom"].map((s) => `
                  <button onclick="state.hrSet='${s}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.hrSet || "Modern Corporate Office") === s ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${s}</button>`).join("")}
                ${_renderUserPresetChips("training_hr", "hr_set", state.hrSet || "Modern Corporate Office", "setHrSetCustom", "Workplace Environment", false)}
              </div>
            </div>
          </div>` : ""}

        ${state.createTab === "real_estate" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-emerald-500/30 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-bold uppercase tracking-wider text-emerald-400">🏠 Real Estate &amp; Property Tour Builder</span>
              <div class="inline-flex p-0.5 rounded-xl bg-slate-950 border border-slate-800">
                <button onclick="state.reMode='faceless'; render();" class="px-3 py-1 rounded-lg text-xs font-bold ${(state.reMode || "faceless") === "faceless" ? "bg-emerald-600 text-white" : "text-slate-400"}">🎥 Faceless Walkthrough</button>
                <button onclick="state.reMode='on_camera'; render();" class="px-3 py-1 rounded-lg text-xs font-bold ${state.reMode === "on_camera" ? "bg-indigo-600 text-white" : "text-slate-400"}">👤 On-Camera Realtor</button>
              </div>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div class="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800">
                <div class="text-[10px] font-bold text-emerald-400 mb-1">📷 Upload Property Photo</div>
                <input id="re-prop-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('re-prop-file', 'Property Listing', 'real_estate,property')" class="text-[11px] text-slate-300 w-full" />
              </div>
              ${state.reMode === "on_camera" ? `
              <div class="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800">
                <div class="text-[10px] font-bold text-indigo-400 mb-1">📷 Upload Realtor Photo (or pick Cast below)</div>
                <input id="re-agent-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('re-agent-file', 'Real Estate Agent', 'real_estate,agent')" class="text-[11px] text-slate-300 w-full" />
              </div>` : `<div class="p-2.5 rounded-xl bg-emerald-500/10 border border-emerald-500/30 flex items-center text-[11px] text-emerald-300">🎥 Steady architectural gimbal tour with crisp voiceover narration.</div>`}
            </div>
            <div class="flex flex-wrap gap-1.5">
              ${["Luxury Villa Showcase", "Modern Apartment Tour", "Commercial Office Listing", "Vacation Rental / Airbnb", "Neighborhood Lifestyle Guide"].map((p) => `
                <button onclick="state.rePropType='${p}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.rePropType || "Luxury Villa Showcase") === p ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${p}</button>`).join("")}
            </div>
          </div>` : ""}

        ${state.createTab === "explainer" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-violet-500/30 space-y-3">
            <span class="text-xs font-bold uppercase tracking-wider text-violet-400">💼 SaaS Explainer &amp; B2B Sales Pitch Builder</span>
            <div class="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800">
              <div class="text-[10px] font-bold text-violet-400 mb-1">📷 Optional App Screenshot / Pitch Slide / Presenter Photo</div>
              <input id="ex-slide-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('ex-slide-file', 'SaaS Visual', 'explainer,saas')" class="text-[11px] text-slate-300 w-full" />
            </div>
            <div class="flex flex-wrap gap-1.5">
              ${["SaaS Product Demo", "Investor Pitch Video", "B2B Cold Sales Outreach", "Feature Launch Announcement", "Quarterly Executive Update"].map((s) => `
                <button onclick="state.exStyle='${s}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.exStyle || "SaaS Product Demo") === s ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${s}</button>`).join("")}
            </div>
          </div>` : ""}

        ${state.createTab === "news_briefing" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-sky-500/30 space-y-3">
            <span class="text-xs font-bold uppercase tracking-wider text-sky-400">📰 News Anchor &amp; Market Briefing Studio</span>
            <div class="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800">
              <div class="text-[10px] font-bold text-sky-400 mb-1">📷 Upload News Anchor Photo (or pick Cast below)</div>
              <input id="nb-anchor-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('nb-anchor-file', 'News Anchor', 'news_briefing,anchor')" class="text-[11px] text-slate-300 w-full" />
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div>
                <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Briefing Beat</label>
                <div class="flex flex-wrap gap-1.5">
                  ${["Daily Tech & AI Briefing", "Stock & Market Recap", "Breaking Industry Update", "Internal Company Townhall", "Sports Desk Highlights"].map((b) => `
                    <button onclick="state.nbBeat='${b}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.nbBeat || "Daily Tech & AI Briefing") === b ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${b}</button>`).join("")}
                </div>
              </div>
              <div>
                <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Newsroom Set</label>
                <div class="flex flex-wrap gap-1.5">
                  ${["Broadcast Newsroom Desk", "Glass City Skyline Studio", "Bloomberg-Style Wall Desk"].map((d) => `
                    <button onclick="state.nbDesk='${d}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.nbDesk || "Broadcast Newsroom Desk") === d ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${d}</button>`).join("")}
                </div>
              </div>
            </div>
          </div>` : ""}

        ${state.createTab === "education" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-teal-500/30 space-y-3">
            <span class="text-xs font-bold uppercase tracking-wider text-teal-400">📚 Education &amp; Micro-Lesson Studio</span>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div>
                <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Subject / Track</label>
                <div class="flex flex-wrap gap-1.5">
                  ${["Science & Concept Explainer", "History Animated Story", "Language Learning Lesson", "Exam Prep Quick Revision", "Kids Moral & Bedtime Story"].map((s) => `
                    <button onclick="state.edSubject='${s}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.edSubject || "Science & Concept Explainer") === s ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${s}</button>`).join("")}
                </div>
              </div>
              <div>
                <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Teaching Style</label>
                <div class="flex flex-wrap gap-1.5">
                  ${["Engaging Visual Storytelling", "Teacher-to-Camera Demo", "Illustrated Kids Animation"].map((st) => `
                    <button onclick="state.edStyle='${st}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.edStyle || "Engaging Visual Storytelling") === st ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${st}</button>`).join("")}
                </div>
              </div>
            </div>
          </div>` : ""}

        ${state.createTab === "virtual_teacher" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-cyan-500/30 space-y-3">
            <div class="flex items-center justify-between flex-wrap gap-2">
              <span class="text-xs font-bold uppercase tracking-wider text-cyan-400">👩‍🏫 Virtual Teacher &amp; Educational Lessons</span>
              <span class="text-[11px] text-slate-400">Consistent AI Teacher across an entire course or curriculum</span>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5">
                <label class="text-[10px] font-bold uppercase text-slate-400 block">📸 Upload Virtual Teacher Photo (or pick Cast below)</label>
                <input id="vt-teacher-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('vt-teacher-file', 'Virtual Teacher', 'virtual_teacher,teacher')" class="text-[11px] text-slate-300 w-full" />
              </div>
              <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5">
                <label class="text-[10px] font-bold uppercase text-slate-400 block">📑 Upload Lesson Slide / Diagram (Optional)</label>
                <input id="vt-slide-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('vt-slide-file', 'Lesson Visual Aid', 'virtual_teacher,diagram')" class="text-[11px] text-slate-300 w-full" />
              </div>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div>
                <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Curriculum / Lesson Track</label>
                <div class="flex flex-wrap gap-1.5">
                  ${["K-12 Classroom Lesson", "University Lecture", "Kids Animated Story Lesson", "STEM Concept Visualized", "History & Social Studies", "Language Immersion Class"].map((tr) => `
                    <button onclick="state.vtTrack='${tr}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.vtTrack || "K-12 Classroom Lesson") === tr ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${tr}</button>`).join("")}
                </div>
              </div>
              <div>
                <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Classroom Setting</label>
                <div class="flex flex-wrap gap-1.5">
                  ${["Modern Bright Classroom", "University Lecture Hall", "Colorful Kids Studio", "Interactive STEM Lab"].map((rm) => `
                    <button onclick="state.vtRoom='${rm}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.vtRoom || "Modern Bright Classroom") === rm ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${rm}</button>`).join("")}
                </div>
              </div>
            </div>
          </div>` : ""}

        ${state.createTab === "tutoring" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-lime-500/30 space-y-3">
            <div class="flex items-center justify-between flex-wrap gap-2">
              <span class="text-xs font-bold uppercase tracking-wider text-lime-400">📐 1-on-1 Tutoring &amp; Exam Prep Studio</span>
              <div class="flex gap-1.5">
                <button onclick="state.tuMode='on_camera'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.tuMode || "on_camera") === "on_camera" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">👤 On-Camera Tutor</button>
                <button onclick="state.tuMode='faceless'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.tuMode === "faceless" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">✍️ Faceless Whiteboard / Tablet</button>
              </div>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5">
                <label class="text-[10px] font-bold uppercase text-slate-400 block">📝 Upload Homework Problem / Diagram (Optional)</label>
                <input id="tu-problem-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('tu-problem-file', 'Tutoring Problem', 'tutoring,problem')" class="text-[11px] text-slate-300 w-full" />
              </div>
              ${(state.tuMode || "on_camera") === "on_camera" ? `
                <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5">
                  <label class="text-[10px] font-bold uppercase text-slate-400 block">📸 Upload Tutor Photo (or pick Cast below)</label>
                  <input id="tu-tutor-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('tu-tutor-file', 'Private Tutor', 'tutoring,tutor')" class="text-[11px] text-slate-300 w-full" />
                </div>` : `
                <div class="p-3 rounded-xl bg-lime-500/10 border border-lime-500/30 flex items-center text-[11px] text-lime-200">
                  ✍️ Faceless Overhead Mode: Clean pen-on-paper / whiteboard step-by-step breakdowns with zero face cuts (Khan Academy style).
                </div>`}
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Subject / Exam Track</label>
              <div class="flex flex-wrap gap-1.5">
                ${["Math & Calculus Step-by-Step", "Physics & Chemistry Problems", "K-12 Homework Helper", "SAT / GRE / MCAT / JEE Prep", "Coding Interview & DSA", "Language Pronunciation & Grammar"].map((sub) => `
                  <button onclick="state.tuSubject='${sub}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.tuSubject || "Math & Calculus Step-by-Step") === sub ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${sub}</button>`).join("")}
              </div>
            </div>
          </div>` : ""}

        ${state.createTab === "tutorial" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-blue-500/30 space-y-3">
            <div class="flex items-center justify-between flex-wrap gap-2">
              <span class="text-xs font-bold uppercase tracking-wider text-blue-400">🖥️ Step-by-Step Software &amp; App Tutorials</span>
              <div class="flex gap-1.5">
                <button onclick="state.tutMode='instructor'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.tutMode || "instructor") === "instructor" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">👤 Instructor + Visuals</button>
                <button onclick="state.tutMode='faceless'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.tutMode === "faceless" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">🖱️ Faceless Walkthrough</button>
              </div>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5">
                <label class="text-[10px] font-bold uppercase text-slate-400 block">🖼️ Upload App Screenshot / UI Mockup (Optional)</label>
                <input id="tut-ui-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('tut-ui-file', 'Tutorial Screen', 'tutorial,ui')" class="text-[11px] text-slate-300 w-full" />
              </div>
              ${(state.tutMode || "instructor") === "instructor" ? `
                <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5">
                  <label class="text-[10px] font-bold uppercase text-slate-400 block">📸 Upload Instructor Photo (or pick Cast below)</label>
                  <input id="tut-inst-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('tut-inst-file', 'Tutorial Instructor', 'tutorial,instructor')" class="text-[11px] text-slate-300 w-full" />
                </div>` : `
                <div class="p-3 rounded-xl bg-blue-500/10 border border-blue-500/30 flex items-center text-[11px] text-blue-200">
                  🖱️ Faceless Walkthrough: Crisp hands-on keyboard/screen framing &amp; chronological step visuals with voiceover.
                </div>`}
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Tutorial Category</label>
              <div class="flex flex-wrap gap-1.5">
                ${["Software & SaaS How-To", "Coding & Dev Tools", "Excel & Data Analytics", "Design & Creative (Figma / Video)", "AI Tools & Prompting", "Mobile App Walkthrough"].map((cat) => `
                  <button onclick="state.tutCategory='${cat}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.tutCategory || "Software & SaaS How-To") === cat ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${cat}</button>`).join("")}
              </div>
            </div>
          </div>` : ""}

        ${state.createTab === "tech_training" ? `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-orange-500/30 space-y-3">
            <div class="flex items-center justify-between flex-wrap gap-2">
              <span class="text-xs font-bold uppercase tracking-wider text-orange-400">⚙️ Technical &amp; Engineering Training Studio</span>
              <div class="flex gap-1.5">
                <button onclick="state.ttMode='instructor'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.ttMode || "instructor") === "instructor" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">👷 Technical Instructor</button>
                <button onclick="state.ttMode='faceless'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.ttMode === "faceless" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">🔧 Faceless Bench / Cutaway</button>
              </div>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5">
                <label class="text-[10px] font-bold uppercase text-slate-400 block">📐 Upload Equipment Photo / Architecture Diagram</label>
                <input id="tt-equip-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('tt-equip-file', 'Technical Diagram', 'tech_training,equipment')" class="text-[11px] text-slate-300 w-full" />
              </div>
              ${(state.ttMode || "instructor") === "instructor" ? `
                <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5">
                  <label class="text-[10px] font-bold uppercase text-slate-400 block">📸 Upload Engineer / Trainer Photo (or pick Cast below)</label>
                  <input id="tt-eng-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('tt-eng-file', 'Technical Trainer', 'tech_training,engineer')" class="text-[11px] text-slate-300 w-full" />
                </div>` : `
                <div class="p-3 rounded-xl bg-orange-500/10 border border-orange-500/30 flex items-center text-[11px] text-orange-200">
                  🔧 Faceless Bench / Cutaway: Macro hands-on equipment SOP, safety callouts, and system architecture visuals.
                </div>`}
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Technical Domain</label>
              <div class="flex flex-wrap gap-1.5">
                ${["Cloud / DevOps & Architecture", "Hardware & Industrial SOP", "Field Service & Repair", "Cybersecurity Incident Response", "Manufacturing & Lab Safety", "Medical / Clinical Procedure"].map((dom) => `
                  <button onclick="state.ttDomain='${dom}'; render();" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.ttDomain || "Cloud / DevOps & Architecture") === dom ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${dom}</button>`).join("")}
              </div>
            </div>
          </div>` : ""}

        ${state.createTab === "event_film" ? (() => {
          const evMode = state.evMode || "create";
          const evTypes = ["Indian Wedding", "Western Wedding", "Save-the-Date & Engagement", "Graduation", "Baby Shower", "Birthday Tribute", "Anniversary", "Housewarming", "Corporate Gala & Festival"];
          const evMoods = ["Warm Romantic Golden Hour", "Royal Grand Celebration", "Joyful Candid Dance", "Dreamy Slow-Mo Cinema", "Nostalgic Family Tribute"];
          const curEv = state.evType || "Indian Wedding";
          const curMood = state.evMood || "Warm Romantic Golden Hour";
          return `
          <div class="p-4 rounded-2xl bg-slate-900/40 border border-pink-500/30 space-y-3">
            <div class="flex items-center justify-between flex-wrap gap-2">
              <span class="text-xs font-bold uppercase tracking-wider text-pink-400">💍 Weddings &amp; Celebrations (Create from Photos OR Enhance Raw Footage)</span>
              <div class="inline-flex p-0.5 rounded-xl bg-slate-950 border border-slate-800">
                <button type="button" onclick="state.evMode='create'; render();" class="px-3 py-1 rounded-lg text-xs font-bold ${evMode === "create" ? "bg-indigo-600 text-white" : "text-slate-400"}">✨ Create Event Film</button>
                <button type="button" onclick="state.evMode='enhance'; render();" class="px-3 py-1 rounded-lg text-xs font-bold ${evMode === "enhance" ? "bg-amber-500 text-slate-950" : "text-slate-400"}">🎥 Enhance Raw Event Footage</button>
              </div>
            </div>
            ${evMode === "enhance" ? `
            <div class="p-3 rounded-xl bg-slate-950/60 border border-amber-500/30 space-y-1.5">
              <label class="text-[11px] font-bold text-amber-400 block">🎥 Upload Raw Event Video / Clips (.mp4, .mov) — auto slow-mo, color grade &amp; audio polish → Live Workflow</label>
              <input id="tf-enh-file" type="file" accept="video/*,image/*,audio/*" class="text-xs text-slate-300 w-full" />
            </div>` : `
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5">
                <label class="text-[10px] font-bold uppercase text-slate-400 block">📸 Upload Couple / Honoree Photo (or pick Cast below)</label>
                <input id="ev-couple-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('ev-couple-file', 'Event Honoree', 'event_film,couple')" class="text-[11px] text-slate-300 w-full" />
              </div>
              <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5">
                <label class="text-[10px] font-bold uppercase text-slate-400 block">🏛️ Upload Venue / Decor Photo (Optional)</label>
                <input id="ev-venue-file" type="file" accept="image/*" onchange="_quickUploadRefPhoto('ev-venue-file', 'Event Venue', 'event_film,venue')" class="text-[11px] text-slate-300 w-full" />
              </div>
            </div>`}
            <div class="space-y-1.5">
              <label class="text-[10px] font-bold uppercase text-slate-400 block">1. Event Type (Global + Personal Presets)</label>
              <div class="flex flex-wrap gap-1.5">
                ${evTypes.map((ev) => `
                  <button type="button" onclick="setEvTypeCustom('${ev.replace(/'/g, "\'")}')" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${curEv === ev ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${ev}</button>`).join("")}
                ${_renderUserPresetChips("event_film", "ev_type", curEv, "setEvTypeCustom", "Event Type", false)}
              </div>
            </div>
            <div class="space-y-1.5">
              <label class="text-[10px] font-bold uppercase text-slate-400 block">2. Cinematic Mood &amp; Style</label>
              <div class="flex flex-wrap gap-1.5">
                ${evMoods.map((m) => `
                  <button type="button" onclick="setEvMoodCustom('${m.replace(/'/g, "\'")}')" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${curMood === m ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${m}</button>`).join("")}
                ${_renderUserPresetChips("event_film", "ev_mood", curMood, "setEvMoodCustom", "Event Mood", false)}
              </div>
            </div>
          </div>`;
        })() : ""}

          ${hasBlueprintSection ? `
            </div>
          </section>` : ""}

        ${hasCastSection ? (() => {
          const allRefs = state.refLibData?.items || [];
          const dedupedRefs = _dedupeCastItems(allRefs, false);
          const q = (state.createRefSearch || "").trim().toLowerCase();
          const filteredRefs = !q ? dedupedRefs : dedupedRefs.filter((it) =>
            (it.name || "").toLowerCase().includes(q) ||
            (it.webseries || "").toLowerCase().includes(q) ||
            (it.production_title || "").toLowerCase().includes(q) ||
            (it.language || "").toLowerCase().includes(q) ||
            (it.culture || "").toLowerCase().includes(q) ||
            (it.tags || []).some((tg) => tg.toLowerCase().includes(q))
          );
          const selectedRefs = allRefs.filter((it) => state.createSelectedRefIds.includes(it.id));
          const autoCastCount = state.createTab === "webseries" && state.createWebseriesName
            ? dedupedRefs.filter((it) => (it.webseries || "").toLowerCase() === state.createWebseriesName.trim().toLowerCase()).length
            : 0;
          return `
          <section class="glass rounded-2xl overflow-hidden">
            <div class="px-5 py-3.5 border-b border-slate-800/70 flex flex-wrap items-center justify-between gap-2 bg-slate-900/30">
              <div class="flex items-center gap-2.5">
                <span class="w-6 h-6 rounded-lg bg-indigo-500/20 text-indigo-400 text-[11px] font-extrabold flex items-center justify-center border border-indigo-500/30">${castStep}</span>
                <div>
                  <div class="flex items-center gap-2">
                    <h2 class="text-sm font-bold text-white leading-tight">Cast, Voice &amp; Camera</h2>
                    ${autoCastCount > 0 ? `<span class="px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-500 text-[10px] font-bold">Auto-picked ${autoCastCount} cast</span>` : ""}
                  </div>
                  <p class="text-[11px] text-slate-400">Create fresh characters or reuse locked actors from your Reference Library</p>
                </div>
              </div>
              <div class="flex flex-wrap items-center gap-1.5">
                <button onclick="setCreateCharMode('create')" class="chip px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.createCharMode === "create" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">✨ New Cast</button>
                <button onclick="openCastPickerModal()" class="chip px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.createCharMode === "reuse" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">🎭 Select Cast (${state.createSelectedRefIds.length})</button>
                <button onclick="navigate('references')" class="text-[11px] text-indigo-400 hover:underline font-semibold ml-1">Library &rarr;</button>
              </div>
            </div>
            <div class="p-5 space-y-3">
              <div class="grid grid-cols-1 ${(state.createTab === "skit" || (state.createTab === "webseries" && state.selectedFormat === "short")) ? "md:grid-cols-2" : ""} gap-2.5">
                ${state.createTab !== "concert" ? `
                <label class="flex items-start gap-2.5 p-3 rounded-xl bg-slate-900/40 border border-slate-800/80 text-xs text-slate-300 cursor-pointer hover:border-indigo-500/40 transition">
                  <input id="create-tts-dialogue" type="checkbox" ${["cinema", "webseries", "shortfilm", "skit"].includes(state.createTab) ? "checked" : ""} class="accent-indigo-500 w-3.5 h-3.5 mt-0.5 shrink-0" />
                  <span><strong class="text-white block">Studio Character Voice Lock</strong><span class="text-[11px] text-slate-400">Keep the exact same voice per character across all scenes</span></span>
                </label>` : ""}
                ${(state.createTab === "skit" || (state.createTab === "webseries" && state.selectedFormat === "short")) ? `
                <label class="flex items-start gap-2.5 p-3 rounded-xl bg-slate-900/40 border border-slate-800/80 text-xs text-slate-300 cursor-pointer hover:border-indigo-500/40 transition">
                  <input id="create-static-camera" type="checkbox" checked class="accent-indigo-500 w-3.5 h-3.5 mt-0.5 shrink-0" />
                  <span><strong class="text-white block">Static Smartphone Camera</strong><span class="text-[11px] text-slate-400">Locked-off real-life Reel framing with clean 2-angle cuts</span></span>
                </label>` : ""}
              </div>
            ${state.createCharMode === "reuse" ? `
              <div class="space-y-2.5 pt-1">
                ${selectedRefs.length ? `
                  <div class="space-y-2">
                    <div class="flex flex-wrap items-center gap-1.5">
                      <span class="text-[10px] font-bold uppercase tracking-wider text-emerald-400 mr-1">Selected Cast &amp; Bound Voices (${selectedRefs.length}):</span>
                      <button onclick="openCastPickerModal()" class="px-2.5 py-0.5 rounded-full bg-indigo-500/20 hover:bg-indigo-500/30 border border-indigo-500/40 text-[10px] font-bold text-indigo-300">+ Search &amp; Filter Cast</button>
                    </div>
                    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      ${selectedRefs.map((it) => {
                        const hasCustomV = it.voice_provider === "custom_upload" && it.voice_sample_url;
                        const azureLbl = it.azure_voice ? it.azure_voice.replace(/Neural$/i, "").replace(/Multilingual/i, "") : "Azure Auto";
                        return `
                        <div class="flex items-center justify-between gap-2 p-2 rounded-xl bg-emerald-500/10 border border-emerald-500/35">
                          <div class="flex items-center gap-2 min-w-0">
                            <img src="${it.image_url}" class="w-8 h-8 rounded-lg object-contain bg-slate-950 shrink-0" />
                            <div class="min-w-0">
                              <div class="text-xs font-bold text-white truncate">${escapeHtml(it.name)}</div>
                              <div class="text-[10px] ${hasCustomV ? "text-emerald-400 font-semibold" : "text-slate-400"} truncate">
                                ${hasCustomV ? "🎤 Custom Voice Attached" : `🔊 ${escapeHtml(azureLbl)} (Default)`}
                              </div>
                            </div>
                          </div>
                          <div class="flex items-center gap-1 shrink-0">
                            ${hasCustomV ? `<button type="button" onclick="playCharVoicePreview('${it.voice_sample_url}')" title="Preview attached voice" class="px-2 py-1 rounded-lg bg-emerald-600/80 hover:bg-emerald-500 text-white text-[10px] font-bold">▶</button>` : ""}
                            <button type="button" onclick="openCharVoiceModal('${it.id}')" title="Attach custom voice or pick Azure Neural voice" class="px-2 py-1 rounded-lg bg-indigo-600/80 hover:bg-indigo-500 text-white text-[10px] font-bold">${hasCustomV ? "Change Voice" : "🎤 Attach Voice"}</button>
                            <button type="button" onclick="toggleCreateRefChar('${it.id}')" class="p-1 text-slate-400 hover:text-rose-400 font-bold text-xs" title="Remove">✕</button>
                          </div>
                        </div>`;
                      }).join("")}
                    </div>
                  </div>` : ""}
                <div class="flex items-center gap-2">
                  <input value="${state.createRefSearch || ""}" oninput="setCreateRefSearch(this.value)" placeholder="Quick filter by name, webseries, short film, language, culture, tags..." class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500" />
                  <button onclick="openCastPickerModal()" class="px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold shrink-0 shadow-sm">🔍 Cast Picker</button>
                </div>
                ${filteredRefs.length ? `
                  <div class="grid grid-cols-2 sm:grid-cols-4 md:grid-cols-5 gap-2.5 max-h-56 overflow-y-auto pr-1">
                    ${filteredRefs.map((it) => {
                      const picked = state.createSelectedRefIds.includes(it.id);
                      const sub = [it.webseries || it.production_title, it.language, it.video_type].filter(Boolean).slice(0, 2).join(" • ");
                      return `
                        <button onclick="toggleCreateRefChar('${it.id}')" class="rounded-xl overflow-hidden border text-left transition ${picked ? "border-emerald-500 ring-2 ring-emerald-500/50 bg-emerald-500/10" : "border-slate-700/80 bg-slate-900/60 hover:border-indigo-400"}">
                          <div class="relative h-24 bg-slate-950 flex items-center justify-center p-1">
                            <img src="${it.image_url}" class="w-full h-full object-contain" />
                            ${it._versions > 1 ? `<span class="absolute top-1 left-1 px-1.5 py-0.5 rounded bg-slate-900/85 text-slate-200 text-[9px] font-bold">${it._versions}v</span>` : ""}
                            ${picked ? `<span class="absolute top-1 right-1 w-5 h-5 rounded-full bg-emerald-500 text-white text-[10px] font-bold flex items-center justify-center shadow">✓</span>` : ""}
                          </div>
                          <div class="p-1.5">
                            <div class="text-[11px] font-bold text-white truncate">${escapeHtml(it.name)}</div>
                            <div class="text-[9px] text-slate-400 truncate" title="${escapeHtml(sub)}">${escapeHtml(sub || (it.tags || []).slice(0, 2).join(", ") || "Character")}</div>
                            <div class="text-[9px] mt-0.5 truncate ${it.voice_provider === "custom_upload" && it.voice_sample_url ? "text-emerald-400 font-semibold" : "text-indigo-400/90"}">
                              ${it.voice_provider === "custom_upload" && it.voice_sample_url ? "🎤 Custom Voice" : (it.azure_voice ? `🔊 ${escapeHtml(it.azure_voice.replace(/Neural$/i, ""))}` : "🔊 Azure Auto")}
                            </div>
                          </div>
                        </button>`;
                    }).join("")}
                  </div>` : `<div class="text-xs text-slate-400 py-3 text-center">No matching characters in Reference Library yet. Upload or generate a cast first!</div>`}
              </div>` : ""}
            </div>
          </section>`;
        })() : ""}

          <!-- Story, Theme & Script Card -->
          <section class="glass rounded-2xl overflow-hidden">
            <div class="px-5 py-3.5 border-b border-slate-800/70 flex items-center justify-between gap-2 bg-slate-900/30">
              <div class="flex items-center gap-2.5">
                <span class="w-6 h-6 rounded-lg bg-indigo-500/20 text-indigo-400 text-[11px] font-extrabold flex items-center justify-center border border-indigo-500/30">${storyStep}</span>
                <div>
                  <h2 class="text-sm font-bold text-white leading-tight">Story, Topic &amp; Script</h2>
                  <p class="text-[11px] text-slate-400">Leave blank for smart non-repeating auto-pick, or write your exact brief / script</p>
                </div>
              </div>
              <i data-lucide="file-text" class="w-4 h-4 text-indigo-400 shrink-0"></i>
            </div>
            <div class="p-5 space-y-3">
              <div>
                <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">Theme / Focus <span class="text-slate-500 font-normal normal-case">(Optional)</span></label>
                <textarea id="prod-theme" rows="3" oninput="onCreateThemeInput(this.value)" placeholder="Leave blank for smart auto-pick, or describe your exact episode, hook, or topic..." class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-indigo-500">${String(state.createTheme || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")}</textarea>
              </div>

              <!-- Reference Material: PDF / Draft Upload + Article / YouTube URL -->
              <div class="p-3.5 rounded-xl bg-slate-900/40 border border-slate-800/80 space-y-2.5">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <span class="text-[11px] font-bold uppercase tracking-wider text-indigo-400">📎 Reference Material (PDF, Script/Draft, Article URL or YouTube Link)</span>
                  <span class="text-[10px] text-slate-400">Grounds Podcasts, Training, Docs, Reels &amp; Lessons in real source material</span>
                </div>
                <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <div class="flex items-center gap-1.5 p-2 rounded-xl bg-slate-950/60 border border-slate-800/80">
                    <input id="ref-mat-file-input" type="file" accept=".pdf,.docx,.txt,.md,.srt" onchange="uploadCreateRefMaterialFile()" class="flex-1 text-[11px] text-slate-300 min-w-0" />
                  </div>
                  <div class="flex items-center gap-1.5">
                    <input id="ref-mat-url-input" type="url" placeholder="Paste Article URL or YouTube link..." onkeydown="if(event.key==='Enter'){event.preventDefault();fetchCreateRefMaterialUrl();}" class="flex-1 min-w-0 bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500" />
                    <button type="button" onclick="fetchCreateRefMaterialUrl()" class="px-3 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold shrink-0">Fetch URL</button>
                  </div>
                </div>
                ${(state.createRefMaterials || []).length ? `
                  <div class="space-y-1.5 pt-1">
                    ${state.createRefMaterials.map((rm) => {
                      const ico = rm.source_type === "youtube" ? "▶️" : rm.source_type === "pdf" ? "📄" : rm.source_type === "article" ? "🌐" : "📝";
                      return `
                      <div class="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-xs">
                        <div class="flex items-center gap-2 min-w-0">
                          <span>${ico}</span>
                          <span class="font-semibold text-white truncate">${escapeHtml(rm.label)}</span>
                          <span class="text-[10px] text-slate-400 shrink-0">${(rm.char_count || 0).toLocaleString()} chars</span>
                        </div>
                        <div class="flex items-center gap-1.5 shrink-0">
                          <button type="button" onclick="loadRefMaterialIntoScript('${rm.id}')" title="Copy extracted text into Custom Script box" class="px-2 py-0.5 rounded bg-indigo-500/20 hover:bg-indigo-500/30 text-indigo-300 text-[10px] font-bold">Use as Script</button>
                          <button type="button" onclick="removeCreateRefMaterial('${rm.id}')" class="text-slate-400 hover:text-rose-400 font-bold text-xs px-1" title="Remove">✕</button>
                        </div>
                      </div>`;
                    }).join("")}
                  </div>` : ""}
              </div>
              <div>
                <button type="button" onclick="toggleCustomScriptBox()" class="text-xs font-semibold text-indigo-400 hover:text-indigo-300 flex items-center gap-1.5">
                  <span>${state.showCustomScript || (state.createCustomScript || "").trim() ? "▾" : "▸"}</span>
                  <span>Have your own complete script or song lyrics? Paste here (Optional)</span>
                  ${(state.createCustomScript || "").trim() ? `<span class="px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-400 text-[10px] font-bold">Loaded</span>` : ""}
                </button>
                ${state.showCustomScript || (state.createCustomScript || "").trim() ? `
                <div class="mt-2.5 p-3.5 rounded-xl bg-slate-900/50 border border-slate-700/70 space-y-2.5">
                  <textarea id="prod-custom-script" rows="5" oninput="onCreateCustomScriptInput(this.value)" placeholder="${["concert", "music", "dance"].includes(state.createTab) ? "Paste your exact song lyrics here (Verse 1, Chorus, Verse 2...). By default, Suno & LTX-2.5 will honor your lyrics verbatim." : ["documentary", "tour"].includes(state.createTab) ? "Paste your complete narration script here. By default, Lumina will honor every line verbatim and build visuals around it." : "Paste your complete dialogue script here (e.g. Tarun: '...' / Divya: '...'). By default, Lumina will honor your exact lines verbatim."}" class="w-full bg-slate-950 border border-slate-700/80 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500">${String(state.createCustomScript || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")}</textarea>
                  <label class="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                    <input id="create-polish-script" type="checkbox" ${state.createPolishScript ? "checked" : ""} onchange="toggleCreatePolishScript(this.checked)" class="accent-indigo-500 w-3.5 h-3.5" />
                    <span><strong>✨ Polish &amp; Make Production-Ready</strong> — tighten comedic/broadcast pacing while keeping your story &amp; punchlines</span>
                  </label>
                </div>` : ""}
              </div>
            </div>
          </section>
        </div>

        <!-- RIGHT STICKY RAIL: Output Settings + Live Summary & Launch CTA -->
        <div class="xl:col-span-4 min-w-0 xl:sticky xl:top-4 space-y-4">
          <section class="glass rounded-2xl overflow-hidden">
            <div class="px-5 py-3.5 border-b border-slate-800/70 flex items-center justify-between gap-2 bg-slate-900/30">
              <div class="flex items-center gap-2.5">
                <span class="w-6 h-6 rounded-lg bg-indigo-500/20 text-indigo-400 text-[11px] font-extrabold flex items-center justify-center border border-indigo-500/30">${outputStep}</span>
                <div>
                  <h2 class="text-sm font-bold text-white leading-tight">Output &amp; Delivery</h2>
                  <p class="text-[11px] text-slate-400">Language, format, duration &amp; visual look</p>
                </div>
              </div>
              <i data-lucide="sliders-horizontal" class="w-4 h-4 text-indigo-400 shrink-0"></i>
            </div>
            <div class="p-5 space-y-5">
              <!-- Language -->
              <div>
                <label class="text-[11px] font-bold uppercase tracking-wider text-slate-400 block mb-2">
                  Language ${(state.createTab === "documentary" || state.createTab === "tour") ? `<span class="text-indigo-400 font-semibold normal-case">(Multi-select enabled)</span>` : ""}
                </label>
                <div class="flex flex-wrap gap-1.5">
                  ${(() => {
                    const baseMerged = Array.from(new Set([..._getVisibleLanguages(langs), ...(state.promotedLanguages || []), ...(state.selectedLangs || [])]));
                    return baseMerged.map((lg) => `
                      <button onclick="toggleLangChip('${lg}')" class="chip px-2.5 py-1 rounded-lg text-xs font-medium border border-slate-700/80 ${state.selectedLangs.includes(lg) ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${lg}</button>`).join("");
                  })()}
                </div>
                <div class="flex items-center gap-1.5 mt-2">
                  <input id="custom-lang-input" type="text" placeholder="Add custom language (e.g. Marathi, Italian...)" onkeydown="if(event.key==='Enter'){event.preventDefault();addCustomLanguage();}" class="flex-1 bg-slate-900/80 border border-slate-700/80 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500" />
                  <button type="button" onclick="addCustomLanguage()" class="px-2.5 py-1.5 rounded-lg bg-indigo-600/90 hover:bg-indigo-500 text-white text-xs font-bold shrink-0">+ Add</button>
                </div>
              </div>

              <!-- Format & Duration -->
              <div class="pt-4 border-t border-slate-800/70 space-y-3.5">
                <div>
                  <div class="flex items-center justify-between mb-1.5">
                    <label class="text-[11px] font-bold uppercase tracking-wider text-slate-400">Aspect Format</label>
                    <span class="text-[10px] font-semibold text-slate-400">${state.createTab === "skit" ? "Locked to 9:16 Vertical" : state.createTab === "cinema" ? "Locked to 16:9 Theatrical" : state.createTab === "webseries" ? (state.selectedFormat === "short" ? "9:16 Web Series Reel" : "16:9 Episode Master") : "16:9 Widescreen Master"}</span>
                  </div>
                  ${state.createTab === "skit"
                    ? `<button onclick="setFormatChip('short')" class="chip w-full py-2 rounded-xl text-xs font-bold border border-transparent chip-active">📱 9:16 Vertical Shorts / Reels</button>`
                    : ["webseries", "spiritual", "relaxation", "art_culture"].includes(state.createTab)
                      ? `<div class="grid grid-cols-2 gap-1.5">
                          <button type="button" onclick="setFormatChip('long')" class="chip py-2 rounded-xl text-xs font-bold border ${state.selectedFormat === "long" ? "border-transparent chip-active" : "border-slate-700/80 bg-slate-900/70 text-slate-300"}">${state.createTab === "webseries" ? "🖥️ 16:9 Episode" : "🖥️ 16:9 Widescreen"}</button>
                          <button type="button" onclick="setFormatChip('short')" class="chip py-2 rounded-xl text-xs font-bold border ${state.selectedFormat === "short" ? "border-transparent chip-active" : "border-slate-700/80 bg-slate-900/70 text-slate-300"}">${state.createTab === "spiritual" ? "📱 9:16 Spiritual Short" : state.createTab === "relaxation" ? "📱 9:16 Calm Reel" : state.createTab === "art_culture" ? "📱 9:16 Art Reel" : "📱 9:16 Series Reel"}</button>
                        </div>`
                      : `<button onclick="setFormatChip('long')" class="chip w-full py-2 rounded-xl text-xs font-bold border border-transparent chip-active">🖥️ 16:9 YouTube Widescreen</button>`}
                  ${state.createTab !== "skit" && state.selectedFormat !== "short" ? `
                    <label class="mt-2 flex items-center gap-2 text-[11px] text-indigo-400 font-semibold cursor-pointer">
                      <input id="create-auto-short" type="checkbox" checked class="accent-indigo-500 w-3.5 h-3.5 shrink-0" />
                      <span>Also auto-cut a 20s 9:16 Highlight Short ($0 extra GPU)</span>
                    </label>` : ""}
                </div>

                <div>
                  <div class="flex items-center justify-between mb-1.5">
                    <label class="text-[11px] font-bold uppercase tracking-wider text-slate-400">Target Duration</label>
                    <span class="text-[11px] font-bold text-indigo-400">${durLabel}</span>
                  </div>
                  ${state.selectedFormat === "short" ? `
                    <div class="grid grid-cols-5 gap-1.5">
                      ${[15, 24, 30, 45, 60].map((d) => `
                        <button onclick="setDurChip(${d})" class="chip py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.selectedDuration === d ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${d}s</button>`).join("")}
                    </div>
                  ` : `
                    <div class="flex flex-wrap gap-1.5">
                      ${["documentary", "tour"].includes(state.createTab) ? `
                        <button onclick="setAutoDeepDur()" title="LLM researches & covers all areas deeply with live Google Search fact-checking (capped at 25 min)" class="chip px-2.5 py-1 rounded-lg text-[11px] font-bold border border-indigo-500/60 ${state.selectedDurAuto ? "chip-active" : "bg-indigo-500/10 text-indigo-400 hover:text-white"}">✨ Auto (Up to 25m)</button>
                      ` : ""}
                      ${LONG_DURATION_PRESETS.map(([sec, lbl]) => `
                        <button onclick="setDurChip(${sec})" class="chip px-2.5 py-1 rounded-lg text-[11px] font-semibold border border-slate-700/80 ${!state.selectedDurCustom && !state.selectedDurAuto && state.selectedDuration === sec ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${lbl}</button>`).join("")}
                      <button onclick="setCustomDurMode()" class="chip px-2.5 py-1 rounded-lg text-[11px] font-semibold border border-slate-700/80 ${state.selectedDurCustom ? "chip-active" : "bg-slate-900/70 text-slate-300"}">Custom…</button>
                    </div>
                    ${state.selectedDurCustom ? `
                      <div class="flex items-center gap-2 mt-2">
                        <input type="number" min="0.5" step="0.5" value="${state.customDurVal || "12"}" oninput="onCustomDurValInput(this.value)" class="w-20 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-semibold" />
                        <button onclick="setCustomDurUnit('min')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.customDurUnit === "min" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">Minutes</button>
                        <button onclick="setCustomDurUnit('hr')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.customDurUnit === "hr" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">Hours</button>
                      </div>` : ""}
                  `}
                </div>
              </div>

              ${["spiritual", "devotional", "music", "relaxation", "art_culture", "audio_to_video"].includes(state.createTab) ? `
              <!-- Production Output Mode ($0 GPU Static+VFX / Lyrics vs Full Motion) -->
              <div class="pt-4 border-t border-slate-800/70">
                <div class="flex items-center justify-between mb-2">
                  <label class="text-[11px] font-bold uppercase tracking-wider text-amber-400">Output Mode</label>
                  <span class="text-[10px] font-semibold ${(state.outputMode || "full_motion") !== "full_motion" ? "text-emerald-400" : "text-slate-400"}">${(state.outputMode || "full_motion") !== "full_motion" ? "$0 GPU • Fast (~45s)" : "LTX-2.5 GPU Motion"}</span>
                </div>
                <div class="grid grid-cols-1 gap-1.5">
                  ${[
                    ["static_slideshow", "🎞️ Multi-Image Scenic Slideshow", "$0 GPU • 4–8 scenic images + smooth crossfade"],
                    ["static_vfx", "🖼️ Single Image + Ambient VFX", "$0 GPU • 1 hero image + slow zoom & glow"],
                    ["static_vfx_lyrics", "📝 Static Image + VFX + Lyrics", "$0 GPU • Art + VFX + synced native lyrics"],
                    ["audio_lyrics", "🎧 Audio + Lyrics Only (MP3 + Video)", "$0 GPU • Minimalist lyrics + studio MP3"],
                    ["full_motion", "🎬 Full AI Motion Video (GPU)", "Animated multi-scene LTX-2.5 video"],
                  ].map(([id, lbl, sub]) => {
                    const act = (state.outputMode || "full_motion") === id;
                    return `<button type="button" onclick="state.outputMode='${id}'; render();" class="chip px-3 py-2 rounded-xl text-left border transition ${act ? "chip-active border-transparent" : "border-slate-700/80 bg-slate-900/70 text-slate-300"}">
                      <div class="text-xs font-bold">${lbl}</div>
                      <div class="text-[10px] ${act ? "text-white/80" : "text-slate-400"}">${sub}</div>
                    </button>`;
                  }).join("")}
                </div>
              </div>` : ""}


              <!-- Hybrid Motion Engine Router (Vast.ai LTX-2.5 vs Fast Cloud Motion) -->
              ${(!["spiritual", "devotional", "music", "relaxation", "art_culture", "audio_to_video"].includes(state.createTab) || (state.outputMode || (state.createTab === "relaxation" ? "static_slideshow" : "full_motion")) === "full_motion") && !["video_dub", "footage_enhance"].includes(state.createTab) ? `
              <div class="pt-4 border-t border-slate-800/70">
                <div class="flex items-center justify-between mb-1.5">
                  <label class="text-[11px] font-bold uppercase tracking-wider text-sky-400">⚡ Motion Engine</label>
                  <span class="text-[10px] font-semibold ${(state.videoBackend || "vast_ltx25") === "vast_ltx25" ? "text-emerald-400" : "text-amber-400"}">${(state.videoBackend || "vast_ltx25") === "vast_ltx25" ? "Lowest Cost (~$0.65/hr)" : "Fast Cloud (~45s/clip)"}</span>
                </div>
                <select onchange="state.videoBackend=this.value; render();" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-xs font-semibold text-white focus:outline-none focus:border-sky-500">
                  <option value="vast_ltx25" ${(state.videoBackend || "vast_ltx25") === "vast_ltx25" ? "selected" : ""}>🚀 Vast.ai LTX-2.5 (Default • Lowest Cost ~$0.65/hr)</option>
                  <option value="fal_kling" ${state.videoBackend === "fal_kling" ? "selected" : ""}>⚡ Fast Cloud: Kling 2.1 Master (~45s/clip • Higher Credits)</option>
                  <option value="fal_veo3" ${state.videoBackend === "fal_veo3" ? "selected" : ""}>⚡ Fast Cloud: Google Veo 3 Fast (~45s/clip • Higher Credits)</option>
                  <option value="fal_hailuo" ${state.videoBackend === "fal_hailuo" ? "selected" : ""}>⚡ Fast Cloud: Hailuo 02 Standard (~45s/clip • Higher Credits)</option>
                  <option value="fal_seedance" ${state.videoBackend === "fal_seedance" ? "selected" : ""}>⚡ Fast Cloud: Seedance Pro (~45s/clip • Higher Credits)</option>
                </select>
              </div>` : ""}

              <!-- Visual Style (20 Curated Styles — Only Applicable Styles Shown) -->
              <div class="pt-4 border-t border-slate-800/70">
                <label class="text-[11px] font-bold uppercase tracking-wider text-slate-400 block mb-2">Visual Style</label>
                <div class="flex flex-wrap gap-1.5">
                  ${(() => {
                    const allowed = TAB_ALLOWED_STYLES[state.createTab] || ["realistic"];
                    const styleCatalog = [
                      ["realistic", "🎬 Realistic"],
                      ["vintage_35mm", "📽️ Vintage 35mm"],
                      ["anime", "🎌 2D Anime"],
                      ["ghibli_anime", "🍃 Studio Ghibli"],
                      ["3d_pixar", "🧸 3D Pixar"],
                      ["storybook", "📖 Picture Book"],
                      ["comic_book", "💥 Comic Book"],
                      ["mythological_realism", "🔱 Mythological"],
                      ["oil_painting", "🖼️ Oil Painting"],
                      ["watercolor", "🖌️ Watercolor"],
                      ["ink_wash", "🖋️ Ink Wash"],
                      ["renaissance_fresco", "🏛️ Classical Fresco"],
                      ["psytrance_concert", "⚡ Psytrance"],
                      ["cyberpunk_scifi", "🌃 Cyberpunk"],
                      ["neon_synthwave", "🌆 Synthwave"],
                      ["cartoon", "🎨 Cartoon"],
                      ["claymation", "🧱 Claymation"],
                      ["miniature_diorama", "🏰 3D Diorama"],
                      ["papercraft", "✂️ Papercraft"],
                      ["noir", "🎞️ Film Noir"],
                    ].filter(([id]) => allowed.includes(id));
                    return styleCatalog.map(([id, label]) => {
                      const active = state.selectedStyle === id;
                      return `<button onclick="setStyleChip('${id}')" class="chip px-2.5 py-1.5 rounded-lg text-xs font-semibold border transition ${
                        active ? "chip-active border-transparent" : "border-slate-700/80 bg-slate-900/70 text-slate-300"
                      }">${label}</button>`;
                    }).join("");
                  })()}
                </div>
              </div>
            </div>
          </section>

          <!-- Production Summary & Launch CTA -->
          <div class="glass rounded-2xl p-4 space-y-3 border border-indigo-500/25">
            <div class="grid grid-cols-2 gap-2 text-[11px]">
              <div class="p-2 rounded-xl bg-slate-900/50 border border-slate-800/70">
                <div class="text-[10px] text-slate-400 uppercase font-semibold">Studio</div>
                <div class="font-bold text-white truncate">${activeTabInfo[2]}</div>
              </div>
              <div class="p-2 rounded-xl bg-slate-900/50 border border-slate-800/70">
                <div class="text-[10px] text-slate-400 uppercase font-semibold">Quality</div>
                <div class="font-bold text-white truncate">${state.studioMode === "prod" ? "🚀 Prod 1080p" : "🧪 Test 720p"}</div>
              </div>
              <div class="p-2 rounded-xl bg-slate-900/50 border border-slate-800/70">
                <div class="text-[10px] text-slate-400 uppercase font-semibold">Language</div>
                <div class="font-bold text-white truncate">${(state.selectedLangs || ["English"]).join(", ")}</div>
              </div>
              <div class="p-2 rounded-xl bg-slate-900/50 border border-slate-800/70">
                <div class="text-[10px] text-slate-400 uppercase font-semibold">Length</div>
                <div class="font-bold text-white truncate">${state.selectedFormat === "short" ? "9:16" : "16:9"} • ${durLabel}</div>
              </div>
            </div>
            <label class="flex items-start gap-2.5 p-2.5 rounded-xl bg-slate-900/50 border ${state.autoProduction ? "border-indigo-500/50" : "border-slate-800/80"} cursor-pointer hover:border-indigo-500/40 transition">
              <input id="create-auto-production" type="checkbox" ${state.autoProduction ? "checked" : ""} onchange="state.autoProduction=this.checked; render();" class="accent-indigo-500 w-3.5 h-3.5 mt-0.5 shrink-0" />
              <span class="min-w-0">
                <strong class="text-xs text-white block">⚡ Auto-Production (Hands-Free)</strong>
                <span class="text-[10px] text-slate-400 leading-snug block">${state.autoProduction ? "Runs all stages end-to-end automatically unless an error occurs." : "Off (Default): pauses after each stage for review & edits — click Resume to continue."}</span>
              </span>
            </label>
            <button onclick="submitCreateProduction()" class="w-full py-3.5 rounded-xl lumina-grad text-sm font-extrabold text-white shadow-xl shadow-indigo-500/25 hover:opacity-95 transition flex items-center justify-center gap-2">
              <i data-lucide="sparkles" class="w-4 h-4"></i> ${t("create_btn")}
            </button>
          </div>
        </div>
      </div>
    </div>`;
}

// ============================================================================
// SCREEN 3: LIVE WORKFLOW TRACKER (Searchable Sidebar + Horizontal Stage Pipeline)
// ============================================================================
window.setWfSearch = (q) => { state.wfSearch = q.toLowerCase(); render(); };
window.setWfFilterStatus = (v) => { state.wfFilterStatus = v; render(); };
window.setWfFilterType = (v) => { state.wfFilterType = v; render(); };
function _matchesSceneQuery(rawQ, scNum, textBlob) {
  const raw = String(rawQ || "").trim().toLowerCase();
  if (!raw) return true;
  const clean = raw.replace(/^scene\s*/i, "");
  if (/^[\d,\-\s]+$/.test(clean) && scNum !== null && scNum !== undefined && scNum !== "") {
    const n = Number(scNum);
    return clean.split(",").some((part) => {
      const t = part.trim();
      if (!t) return false;
      const r = t.match(/^(\d+)\s*-\s*(\d+)$/);
      return r ? (n >= Number(r[1]) && n <= Number(r[2])) : Number(t) === n;
    });
  }
  return String(textBlob || "").toLowerCase().includes(raw);
}

window.setWfSceneFilter = (v, clearBtn = false) => {
  state.wfSceneFilter = v;
  const inp = document.getElementById("wf-scene-search-input");
  if (clearBtn && inp) {
    inp.value = "";
    inp.focus();
  }
  const clr = document.getElementById("wf-scene-search-clear");
  if (clr) clr.classList.toggle("hidden", !v);
  // Filter scene pills and scene cards in-place (ZERO innerHTML rebuild, ZERO focus loss!)
  document.querySelectorAll("[data-wf-scene-pill]").forEach((el) => {
    const ok = _matchesSceneQuery(v, el.getAttribute("data-sc-num"), el.getAttribute("data-sc-text"));
    el.style.display = ok ? "" : "none";
  });
  document.querySelectorAll("[data-wf-scene-card]").forEach((el) => {
    const ok = _matchesSceneQuery(v, el.getAttribute("data-sc-num"), el.getAttribute("data-sc-text"));
    el.style.display = ok ? "" : "none";
  });
};
window.scrollToWfScene = (scNum) => {
  const el = document.getElementById(`wf-scene-card-${scNum}`);
  if (!el) {
    // If hidden by an active search filter, clear filter and scroll after re-render
    if (state.wfSceneFilter) {
      state.wfSceneFilter = "";
      render();
      setTimeout(() => window.scrollToWfScene(scNum), 40);
    }
    return;
  }
  el.scrollIntoView({ behavior: "smooth", block: "start" });
  el.classList.add("ring-2", "ring-indigo-500", "shadow-lg");
  setTimeout(() => el.classList.remove("ring-2", "ring-indigo-500", "shadow-lg"), 1800);
};
window.toggleWfProdList = () => {
  state.wfProdListCollapsed = !state.wfProdListCollapsed;
  localStorage.setItem("lumina_wf_prod_collapsed", state.wfProdListCollapsed ? "1" : "0");
  render();
};
window.setWfViewMode = (mode) => {
  state.wfViewMode = mode;
  localStorage.setItem("lumina_wf_view_mode", mode);
  render();
};
window.setWfStatusTab = (tab) => {
  state.wfStatusTab = tab;
  render();
};
window.toggleWfPillsExpanded = () => {
  state.wfPillsExpanded = !state.wfPillsExpanded;
  render();
};
window.setWfTableSort = (key) => {
  if (state.wfTableSortKey === key) {
    state.wfTableSortDir = state.wfTableSortDir === "asc" ? "desc" : "asc";
  } else {
    state.wfTableSortKey = key;
    state.wfTableSortDir = (key === "time" || key === "files") ? "desc" : "asc";
  }
  render();
};
window.jumpToActiveWfScene = () => {
  const activeEl = document.querySelector('[data-wf-scene-card="1"][data-sc-status="in_progress"]');
  if (activeEl) {
    activeEl.scrollIntoView({ behavior: "smooth", block: "start" });
    activeEl.classList.add("ring-2", "ring-indigo-500", "shadow-lg");
    setTimeout(() => activeEl.classList.remove("ring-2", "ring-indigo-500", "shadow-lg"), 1800);
  } else {
    showToast("No scene is currently rendering.", "info");
  }
};
window.selectWfStage = (idx) => { state.wfSelectedStageIdx = idx; state.wfAutoPickStage = false; state.wfStatusTab = "all"; render(); };
window.setWfDetailTab = (tab) => { state.wfDetailTab = tab; render(); };
window.pickWfProd = (id) => {
  if (String(id || "").startsWith("__job__")) {
    state.activeProductionId = null;
    state.activeJobId = String(id).replace("__job__", "");
    state.wfSelectedStageIdx = 0;
    state.wfAutoPickStage = false;
    pollWorkflow(true);
    return;
  }
  state.activeProductionId = id;
  state.activeJobId = null;
  state.wfAutoPickStage = true;
  pollWorkflow(true);
};
window.resumeProduction = async (prodId) => {
  const r = await fetch(`/api/productions/${prodId}/resume`, { method: "POST" });
  const d = await r.json();
  if (d.ok) {
    state.activeJobId = d.job_id;
    state.activeProductionId = prodId;
    if (!state.workflowTimer) state.workflowTimer = setInterval(() => pollWorkflow(false), 2500);
    pollWorkflow(true);
  }
};
window.retryFailedJob = async (jobId) => {
  const r = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/retry`, { method: "POST" });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) {
    showToast(d.detail || "Could not retry job.", "error");
    return;
  }
  showToast("Retrying production — Pre-Production starts immediately while GPU provisions in parallel!", "success");
  state.activeJobId = d.job_id;
  state.activeProductionId = null;
  if (!state.workflowTimer) state.workflowTimer = setInterval(() => pollWorkflow(false), 2500);
  pollWorkflow(true);
};
window.dismissFailedJob = async (jobId) => {
  await fetch(`/api/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
  state.activeJobId = null;
  pollWorkflow(true);
};
window.restartProduction = async (prodId) => {
  const ok = await showConfirmModal({
    title: "Restart Video Renders?",
    message: "Clear rendered MP4s and re-run this production cleanly from its storyboard & keyframes?",
    confirmText: "Restart Renders",
    danger: false,
  });
  if (!ok) return;
  const r = await fetch(`/api/productions/${prodId}/restart`, { method: "POST" });
  const d = await r.json();
  if (d.ok) {
    state.activeJobId = d.job_id;
    state.activeProductionId = prodId;
    if (!state.workflowTimer) state.workflowTimer = setInterval(() => pollWorkflow(false), 2500);
    pollWorkflow(true);
  }
};
window.upscaleArtifact4k = async (prodId, artifactName) => {
  showToast(`Upscaling ${artifactName} to 4K ($0 GPU, ~20s)...`, "info");
  try {
    const r = await fetch(`/api/productions/${encodeURIComponent(prodId)}/upscale-4k`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ artifact: artifactName }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !d.ok) {
      showToast(d.detail || "4K upscale failed.", "error");
      return;
    }
    showToast(`4K ready: ${d.file} (${d.resolution}) in ${d.elapsed_sec}s!`, "success");
    pollWorkflow(true);
  } catch (e) {
    showToast(`4K upscale error: ${e.message}`, "error");
  }
};

window.reassembleFinal = async (prodId) => {
  const r = await fetch(`/api/productions/${prodId}/reassemble`, { method: "POST" });
  const d = await r.json();
  if (d.ok) {
    state.activeJobId = d.job_id;
    state.activeProductionId = prodId;
    if (!state.workflowTimer) state.workflowTimer = setInterval(() => pollWorkflow(false), 2500);
    pollWorkflow(true);
  }
};
window.regenerateArtifact = async (prodId, filename, model = "") => {
  const modelNote = model ? ` using ${model.toUpperCase()}` : "";
  const ok = await showConfirmModal({
    title: "Delete & Recreate Artifact?",
    message: `Delete "${filename}" and recreate it${modelNote}?`,
    confirmText: "Delete & Recreate",
    danger: false,
  });
  if (!ok) return;
  const r = await fetch(`/api/productions/${prodId}/regenerate-artifact`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename, model }),
  });
  const d = await r.json();
  if (d.ok) {
    state.activeJobId = d.job_id;
    state.activeProductionId = prodId;
    if (!state.workflowTimer) state.workflowTimer = setInterval(() => pollWorkflow(false), 2500);
    pollWorkflow(true);
  }
};
window.deleteSingleArtifact = async (prodId, filename) => {
  const ok = await showConfirmModal({
    title: "Delete Artifact?",
    message: `Permanently delete "${filename}"? You can recreate it anytime with Resume or a model pill.`,
    confirmText: "Delete",
    danger: true,
  });
  if (!ok) return;
  await fetch(`/api/productions/${prodId}/regenerate-artifact`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename, delete_only: true }),
  });
  showToast(`Deleted "${filename}"`, "success");
  pollWorkflow(true);
};
window.clearStageArtifacts = async (prodId, stageId, label) => {
  const ok = await showConfirmModal({
    title: `Clear All ${label}?`,
    message: `This will delete all generated ${label.toLowerCase()} in this stage so you can switch models/settings (via the ⚙ icon) and click Resume to regenerate them cleanly.\n\nEarlier completed stages (Pre-Production, BGM, Voices) are preserved.`,
    confirmText: `Clear All ${label}`,
    danger: true,
  });
  if (!ok) return;
  const r = await fetch(`/api/productions/${encodeURIComponent(prodId)}/clear-stage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ stage: stageId }),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) {
    showToast(d.detail || `Failed to clear ${label.toLowerCase()}.`, "error");
    return;
  }
  showToast(`Cleared ${d.deleted_count || 0} ${label.toLowerCase()} — switch model via ⚙ Settings and click Resume!`, "success");
  pollWorkflow(true);
};
window.stopActiveJob = async (jobId, prodId = "") => {
  showToast("Stopping production & cancelling GPU work...", "info");
  const qs = prodId ? `?prod_id=${encodeURIComponent(prodId)}` : "";
  await fetch(`/api/workflow/job/${encodeURIComponent(jobId || "active")}/stop${qs}`, { method: "POST" });
  showToast("Production stopped.", "success");
  pollWorkflow(true);
};

window.deleteProduction = async (prodId, title = "") => {
  const label = title || prodId;
  const retDays = state.trashData?.retention_days || 7;
  const ok = await showConfirmModal({
    title: "Move to Deleted Items?",
    message: `Move "${label}" and all of its artifacts to Deleted Items?\n\nIt will be kept safely in Trash for ${retDays} days (configurable in config.toml) before automatic permanent deletion.`,
    confirmText: "Move to Trash",
    danger: true,
  });
  if (!ok) return;
  const r = await fetch(`/api/productions/${prodId}`, { method: "DELETE" });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    showToast(d.detail || "Failed to delete production.", "error");
    return;
  }
  showToast(`Moved "${label}" to Deleted Items (kept for ${d.retention_days || retDays} days)`, "success");
  if (state.activeProductionId === prodId || state.workflowData?.production_id === prodId) {
    state.activeProductionId = null;
    state.activeJobId = null;
    state.workflowData = null;
  }
  if (state.timelineProdId === prodId) {
    state.timelineProdId = null;
    state.timelineData = null;
  }
  await loadDashboard();
  if (state.view === "workflow") pollWorkflow(true);
};

window.refreshWorkflowPanel = async () => {
  await pollWorkflow(true);
  showToast("Workflow refreshed", "success");
};

window.refreshCurrentView = async () => {
  const btn = document.getElementById("top-refresh-btn");
  const icon = btn?.querySelector("svg");
  if (icon) icon.classList.add("animate-spin");
  try {
    if (state.view === "workflow") await Promise.all([pollWorkflow(true), loadDashboard()]);
    else if (state.view === "dashboard") await loadDashboard();
    else if (state.view === "benchmarks") await loadBenchmarks();
    else if (state.view === "trash") await loadTrash();
    else if (state.view === "timeline" && state.timelineProdId) await loadTimeline(state.timelineProdId);
    else if (state.view === "references") await loadReferenceLibrary();
    else if (state.view === "images") await loadImageStudio();
    else if (state.view === "music") await loadMusicStudio();
    else if (state.view === "dubbing") await loadDubbingStudio();
    else await loadDashboard();
    checkGpu();
    showToast("View refreshed", "success");
  } finally {
    if (icon) icon.classList.remove("animate-spin");
  }
};

window.toggleWfArtifactsExpand = () => {
  state.wfArtifactsExpanded = !state.wfArtifactsExpanded;
  render();
};

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && state.wfArtifactsExpanded) {
    state.wfArtifactsExpanded = false;
    render();
  }
});

window.toggleWfCastPanel = () => {
  state.wfCastOpen = !state.wfCastOpen;
  render();
};

window.generateCastVariations = async (prodId, charIdx, charName, charDesc) => {
  if (state.castingCharIdx !== null) return;
  const model = document.getElementById(`cast-model-${charIdx}`)?.value || "zimage";
  const tweak = (document.getElementById(`cast-tweak-${charIdx}`)?.value || "").trim();
  state.castingCharIdx = charIdx;
  render();
  try {
    const r = await fetch(`/api/productions/${prodId}/cast/generate-variations`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ char_index: charIdx, char_name: charName, description: charDesc, model, tweak, count: 3 }),
    });
    const d = await r.json();
    if (!r.ok) {
      alert(d.detail || "Failed to generate 3 cast variations.");
      return;
    }
    await pollWorkflow(true);
  } finally {
    state.castingCharIdx = null;
    render();
  }
};

window.selectCastVariation = async (prodId, charIdx, charName, varFilename) => {
  const r = await fetch(`/api/productions/${prodId}/cast/select-variation`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ char_index: charIdx, char_name: charName, variation_filename: varFilename }),
  });
  const d = await r.json();
  if (!r.ok) {
    alert(d.detail || "Could not select character variation.");
    return;
  }
  await pollWorkflow(true);
  loadReferenceLibrary();
  loadUserPresets();
  loadUserPreferences();
};

function renderWorkflow() {
  const allProds = state.dashboard?.productions || [];
  const filteredProds = allProds.filter((p) => {
    const matchQ = !state.wfSearch || p.title.toLowerCase().includes(state.wfSearch) || p.id.toLowerCase().includes(state.wfSearch) || p.languages.join(" ").toLowerCase().includes(state.wfSearch);
    const matchS = state.wfFilterStatus === "all" || p.status === state.wfFilterStatus;
    const matchT = state.wfFilterType === "all" || p.video_type === state.wfFilterType;
    return matchQ && matchS && matchT;
  });

  const wf = state.workflowData;
  const stages = wf?.stages || [];
  const selStage = stages[state.wfSelectedStageIdx] || stages[0];
  const doneStages = stages.filter((s) => s.status === "completed").length;
  const activeStages = stages.filter((s) => s.status !== "skipped").length;
  const stageIcons = { pre_production: "file-text", audio_music: "music", tts_narration: "mic", visual_assets: "image", video_render: "video", assembly: "layers", publish_channel: "send" };

  const stageCardClass = (st, selected) => {
    const ring = selected ? "ring-2 ring-indigo-500 shadow-md" : "";
    if (st === "completed") return `bg-emerald-500/10 border-emerald-500/40 text-emerald-600 dark:text-emerald-300 ${ring}`;
    if (st === "in_progress") return `bg-indigo-500/15 border-indigo-400 text-indigo-500 animate-pulse ${ring}`;
    if (st === "partial") return `bg-amber-500/10 border-amber-500/40 text-amber-500 ${ring}`;
    if (st === "skipped") return `bg-slate-900/40 border-dashed border-slate-700/60 text-slate-400 opacity-65 ${ring}`;
    return `bg-slate-900/60 border-slate-700/70 text-slate-400 ${ring}`;
  };

  return `
    <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <!-- Left Searchable Productions List (Collapsible for 100% full-width 3-hour canvas!) -->
      ${state.wfProdListCollapsed ? "" : `
      <div class="lg:col-span-2 glass rounded-2xl p-3 flex flex-col gap-2.5 max-h-[88vh]">
        <div class="flex items-center justify-between gap-1">
          <div class="text-sm font-bold text-white">Productions</div>
          <div class="flex items-center gap-1.5">
            <span class="text-[11px] text-slate-400">${filteredProds.length}</span>
            <button onclick="toggleWfProdList()" title="Collapse Productions panel for full-width view" class="p-1 rounded-lg bg-slate-800/80 hover:bg-slate-700 text-slate-300 hover:text-white transition">
              <i data-lucide="panel-left-close" class="w-3.5 h-3.5"></i>
            </button>
          </div>
        </div>
        <input value="${state.wfSearch}" oninput="setWfSearch(this.value)" placeholder="Type to search title, lang..." class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500" />
        <div class="grid grid-cols-2 gap-1.5">
          <select onchange="setWfFilterStatus(this.value)" class="bg-slate-900 border border-slate-700 rounded-lg px-2 py-1.5 text-[11px]">
            <option value="all" ${state.wfFilterStatus === "all" ? "selected" : ""}>All Status</option>
            <option value="in_progress" ${state.wfFilterStatus === "in_progress" ? "selected" : ""}>In Progress</option>
            <option value="completed" ${state.wfFilterStatus === "completed" ? "selected" : ""}>Completed</option>
            <option value="partial" ${state.wfFilterStatus === "partial" ? "selected" : ""}>Partial</option>
            <option value="failed" ${state.wfFilterStatus === "failed" ? "selected" : ""}>Failed</option>
          </select>
          <select onchange="setWfFilterType(this.value)" class="bg-slate-900 border border-slate-700 rounded-lg px-2 py-1.5 text-[11px]">
            <option value="all" ${state.wfFilterType === "all" ? "selected" : ""}>All Types</option>
            <option value="documentary" ${state.wfFilterType === "documentary" ? "selected" : ""}>Documentary</option>
            <option value="shortfilm" ${state.wfFilterType === "shortfilm" ? "selected" : ""}>Short Film</option>
            <option value="skit" ${state.wfFilterType === "skit" ? "selected" : ""}>Reel</option>
            <option value="concert" ${state.wfFilterType === "concert" ? "selected" : ""}>Concert</option>
            <option value="dance" ${state.wfFilterType === "dance" ? "selected" : ""}>Dance</option>
          </select>
        </div>
        <div class="flex-1 overflow-y-auto space-y-2 pr-1">
          ${wf && (wf.status === "running" || wf.status === "provisioning_gpu" || wf.status === "failed") && (!wf.production_id || !filteredProds.some((p) => p.id === wf.production_id || (p.job_id && p.job_id === wf.job_id))) ? `
            <div class="w-full p-2.5 rounded-xl border ${wf.status === "failed" ? "bg-rose-500/10 border-rose-500/70" : wf.status === "provisioning_gpu" ? "bg-amber-500/10 border-amber-500/60" : "bg-indigo-500/10 border-indigo-500/60"}">
              <div class="flex items-start justify-between gap-1.5">
                <div class="text-xs font-bold ${wf.status === "failed" ? "text-rose-500" : "text-white"} line-clamp-2">${escapeHtml(wf.title)}</div>
                <span class="px-1.5 py-0.5 rounded text-[9px] font-bold uppercase shrink-0 ${wf.status === "failed" ? "bg-rose-500 text-white" : wf.status === "provisioning_gpu" ? "bg-amber-500 text-slate-950 animate-pulse" : "bg-indigo-500 text-white animate-pulse"}">${wf.status === "failed" ? "FAILED" : wf.status === "provisioning_gpu" ? "⚡ PROVISIONING GPU" : "RUNNING"}</span>
              </div>
              <div class="text-[10px] ${wf.status === "failed" ? "text-rose-400" : wf.status === "provisioning_gpu" ? "text-amber-300" : "text-slate-400"} mt-1 line-clamp-2">${wf.status === "failed" ? escapeHtml(wf.error_message || "Pre-Production failed — open to view details") : wf.status === "provisioning_gpu" ? "Auto-provisioning cloud GPU & syncing models — job will start automatically..." : `Initializing storyboard & assets • ${wf.progress_pct || 0}%`}</div>
              <div class="flex flex-wrap items-center gap-1.5 mt-1 text-[10px] font-semibold">
                ${wf.user_inputs?.total_duration ? `<span class="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-400">🎬 ${fmtRuntime(wf.user_inputs.total_duration)}</span>` : ""}
                <span class="px-1.5 py-0.5 rounded bg-slate-800/90 text-slate-300">⏱ <span id="wf-side-elapsed-active">${fmtSec(wf.elapsed_sec || 0)}</span>${wf.expected_total_sec ? ` / ~${fmtSec(wf.expected_total_sec)}` : ""}</span>
              </div>
              <div class="h-1 rounded-full bg-slate-800 mt-1.5 overflow-hidden"><div class="h-full ${wf.status === "failed" ? "bg-rose-500" : "bg-indigo-500"}" style="width:${wf.status === "failed" ? 100 : Math.max(5, wf.progress_pct || 0)}%"></div></div>
            </div>` : ""}
          ${filteredProds.length ? filteredProds.map((p) => {
            const pct = p.status === "completed" ? 100 : Math.round((p.rendered_scenes / Math.max(1, p.scene_count)) * 80);
            const active = (wf?.production_id && wf.production_id === p.id) || (wf?.job_id && p.job_id && wf.job_id === p.job_id);
            const liveRunning = active && (wf?.status === "running" || wf?.status === "provisioning_gpu");
            const isFailed = !liveRunning && (p.status === "failed" || (active && wf?.status === "failed"));
            const runLbl = fmtRuntime(p.runtime_sec);
            const procSec = liveRunning ? (wf.elapsed_sec || p.process_sec || 0) : (p.process_sec || 0);
            const expProcSec = liveRunning ? (wf.expected_total_sec || p.expected_process_sec || 0) : (p.status === "in_progress" ? (p.expected_process_sec || 0) : 0);
            const cardCls = isFailed
              ? (active ? "bg-rose-500/15 border-rose-500 ring-1 ring-rose-500/40" : "bg-rose-500/10 border-rose-500/60 hover:border-rose-400")
              : (active ? "bg-emerald-500/10 border-emerald-500/60" : "bg-slate-900/60 border-slate-800 hover:border-indigo-400/60");
            return `
              <div class="w-full p-2.5 rounded-xl border transition flex items-start gap-2 ${cardCls}">
                <button onclick="pickWfProd('${p.id}')" class="flex-1 text-left min-w-0">
                  <div class="flex items-start justify-between gap-1.5">
                    <div class="text-xs font-bold ${isFailed ? "text-rose-500" : "text-white"} line-clamp-2">${escapeHtml(p.title)}</div>
                    <span class="px-1.5 py-0.5 rounded text-[9px] font-bold uppercase shrink-0 ${isFailed ? "bg-rose-500 text-white" : p.status === "completed" ? "bg-emerald-500/20 text-emerald-500" : "bg-indigo-500/20 text-indigo-400"}">${isFailed ? "FAILED" : p.status.replace("_", " ")}</span>
                  </div>
                  <div class="text-[10px] text-slate-400 mt-1">${p.languages.join(", ")} • ${p.rendered_scenes}/${p.scene_count} scenes • ${pct}%</div>
                  ${(runLbl || procSec > 0) ? `
                    <div class="flex flex-wrap items-center gap-1.5 mt-1 text-[10px] font-semibold">
                      ${runLbl ? `<span title="Total video runtime" class="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-400">🎬 ${runLbl}</span>` : ""}
                      ${procSec > 0 ? `<span title="Elapsed / Expected end-to-end production time" class="px-1.5 py-0.5 rounded bg-slate-800/90 text-slate-300">⏱ ${liveRunning ? `<span id="wf-side-elapsed-active">${fmtSec(procSec)}</span>` : fmtSec(procSec)}${expProcSec > 0 ? ` / ~${fmtSec(expProcSec)}` : ""}</span>` : ""}
                    </div>` : ""}
                  <div class="h-1 rounded-full bg-slate-800 mt-1.5 overflow-hidden"><div class="h-full bg-emerald-500" style="width:${pct}%"></div></div>
                </button>
                <button onclick="deleteProduction('${p.id}', '${String(p.title || p.id).replace(/'/g, "\\'")}')" title="Delete production" class="p-1 rounded-lg text-slate-500 hover:text-rose-500 hover:bg-rose-500/10 shrink-0 transition">
                  <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
                </button>
              </div>`;
          }).join("") : `<div class="text-xs text-slate-400 text-center py-6">No matching productions.</div>`}
        </div>
      </div>`}

      <!-- Right Horizontal Pipeline & Stage Inspector (Expands to 100% width when Productions panel collapsed) -->
      <div class="${state.wfProdListCollapsed ? "lg:col-span-12" : "lg:col-span-10"} space-y-3">
        ${!wf ? `<div class="glass rounded-2xl p-12 text-center text-slate-400">Select a production on the left or create a new one to inspect its live workflow.</div>` : `
          <!-- Header + Controls + Horizontal Pipeline Stepper -->
          <div class="glass rounded-2xl p-3.5 space-y-2.5">
            <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
              <div class="flex items-center gap-2.5 flex-wrap">
                ${state.wfProdListCollapsed ? `
                  <button onclick="toggleWfProdList()" title="Expand Productions list panel" class="px-3 py-1.5 rounded-xl bg-indigo-500/15 hover:bg-indigo-500/25 border border-indigo-500/40 text-xs font-bold text-indigo-500 flex items-center gap-1.5 cursor-pointer shadow-sm transition">
                    <i data-lucide="panel-left-open" class="w-3.5 h-3.5"></i> Show Productions (${allProds.length}) ▸
                  </button>` : ""}
                <div>
                  <div class="flex items-center gap-2.5 flex-wrap">
                    <h1 class="text-lg font-extrabold text-white">${wf.title}</h1>
                  <span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold uppercase ${wf.status === "completed" ? "bg-emerald-500/20 text-emerald-500" : wf.status === "provisioning_gpu" ? "bg-amber-500/20 text-amber-500 border border-amber-500/40 animate-pulse" : wf.status === "running" ? "bg-indigo-500/20 text-indigo-400" : "bg-slate-800 text-slate-400"}">${wf.status === "provisioning_gpu" ? "⚡ PROVISIONING GPU" : wf.status}</span>
                  ${wf.user_inputs?.studio_mode === "test"
                    ? `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-500/20 text-amber-500 border border-amber-500/30">🧪 Test Mode</span>`
                    : `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-indigo-500/20 text-indigo-400 border border-indigo-500/30">🚀 Prod Mode</span>`}
                </div>
                <div class="text-xs text-slate-400 mt-1">
                  Workflow progress: <strong class="text-white">${doneStages} / ${activeStages} stages completed</strong> • Elapsed: <strong id="wf-elapsed" class="text-white">${fmtSec(wf.elapsed_sec)}</strong> • Est: <strong class="text-white">~${fmtSec(wf.expected_total_sec)}</strong>
                </div>
              </div>
              </div>
              <div class="flex flex-wrap items-center gap-2">
                <button onclick="openSettingsModal('production')" title="Production Settings (Models, Audio, Maps, Resolution)" class="p-2 rounded-xl bg-slate-800/90 hover:bg-slate-700 border border-slate-700/80 hover:border-indigo-400 text-slate-200 hover:text-white transition flex items-center justify-center cursor-pointer">
                  <i data-lucide="settings" class="w-4 h-4"></i>
                </button>
                ${(wf.status === "running" || wf.status === "provisioning_gpu") ? `<button onclick="stopActiveJob('${wf.job_id || "active"}','${wf.production_id || ""}')" class="px-3.5 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold shadow cursor-pointer">Stop</button>` : ""}
                ${(!wf.production_id && wf.status === "failed" && wf.job_id) ? `
                  <button onclick="retryFailedJob('${wf.job_id}')" class="px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-xs font-bold text-white flex items-center gap-1.5 cursor-pointer"><i data-lucide="rotate-ccw" class="w-3.5 h-3.5"></i> Retry</button>
                  <button onclick="dismissFailedJob('${wf.job_id}')" class="px-3 py-1.5 rounded-xl bg-rose-500/15 hover:bg-rose-500/30 text-rose-500 border border-rose-500/30 text-xs font-bold flex items-center gap-1.5 cursor-pointer"><i data-lucide="trash-2" class="w-3.5 h-3.5"></i> Dismiss</button>
                ` : ""}
                ${wf.production_id && wf.status !== "running" && wf.status !== "provisioning_gpu" ? `
                  <button onclick="resumeProduction('${wf.production_id}')" class="px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-xs font-bold text-white flex items-center gap-1.5"><i data-lucide="play" class="w-3.5 h-3.5"></i> Resume</button>
                  <button onclick="reassembleFinal('${wf.production_id}')" class="px-3 py-1.5 rounded-xl bg-indigo-600/90 hover:bg-indigo-500 text-xs font-bold text-white flex items-center gap-1.5"><i data-lucide="layers" class="w-3.5 h-3.5"></i> Reassemble Final</button>
                  <button onclick="restartProduction('${wf.production_id}')" class="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-200 flex items-center gap-1.5"><i data-lucide="rotate-ccw" class="w-3.5 h-3.5"></i> Restart</button>
                  <button onclick="navigate('timeline',{prodId:'${wf.production_id}'})" class="px-3.5 py-1.5 rounded-xl lumina-grad text-xs font-bold text-white flex items-center gap-1.5"><i data-lucide="scissors" class="w-3.5 h-3.5"></i> Timeline</button>
                  <button onclick="deleteProduction('${wf.production_id}', '${String(wf.title || wf.production_id).replace(/'/g, "\\'")}')" title="Delete production & all artifacts" class="px-3 py-1.5 rounded-xl bg-rose-500/15 hover:bg-rose-500/30 text-rose-500 border border-rose-500/30 text-xs font-bold flex items-center gap-1.5"><i data-lucide="trash-2" class="w-3.5 h-3.5"></i> Delete</button>
                ` : ""}
              </div>
            </div>

            <!-- GPU Provisioning Hold Banner -->
            ${wf.status === "provisioning_gpu" ? `
              <div class="p-3 rounded-xl bg-amber-500/10 border border-amber-500/40 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div class="flex items-center gap-2.5 min-w-0">
                  <span class="w-2.5 h-2.5 rounded-full bg-amber-400 animate-ping shrink-0"></span>
                  <div class="min-w-0">
                    <div class="text-xs font-bold text-amber-400">Waiting for Cloud GPU Provisioning (Auto-Scaling via lumina-gpu-provisioner)</div>
                    <div class="text-[11px] text-slate-300 truncate">${escapeHtml((wf.logs || []).slice(-1)[0] || "Booting RTX 5090 worker & syncing models from R2... Production will start automatically once ready.")}</div>
                  </div>
                </div>
                <span class="text-[10px] font-bold text-amber-400 shrink-0">Auto-destroys after 10m idle</span>
              </div>` : ""}

            <!-- Overall Progress Bar -->
            <div class="flex items-center gap-3">
              <div class="flex-1 h-2 rounded-full bg-slate-800 overflow-hidden"><div class="h-full bg-emerald-500 transition-all duration-500" style="width:${wf.progress_pct}%"></div></div>
              <span class="text-xs font-bold text-emerald-500">${wf.progress_pct}%</span>
            </div>

            <!-- Horizontal Connected Stage Cards (All 7 fit edge-to-edge without horizontal scroll) -->
            <div class="flex items-stretch gap-1.5 overflow-x-auto pb-0.5">
              ${stages.map((sg, idx) => `
                <button onclick="selectWfStage(${idx})" class="flex-1 min-w-[115px] p-2.5 rounded-xl border text-center flex flex-col items-center justify-between gap-1 transition ${stageCardClass(sg.status, idx === state.wfSelectedStageIdx)}">
                  <i data-lucide="${stageIcons[sg.id] || "layers"}" class="w-4 h-4"></i>
                  <div class="text-xs font-bold leading-tight">${sg.title}</div>
                  <div class="text-[10px] font-semibold capitalize">${sg.status.replace("_", " ")}</div>
                  <div class="flex items-center justify-center gap-1 flex-wrap text-[10px]">
                    <span class="opacity-80 font-semibold">${sg.expected_artifacts > 0 ? `${sg.artifact_count || 0}/${sg.expected_artifacts}` : `${sg.artifact_count || 0}`} artifacts</span>
                    ${(sg.elapsed_sec > 0 || sg.status === "in_progress")
                      ? `<span title="Elapsed / Expected stage time (historical MAX)" class="px-1.5 py-0.5 rounded bg-slate-800/80 text-slate-200 font-semibold">⏱ <span id="wf-stage-elapsed-${sg.id}">${fmtSec(sg.elapsed_sec || 0)}</span>${sg.expected_sec > 0 ? ` / ~${fmtSec(sg.expected_sec)}` : ""}</span>`
                      : `<span class="opacity-70">• ~${fmtSec(sg.expected_sec)}</span>`}
                  </div>
                  ${sg.artifact_breakdown ? `<div class="text-[9px] opacity-70 leading-tight">${sg.artifact_breakdown}</div>` : ""}
                </button>
                ${idx < stages.length - 1 ? `<div class="flex items-center text-slate-500 shrink-0"><i data-lucide="arrow-right" class="w-3.5 h-3.5"></i></div>` : ""}
              `).join("")}
            </div>
          </div>

          <!-- Stage Detail Inspector (Fixed Pipeline Above + Internal Vertical Scroll + Scene # Search + Expand Modal) -->
          ${state.wfArtifactsExpanded ? `<div onclick="toggleWfArtifactsExpand()" class="fixed inset-0 z-40 bg-slate-950/65 backdrop-blur-sm"></div>` : ""}
          <div class="${state.wfArtifactsExpanded ? "fixed inset-3 sm:inset-5 z-50 glass rounded-2xl p-5 shadow-2xl border border-indigo-500/40 flex flex-col space-y-3" : "glass rounded-2xl p-4 space-y-3"}">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 pb-2.5 shrink-0">
              <div class="flex items-center gap-4 text-xs font-bold">
                ${state.wfArtifactsExpanded ? `<span class="text-sm font-black text-indigo-400 flex items-center gap-1.5"><i data-lucide="maximize-2" class="w-4 h-4"></i> ${escapeHtml(wf.title || "")}</span><span class="text-slate-600">|</span>` : ""}
                <button onclick="setWfDetailTab('artifacts')" class="${state.wfDetailTab === "artifacts" ? "text-indigo-500 border-b-2 border-indigo-500 pb-1" : "text-slate-400 hover:text-white pb-1"}">Stage Details & Artifacts</button>
                <button onclick="setWfDetailTab('logs')" class="${state.wfDetailTab === "logs" ? "text-indigo-500 border-b-2 border-indigo-500 pb-1" : "text-slate-400 hover:text-white pb-1"}">Pipeline Logs (<span id="wf-logs-tab-cnt">${(wf.logs || []).length}</span>)</button>
              </div>
              <div class="flex items-center gap-2 flex-wrap">
                ${wf.production_id && state.wfDetailTab === "artifacts" && ["visual_assets", "video_render", "tts_narration", "assembly"].includes(selStage?.id) ? (() => {
                  const lblMap = { visual_assets: "Images", video_render: "Videos", tts_narration: "Voices", assembly: "Finals" };
                  const lbl = lblMap[selStage.id];
                  const disabled = wf.status === "running";
                  return `<button ${disabled ? `disabled title="Click Stop first to clear ${lbl}"` : `onclick="clearStageArtifacts('${wf.production_id}','${selStage.id}','${lbl}')"`} class="px-2.5 py-1 rounded-lg text-[11px] font-bold flex items-center gap-1 border transition ${
                    disabled ? "bg-slate-800/50 border-slate-700 text-slate-500 cursor-not-allowed opacity-60" : "bg-rose-500/10 hover:bg-rose-500/20 border-rose-500/30 text-rose-500 cursor-pointer"
                  }"><i data-lucide="trash-2" class="w-3 h-3"></i> Clear All ${lbl}</button>`;
                })() : ""}
                ${["visual_assets", "video_render"].includes(selStage?.id) && state.wfDetailTab === "artifacts" ? `
                  <div class="inline-flex items-center p-0.5 rounded-lg bg-slate-900 border border-slate-700/80 text-[11px]">
                    <button onclick="setWfViewMode('cards')" title="Cards Grid View" class="px-2 py-1 rounded-md font-semibold flex items-center gap-1 transition ${state.wfViewMode === "cards" ? "bg-indigo-600 text-white" : "text-slate-400 hover:text-white"}"><i data-lucide="layout-grid" class="w-3 h-3"></i> Cards</button>
                    <button onclick="setWfViewMode('filmstrip')" title="Dense Filmstrip Wall (30-48 tiles/screen)" class="px-2 py-1 rounded-md font-semibold flex items-center gap-1 transition ${state.wfViewMode === "filmstrip" ? "bg-indigo-600 text-white" : "text-slate-400 hover:text-white"}"><i data-lucide="grid-3x3" class="w-3 h-3"></i> Dense</button>
                    <button onclick="setWfViewMode('table')" title="Compact Table View (ideal for 3-hour episodes)" class="px-2 py-1 rounded-md font-semibold flex items-center gap-1 transition ${state.wfViewMode === "table" ? "bg-indigo-600 text-white" : "text-slate-400 hover:text-white"}"><i data-lucide="list" class="w-3 h-3"></i> Table</button>
                  </div>` : ""}
                ${["pre_production", "tts_narration", "visual_assets", "video_render"].includes(selStage?.id) && state.wfDetailTab === "artifacts" ? `
                  <div class="relative flex items-center">
                    <i data-lucide="search" class="w-3.5 h-3.5 text-slate-400 absolute left-2.5 pointer-events-none"></i>
                    <input id="wf-scene-search-input" value="${String(state.wfSceneFilter || "").replace(/"/g, "&quot;")}" oninput="setWfSceneFilter(this.value)" placeholder="Search scene # (08-10) or title..." class="w-60 sm:w-72 bg-slate-900 border border-slate-700 rounded-lg pl-8 pr-2.5 py-1 text-[11px] text-white focus:outline-none focus:border-indigo-500" />
                    <button id="wf-scene-search-clear" onclick="setWfSceneFilter('', true)" title="Clear scene filter" class="${state.wfSceneFilter ? "" : "hidden"} ml-1 px-1.5 py-0.5 rounded bg-slate-800 text-[10px] text-slate-300 hover:text-white">&times;</button>
                  </div>` : ""}
                <span class="text-xs text-slate-400">${selStage ? selStage.title : ""}</span>
                <button onclick="refreshWorkflowPanel()" title="Refresh stage data in place (keeps scroll & filters)" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold flex items-center gap-1 bg-slate-800/40 hover:bg-slate-800/70 border border-slate-700/70 text-slate-300 hover:text-white transition"><i data-lucide="refresh-cw" class="w-3.5 h-3.5"></i> Refresh</button>
                <button onclick="toggleWfArtifactsExpand()" title="${state.wfArtifactsExpanded ? "Close Expanded View (Esc)" : "Expand Artifacts in Full-Screen Popup"}" class="px-2.5 py-1 rounded-lg text-[11px] font-bold flex items-center gap-1 border transition ${
                  state.wfArtifactsExpanded
                    ? "bg-rose-500/15 hover:bg-rose-500/30 border-rose-500/35 text-rose-500"
                    : "bg-indigo-500/15 hover:bg-indigo-500/25 border-indigo-500/30 text-indigo-400"
                }"><i data-lucide="${state.wfArtifactsExpanded ? "x" : "maximize-2"}" class="w-3.5 h-3.5"></i> ${state.wfArtifactsExpanded ? "Close" : "Expand"}</button>
              </div>
            </div>

            ${state.wfDetailTab === "artifacts" && selStage ? (() => {
              const sceneSteps = selStage.steps.filter((st) => /^Scene\s+\d+/i.test(String(st.name || "")));
              const hasSceneSteps = sceneSteps.length > 0;
              const doneCnt = sceneSteps.filter((s) => s.status === "completed").length;
              const actCnt = sceneSteps.filter((s) => s.status === "in_progress").length;
              const qCnt = sceneSteps.filter((s) => s.status === "not_started").length;
              const showHeatmap = !hasSceneSteps || sceneSteps.length <= 24 || state.wfPillsExpanded;
              return `
              <div class="shrink-0 space-y-2 pb-2 border-b border-slate-800/50">
                ${hasSceneSteps ? `
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
                      ${[
                        ["all", `All (${sceneSteps.length})`],
                        ["in_progress", `⟳ Active (${actCnt})`],
                        ["completed", `✓ Done (${doneCnt})`],
                        ["not_started", `⏳ Queued (${qCnt})`],
                      ].map(([tid, lbl]) => `
                        <button type="button" onclick="setWfStatusTab('${tid}')" class="px-2.5 py-1 rounded-full font-semibold border transition ${
                          state.wfStatusTab === tid
                            ? "bg-indigo-600 text-white border-transparent shadow-sm"
                            : "bg-slate-900/70 border-slate-700/80 text-slate-300 hover:border-indigo-400"
                        }">${lbl}</button>`).join("")}
                    </div>
                    <div class="flex flex-wrap items-center gap-1.5">
                      ${actCnt > 0 ? `<button type="button" onclick="jumpToActiveWfScene()" class="px-2.5 py-1 rounded-full text-[11px] font-bold bg-indigo-500/15 border border-indigo-400/50 text-indigo-400 hover:bg-indigo-500/25 transition">⟳ Jump to Active</button>` : ""}
                      <select onchange="if(this.value){scrollToWfScene(Number(this.value)); this.value='';}" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1 text-[11px] text-white max-w-[230px] focus:outline-none focus:border-indigo-500">
                        <option value="">Jump to Scene (${sceneSteps.length})...</option>
                        ${sceneSteps.map((st) => {
                          const mSc = String(st.name || "").match(/^Scene\s+(\d+)/i);
                          const scN = mSc ? Number(mSc[1]) : "";
                          const icon = st.status === "completed" ? "✓" : st.status === "in_progress" ? "⟳" : "⏳";
                          return `<option value="${scN}">${icon} ${String(st.name || "").slice(0, 56)}</option>`;
                        }).join("")}
                      </select>
                      ${sceneSteps.length > 24 ? `
                        <button type="button" onclick="toggleWfPillsExpanded()" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-slate-900 border border-slate-700 text-slate-300 hover:text-white transition">
                          ${state.wfPillsExpanded ? "Hide Map ▲" : "Heatmap ▾"}
                        </button>` : ""}
                    </div>
                  </div>` : ""}
                <div class="${showHeatmap ? "flex" : "hidden"} flex-wrap gap-1 max-h-24 overflow-y-auto pr-1">
                  ${wf.gpu_queued_for && selStage.id === "visual_assets" ? `
                    <span class="px-3 py-1 rounded-full text-xs font-bold border bg-amber-500/15 border-amber-500/40 text-amber-500 animate-pulse">
                      ⏳ Queued for GPU (waiting for "${wf.gpu_queued_for}")
                    </span>` : ""}
                  ${selStage.steps.map((st) => {
                    const mSc = String(st.name || "").match(/^Scene\s+(\d+)/i);
                    const scN = mSc ? Number(mSc[1]) : null;
                    const vis = _matchesSceneQuery(state.wfSceneFilter, scN, st.name) && (state.wfStatusTab === "all" || st.status === state.wfStatusTab);
                    const escT = String(st.name || "").replace(/"/g, "&quot;");
                    if (scN) {
                      const chipCls = `px-2 py-0.5 rounded-md text-[11px] font-bold border transition cursor-pointer hover:ring-2 hover:ring-indigo-400 ${
                        st.status === "completed" ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-500"
                        : st.status === "in_progress" ? "bg-indigo-500/20 border-indigo-400 text-indigo-400 animate-pulse"
                        : st.status === "skipped" ? "bg-slate-900 border-slate-800 text-slate-500 line-through"
                        : "bg-slate-900/70 border-slate-700 text-slate-400"
                      }`;
                      const prefix = st.status === "completed" ? "✓ " : st.status === "in_progress" ? "⟳ " : "";
                      const tip = `${escT}${st.expected_sec > 0 ? ` (~${fmtSec(st.expected_sec)})` : ""}`;
                      return `<button type="button" data-wf-scene-pill="1" data-sc-num="${scN}" data-sc-text="${escT}" style="${vis ? "" : "display:none"}" onclick="scrollToWfScene(${scN})" title="${tip}" class="${chipCls}">${prefix}${scN}</button>`;
                    }
                    const cls = `px-2.5 py-1 rounded-full text-[11px] font-semibold border ${
                      st.status === "completed" ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-500"
                      : st.status === "in_progress" ? "bg-indigo-500/15 border-indigo-400 text-indigo-400 animate-pulse"
                      : st.status === "skipped" ? "bg-slate-900 border-slate-800 text-slate-500 line-through"
                      : "bg-slate-900 border-slate-700 text-slate-400"
                    }`;
                    const labelTxt = `${st.status === "completed" ? "✓ " : st.status === "in_progress" ? "⟳ " : ""}${st.name}${st.expected_sec > 0 ? ` (~${fmtSec(st.expected_sec)})` : ""}`;
                    return `<span class="${cls}">${labelTxt}</span>`;
                  }).join("")}
                </div>
              </div>`;
            })() : ""}

            <div id="wf-cards-scroll" class="${state.wfArtifactsExpanded ? "flex-1 min-h-0 overflow-y-auto pr-1 space-y-3" : "max-h-[calc(100vh-385px)] overflow-y-auto pr-1 space-y-3"}">
            ${state.wfDetailTab === "logs" ? `
              <pre id="wf-logs-pre" class="text-[11px] bg-slate-950 text-slate-200 rounded-xl p-4 max-h-[55vh] overflow-y-auto font-mono whitespace-pre-wrap">${(wf.logs || ["No live logs for completed archived production."]).join("\n")}</pre>
            ` : `

            ${wf.status === "failed" && (wf.error_message || wf.error) ? `
              <div class="rounded-xl border border-rose-500/50 bg-rose-500/10 px-4 py-3 flex items-start gap-3">
                <i data-lucide="alert-triangle" class="w-4 h-4 text-rose-500 shrink-0 mt-0.5"></i>
                <div class="min-w-0 space-y-1">
                  <div class="text-xs font-bold text-rose-500">Production Failed (${escapeHtml(selStage?.title || "Pre-Production")})</div>
                  <div class="text-xs text-rose-400 break-words font-mono">${escapeHtml(wf.error_message || wf.error)}</div>
                </div>
              </div>` : ""}

              <!-- User Inputs Summary Card when Pre-Production is selected -->
              ${selStage?.id === "pre_production" && wf.user_inputs ? (() => {
                const ui = wf.user_inputs;
                const durTxt = ui.deep_auto
                  ? `✨ Auto (Up to ${Math.round((ui.max_duration || 1500) / 60)}m)`
                  : (ui.total_duration ? (ui.total_duration >= 60 ? `${Math.round(ui.total_duration / 60)}m` : `${ui.total_duration}s`) : "");
                const chips = [
                  ["Mode", ui.studio_mode === "test" ? "🧪 Test Mode" : "🚀 Prod Mode"],
                  ["Type", ui.video_type + (ui.doc_mode && ui.doc_mode !== "auto" ? ` (${ui.doc_mode})` : "")],
                  ["Format", `${String(ui.format || "").toUpperCase()} • ${ui.resolution || "1080p"}`],
                  durTxt ? ["Duration", durTxt] : null,
                  ["Language", (ui.languages || []).join(", ") || "English"],
                  ["Style", ui.style || "realistic"],
                  ["Image Model", `${ui.image_backend || "auto"} / edit: ${ui.edit_backend_image || "flux"}`],
                  ui.webseries ? ["Web Series", ui.webseries] : null,
                  ui.location ? ["Location", ui.location] : null,
                  ui.suno ? ["Suno Music", "Enabled"] : null,
                  ui.static_camera ? ["Camera", "📱 Static Smartphone (Real-Life Reel)"] : null,
                  ui.has_custom_script ? ["Custom Script", ui.polish_script ? "✨ Polished (Production-Ready)" : "📝 Verbatim"] : null,
                  ui.create_short ? ["Auto 20s Short", "Enabled"] : null,
                ].filter(Boolean);
                return `
                <div class="p-3.5 rounded-xl bg-slate-900/40 border border-slate-800 space-y-2">
                  <div class="flex items-center justify-between">
                    <span class="text-[11px] font-bold uppercase tracking-wider text-indigo-500">User Inputs</span>
                    <span class="text-[10px] text-slate-400">Saved in run_settings.json</span>
                  </div>
                  ${ui.theme ? `<div class="text-xs text-white leading-relaxed"><strong class="text-slate-400 font-semibold">Theme / Prompt:</strong> ${ui.theme}</div>` : `<div class="text-xs text-slate-400 italic">Theme auto-picked by Lumina Studio (blank user input)</div>`}
                  <div class="flex flex-wrap gap-1.5 pt-0.5">
                    ${chips.map(([k, v]) => `<span class="px-2 py-0.5 rounded-md bg-slate-800 text-[10px] text-slate-300"><strong class="text-indigo-400">${k}:</strong> ${v}</span>`).join("")}
                  </div>
                </div>`;
              })() : ""}

              <!-- Storyboard Summary when Pre-Production is selected -->
              ${selStage?.id === "pre_production" && wf.scenes_summary?.length ? (() => {
                const matchSceneFilter = (scNum, textBlob) => {
                  const raw = (state.wfSceneFilter || "").trim().toLowerCase();
                  if (!raw) return true;
                  const clean = raw.replace(/^scene\s*/i, "");
                  if (/^[\d,\-\s]+$/.test(clean)) {
                    const allowed = new Set();
                    clean.split(",").forEach((part) => {
                      const p = part.trim();
                      const mR = p.match(/^(\d+)\s*-\s*(\d+)$/);
                      if (mR) {
                        for (let k = Number(mR[1]); k <= Number(mR[2]); k++) allowed.add(k);
                      } else if (/^\d+$/.test(p)) {
                        allowed.add(Number(p));
                      }
                    });
                    return allowed.has(Number(scNum));
                  }
                  return String(textBlob || "").toLowerCase().includes(raw);
                };
                const visScenes = wf.scenes_summary.filter((sc) => matchSceneFilter(sc.num, `scene ${sc.num} ${sc.title} ${sc.narration} ${sc.prompt}`));
                return `
                <div class="space-y-2">
                  ${(wf.environments || []).length ? `
                    <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
                      <span class="font-bold text-slate-400">360° Sets:</span>
                      ${wf.environments.map((e) => `<span class="px-2 py-0.5 rounded-full bg-indigo-500/15 border border-indigo-500/30 text-indigo-400 font-semibold">${e.id}: ${e.name}</span>`).join("")}
                    </div>` : ""}
                  <div class="text-xs font-bold text-white">Storyboard (${visScenes.length}/${wf.scenes_summary.length} Scenes) ${wf.thumbnail_hook ? `• Hook: "${wf.thumbnail_hook}"` : ""}</div>
                  <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-2">
                    ${visScenes.map((sc) => `
                      <div class="p-3 rounded-xl bg-slate-900/60 border border-slate-800 text-xs">
                        <div class="flex items-center justify-between gap-2 flex-wrap">
                          <div class="font-bold text-white">Scene ${sc.num}: ${sc.title} (${sc.duration}s)</div>
                          ${(sc.environment_id || sc.camera_angle) ? `<span class="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-400 text-[10px] font-semibold">${[sc.environment_id, sc.camera_angle].filter(Boolean).join(" • ")}</span>` : ""}
                        </div>
                        ${sc.narration ? `<div class="text-indigo-400 mt-1">"${sc.narration}"</div>` : ""}
                        <div class="text-slate-400 mt-1 leading-relaxed">${sc.prompt}</div>
                      </div>`).join("")}
                  </div>
                </div>`;
              })() : ""}

              <!-- Shortcut to dedicated Dubbing & Multi-Channel Distribution screen when Assembly & Mix is selected -->
              ${selStage?.id === "assembly" && wf.production_id ? `
                <div class="p-3 rounded-2xl bg-indigo-500/10 border border-indigo-500/30 flex flex-wrap items-center justify-between gap-3">
                  <div class="text-xs text-slate-300">
                    <strong class="text-indigo-400">Multi-Language Dubbing ($0 GPU):</strong> Generate Telugu, Hindi, Tamil, Spanish, French, or Japanese dubs and upload each version to its own YouTube channel.
                  </div>
                  <button onclick="navigate('dubbing',{prodId:'${wf.production_id}'})" class="px-3.5 py-1.5 rounded-xl lumina-grad text-xs font-bold text-white shadow hover:opacity-95 transition shrink-0">
                    🌍 Open Dubbing &amp; Publish &rarr;
                  </button>
                </div>` : ""}

              <!-- Publish to Channel Panel when Stage 6 (Publish Channel) is selected -->
              ${selStage?.id === "publish_channel" && wf.production_id ? (() => {
                const finals = wf.final_artifacts || [];
                const activeArt = (state.pubSelectedArtifact && finals.includes(state.pubSelectedArtifact)) ? state.pubSelectedArtifact : (finals[0] || "");
                const preset = (wf.publish_presets && wf.publish_presets[activeArt]) || {
                  language: "English", title: wf.title || "", description: "", tags: [], privacy_status: "private", contains_synthetic_media: true, made_for_kids: false, category_id: "27"
                };
                const allLangs = state.meta?.languages || ["English", "Telugu", "Hindi", "Tamil", "Kannada", "Malayalam", "Spanish", "French", "Japanese"];
                const esc = (s) => String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
                return `
                <div class="p-4 rounded-2xl bg-indigo-500/10 border border-indigo-500/30 space-y-4">
                  <div class="flex items-center justify-between">
                    <div>
                      <div class="text-xs font-bold text-indigo-500 uppercase tracking-wider">Publish Artifact to YouTube / Social Channels</div>
                      <div class="text-[11px] text-slate-400 mt-0.5">YouTube uploads default to <strong>Private</strong> first with Title, Description, Tags, Language &amp; AI/Synthetic Media disclosure pre-selected.</div>
                    </div>
                    <button onclick="navigate('channels')" class="text-[11px] font-semibold text-indigo-400 hover:underline shrink-0">Manage Channels &rarr;</button>
                  </div>

                  <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <div>
                      <label class="text-[11px] text-slate-400 block mb-1">1. Select Final Video Artifact</label>
                      <select id="pub-artifact-select" onchange="onPubArtifactChange(this.value)" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">
                        ${finals.length
                          ? finals.map((f) => `<option value="${f}" ${f === activeArt ? "selected" : ""}>${f}</option>`).join("")
                          : `<option value="">No assembled final_story*.mp4 yet</option>`}
                      </select>
                    </div>
                    <div>
                      <label class="text-[11px] text-slate-400 block mb-1">2. Target Connected Channel(s)</label>
                      <div class="flex flex-wrap gap-1.5">
                        ${(state.dashboard?.channels || []).filter((c) => c.connected).length
                          ? (state.dashboard?.channels || []).filter((c) => c.connected).map((c) => {
                              const needsOAuth = c.platform === "youtube" && !c.oauth_authorized;
                              return `
                              <label class="px-2.5 py-1.5 rounded-lg bg-slate-900 border ${needsOAuth ? "border-amber-500/50" : "border-slate-700"} text-xs flex items-center gap-1.5 cursor-pointer hover:border-indigo-400">
                                <input type="checkbox" class="pub-ch-cb accent-indigo-500" value="${c.id}" />
                                <span class="uppercase text-[9px] font-bold text-indigo-400">${c.platform}</span>
                                <span class="font-semibold">${c.name}</span>
                                <span class="text-[10px] text-slate-400">(${c.language})</span>
                                ${c.platform === "youtube" ? (c.oauth_authorized ? `<span class="text-[9px] px-1 rounded bg-emerald-500/20 text-emerald-500 font-bold">OAuth ✓</span>` : `<span class="text-[9px] px-1 rounded bg-amber-500/20 text-amber-500 font-bold">Auth Needed</span>`) : ""}
                              </label>`;
                            }).join("")
                          : `<span class="text-xs text-slate-400">No connected channels yet — click "Manage Channels" above.</span>`}
                      </div>
                    </div>
                  </div>

                  <!-- YouTube / Channel Metadata Form (Auto-filled from localized packaging) -->
                  <div class="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 border-t border-slate-700/40">
                    <div>
                      <label class="text-[11px] text-slate-400 block mb-1">Visibility (Private First Recommended)</label>
                      <select id="pub-privacy" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white font-semibold">
                        <option value="private" ${preset.privacy_status === "private" ? "selected" : ""}>🔒 Private (Review in Studio first)</option>
                        <option value="unlisted" ${preset.privacy_status === "unlisted" ? "selected" : ""}>🔗 Unlisted</option>
                        <option value="public" ${preset.privacy_status === "public" ? "selected" : ""}>🌐 Public</option>
                      </select>
                    </div>
                    <div>
                      <label class="text-[11px] text-slate-400 block mb-1">Video &amp; Audio Language</label>
                      <select id="pub-language" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">
                        ${allLangs.map((l) => `<option value="${l}" ${l.toLowerCase() === String(preset.language || "").toLowerCase() ? "selected" : ""}>${l}</option>`).join("")}
                      </select>
                    </div>
                    <div>
                      <label class="text-[11px] text-slate-400 block mb-1">YouTube Category</label>
                      <select id="pub-category" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">
                        <option value="27" ${preset.category_id === "27" ? "selected" : ""}>Education (27)</option>
                        <option value="19" ${preset.category_id === "19" ? "selected" : ""}>Travel &amp; Events (19)</option>
                        <option value="24" ${preset.category_id === "24" ? "selected" : ""}>Entertainment (24)</option>
                        <option value="10" ${preset.category_id === "10" ? "selected" : ""}>Music (10)</option>
                        <option value="28" ${preset.category_id === "28" ? "selected" : ""}>Science &amp; Tech (28)</option>
                        <option value="1" ${preset.category_id === "1" ? "selected" : ""}>Film &amp; Animation (1)</option>
                      </select>
                    </div>
                  </div>

                  <div class="space-y-2.5">
                    <div>
                      <label class="text-[11px] text-slate-400 block mb-1">Video Title (max 100 chars)</label>
                      <input id="pub-title" maxlength="100" value="${esc(preset.title)}" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white font-semibold" />
                    </div>
                    <div>
                      <label class="text-[11px] text-slate-400 block mb-1">Description (auto-includes Google Maps itinerary links &amp; hashtags)</label>
                      <textarea id="pub-description" rows="4" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">${esc(preset.description)}</textarea>
                    </div>
                    <div>
                      <label class="text-[11px] text-slate-400 block mb-1">Tags (comma-separated)</label>
                      <input id="pub-tags" value="${esc((preset.tags || []).join(", "))}" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
                    </div>
                  </div>

                  <div class="flex flex-wrap items-center justify-between gap-3 pt-1">
                    <div class="flex flex-wrap items-center gap-4 text-xs">
                      <label class="flex items-center gap-2 cursor-pointer font-semibold text-white">
                        <input id="pub-ai-disclosure" type="checkbox" ${preset.contains_synthetic_media !== false ? "checked" : ""} class="accent-indigo-500 w-4 h-4" />
                        <span>Contains Altered / AI Synthetic Content (YouTube Disclosure)</span>
                      </label>
                      <label class="flex items-center gap-2 cursor-pointer text-slate-400">
                        <input id="pub-made-for-kids" type="checkbox" ${preset.made_for_kids ? "checked" : ""} class="accent-indigo-500 w-4 h-4" />
                        <span>Made for Kids</span>
                      </label>
                    </div>
                    <button id="pub-submit-btn" onclick="publishSelectedArtifact('${wf.production_id}')" class="px-5 py-2.5 rounded-xl lumina-grad text-xs font-bold text-white shadow-md flex items-center gap-2">
                      <i data-lucide="upload-cloud" class="w-4 h-4"></i> Upload &amp; Publish (Private First)
                    </button>
                  </div>

                  ${(wf.publish_records || []).length ? `
                    <div class="pt-3 border-t border-slate-700/50 space-y-1.5">
                      <div class="text-[11px] font-bold text-emerald-500">Published Deliveries (${wf.publish_records.length})</div>
                      ${wf.publish_records.map((d) => `
                        <div class="text-[11px] text-slate-300 flex flex-wrap items-center justify-between gap-2 bg-slate-900/60 px-3 py-2 rounded-lg">
                          <span>
                            <strong class="uppercase text-indigo-400">${d.platform}</strong> • ${d.channel_name} (${d.language})
                            • <span class="uppercase font-bold ${d.privacy_status === "private" ? "text-amber-400" : "text-emerald-400"}">${d.privacy_status || "private"}</span>
                            ${d.contains_synthetic_media !== false ? `• <span class="text-indigo-300">AI Disclosed</span>` : ""}
                            &larr; <span class="font-mono">${d.artifact}</span>
                          </span>
                          <span class="flex items-center gap-2">
                            ${d.studio_url ? `<a href="${d.studio_url}" target="_blank" class="px-2 py-0.5 rounded bg-rose-500/20 text-rose-400 font-bold hover:underline">Open in YouTube Studio &nearr;</a>` : ""}
                            <span class="text-[10px] text-slate-400">${d.published_at}</span>
                          </span>
                        </div>`).join("")}
                    </div>` : ""}
                </div>`;
              })() : ""}

              <!-- Collapsible Cast & Environment Assets Panel (Default Collapsed) in Visual Assets -->
              ${selStage?.id === "visual_assets" && wf.production_id && ((wf.cast_sheets || []).length || (selStage.artifacts || []).some((a) => a.name.startsWith("char_") || a.name.startsWith("env_"))) ? (() => {
                const castList = wf.cast_sheets || [];
                const envItems = (selStage.artifacts || []).map((a, flatIdx) => ({ a, flatIdx })).filter(({ a }) => a.name.startsWith("env_"));
                const lockedCnt = castList.filter((c) => Boolean(c.active_sheet)).length;
                const escJs = (s) => String(s || "").replace(/\\/g, "\\\\").replace(/'/g, "\\'").replace(/\n/g, " ");
                return `
                <div class="rounded-2xl border border-indigo-400/35 bg-slate-900/20 overflow-hidden">
                  <button onclick="toggleWfCastPanel()" class="w-full px-4 py-2.5 flex items-center justify-between gap-3 hover:bg-indigo-500/5 transition text-left">
                    <div class="flex items-center gap-2.5">
                      <i data-lucide="users" class="w-4 h-4 text-indigo-400"></i>
                      <span class="text-xs font-bold text-white">Cast &amp; Environment Assets (Audition 3 Variations)</span>
                      <span class="px-2 py-0.5 rounded-full text-[10px] font-bold ${lockedCnt === castList.length ? "bg-emerald-500/15 text-emerald-500" : "bg-amber-500/15 text-amber-500"}">
                        ${lockedCnt}/${castList.length} ${lockedCnt === castList.length ? "Cast Locked ✓" : "Needs Casting — Click to Generate 3 Looks"}${envItems.length ? ` • ${envItems.length} 360° Set${envItems.length > 1 ? "s" : ""}` : ""}
                      </span>
                    </div>
                    <i data-lucide="${state.wfCastOpen ? "chevron-up" : "chevron-down"}" class="w-4 h-4 text-slate-400"></i>
                  </button>

                  ${state.wfCastOpen ? `
                    <div class="p-4 pt-2 border-t border-slate-800/70 space-y-4">
                      ${envItems.length ? `
                        <div class="rounded-xl border border-slate-800 bg-slate-900/40 p-3 space-y-2">
                          <div class="text-xs font-bold text-indigo-400">360° Environment Set Sheet(s)</div>
                          <div class="grid grid-cols-2 sm:grid-cols-4 gap-3">
                            ${envItems.map(({ a, flatIdx }) => `
                              <div class="rounded-xl overflow-hidden border border-slate-800 hover:border-indigo-400 flex flex-col">
                                <button onclick="openLightbox(${flatIdx})" class="block w-full text-left bg-black"><img src="${a.url}" class="w-full h-36 object-contain cursor-zoom-in" /></button>
                                <div class="p-2 bg-slate-900 border-t border-slate-800 space-y-1">
                                  <div class="text-[11px] font-semibold truncate text-white">${a.name}</div>
                                  <div class="flex flex-wrap gap-1">
                                    ${[["gemini", "✨ Gemini"], ["flux", "⚡ FLUX"], ["zimage", "🎨 Z-Img"], ["qwen", "🖌 Qwen"]].map(([mId, mLbl]) =>
                                      `<button onclick="regenerateArtifact('${wf.production_id}','${a.name}','${mId}')" class="px-1.5 py-0.5 rounded-md bg-slate-800 hover:bg-indigo-600 text-slate-300 hover:text-white text-[9px] font-semibold transition">${mLbl}</button>`
                                    ).join("")}
                                  </div>
                                </div>
                              </div>`).join("")}
                          </div>
                        </div>` : ""}
                      ${castList.map((ch) => {
                        const busy = state.castingCharIdx === ch.index;
                        return `
                        <div class="rounded-xl border border-slate-800 bg-slate-900/40 p-3.5 space-y-3">
                          <div class="flex flex-wrap items-center justify-between gap-2">
                            <div class="min-w-0">
                              <div class="flex items-center gap-2">
                                <span class="text-xs font-extrabold text-white">${ch.index}. ${ch.name}</span>
                                ${ch.active_sheet
                                  ? `<span class="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-500 text-[10px] font-bold">✓ Locked (${ch.active_sheet.name})</span>`
                                  : `<span class="px-2 py-0.5 rounded bg-amber-500/15 text-amber-500 text-[10px] font-bold">Not Cast Yet</span>`}
                              </div>
                              <div class="text-[11px] text-slate-400 line-clamp-1 mt-0.5">${ch.description || "Character turnaround reference sheet"}</div>
                            </div>
                            <div class="flex flex-wrap items-center gap-1.5">
                              <input id="cast-tweak-${ch.index}" placeholder="Optional tweak (e.g. warmer smile, glasses)" class="w-52 bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-[11px] text-white" />
                              <select id="cast-model-${ch.index}" class="bg-slate-950 border border-slate-700 rounded-lg px-2 py-1.5 text-[11px] text-white">
                                <option value="zimage" selected>🎨 Z-Image (Default)</option>
                                <option value="flux">⚡ FLUX</option>
                                <option value="gemini">✨ Gemini</option>
                              </select>
                              <button onclick="generateCastVariations('${wf.production_id}', ${ch.index}, '${escJs(ch.name)}', '${escJs(ch.description)}')" ${busy ? "disabled" : ""} class="px-3 py-1.5 rounded-lg lumina-grad text-[11px] font-bold text-white shadow flex items-center gap-1.5">
                                <i data-lucide="sparkles" class="w-3.5 h-3.5"></i> ${busy ? "Generating 3 Looks..." : (ch.variations.length ? "Regenerate 3 New" : "Generate 3 Variations")}
                              </button>
                            </div>
                          </div>

                          ${ch.variations.length ? `
                            <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
                              ${ch.variations.map((v) => `
                                <div class="rounded-xl overflow-hidden border border-slate-700/80 hover:border-indigo-400 bg-slate-950/60 flex flex-col">
                                  <a href="${v.url}" target="_blank" title="Open full size" class="block bg-black">
                                    <img src="${v.url}" class="w-full h-44 object-contain cursor-zoom-in" />
                                  </a>
                                  <div class="p-2 flex items-center justify-between gap-2 bg-slate-900 border-t border-slate-800">
                                    <span class="text-[11px] font-bold text-slate-300">Variation ${v.var_num}</span>
                                    <button onclick="selectCastVariation('${wf.production_id}', ${ch.index}, '${escJs(ch.name)}', '${v.name}')" class="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[10px] font-bold">✓ Select This Look</button>
                                  </div>
                                </div>`).join("")}
                            </div>` : (ch.active_sheet ? `
                            <div class="flex items-center gap-3 text-xs text-slate-400">
                              <img src="${ch.active_sheet.url}" class="w-28 h-16 rounded-lg bg-black object-contain border border-emerald-500/40" />
                              <span>Current cast sheet locked. Click <strong>Generate 3 Variations</strong> above if you want to audition new looks.</span>
                            </div>` : `<div class="text-[11px] text-slate-400">Click <strong>Generate 3 Variations</strong> to audition 3 distinct Z-Image looks for ${ch.name} and pick your favorite!</div>`)}
                        </div>`;
                      }).join("")}
                    </div>` : ""}
                </div>`;
              })() : ""}

              <!-- Stage Artifact Previews with Scene-Grouped Bordered Boxes (Images & Videos) + 1-Click Per-Model Regenerate Pills -->
              ${(selStage?.artifacts?.length || ((selStage?.id === "visual_assets" || selStage?.id === "video_render") && wf.scenes_summary?.length)) ? (() => {
                const modelsForArtifact = (art) => {
                  if (!wf.production_id || art.name.endsWith(".json") || art.name.endsWith(".txt")) return [];
                  if (art.kind === "image" && art.name.startsWith("thumbnail")) return [["", "↻ Re-burn"]];
                  if (art.kind === "image") return [["gemini", "✨ Gemini"], ["flux", "⚡ FLUX"], ["zimage", "🎨 Z-Img"], ["qwen", "🖌 Qwen"]];
                  if (art.kind === "video" && (art.name.startsWith("map_") || art.name.includes("_pip"))) return [["dark", "🌑 Dark"], ["voyager", "🗺 Street"]];
                  if (art.kind === "video" && (art.name.startsWith("final_story") || art.name.startsWith("final_short"))) {
                    return art.name.includes("_4k.") ? [["", "↻ Reassemble"]] : [["", "↻ Reassemble"], ["__upscale_4k__", "✨ 4K Upscale"]];
                  }
                  if (art.kind === "video") return [["ltx-1080p", "🎬 1080p"], ["ltx-720p", "⚡ 720p"]];
                  if (art.kind === "audio" && (art.name.includes("narration") || art.name.includes("dialogue"))) return [["tts-gemini", "✨ Gemini"], ["tts-azure", "☁ Azure"], ["tts-edge", "🎙 Edge"], ["tts-elevenlabs", "🔊 ElevenLabs"]];
                  if (art.kind === "audio") return [["sonic-v4-5", "🎵 v4.5"], ["sonic-v5", "🔥 v5"]];
                  return [];
                };
                const activeVidRes = String(wf.user_inputs?.resolution || (wf.user_inputs?.studio_mode === "test" ? "720p" : "1080p")).toLowerCase();
                const rawVidModel = String(wf.user_inputs?.model || "ltx-2.5").toLowerCase();
                const activeVidModelLbl = rawVidModel.includes("ltx") ? "LTX-2.5" : rawVidModel.includes("wan") ? "Wan 2.2" : rawVidModel.includes("veo") ? "Veo" : rawVidModel.toUpperCase();
                const renderCard = (a, flatIdx, extraCls = "") => {
                  const imgModelUsed = String(a.model_used || "").toLowerCase();
                  const imgResPill = (a.kind === "image" && a.res_label)
                    ? `<span title="Actual image resolution: ${a.res_dim || a.res_label}" class="px-1.5 py-0.5 rounded-md bg-emerald-600 text-white text-[9px] font-bold shrink-0">✓ ${a.res_label}</span>`
                    : "";
                  const vidModelPill = (a.kind === "video" && !a.name.startsWith("map_") && !a.name.startsWith("final_story") && !a.name.startsWith("final_short"))
                    ? `<span title="Video model: ${activeVidModelLbl} (Local GPU)" class="px-1.5 py-0.5 rounded-md bg-emerald-600 text-white text-[9px] font-bold shrink-0">✓ ${activeVidModelLbl}</span>`
                    : "";
                  const pills = imgResPill + vidModelPill + modelsForArtifact(a).map(([mId, mLbl]) => {
                    if (mId === "__upscale_4k__") {
                      return `<button onclick="upscaleArtifact4k('${wf.production_id}','${a.name}')" title="Upscale ${a.name} to crisp 4K ($0 GPU)" class="px-1.5 py-0.5 rounded-md bg-indigo-600/85 hover:bg-indigo-500 text-white text-[9px] font-bold transition">${mLbl}</button>`;
                    }
                    const isCurrentRes = (mId === "ltx-1080p" && activeVidRes === "1080p") || (mId === "ltx-720p" && activeVidRes === "720p");
                    if (mId === "ltx-1080p" || mId === "ltx-720p") {
                      const resTag = mId === "ltx-1080p" ? "1080p" : "720p";
                      return isCurrentRes
                        ? `<button onclick="regenerateArtifact('${wf.production_id}','${a.name}','${mId}')" title="Current resolution: ${resTag} (click to re-render ${resTag})" class="px-1.5 py-0.5 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white text-[9px] font-bold transition">✓ ${resTag}</button>`
                        : `<button onclick="regenerateArtifact('${wf.production_id}','${a.name}','${mId}')" title="Delete & regenerate ${a.name} in ${resTag}" class="px-1.5 py-0.5 rounded-md bg-slate-800 hover:bg-indigo-600 text-slate-300 hover:text-white text-[9px] font-semibold transition">↻ ${resTag}</button>`;
                    }
                    if (a.kind === "image" && ["gemini", "flux", "zimage", "qwen"].includes(mId)) {
                      const isUsed = imgModelUsed === mId;
                      const cleanName = mLbl.replace(/^[^\w]+/, "").trim();
                      return isUsed
                        ? `<button onclick="regenerateArtifact('${wf.production_id}','${a.name}','${mId}')" title="Generated with ${cleanName} (click to regenerate with ${cleanName})" class="px-1.5 py-0.5 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white text-[9px] font-bold transition">✓ ${cleanName}</button>`
                        : `<button onclick="regenerateArtifact('${wf.production_id}','${a.name}','${mId}')" title="Delete & regenerate ${a.name} with ${cleanName}" class="px-1.5 py-0.5 rounded-md bg-slate-800 hover:bg-indigo-600 text-slate-300 hover:text-white text-[9px] font-semibold transition">↻ ${cleanName}</button>`;
                    }
                    return `<button onclick="regenerateArtifact('${wf.production_id}','${a.name}','${mId}')" title="Regenerate ${a.name} with ${mLbl}" class="px-1.5 py-0.5 rounded-md bg-slate-800 hover:bg-indigo-600 text-slate-300 hover:text-white text-[9px] font-semibold transition">${mLbl}</button>`;
                  }).join("");
                  const deleteOnlyBtn = (wf.production_id && !a.name.endsWith(".json") && !a.name.endsWith(".txt"))
                    ? `<button onclick="deleteSingleArtifact('${wf.production_id}','${a.name}')" title="Delete ${a.name}" class="p-1 rounded hover:bg-rose-500/20 text-slate-400 hover:text-rose-500 transition shrink-0"><i data-lucide="trash-2" class="w-3 h-3"></i></button>`
                    : "";
                  const openLbBtn = (a.kind === "audio")
                    ? `<button onclick="openLightbox(${flatIdx})" title="Open in popup (tweak & recreate)" class="p-1 rounded hover:bg-indigo-500/20 text-slate-400 hover:text-indigo-400 transition shrink-0"><i data-lucide="maximize-2" class="w-3 h-3"></i></button>`
                    : "";
                  const timeBadge = (a.elapsed_sec !== null && a.elapsed_sec !== undefined && Number(a.elapsed_sec) > 0)
                    ? `<span title="Actual render time" class="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-500 border border-emerald-500/30 text-[10px] font-bold shrink-0">⏱ ${fmtSec(a.elapsed_sec)}</span>`
                    : "";
                  // Lightweight poster lookup so 3-hour episodes (600+ clips) NEVER mount 600 <video> elements in DOM!
                  const _visStage = (wf.stages || []).find((s) => s.id === "visual_assets");
                  const _visArts = _visStage?.artifacts || [];
                  const _findPosterUrl = (vidName) => {
                    const mShot = vidName.match(/^(scene_\d+)_shot_(\d+)/i);
                    if (mShot) {
                      const shNum = Number(mShot[2]);
                      const target = shNum === 1 ? `${mShot[1]}_keyframe.png` : `${mShot[1]}_shot_${mShot[2]}_keyframe.png`;
                      const hit = _visArts.find((x) => x.name.toLowerCase() === target.toLowerCase());
                      if (hit) return hit.url;
                    }
                    const mSc = vidName.match(/^(scene_\d+)/i);
                    if (mSc) {
                      const hit = _visArts.find((x) => x.name.toLowerCase() === `${mSc[1]}_keyframe.png`.toLowerCase());
                      if (hit) return hit.url;
                    }
                    if (vidName.startsWith("final_story") || vidName.startsWith("final_short")) {
                      const hit = _visArts.find((x) => x.name.toLowerCase() === "scene_01_keyframe.png")
                        || _visArts.find((x) => x.name.toLowerCase().startsWith("thumbnail"))
                        || _visArts[0];
                      if (hit) return hit.url;
                    }
                    return "";
                  };
                  const isDense = state.wfViewMode === "filmstrip";
                  const thumbH = isDense ? "h-28" : "h-40";
                  const footerBar = isDense
                    ? `<div class="px-1.5 py-1 bg-slate-900 border-t border-slate-800 flex items-center justify-between gap-1"><div class="text-[10px] font-semibold truncate text-white" title="${a.name}">${a.name.replace(/^scene_/i, "S").replace(/_keyframe\.png$/i, "").replace(/\.mp4$/i, "")}</div>${timeBadge}</div>`
                    : `<div class="p-2 bg-slate-900 border-t border-slate-800 space-y-1.5"><div class="flex items-center justify-between gap-1"><div class="text-[11px] font-semibold truncate text-white" title="${a.name}">${a.name}</div><div class="flex items-center gap-1 shrink-0">${timeBadge}${openLbBtn}${deleteOnlyBtn}</div></div>${pills ? `<div class="flex flex-wrap gap-1">${pills}</div>` : ""}</div>`;
                  if (a.kind === "image") {
                    return `<div class="rounded-xl overflow-hidden border border-slate-800 hover:border-indigo-400 flex flex-col ${extraCls}"><button onclick="openLightbox(${flatIdx})" class="relative block w-full ${thumbH} bg-slate-900/90 overflow-hidden flex items-center justify-center"><img aria-hidden="true" loading="lazy" src="${a.url}" class="absolute inset-0 w-full h-full object-cover blur-md opacity-30 scale-110 pointer-events-none" /><img loading="lazy" src="${a.url}" class="relative z-10 w-full h-full object-contain cursor-zoom-in" /></button>${footerBar}</div>`;
                  }
                  if (a.kind === "audio") {
                    return `<div class="rounded-xl overflow-hidden border border-slate-800 bg-slate-900/60 flex flex-col ${extraCls}"><div class="p-2.5"><audio src="${a.url}" controls class="w-full h-8"></audio></div>${footerBar}</div>`;
                  }
                  if (a.kind === "video") {
                    const posterUrl = _findPosterUrl(a.name);
                    const mediaEl = posterUrl
                      ? `<img aria-hidden="true" loading="lazy" src="${posterUrl}" class="absolute inset-0 w-full h-full object-cover blur-md opacity-30 scale-110 pointer-events-none" /><img loading="lazy" src="${posterUrl}" class="relative z-10 w-full h-full object-contain cursor-pointer" onclick="openLightbox(${flatIdx})" />`
                      : `<video preload="metadata" src="${a.url}" muted class="relative z-10 w-full h-full object-contain cursor-pointer" onclick="openLightbox(${flatIdx})"></video>`;
                    return `<div class="rounded-xl overflow-hidden border border-slate-800 hover:border-indigo-400 bg-slate-900/60 flex flex-col relative ${extraCls}"><div class="relative w-full ${thumbH} bg-slate-900/90 overflow-hidden flex items-center justify-center">${mediaEl}<button onclick="openLightbox(${flatIdx})" title="Open Full Preview" class="absolute inset-0 z-20 flex items-center justify-center bg-black/15 hover:bg-black/35 transition"><span class="${isDense ? "w-7 h-7 text-xs" : "w-9 h-9 text-sm"} rounded-full bg-black/70 text-white flex items-center justify-center shadow-lg">&#9654;</span></button></div>${footerBar}</div>`;
                  }
                  return `<div class="p-3 rounded-xl border border-slate-800 hover:border-indigo-400 flex items-center gap-2 text-xs font-semibold ${extraCls}"><a href="${a.url}" target="_blank" class="flex items-center gap-2 min-w-0"><i data-lucide="file-code" class="w-4 h-4 text-indigo-400 shrink-0"></i><span class="truncate">${a.name}</span></a></div>`;
                };

                // Group Visual Assets & Video Render artifacts inside scene-labeled bordered boxes
                // Always show ALL scenes so pending/rendering scenes display "In Progress" / "Queued" placeholders!
                if (selStage.id === "visual_assets" || selStage.id === "video_render") {
                  const sceneTitleMap = {};
                  const sceneStepStatus = {};
                  (selStage.steps || []).forEach((st) => {
                    const ms = String(st.name || "").match(/^Scene\s+(\d+)/i);
                    if (ms) sceneStepStatus[Number(ms[1])] = st.status;
                  });
                  const groups = [];
                  const groupIdx = {};
                  const ensureGroup = (key, label, sceneNum = null) => {
                    if (groupIdx[key] === undefined) {
                      groupIdx[key] = groups.length;
                      groups.push({ key, label, sceneNum, items: [] });
                    }
                    return groups[groupIdx[key]];
                  };
                  // Pre-populate all storyboard scenes in order so every scene has a stable box from start to finish
                  (wf.scenes_summary || []).forEach((sc) => {
                    const n = Number(sc.num);
                    const lbl = `Scene ${n}: ${sc.title}${sc.duration ? ` (${sc.duration}s)` : ""}`;
                    sceneTitleMap[n] = lbl;
                    ensureGroup(`scene_${n}`, lbl, n);
                  });
                  (selStage.artifacts || []).forEach((a, flatIdx) => {
                    const mScene = a.name.match(/scene_0*(\d+)/i);
                    const mMap = a.name.match(/map_\d+_to_0*(\d+)/i);
                    if (mScene) {
                      const n = Number(mScene[1]);
                      ensureGroup(`scene_${n}`, sceneTitleMap[n] || `Scene ${n}`, n).items.push({ item: a, flatIdx });
                    } else if (mMap) {
                      const n = Number(mMap[1]);
                      ensureGroup(`scene_${n}`, sceneTitleMap[n] || `Scene ${n}`, n).items.push({ item: a, flatIdx });
                    } else if (a.name.startsWith("char_") || a.name.startsWith("env_")) {
                      // Displayed inside the collapsible Cast & Environment Assets panel above — never clutter the scene grid
                      return;
                    } else if (a.name.startsWith("thumbnail")) {
                      ensureGroup("thumb", "Curiosity Thumbnail").items.push({ item: a, flatIdx });
                    } else {
                      ensureGroup("other", "Other Assets").items.push({ item: a, flatIdx });
                    }
                  });
                  const visibleGroups = groups;

                  // TABLE VIEW (Ideal for 3-hour episodes with 150-300 scenes, with clickable sorting on every column!)
                  if (state.wfViewMode === "table") {
                    const statusRank = { in_progress: 1, not_started: 2, completed: 3 };
                    const rowsData = visibleGroups.map((g) => {
                      const scText = `${g.label} ${g.items.map((x) => x.item.name).join(" ")}`;
                      const st = g.sceneNum ? (sceneStepStatus[g.sceneNum] || (g.items.length ? "completed" : "not_started")) : "completed";
                      const sumSec = g.items.reduce((acc, x) => acc + (Number(x.item.elapsed_sec) || 0), 0);
                      const cleanTitle = g.label.replace(/^Scene\s+\d+:\s*/i, "");
                      return { g, scText, st, sumSec, cleanTitle };
                    });
                    const sKey = state.wfTableSortKey || "scene";
                    const sMul = state.wfTableSortDir === "desc" ? -1 : 1;
                    rowsData.sort((a, b) => {
                      if (sKey === "scene") return ((a.g.sceneNum || 9999) - (b.g.sceneNum || 9999)) * sMul;
                      if (sKey === "title") return a.cleanTitle.localeCompare(b.cleanTitle) * sMul;
                      if (sKey === "status") return ((statusRank[a.st] || 9) - (statusRank[b.st] || 9)) * sMul;
                      if (sKey === "files") return (a.g.items.length - b.g.items.length) * sMul;
                      if (sKey === "time") return (a.sumSec - b.sumSec) * sMul;
                      return 0;
                    });
                    const sortArrow = (k) => sKey === k ? (state.wfTableSortDir === "asc" ? " ▲" : " ▼") : " ⇅";
                    const thBtn = (k, lbl, align = "left") => `<button type="button" onclick="setWfTableSort('${k}')" class="inline-flex items-center gap-0.5 hover:text-indigo-400 transition uppercase font-bold tracking-wider ${sKey === k ? "text-indigo-400" : "text-slate-400"} ${align === "right" ? "justify-end w-full" : ""}">${lbl}<span class="text-[9px] opacity-80">${sortArrow(k)}</span></button>`;
                    return `
                      <div class="overflow-x-auto">
                        <table class="w-full text-left border-collapse text-xs">
                          <thead>
                            <tr class="border-b border-slate-800 text-[10px]">
                              <th class="py-2 px-2.5 w-20">${thBtn("scene", "Scene")}</th>
                              <th class="py-2 px-2.5">${thBtn("title", "Title")}</th>
                              <th class="py-2 px-2.5 w-28">${thBtn("status", "Status")}</th>
                              <th class="py-2 px-2.5 w-24 text-right">${thBtn("files", "Files", "right")}</th>
                              <th class="py-2 px-2.5 w-28 text-right">${thBtn("time", "Time", "right")}</th>
                              <th class="py-2 px-2.5 text-right text-slate-400 uppercase font-bold tracking-wider">Actions</th>
                            </tr>
                          </thead>
                          <tbody class="divide-y divide-slate-800/60">
                            ${rowsData.map(({ g, scText, st, sumSec, cleanTitle }) => {
                              const scVis = _matchesSceneQuery(state.wfSceneFilter, g.sceneNum, scText) && (state.wfStatusTab === "all" || st === state.wfStatusTab);
                              const escScT = String(scText || "").replace(/"/g, "&quot;");
                              const stBadge = st === "completed"
                                ? `<span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-500/15 text-emerald-500">✓ Done</span>`
                                : st === "in_progress"
                                  ? `<span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-500/20 text-indigo-400 animate-pulse">⟳ Active</span>`
                                  : `<span class="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-slate-800 text-slate-400">⏳ Queued</span>`;
                              const firstIdx = g.items.length ? g.items[0].flatIdx : -1;
                              return `
                                <tr data-wf-scene-card="1" data-sc-num="${g.sceneNum || ""}" data-sc-status="${st}" data-sc-text="${escScT}" style="${scVis ? "" : "display:none"}" ${g.sceneNum ? `id="wf-scene-card-${g.sceneNum}"` : ""} class="hover:bg-slate-800/30 transition">
                                  <td class="py-2 px-2.5 font-bold text-indigo-400">${g.sceneNum ? `#${g.sceneNum}` : "-"}</td>
                                  <td class="py-2 px-2.5 font-semibold text-white truncate max-w-md">${cleanTitle}</td>
                                  <td class="py-2 px-2.5">${stBadge}</td>
                                  <td class="py-2 px-2.5 text-right text-slate-300 font-semibold">${g.items.length}</td>
                                  <td class="py-2 px-2.5 text-right font-mono text-[11px] text-emerald-500">${sumSec > 0 ? fmtSec(sumSec) : "-"}</td>
                                  <td class="py-2 px-2.5 text-right space-x-1">
                                    ${firstIdx >= 0 ? `<button onclick="openLightbox(${firstIdx})" class="px-2 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-[10px] font-bold">▶ Preview</button>` : `<span class="text-[10px] text-slate-500">Waiting</span>`}
                                  </td>
                                </tr>`;
                            }).join("")}
                          </tbody>
                        </table>
                      </div>`;
                  }

                  // DENSE FILMSTRIP WALL (30-48 tiles on a single screen!)
                  if (state.wfViewMode === "filmstrip") {
                    const flatVisible = [];
                    visibleGroups.forEach((g) => {
                      const scText = `${g.label} ${g.items.map((x) => x.item.name).join(" ")}`;
                      const st = g.sceneNum ? (sceneStepStatus[g.sceneNum] || (g.items.length ? "completed" : "not_started")) : "completed";
                      const scVis = _matchesSceneQuery(state.wfSceneFilter, g.sceneNum, scText) && (state.wfStatusTab === "all" || st === state.wfStatusTab);
                      const escScT = String(scText || "").replace(/"/g, "&quot;");
                      g.items.forEach(({ item, flatIdx }) => {
                        flatVisible.push(`<div data-wf-scene-card="1" data-sc-num="${g.sceneNum || ""}" data-sc-status="${st}" data-sc-text="${escScT}" style="${scVis ? "" : "display:none"}">${renderCard(item, flatIdx)}</div>`);
                      });
                    });
                    return flatVisible.length
                      ? `<div class="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-6 xl:grid-cols-8 gap-2">${flatVisible.join("")}</div>`
                      : `<div class="text-xs text-slate-400 py-6 text-center">No matching tiles in this filter.</div>`;
                  }

                  const anyMulti = visibleGroups.some((g) => g.items.length > 1);
                  const outerGrid = state.wfProdListCollapsed
                    ? (anyMulti ? "grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3 items-stretch" : "grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-6 gap-3 items-stretch")
                    : (anyMulti ? "grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3 items-stretch" : "grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-3 items-stretch");
                  return visibleGroups.length ? `
                    <div class="${outerGrid}">
                      ${visibleGroups.map((g) => {
                        const scText = `${g.label} ${g.items.map((x) => x.item.name).join(" ")}`;
                        const st = g.sceneNum ? (sceneStepStatus[g.sceneNum] || (g.items.length ? "completed" : "not_started")) : "completed";
                        const scVis = _matchesSceneQuery(state.wfSceneFilter, g.sceneNum, scText) && (state.wfStatusTab === "all" || st === state.wfStatusTab);
                        const escScT = String(scText || "").replace(/"/g, "&quot;");
                        const multi = g.items.length > 1;
                        const isRendering = g.items.length === 0 && (st === "in_progress" || (selStage.status === "in_progress" && g.sceneNum === (groups.find((x) => x.sceneNum && x.items.length === 0)?.sceneNum)));
                        const borderCls = isRendering ? "border-indigo-500 bg-indigo-500/5" : "border-indigo-400/40 bg-slate-900/15";
                        const _shotKind = selStage.id === "video_render" ? "video" : "image";
                        const _shotElSec = _shotKind === "video" ? (wf.active_shot?.video_elapsed_sec || 0) : (wf.active_shot?.image_elapsed_sec || 0);
                        const _shotExpSec = _shotKind === "video" ? (wf.active_shot?.video_expected_sec || 75) : (wf.active_shot?.image_expected_sec || 10);
                        const placeholderHtml = isRendering
                          ? `<div class="rounded-xl border border-indigo-500/40 bg-indigo-500/10 h-48 flex flex-col items-center justify-center gap-2 text-center p-4">
                              <div class="w-8 h-8 rounded-full border-2 border-indigo-400 border-t-transparent animate-spin"></div>
                              <div class="text-xs font-bold text-indigo-400">Rendering in progress...</div>
                              <div class="text-[10px] text-slate-400">${selStage.id === "video_render" ? "LTX-2.5 1080p on RTX 5090" : "Generating scene keyframe"}</div>
                              <div class="px-2.5 py-0.5 rounded-full bg-indigo-500/20 border border-indigo-400/40 text-[11px] font-bold text-indigo-400">
                                ⏱ <span id="wf-active-shot-elapsed" data-kind="${_shotKind}">${fmtSec(_shotElSec)}</span> / ~${fmtSec(_shotExpSec)}
                              </div>
                            </div>`
                          : `<div class="rounded-xl border border-dashed border-slate-700/70 bg-slate-900/30 h-48 flex flex-col items-center justify-center gap-1.5 text-center p-4">
                              <i data-lucide="${selStage.id === "video_render" ? "video" : "image"}" class="w-5 h-5 text-slate-500"></i>
                              <div class="text-xs font-semibold text-slate-400">Queued — Waiting</div>
                            </div>`;
                        return `
                          <fieldset data-wf-scene-card="1" data-sc-num="${g.sceneNum || ""}" data-sc-status="${st}" data-sc-text="${escScT}" style="${scVis ? "" : "display:none"}" ${g.sceneNum ? `id="wf-scene-card-${g.sceneNum}"` : ""} class="rounded-2xl border ${borderCls} px-3 pb-3 pt-2 min-w-0 transition-all duration-300">
                            <legend class="px-2 text-[11px] font-bold ${isRendering ? "text-indigo-400" : "text-indigo-500"} tracking-tight truncate max-w-full">${g.label}${multi ? ` <span class="text-[10px] font-semibold text-slate-400">(${g.items.length} shots)</span>` : ""}${isRendering ? ` <span class="text-[10px] font-semibold text-indigo-400">• In Progress</span>` : ""}</legend>
                            <div class="grid ${multi ? "grid-cols-2" : "grid-cols-1"} gap-2.5">
                              ${g.items.length ? g.items.map(({ item, flatIdx }) => renderCard(item, flatIdx)).join("") : placeholderHtml}
                            </div>
                          </fieldset>`;
                      }).join("")}
                    </div>` : `<div class="text-xs text-slate-400 py-6 text-center">No scenes match filter "${state.wfSceneFilter}".</div>`;
                }

                const rawF = (state.wfSceneFilter || "").trim().toLowerCase();
                const filteredFlat = selStage.artifacts.map((a, idx) => ({ a, idx })).filter(({ a }) => {
                  if (!rawF || selStage.id !== "tts_narration") return true;
                  const clean = rawF.replace(/^scene\s*/i, "");
                  const mN = a.name.match(/scene_0*(\d+)/i);
                  if (/^[\d,\-\s]+$/.test(clean) && mN) {
                    const n = Number(mN[1]);
                    return clean.split(",").some((p) => {
                      const t = p.trim();
                      const r = t.match(/^(\d+)\s*-\s*(\d+)$/);
                      return r ? (n >= Number(r[1]) && n <= Number(r[2])) : Number(t) === n;
                    });
                  }
                  return a.name.toLowerCase().includes(rawF);
                });
                return `
                  <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-6 gap-2.5">
                    ${filteredFlat.map(({ a, idx }) => renderCard(a, idx)).join("")}
                  </div>`;
              })() : `<div class="text-xs text-slate-400 py-4">No generated artifacts in this stage yet.</div>`}
            `}
            </div>
          </div>
        `}
      </div>
    </div>`;
}

// ============================================================================
// SCREEN 4: TIMELINE STUDIO (CapCut-Style Multi-Track Editor)
// ============================================================================
async function loadTimeline(prodId) {
  const r = await fetch(`/api/timeline/${prodId}`);
  if (r.ok) {
    state.timelineData = await r.json();
    state.selectedClipIdx = 0;
    render();
  }
}

function _getContinuousMasterUrl() {
  const finals = state.timelineData?.finals || [];
  const bgmFinal = finals.find((f) => f.name === "final_story_with_bgm.mp4");
  return (bgmFinal || finals[0])?.url || "";
}

function _isContinuousMasterMode() {
  return Boolean(_getContinuousMasterUrl() && !state.tlDirty);
}

function _highlightActiveClipInPlace(newIdx) {
  state.selectedClipIdx = newIdx;
  document.querySelectorAll("[data-tl-clip-wave]").forEach((el) => {
    const i = parseInt(el.getAttribute("data-tl-clip-wave"), 10);
    el.classList.toggle("bg-indigo-500/10", i === newIdx);
  });
  document.querySelectorAll("[data-tl-clip-strip]").forEach((el) => {
    const i = parseInt(el.getAttribute("data-tl-clip-strip"), 10);
    el.classList.toggle("border-indigo-400", i === newIdx);
    el.classList.toggle("ring-2", i === newIdx);
    el.classList.toggle("ring-inset", i === newIdx);
    el.classList.toggle("ring-indigo-400", i === newIdx);
    el.classList.toggle("border-slate-700", i !== newIdx);
  });
  const c = state.timelineData?.clips?.[newIdx];
  const hdr = document.getElementById("tl-active-clip-sub");
  if (hdr && c) {
    hdr.textContent = `Clip ${newIdx + 1}/${state.timelineData.clips.length}: ${c.label || c.name} • ${(state.timelineData.format || "").toUpperCase()} • Continuous Master`;
  }
}

function _pushTlUndo() {
  if (!state.timelineData?.clips) return;
  state.tlDirty = true;
  state.tlUndoStack.push(JSON.parse(JSON.stringify(state.timelineData.clips)));
  if (state.tlUndoStack.length > 30) state.tlUndoStack.shift();
  state.tlRedoStack = [];
}
window.tlUndo = () => {
  if (!state.tlUndoStack.length || !state.timelineData) return;
  state.tlRedoStack.push(JSON.parse(JSON.stringify(state.timelineData.clips)));
  state.timelineData.clips = state.tlUndoStack.pop();
  state.selectedClipIdx = Math.min(state.selectedClipIdx, Math.max(0, state.timelineData.clips.length - 1));
  render();
};
window.tlRedo = () => {
  if (!state.tlRedoStack.length || !state.timelineData) return;
  state.tlUndoStack.push(JSON.parse(JSON.stringify(state.timelineData.clips)));
  state.timelineData.clips = state.tlRedoStack.pop();
  state.selectedClipIdx = Math.min(state.selectedClipIdx, Math.max(0, state.timelineData.clips.length - 1));
  render();
};
window.setTlZoom = (val) => {
  state.tlZoom = Math.max(24, Math.min(140, parseInt(val, 10) || 55));
  render();
};
window.stepTlZoom = (delta) => setTlZoom((state.tlZoom || 55) + delta);

function _fmtTc(sec) {
  const s = Math.max(0, Number(sec) || 0);
  const m = Math.floor(s / 60);
  const rem = s - m * 60;
  return `${String(m).padStart(2, "0")}:${rem.toFixed(1).padStart(4, "0")}`;
}

function _getTlClipOffsets() {
  const clips = state.timelineData?.clips || [];
  let cur = 0;
  return clips.map((c, idx) => {
    const eff = Math.max(0.2, ((c.trim_end || c.duration) - (c.trim_start || 0)) / (c.speed || 1));
    const out = { idx, start: cur, end: cur + eff, eff, clip: c };
    cur += eff;
    return out;
  });
}

let _tlDragging = false;
function _scrubTimelineToClientX(clientX) {
  const track = document.getElementById("tl-ruler-tracks");
  if (!track || !state.timelineData?.clips?.length) return;
  const rect = track.getBoundingClientRect();
  const x = Math.max(0, clientX - rect.left);
  const spans = _getTlClipOffsets();
  const maxDur = spans.length ? spans[spans.length - 1].end : 10;
  const targetSec = Math.min(maxDur, Math.max(0, x / (state.tlZoom || 55)));
  state.tlPlayheadSec = targetSec;
  const hit = spans.find((s) => targetSec >= s.start && targetSec <= s.end) || spans[spans.length - 1];
  if (!hit) return;
  _syncPlayheadVisual();
  const v = document.getElementById("tl-player");
  if (_isContinuousMasterMode()) {
    // Seamless YouTube-Studio scrubbing on the single continuous master MP4 — ZERO reload, ZERO flicker!
    if (v && Number.isFinite(targetSec)) v.currentTime = Math.min(v.duration || maxDur, targetSec);
    if (state.selectedClipIdx !== hit.idx) _highlightActiveClipInPlace(hit.idx);
    return;
  }
  const localTime = Math.min(hit.clip.duration || 10, Math.max(0, (hit.clip.trim_start || 0) + (targetSec - hit.start) * (hit.clip.speed || 1)));
  if (state.selectedClipIdx !== hit.idx) {
    _highlightActiveClipInPlace(hit.idx);
    if (v) {
      const wasPlaying = !v.paused;
      v.src = hit.clip.url;
      v.onloadedmetadata = () => {
        v.currentTime = localTime;
        if (wasPlaying) v.play().catch(() => {});
      };
    }
  } else if (v) {
    v.currentTime = localTime;
  }
}

window.startTimelineScrub = (ev) => {
  if (ev.button !== 0) return;
  _tlDragging = true;
  _scrubTimelineToClientX(ev.clientX);
  const onMove = (me) => {
    if (!_tlDragging) return;
    _scrubTimelineToClientX(me.clientX);
  };
  const onUp = () => {
    if (!_tlDragging) return;
    _tlDragging = false;
    window.removeEventListener("mousemove", onMove);
    window.removeEventListener("mouseup", onUp);
    // In continuous master mode, NEVER tear down/re-render the video player on mouseup!
    if (_isContinuousMasterMode()) {
      _highlightActiveClipInPlace(state.selectedClipIdx);
      return;
    }
    render();
    setTimeout(() => {
      const spans = _getTlClipOffsets();
      const hit = spans[state.selectedClipIdx];
      const v = document.getElementById("tl-player");
      if (hit && v) {
        const lt = Math.min(hit.clip.duration || 10, Math.max(0, (hit.clip.trim_start || 0) + ((state.tlPlayheadSec || 0) - hit.start) * (hit.clip.speed || 1)));
        v.currentTime = lt;
      }
      _syncPlayheadVisual();
    }, 30);
  };
  window.addEventListener("mousemove", onMove);
  window.addEventListener("mouseup", onUp);
};
window.scrubTimelineAtEvent = (ev) => _scrubTimelineToClientX(ev.clientX);

function _syncPlayheadVisual() {
  const px = Math.round((state.tlPlayheadSec || 0) * (state.tlZoom || 55));
  const ph = document.getElementById("tl-playhead-line");
  if (ph) ph.style.left = `${px}px`;
  const tc = document.getElementById("tl-timecode-live");
  if (tc) tc.textContent = _fmtTc(state.tlPlayheadSec || 0);
  const scroller = document.getElementById("tl-tracks-scroll");
  if (scroller && state.tlSeqPlaying) {
    if (px > scroller.scrollLeft + scroller.clientWidth - 60) {
      scroller.scrollLeft = Math.max(0, px - 120);
    } else if (px < scroller.scrollLeft) {
      scroller.scrollLeft = Math.max(0, px - 40);
    }
  }
}

let _tlRafId = null;
function _startTlPlayheadRaf() {
  if (_tlRafId) cancelAnimationFrame(_tlRafId);
  const tick = () => {
    const v = document.getElementById("tl-player");
    if (!v || v.paused || state.view !== "timeline") {
      _tlRafId = null;
      return;
    }
    const spans = _getTlClipOffsets();
    if (_isContinuousMasterMode()) {
      state.tlPlayheadSec = v.currentTime || 0;
      _syncPlayheadVisual();
      const hit = spans.find((s) => state.tlPlayheadSec >= s.start && state.tlPlayheadSec <= s.end);
      if (hit && hit.idx !== state.selectedClipIdx) _highlightActiveClipInPlace(hit.idx);
      _tlRafId = requestAnimationFrame(tick);
      return;
    }
    const sp = spans[state.selectedClipIdx];
    if (sp) {
      const c = sp.clip;
      state.tlPlayheadSec = sp.start + Math.max(0, (v.currentTime - (c.trim_start || 0)) / (c.speed || 1));
      _syncPlayheadVisual();
      if (state.tlSeqPlaying && v.currentTime >= (c.trim_end || c.duration) - 0.04) {
        if (state.selectedClipIdx + 1 < state.timelineData.clips.length) {
          playTimelineSequence(state.selectedClipIdx + 1);
          return;
        } else {
          state.tlSeqPlaying = false;
          v.pause();
          render();
          return;
        }
      }
    }
    _tlRafId = requestAnimationFrame(tick);
  };
  _tlRafId = requestAnimationFrame(tick);
}

window.trimClipToPlayhead = (edge) => {
  const c = state.timelineData?.clips?.[state.selectedClipIdx];
  const v = document.getElementById("tl-player");
  if (!c || !v) return;
  const cur = Number((v.currentTime || 0).toFixed(2));
  _pushTlUndo();
  if (edge === "start") {
    c.trim_start = Math.max(0, Math.min((c.trim_end || c.duration) - 0.3, cur));
  } else {
    c.trim_end = Math.min(c.duration, Math.max((c.trim_start || 0) + 0.3, cur));
  }
  render();
};

window.uploadTimelineMedia = async (inputEl, kind) => {
  const file = inputEl?.files?.[0];
  if (!file || !state.timelineData?.id) return;
  const fd = new FormData();
  fd.append("file", file);
  fd.append("kind", kind);
  try {
    const r = await fetch(`/api/timeline-upload/${state.timelineData.id}`, { method: "POST", body: fd });
    const d = await r.json();
    if (r.ok && d.ok) {
      if (kind === "audio" && d.track) {
        state.timelineData.audio_tracks = state.timelineData.audio_tracks || [];
        state.timelineData.audio_tracks.push(d.track);
      } else if (d.clip) {
        _pushTlUndo();
        state.timelineData.clips.push(d.clip);
        state.selectedClipIdx = state.timelineData.clips.length - 1;
      }
      render();
    } else {
      alert(`Upload failed: ${d.detail || "Unknown error"}`);
    }
  } finally {
    inputEl.value = "";
  }
};

async function _drawAllTimelineWaveforms() {
  const clips = state.timelineData?.clips || [];
  if (!clips.length) return;
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) return;
  for (let idx = 0; idx < clips.length; idx++) {
    const c = clips[idx];
    const canvas = document.getElementById(`tl-wave-${idx}`);
    if (!canvas) continue;
    let peaks = state.tlWaveCache[c.url];
    if (!peaks) {
      try {
        const resp = await fetch(c.url);
        const buf = await resp.arrayBuffer();
        const actx = new AudioCtx();
        const audioBuf = await actx.decodeAudioData(buf);
        const raw = audioBuf.getChannelData(0);
        const buckets = 160;
        const step = Math.max(1, Math.floor(raw.length / buckets));
        peaks = [];
        for (let b = 0; b < buckets; b++) {
          let maxV = 0;
          const start = b * step;
          const end = Math.min(raw.length, start + step);
          for (let j = start; j < end; j += 4) {
            const av = Math.abs(raw[j]);
            if (av > maxV) maxV = av;
          }
          peaks.push(maxV);
        }
        state.tlWaveCache[c.url] = peaks;
        actx.close().catch(() => {});
      } catch {
        peaks = Array.from({ length: 80 }, (_, k) => 0.15 + 0.35 * Math.abs(Math.sin(k * 0.45)));
      }
    }
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    const barW = Math.max(2, w / peaks.length);
    const mid = h / 2;
    ctx.fillStyle = c.muted ? "#475569" : (idx === state.selectedClipIdx ? "#6366f1" : "#94a3b8");
    const shiftPx = Math.round(((c.audio_offset_ms || 0) / 1000) * (state.tlZoom || 55));
    for (let i = 0; i < peaks.length; i++) {
      const amp = Math.max(2, peaks[i] * (h * 0.88));
      const x = i * barW + shiftPx;
      if (x + barW < 0 || x > w) continue;
      ctx.fillRect(x, mid - amp / 2, Math.max(1.5, barW - 1), amp);
    }
  }
}

window.searchTimelineProds = (q) => { state.timelineSearch = q.toLowerCase(); render(); };
window.pickTimelineProd = (id) => { state.timelineProdId = id; state.tlSeqPlaying = false; state.tlDirty = false; state.tlUndoStack = []; state.tlRedoStack = []; state.tlPlayheadSec = 0; loadTimeline(id); };
window.selectTimelineClip = (idx) => {
  state.selectedClipIdx = idx;
  state.tlSeqPlaying = false;
  const spans = _getTlClipOffsets();
  if (spans[idx]) state.tlPlayheadSec = spans[idx].start;
  render();
};
window.moveClip = (idx, dir) => {
  const clips = state.timelineData?.clips;
  if (!clips) return;
  const nxt = idx + dir;
  if (nxt < 0 || nxt >= clips.length) return;
  _pushTlUndo();
  [clips[idx], clips[nxt]] = [clips[nxt], clips[idx]];
  state.selectedClipIdx = nxt;
  render();
};
window.duplicateClip = (idx) => {
  const clips = state.timelineData?.clips;
  if (!clips || !clips[idx]) return;
  _pushTlUndo();
  const copy = { ...clips[idx], id: `clip_${Date.now()}` };
  clips.splice(idx + 1, 0, copy);
  state.selectedClipIdx = idx + 1;
  render();
};
window.splitClipAtPlayhead = () => {
  const clips = state.timelineData?.clips;
  const idx = state.selectedClipIdx;
  const c = clips?.[idx];
  const vid = document.getElementById("tl-player");
  if (!c || !vid) return;
  _pushTlUndo();
  const cur = Number(vid.currentTime || 0);
  const splitPt = Math.max(c.trim_start + 0.3, Math.min(c.trim_end - 0.3, cur > c.trim_start + 0.25 && cur < c.trim_end - 0.25 ? cur : (c.trim_start + c.trim_end) / 2));
  const left = { ...c, trim_end: Number(splitPt.toFixed(2)) };
  const right = { ...c, id: `clip_${Date.now()}`, trim_start: Number(splitPt.toFixed(2)) };
  clips.splice(idx, 1, left, right);
  state.selectedClipIdx = idx + 1;
  render();
};
window.toggleClipMute = (idx) => {
  const c = state.timelineData?.clips?.[idx];
  if (!c) return;
  _pushTlUndo();
  c.muted = !c.muted;
  render();
};
window.deleteClip = (idx) => {
  const clips = state.timelineData?.clips;
  if (!clips || clips.length <= 1) return;
  _pushTlUndo();
  clips.splice(idx, 1);
  state.selectedClipIdx = Math.max(0, idx - 1);
  render();
};
window.updateClipProp = (prop, val) => {
  const c = state.timelineData?.clips?.[state.selectedClipIdx];
  if (!c) return;
  if (prop === "overlay_text") c[prop] = String(val || "");
  else if (prop === "audio_offset_ms") {
    c[prop] = parseInt(val, 10) || 0;
    const lbl = document.getElementById("tl-offset-readout");
    if (lbl) lbl.textContent = `${c[prop] > 0 ? "+" : ""}${c[prop]} ms`;
    _drawAllTimelineWaveforms();
  } else {
    _pushTlUndo();
    c[prop] = parseFloat(val);
  }
};
window.playTimelineSequence = (startIdx = 0) => {
  const clips = state.timelineData?.clips;
  if (!clips?.length) return;
  if (_isContinuousMasterMode()) {
    const v = document.getElementById("tl-player");
    if (v) {
      state.tlSeqPlaying = true;
      if (startIdx === 0 && v.currentTime >= (v.duration || 1) - 0.2) v.currentTime = 0;
      v.play().then(() => _startTlPlayheadRaf()).catch(() => {});
    }
    return;
  }
  state.tlSeqPlaying = true;
  state.selectedClipIdx = Math.max(0, Math.min(clips.length - 1, startIdx));
  render();
  setTimeout(() => {
    const v = document.getElementById("tl-player");
    const c = state.timelineData?.clips?.[state.selectedClipIdx];
    if (!v || !c) return;
    v.currentTime = c.trim_start || 0;
    v.playbackRate = c.speed || 1.0;
    v.muted = Boolean(c.muted);
    v.play().then(() => _startTlPlayheadRaf()).catch(() => {});
    v.ontimeupdate = () => {
      const spans = _getTlClipOffsets();
      const sp = spans[state.selectedClipIdx];
      if (sp) {
        state.tlPlayheadSec = sp.start + Math.max(0, (v.currentTime - (c.trim_start || 0)) / (c.speed || 1));
        _syncPlayheadVisual();
      }
      if (!state.tlSeqPlaying) return;
      if (v.currentTime >= (c.trim_end || c.duration) - 0.05) {
        if (state.selectedClipIdx + 1 < state.timelineData.clips.length) {
          playTimelineSequence(state.selectedClipIdx + 1);
        } else {
          state.tlSeqPlaying = false;
          v.pause();
          render();
        }
      }
    };
    v.onended = () => {
      if (!state.tlSeqPlaying) return;
      if (state.selectedClipIdx + 1 < state.timelineData.clips.length) {
        playTimelineSequence(state.selectedClipIdx + 1);
      } else {
        state.tlSeqPlaying = false;
        render();
      }
    };
  }, 60);
};
window.stopTimelineSequence = () => {
  state.tlSeqPlaying = false;
  const v = document.getElementById("tl-player");
  if (v) v.pause();
  render();
};

window.exportTimeline = async () => {
  if (!state.timelineData || state.exporting) return;
  state.exporting = true;
  render();
  try {
    const bgmFile = document.getElementById("tl-bgm-select")?.value || "";
    const bgmVol = parseFloat(document.getElementById("tl-bgm-vol")?.value || "0.12");
    const outName = document.getElementById("tl-out-name")?.value || "final_story_edited.mp4";
    const r = await fetch(`/api/timeline/${state.timelineData.id}/export`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clips: state.timelineData.clips, bgm_file: bgmFile, bgm_volume: bgmVol, output_name: outName }),
    });
    const res = await r.json();
    if (res.ok) {
      await loadTimeline(state.timelineData.id);
      alert(`Exported cleanly: ${res.file}`);
    } else {
      alert(`Export failed: ${res.detail || "Unknown error"}`);
    }
  } finally {
    state.exporting = false;
    render();
  }
};

function renderTimeline() {
  const allProds = state.dashboard?.productions || [];
  const filtered = allProds.filter((p) => p.title.toLowerCase().includes(state.timelineSearch) || p.id.toLowerCase().includes(state.timelineSearch));
  const tl = state.timelineData;
  const selClip = tl?.clips?.[state.selectedClipIdx];
  const bgms = (tl?.audio_tracks || []).filter((a) => a.kind === "bgm" || a.kind === "song");
  const voices = (tl?.audio_tracks || []).filter((a) => a.kind === "narration" || a.kind === "dialogue");
  const totalEditedDur = (tl?.clips || []).reduce((acc, c) => acc + Math.max(0.2, ((c.trim_end || c.duration) - (c.trim_start || 0)) / (c.speed || 1)), 0);

  return `
    <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <!-- Left Production Search Sidebar -->
      <div class="lg:col-span-2 glass rounded-2xl p-3 flex flex-col gap-2.5 max-h-[88vh]">
        <div class="text-sm font-bold text-white flex items-center gap-2"><i data-lucide="folder-search" class="w-4 h-4 text-indigo-400"></i> Productions</div>
        <input value="${state.timelineSearch}" oninput="searchTimelineProds(this.value)" placeholder="${t("search_production")}" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500" />
        <div class="flex-1 overflow-y-auto space-y-1.5 pr-1">
          ${filtered.map((p) => `
            <button onclick="pickTimelineProd('${p.id}')" class="w-full text-left p-2 rounded-xl border transition flex items-center gap-2 ${state.timelineProdId === p.id ? "bg-indigo-600/25 border-indigo-400" : "bg-slate-900/60 border-slate-800 hover:border-slate-700"}">
              ${p.thumbnail_url ? `<img src="${p.thumbnail_url}" class="w-9 h-9 rounded-lg object-cover shrink-0" />` : `<div class="w-9 h-9 rounded-lg bg-slate-800 shrink-0"></div>`}
              <div class="min-w-0">
                <div class="text-xs font-semibold text-white truncate">${p.title}</div>
                <div class="text-[10px] text-slate-400">${p.rendered_scenes} scenes • ${p.languages.join(", ")}</div>
              </div>
            </button>`).join("")}
        </div>
      </div>

      <!-- Right CapCut-Style Workspace -->
      <div class="lg:col-span-10 space-y-3">
        ${!tl ? `<div class="glass rounded-2xl p-16 text-center text-slate-400">Select a production on the left to open its multi-track Timeline Studio.</div>` : `
          <!-- Preview + Inspector Row -->
          <div class="grid grid-cols-1 md:grid-cols-12 gap-4">
            <div class="md:col-span-7 glass rounded-2xl p-4 flex flex-col items-center justify-between bg-slate-950/70 gap-3">
              <div class="w-full flex flex-wrap items-center justify-between gap-2">
                <div class="min-w-0">
                  <div class="text-xs font-extrabold text-white truncate">${tl.title}</div>
                  <div id="tl-active-clip-sub" class="text-[10px] text-indigo-400">${selClip ? `Clip ${state.selectedClipIdx + 1}/${tl.clips.length}: ${selClip.label || selClip.name}` : "Preview"} • ${tl.format.toUpperCase()} • ${totalEditedDur.toFixed(1)}s${_isContinuousMasterMode() ? " • Continuous Master" : " • Edited Sequence"}</div>
                </div>
                <div class="flex items-center gap-1.5">
                  ${state.tlSeqPlaying
                    ? `<button onclick="stopTimelineSequence()" class="px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold">⏹ Stop Sequence</button>`
                    : `<button onclick="playTimelineSequence(0)" class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold">▶ Play Full Sequence</button>`}
                  <button onclick="splitClipAtPlayhead()" title="Split selected clip at current video playhead" class="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold">✂️ Split</button>
                </div>
              </div>
              <div class="relative w-full flex items-center justify-center bg-black rounded-xl overflow-hidden min-h-[260px]">
                <video id="tl-player" src="${_isContinuousMasterMode() ? _getContinuousMasterUrl() : (selClip ? selClip.url : (tl.finals[0]?.url || ""))}" controls class="max-h-[360px] max-w-full bg-black"></video>
                ${selClip?.overlay_text ? `<div class="pointer-events-none absolute bottom-10 left-4 right-4 px-3 py-1.5 rounded-lg bg-black/70 text-white text-center text-xs font-bold">${selClip.overlay_text}</div>` : ""}
              </div>
              ${tl.finals?.length ? `
                <div class="w-full flex flex-wrap items-center gap-1.5 pt-1 border-t border-slate-800/80">
                  <span class="text-[10px] font-bold uppercase text-slate-400">Exported Finals:</span>
                  ${tl.finals.map((f) => `<a href="${f.url}" target="_blank" class="px-2 py-0.5 rounded-md bg-emerald-500/15 border border-emerald-500/30 text-emerald-400 text-[10px] font-semibold hover:bg-emerald-500/25">🎬 ${f.name} (${f.duration}s)</a>`).join("")}
                </div>` : ""}
            </div>

            <!-- Clip & Export Inspector -->
            <div class="md:col-span-5 glass rounded-2xl p-4 space-y-3.5">
              <div class="flex items-center justify-between">
                <div class="text-xs font-extrabold uppercase tracking-wider text-indigo-400">Clip Inspector</div>
                ${selClip ? `<span class="text-[10px] text-slate-400">Clip ${state.selectedClipIdx + 1} of ${tl.clips.length}</span>` : ""}
              </div>
              ${selClip ? `
                <div class="space-y-2.5 text-xs">
                  <div class="font-bold text-white truncate">${selClip.label || selClip.name}</div>
                  <div class="grid grid-cols-2 gap-2">
                    <div>
                      <label class="text-[10px] text-slate-400 block mb-0.5">Trim Start (s)</label>
                      <input type="number" step="0.1" min="0" max="${selClip.duration}" value="${selClip.trim_start}" onchange="updateClipProp('trim_start', this.value); render();" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1 text-white" />
                    </div>
                    <div>
                      <label class="text-[10px] text-slate-400 block mb-0.5">Trim End (s)</label>
                      <input type="number" step="0.1" min="0.2" max="${selClip.duration}" value="${selClip.trim_end}" onchange="updateClipProp('trim_end', this.value); render();" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1 text-white" />
                    </div>
                  </div>
                  <div class="p-2.5 rounded-xl bg-slate-900/70 border border-slate-800 space-y-1">
                    <div class="flex items-center justify-between text-[11px]">
                      <span class="font-semibold text-indigo-300">🎯 Lip-Sync Audio Offset</span>
                      <span id="tl-offset-readout" class="font-mono font-bold text-white">${(selClip.audio_offset_ms || 0) > 0 ? "+" : ""}${selClip.audio_offset_ms || 0} ms</span>
                    </div>
                    <input type="range" min="-500" max="500" step="20" value="${selClip.audio_offset_ms || 0}" oninput="updateClipProp('audio_offset_ms', this.value)" class="w-full accent-indigo-500" />
                    <div class="flex justify-between text-[9px] text-slate-500"><span>-500ms (Earlier)</span><span>0ms</span><span>+500ms (Later)</span></div>
                  </div>
                  <div class="grid grid-cols-2 gap-2">
                    <div>
                      <label class="text-[10px] text-slate-400 block mb-0.5">Speed (0.5x – 2.0x)</label>
                      <input type="number" step="0.05" min="0.5" max="2.0" value="${selClip.speed}" onchange="updateClipProp('speed', this.value); render();" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1 text-white" />
                    </div>
                    <div>
                      <label class="text-[10px] text-slate-400 block mb-0.5">Clip Volume (0 – 2)</label>
                      <input type="number" step="0.1" min="0" max="2" value="${selClip.volume}" onchange="updateClipProp('volume', this.value)" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1 text-white" />
                    </div>
                  </div>
                  <div>
                    <label class="text-[10px] text-slate-400 block mb-0.5">📝 Text Overlay / Lower-Third (Optional)</label>
                    <input type="text" value="${String(selClip.overlay_text || "").replace(/"/g, "&quot;")}" oninput="updateClipProp('overlay_text', this.value)" placeholder="e.g. Hyderabad Arena • Live" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1 text-white" />
                  </div>
                  <div class="grid grid-cols-5 gap-1.5 pt-1">
                    <button onclick="moveClip(${state.selectedClipIdx}, -1)" title="Move Left" class="py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 font-bold text-white">&larr;</button>
                    <button onclick="moveClip(${state.selectedClipIdx}, 1)" title="Move Right" class="py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 font-bold text-white">&rarr;</button>
                    <button onclick="toggleClipMute(${state.selectedClipIdx})" title="Mute/Unmute Clip" class="py-1.5 rounded-lg ${selClip.muted ? "bg-amber-600 text-white" : "bg-slate-800 hover:bg-slate-700 text-slate-200"} font-bold">${selClip.muted ? "🔇" : "🔊"}</button>
                    <button onclick="duplicateClip(${state.selectedClipIdx})" title="Duplicate Clip" class="py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 font-bold">📄</button>
                    <button onclick="deleteClip(${state.selectedClipIdx})" title="Delete Clip" class="py-1.5 rounded-lg bg-rose-500/20 text-rose-400 hover:bg-rose-500/30 font-bold">🗑</button>
                  </div>
                </div>` : ""}

              <div class="border-t border-slate-800 pt-3 space-y-2 text-xs">
                <div class="font-bold uppercase tracking-wider text-amber-400 text-[11px]">Audio Mix &amp; Frame-Accurate Export</div>
                <div class="grid grid-cols-2 gap-2">
                  <div>
                    <label class="text-[10px] text-slate-400 block mb-0.5">Background Music</label>
                    <select id="tl-bgm-select" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2 py-1 text-white">
                      <option value="">No Extra BGM</option>
                      ${bgms.map((b) => `<option value="${b.name}" selected>${b.name}</option>`).join("")}
                    </select>
                  </div>
                  <div>
                    <label class="text-[10px] text-slate-400 block mb-0.5">BGM Volume</label>
                    <input id="tl-bgm-vol" type="range" min="0" max="0.5" step="0.02" value="0.10" class="w-full accent-indigo-500 mt-1.5" />
                  </div>
                </div>
                <input id="tl-out-name" value="final_story_edited.mp4" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1 text-white" />
                <button onclick="exportTimeline()" ${state.exporting ? "disabled" : ""} class="w-full py-2 rounded-xl lumina-grad font-bold text-white shadow-lg flex items-center justify-center gap-2">
                  <i data-lucide="download" class="w-4 h-4"></i> ${state.exporting ? "Exporting A/V-Locked MP4..." : t("export_mp4")}
                </button>
              </div>
            </div>
          </div>

          <!-- YouTube / CapCut-Style NLE Timeline (Timecode Ruler + Live Playhead + Audio Waveform + Continuous Filmstrip) -->
          ${(() => {
            const pps = state.tlZoom || 55;
            const spans = _getTlClipOffsets();
            const totalW = Math.max(680, Math.round(totalEditedDur * pps) + 24);
            const tickStep = pps >= 75 ? 1 : (pps >= 40 ? 2 : 5);
            const ticks = [];
            for (let s = 0; s <= Math.ceil(totalEditedDur); s += tickStep) {
              ticks.push({ s, left: Math.round(s * pps), lbl: `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}` });
            }
            const phLeft = Math.round((state.tlPlayheadSec || 0) * pps);
            setTimeout(() => {
              _drawAllTimelineWaveforms();
              const v = document.getElementById("tl-player");
              if (v && !v._tlBound) {
                v._tlBound = true;
                v.addEventListener("play", () => {
                  state.tlSeqPlaying = true;
                  _startTlPlayheadRaf();
                });
                v.addEventListener("pause", () => {
                  if (!v.ended) state.tlSeqPlaying = false;
                });
                v.addEventListener("ended", () => {
                  if (_isContinuousMasterMode()) {
                    state.tlSeqPlaying = false;
                    return;
                  }
                  if (state.selectedClipIdx + 1 < (state.timelineData?.clips?.length || 0)) {
                    playTimelineSequence(state.selectedClipIdx + 1);
                  } else {
                    state.tlSeqPlaying = false;
                    render();
                  }
                });
                v.addEventListener("timeupdate", () => {
                  if (_isContinuousMasterMode()) {
                    state.tlPlayheadSec = v.currentTime || 0;
                    _syncPlayheadVisual();
                    return;
                  }
                  const sp2 = _getTlClipOffsets()[state.selectedClipIdx];
                  if (sp2 && !state.tlSeqPlaying) {
                    state.tlPlayheadSec = sp2.start + Math.max(0, (v.currentTime - (sp2.clip.trim_start || 0)) / (sp2.clip.speed || 1));
                    _syncPlayheadVisual();
                  }
                });
              }
            }, 30);
            return `
            <div class="glass rounded-2xl p-3.5 space-y-2.5">
              <!-- NLE Toolbar: Play All, Timecode, Trim/Split/Cut, Add Clip, Add Sound, Undo/Redo, Zoom -->
              <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-slate-800/80">
                <div class="flex flex-wrap items-center gap-1.5">
                  ${state.tlSeqPlaying
                    ? `<button onclick="stopTimelineSequence()" class="px-3 py-1 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold">⏸ Pause</button>`
                    : `<button onclick="playTimelineSequence(0)" class="px-3 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold">▶ Play All</button>`}
                  <span id="tl-timecode-live" class="px-2 py-1 rounded-lg bg-slate-900 border border-slate-700 font-mono text-xs font-bold text-white">${_fmtTc(state.tlPlayheadSec || 0)}</span>
                  <span class="text-[11px] text-slate-400 mr-1">/ ${_fmtTc(totalEditedDur)}</span>
                  <button onclick="splitClipAtPlayhead()" title="Split clip at current playhead" class="px-2 py-1 rounded-lg bg-slate-900 border border-slate-700 text-xs font-semibold text-slate-200 hover:bg-slate-800">✂️ Split</button>
                  <button onclick="trimClipToPlayhead('start')" title="Trim clip start to current playhead" class="px-2 py-1 rounded-lg bg-slate-900 border border-slate-700 text-xs font-semibold text-slate-200 hover:bg-slate-800">◧ Trim In</button>
                  <button onclick="trimClipToPlayhead('end')" title="Trim clip end to current playhead" class="px-2 py-1 rounded-lg bg-slate-900 border border-slate-700 text-xs font-semibold text-slate-200 hover:bg-slate-800">◨ Trim Out</button>
                  <button onclick="deleteClip(${state.selectedClipIdx})" title="Cut / remove selected clip" class="px-2 py-1 rounded-lg bg-rose-500/15 border border-rose-500/30 text-xs font-semibold text-rose-400 hover:bg-rose-500/25">🗑 Cut</button>
                  <label class="px-2 py-1 rounded-lg bg-emerald-500/15 border border-emerald-500/30 text-xs font-semibold text-emerald-400 hover:bg-emerald-500/25 cursor-pointer">
                    + Add Clip<input type="file" accept="video/mp4,video/webm,video/quicktime" onchange="uploadTimelineMedia(this, 'clip')" class="hidden" />
                  </label>
                  <label class="px-2 py-1 rounded-lg bg-violet-500/15 border border-violet-500/30 text-xs font-semibold text-violet-300 hover:bg-violet-500/25 cursor-pointer">
                    + Add Sound<input type="file" accept="audio/mpeg,audio/wav,audio/mp3,audio/*" onchange="uploadTimelineMedia(this, 'audio')" class="hidden" />
                  </label>
                  <button onclick="tlUndo()" ${state.tlUndoStack.length ? "" : "disabled"} class="px-2 py-1 rounded-lg bg-slate-900 border border-slate-700 text-xs font-semibold text-slate-200 hover:bg-slate-800 disabled:opacity-40">↩</button>
                  <button onclick="tlRedo()" ${state.tlRedoStack.length ? "" : "disabled"} class="px-2 py-1 rounded-lg bg-slate-900 border border-slate-700 text-xs font-semibold text-slate-200 hover:bg-slate-800 disabled:opacity-40">↪</button>
                </div>
                <div class="flex items-center gap-1.5 text-xs text-slate-400">
                  <button onclick="stepTlZoom(-15)" class="w-6 h-6 rounded-md bg-slate-900 border border-slate-700 hover:bg-slate-800 text-white font-bold">−</button>
                  <input type="range" min="24" max="140" step="5" value="${pps}" oninput="setTlZoom(this.value)" class="w-24 accent-indigo-500" />
                  <button onclick="stepTlZoom(15)" class="w-6 h-6 rounded-md bg-slate-900 border border-slate-700 hover:bg-slate-800 text-white font-bold">+</button>
                </div>
              </div>

              <!-- Multi-Track Scrollable NLE Surface -->
              <div class="flex rounded-xl border border-slate-800/90 bg-slate-950/80 overflow-hidden">
                <!-- Left Track Icons Column -->
                <div class="w-11 shrink-0 border-r border-slate-800 bg-slate-900/70 flex flex-col">
                  <div class="h-7 border-b border-slate-800"></div>
                  <div class="h-14 border-b border-slate-800 flex items-center justify-center text-indigo-400" title="Audio Waveform Track"><i data-lucide="music" class="w-4 h-4"></i></div>
                  <div class="h-16 flex items-center justify-center text-emerald-400" title="Video Filmstrip Track"><i data-lucide="video" class="w-4 h-4"></i></div>
                </div>
                <!-- Right Time-Scaled Tracks -->
                <div id="tl-tracks-scroll" class="flex-1 overflow-x-auto">
                  <div id="tl-ruler-tracks" onmousedown="startTimelineScrub(event)" style="width:${totalW}px" class="relative select-none cursor-ew-resize">
                    <!-- Vertical Playhead Line -->
                    <div id="tl-playhead-line" style="left:${phLeft}px" class="pointer-events-none absolute top-0 bottom-0 z-30 w-0.5 bg-indigo-500 shadow-[0_0_8px_rgba(99,102,241,0.9)]">
                      <div class="w-3 h-3 -ml-[5px] rounded-full bg-indigo-500 border-2 border-white shadow -mt-1"></div>
                    </div>

                    <!-- Timecode Ruler -->
                    <div class="h-7 border-b border-slate-800 relative bg-slate-900/50">
                      ${ticks.map((tk) => `
                        <div style="left:${tk.left}px" class="absolute top-0 bottom-0 border-l border-slate-700/70 pl-1 text-[10px] font-mono text-slate-400 leading-7">${tk.lbl}</div>
                      `).join("")}
                    </div>

                    <!-- Track 1: Real Audio Waveform Row -->
                    <div class="h-14 border-b border-slate-800 flex items-center bg-slate-950/60">
                      ${spans.map((sp) => {
                        const w = Math.max(24, Math.round(sp.eff * pps));
                        return `
                        <div data-tl-clip-wave="${sp.idx}" style="width:${w}px" class="h-full shrink-0 border-r border-slate-800/90 relative overflow-hidden ${sp.idx === state.selectedClipIdx ? "bg-indigo-500/10" : ""}">
                          <canvas id="tl-wave-${sp.idx}" width="${w}" height="52" class="w-full h-full block"></canvas>
                          ${sp.clip.audio_offset_ms ? `<span class="absolute top-0.5 right-1 px-1 rounded bg-indigo-600/80 text-white text-[9px] font-mono">${sp.clip.audio_offset_ms > 0 ? "+" : ""}${sp.clip.audio_offset_ms}ms</span>` : ""}
                        </div>`;
                      }).join("")}
                    </div>

                    <!-- Track 2: Continuous Video Filmstrip Row -->
                    <div class="h-16 flex items-center bg-black">
                      ${spans.map((sp) => {
                        const w = Math.max(24, Math.round(sp.eff * pps));
                        const stripBg = sp.clip.filmstrip_url || sp.clip.thumb_url || "";
                        return `
                        <div data-tl-clip-strip="${sp.idx}" style="width:${w}px; ${stripBg ? `background-image:url('${stripBg}'); background-size:auto 100%; background-repeat:repeat-x;` : ""}" class="h-full shrink-0 border-r-2 relative overflow-hidden transition ${
                          sp.idx === state.selectedClipIdx
                            ? "border-indigo-400 ring-2 ring-inset ring-indigo-400"
                            : "border-slate-700 opacity-90 hover:opacity-100"
                        }">
                          <div class="absolute top-0.5 left-1 px-1.5 py-0.5 rounded bg-black/75 text-white text-[9px] font-bold truncate max-w-[90%]">#${sp.idx + 1} ${sp.clip.label || sp.clip.name}</div>
                          <div class="absolute bottom-0.5 right-1 px-1 rounded bg-black/75 text-white text-[9px] font-mono">${sp.eff.toFixed(1)}s</div>
                          ${sp.clip.muted ? `<span class="absolute bottom-0.5 left-1 px-1 rounded bg-amber-600 text-white text-[9px]">🔇</span>` : ""}
                          ${sp.clip.overlay_text ? `<span class="absolute top-0.5 right-1 px-1 rounded bg-emerald-600 text-white text-[9px] font-bold">T</span>` : ""}
                        </div>`;
                      }).join("")}
                    </div>
                  </div>
                </div>
              </div>

              <!-- Individual Audio Track Chips (Voice & BGM) -->
              ${(voices.length || bgms.length) ? `
                <div class="flex flex-wrap items-center gap-2 pt-1">
                  ${voices.map((n) => `<div class="px-2 py-1 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-[10px] text-emerald-300 flex items-center gap-1.5"><span>🎙 ${n.name} (${n.duration}s)</span><audio controls src="${n.url}" class="h-5 w-28"></audio></div>`).join("")}
                  ${bgms.map((b) => `<div class="px-2 py-1 rounded-lg bg-violet-500/10 border border-violet-500/30 text-[10px] text-violet-300 flex items-center gap-1.5"><span>🎵 ${b.name} (${b.duration}s)</span><audio controls src="${b.url}" class="h-5 w-32"></audio></div>`).join("")}
                </div>` : ""}
            </div>`;
          })()}
        `}
      </div>
    </div>`;
}

async function loadInfraStatus() {
  try {
    const r = await fetch("/api/infra/status");
    if (r.ok) {
      state.infraData = await r.json();
    } else {
      state.infraData = { error: `Backend returned HTTP ${r.status} — please restart launch_studio.bat to load the latest API.` };
    }
  } catch (e) {
    state.infraData = { error: `Could not reach backend (${e.message}).` };
  }
  if (state.view === "status") render();
}

window.refreshInfraStatus = () => loadInfraStatus();
window.cancelGpuJob = async () => {
  await fetch("/api/infra/cancel-gpu", { method: "POST" });
  await loadInfraStatus();
};

function renderStatus() {
  const inf = state.infraData;
  if (!inf) return `<div class="glass rounded-2xl p-12 text-center text-slate-400">Checking Vast.ai instances, GPU telemetry, and API services...</div>`;
  if (inf.error) return `<div class="glass rounded-2xl p-8 text-center space-y-3"><div class="text-sm font-bold text-rose-500">${inf.error}</div><button onclick="refreshInfraStatus()" class="px-4 py-2 rounded-xl lumina-grad text-xs font-bold text-white">Retry</button></div>`;
  const pill = (st) => {
    if (st === "healthy" || st === "running") return `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-emerald-500/15 text-emerald-500 border border-emerald-500/30 uppercase">${st}</span>`;
    if (st === "degraded") return `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-500/15 text-amber-500 border border-amber-500/30 uppercase">${st}</span>`;
    return `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-rose-500/15 text-rose-500 border border-rose-500/30 uppercase">${st}</span>`;
  };
  const g = inf.gpu || {};
  const vramPct = g.available ? Math.round((g.vram_used_mb / Math.max(1, g.vram_total_mb)) * 100) : 0;

  return `
    <div class="space-y-6">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div class="flex items-center gap-3">
            <h1 class="text-2xl font-extrabold text-white">Infrastructure & API Status</h1>
            ${pill(inf.overall === "operational" ? "healthy" : "degraded")}
          </div>
          <p class="text-xs text-slate-400 mt-1">Last checked: ${inf.checked_at}</p>
        </div>
        <div class="flex items-center gap-2.5">
          <button onclick="cancelGpuJob()" class="px-3.5 py-2 rounded-xl bg-rose-500/15 text-rose-500 border border-rose-500/30 text-xs font-bold hover:bg-rose-500/25">Cancel GPU Job</button>
          <button onclick="refreshInfraStatus()" class="px-4 py-2 rounded-xl lumina-grad text-xs font-bold text-white flex items-center gap-1.5"><i data-lucide="refresh-cw" class="w-3.5 h-3.5"></i> Refresh</button>
        </div>
      </div>

      <!-- Live GPU Telemetry Card -->
      <div class="glass rounded-2xl p-5">
        <div class="text-xs font-bold uppercase tracking-wider text-slate-400 mb-3 flex items-center gap-2"><i data-lucide="cpu" class="w-4 h-4 text-indigo-400"></i> Live GPU Telemetry</div>
        ${g.available ? `
          <div class="grid grid-cols-2 sm:grid-cols-5 gap-4">
            <div><div class="text-[11px] text-slate-400">GPU Model</div><div class="text-sm font-bold text-white mt-0.5">${g.name}</div></div>
            <div><div class="text-[11px] text-slate-400">Utilization</div><div class="text-lg font-extrabold text-indigo-400">${g.util_pct}%</div></div>
            <div><div class="text-[11px] text-slate-400">VRAM Usage</div><div class="text-sm font-bold text-white">${Math.round(g.vram_used_mb)} / ${Math.round(g.vram_total_mb)} MiB (${vramPct}%)</div></div>
            <div><div class="text-[11px] text-slate-400">Temperature</div><div class="text-lg font-extrabold text-amber-400">${g.temp_c}°C</div></div>
            <div><div class="text-[11px] text-slate-400">Power Draw</div><div class="text-lg font-extrabold text-emerald-400">${g.power_w} W</div></div>
          </div>` : `<div class="text-xs text-slate-400">No active GPU SSH telemetry detected right now.</div>`}
      </div>

      <!-- Services & External APIs Grid -->
      <div class="glass rounded-2xl p-5">
        <div class="text-xs font-bold uppercase tracking-wider text-slate-400 mb-3">Services & External APIs</div>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          ${(inf.services || []).map((s) => `
            <div class="p-3.5 rounded-xl bg-slate-900/70 border border-slate-800/80 flex items-center justify-between gap-3">
              <div class="min-w-0">
                <div class="text-xs font-bold text-white truncate">${s.name}</div>
                <div class="text-[11px] text-slate-400 truncate mt-0.5">${s.detail}</div>
              </div>
              <div class="flex items-center gap-2 shrink-0">
                ${s.latency_ms > 0 ? `<span class="text-[10px] text-slate-400">${s.latency_ms}ms</span>` : ""}
                ${pill(s.status)}
              </div>
            </div>`).join("")}
        </div>
      </div>

      <!-- Vast.ai Tracked Instances Table -->
      <div class="glass rounded-2xl p-5">
        <div class="text-xs font-bold uppercase tracking-wider text-slate-400 mb-3">Vast.ai Cloud GPU Instances</div>
        ${(inf.instances || []).length ? `
          <div class="overflow-x-auto">
            <table class="w-full text-left text-xs">
              <thead><tr class="text-slate-400 border-b border-slate-800"><th class="py-2 pr-3">ID</th><th class="py-2 pr-3">Env</th><th class="py-2 pr-3">GPU</th><th class="py-2 pr-3">Status</th><th class="py-2 pr-3">Public Endpoint</th><th class="py-2 pr-3">Rate</th><th class="py-2">Location</th></tr></thead>
              <tbody>
                ${inf.instances.map((i) => `
                  <tr class="border-b border-slate-800/50">
                    <td class="py-2.5 pr-3 font-mono font-semibold text-white">${i.id}</td>
                    <td class="py-2.5 pr-3 uppercase">${i.env}</td>
                    <td class="py-2.5 pr-3 font-semibold text-white">${i.gpu_name}</td>
                    <td class="py-2.5 pr-3">${pill(i.status)}</td>
                    <td class="py-2.5 pr-3 font-mono text-slate-400">${i.public_ip ? `${i.public_ip}:${i.api_port}` : "—"}</td>
                    <td class="py-2.5 pr-3 font-semibold text-emerald-400">$${i.dph_total}/hr</td>
                    <td class="py-2.5 text-slate-400">${i.location || "—"}</td>
                  </tr>`).join("")}
              </tbody>
            </table>
          </div>` : `<div class="text-xs text-slate-400">No tracked Vast.ai instances in state file.</div>`}
      </div>
    </div>`;
}

window.onPubArtifactChange = (fname) => {
  state.pubSelectedArtifact = fname;
  render();
};

window.publishSelectedArtifact = async (prodId) => {
  const artifact = document.getElementById("pub-artifact-select")?.value;
  const channel_ids = Array.from(document.querySelectorAll(".pub-ch-cb:checked")).map((el) => el.value);
  if (!artifact || !channel_ids.length) {
    alert("Select a final video artifact and at least one connected channel.");
    return;
  }
  const btn = document.getElementById("pub-submit-btn");
  if (btn) { btn.disabled = true; btn.textContent = "Uploading to Channel..."; }
  try {
    if (Array.isArray(state.createRefMaterials) && state.createRefMaterials.length > 0) {
    const refBlocks = state.createRefMaterials.map((rm, idx) => {
      const hdr = `[SOURCE ${idx + 1} (${String(rm.source_type || "ref").toUpperCase()}): ${rm.label}]`;
      return `${hdr}\n${String(rm.text || "").slice(0, 4500)}`;
    }).join("\n\n");
    finalTheme = `${finalTheme ? finalTheme + "\n\n" : ""}REFERENCE MATERIAL (use these facts, talking points, and context accurately):\n${refBlocks}`;
  }
  const payload = {
      artifact,
      channel_ids,
      title: document.getElementById("pub-title")?.value?.trim() || "",
      description: document.getElementById("pub-description")?.value?.trim() || "",
      tags: document.getElementById("pub-tags")?.value || "",
      language: document.getElementById("pub-language")?.value || "English",
      privacy_status: document.getElementById("pub-privacy")?.value || "private",
      category_id: document.getElementById("pub-category")?.value || "27",
      contains_synthetic_media: Boolean(document.getElementById("pub-ai-disclosure")?.checked),
      made_for_kids: Boolean(document.getElementById("pub-made-for-kids")?.checked),
    };
    const r = await fetch(`/api/productions/${prodId}/publish-artifact`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    if (!r.ok) {
      alert(d.detail || "Upload failed. Check channel credentials & OAuth authorization.");
      return;
    }
    await loadDashboard();
    pollWorkflow(true);
    const ytDel = (d.deliveries || []).find((x) => x.studio_url);
    if (ytDel) {
      alert(`Uploaded as ${ytDel.privacy_status.toUpperCase()} to YouTube!\nStudio link: ${ytDel.studio_url}`);
    }
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "Upload & Publish (Private First)"; }
  }
};

window.deleteChannel = async (id) => {
  await fetch(`/api/channels/${encodeURIComponent(id)}`, { method: "DELETE" });
  await loadDashboard();
};

window.toggleChannelConn = async (id) => {
  await fetch(`/api/channels/${encodeURIComponent(id)}/toggle`, { method: "POST" });
  await loadDashboard();
};

window.uploadChannelCreds = async (channelId, fileInput) => {
  const file = fileInput?.files?.[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  const r = await fetch(`/api/channels/${encodeURIComponent(channelId)}/credentials`, { method: "POST", body: fd });
  const d = await r.json();
  if (!r.ok) {
    alert(d.detail || "Failed to upload credentials JSON.");
    return;
  }
  await loadDashboard();
  showToast(`Credentials '${file.name}' uploaded! Now click 'Authorize YouTube' to sign in.`, "success");
};

window.addLanguageDub = async (prodId) => {
  const lang = (document.getElementById("dub-lang-select")?.value || "").trim();
  const engine = (document.getElementById("dub-tts-engine")?.value || "gemini").trim();
  if (!lang) return;
  const r = await fetch(`/api/productions/${encodeURIComponent(prodId)}/add-language`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ language: lang, tts_engine: engine }),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) {
    showToast(d.detail || "Could not start language dub.", "error");
    return;
  }
  showToast(`Creating ${lang} narration dub ($0 GPU, ~25s)...`, "success");
  state.activeJobId = d.job_id;
  pollWorkflow(true);
};

window.authorizeYouTubeChannel = async (channelId) => {
  const r = await fetch(`/api/channels/${encodeURIComponent(channelId)}/authorize`, { method: "POST" });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.auth_url) {
    showToast(d.detail || "Could not start YouTube OAuth flow.", "error");
    return;
  }
  window.open(d.auth_url, "_blank", "noopener");
  showToast("Google Sign-In opened in a new tab — click Allow to authorize your YouTube channel.", "info");
  // Poll until authorized or error (up to 3 minutes)
  let tries = 0;
  const iv = setInterval(async () => {
    tries += 1;
    const sr = await fetch(`/api/channels/${encodeURIComponent(channelId)}/auth-status`);
    if (sr.ok) {
      const st = await sr.json();
      if (st.oauth_authorized || st.state === "authorized") {
        clearInterval(iv);
        await loadDashboard();
        showToast("YouTube channel authorized and ready to publish!", "success");
      } else if (st.state === "error") {
        clearInterval(iv);
        showToast(`YouTube OAuth failed: ${st.error}`, "error");
      }
    }
    if (tries >= 90) clearInterval(iv);
  }, 2000);
};

window.addChannelFromPage = async () => {
  const platform = document.getElementById("pg-ch-platform").value;
  const name = document.getElementById("pg-ch-name").value.trim();
  const handle = document.getElementById("pg-ch-handle").value.trim();
  const language = document.getElementById("pg-ch-lang").value;
  const credInput = document.getElementById("pg-ch-creds");
  const credFile = credInput?.files?.[0];
  if (!name) { alert("Enter a channel name."); return; }
  if (platform === "youtube" && !credFile) {
    if (!confirm("No YouTube OAuth credentials JSON (client_secret.json) selected yet. Add channel anyway and upload credentials later?")) return;
  }
  const r = await fetch("/api/channels", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ platform, name, handle, language }),
  });
  const created = await r.json();
  if (created.ok && created.channel?.id && credFile) {
    const fd = new FormData();
    fd.append("file", credFile);
    await fetch(`/api/channels/${encodeURIComponent(created.channel.id)}/credentials`, { method: "POST", body: fd });
  }
  document.getElementById("pg-ch-name").value = "";
  document.getElementById("pg-ch-handle").value = "";
  if (credInput) credInput.value = "";
  await loadDashboard();
  if (platform === "youtube" && created.channel?.id && credFile) {
    const goAuth = await showConfirmModal({
      title: "Authorize YouTube Channel",
      message: "Credentials uploaded! Open Google Sign-In now to authorize this YouTube channel?",
      confirmText: "Open Google Sign-In",
      danger: false,
    });
    if (goAuth) authorizeYouTubeChannel(created.channel.id);
  }
};

function renderChannels() {
  const channels = state.dashboard?.channels || [];
  const langs = state.meta?.languages || ["English", "Telugu", "Hindi", "Tamil", "Spanish", "French", "Japanese"];
  const platBadge = (p) => {
    if (p === "youtube") return "bg-rose-500/15 text-rose-500 border-rose-500/30";
    if (p === "instagram") return "bg-pink-500/15 text-pink-500 border-pink-500/30";
    if (p === "facebook") return "bg-blue-500/15 text-blue-500 border-blue-500/30";
    return "bg-slate-500/15 text-slate-400 border-slate-500/30";
  };

  return `
    <div class="w-full space-y-4">
      <div>
        <h1 class="text-2xl font-extrabold text-white">Channels & Multi-Language Publishing</h1>
        <p class="text-sm text-slate-400 mt-1">Upload your OAuth / API credentials JSON and link your YouTube, Instagram, Facebook &amp; TikTok channels by language for 1-click private-first publishing.</p>
      </div>

      <!-- Add / Link New Channel Card -->
      <div class="glass rounded-2xl p-5 space-y-4">
        <div class="text-xs font-bold uppercase tracking-wider text-indigo-400">Link New Channel</div>
        <div class="grid grid-cols-1 sm:grid-cols-5 gap-3">
          <select id="pg-ch-platform" class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">
            <option value="youtube">YouTube</option>
            <option value="instagram">Instagram</option>
            <option value="facebook">Facebook</option>
            <option value="tiktok">TikTok</option>
          </select>
          <input id="pg-ch-name" placeholder="Channel Name (e.g. World Wonders Telugu)" class="sm:col-span-2 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
          <input id="pg-ch-handle" placeholder="@handle" class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
          <select id="pg-ch-lang" class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">
            ${langs.map((l) => `<option value="${l}">${l}</option>`).join("")}
          </select>
        </div>
        <div class="p-3 rounded-xl bg-slate-900/50 border border-dashed border-slate-700 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <div class="text-xs font-bold text-white">Channel Credentials File (.json)</div>
            <div class="text-[11px] text-slate-400">For YouTube: upload Google Cloud OAuth <code>client_secret_*.json</code> (Desktop app). Stored privately in your user workspace.</div>
          </div>
          <input id="pg-ch-creds" type="file" accept=".json,application/json" class="text-xs text-slate-300 file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-bold file:bg-indigo-600 file:text-white hover:file:bg-indigo-500 cursor-pointer" />
        </div>
        <button onclick="addChannelFromPage()" class="px-5 py-2.5 rounded-xl lumina-grad text-xs font-bold text-white shadow-md">+ Link Channel &amp; Upload Credentials</button>
      </div>

      <!-- Connected Channels List -->
      <div class="glass rounded-2xl p-5">
        <div class="text-xs font-bold uppercase tracking-wider text-slate-400 mb-3">Configured Channels (${channels.length})</div>
        ${channels.length ? `
          <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
            ${channels.map((c) => `
              <div class="p-4 rounded-xl bg-slate-900/60 border border-slate-800 space-y-3">
                <div class="flex items-start justify-between gap-3">
                  <div class="min-w-0">
                    <div class="flex items-center gap-2">
                      <span class="px-2 py-0.5 rounded-md border text-[10px] font-bold uppercase ${platBadge(c.platform)}">${c.platform}</span>
                      <span class="font-bold text-sm text-white truncate">${c.name}</span>
                    </div>
                    <div class="text-xs text-slate-400 mt-1">${c.handle || "No handle"} • Language: <strong class="text-indigo-400">${c.language}</strong></div>
                  </div>
                  <div class="flex items-center gap-1.5 shrink-0">
                    <button onclick="toggleChannelConn('${c.id}')" class="px-2.5 py-1 rounded-lg text-[11px] font-bold ${c.connected ? "bg-emerald-500/15 text-emerald-500 border border-emerald-500/30" : "bg-slate-800 text-slate-400"}">${c.connected ? "Connected" : "Paused"}</button>
                    <button onclick="deleteChannel('${c.id}')" class="p-1.5 rounded-lg bg-rose-500/15 text-rose-500 hover:bg-rose-500/25"><i data-lucide="trash-2" class="w-3.5 h-3.5"></i></button>
                  </div>
                </div>
                <div class="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-800/80 text-[11px]">
                  <div class="flex items-center gap-1.5">
                    ${c.has_credentials
                      ? `<span class="px-2 py-0.5 rounded bg-indigo-500/15 text-indigo-400 font-semibold">🔑 ${c.credentials_filename || "credentials.json"}</span>`
                      : `<span class="px-2 py-0.5 rounded bg-amber-500/15 text-amber-500 font-semibold">⚠ No Credentials</span>`}
                    ${c.platform === "youtube"
                      ? (c.oauth_authorized
                          ? `<span class="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-500 font-bold">✓ OAuth Authorized</span>`
                          : `<span class="px-2 py-0.5 rounded bg-slate-800 text-slate-400">Not Authorized</span>`)
                      : ""}
                  </div>
                  <div class="flex items-center gap-1.5">
                    <label class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 font-semibold cursor-pointer">
                      ${c.has_credentials ? "Replace JSON" : "Upload JSON"}
                      <input type="file" accept=".json,application/json" class="hidden" onchange="uploadChannelCreds('${c.id}', this)" />
                    </label>
                    ${c.platform === "youtube" && c.has_credentials
                      ? `<button onclick="authorizeYouTubeChannel('${c.id}')" class="px-2.5 py-1 rounded-lg ${c.oauth_authorized ? "bg-emerald-600/20 text-emerald-400 border border-emerald-500/30" : "bg-rose-600 hover:bg-rose-500 text-white"} font-bold">${c.oauth_authorized ? "Re-Authorize" : "Authorize YouTube"}</button>`
                      : ""}
                  </div>
                </div>
              </div>`).join("")}
          </div>` : `<div class="text-xs text-slate-400 py-6 text-center">No channels configured yet. Link your first YouTube, Instagram, or Facebook channel above!</div>`}
      </div>
    </div>`;
}

// ============================================================================
// SCREEN 6: REFERENCE LIBRARY (Reusable Cast & Character Assets + Tags + Upload)
// ============================================================================
async function loadReferenceLibrary() {
  try {
    const r = await fetch("/api/reference-library");
    if (r.ok) {
      state.refLibData = await r.json();
      if (state.view === "references" || state.view === "create") render();
    }
  } catch {}
}

window.setRefSearch = (q) => { state.refSearch = q; render(); };
window.setRefSeriesFilter = (v) => { state.refSeriesFilter = v; render(); };
window.setRefTagFilter = (v) => { state.refTagFilter = v; render(); };
function _dedupeCastItems(items, showAllVersions = false) {
  if (!Array.isArray(items) || !items.length) return [];
  if (showAllVersions) return items.map((it) => ({ ...it, _versions: 1 }));
  const byName = new Map();
  for (const it of items) {
    const key = String(it.name || it.id || "").trim().toLowerCase();
    const existing = byName.get(key);
    const isSelected = (state.createSelectedRefIds || []).includes(it.id);
    if (!existing) {
      byName.set(key, { ...it, _versions: 1 });
    } else {
      const nextCount = (existing._versions || 1) + 1;
      const exSelected = (state.createSelectedRefIds || []).includes(existing.id);
      if (isSelected && !exSelected) {
        byName.set(key, { ...it, _versions: nextCount });
      } else if (!exSelected && String(it.created_at || "") > String(existing.created_at || "")) {
        byName.set(key, { ...it, _versions: nextCount });
      } else {
        existing._versions = nextCount;
      }
    }
  }
  return Array.from(byName.values());
}

const _castPickerState = {
  q: "",
  seriesOrProd: "all",
  language: "all",
  culture: "all",
  tag: "all",
  dedupe: true,
};

window.openCastPickerModal = async () => {
  state.createCharMode = "reuse";
  if (!state.refLibData?.items?.length) {
    await loadReferenceLibrary();
  }
  _renderCastPickerModal();
};

window.closeCastPickerModal = () => {
  const el = document.getElementById("cast-picker-modal");
  if (el) el.remove();
  render();
};

window._updateCastPickerFilter = (key, val) => {
  _castPickerState[key] = val;
  _renderCastPickerModal(key === "q");
};

window._toggleCastPickerItem = (id) => {
  if (state.createSelectedRefIds.includes(id)) {
    state.createSelectedRefIds = state.createSelectedRefIds.filter((x) => x !== id);
  } else {
    state.createSelectedRefIds = [...state.createSelectedRefIds, id];
  }
  _renderCastPickerModal(false);
};

window._clearCastPickerSelection = () => {
  state.createSelectedRefIds = [];
  _renderCastPickerModal(false);
};

function _renderCastPickerModal(preserveFocus = false) {
  const data = state.refLibData || { items: [], webseries: [], productions: [], languages: [], cultures: [], all_tags: [] };
  const allItems = data.items || [];
  const baseList = _dedupeCastItems(allItems, !_castPickerState.dedupe);
  const q = (_castPickerState.q || "").trim().toLowerCase();

  const filtered = baseList.filter((it) => {
    if (_castPickerState.seriesOrProd !== "all") {
      const target = _castPickerState.seriesOrProd.toLowerCase();
      const ws = (it.webseries || "").toLowerCase();
      const pt = (it.production_title || "").toLowerCase();
      if (ws !== target && pt !== target) return false;
    }
    if (_castPickerState.language !== "all" && (it.language || "").toLowerCase() !== _castPickerState.language.toLowerCase()) return false;
    if (_castPickerState.culture !== "all" && (it.culture || "").toLowerCase() !== _castPickerState.culture.toLowerCase()) return false;
    if (_castPickerState.tag !== "all" && !(it.tags || []).some((tg) => tg.toLowerCase() === _castPickerState.tag.toLowerCase())) return false;
    if (q) {
      const hay = [it.name, it.webseries, it.production_title, it.language, it.culture, it.video_type, it.description, ...(it.tags || [])].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const seriesAndProds = Array.from(new Set([...(data.webseries || []), ...(data.productions || [])])).filter(Boolean).sort();
  const langs = data.languages || [];
  const cultures = data.cultures || [];
  const tags = data.all_tags || [];
  const selectedItems = allItems.filter((it) => state.createSelectedRefIds.includes(it.id));

  let modal = document.getElementById("cast-picker-modal");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "cast-picker-modal";
    modal.className = "fixed inset-0 z-[120] bg-slate-950/80 backdrop-blur-sm flex items-center justify-center p-4";
    modal.addEventListener("click", (e) => { if (e.target === modal) window.closeCastPickerModal(); });
    document.body.appendChild(modal);
  }

  const prevCursor = preserveFocus ? (document.getElementById("cp-search-input")?.selectionStart ?? null) : null;
  modal.innerHTML = `
    <div class="glass w-full max-w-5xl max-h-[88vh] rounded-2xl border border-slate-700/80 shadow-2xl flex flex-col overflow-hidden">
      <div class="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between gap-3">
        <div>
          <h2 class="text-base font-extrabold text-white flex items-center gap-2">🎭 Select Cast &amp; Characters</h2>
          <p class="text-[11px] text-slate-400">Search by character name, web series, short film, language, culture, or tags. Showing ${filtered.length} of ${allItems.length} cast sheets.</p>
        </div>
        <button onclick="closeCastPickerModal()" class="w-8 h-8 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 font-bold">✕</button>
      </div>

      <div class="px-5 py-3 border-b border-slate-800/80 bg-slate-900/40 space-y-2.5">
        <div class="grid grid-cols-1 md:grid-cols-12 gap-2">
          <input id="cp-search-input" value="${escapeHtml(_castPickerState.q)}" oninput="_updateCastPickerFilter('q', this.value)" placeholder="Search name, webseries, short film, language, culture, tags..." class="md:col-span-5 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500" />
          <select onchange="_updateCastPickerFilter('seriesOrProd', this.value)" class="md:col-span-3 bg-slate-900 border border-slate-700 rounded-xl px-2.5 py-2 text-xs text-white">
            <option value="all">All Web Series &amp; Films</option>
            ${seriesAndProds.map((sp) => `<option value="${escapeHtml(sp)}" ${_castPickerState.seriesOrProd === sp ? "selected" : ""}>${escapeHtml(sp)}</option>`).join("")}
          </select>
          <select onchange="_updateCastPickerFilter('language', this.value)" class="md:col-span-2 bg-slate-900 border border-slate-700 rounded-xl px-2.5 py-2 text-xs text-white">
            <option value="all">All Languages</option>
            ${langs.map((lg) => `<option value="${escapeHtml(lg)}" ${_castPickerState.language === lg ? "selected" : ""}>${escapeHtml(lg)}</option>`).join("")}
          </select>
          <select onchange="_updateCastPickerFilter('culture', this.value)" class="md:col-span-2 bg-slate-900 border border-slate-700 rounded-xl px-2.5 py-2 text-xs text-white">
            <option value="all">All Cultures</option>
            ${cultures.map((cu) => `<option value="${escapeHtml(cu)}" ${_castPickerState.culture === cu ? "selected" : ""}>${escapeHtml(cu.replace("_", " "))}</option>`).join("")}
          </select>
        </div>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-1.5">
            <button onclick="_updateCastPickerFilter('tag','all')" class="px-2.5 py-0.5 rounded-full text-[10px] font-bold ${_castPickerState.tag === "all" ? "bg-indigo-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"}">All Tags</button>
            ${tags.slice(0, 16).map((tg) => `<button onclick="_updateCastPickerFilter('tag','${escapeHtml(tg)}')" class="px-2.5 py-0.5 rounded-full text-[10px] font-semibold ${_castPickerState.tag === tg ? "bg-indigo-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"}">#${escapeHtml(tg)}</button>`).join("")}
          </div>
          <label class="flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer shrink-0">
            <input type="checkbox" ${_castPickerState.dedupe ? "checked" : ""} onchange="_updateCastPickerFilter('dedupe', this.checked)" class="accent-indigo-500 w-3.5 h-3.5" />
            <span>Hide duplicate names</span>
          </label>
        </div>
      </div>

      <div class="flex-1 overflow-y-auto p-5">
        ${filtered.length ? `
          <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3.5">
            ${filtered.map((it) => {
              const picked = state.createSelectedRefIds.includes(it.id);
              return `
                <button onclick="_toggleCastPickerItem('${it.id}')" class="rounded-xl overflow-hidden border text-left transition flex flex-col ${picked ? "border-emerald-500 ring-2 ring-emerald-500/50 bg-emerald-500/10" : "border-slate-700/80 bg-slate-900/60 hover:border-indigo-400"}">
                  <div class="relative h-36 bg-slate-950 flex items-center justify-center p-1.5">
                    <img src="${it.image_url}" class="w-full h-full object-contain" />
                    ${it._versions > 1 ? `<span title="Uncheck 'Hide duplicate names' to view all ${it._versions} versions" class="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded bg-slate-900/90 text-slate-200 text-[9px] font-bold">${it._versions} versions</span>` : ""}
                    ${picked ? `<span class="absolute top-1.5 right-1.5 w-6 h-6 rounded-full bg-emerald-500 text-white text-xs font-bold flex items-center justify-center shadow">✓</span>` : ""}
                  </div>
                  <div class="p-2.5 space-y-1 flex-1">
                    <div class="text-xs font-bold text-white truncate">${escapeHtml(it.name)}</div>
                    ${(it.webseries || it.production_title) ? `<div class="text-[10px] text-indigo-400 font-semibold truncate">🎬 ${escapeHtml(it.webseries || it.production_title)}</div>` : ""}
                    <div class="flex flex-wrap gap-1 pt-0.5">
                      ${it.language ? `<span class="px-1.5 py-0.5 rounded bg-slate-800 text-slate-200 text-[9px] font-semibold">${escapeHtml(it.language)}</span>` : ""}
                      ${it.culture ? `<span class="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 text-[9px] capitalize">${escapeHtml(it.culture.replace("_", " "))}</span>` : ""}
                      ${(it.tags || []).slice(0, 3).map((tg) => `<span class="px-1.5 py-0.5 rounded bg-slate-800/80 text-slate-400 text-[9px]">#${escapeHtml(tg)}</span>`).join("")}
                    </div>
                  </div>
                </button>`;
            }).join("")}
          </div>` : `<div class="py-12 text-center text-xs text-slate-400">No characters match these filters. Try clearing a filter or unchecking "Hide duplicate names".</div>`}
      </div>

      <div class="px-5 py-3 border-t border-slate-800 bg-slate-900/70 flex flex-wrap items-center justify-between gap-3">
        <div class="flex flex-wrap items-center gap-1.5 min-w-0">
          <span class="text-[11px] font-bold text-slate-400">Selected (${selectedItems.length}):</span>
          ${selectedItems.length ? selectedItems.map((it) => `
            <span class="inline-flex items-center gap-1 pl-1 pr-2 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-500/40 text-[11px] font-semibold text-emerald-300">
              <img src="${it.image_url}" class="w-4 h-4 rounded-full object-contain bg-slate-950" />
              <span>${escapeHtml(it.name)}</span>
              <button onclick="_toggleCastPickerItem('${it.id}')" class="hover:text-rose-400 font-bold">✕</button>
            </span>`).join("") : `<span class="text-[11px] text-slate-500">None selected</span>`}
        </div>
        <div class="flex items-center gap-2 shrink-0">
          ${selectedItems.length ? `<button onclick="_clearCastPickerSelection()" class="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-300">Clear</button>` : ""}
          <button onclick="closeCastPickerModal()" class="px-4 py-1.5 rounded-xl lumina-grad text-white text-xs font-bold shadow">Apply Selected Cast (${selectedItems.length})</button>
        </div>
      </div>
    </div>`;

  if (preserveFocus) {
    const inp = document.getElementById("cp-search-input");
    if (inp) {
      inp.focus();
      if (prevCursor !== null) inp.setSelectionRange(prevCursor, prevCursor);
    }
  }
}

window._quickUploadRefPhoto = async (inputId, defaultName, tags) => {
  const f = document.getElementById(inputId)?.files?.[0];
  if (!f) return;
  const fd = new FormData();
  fd.append("file", f);
  const qs = new URLSearchParams({ name: defaultName || f.name.replace(/\.[^.]+$/, ""), tags: tags || "custom" }).toString();
  showToast(`Uploading "${defaultName}" to Reference Library...`, "info");
  try {
    const r = await fetch(`/api/reference-library/upload?${qs}`, { method: "POST", body: fd });
    if (r.ok) {
      const d = await r.json();
      await loadReferenceLibrary();
      const newId = d.item?.id || d.id;
      if (newId) {
        state.createCharMode = "reuse";
        if (!state.createSelectedRefIds.includes(newId)) {
          state.createSelectedRefIds = [...state.createSelectedRefIds, newId];
        }
      }
      showToast(`"${defaultName}" uploaded & locked into this production!`, "success");
      render();
    }
  } catch (err) {
    showToast(`Upload failed: ${err.message}`, "error");
  }
};

window.setCreateCharMode = (m) => { state.createCharMode = m; render(); };
window.setCreateRefSearch = (q) => { state.createRefSearch = q; render(); };
window.toggleCreateRefChar = (id) => {
  if (state.createSelectedRefIds.includes(id)) {
    state.createSelectedRefIds = state.createSelectedRefIds.filter((x) => x !== id);
  } else {
    state.createSelectedRefIds = [...state.createSelectedRefIds, id];
  }
  render();
};

const AZURE_CHARACTER_VOICES = [
  { id: "", label: "✨ Azure Auto (Match Language & Gender)" },
  { id: "en-US-AndrewMultilingualNeural", label: "English (US) — Andrew (Warm Male)" },
  { id: "en-US-AvaMultilingualNeural", label: "English (US) — Ava (Expressive Female)" },
  { id: "en-US-BrianMultilingualNeural", label: "English (US) — Brian (Podcast Host Male)" },
  { id: "en-US-EmmaMultilingualNeural", label: "English (US) — Emma (Conversational Female)" },
  { id: "en-GB-RyanNeural", label: "English (UK) — Ryan (Male)" },
  { id: "en-GB-SoniaNeural", label: "English (UK) — Sonia (Female)" },
  { id: "te-IN-MohanNeural", label: "Telugu — Mohan (Male)" },
  { id: "te-IN-ShrutiNeural", label: "Telugu — Shruti (Female)" },
  { id: "hi-IN-MadhurNeural", label: "Hindi — Madhur (Male)" },
  { id: "hi-IN-SwaraNeural", label: "Hindi — Swara (Female)" },
  { id: "ta-IN-ValluvarNeural", label: "Tamil — Valluvar (Male)" },
  { id: "ta-IN-PallaviNeural", label: "Tamil — Pallavi (Female)" },
  { id: "kn-IN-GaganNeural", label: "Kannada — Gagan (Male)" },
  { id: "kn-IN-SapnaNeural", label: "Kannada — Sapna (Female)" },
  { id: "ml-IN-MidhunNeural", label: "Malayalam — Midhun (Male)" },
  { id: "ml-IN-SobhanaNeural", label: "Malayalam — Sobhana (Female)" },
  { id: "es-ES-AlvaroNeural", label: "Spanish — Alvaro (Male)" },
  { id: "es-ES-ElviraNeural", label: "Spanish — Elvira (Female)" },
  { id: "fr-FR-HenriNeural", label: "French — Henri (Male)" },
  { id: "fr-FR-DeniseNeural", label: "French — Denise (Female)" },
  { id: "ja-JP-KeitaNeural", label: "Japanese — Keita (Male)" },
  { id: "ja-JP-NanamiNeural", label: "Japanese — Nanami (Female)" },
];

let _charVoiceAudioEl = null;
window.playCharVoicePreview = (url) => {
  if (!url) return;
  try {
    if (_charVoiceAudioEl) {
      _charVoiceAudioEl.pause();
      _charVoiceAudioEl = null;
    }
    _charVoiceAudioEl = new Audio(url);
    _charVoiceAudioEl.play().catch(() => {});
  } catch (_) {}
};

window.closeCharVoiceModal = () => {
  const el = document.getElementById("char-voice-modal");
  if (el) el.remove();
};

window.openCharVoiceModal = (itemId) => {
  const it = (state.refLibData?.items || []).find((x) => x.id === itemId);
  if (!it) {
    showToast("Character not found in Reference Library", "error");
    return;
  }
  closeCharVoiceModal();
  const hasCustom = it.voice_provider === "custom_upload" && it.voice_sample_url;
  const curAzure = it.azure_voice || "";
  const modal = document.createElement("div");
  modal.id = "char-voice-modal";
  modal.className = "fixed inset-0 z-[80] bg-slate-950/75 backdrop-blur-sm flex items-center justify-center p-4";
  modal.innerHTML = `
    <div class="glass rounded-2xl w-full max-w-lg overflow-hidden border border-indigo-500/30 shadow-2xl">
      <div class="px-5 py-3.5 border-b border-slate-800/80 flex items-center justify-between gap-2 bg-slate-900/40">
        <div class="flex items-center gap-2.5 min-w-0">
          <img src="${it.image_url}" class="w-9 h-9 rounded-xl object-contain bg-slate-950 border border-slate-700/80 shrink-0" />
          <div class="min-w-0">
            <h3 class="text-sm font-bold text-white truncate">Voice Binding · ${escapeHtml(it.name)}</h3>
            <p class="text-[11px] text-slate-400">Reused automatically across Podcasts, Reels, Web Series &amp; Training</p>
          </div>
        </div>
        <button type="button" onclick="closeCharVoiceModal()" class="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800">✕</button>
      </div>
      <div class="p-5 space-y-4">
        <!-- Priority 1: Custom Uploaded Voice Sample -->
        <div class="p-3.5 rounded-xl bg-slate-900/50 border ${hasCustom ? "border-emerald-500/50" : "border-slate-700/80"} space-y-2.5">
          <div class="flex items-center justify-between gap-2">
            <span class="text-xs font-bold text-white">🎤 Option 1: Attach Custom Voice Sample</span>
            ${hasCustom ? `<span class="px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400 text-[10px] font-bold">Active</span>` : `<span class="text-[10px] text-slate-400">Priority 1</span>`}
          </div>
          <p class="text-[11px] text-slate-400">Upload a clean 10–30s voice clip (.mp3, .wav, .m4a). Lumina attaches it permanently to <strong>${escapeHtml(it.name)}</strong>.</p>
          ${hasCustom ? `
            <audio controls src="${it.voice_sample_url}" class="w-full h-9"></audio>
            <div class="flex items-center justify-between gap-2 pt-1">
              <span class="text-[10px] text-emerald-400 truncate">${escapeHtml(it.voice_sample_filename || "Attached voice")}</span>
              <button type="button" onclick="clearCharVoiceFile('${it.id}')" class="px-2.5 py-1 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/30 text-rose-400 text-[11px] font-bold">Remove &amp; Use Azure</button>
            </div>` : ""}
          <div class="flex items-center gap-2">
            <input id="cvm-file-input" type="file" accept="audio/*,.mp3,.wav,.m4a,.ogg" class="flex-1 text-xs text-slate-300" />
            <button type="button" onclick="uploadCharVoiceFile('${it.id}')" class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold shrink-0">Upload &amp; Attach</button>
          </div>
        </div>

        <!-- Priority 2: Locked Azure Neural Voice Fallback -->
        <div class="p-3.5 rounded-xl bg-slate-900/50 border ${!hasCustom ? "border-indigo-500/50" : "border-slate-700/80"} space-y-2.5">
          <div class="flex items-center justify-between gap-2">
            <span class="text-xs font-bold text-white">🔊 Option 2: Locked Azure Neural Voice (Default Fallback)</span>
            ${!hasCustom ? `<span class="px-2 py-0.5 rounded-full bg-indigo-500/15 text-indigo-400 text-[10px] font-bold">Active</span>` : `<span class="text-[10px] text-slate-400">Fallback</span>`}
          </div>
          <p class="text-[11px] text-slate-400">Used whenever no custom voice sample is attached — locks the exact same Azure voice across every episode.</p>
          <div class="flex items-center gap-2">
            <select id="cvm-azure-select" class="flex-1 bg-slate-950 border border-slate-700/80 rounded-xl px-3 py-2 text-xs text-white">
              ${AZURE_CHARACTER_VOICES.map((v) => `<option value="${v.id}" ${curAzure === v.id ? "selected" : ""}>${v.label}</option>`).join("")}
            </select>
            <button type="button" onclick="saveCharAzureVoice('${it.id}')" class="px-3 py-2 rounded-xl lumina-grad text-white text-xs font-bold shrink-0">Save Azure</button>
          </div>
        </div>
      </div>
    </div>`;
  modal.addEventListener("click", (e) => { if (e.target === modal) closeCharVoiceModal(); });
  document.body.appendChild(modal);
};

window.uploadCharVoiceFile = async (itemId) => {
  const f = document.getElementById("cvm-file-input")?.files?.[0];
  if (!f) {
    showToast("Please select an audio file (.mp3, .wav, .m4a) first.", "warn");
    return;
  }
  const fd = new FormData();
  fd.append("file", f);
  showToast("Uploading & attaching voice to character...", "info");
  try {
    const r = await fetch(`/api/reference-library/${encodeURIComponent(itemId)}/voice`, { method: "POST", body: fd });
    if (!r.ok) throw new Error(await r.text());
    await loadReferenceLibrary();
    showToast("Custom voice attached to character!", "success");
    openCharVoiceModal(itemId);
    render();
  } catch (err) {
    showToast(`Voice upload failed: ${err.message}`, "error");
  }
};

window.saveCharAzureVoice = async (itemId) => {
  const v = document.getElementById("cvm-azure-select")?.value || "";
  try {
    const r = await fetch(`/api/reference-library/${encodeURIComponent(itemId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ azure_voice: v, voice_provider: "azure" }),
    });
    if (!r.ok) throw new Error(await r.text());
    await loadReferenceLibrary();
    showToast(v ? `Locked Azure voice: ${v}` : "Set to Azure Auto (matches language & gender)", "success");
    closeCharVoiceModal();
    render();
  } catch (err) {
    showToast(`Failed saving Azure voice: ${err.message}`, "error");
  }
};

window.clearCharVoiceFile = async (itemId) => {
  try {
    const r = await fetch(`/api/reference-library/${encodeURIComponent(itemId)}/voice`, { method: "DELETE" });
    if (!r.ok) throw new Error(await r.text());
    await loadReferenceLibrary();
    showToast("Removed custom voice — reverted to Azure Neural Voice.", "info");
    openCharVoiceModal(itemId);
    render();
  } catch (err) {
    showToast(`Failed removing voice: ${err.message}`, "error");
  }
};

window.uploadCreateRefMaterialFile = async () => {
  const inp = document.getElementById("ref-mat-file-input");
  const f = inp?.files?.[0];
  if (!f) return;
  const fd = new FormData();
  fd.append("file", f);
  showToast(`Extracting text from "${f.name}"...`, "info");
  try {
    const r = await fetch("/api/reference-material/extract-file", { method: "POST", body: fd });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Extraction failed");
    state.createRefMaterials = [
      ...(state.createRefMaterials || []),
      { id: `rm_${Date.now()}`, source_type: d.source_type, label: d.label, char_count: d.char_count, text: d.text },
    ];
    showToast(`Attached "${d.label}" (${(d.char_count || 0).toLocaleString()} chars) as reference material!`, "success");
    render();
  } catch (err) {
    showToast(`Reference upload failed: ${err.message}`, "error");
  }
};

window.fetchCreateRefMaterialUrl = async () => {
  const inp = document.getElementById("ref-mat-url-input");
  const url = (inp?.value || "").trim();
  if (!url) {
    showToast("Paste an Article URL or YouTube link first.", "warn");
    return;
  }
  showToast("Fetching article / YouTube reference...", "info");
  try {
    const r = await fetch("/api/reference-material/extract-url", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Failed fetching URL");
    state.createRefMaterials = [
      ...(state.createRefMaterials || []),
      { id: `rm_${Date.now()}`, source_type: d.source_type, label: d.label, char_count: d.char_count, text: d.text },
    ];
    if (inp) inp.value = "";
    const extra = d.source_type === "youtube" ? (d.has_transcript ? " (with transcript)" : " (title + description)") : "";
    showToast(`Attached "${d.label}"${extra}!`, "success");
    render();
  } catch (err) {
    showToast(`URL fetch failed: ${err.message}`, "error");
  }
};

window.removeCreateRefMaterial = (rmId) => {
  state.createRefMaterials = (state.createRefMaterials || []).filter((x) => x.id !== rmId);
  render();
};

window.loadRefMaterialIntoScript = (rmId) => {
  const rm = (state.createRefMaterials || []).find((x) => x.id === rmId);
  if (!rm) return;
  state.createCustomScript = rm.text || "";
  state.showCustomScript = true;
  showToast(`Loaded "${rm.label}" into Custom Script box — you can edit it below.`, "success");
  render();
};

// ============================================================================
// PER-USER + GLOBAL (SAAS ADMIN) CUSTOM PRESETS PER STUDIO TAB
// ============================================================================
window.setEvTypeCustom = (v) => { state.evType = v; render(); };
window.setEvMoodCustom = (v) => { state.evMood = v; render(); };
window.setTfEnhPresetCustom = (v) => { state.tfEnhPreset = v; render(); };

window.uploadTransformAudioToScript = async () => {
  const f = document.getElementById("tf-a2v-file")?.files?.[0];
  if (!f) { showToast("Please select an audio file first.", "warn"); return; }
  const fd = new FormData();
  fd.append("file", f);
  fd.append("title", f.name.replace(/\.[^.]+$/, ""));
  showToast(`Transcribing "${f.name}" via lumina-ingest-dub...`, "info");
  try {
    const r = await fetch("/api/ingest-dub/upload", { method: "POST", body: fd });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Upload failed");
    const job = d.job || d;
    state.tfA2vFileName = f.name;
    state.createTheme = state.createTheme || f.name.replace(/\.[^.]+$/, "");
    state.createCustomScript = job.script_text || job.transcript || "";
    state.showCustomScript = true;
    showToast(`Transcribed "${f.name}" — script loaded! Click Create Production to launch in Live Workflow.`, "success");
    render();
  } catch (err) {
    showToast(`Audio transcription failed: ${err.message}`, "error");
  }
};

async function _submitTransformVideoDub() {
  const f = document.getElementById("tf-dub-file")?.files?.[0];
  if (!f) { showToast("Please upload a video file to dub first.", "warn"); return; }
  const targetLang = (state.selectedLangs || ["English"])[0] || "English";
  const gender = document.getElementById("tf-dub-gender")?.value || "auto";
  const lipSync = Boolean(document.getElementById("tf-dub-lipsync")?.checked ?? true);
  const preserveBgm = Boolean(document.getElementById("tf-dub-bgm")?.checked ?? true);
  const title = (state.createTheme || "").trim() || `${f.name.replace(/\.[^.]+$/, "")} (${targetLang} Dub)`;
  showToast(`Uploading & dubbing "${f.name}" into ${targetLang}...`, "info");
  try {
    const fd = new FormData();
    fd.append("file", f);
    fd.append("title", title);
    const up = await fetch("/api/ingest-dub/upload", { method: "POST", body: fd });
    const upData = await up.json();
    if (!up.ok) throw new Error(upData.detail || "Upload failed");
    const jid = (upData.job || upData).id;
    const dub = await fetch(`/api/ingest-dub/jobs/${encodeURIComponent(jid)}/dub`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target_language: targetLang, voice_gender: gender, lip_sync: lipSync, preserve_bgm: preserveBgm }),
    });
    const dubData = await dub.json();
    if (!dub.ok) throw new Error(dubData.detail || "Dubbing failed");
    const reg = await fetch("/api/transform/register-workflow", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source_service: "ingest_dub", source_job_id: jid, title, video_type: "video_dub", language: targetLang, video_format: state.selectedFormat || "long", media_kind: "dubbed" }),
    });
    const regData = await reg.json();
    if (!reg.ok) throw new Error(regData.detail || "Workflow bridge failed");
    showToast(`Dubbed video ready in Live Workflow!`, "success");
    navigate("workflow", { prodId: regData.prod_id });
  } catch (err) {
    showToast(`Video Dubbing failed: ${err.message}`, "error");
  }
}

async function _submitTransformFootageEnhance() {
  const f = document.getElementById("tf-enh-file")?.files?.[0];
  if (!f) { showToast("Please upload raw wedding/event footage first.", "warn"); return; }
  const preset = state.tfEnhPreset || "wedding_cinema";
  const title = (state.createTheme || "").trim() || `Enhanced ${f.name.replace(/\.[^.]+$/, "")}`;
  showToast(`Enhancing "${f.name}" (${preset}) via lumina-footage-enhancer...`, "info");
  try {
    const fd = new FormData();
    fd.append("file", f);
    fd.append("preset", preset);
    fd.append("title", title);
    const r = await fetch("/api/enhancer/enhance", { method: "POST", body: fd });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Enhancement failed");
    const jid = (d.job || d).id;
    const reg = await fetch("/api/transform/register-workflow", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source_service: "enhancer", source_job_id: jid, title, video_type: "footage_enhance", language: (state.selectedLangs || ["English"])[0], video_format: state.selectedFormat || "long", media_kind: "output" }),
    });
    const regData = await reg.json();
    if (!reg.ok) throw new Error(regData.detail || "Workflow bridge failed");
    showToast(`Enhanced footage ready in Live Workflow!`, "success");
    navigate("workflow", { prodId: regData.prod_id });
  } catch (err) {
    showToast(`Enhancement failed: ${err.message}`, "error");
  }
}

window.setRelPurposeCustom = (v) => { state.relPurpose = v; render(); };
window.setRelSceneCustom = (v) => { state.relScene = v; render(); };
window.setArtFocusCustom = (v) => { state.artFocus = v; render(); };
window.setArtRegionCustom = (v) => { state.artRegion = v; render(); };
window.setArtStyleCustom = (v) => { state.artStyle = v; render(); };
window.setLandmarkFilter = (cat) => { state.landmarkFilter = cat; render(); };
window.clearWorldLandmark = () => { state.selectedLandmark = ""; render(); };
window.selectWorldLandmark = (id) => {
  const lm = WORLD_LANDMARK_PRESETS.find((x) => x.id === id);
  if (!lm) return;
  const full = `${lm.name}, ${lm.country} (${lm.gps})`;
  state.selectedLandmark = state.selectedLandmark === full ? "" : full;
  if (state.selectedLandmark) {
    if (state.createTab === "documentary" || state.createTab === "tour") {
      state.createContinent = lm.continent || "";
      state.createRegion = lm.region || "";
      state.createCountry = lm.country || "";
      state.createCity = lm.name || "";
    } else if (state.createTab === "relaxation") {
      state.relLocation = full;
    } else if (state.createTab === "art_culture") {
      state.artSubject = full;
    }
  }
  render();
};
window.selectCustomWorldLandmark = (v) => {
  state.selectedLandmark = state.selectedLandmark === v ? "" : v;
  if (state.selectedLandmark) {
    if (state.createTab === "relaxation") state.relLocation = v;
    else if (state.createTab === "art_culture") state.artSubject = v;
    else if (state.createTab === "documentary" || state.createTab === "tour") state.createCity = v;
  }
  render();
};
window.setSpReligionCustom = (v) => { state.spReligion = v; state.spFormat = ""; render(); };
window.setSpFormatCustom = (v) => { state.spFormat = v; render(); };
window.setSpAtmosphereCustom = (v) => { state.spAtmosphere = v; render(); };
window.setCinGenreCustom = (v) => { state.cinGenre = v; render(); };
window.setCinLookCustom = (v) => { state.cinLook = v; render(); };
window.setCinArcCustom = (v) => { state.cinArc = v; render(); };
window.setPodGenreCustom = (v) => { state.podGenre = v; render(); };
window.setPodStudioCustom = (v) => { state.podStudio = v; render(); };
window.setHrTopicCustom = (v) => { state.hrTopic = v; render(); };
window.setHrSetCustom = (v) => { state.hrSet = v; render(); };

function _isCurrentUserAdmin() {
  const r = String(state.user?.role || state.authUser?.role || "").toLowerCase();
  return Boolean(state.userPresetsIsAdmin || ["super_admin", "admin", "owner", "platform_admin"].includes(r));
}

async function loadUserPresets() {
  try {
    const r = await fetch("/api/user-presets");
    if (!r.ok) return;
    const d = await r.json();
    state.userPresets = d.presets || {};
    state.userPresetsIsAdmin = Boolean(d.is_admin);
    if (state.view === "create") render();
  } catch (_) {}
}

function _snapshotCreateTabSettings() {
  return {
    studioMode: state.studioMode,
    autoProduction: Boolean(state.autoProduction),
    outputMode: state.outputMode || "full_motion",
    videoBackend: state.videoBackend || "vast_ltx25",
    selectedFormat: state.selectedFormat,
    selectedLangs: Array.isArray(state.selectedLangs) ? [...state.selectedLangs] : ["English"],
    selectedDuration: state.selectedDuration,
    selectedDurAuto: Boolean(state.selectedDurAuto),
    selectedDurCustom: Boolean(state.selectedDurCustom),
    customDurVal: state.customDurVal || "12",
    customDurUnit: state.customDurUnit || "min",
    selectedStyle: state.selectedStyle,
    createCharMode: state.createCharMode,
    createSelectedRefIds: Array.isArray(state.createSelectedRefIds) ? [...state.createSelectedRefIds] : [],
    createCulturePreset: state.createCulturePreset,
    selectedReelCategory: state.selectedReelCategory,
    selectedReelSetting: state.selectedReelSetting,
    selectedReelTone: state.selectedReelTone,
    customReelLocale: state.customReelLocale || "",
    selectedDocMode: state.selectedDocMode,
    selectedTourGenre: state.selectedTourGenre,
    selectedMusicGenre: state.selectedMusicGenre,
    selectedDanceType: state.selectedDanceType,
    selectedConcertType: state.selectedConcertType,
    selectedConcertGenre: state.selectedConcertGenre,
    selectedConcertEnergy: state.selectedConcertEnergy,
    selectedConcertPerformer: state.selectedConcertPerformer,
    podGenre: state.podGenre,
    podStudio: state.podStudio,
    podFormat: state.podFormat,
    revPresenterMode: state.revPresenterMode,
    revCategory: state.revCategory,
    revStyle: state.revStyle,
    revDesk: state.revDesk,
    adStyle: state.adStyle,
    adCta: state.adCta,
    diyCategory: state.diyCategory,
    diyCamera: state.diyCamera,
    hrTopic: state.hrTopic,
    hrSet: state.hrSet,
    reMode: state.reMode,
    rePropType: state.rePropType,
    exStyle: state.exStyle,
    nbBeat: state.nbBeat,
    nbDesk: state.nbDesk,
    edSubject: state.edSubject,
    edStyle: state.edStyle,
    vtTrack: state.vtTrack,
    vtRoom: state.vtRoom,
    tuMode: state.tuMode,
    tuSubject: state.tuSubject,
    tutMode: state.tutMode,
    tutCategory: state.tutCategory,
    ttMode: state.ttMode,
    ttDomain: state.ttDomain,
    relPurpose: state.relPurpose,
    relScene: state.relScene,
    relLocation: state.relLocation || "",
    artFocus: state.artFocus,
    artRegion: state.artRegion,
    artStyle: state.artStyle,
    artSubject: state.artSubject || "",
    selectedLandmark: state.selectedLandmark || "",
    landmarkFilter: state.landmarkFilter || "",
    spReligion: state.spReligion,
    spFormat: state.spFormat,
    spAtmosphere: state.spAtmosphere,
    cinGenre: state.cinGenre,
    cinLook: state.cinLook,
    cinArc: state.cinArc,
    customCinLocale: state.customCinLocale || "",
    evType: state.evType,
    evMood: state.evMood,
  };
}

function _applyCreateTabSettings(vals, tabId) {
  if (!vals || typeof vals !== "object") return;
  const assignKeys = [
    "studioMode", "autoProduction", "outputMode", "videoBackend", "selectedDuration", "selectedDurAuto", "selectedDurCustom",
    "customDurVal", "customDurUnit", "selectedStyle", "createCharMode",
    "createCulturePreset", "selectedReelCategory", "selectedReelSetting",
    "selectedReelTone", "customReelLocale", "selectedDocMode", "selectedTourGenre",
    "selectedMusicGenre", "selectedDanceType", "selectedConcertType",
    "selectedConcertGenre", "selectedConcertEnergy", "selectedConcertPerformer",
    "podGenre", "podStudio", "podFormat", "revPresenterMode", "revCategory",
    "revStyle", "revDesk", "adStyle", "adCta", "diyCategory", "diyCamera",
    "hrTopic", "hrSet", "reMode", "rePropType", "exStyle", "nbBeat", "nbDesk",
    "edSubject", "edStyle", "vtTrack", "vtRoom", "tuMode", "tuSubject",
    "tutMode", "tutCategory", "ttMode", "ttDomain", "relPurpose", "relScene", "relLocation", "artFocus", "artRegion", "artStyle", "artSubject", "selectedLandmark", "landmarkFilter", "spReligion", "spFormat", "spAtmosphere", "cinGenre", "cinLook", "cinArc", "customCinLocale", "evType", "evMood",
  ];
  for (const k of assignKeys) {
    if (vals[k] !== undefined && vals[k] !== null) state[k] = vals[k];
  }
  if (Array.isArray(vals.selectedLangs) && vals.selectedLangs.length) {
    state.selectedLangs = [...vals.selectedLangs];
  }
  if (Array.isArray(vals.createSelectedRefIds)) {
    state.createSelectedRefIds = [...vals.createSelectedRefIds];
  }
  const _tEff = tabId || state.createTab;
  state.selectedFormat = _tEff === "skit" ? "short" : ((_tEff === "webseries" || _tEff === "spiritual" || _tEff === "relaxation" || _tEff === "art_culture") && vals.selectedFormat === "short" ? "short" : "long");
}

async function loadUserPreferences() {
  try {
    const r = await fetch("/api/user-preferences");
    if (!r.ok) return;
    const d = await r.json();
    state.userPrefs = {
      last_tab: d.last_tab || "",
      last_used: d.last_used || {},
      defaults: d.defaults || {},
    };
    state.userPrefsLoaded = true;
    const targetTab = d.last_tab || state.createTab || "skit";
    state.createTab = targetTab;
    const snap = state.userPrefs.last_used[targetTab] || state.userPrefs.defaults[targetTab];
    if (snap) _applyCreateTabSettings(snap, targetTab);
    if (state.view === "create") render();
  } catch (_) {}
}

let _prefsSaveTimer = null;
let _lastPrefsSig = "";
async function _persistUserTabPrefs(kind, tabId) {
  const t = tabId || state.createTab;
  if (!t || !state.userPrefsLoaded) return;
  const values = _snapshotCreateTabSettings();
  const sig = `${kind}:${t}:${JSON.stringify(values)}`;
  if (kind === "last_used" && sig === _lastPrefsSig) return;
  if (kind === "last_used") _lastPrefsSig = sig;
  try {
    const r = await fetch("/api/user-preferences", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, tab: t, values }),
    });
    if (r.ok) {
      const d = await r.json();
      state.userPrefs = {
        last_tab: d.last_tab || t,
        last_used: d.last_used || state.userPrefs.last_used,
        defaults: d.defaults || state.userPrefs.defaults,
      };
    }
  } catch (_) {}
}

function _scheduleLastUsedSave() {
  if (!state.userPrefsLoaded || state.view !== "create") return;
  clearTimeout(_prefsSaveTimer);
  _prefsSaveTimer = setTimeout(() => _persistUserTabPrefs("last_used", state.createTab), 1200);
}

window.saveCurrentTabAsDefault = async () => {
  await _persistUserTabPrefs("defaults", state.createTab);
  await _persistUserTabPrefs("last_used", state.createTab);
  showToast(`Saved current "${state.createTab}" settings as your personal default!`, "success");
  render();
};

window.applyCurrentTabDefault = () => {
  const def = state.userPrefs?.defaults?.[state.createTab];
  if (!def) {
    showToast("No saved default for this tab yet — click '⭐ Save Default' first.", "info");
    return;
  }
  _applyCreateTabSettings(def, state.createTab);
  _persistUserTabPrefs("last_used", state.createTab);
  showToast(`Restored your saved defaults for "${state.createTab}".`, "success");
  render();
};

function _getUserPresets(tabId, groupKey) {
  return (state.userPresets && state.userPresets[tabId] && Array.isArray(state.userPresets[tabId][groupKey]))
    ? state.userPresets[tabId][groupKey]
    : [];
}

function _renderUserPresetChips(tabId, groupKey, activeVal, selectFnName, groupTitle, useIdAsVal = false) {
  const items = _getUserPresets(tabId, groupKey);
  const canAdmin = _isCurrentUserAdmin();
  const chipsHtml = items.map((it) => {
    const val = useIdAsVal ? it.id : it.label;
    const isAct = activeVal === val;
    const isGlobal = it.scope === "global";
    const canDel = !isGlobal || canAdmin;
    const safeVal = String(val || "").replace(/\\/g, "\\\\").replace(/'/g, "\\'");
    return `
      <span class="inline-flex items-center rounded-lg border transition ${isAct ? "chip-active border-transparent" : "border-indigo-500/40 bg-indigo-500/10 text-slate-200"}">
        <button type="button" onclick="${selectFnName}('${safeVal}')" title="${escapeHtml(it.prompt || it.label)}${isGlobal ? " (Global SaaS Preset)" : " (Your Custom Preset)"}" class="px-2.5 py-1.5 text-xs font-semibold flex items-center gap-1">
          ${isGlobal ? `<span class="text-[10px] opacity-80">🌐</span>` : ""}
          <span>${escapeHtml(it.label)}</span>
        </button>
        ${canDel ? `<button type="button" onclick="deleteUserPreset('${it.id}', '${it.scope || "user"}')" title="Remove preset" class="pr-2 pl-0.5 py-1 text-[10px] opacity-65 hover:opacity-100 hover:text-rose-400 font-bold">✕</button>` : ""}
      </span>`;
  }).join("");
  const safeTitle = String(groupTitle || groupKey).replace(/'/g, "\\'");
  return `${chipsHtml}
    <button type="button" onclick="openAddUserPresetModal('${tabId}', '${groupKey}', '${safeTitle}', '${selectFnName}', ${useIdAsVal ? "true" : "false"})" title="Add your own 1-click ${escapeHtml(groupTitle || groupKey)}" class="px-2.5 py-1.5 rounded-lg text-xs font-bold border border-dashed border-indigo-400/70 text-indigo-400 hover:bg-indigo-500/15 transition">+ Add</button>`;
}

window.closeUserPresetModal = () => {
  const el = document.getElementById("user-preset-modal");
  if (el) el.remove();
};

window.openAddUserPresetModal = (tabId, groupKey, groupTitle, selectFnName = "", useIdAsVal = false) => {
  closeUserPresetModal();
  const canAdmin = _isCurrentUserAdmin();
  const modal = document.createElement("div");
  modal.id = "user-preset-modal";
  modal.className = "fixed inset-0 z-[85] bg-slate-950/75 backdrop-blur-sm flex items-center justify-center p-4";
  modal.innerHTML = `
    <div class="glass rounded-2xl w-full max-w-md overflow-hidden border border-indigo-500/30 shadow-2xl">
      <div class="px-5 py-3.5 border-b border-slate-800/80 flex items-center justify-between gap-2 bg-slate-900/40">
        <div>
          <h3 class="text-sm font-bold text-white">Add 1-Click Preset · ${escapeHtml(groupTitle)}</h3>
          <p class="text-[11px] text-slate-400">Saved for this studio tab so you can click it anytime</p>
        </div>
        <button type="button" onclick="closeUserPresetModal()" class="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800">✕</button>
      </div>
      <div class="p-5 space-y-3.5">
        <div>
          <label class="text-[11px] font-bold uppercase tracking-wider text-slate-400 block mb-1">Preset Chip Label *</label>
          <input id="upm-label" type="text" placeholder="e.g. 🏋️ Gym Couple, ✈️ Airport Gate, 🏥 Dentist Waiting Room..." class="w-full bg-slate-950 border border-slate-700/80 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500" />
        </div>
        <div>
          <label class="text-[11px] font-bold uppercase tracking-wider text-slate-400 block mb-1">Creative Prompt Detail <span class="font-normal normal-case text-slate-500">(Optional)</span></label>
          <textarea id="upm-prompt" rows="2" placeholder="Optional visual/story description (defaults to label if blank)..." class="w-full bg-slate-950 border border-slate-700/80 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500"></textarea>
        </div>
        ${canAdmin ? `
        <div class="p-3 rounded-xl bg-slate-900/50 border border-slate-800 space-y-1.5">
          <label class="text-[10px] font-bold uppercase tracking-wider text-indigo-400 block">Visibility Scope (SaaS Admin)</label>
          <div class="grid grid-cols-2 gap-2">
            <label class="flex items-center gap-2 p-2 rounded-lg bg-slate-950/60 border border-slate-700/80 text-xs text-white cursor-pointer">
              <input type="radio" name="upm-scope" value="user" checked class="accent-indigo-500" />
              <span>👤 Just Me</span>
            </label>
            <label class="flex items-center gap-2 p-2 rounded-lg bg-slate-950/60 border border-indigo-500/40 text-xs text-white cursor-pointer">
              <input type="radio" name="upm-scope" value="global" class="accent-indigo-500" />
              <span>🌐 Global (All Users)</span>
            </label>
          </div>
        </div>` : ""}
        <div class="flex items-center justify-end gap-2 pt-2">
          <button type="button" onclick="closeUserPresetModal()" class="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-300">Cancel</button>
          <button type="button" onclick="submitAddUserPreset('${tabId}', '${groupKey}', '${selectFnName}', ${useIdAsVal ? "true" : "false"})" class="px-4 py-2 rounded-xl lumina-grad text-white text-xs font-bold shadow">Save Preset</button>
        </div>
      </div>
    </div>`;
  modal.addEventListener("click", (e) => { if (e.target === modal) closeUserPresetModal(); });
  document.body.appendChild(modal);
  setTimeout(() => document.getElementById("upm-label")?.focus(), 40);
};

window.submitAddUserPreset = async (tabId, groupKey, selectFnName = "", useIdAsVal = false) => {
  const label = (document.getElementById("upm-label")?.value || "").trim();
  const promptHint = (document.getElementById("upm-prompt")?.value || "").trim();
  const scope = document.querySelector('input[name="upm-scope"]:checked')?.value || "user";
  if (!label) {
    showToast("Please enter a preset label.", "warn");
    return;
  }
  try {
    const r = await fetch("/api/user-presets", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tab: tabId, group: groupKey, label, prompt_hint: promptHint, scope }),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Failed saving preset");
    state.userPresets = d.presets || state.userPresets;
    state.userPresetsIsAdmin = Boolean(d.is_admin ?? state.userPresetsIsAdmin);
    closeUserPresetModal();
    if (selectFnName && typeof window[selectFnName] === "function" && d.preset) {
      window[selectFnName](useIdAsVal ? d.preset.id : d.preset.label);
    } else {
      render();
    }
    showToast(`Saved "${label}" (${scope === "global" ? "Global — All Users" : "Personal"})!`, "success");
  } catch (err) {
    showToast(`Save failed: ${err.message}`, "error");
  }
};

window.deleteUserPreset = async (presetId, scope = "user") => {
  try {
    const r = await fetch(`/api/user-presets/${encodeURIComponent(presetId)}?scope=${encodeURIComponent(scope)}`, { method: "DELETE" });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Failed deleting preset");
    state.userPresets = d.presets || {};
    showToast("Preset removed.", "info");
    render();
    if (document.getElementById("user-preset-modal")) {
      const m = document.getElementById("user-preset-modal");
      const tab = m.getAttribute("data-manage-tab");
      const title = m.getAttribute("data-manage-title");
      if (tab) openManageUserPresetsModal(tab, title || tab);
    }
  } catch (err) {
    showToast(`Delete failed: ${err.message}`, "error");
  }
};

window.openManageUserPresetsModal = (tabId, tabTitle) => {
  closeUserPresetModal();
  const canAdmin = _isCurrentUserAdmin();
  const tabMap = (state.userPresets && state.userPresets[tabId]) || {};
  const entries = Object.entries(tabMap).filter(([, lst]) => Array.isArray(lst) && lst.length > 0);
  const modal = document.createElement("div");
  modal.id = "user-preset-modal";
  modal.setAttribute("data-manage-tab", tabId);
  modal.setAttribute("data-manage-title", tabTitle || tabId);
  modal.className = "fixed inset-0 z-[85] bg-slate-950/75 backdrop-blur-sm flex items-center justify-center p-4";
  modal.innerHTML = `
    <div class="glass rounded-2xl w-full max-w-lg overflow-hidden border border-indigo-500/30 shadow-2xl">
      <div class="px-5 py-3.5 border-b border-slate-800/80 flex items-center justify-between gap-2 bg-slate-900/40">
        <div>
          <h3 class="text-sm font-bold text-white">✨ Custom Presets · ${escapeHtml(tabTitle || tabId)}</h3>
          <p class="text-[11px] text-slate-400">Personal &amp; Global 1-click presets saved for this studio tab</p>
        </div>
        <button type="button" onclick="closeUserPresetModal()" class="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800">✕</button>
      </div>
      <div class="p-5 space-y-4 max-h-[65vh] overflow-y-auto">
        ${entries.length ? entries.map(([gk, lst]) => `
          <div class="space-y-1.5">
            <div class="text-[10px] font-bold uppercase tracking-wider text-indigo-400">${escapeHtml(gk.replace(/_/g, " "))}</div>
            <div class="space-y-1.5">
              ${lst.map((it) => {
                const isG = it.scope === "global";
                const canDel = !isG || canAdmin;
                return `
                <div class="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-slate-900/50 border border-slate-800">
                  <div class="min-w-0">
                    <div class="text-xs font-bold text-white flex items-center gap-1.5">
                      <span>${escapeHtml(it.label)}</span>
                      <span class="px-1.5 py-0.5 rounded text-[9px] font-bold ${isG ? "bg-indigo-500/20 text-indigo-300" : "bg-emerald-500/15 text-emerald-400"}">${isG ? "🌐 Global" : "👤 Personal"}</span>
                    </div>
                    ${it.prompt && it.prompt !== it.label ? `<div class="text-[10px] text-slate-400 truncate mt-0.5">${escapeHtml(it.prompt)}</div>` : ""}
                  </div>
                  ${canDel ? `<button type="button" onclick="deleteUserPreset('${it.id}', '${it.scope || "user"}')" class="px-2 py-1 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 text-rose-400 text-[11px] font-bold shrink-0">Delete</button>` : ""}
                </div>`;
              }).join("")}
            </div>
          </div>`).join("") : `<div class="text-xs text-slate-400 text-center py-6">No custom presets for ${escapeHtml(tabTitle || tabId)} yet — click <strong>+ Add</strong> on any preset row to create your first 1-click preset!</div>`}
      </div>
    </div>`;
  modal.addEventListener("click", (e) => { if (e.target === modal) closeUserPresetModal(); });
  document.body.appendChild(modal);
};
window.onCreateWebseriesInput = (val) => {
  state.createWebseriesName = val;
  const clean = (val || "").trim().toLowerCase();
  const items = state.refLibData?.items || [];
  if (clean) {
    const matching = items.filter((it) => (it.webseries || "").trim().toLowerCase() === clean);
    if (matching.length) {
      state.createCharMode = "reuse";
      state.createSelectedRefIds = matching.map((it) => it.id);
      render();
      return;
    }
  }
};

window.uploadReferenceChar = async () => {
  const fileEl = document.getElementById("ref-up-file");
  const file = fileEl?.files?.[0];
  const name = (document.getElementById("ref-up-name")?.value || "").trim();
  const webseries = (document.getElementById("ref-up-series")?.value || "").trim();
  const tags = (document.getElementById("ref-up-tags")?.value || "").trim();
  const description = (document.getElementById("ref-up-desc")?.value || "").trim();
  if (!file) { alert("Select a character image file (.png, .jpg, .webp) to upload."); return; }
  const fd = new FormData();
  fd.append("file", file);
  const qs = new URLSearchParams({ name, webseries, tags, description }).toString();
  const r = await fetch(`/api/reference-library/upload?${qs}`, { method: "POST", body: fd });
  const d = await r.json();
  if (!r.ok) { alert(d.detail || "Upload failed"); return; }
  if (fileEl) fileEl.value = "";
  document.getElementById("ref-up-name").value = "";
  document.getElementById("ref-up-series").value = "";
  document.getElementById("ref-up-tags").value = "";
  document.getElementById("ref-up-desc").value = "";
  await loadReferenceLibrary();
};

function _filteredRefItems() {
  const items = state.refLibData?.items || [];
  const q = (state.refSearch || "").trim().toLowerCase();
  return items.filter((it) => {
    if (state.refSeriesFilter !== "all" && (it.webseries || "") !== state.refSeriesFilter) return false;
    if (state.refTagFilter !== "all" && !(it.tags || []).includes(state.refTagFilter)) return false;
    if (!q) return true;
    return (
      (it.name || "").toLowerCase().includes(q) ||
      (it.webseries || "").toLowerCase().includes(q) ||
      (it.description || "").toLowerCase().includes(q) ||
      (it.tags || []).some((tg) => tg.toLowerCase().includes(q))
    );
  });
}

function renderRefLightboxContent() {
  const it = state.refLightboxItems[state.refLightboxIdx];
  if (!it) return;
  document.getElementById("rlb-title").textContent = `${it.name}  (${state.refLightboxIdx + 1} / ${state.refLightboxItems.length})`;
  document.getElementById("rlb-name").value = it.name || "";
  document.getElementById("rlb-series").value = it.webseries || "";
  document.getElementById("rlb-tags").value = (it.tags || []).join(", ");
  document.getElementById("rlb-img").src = it.image_url;
  document.getElementById("rlb-desc").textContent = it.description || `Source: ${it.source === "upload" ? "Uploaded" : "Auto-indexed from production"} • ${it.created_at || ""}`;
}

window.openRefLightbox = (idx) => {
  const items = _filteredRefItems();
  if (!items.length) return;
  state.refLightboxItems = items;
  state.refLightboxIdx = Math.max(0, Math.min(idx, items.length - 1));
  document.getElementById("ref-lightbox-modal").classList.remove("hidden");
  renderRefLightboxContent();
};
window.closeRefLightbox = () => document.getElementById("ref-lightbox-modal").classList.add("hidden");
window.refLightboxStep = (dir) => {
  if (!state.refLightboxItems.length) return;
  state.refLightboxIdx = (state.refLightboxIdx + dir + state.refLightboxItems.length) % state.refLightboxItems.length;
  renderRefLightboxContent();
};
window.refLightboxSave = async () => {
  const it = state.refLightboxItems[state.refLightboxIdx];
  if (!it) return;
  const r = await fetch(`/api/reference-library/${encodeURIComponent(it.id)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: document.getElementById("rlb-name").value.trim(),
      webseries: document.getElementById("rlb-series").value.trim(),
      tags: document.getElementById("rlb-tags").value,
    }),
  });
  if (r.ok) {
    await loadReferenceLibrary();
    closeRefLightbox();
  }
};
window.refLightboxDelete = async () => {
  const it = state.refLightboxItems[state.refLightboxIdx];
  if (!it) return;
  const ok = await showConfirmModal({
    title: "Remove Character?",
    message: `Delete "${it.name}" from your Reference Library?`,
    confirmText: "Delete",
    danger: true,
  });
  if (!ok) return;
  await fetch(`/api/reference-library/${encodeURIComponent(it.id)}`, { method: "DELETE" });
  closeRefLightbox();
  showToast(`Removed "${it.name}" from Reference Library`, "success");
  await loadReferenceLibrary();
};

function renderReferences() {
  const data = state.refLibData || { items: [], webseries: [], all_tags: [] };
  const filtered = _filteredRefItems();
  return `
    <div class="w-full space-y-4">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <h1 class="text-2xl font-extrabold text-white">Reference Library (Cast &amp; Characters)</h1>
          <p class="text-xs text-slate-400 mt-0.5">All generated web-series &amp; short-film characters are auto-indexed here with tags. Upload custom cast sheets or reuse any character in new productions.</p>
        </div>
        <span class="text-xs font-semibold text-indigo-400">${filtered.length} of ${(data.items || []).length} characters</span>
      </div>

      <!-- Upload & Tag Character Card -->
      <div class="glass rounded-2xl p-4 space-y-3">
        <div class="text-xs font-bold uppercase tracking-wider text-indigo-400">Upload &amp; Tag Character Image</div>
        <div class="grid grid-cols-1 sm:grid-cols-12 gap-2.5 items-center">
          <input id="ref-up-file" type="file" accept="image/png,image/jpeg,image/webp" class="sm:col-span-3 text-xs text-slate-300 file:mr-2 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-bold file:bg-indigo-600 file:text-white hover:file:bg-indigo-500 cursor-pointer" />
          <input id="ref-up-name" placeholder="Character Name (e.g. Arjun)" class="sm:col-span-2 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
          <input id="ref-up-series" list="ref-series-list" placeholder="Web Series (optional)" class="sm:col-span-2 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
          <datalist id="ref-series-list">${(data.webseries || []).map((s) => `<option value="${s}"></option>`).join("")}</datalist>
          <input id="ref-up-tags" placeholder="Tags (e.g. male, lead, telugu, romcom)" class="sm:col-span-3 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
          <button onclick="uploadReferenceChar()" class="sm:col-span-2 py-2 px-3 rounded-xl lumina-grad text-xs font-bold text-white shadow-md">+ Upload &amp; Tag</button>
        </div>
        <input id="ref-up-desc" placeholder="Optional visual description / outfit notes..." class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-white" />
      </div>

      <!-- Type-Ahead Search + Series & Tag Filters -->
      <div class="glass rounded-2xl p-3.5 space-y-2.5">
        <div class="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
          <input value="${state.refSearch}" oninput="setRefSearch(this.value)" placeholder="Type-ahead search by character name, webseries, tags, or description..." class="sm:col-span-6 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500" />
          <select onchange="setRefSeriesFilter(this.value)" class="sm:col-span-3 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">
            <option value="all" ${state.refSeriesFilter === "all" ? "selected" : ""}>All Web Series</option>
            ${(data.webseries || []).map((s) => `<option value="${s}" ${state.refSeriesFilter === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
          <select onchange="setRefTagFilter(this.value)" class="sm:col-span-3 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">
            <option value="all" ${state.refTagFilter === "all" ? "selected" : ""}>All Tags</option>
            ${(data.all_tags || []).map((tg) => `<option value="${tg}" ${state.refTagFilter === tg ? "selected" : ""}>#${tg}</option>`).join("")}
          </select>
        </div>
        ${(data.all_tags || []).length ? `
          <div class="flex flex-wrap gap-1.5">
            <button onclick="setRefTagFilter('all')" class="px-2.5 py-0.5 rounded-full text-[10px] font-semibold ${state.refTagFilter === "all" ? "bg-indigo-600 text-white" : "bg-slate-800 text-slate-300"}">All</button>
            ${data.all_tags.slice(0, 20).map((tg) => `<button onclick="setRefTagFilter('${tg}')" class="px-2.5 py-0.5 rounded-full text-[10px] font-semibold ${state.refTagFilter === tg ? "bg-indigo-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"}">#${tg}</button>`).join("")}
          </div>` : ""}
      </div>

      <!-- Character Image Icon Grid -->
      ${filtered.length ? `
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-5 xl:grid-cols-7 gap-3">
          ${filtered.map((it, idx) => `
            <div class="glass rounded-xl overflow-hidden border border-slate-800 hover:border-indigo-400 transition flex flex-col">
              <button onclick="openRefLightbox(${idx})" class="block w-full text-left relative group bg-black">
                <img src="${it.image_url}" class="w-full h-40 object-contain cursor-zoom-in group-hover:scale-105 transition duration-200" />
                ${it.webseries ? `<span class="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded text-[9px] font-bold bg-indigo-600/90 text-white">${it.webseries}</span>` : ""}
              </button>
              <div class="p-2.5 flex-1 flex flex-col justify-between gap-1.5">
                <div class="font-bold text-xs text-white truncate" title="${it.name}">${it.name}</div>
                <div class="flex flex-wrap gap-1">
                  ${(it.tags || []).slice(0, 4).map((tg) => `<span class="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 text-[9px]">#${tg}</span>`).join("")}
                </div>
              </div>
            </div>`).join("")}
        </div>` : `<div class="glass rounded-2xl p-10 text-center text-xs text-slate-400">No characters found in Reference Library yet. Upload a character image above or create a Web Series / Short Film to auto-populate your cast!</div>`}
    </div>`;
}

function renderSignInGate() {
  return `
    <div class="min-h-[75vh] flex items-center justify-center">
      <div class="glass rounded-3xl max-w-md w-full p-8 text-center shadow-2xl space-y-5">
        <div class="w-14 h-14 mx-auto rounded-2xl lumina-grad flex items-center justify-center shadow-xl shadow-indigo-500/30">
          <i data-lucide="sparkles" class="w-7 h-7 text-white"></i>
        </div>
        <div>
          <h1 class="text-2xl font-extrabold lumina-text">Lumina Studio</h1>
          <p class="text-sm text-slate-400 mt-1.5">${t("hero_subtitle")}</p>
        </div>
        <p class="text-xs text-slate-400 leading-relaxed">Sign in to access your private studio workspace, multi-language productions, connected channels, and timeline projects.</p>
        <button onclick="openAuthModal()" class="w-full py-3 px-4 rounded-xl bg-white border border-slate-300 text-slate-900 font-semibold text-sm flex items-center justify-center gap-3 hover:bg-slate-50 transition shadow-md">
          <svg class="w-5 h-5" viewBox="0 0 24 24"><path fill="#4285F4" d="M23.745 12.27c0-.79-.07-1.54-.19-2.27h-11.3v4.51h6.47c-.29 1.48-1.14 2.73-2.4 3.58v3h3.86c2.26-2.09 3.56-5.17 3.56-8.82z"/><path fill="#34A853" d="M12.255 24c3.24 0 5.95-1.08 7.93-2.91l-3.86-3c-1.08.72-2.45 1.16-4.07 1.16-3.13 0-5.78-2.11-6.73-4.96h-3.98v3.09C3.515 21.3 7.565 24 12.255 24z"/><path fill="#FBBC05" d="M5.525 14.29c-.25-.72-.38-1.49-.38-2.29s.14-1.57.38-2.29V6.62h-3.98a11.86 11.86 0 000 10.76l3.98-3.09z"/><path fill="#EA4335" d="M12.255 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C18.205 1.19 15.495 0 12.255 0c-4.69 0-8.74 2.7-10.71 6.62l3.98 3.09c.95-2.85 3.6-4.96 6.73-4.96z"/></svg>
          <span>${t("sign_in_google")}</span>
        </button>
        <div class="pt-3 border-t border-slate-800/40 text-[11px] text-slate-400">
          Every account gets its own isolated workspace &bull; Multi-language UI &bull; 1080p/4K Cloud & Local Pipeline
        </div>
      </div>
    </div>`;
}

// ============================================================================
// IMAGE STUDIO (Prompt + All Styles Playground) & MUSIC STUDIO (Suno World Music)
// ============================================================================
const ALL_IMAGE_STYLES = [
  ["realistic", "🎬 Realistic"],
  ["anime", "🎌 2D Anime"],
  ["3d_pixar", "🧸 3D Pixar"],
  ["mythological_realism", "🔱 Mythological Realism"],
  ["psytrance_concert", "⚡ Psytrance Concert"],
  ["cyberpunk_scifi", "🌃 Cyberpunk Sci-Fi"],
  ["cartoon", "🎨 Cartoon"],
  ["watercolor", "🖌️ Watercolor"],
  ["claymation", "🧱 Claymation"],
  ["noir", "🎞️ Film Noir"],
];

const WORLD_MUSIC_GENRES = [
  ["classical", "🎻 Classical", "classical orchestral symphony, strings, piano, rich concert hall acoustics"],
  ["jazz", "🎷 Jazz", "smooth jazz, warm saxophone, upright bass, brushed drums, piano chords"],
  ["western", "🎸 Western / Country", "western acoustic guitar, warm folk Americana, melodic strumming, harmonica"],
  ["hindustani", "🪕 Hindustani Classical", "Hindustani classical raga, expressive sitar, tabla rhythm, bansuri flute, tanpura drone"],
  ["carnatic", "🪘 Carnatic Classical", "South Indian Carnatic classical, veena, violin, mridangam percussion, melodious raga"],
  ["bollywood", "🎬 Bollywood / Tollywood", "Indian cinema soundtrack, lush orchestral strings, dholak groove, vibrant melody"],
  ["psytrance", "⚡ Psytrance / EDM", "142 BPM psytrance festival anthem, rolling bassline, hypnotic synth arpeggios, lasers"],
  ["lofi", "🎧 Lo-Fi Chill", "warm lo-fi hip-hop beats, cozy electric piano, vinyl crackle, relaxing study vibe"],
  ["cinematic", "🎹 Cinematic Epic", "epic Hollywood film score, Hans Zimmer style brass, soaring strings, deep taiko drums"],
  ["afrobeat", "🥁 Afrobeat", "energetic West African Afrobeat, polyrhythmic percussion, groovy bass, vibrant brass"],
  ["latin", "💃 Latin / Flamenco", "passionate Spanish flamenco acoustic guitar, Latin percussion, rhythmic palmas"],
  ["east_asian", "🎋 East Asian Traditional", "serene Japanese koto, shakuhachi flute, Chinese guzheng, pentatonic atmospheric melody"],
  ["arabic", "🏜️ Middle Eastern / Arabic", "evocative Arabic oud, ney flute, darbuka percussion, mystical desert maqam melody"],
  ["celtic", "☘️ Celtic Folk", "uplifting Irish Celtic folk, fiddle, tin whistle, bodhran drum, acoustic guitar"],
  ["hiphop", "🎤 Hip-Hop / R&B", "modern crisp hip-hop and smooth R&B groove, deep 808 bass, atmospheric synth pads"],
  ["devotional", "🕉️ Devotional / Ambient", "sacred temple devotional ambient, temple bells, gentle flute, peaceful meditative drone"],
];

async function loadImageStudio() {
  try {
    const r = await fetch("/api/image-studio/list");
    if (r.ok) {
      const d = await r.json();
      const prevActive = (state.imgStudioActiveJobs || []).length;
      const prevCount = (state.imgStudioItems || []).length;
      state.imgStudioItems = d.items || [];
      state.imgStudioActiveJobs = d.active_jobs || [];
      const errs = d.recent_errors || [];
      if (state.imgStudioActiveJobs.length > 0) {
        if (!state.imgStudioTimer) {
          state.imgStudioTimer = setInterval(() => {
            if (state.view === "images") loadImageStudio();
          }, 2500);
        }
      } else {
        if (state.imgStudioTimer) { clearInterval(state.imgStudioTimer); state.imgStudioTimer = null; }
        if (prevActive > 0) {
          if (errs.length) showToast(errs[0].error || "Image generation failed.", "error");
          else if (state.imgStudioItems.length > prevCount) showToast("Image generation completed!", "success");
        }
      }
      if (state.view === "images") render();
    }
  } catch {}
}

const IMAGE_STUDIO_PRESETS = [
  { id: "anime_cinema", label: "🌸 Anime Cinematic", style: "anime", sample: "Vibrant Makoto Shinkai style anime scene, luminous golden-hour clouds, expressive character looking out over a sparkling coastal train station", lighting: "Golden Hour", camera: "35mm Cinema" },
  { id: "pixar_3d", label: "🧸 Pixar 3D", style: "pixar", sample: "Heartwarming Pixar-style 3D animated character with expressive eyes, rich subsurface skin shading, cozy sunlit workshop filled with whimsical inventions", lighting: "Soft Studio", camera: "50mm Portrait" },
  { id: "cinema_35mm", label: "🎥 35mm Cinema", style: "realistic", sample: "Ultra-photorealistic 35mm anamorphic film still, authentic natural skin texture, shallow depth of field bokeh, dramatic cinematic framing", lighting: "Golden Hour", camera: "35mm Cinema" },
  { id: "ghibli_paint", label: "🌿 Ghibli Storybook", style: "ghibli", sample: "Hand-painted Studio Ghibli inspired meadow cottage, billowing cumulus clouds, warm nostalgic gouache brushwork, gentle wind in the grass", lighting: "Natural Daylight", camera: "Wide Establishing" },
  { id: "product_luxury", label: "💎 Luxury Product", style: "realistic", sample: "Minimalist luxury commercial product photography on matte obsidian stone pedestal, crisp rim lighting, subtle water droplets, ultra-sharp 8K advertising frame", lighting: "Soft Studio", camera: "Macro Close-Up" },
  { id: "yt_thumbnail", label: "🔥 Viral Thumbnail", style: "realistic", sample: "High-contrast expressive YouTube thumbnail composition, bold subject foreground separation, dramatic teal-and-orange rim light, crisp focal clarity", lighting: "Dramatic Rim", camera: "85mm Bokeh" },
  { id: "cyberpunk_neon", label: "🌆 Cyberpunk Neon", style: "cyberpunk", sample: "Rain-slicked futuristic metropolis street at night, glowing holographic reflections on wet asphalt, cinematic atmospheric fog, rich magenta and cyan glow", lighting: "Neon Noir", camera: "35mm Cinema" },
  { id: "comic_novel", label: "💥 Comic / Graphic", style: "comic", sample: "Bold inked graphic novel panel, dynamic action framing, crisp halftone shading, vibrant heroic color palette, dramatic perspective", lighting: "Dramatic Rim", camera: "Low-Angle Hero" },
  { id: "royal_heritage", label: "🪷 Indian Heritage", style: "realistic", sample: "Regal golden-hour Indian palace courtyard with carved sandstone arches, warm marigold garlands, glowing brass diyas, cinematic 35mm depth", lighting: "Golden Hour", camera: "Wide Establishing" },
  { id: "oil_master", label: "🎨 Oil Painting", style: "oil_painting", sample: "Museum-grade classical oil painting with visible impasto brushwork, warm chiaroscuro Rembrandt lighting, rich textured canvas depth", lighting: "Chiaroscuro", camera: "50mm Portrait" },
  { id: "watercolor_art", label: "💧 Watercolor Kids", style: "watercolor", sample: "Delicate whimsical children's book watercolor illustration, soft pastel washes, gentle ink outlines, warm magical storybook atmosphere", lighting: "Natural Daylight", camera: "Wide Establishing" },
  { id: "arch_3d", label: "🏛️ Architecture 3D", style: "realistic", sample: "Photorealistic luxury modern architectural villa exterior at twilight, warm interior glow reflecting in infinity pool, crisp glass and timber details", lighting: "Golden Hour", camera: "Drone Aerial" },
];

window.setImgStudioMode = (mode) => { state.imgStudioMode = mode; render(); };
window.applyImgStudioPreset = (presetId) => {
  const p = IMAGE_STUDIO_PRESETS.find((x) => x.id === presetId);
  if (!p) return;
  state.imgStudioPreset = p.id;
  state.imgStudioStyle = p.style;
  state.imgStudioLighting = p.lighting;
  state.imgStudioCamera = p.camera;
  if (!state.imgStudioPrompt?.trim()) state.imgStudioPrompt = p.sample;
  render();
};
window.useImgStudioPresetSample = (presetId) => {
  const p = IMAGE_STUDIO_PRESETS.find((x) => x.id === presetId);
  if (!p) return;
  state.imgStudioPreset = p.id;
  state.imgStudioStyle = p.style;
  state.imgStudioLighting = p.lighting;
  state.imgStudioCamera = p.camera;
  state.imgStudioPrompt = p.sample;
  render();
};

window.onImgStudioPromptInput = (v) => { state.imgStudioPrompt = v; };
window.setImgStudioStyle = (st) => { state.imgStudioStyle = st; render(); };
window.setImgStudioModel = (m) => { state.imgStudioModel = m; render(); };
window.setImgStudioAspect = (a) => { state.imgStudioAspect = a; render(); };
window.setImgStudioCount = (c) => { state.imgStudioCount = c; render(); };

window.submitImageStudioGenerate = async () => {
  const rawPrompt = (document.getElementById("img-studio-prompt")?.value || state.imgStudioPrompt || "").trim();
  if (!rawPrompt) { showToast("Please enter an image prompt or click a preset first.", "error"); return; }
  const mods = [state.imgStudioLighting, state.imgStudioCamera].filter(Boolean).join(", ");
  const prompt = mods ? `${rawPrompt} (${mods})` : rawPrompt;
  state.imgStudioPrompt = rawPrompt;
  state.imgStudioBusy = true;
  render();
  try {
    const r = await fetch("/api/image-studio/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        prompt,
        style: state.imgStudioStyle,
        model: state.imgStudioModel,
        aspect: state.imgStudioAspect,
        count: state.imgStudioCount,
      }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !d.ok) {
      showToast(d.detail || "Image generation failed.", "error");
    } else {
      state.imgStudioActiveJobs = d.active_jobs || [];
      showToast(`Queued ${state.imgStudioCount} ${state.imgStudioStyle} image(s) — safe to navigate away!`, "success");
      await loadImageStudio();
    }
  } catch (e) {
    showToast(`Image generation error: ${e.message}`, "error");
  } finally {
    state.imgStudioBusy = false;
    render();
  }
};

window.generateImgStoryboardPlan = async () => {
  const text = (document.getElementById("sb-input-text")?.value || state.sbInputText || "").trim();
  if (!text) return showToast("Enter a Theme or paste a Complete Script first.", "error");
  state.sbInputText = text;
  state.sbBusy = "Planning visual storyboard shots with Gemini...";
  render();
  try {
    const pObj = IMAGE_STUDIO_PRESETS.find((x) => x.id === state.imgStudioPreset);
    const r = await fetch("/api/image-studio/storyboard-plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        input_mode: state.sbInputMode || "theme",
        text,
        style: state.imgStudioStyle || "anime",
        preset_label: pObj?.label || "",
        lighting: state.imgStudioLighting || "",
        camera: state.imgStudioCamera || "",
        aspect: state.imgStudioAspect || "16:9",
        shot_count: parseInt(document.getElementById("sb-shot-count")?.value || state.sbShotCount || "5", 10),
      }),
    });
    const d = await r.json();
    if (!r.ok || !d.ok) throw new Error(d.detail || "Storyboard plan failed");
    state.sbTitle = d.title || text.slice(0, 48);
    state.sbScenes = (d.scenes || []).map((s) => ({ ...s, image_file: "", image_url: "", busy: false }));
    showToast(`Created ${state.sbScenes.length}-shot ${state.imgStudioStyle} storyboard!`, "success");
  } catch (e) {
    showToast("Storyboard error: " + e.message, "error");
  } finally {
    state.sbBusy = "";
    render();
  }
};

window.updateSbSceneField = (idx, field, val) => {
  if (state.sbScenes && state.sbScenes[idx]) {
    state.sbScenes[idx][field] = field === "duration_sec" ? parseInt(val || "5", 10) : val;
  }
};

window.generateSingleSbFrame = async (idx) => {
  const sc = (state.sbScenes || [])[idx];
  if (!sc) return;
  sc.busy = true;
  render();
  try {
    const r = await fetch("/api/image-studio/storyboard-frame", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        scene: sc.scene || idx + 1,
        prompt: sc.visual_prompt,
        style: state.imgStudioStyle || "realistic",
        model: state.imgStudioModel || "gemini",
        aspect: state.imgStudioAspect || "16:9",
      }),
    });
    const d = await r.json();
    if (!r.ok || !d.ok) throw new Error(d.detail || "Frame generation failed");
    sc.image_file = d.file;
    sc.image_url = d.url;
    sc.elapsed_sec = d.elapsed_sec;
  } catch (e) {
    showToast(`Shot ${idx + 1} failed: ${e.message}`, "error");
  } finally {
    sc.busy = false;
    render();
  }
};

window.generateAllSbFrames = async () => {
  const scenes = state.sbScenes || [];
  if (!scenes.length) return showToast("Generate a storyboard plan first.", "error");
  state.sbBatchRunning = true;
  render();
  for (let i = 0; i < scenes.length; i++) {
    if (!state.sbBatchRunning) break;
    await window.generateSingleSbFrame(i);
  }
  state.sbBatchRunning = false;
  await loadImageStudio();
  showToast("All storyboard frames generated! Review them, then click Feed to Motion Video.", "success");
  render();
};

window.feedStoryboardToMotionVideo = async () => {
  const scenes = state.sbScenes || [];
  if (!scenes.length) return showToast("Create a storyboard first.", "error");
  const missing = scenes.filter((s) => !s.image_file).length;
  if (missing > 0 && !confirm(`${missing} shot(s) don't have generated frames yet (the worker will auto-generate missing ones). Continue to Motion Video?`)) {
    return;
  }
  state.sbBusy = "Sending approved storyboard & keyframes to Motion Video worker...";
  render();
  try {
    const r = await fetch("/api/image-studio/storyboard-to-video", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: (document.getElementById("sb-prod-title")?.value || state.sbTitle || "Storyboard Film").trim(),
        style: state.imgStudioStyle || "realistic",
        aspect: state.imgStudioAspect || "16:9",
        language: document.getElementById("sb-prod-lang")?.value || "English",
        video_type: document.getElementById("sb-prod-type")?.value || "shortfilm",
        scenes,
      }),
    });
    const d = await r.json();
    if (!r.ok || !d.ok) throw new Error(d.detail || "Failed to launch motion video");
    showToast(`🚀 Launched "${d.title}" (${d.scenes} pre-locked storyboard frames) straight to Motion Video!`, "success");
    state.selectedProdId = d.production_id;
    navigate("workflow");
  } catch (e) {
    showToast("Launch error: " + e.message, "error");
  } finally {
    state.sbBusy = "";
    render();
  }
};

window.deleteImageStudioItem = async (fname) => {
  const ok = await showConfirmModal({
    title: "Delete Image",
    message: `Permanently delete "${fname}" from Image Studio?`,
    confirmText: "Delete",
    danger: true,
  });
  if (!ok) return;
  await fetch(`/api/image-studio/${encodeURIComponent(fname)}`, { method: "DELETE" });
  state.imgStudioItems = (state.imgStudioItems || []).filter((x) => x.file !== fname);
  render();
};

window.copyImageStudioPrompt = (idx) => {
  const it = (state.imgStudioItems || [])[idx];
  if (!it) return;
  state.imgStudioPrompt = it.prompt || "";
  if (it.style) state.imgStudioStyle = it.style;
  render();
  showToast("Prompt & style loaded into editor!", "info");
};

window.openImageStudioZoom = (idx) => {
  const it = (state.imgStudioItems || [])[idx];
  if (!it) return;
  const items = (state.imgStudioItems || []).map((x) => ({
    name: `${x.style} • ${x.model} • ${x.aspect} (${x.elapsed_sec || 0}s)`,
    kind: "image",
    url: x.url,
    prompt: x.prompt || "",
    enhanced_prompt: x.enhanced_prompt || "",
    title: x.file || "",
  }));
  state.lightboxItems = items;
  state.lightboxIdx = idx;
  state.lbItems = items;
  state.lbIdx = idx;
  state.lbProdId = "";
  const modal = document.getElementById("lightbox-modal");
  if (modal) {
    modal.classList.remove("hidden");
    renderLightboxContent();
  }
};

function renderImageStudio() {
  const items = state.imgStudioItems || [];
  const mode = state.imgStudioMode || "single";
  const sbScenes = state.sbScenes || [];
  const escHtml = (s) => String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const lightings = ["", "Golden Hour", "Soft Studio", "Neon Noir", "Natural Daylight", "Dramatic Rim", "Chiaroscuro"];
  const cameras = ["", "35mm Cinema", "50mm Portrait", "85mm Bokeh", "Wide Establishing", "Macro Close-Up", "Drone Aerial", "Low-Angle Hero"];

  const presetPickerHtml = `
    <div>
      <div class="flex items-center justify-between mb-2">
        <label class="text-xs font-semibold uppercase tracking-wider text-slate-400">✨ 1-Click Style Presets (Anime, Pixar 3D, Cinema, Product, Heritage...)</label>
        <span class="text-[11px] text-slate-400">Click to apply style • Double-click or click "Sample" to autofill prompt</span>
      </div>
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-2">
        ${IMAGE_STUDIO_PRESETS.map((p) => `
          <div class="rounded-xl p-2 border transition cursor-pointer ${state.imgStudioPreset === p.id ? "bg-indigo-600/20 border-indigo-400" : "bg-slate-900/70 border-slate-800 hover:border-slate-600"}" onclick="applyImgStudioPreset('${p.id}')">
            <div class="text-xs font-bold text-white truncate">${p.label}</div>
            <div class="flex items-center justify-between mt-1">
              <span class="text-[10px] text-slate-400">${p.style}</span>
              ${mode === "single" ? `<button onclick="event.stopPropagation(); useImgStudioPresetSample('${p.id}')" class="text-[10px] text-indigo-400 hover:text-indigo-300 font-semibold">Sample</button>` : ""}
            </div>
          </div>`).join("")}
      </div>
    </div>

    <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
      <div>
        <label class="text-[11px] font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">Lighting Mood</label>
        <div class="flex flex-wrap gap-1.5">
          ${lightings.map((l) => `
            <button onclick="state.imgStudioLighting='${l}'; render();" class="chip px-2.5 py-1 rounded-lg text-[11px] font-semibold border border-slate-700/80 ${(state.imgStudioLighting || "") === l ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${l || "Auto"}</button>`).join("")}
        </div>
      </div>
      <div>
        <label class="text-[11px] font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">Camera Lens / Angle</label>
        <div class="flex flex-wrap gap-1.5">
          ${cameras.map((c) => `
            <button onclick="state.imgStudioCamera='${c}'; render();" class="chip px-2.5 py-1 rounded-lg text-[11px] font-semibold border border-slate-700/80 ${(state.imgStudioCamera || "") === c ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${c || "Auto"}</button>`).join("")}
        </div>
      </div>
    </div>`;

  return `
    <div class="w-full max-w-full overflow-x-hidden space-y-5">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 class="text-2xl font-extrabold text-white flex items-center gap-2.5">
            <i data-lucide="image-plus" class="w-6 h-6 text-indigo-400"></i> Image Studio &amp; Visual Storyboard
          </h1>
          <p class="text-sm text-slate-400 mt-1">Generate standalone Anime, Pixar 3D, Cinema, or Product images with 1-click presets — or build a full visual storyboard from a Theme/Script and feed it straight to Motion Video.</p>
        </div>
        <div class="flex items-center gap-2">
          <button onclick="setImgStudioMode('single')" class="px-3.5 py-2 rounded-xl text-xs font-bold border transition ${mode === "single" ? "bg-indigo-600 text-white border-indigo-400" : "bg-slate-900 text-slate-300 border-slate-700 hover:border-slate-500"}">🎨 Quick Image &amp; Presets</button>
          <button onclick="setImgStudioMode('storyboard')" class="px-3.5 py-2 rounded-xl text-xs font-bold border transition ${mode === "storyboard" ? "bg-fuchsia-600 text-white border-fuchsia-400" : "bg-slate-900 text-slate-300 border-slate-700 hover:border-slate-500"}">🎬 Storyboard → Motion Video</button>
        </div>
      </div>

      ${mode === "storyboard" ? `
        <div class="glass rounded-2xl p-5 space-y-4 border border-fuchsia-500/30">
          ${presetPickerHtml}

          <div class="grid grid-cols-1 md:grid-cols-3 gap-3 pt-1">
            <div>
              <label class="text-[11px] font-bold uppercase text-slate-400 block mb-1.5">Input Mode</label>
              <div class="grid grid-cols-2 gap-1.5">
                <button onclick="state.sbInputMode='theme'; render();" class="chip py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${(state.sbInputMode || "theme") === "theme" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">💡 From Theme</button>
                <button onclick="state.sbInputMode='script'; render();" class="chip py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.sbInputMode === "script" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">📜 Full Script</button>
              </div>
            </div>
            <div>
              <label class="text-[11px] font-bold uppercase text-slate-400 block mb-1.5">Image Engine &amp; Aspect</label>
              <div class="grid grid-cols-2 gap-1.5">
                <select onchange="setImgStudioModel(this.value)" class="px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-white">
                  <option value="gemini" ${state.imgStudioModel === "gemini" ? "selected" : ""}>✨ Gemini Cloud</option>
                  <option value="zimage" ${state.imgStudioModel === "zimage" ? "selected" : ""}>⚡ Z-Image GPU</option>
                  <option value="flux" ${state.imgStudioModel === "flux" ? "selected" : ""}>🔥 FLUX GPU</option>
                  <option value="qwen" ${state.imgStudioModel === "qwen" ? "selected" : ""}>🖌 Qwen Edit</option>
                </select>
                <select onchange="setImgStudioAspect(this.value)" class="px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-white">
                  <option value="16:9" ${state.imgStudioAspect === "16:9" ? "selected" : ""}>16:9 Landscape</option>
                  <option value="9:16" ${state.imgStudioAspect === "9:16" ? "selected" : ""}>9:16 Vertical</option>
                  <option value="1:1" ${state.imgStudioAspect === "1:1" ? "selected" : ""}>1:1 Square</option>
                </select>
              </div>
            </div>
            <div>
              <label class="text-[11px] font-bold uppercase text-slate-400 block mb-1.5">Number of Storyboard Shots</label>
              <select id="sb-shot-count" onchange="state.sbShotCount=this.value" class="w-full px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-white">
                ${[3, 4, 5, 6, 8, 10, 12].map((n) => `<option value="${n}" ${String(state.sbShotCount || "5") === String(n) ? "selected" : ""}>${n} Shots (~${n * 5}s video)</option>`).join("")}
              </select>
            </div>
          </div>

          <div>
            <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">
              ${(state.sbInputMode || "theme") === "script" ? "Paste Complete Script / Narration" : "Enter Storyboard Theme or Idea"}
            </label>
            <textarea id="sb-input-text" rows="4" oninput="state.sbInputText=this.value" placeholder="${(state.sbInputMode || "theme") === "script" ? "Paste your full narration, dialogue, or scene-by-scene script here..." : "e.g. A young inventor in a Pixar 3D world builds a tiny solar robot that brings rain back to a dry village..."}" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-fuchsia-500">${escHtml(state.sbInputText || "")}</textarea>
          </div>

          <div class="flex flex-wrap items-center gap-3">
            <button onclick="generateImgStoryboardPlan()" ${state.sbBusy ? "disabled" : ""} class="px-5 py-2.5 rounded-xl bg-gradient-to-r from-fuchsia-600 to-indigo-600 text-white text-xs font-extrabold hover:opacity-95 transition">
              ${state.sbBusy ? `⏳ ${escHtml(state.sbBusy)}` : `✨ Step 1: Generate ${state.imgStudioStyle} Storyboard Plan`}
            </button>
            ${sbScenes.length ? `
              <button onclick="generateAllSbFrames()" ${state.sbBatchRunning ? "disabled" : ""} class="px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-extrabold transition">
                ${state.sbBatchRunning ? "⏳ Rendering Frames..." : `🖼️ Step 2: Generate All ${sbScenes.length} Frames`}
              </button>` : ""}
          </div>
        </div>

        ${sbScenes.length ? `
          <div class="glass rounded-2xl p-5 space-y-4 border border-emerald-500/30">
            <div class="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-800">
              <div class="flex flex-wrap items-center gap-2 flex-1 min-w-[240px]">
                <input id="sb-prod-title" value="${escHtml(state.sbTitle || "Storyboard Film")}" oninput="state.sbTitle=this.value" class="px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-sm font-bold text-white min-w-[220px]" />
                <select id="sb-prod-type" class="px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-white">
                  <option value="shortfilm">Short Film</option>
                  <option value="documentary">Documentary</option>
                  <option value="skit">Reel / Short</option>
                  <option value="advertising">Advertising</option>
                  <option value="education">Education</option>
                  <option value="event_film">Weddings &amp; Events</option>
                </select>
                <select id="sb-prod-lang" class="px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-white">
                  ${["English", "Telugu", "Hindi", "Tamil", "Kannada", "Malayalam", "Spanish", "French", "Japanese", "Korean"].map((l) => `<option value="${l}">${l}</option>`).join("")}
                </select>
              </div>
              <button onclick="feedStoryboardToMotionVideo()" ${state.sbBusy ? "disabled" : ""} class="px-5 py-2.5 rounded-xl bg-gradient-to-r from-emerald-500 to-indigo-600 text-white text-xs font-extrabold shadow-lg hover:opacity-95 transition">
                🚀 Step 3: Feed Storyboard → Produce Motion Video
              </button>
            </div>

            <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
              ${sbScenes.map((sc, idx) => `
                <div class="rounded-2xl bg-slate-950/70 border ${sc.image_url ? "border-emerald-500/40" : "border-slate-800"} overflow-hidden flex flex-col">
                  <div class="relative h-48 bg-slate-900 flex items-center justify-center">
                    ${sc.busy ? `<div class="text-xs font-bold text-indigo-400 animate-pulse">⏳ Generating Shot ${idx + 1}...</div>`
                      : sc.image_url ? `<img src="${sc.image_url}" class="w-full h-full object-contain" />`
                      : `<div class="text-xs text-slate-500 px-4 text-center">Click Generate Frame below to preview Shot ${idx + 1}</div>`}
                    <span class="absolute top-2 left-2 px-2 py-0.5 rounded-md bg-black/70 text-[10px] font-bold text-white">Shot ${idx + 1} • ${sc.duration_sec || 5}s</span>
                    ${sc.elapsed_sec ? `<span class="absolute top-2 right-2 px-1.5 py-0.5 rounded-md bg-emerald-500/80 text-[10px] font-bold text-white">⏱ ${sc.elapsed_sec}s</span>` : ""}
                  </div>
                  <div class="p-3 space-y-2 flex-1 flex flex-col">
                    <div class="flex items-center justify-between gap-2">
                      <input value="${escHtml(sc.title || `Shot ${idx + 1}`)}" oninput="updateSbSceneField(${idx},'title',this.value)" class="flex-1 bg-transparent text-xs font-bold text-white border-b border-slate-800 focus:border-indigo-500 outline-none" />
                      <button onclick="generateSingleSbFrame(${idx})" ${sc.busy ? "disabled" : ""} class="px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-[11px] font-bold text-white shrink-0">
                        ${sc.image_url ? "🔄 Regen" : "✨ Generate"}
                      </button>
                    </div>
                    <input value="${escHtml(sc.camera_motion || "")}" oninput="updateSbSceneField(${idx},'camera_motion',this.value)" placeholder="Camera motion..." class="w-full px-2 py-1 rounded-lg bg-slate-900 border border-slate-800 text-[11px] text-cyan-300" />
                    <textarea rows="2" oninput="updateSbSceneField(${idx},'narration',this.value)" placeholder="Narration / dialogue..." class="w-full px-2 py-1 rounded-lg bg-slate-900 border border-slate-800 text-[11px] text-slate-200">${escHtml(sc.narration || "")}</textarea>
                    <textarea rows="3" oninput="updateSbSceneField(${idx},'visual_prompt',this.value)" placeholder="Visual prompt..." class="w-full px-2 py-1 rounded-lg bg-slate-900 border border-slate-800 text-[11px] text-slate-400">${escHtml(sc.visual_prompt || "")}</textarea>
                  </div>
                </div>`).join("")}
            </div>
          </div>` : ""}
      ` : `
        <div class="glass rounded-2xl p-5 space-y-4">
          ${presetPickerHtml}

          <div>
            <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">Image Prompt</label>
            <textarea id="img-studio-prompt" rows="3" oninput="onImgStudioPromptInput(this.value)" placeholder="Describe your scene, subject, lighting, camera angle (or click Sample on any preset above)..." class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-indigo-500">${escHtml(state.imgStudioPrompt)}</textarea>
          </div>

          <div>
            <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-2">Visual Style (All 10 Available Styles)</label>
            <div class="flex flex-wrap gap-1.5">
              ${ALL_IMAGE_STYLES.map(([id, label]) => `
                <button onclick="setImgStudioStyle('${id}')" class="chip px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.imgStudioStyle === id ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${label}</button>
              `).join("")}
            </div>
          </div>

          <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div>
              <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-2">Model</label>
              <div class="grid grid-cols-2 gap-1.5">
                ${[
                  ["zimage", "⚡ Z-Image (GPU)"],
                  ["flux", "🔥 FLUX (GPU)"],
                  ["gemini", "✨ Gemini Cloud"],
                  ["qwen", "🖌 Qwen Edit"],
                ].map(([id, label]) => `
                  <button onclick="setImgStudioModel('${id}')" class="chip py-1.5 px-2 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.imgStudioModel === id ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${label}</button>
                `).join("")}
              </div>
            </div>
            <div>
              <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-2">Aspect Ratio</label>
              <div class="grid grid-cols-4 gap-1.5">
                ${["16:9", "9:16", "1:1", "4:3"].map((ar) => `
                  <button onclick="setImgStudioAspect('${ar}')" class="chip py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.imgStudioAspect === ar ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${ar}</button>
                `).join("")}
              </div>
            </div>
            <div>
              <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-2">Variations</label>
              <div class="grid grid-cols-4 gap-1.5">
                ${[1, 2, 3, 4].map((c) => `
                  <button onclick="setImgStudioCount(${c})" class="chip py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.imgStudioCount === c ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${c}x</button>
                `).join("")}
              </div>
            </div>
          </div>

          <button onclick="submitImageStudioGenerate()" ${state.imgStudioBusy ? "disabled" : ""} class="w-full py-3 rounded-xl lumina-grad text-sm font-bold text-white shadow-lg shadow-indigo-500/25 hover:opacity-95 transition flex items-center justify-center gap-2 ${state.imgStudioBusy ? "opacity-70 cursor-wait" : ""}">
            <i data-lucide="${state.imgStudioBusy ? "loader-2" : "sparkles"}" class="w-4 h-4 ${state.imgStudioBusy ? "animate-spin" : ""}"></i>
            ${state.imgStudioBusy ? `Generating ${state.imgStudioCount} ${state.imgStudioStyle} image(s) with ${state.imgStudioModel}...` : `Generate ${state.imgStudioCount} Image${state.imgStudioCount > 1 ? "s" : ""}`}
          </button>
        </div>
      `}

      ${(items.length || (state.imgStudioActiveJobs || []).length) ? (() => {
        const groups = [];
        const gMap = {};
        const ensureG = (key, meta) => {
          if (gMap[key] === undefined) {
            gMap[key] = groups.length;
            groups.push({ key, ...meta, items: [], pending: 0, elapsed_sec: 0, running: false });
          }
          return groups[gMap[key]];
        };
        (state.imgStudioActiveJobs || []).forEach((aj) => {
          const g = ensureG(aj.job_id, { prompt: aj.prompt, style: aj.style, model: aj.model, aspect: aj.aspect });
          g.running = true;
          g.pending = Math.max(1, (aj.count || 1) - (aj.done || 0));
          g.elapsed_sec = aj.elapsed_sec || 0;
        });
        items.forEach((it, flatIdx) => {
          const k = it.batch_id || `${it.prompt || ""}|${it.style || ""}|${it.model || ""}|${it.aspect || ""}`;
          ensureG(k, { prompt: it.prompt || it.file, style: it.style, model: it.model, aspect: it.aspect }).items.push({ it, flatIdx });
        });
        const anyMulti = groups.some((g) => (g.items.length + g.pending) > 1);
        const outerGrid = anyMulti
          ? "grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3 items-stretch"
          : "grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-3 items-stretch";
        return `
        <div class="${outerGrid}">
          ${groups.map((g) => {
            const totalSlots = g.items.length + g.pending;
            const multi = totalSlots > 1;
            const borderCls = g.running ? "border-indigo-500 bg-indigo-500/5" : "border-indigo-400/40 bg-slate-900/15";
            return `
            <fieldset class="rounded-2xl border ${borderCls} px-3 pb-3 pt-2 min-w-0">
              <legend class="px-2 text-[11px] font-bold ${g.running ? "text-indigo-400" : "text-indigo-500"} tracking-tight truncate max-w-full" title="${escHtml(g.prompt)}">${escHtml((g.prompt || "Generated Image").slice(0, 44))}${multi ? ` <span class="text-[10px] font-semibold text-slate-400">(${totalSlots} variations)</span>` : ""}${g.running ? ` <span class="text-[10px] font-semibold text-indigo-400">• In Progress</span>` : ""}</legend>
              <div class="grid ${multi ? "grid-cols-2" : "grid-cols-1"} gap-2.5">
                ${g.items.map(({ it, flatIdx }) => `
                  <div class="rounded-xl overflow-hidden border border-slate-800 hover:border-indigo-400 flex flex-col">
                    <button onclick="openImageStudioZoom(${flatIdx})" class="block w-full text-left bg-slate-950/15">
                      <img src="${it.url}" class="w-full h-48 object-contain cursor-zoom-in" />
                    </button>
                    <div class="p-2 bg-slate-900 border-t border-slate-800 space-y-1.5">
                      <div class="flex items-center justify-between gap-1">
                        <div class="text-[11px] font-semibold truncate text-white" title="${escHtml(it.file)}">${escHtml(it.file)}</div>
                        <div class="flex items-center gap-1 shrink-0">
                          ${it.elapsed_sec ? `<span title="Actual render time" class="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-500 border border-emerald-500/30 text-[10px] font-bold shrink-0">⏱ ${fmtSec(it.elapsed_sec)}</span>` : ""}
                          <a href="${it.url}" download="${it.file}" title="Download PNG" class="p-1 rounded hover:bg-emerald-500/20 text-slate-400 hover:text-emerald-500 transition shrink-0"><i data-lucide="download" class="w-3 h-3"></i></a>
                          <button onclick="deleteImageStudioItem('${it.file}')" title="Delete ${escHtml(it.file)}" class="p-1 rounded hover:bg-rose-500/20 text-slate-400 hover:text-rose-500 transition shrink-0"><i data-lucide="trash-2" class="w-3 h-3"></i></button>
                        </div>
                      </div>
                      <div class="flex flex-wrap items-center gap-1">
                        <span class="px-1.5 py-0.5 rounded bg-slate-800 text-[10px] font-semibold text-slate-300">${escHtml(it.style)}</span>
                        <span class="px-1.5 py-0.5 rounded bg-slate-800 text-[10px] font-semibold text-indigo-400">${escHtml(it.model)} • ${escHtml(it.aspect)}</span>
                        <button onclick="copyImageStudioPrompt(${flatIdx})" title="Load prompt & style into editor" class="ml-auto px-1.5 py-0.5 rounded bg-indigo-500/15 hover:bg-indigo-500/30 border border-indigo-500/30 text-[10px] font-semibold text-indigo-400">Reuse</button>
                      </div>
                    </div>
                  </div>`).join("")}
                ${Array.from({ length: g.pending }).map((_, pi) => `
                  <div class="rounded-xl border border-indigo-500/40 bg-indigo-500/10 h-56 flex flex-col items-center justify-center gap-2 text-center p-4">
                    <div class="w-7 h-7 rounded-full border-2 border-indigo-400 border-t-transparent animate-spin"></div>
                    <div class="text-xs font-bold text-indigo-400">${pi === 0 ? "Generating..." : "Queued..."}</div>
                    <div class="text-[10px] text-slate-400">⏱ ${fmtSec(g.elapsed_sec || 0)} • ${escHtml(g.model)}</div>
                  </div>`).join("")}
              </div>
            </fieldset>`;
          }).join("")}
        </div>`;
      })() : `<div class="glass rounded-2xl p-10 text-center text-sm text-slate-400">No images generated yet — click any Style Preset above (Anime, Pixar 3D, 35mm Cinema...) or switch to <strong>Storyboard → Motion Video</strong>!</div>`}
    </div>`;
}

async function loadMusicStudio() {
  try {
    const r = await fetch("/api/music-studio/list");
    if (r.ok) {
      const d = await r.json();
      state.musicStudioItems = d.items || [];
      if (state.view === "music") render();
    }
  } catch {}
}

window.onMusicStudioPromptInput = (v) => { state.musicStudioPrompt = v; };
window.onMusicStudioTitleInput = (v) => { state.musicStudioTitle = v; };
window.onMusicStudioLyricsInput = (v) => { state.musicStudioLyrics = v; };
window.setMusicStudioGenre = (g) => { state.musicStudioGenre = g; render(); };
window.setMusicStudioInstrumental = (flag) => { state.musicStudioInstrumental = flag; render(); };
window.setMusicStudioLang = (lg) => { state.musicStudioLang = lg; render(); };

window.submitMusicStudioGenerate = async () => {
  const prompt = (document.getElementById("music-studio-prompt")?.value || state.musicStudioPrompt || "").trim();
  if (!prompt) { showToast("Please describe the music mood or theme first.", "error"); return; }
  state.musicStudioPrompt = prompt;
  const genreTuple = WORLD_MUSIC_GENRES.find(([id]) => id === state.musicStudioGenre) || WORLD_MUSIC_GENRES[0];
  state.musicStudioBusy = true;
  render();
  try {
    const r = await fetch("/api/music-studio/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: (document.getElementById("music-studio-title")?.value || state.musicStudioTitle || "").trim() || prompt.slice(0, 48),
        prompt,
        genre: genreTuple[0],
        tags: genreTuple[2],
        instrumental: state.musicStudioInstrumental,
        language: state.musicStudioLang,
        lyrics: (document.getElementById("music-studio-lyrics")?.value || state.musicStudioLyrics || "").trim(),
      }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !d.ok) {
      showToast(d.detail || "Suno music generation failed.", "error");
    } else {
      state.musicStudioItems = d.items || state.musicStudioItems;
      showToast(`Suno track generated (${d.created?.duration_sec || 0}s)!`, "success");
    }
  } catch (e) {
    showToast(`Music generation error: ${e.message}`, "error");
  } finally {
    state.musicStudioBusy = false;
    render();
  }
};

window.deleteMusicStudioItem = async (fname) => {
  const ok = await showConfirmModal({
    title: "Delete Music Track",
    message: `Permanently delete "${fname}" from Music Studio?`,
    confirmText: "Delete",
    danger: true,
  });
  if (!ok) return;
  await fetch(`/api/music-studio/${encodeURIComponent(fname)}`, { method: "DELETE" });
  state.musicStudioItems = (state.musicStudioItems || []).filter((x) => x.file !== fname);
  render();
};

function renderMusicStudio() {
  const items = state.musicStudioItems || [];
  const escHtml = (s) => String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const escAttr = (s) => escHtml(s).replace(/"/g, "&quot;");
  return `
    <div class="w-full max-w-full overflow-x-hidden space-y-5">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 class="text-2xl font-extrabold text-white flex items-center gap-2.5">
            <i data-lucide="music" class="w-6 h-6 text-indigo-400"></i> Music Studio (Suno World &amp; Genre)
          </h1>
          <p class="text-sm text-slate-400 mt-1">Compose studio-quality instrumental BGM or full vocal songs across Classical, Jazz, Western, Hindustani, Carnatic, and global genres.</p>
        </div>
        <div class="text-xs text-slate-400 font-semibold">${items.length} track${items.length === 1 ? "" : "s"}</div>
      </div>

      <div class="glass rounded-2xl p-5 space-y-4">
        <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div class="md:col-span-2">
            <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">Music Prompt / Mood / Theme</label>
            <textarea id="music-studio-prompt" rows="2" oninput="onMusicStudioPromptInput(this.value)" placeholder="e.g. Peaceful monsoon evening raga on sitar and soft tabla, or upbeat Friday night jazz lounge..." class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-indigo-500">${escHtml(state.musicStudioPrompt)}</textarea>
          </div>
          <div>
            <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">Track Title (Optional)</label>
            <input id="music-studio-title" value="${escAttr(state.musicStudioTitle)}" oninput="onMusicStudioTitleInput(this.value)" placeholder="e.g. Monsoon Sitar Reverie" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-indigo-500" />
          </div>
        </div>

        <div>
          <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-2">World &amp; Genre Music Type (16 Styles)</label>
          <div class="flex flex-wrap gap-1.5">
            ${WORLD_MUSIC_GENRES.map(([id, label]) => `
              <button onclick="setMusicStudioGenre('${id}')" class="chip px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.musicStudioGenre === id ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${label}</button>
            `).join("")}
          </div>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-2">Vocals Mode</label>
            <div class="grid grid-cols-2 gap-2">
              <button onclick="setMusicStudioInstrumental(true)" class="chip py-2 rounded-xl text-xs font-semibold border border-slate-700/80 ${state.musicStudioInstrumental ? "chip-active" : "bg-slate-900/70 text-slate-300"}">🎵 Instrumental Only</button>
              <button onclick="setMusicStudioInstrumental(false)" class="chip py-2 rounded-xl text-xs font-semibold border border-slate-700/80 ${!state.musicStudioInstrumental ? "chip-active" : "bg-slate-900/70 text-slate-300"}">🎤 With Vocals / Song</button>
            </div>
          </div>
          ${!state.musicStudioInstrumental ? `
            <div>
              <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-2">Vocal Language</label>
              <div class="flex flex-wrap gap-1.5">
                ${["English", "Telugu", "Hindi", "Tamil", "Spanish", "Japanese", "Arabic"].map((lg) => `
                  <button onclick="setMusicStudioLang('${lg}')" class="chip px-2.5 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.musicStudioLang === lg ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${lg}</button>
                `).join("")}
              </div>
            </div>` : `<div></div>`}
        </div>

        ${!state.musicStudioInstrumental ? `
          <div>
            <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">Custom Lyrics <span class="text-slate-500 font-normal normal-case">(Optional — leave blank for Suno to write lyrics automatically)</span></label>
            <textarea id="music-studio-lyrics" rows="3" oninput="onMusicStudioLyricsInput(this.value)" placeholder="[Verse 1] ..." class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3.5 py-2 text-xs text-white focus:outline-none focus:border-indigo-500">${escHtml(state.musicStudioLyrics)}</textarea>
          </div>` : ""}

        <button onclick="submitMusicStudioGenerate()" ${state.musicStudioBusy ? "disabled" : ""} class="w-full py-3 rounded-xl lumina-grad text-sm font-bold text-white shadow-lg shadow-indigo-500/25 hover:opacity-95 transition flex items-center justify-center gap-2 ${state.musicStudioBusy ? "opacity-70 cursor-wait" : ""}">
          <i data-lucide="${state.musicStudioBusy ? "loader-2" : "music"}" class="w-4 h-4 ${state.musicStudioBusy ? "animate-spin" : ""}"></i>
          ${state.musicStudioBusy ? `Composing Suno ${state.musicStudioGenre} track (~45–90s)...` : `Generate Suno Music Track`}
        </button>
      </div>

      ${items.length ? `
        <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          ${items.map((it) => `
            <div class="glass rounded-2xl p-4 border border-slate-800 hover:border-indigo-400 transition space-y-3">
              <div class="flex items-start justify-between gap-2">
                <div class="min-w-0">
                  <div class="text-sm font-bold text-white truncate">${escHtml(it.title || it.file)}</div>
                  <div class="flex flex-wrap gap-1 mt-1">
                    <span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-500/20 text-indigo-400">${escHtml(it.genre)}</span>
                    <span class="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-slate-800 text-slate-300">${it.instrumental ? "Instrumental" : `Vocals (${escHtml(it.language || "Auto")})`}</span>
                    ${it.duration_sec ? `<span class="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-500/15 text-emerald-500">${it.duration_sec}s</span>` : ""}
                  </div>
                </div>
                <div class="flex items-center gap-1 shrink-0">
                  <a href="${it.url}" download="${it.file}" title="Download MP3" class="px-2 py-1 rounded-lg bg-slate-800 hover:bg-emerald-600 text-xs font-bold text-slate-300 hover:text-white">↓ MP3</a>
                  <button onclick="deleteMusicStudioItem('${it.file}')" title="Delete" class="px-2 py-1 rounded-lg bg-slate-800 hover:bg-rose-600 text-xs text-slate-400 hover:text-white">✕</button>
                </div>
              </div>
              <audio controls src="${it.url}" class="w-full h-9"></audio>
              <div class="text-[11px] text-slate-400 line-clamp-2" title="${escHtml(it.prompt)}">${escHtml(it.prompt)}</div>
            </div>`).join("")}
        </div>
      ` : `<div class="glass rounded-2xl p-10 text-center text-sm text-slate-400">No music tracks yet — pick Classical, Jazz, Western, Hindustani, Carnatic, or any world genre above and click <strong>Generate Suno Music Track</strong>!</div>`}
    </div>`;
}

const DUBBING_LANGUAGES = ["Telugu", "Hindi", "Tamil", "English", "Kannada", "Malayalam", "Spanish", "French", "German", "Japanese", "Korean", "Arabic"];

async function loadDubbingScreen(silent = false) {
  try {
    if (!state.dashboard) await loadDashboard();
    const prods = state.dashboard?.productions || [];
    if (!state.dubProdId && prods.length) state.dubProdId = prods[0].id;
    if (state.dubProdId) {
      const r = await fetch(`/api/dubbing/${encodeURIComponent(state.dubProdId)}`);
      if (r.ok) {
        const prevStatus = state.dubWorkflow?.status;
        state.dubWorkflow = await r.json();
        const stages = state.dubWorkflow.stages || [];
        if (state.dubSelectedLangIdx >= stages.length) state.dubSelectedLangIdx = 0;
        // Auto-manage background polling so Ctrl+F5 or tab switches always reconnect live!
        if (state.dubWorkflow.status === "running") {
          state.dubBusy = true;
          if (!state.dubTimer) {
            state.dubTimer = setInterval(() => {
              if (state.view === "dubbing") loadDubbingScreen(true);
            }, 2500);
          }
        } else {
          state.dubBusy = false;
          if (state.dubTimer) { clearInterval(state.dubTimer); state.dubTimer = null; }
          if (prevStatus === "running" && state.dubWorkflow.status === "completed") {
            showToast("All language dubs completed and ready to publish!", "success");
          }
        }
      }
    }
    if (state.view === "dubbing") {
      if (silent && state.dubDetailTab === "logs") {
        const pre = document.getElementById("dub-logs-pre");
        if (pre) {
          pre.textContent = (state.dubWorkflow?.logs || ["No live dubbing logs yet."]).join("\n");
          pre.scrollTop = pre.scrollHeight;
        }
        const cnt = document.getElementById("dub-logs-cnt");
        if (cnt) cnt.textContent = String((state.dubWorkflow?.logs || []).length);
        const el = document.getElementById("dub-elapsed");
        if (el) el.textContent = fmtSec(state.dubWorkflow?.elapsed_sec || 0);
        return;
      }
      render();
    }
  } catch {}
}

window.setDubSearch = (q) => { state.dubSearch = q.toLowerCase(); render(); };
window.selectDubLangStage = (idx) => { state.dubSelectedLangIdx = idx; render(); };
window.setDubDetailTab = (tab) => { state.dubDetailTab = tab; render(); };

window.pickDubProd = async (prodId) => {
  state.dubProdId = prodId;
  state.dubWorkflow = null;
  state.dubSelectedLangIdx = 0;
  if (state.dubTimer) { clearInterval(state.dubTimer); state.dubTimer = null; }
  render();
  await loadDubbingScreen();
};

window.toggleDubLang = (lg) => {
  if (state.dubSelectedLangs.includes(lg)) {
    state.dubSelectedLangs = state.dubSelectedLangs.filter((x) => x !== lg);
  } else {
    state.dubSelectedLangs = [...state.dubSelectedLangs, lg];
  }
  render();
};

window.setDubTtsEngine = (eng) => { state.dubTtsEngine = eng; render(); };

window.submitMultiLanguageDubs = async () => {
  if (!state.dubProdId) { showToast("Select a production first.", "error"); return; }
  if (!state.dubSelectedLangs.length) { showToast("Select at least one target language to dub.", "error"); return; }
  state.dubBusy = true;
  render();
  try {
    const r = await fetch(`/api/productions/${encodeURIComponent(state.dubProdId)}/add-language`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ languages: state.dubSelectedLangs, tts_engine: state.dubTtsEngine || "gemini" }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !d.ok) {
      showToast(d.detail || "Could not start multi-language dubbing.", "error");
      state.dubBusy = false;
      render();
    } else {
      showToast(`Started async $0-GPU dubbing for ${state.dubSelectedLangs.join(", ")}!`, "success");
      await loadDubbingScreen();
    }
  } catch (e) {
    showToast(`Dubbing error: ${e.message}`, "error");
    state.dubBusy = false;
    render();
  }
};

window.publishDubCard = async (prodId, artifactName, cardIdx) => {
  const chId = (document.getElementById(`dub-ch-${cardIdx}`)?.value || "").trim();
  const title = (document.getElementById(`dub-title-${cardIdx}`)?.value || "").trim();
  const desc = (document.getElementById(`dub-desc-${cardIdx}`)?.value || "").trim();
  const privacy = (document.getElementById(`dub-priv-${cardIdx}`)?.value || "private").trim();
  const lang = (document.getElementById(`dub-lang-${cardIdx}`)?.value || "English").trim();
  if (!chId) { showToast("Select a connected YouTube channel for this language first.", "error"); return; }

  state.dubPublishBusy[artifactName] = true;
  render();
  try {
    const r = await fetch(`/api/productions/${encodeURIComponent(prodId)}/publish`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        artifact: artifactName,
        channel_ids: [chId],
        title,
        description: desc,
        privacy_status: privacy,
        language: lang,
        contains_synthetic_media: true,
        made_for_kids: false,
      }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !d.ok) {
      showToast(d.detail || "Upload failed.", "error");
    } else {
      const res0 = (d.results || [])[0] || {};
      state.dubPublishResults[artifactName] = res0;
      if (res0.ok === false) {
        showToast(res0.error || "YouTube upload returned an error.", "error");
      } else {
        showToast(`Uploaded ${artifactName} (${privacy}) to YouTube!`, "success");
      }
    }
  } catch (e) {
    showToast(`Upload error: ${e.message}`, "error");
  } finally {
    state.dubPublishBusy[artifactName] = false;
    render();
  }
};

function renderDubbingStudio() {
  const allProds = state.dashboard?.productions || [];
  const prods = allProds.filter((p) => !state.dubSearch || `${p.title} ${(p.languages || []).join(" ")}`.toLowerCase().includes(state.dubSearch));
  const dw = state.dubWorkflow;
  const stages = dw?.stages || [];
  const selLang = stages[state.dubSelectedLangIdx] || stages[0] || null;
  const channels = (state.dashboard?.channels || []).filter((c) => c.connected);
  const escHtml = (s) => String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const escAttr = (s) => escHtml(s).replace(/"/g, "&quot;");
  const isRunning = dw?.status === "running";
  const pct = stages.length ? Math.round(((dw?.done_languages || 0) / stages.length) * 100) : 0;
  const stageCardClass = (st, selected) => {
    const ring = selected ? "ring-2 ring-indigo-500 shadow-md" : "";
    if (st === "completed") return `bg-emerald-500/10 border-emerald-500/40 text-emerald-600 dark:text-emerald-300 ${ring}`;
    if (st === "in_progress") return `bg-indigo-500/15 border-indigo-400 text-indigo-500 animate-pulse ${ring}`;
    if (st === "partial") return `bg-amber-500/10 border-amber-500/40 text-amber-500 ${ring}`;
    return `bg-slate-900/60 border-slate-700/70 text-slate-400 ${ring}`;
  };

  return `
    <div class="w-full grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
      <!-- Left Sidebar: Search + Production List (matches Live Workflow) -->
      <div class="lg:col-span-2 glass rounded-2xl p-3 space-y-2.5 lg:sticky lg:top-20 max-h-[calc(100vh-110px)] flex flex-col">
        <div class="flex items-center justify-between">
          <div class="text-xs font-extrabold text-white">Productions</div>
          <span class="text-[10px] text-slate-400">${prods.length} items</span>
        </div>
        <input value="${escAttr(state.dubSearch || "")}" oninput="setDubSearch(this.value)" placeholder="Search title, lang..." class="w-full bg-slate-900 border border-slate-700 rounded-xl px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500" />
        <div class="overflow-y-auto space-y-1.5 pr-0.5 flex-1">
          ${prods.length ? prods.map((p) => {
            const runLbl = fmtRuntime(p.runtime_sec);
            return `
            <button onclick="pickDubProd('${p.id}')" class="w-full text-left p-2.5 rounded-xl border transition ${state.dubProdId === p.id ? "bg-indigo-500/15 border-indigo-500/60" : "bg-slate-900/50 border-slate-800 hover:border-slate-700"}">
              <div class="flex items-center justify-between gap-1">
                <div class="text-xs font-bold text-white truncate">${escHtml(p.title)}</div>
                ${state.dubProdId === p.id && isRunning ? `<span class="px-1.5 py-0.5 rounded text-[9px] font-bold bg-indigo-500/20 text-indigo-400 shrink-0">DUBBING</span>` : ""}
              </div>
              <div class="text-[10px] text-slate-400 mt-0.5 truncate">${(p.languages || []).join(", ") || "English"} • ${p.rendered_scenes}/${p.scene_count} scenes</div>
              ${(runLbl || p.process_sec > 0) ? `
                <div class="flex flex-wrap items-center gap-1.5 mt-1 text-[10px] font-semibold">
                  ${runLbl ? `<span title="Total video runtime" class="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-400">🎬 ${runLbl}</span>` : ""}
                  ${p.process_sec > 0 ? `<span title="Total end-to-end production time" class="px-1.5 py-0.5 rounded bg-slate-800/90 text-slate-300">⏱ ${fmtSec(p.process_sec)}</span>` : ""}
                </div>` : ""}
            </button>`;
          }).join("") : `<div class="text-xs text-slate-400 p-4 text-center">No matching productions.</div>`}
        </div>
      </div>

      <!-- Right Main Area: Header + Language Stage Cards + Tabbed Inspector -->
      <div class="lg:col-span-10 space-y-3">
        ${!dw ? `<div class="glass rounded-2xl p-12 text-center text-slate-400">Select a production on the left to dub into multiple languages ($0 GPU) and distribute to your YouTube channels.</div>` : `
          <!-- Header + Add Languages Bar + Horizontal Language Stage Stepper -->
          <div class="glass rounded-2xl p-4 space-y-3">
            <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div>
                <div class="flex items-center gap-2.5 flex-wrap">
                  <h1 class="text-lg font-extrabold text-white">${escHtml(dw.title)}</h1>
                  <span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold uppercase ${isRunning ? "bg-indigo-500/20 text-indigo-400 animate-pulse" : dw.status === "completed" ? "bg-emerald-500/20 text-emerald-500" : "bg-slate-800 text-slate-400"}">${dw.status}</span>
                </div>
                <div class="text-xs text-slate-400 mt-0.5">
                  Languages ready: <strong class="text-white">${dw.done_languages} / ${dw.total_languages}</strong>${isRunning ? ` • Elapsed: <strong id="dub-elapsed" class="text-white">${fmtSec(dw.elapsed_sec)}</strong>` : ""} • $0 GPU Async Dubbing
                </div>
              </div>
              <div class="flex flex-wrap items-center gap-2">
                <select onchange="setDubTtsEngine(this.value)" class="bg-slate-900 border border-slate-700 rounded-xl px-2.5 py-1.5 text-xs text-white font-semibold">
                  <option value="gemini" ${state.dubTtsEngine === "gemini" ? "selected" : ""}>✨ Gemini 2.5 Natural TTS</option>
                  <option value="azure" ${state.dubTtsEngine === "azure" ? "selected" : ""}>☁ Azure Speech SSML</option>
                  <option value="edge" ${state.dubTtsEngine === "edge" ? "selected" : ""}>🎙 Edge-TTS (Free)</option>
                  <option value="elevenlabs" ${state.dubTtsEngine === "elevenlabs" ? "selected" : ""}>🔊 ElevenLabs</option>
                </select>
                <button onclick="navigate('channels')" class="px-3 py-1.5 rounded-xl glass border border-slate-700 hover:border-indigo-400 text-xs font-bold text-indigo-400">
                  Channels (${channels.length}) &rarr;
                </button>
              </div>
            </div>

            <!-- Multi-Language Picker + Async Generate Trigger -->
            <div class="flex flex-wrap items-center gap-1.5 pt-1 border-t border-slate-800/70">
              ${DUBBING_LANGUAGES.map((lg) => {
                const picked = state.dubSelectedLangs.includes(lg);
                return `<button onclick="toggleDubLang('${lg}')" class="chip px-2.5 py-1 rounded-lg text-[11px] font-semibold border border-slate-700/80 ${picked ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${picked ? "✓ " : ""}${lg}</button>`;
              }).join("")}
              <button onclick="submitMultiLanguageDubs()" ${isRunning || state.dubBusy ? "disabled" : ""} class="ml-auto px-4 py-1.5 rounded-xl lumina-grad text-xs font-bold text-white shadow hover:opacity-95 transition flex items-center gap-1.5 ${isRunning || state.dubBusy ? "opacity-70 cursor-wait" : ""}">
                <i data-lucide="${isRunning || state.dubBusy ? "loader-2" : "languages"}" class="w-3.5 h-3.5 ${isRunning || state.dubBusy ? "animate-spin" : ""}"></i>
                ${isRunning || state.dubBusy ? "Dubbing Running (Async)..." : `Generate ${state.dubSelectedLangs.length} Selected Dub${state.dubSelectedLangs.length === 1 ? "" : "s"} ($0 GPU)`}
              </button>
            </div>

            <!-- GPU Provisioning Hold Banner -->
            ${wf.status === "provisioning_gpu" ? `
              <div class="p-3 rounded-xl bg-amber-500/10 border border-amber-500/40 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div class="flex items-center gap-2.5 min-w-0">
                  <span class="w-2.5 h-2.5 rounded-full bg-amber-400 animate-ping shrink-0"></span>
                  <div class="min-w-0">
                    <div class="text-xs font-bold text-amber-400">Waiting for Cloud GPU Provisioning (Auto-Scaling via lumina-gpu-provisioner)</div>
                    <div class="text-[11px] text-slate-300 truncate">${escapeHtml((wf.logs || []).slice(-1)[0] || "Booting RTX 5090 worker & syncing models from R2... Production will start automatically once ready.")}</div>
                  </div>
                </div>
                <span class="text-[10px] font-bold text-amber-400 shrink-0">Auto-destroys after 10m idle</span>
              </div>` : ""}

            <!-- Overall Progress Bar -->
            <div class="flex items-center gap-3">
              <div class="flex-1 h-2 rounded-full bg-slate-800 overflow-hidden"><div class="h-full bg-emerald-500 transition-all duration-500" style="width:${pct}%"></div></div>
              <span class="text-xs font-bold text-emerald-500">${pct}%</span>
            </div>

            <!-- Horizontal Language Stage Cards (1 Card = 1 Language!) -->
            <div class="flex items-stretch gap-2 overflow-x-auto pb-0.5">
              ${stages.map((sg, idx) => `
                <button onclick="selectDubLangStage(${idx})" class="flex-1 min-w-[130px] p-2.5 rounded-xl border text-center flex flex-col items-center justify-between gap-1 transition ${stageCardClass(sg.status, idx === state.dubSelectedLangIdx)}">
                  <i data-lucide="globe" class="w-4 h-4"></i>
                  <div class="text-xs font-bold leading-tight">${escHtml(sg.language)}</div>
                  <div class="text-[10px] font-semibold capitalize">${sg.status.replace("_", " ")}</div>
                  <div class="text-[10px] opacity-75">${sg.artifact_count} cut${sg.artifact_count === 1 ? "" : "s"} ready</div>
                </button>
                ${idx < stages.length - 1 ? `<div class="flex items-center text-slate-500 shrink-0"><i data-lucide="arrow-right" class="w-3.5 h-3.5"></i></div>` : ""}
              `).join("")}
            </div>
          </div>

          <!-- Tabbed Language Inspector (Artifacts & Publish | Pipeline Logs) -->
          <div class="glass rounded-2xl p-4 space-y-3">
            <div class="flex items-center justify-between gap-2 border-b border-slate-800/80 pb-2.5">
              <div class="flex items-center gap-4 text-xs font-bold">
                <button onclick="setDubDetailTab('artifacts')" class="${state.dubDetailTab === "artifacts" ? "text-indigo-500 border-b-2 border-indigo-500 pb-1" : "text-slate-400 hover:text-white pb-1"}">Language Cuts &amp; Publish</button>
                <button onclick="setDubDetailTab('logs')" class="${state.dubDetailTab === "logs" ? "text-indigo-500 border-b-2 border-indigo-500 pb-1" : "text-slate-400 hover:text-white pb-1"}">Pipeline Logs (<span id="dub-logs-cnt">${(dw.logs || []).length}</span>)</button>
              </div>
              <span class="text-xs font-semibold text-indigo-400">${selLang ? escHtml(selLang.language) : ""}</span>
            </div>

            ${state.dubDetailTab === "logs" ? `
              <pre id="dub-logs-pre" class="text-[11px] bg-slate-950 text-slate-200 rounded-xl p-4 max-h-[55vh] overflow-y-auto font-mono whitespace-pre-wrap">${escHtml((dw.logs || ["No live dubbing logs yet. Select languages above and click Generate."]).join("\n"))}</pre>
            ` : selLang ? `
              <!-- Per-Language Step Pills -->
              <div class="flex flex-wrap gap-2">
                ${(selLang.steps || []).map((st) => `
                  <span class="px-3 py-1 rounded-full text-xs font-semibold border ${
                    st.status === "completed" ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-500"
                    : st.status === "in_progress" ? "bg-indigo-500/15 border-indigo-400 text-indigo-400 animate-pulse"
                    : "bg-slate-900 border-slate-700 text-slate-400"
                  }">${st.status === "completed" ? "✓ " : st.status === "in_progress" ? "⟳ " : ""}${escHtml(st.name)}</span>`).join("")}
              </div>

              ${selLang.cuts && selLang.cuts.length ? `
                <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3 pt-1">
                  ${selLang.cuts.map((cut, idx) => {
                    const artName = cut.name;
                    const preset = cut.preset || { language: selLang.language, title: dw.title, description: "" };
                    const langLow = String(selLang.language || "").toLowerCase();
                    const defaultCh = channels.find((c) => String(c.language || "").toLowerCase() === langLow) || channels[0];
                    const busy = Boolean(state.dubPublishBusy[artName]);
                    const pubRes = state.dubPublishResults[artName];
                    return `
                    <div class="glass rounded-xl overflow-hidden border border-slate-800 hover:border-indigo-400/70 transition flex flex-col">
                      <div class="bg-slate-950/20 relative">
                        <video controls playsinline preload="metadata" src="${cut.url}" class="w-full h-40 object-contain"></video>
                        <span class="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded text-[9px] font-bold bg-indigo-600/90 text-white">${escHtml(selLang.language)} • ${escHtml(cut.label)}</span>
                      </div>
                      <div class="p-3 space-y-2 flex-1 flex flex-col justify-between">
                        <input type="hidden" id="dub-lang-${idx}" value="${escAttr(selLang.language)}" />
                        <div class="space-y-1.5">
                          <div class="text-[10px] font-semibold text-slate-400 truncate" title="${escAttr(artName)}">${escHtml(artName)}</div>
                          <div>
                            <label class="text-[9px] text-slate-400 font-semibold block mb-0.5">Title (${escHtml(selLang.language)})</label>
                            <input id="dub-title-${idx}" value="${escAttr(preset.title || dw.title)}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2 py-1 text-[11px] text-white" />
                          </div>
                          <div>
                            <label class="text-[9px] text-slate-400 font-semibold block mb-0.5">Description</label>
                            <textarea id="dub-desc-${idx}" rows="2" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2 py-1 text-[10px] text-white">${escHtml(preset.description || "")}</textarea>
                          </div>
                          <div class="grid grid-cols-2 gap-1.5">
                            <div>
                              <label class="text-[9px] text-slate-400 font-semibold block mb-0.5">Channel</label>
                              <select id="dub-ch-${idx}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-1.5 py-1 text-[10px] text-white font-semibold">
                                ${channels.length
                                  ? channels.map((c) => `<option value="${c.id}" ${defaultCh && defaultCh.id === c.id ? "selected" : ""}>${escHtml(c.name)} (${escHtml(c.language)})</option>`).join("")
                                  : `<option value="">No channels</option>`}
                              </select>
                            </div>
                            <div>
                              <label class="text-[9px] text-slate-400 font-semibold block mb-0.5">Visibility</label>
                              <select id="dub-priv-${idx}" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-1.5 py-1 text-[10px] text-white font-semibold">
                                <option value="private" selected>Private</option>
                                <option value="unlisted">Unlisted</option>
                                <option value="public">Public</option>
                              </select>
                            </div>
                          </div>
                        </div>
                        <div class="pt-1 space-y-1">
                          <button onclick="publishDubCard('${dw.production_id}', '${artName}', ${idx})" ${busy || !channels.length ? "disabled" : ""} class="w-full py-1.5 rounded-lg lumina-grad text-[11px] font-bold text-white shadow hover:opacity-95 transition ${busy || !channels.length ? "opacity-60 cursor-not-allowed" : ""}">
                            ${busy ? "Uploading..." : `Upload (${escHtml(cut.label)})`}
                          </button>
                          ${pubRes?.studio_url ? `<a href="${pubRes.studio_url}" target="_blank" class="block text-center text-[10px] font-bold text-emerald-500 hover:underline">✓ Open in YouTube Studio ↗</a>` : ""}
                        </div>
                      </div>
                    </div>`;
                  }).join("")}
                </div>
              ` : selLang.status === "in_progress" ? `
                <div class="rounded-2xl border border-indigo-500/40 bg-indigo-500/10 p-10 flex flex-col items-center justify-center gap-2 text-center">
                  <div class="w-9 h-9 rounded-full border-2 border-indigo-400 border-t-transparent animate-spin"></div>
                  <div class="text-sm font-bold text-indigo-400">Generating ${escHtml(selLang.language)} dub in background ($0 GPU)...</div>
                  <div class="text-xs text-slate-400">Safe to refresh (Ctrl+F5) or switch screens — clips will appear here automatically when ready.</div>
                </div>
              ` : `
                <div class="rounded-2xl border border-dashed border-slate-700 p-8 text-center text-xs text-slate-400">
                  ${escHtml(selLang.language)} dub is queued — click <strong>Generate Selected Dubs ($0 GPU)</strong> above or wait for the current language to finish.
                </div>
              `}
            ` : ""}
          </div>
        `}
      </div>
    </div>`;
}

function render() {
  const root = document.getElementById("app-root");
  const prevWfScroll = document.getElementById("wf-cards-scroll")?.scrollTop || 0;
  const activeId = document.activeElement?.id || "";
  const activeSelStart = typeof document.activeElement?.selectionStart === "number" ? document.activeElement.selectionStart : null;
  if (!state.dashboard || state.dashboard.auth_required || !state.dashboard.user) {
    root.innerHTML = renderSignInGate();
    lucide.createIcons();
    return;
  }
  if (state.view === "dashboard") root.innerHTML = renderDashboard();
  else if (state.view === "create") { root.innerHTML = renderCreate(); _scheduleLastUsedSave(); }
  else if (state.view === "templates") root.innerHTML = renderTemplatesAndUgcView();
  else if (state.view === "workflow") root.innerHTML = renderWorkflow();
  else if (state.view === "timeline") root.innerHTML = renderTimeline();
  else if (state.view === "references") root.innerHTML = renderReferences();
  else if (state.view === "images") root.innerHTML = renderImageStudio();
  else if (state.view === "music") root.innerHTML = renderMusicStudio();
  else if (state.view === "dubbing") root.innerHTML = renderDubbingStudio();
  else if (state.view === "ingest_dub") root.innerHTML = renderIngestDubView();
  else if (state.view === "enhancer") root.innerHTML = renderMediaEnhancerView();
  else if (state.view === "platform_hub") root.innerHTML = renderPlatformHubView();
  else if (state.view === "ask_producer") root.innerHTML = renderAskProducerView();
  else if (state.view === "cinema_director") root.innerHTML = renderCinemaDirectorView();
  else if (state.view === "channels") root.innerHTML = renderChannels();
  else if (state.view === "status") root.innerHTML = renderStatus();
  else if (state.view === "benchmarks") root.innerHTML = renderBenchmarks();
  else if (state.view === "billing") root.innerHTML = renderBillingView();
  else if (state.view === "estimator") root.innerHTML = renderCreditEstimatorView();
  else if (state.view === "brand") root.innerHTML = renderBrandVoiceView();
  else if (state.view === "scheduler") root.innerHTML = renderSchedulerView();
  else if (state.view === "enterprise") root.innerHTML = renderEnterpriseHubView();
  else if (state.view === "trash") root.innerHTML = renderTrash();
  lucide.createIcons();
  const nextWfScroll = document.getElementById("wf-cards-scroll");
  if (nextWfScroll && prevWfScroll > 0) nextWfScroll.scrollTop = prevWfScroll;
  if (activeId === "wf-scene-search-input") {
    const inp = document.getElementById(activeId);
    if (inp) {
      inp.focus();
      if (activeSelStart !== null) inp.setSelectionRange(activeSelStart, activeSelStart);
    }
  }
}

const VALID_THEMES = ["light", "warm_paper", "davinci", "midnight", "obsidian"];

function applyTheme(theme) {
  const chosen = VALID_THEMES.includes(theme) ? theme : "light";
  const html = document.documentElement;
  VALID_THEMES.forEach((cls) => html.classList.remove(cls));
  html.classList.remove("dark");
  html.classList.add(chosen);
  const sel = document.getElementById("theme-select");
  if (sel) sel.value = chosen;
}

window.setTheme = (theme) => {
  localStorage.setItem("lumina_theme", theme);
  applyTheme(theme);
};

function applySidebar(collapsed) {
  const sb = document.getElementById("sidebar");
  const icon = document.getElementById("sidebar-toggle-icon");
  if (!sb) return;
  if (collapsed) sb.classList.add("collapsed");
  else sb.classList.remove("collapsed");
  if (icon) {
    icon.setAttribute("data-lucide", collapsed ? "panel-left-open" : "panel-left-close");
    lucide.createIcons();
  }
}

window.toggleSidebar = () => {
  const sb = document.getElementById("sidebar");
  const nextCollapsed = !sb.classList.contains("collapsed");
  localStorage.setItem("lumina_sidebar_collapsed", nextCollapsed ? "1" : "0");
  applySidebar(nextCollapsed);
};

// ============================================================================
// ARTIFACT LIGHTBOX MODAL (Prev/Next, Fullscreen, Download, Tweak, Model, Recreate)
// ============================================================================
function renderLightboxContent() {
  const items = state.lightboxItems;
  const item = items[state.lightboxIdx];
  if (!item) return;
  document.getElementById("lb-title").textContent = `${item.name}  (${state.lightboxIdx + 1} / ${items.length})`;
  const dl = document.getElementById("lb-download");
  dl.href = item.url;
  dl.setAttribute("download", item.name);
  document.getElementById("lb-tweak").value = "";

  // Show Title + Prompt used to generate this image/video (works in both Image Studio & Live Workflow!)
  const pBar = document.getElementById("lb-prompt-bar");
  if (pBar) {
    let refLabel = "";
    let refPrompt = item.prompt || "";
    if (!refPrompt && state.workflowData) {
      const mSc = String(item.name || "").match(/scene_0*(\d+)/i);
      const mCh = String(item.name || "").match(/char_0*(\d+)/i);
      const mEnv = String(item.name || "").match(/env_0*(\d+)/i);
      if (mSc) {
        const scObj = (state.workflowData.scenes_summary || []).find((s) => Number(s.num) === Number(mSc[1]));
        if (scObj) {
          refLabel = `Scene ${scObj.num}: ${scObj.title || ""}`;
          refPrompt = scObj.prompt || scObj.narration || "";
        }
      } else if (mCh) {
        const chObj = (state.workflowData.cast_sheets || []).find((c) => Number(c.index) === Number(mCh[1]));
        if (chObj) {
          refLabel = `Character: ${chObj.name || ""}`;
          refPrompt = chObj.description || "";
        }
      } else if (mEnv) {
        const envObj = (state.workflowData.environments || []).find((e) => String(e.id || "").toLowerCase() === `env_${String(mEnv[1]).padStart(2, "0")}`);
        if (envObj) {
          refLabel = `Environment: ${envObj.name || envObj.id}`;
          refPrompt = envObj.description || "";
        }
      } else if (String(item.name || "").startsWith("thumbnail")) {
        refLabel = "Thumbnail Hook";
        refPrompt = state.workflowData.thumbnail_hook || state.workflowData.title || "";
      }
    } else if (refPrompt) {
      refLabel = item.title ? `Prompt (${item.title})` : "Prompt";
    }
    if (refPrompt) {
      const esc = (s) => String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
      const enhHtml = item.enhanced_prompt && item.enhanced_prompt !== refPrompt
        ? `<div class="mt-1.5 text-[11px] leading-relaxed" style="color:#cbd5e1 !important"><strong style="color:#34d399 !important">LLM Directed Prompt:</strong> ${esc(item.enhanced_prompt)}</div>`
        : "";
      pBar.innerHTML = `<div class="text-xs leading-relaxed" style="color:#f8fafc !important"><strong style="color:#818cf8 !important">${esc(refLabel)}:</strong> ${esc(refPrompt)}</div>${enhHtml}`;
      pBar.classList.remove("hidden");
    } else {
      pBar.classList.add("hidden");
    }
  }

  const mSel = document.getElementById("lb-model");
  let opts = [["", "Same Model"]];
  if (item.kind === "image") opts = [["", "Same Model"], ["gemini", "Gemini (Real Monuments)"], ["flux", "FLUX (Local GPU)"], ["zimage", "Z-Image (Local GPU)"], ["qwen", "Qwen (Local GPU)"]];
  else if (item.kind === "video" && (item.name.startsWith("map_") || item.name.includes("_pip"))) opts = [["", "Same Map Theme"], ["dark", "Dark Map"], ["voyager", "Street Map"]];
  else if (item.kind === "video") opts = [["", "Same Model"], ["ltx-1080p", "LTX-2.5 1080p"], ["ltx-720p", "LTX-2.5 720p"]];
  else if (item.kind === "audio" && (item.name.includes("narration") || item.name.includes("dialogue"))) opts = [["", "Same Voice"], ["tts-gemini", "✨ Gemini Natural TTS (Default)"], ["tts-azure", "☁ Azure Speech SSML"], ["tts-edge", "🎙 Edge-TTS (Free)"], ["tts-elevenlabs", "🔊 ElevenLabs Multilingual"], ["gemini-female", "✨ Gemini Female"], ["gemini-male", "✨ Gemini Male"]];
  else if (item.kind === "audio") opts = [["", "Same Model"], ["sonic-v4-5", "Suno v4.5"], ["sonic-v5", "Suno v5"]];
  mSel.innerHTML = opts.map(([v, l]) => `<option value="${v}">${l}</option>`).join("");

  const host = document.getElementById("lb-media-host");
  const bust = item.url.includes("?") ? `&v=${Date.now()}` : `?v=${Date.now()}`;
  const mediaUrl = `${item.url}${bust}`;
  if (item.kind === "image") {
    host.innerHTML = `
      <div id="lb-img-wrap" class="relative inline-flex items-center justify-center max-h-[66vh] max-w-full group">
        <img id="lb-active-media" src="${mediaUrl}" ondblclick="lightboxFullscreen()" title="Double-click or press Maximize for full screen" class="max-h-[66vh] max-w-full rounded-xl object-contain shadow-2xl cursor-zoom-in" />
        <button onclick="lightboxFullscreen()" title="Maximize Full Screen" style="background:rgba(15,23,42,0.9);color:#ffffff !important" class="absolute bottom-3 right-3 px-2.5 py-1.5 rounded-lg hover:bg-indigo-600 border border-white/30 text-xs font-bold flex items-center gap-1.5 shadow-lg transition">
          <span style="color:#ffffff !important">&#x26F6;</span> Maximize
        </button>
      </div>`;
  } else if (item.kind === "video") {
    host.innerHTML = `
      <div id="lb-img-wrap" class="relative inline-flex items-center justify-center max-h-[68vh] max-w-full group">
        <video id="lb-active-media" src="${mediaUrl}" controls autoplay playsinline preload="auto" ondblclick="lightboxFullscreen()" class="max-h-[68vh] max-w-full rounded-xl shadow-2xl bg-black"></video>
        <button onclick="lightboxFullscreen()" title="Maximize Full Screen (with Prev/Next arrows)" style="background:rgba(15,23,42,0.88);color:#ffffff !important" class="absolute bottom-14 right-3 px-2.5 py-1 rounded-lg hover:bg-indigo-600 border border-white/30 text-[11px] font-bold flex items-center gap-1.5 shadow-lg transition">
          <span style="color:#ffffff !important">&#x26F6;</span> Maximize
        </button>
      </div>`;
    const vid = document.getElementById("lb-active-media");
    if (vid) vid.play().catch(() => {});
  } else {
    host.innerHTML = `<audio id="lb-active-media" src="${mediaUrl}" controls autoplay class="w-96"></audio>`;
  }
}

window.openLightbox = (idx) => {
  const selStage = state.workflowData?.stages?.[state.wfSelectedStageIdx];
  if (!selStage?.artifacts?.length) return;
  state.lightboxItems = selStage.artifacts;
  state.lightboxIdx = Math.max(0, Math.min(idx, selStage.artifacts.length - 1));
  document.getElementById("lightbox-modal").classList.remove("hidden");
  renderLightboxContent();
};

window.closeLightbox = () => {
  const m = document.getElementById("lb-active-media");
  if (m && typeof m.pause === "function") m.pause();
  document.getElementById("lightbox-modal").classList.add("hidden");
};

window.lightboxStep = (dir) => {
  if (!state.lightboxItems.length) return;
  const m = document.getElementById("lb-active-media");
  if (m && typeof m.pause === "function") m.pause();
  state.lightboxIdx = (state.lightboxIdx + dir + state.lightboxItems.length) % state.lightboxItems.length;
  renderLightboxContent();
};

window.lightboxFullscreen = () => {
  if (document.fullscreenElement) {
    document.exitFullscreen().catch(() => {});
    return;
  }
  const el = document.getElementById("lb-stage-wrap") || document.getElementById("lb-active-media");
  if (el && el.requestFullscreen) el.requestFullscreen().catch(() => {});
};

window.lightboxDeleteOnly = async () => {
  const item = state.lightboxItems[state.lightboxIdx];
  const prodId = state.workflowData?.production_id;
  if (!item || !prodId) return;
  const ok = await showConfirmModal({
    title: "Delete Artifact?",
    message: `Delete "${item.name}" from this production?`,
    confirmText: "Delete",
    danger: true,
  });
  if (!ok) return;
  await fetch(`/api/productions/${prodId}/regenerate-artifact`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename: item.name, delete_only: true }),
  });
  closeLightbox();
  showToast(`Deleted "${item.name}"`, "success");
  pollWorkflow(true);
};

window.lightboxDeleteAndRecreate = async () => {
  const item = state.lightboxItems[state.lightboxIdx];
  const prodId = state.workflowData?.production_id;
  if (!item || !prodId) return;
  const tweak = document.getElementById("lb-tweak").value.trim();
  const model = document.getElementById("lb-model").value;
  const chain_mode = document.getElementById("lb-chain").value;
  const r = await fetch(`/api/productions/${prodId}/regenerate-artifact`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename: item.name, model, tweak, chain_mode }),
  });
  const d = await r.json();
  closeLightbox();
  if (d.ok) {
    state.activeJobId = d.job_id;
    state.activeProductionId = prodId;
    if (!state.workflowTimer) state.workflowTimer = setInterval(() => pollWorkflow(false), 2500);
    pollWorkflow(true);
  }
};

async function loadBenchmarks() {
  try {
    const r = await fetch("/api/analytics/benchmarks");
    state.benchmarksData = await r.json();
  } catch (e) {
    state.benchmarksData = { error: e.message };
  }
  if (state.view === "benchmarks") render();
}

async function loadTrash() {
  try {
    const r = await fetch("/api/trash");
    state.trashData = await r.json();
  } catch (e) {
    state.trashData = { error: e.message };
  }
  if (state.view === "trash") render();
}

window.refreshTrash = () => loadTrash();

window.restoreTrashItem = async (trashId, title = "") => {
  const r = await fetch(`/api/trash/${encodeURIComponent(trashId)}/restore`, { method: "POST" });
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    showToast(d.detail || "Failed to restore production.", "error");
    return;
  }
  showToast(`Restored "${title || trashId}" back to Productions!`, "success");
  await Promise.all([loadTrash(), loadDashboard()]);
};

window.purgeTrashItem = async (trashId, title = "") => {
  const ok = await showConfirmModal({
    title: "Delete Forever?",
    message: `Permanently delete "${title || trashId}" from disk?\n\nThis frees disk space immediately and cannot be undone.`,
    confirmText: "Delete Forever",
    danger: true,
  });
  if (!ok) return;
  const r = await fetch(`/api/trash/${encodeURIComponent(trashId)}`, { method: "DELETE" });
  if (!r.ok) {
    showToast("Failed to permanently delete item.", "error");
    return;
  }
  showToast(`Permanently deleted "${title || trashId}"`, "success");
  await loadTrash();
};


window.emptyTrash = async () => {
  const ok = await showConfirmModal({
    title: "Empty Deleted Items?",
    message: "Permanently delete ALL items currently in Trash? This cannot be undone.",
    confirmText: "Empty Trash",
    danger: true,
  });
  if (!ok) return;
  const r = await fetch("/api/trash", { method: "DELETE" });
  if (!r.ok) {
    showToast("Failed to empty trash.", "error");
    return;
  }
  showToast("Trash emptied permanently.", "success");
  await loadTrash();
};

function renderTrash() {
  const td = state.trashData;
  if (!td) return `<div class="glass rounded-2xl p-12 text-center text-slate-400">Loading Deleted Items...</div>`;
  if (td.error) return `<div class="glass rounded-2xl p-8 text-center text-rose-500 font-bold">${td.error}</div>`;
  const items = td.items || [];
  return `
    <div class="space-y-5">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 class="text-xl font-black tracking-tight flex items-center gap-2"><i data-lucide="trash-2" class="w-5 h-5 text-rose-500"></i> Deleted Items</h2>
          <p class="text-xs text-slate-500 mt-0.5">Soft-deleted productions are kept for <strong>${td.retention_days || 7} days</strong> before automatic permanent purge. Total size: <strong>${td.total_mb || 0} MB</strong></p>
        </div>
        <div class="flex items-center gap-2">
          <button onclick="refreshTrash()" class="px-3 py-1.5 rounded-xl bg-slate-800/40 hover:bg-slate-800/70 border border-slate-700/60 text-xs font-semibold flex items-center gap-1.5"><i data-lucide="refresh-cw" class="w-3.5 h-3.5"></i> Refresh</button>
          ${items.length ? `<button onclick="emptyTrash()" class="px-3 py-1.5 rounded-xl bg-rose-500/15 hover:bg-rose-500/30 text-rose-500 border border-rose-500/30 text-xs font-bold flex items-center gap-1.5"><i data-lucide="flame" class="w-3.5 h-3.5"></i> Empty Trash (${items.length})</button>` : ""}
        </div>
      </div>
      ${!items.length ? `
        <div class="glass rounded-2xl p-14 text-center space-y-2">
          <div class="w-12 h-12 mx-auto rounded-2xl bg-slate-800/40 flex items-center justify-center text-slate-400"><i data-lucide="check-circle-2" class="w-6 h-6"></i></div>
          <div class="text-sm font-bold">Trash is empty</div>
          <div class="text-xs text-slate-500">Deleted productions will appear here for 7 days so you can restore them anytime.</div>
        </div>
      ` : `
        <div class="glass rounded-2xl overflow-hidden border border-slate-700/40">
          <table class="w-full text-left border-collapse text-xs">
            <thead>
              <tr class="border-b border-slate-700/40 text-[11px] uppercase tracking-wider text-slate-400">
                <th class="px-4 py-3 font-bold">Production</th>
                <th class="px-4 py-3 font-bold">Type</th>
                <th class="px-4 py-3 font-bold">Artifacts / Size</th>
                <th class="px-4 py-3 font-bold">Auto-Purge</th>
                <th class="px-4 py-3 font-bold text-right">Actions</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-700/30">
              ${items.map((it) => {
                const safeTitle = String(it.title || it.trash_id).replace(/'/g, "\\'");
                const badgeCls = it.days_left <= 1 ? "bg-rose-500/15 text-rose-500 border-rose-500/30" : "bg-amber-500/15 text-amber-500 border-amber-500/30";
                return `
                  <tr class="hover:bg-slate-800/20 transition">
                    <td class="px-4 py-3">
                      <div class="font-bold text-sm">${escapeHtml(it.title || it.original_rel_id)}</div>
                      <div class="text-[11px] text-slate-500 font-mono">${escapeHtml(it.original_rel_id)}</div>
                    </td>
                    <td class="px-4 py-3 capitalize font-medium text-slate-400">${escapeHtml(it.video_type || "documentary")}</td>
                    <td class="px-4 py-3 text-slate-400">${it.file_count || 0} files &middot; <strong>${it.size_mb || 0} MB</strong></td>
                    <td class="px-4 py-3"><span class="px-2 py-0.5 rounded-full border text-[11px] font-bold ${badgeCls}">${it.days_left}d left</span></td>
                    <td class="px-4 py-3 text-right">
                      <div class="inline-flex items-center gap-2">
                        <button onclick="restoreTrashItem('${it.trash_id}', '${safeTitle}')" class="px-2.5 py-1 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/30 text-emerald-500 border border-emerald-500/30 font-bold flex items-center gap-1"><i data-lucide="rotate-ccw" class="w-3.5 h-3.5"></i> Restore</button>
                        <button onclick="purgeTrashItem('${it.trash_id}', '${safeTitle}')" class="px-2.5 py-1 rounded-lg bg-rose-500/15 hover:bg-rose-500/30 text-rose-500 border border-rose-500/30 font-bold flex items-center gap-1"><i data-lucide="x-circle" class="w-3.5 h-3.5"></i> Delete Forever</button>
                      </div>
                    </td>
                  </tr>`;
              }).join("")}
            </tbody>
          </table>
        </div>
      `}
    </div>`;
}

window.refreshBenchmarks = () => loadBenchmarks();
window.setBenchFilter = (k, v) => {
  state[k] = v;
  render();
};

function renderBenchmarks() {
  const bd = state.benchmarksData;
  if (!bd) return `<div class="glass rounded-2xl p-12 text-center text-slate-400">Loading PostgreSQL historical benchmarks &amp; cost analytics...</div>`;
  if (bd.error) return `<div class="glass rounded-2xl p-8 text-center text-rose-500 font-bold">${bd.error}</div>`;

  const allRows = bd.rows || [];
  const fType = state.benchFilterType || "all";
  const fStage = state.benchFilterStage || "all";
  const rows = allRows.filter((r) => (fType === "all" || r.video_type === fType) && (fStage === "all" || r.stage_id === fStage));
  const types = Array.from(new Set(allRows.map((r) => r.video_type)));
  const stages = ["pre_production", "audio_music", "tts_narration", "visual_assets", "video_render", "assembly", "total"];
  const stageLabels = {
    pre_production: "Pre-Production",
    audio_music: "Suno / BGM",
    tts_narration: "TTS / Voices",
    visual_assets: "Visual Assets (Images)",
    video_render: "Video Render (LTX-2.5)",
    assembly: "Assembly & Mix",
    total: "End-to-End Total",
  };
  const uc = bd.unit_costs || {};

  return `
    <div class="w-full space-y-4">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 class="text-2xl font-extrabold text-white flex items-center gap-2.5">
            <i data-lucide="bar-chart-3" class="w-6 h-6 text-indigo-400"></i> Cost &amp; ETA Benchmarks
          </h1>
          <p class="text-sm text-slate-400 mt-1">Live PostgreSQL historical <strong>MAX</strong> timing, artifact counts, and estimated cost per type, mode, model, and stage.</p>
        </div>
        <button onclick="refreshBenchmarks()" class="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-xs font-bold text-white flex items-center gap-1.5 self-start">
          <i data-lucide="refresh-cw" class="w-3.5 h-3.5"></i> Refresh
        </button>
      </div>

      <!-- KPI Cards -->
      <div class="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div class="glass rounded-2xl p-4">
          <div class="text-[11px] font-semibold uppercase text-slate-400">Tracked Combinations</div>
          <div class="text-2xl font-extrabold text-white mt-1">${bd.total_combinations || 0}</div>
          <div class="text-[11px] text-slate-400 mt-0.5">${bd.total_samples || 0} recorded stage runs</div>
        </div>
        <div class="glass rounded-2xl p-4">
          <div class="text-[11px] font-semibold uppercase text-slate-400">Active GPU Compute Rate</div>
          <div class="text-2xl font-extrabold text-emerald-500 mt-1">$${Number(bd.gpu_hourly_usd || 0.576).toFixed(3)}/hr</div>
          <div class="text-[11px] text-slate-400 mt-0.5">Vast.ai RTX 5090 (per-second billing)</div>
        </div>
        <div class="glass rounded-2xl p-4">
          <div class="text-[11px] font-semibold uppercase text-slate-400">Image Unit Costs</div>
          <div class="text-sm font-extrabold text-white mt-1.5">fal.ai Z-Image: <span class="text-emerald-500">$${(uc.fal_zimage_per_img_usd || 0.008).toFixed(3)}</span></div>
          <div class="text-xs font-semibold text-slate-400 mt-0.5">Gemini 3.1 Flash: $${(uc.gemini_flash_per_img_usd || 0.039).toFixed(3)}/img</div>
        </div>
        <div class="glass rounded-2xl p-4">
          <div class="text-[11px] font-semibold uppercase text-slate-400">ETA Strategy</div>
          <div class="text-lg font-extrabold text-indigo-400 mt-1">MAX Upper-Bound</div>
          <div class="text-[11px] text-slate-400 mt-0.5">Scaled by model &amp; artifact count</div>
        </div>
      </div>

      <!-- Filter Bar + Benchmarks Table -->
      <div class="glass rounded-2xl p-4 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="text-sm font-bold text-white">Historical Stage Benchmarks (${rows.length} rows)</div>
          <div class="flex items-center gap-2">
            <select onchange="setBenchFilter('benchFilterType', this.value)" class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-white">
              <option value="all" ${fType === "all" ? "selected" : ""}>All Types</option>
              ${types.map((tp) => `<option value="${tp}" ${fType === tp ? "selected" : ""}>${tp}</option>`).join("")}
            </select>
            <select onchange="setBenchFilter('benchFilterStage', this.value)" class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-white">
              <option value="all" ${fStage === "all" ? "selected" : ""}>All Stages</option>
              ${stages.map((st) => `<option value="${st}" ${fStage === st ? "selected" : ""}>${stageLabels[st] || st}</option>`).join("")}
            </select>
          </div>
        </div>

        <div class="overflow-x-auto">
          <table class="w-full text-left border-collapse text-xs">
            <thead>
              <tr class="border-b border-slate-800 text-[10px] uppercase tracking-wider text-slate-400">
                <th class="py-2.5 px-3">Type</th>
                <th class="py-2.5 px-3">Mode</th>
                <th class="py-2.5 px-3">Stage</th>
                <th class="py-2.5 px-3">Model</th>
                <th class="py-2.5 px-3 text-right">Samples</th>
                <th class="py-2.5 px-3 text-right">Max Artifacts</th>
                <th class="py-2.5 px-3 text-right">Runtime</th>
                <th class="py-2.5 px-3 text-right">MAX Est. Time</th>
                <th class="py-2.5 px-3 text-right">Sec / Artifact</th>
                <th class="py-2.5 px-3 text-right">Est. Cost</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-800/60">
              ${rows.length ? rows.map((r) => `
                <tr class="hover:bg-slate-800/30 transition ${r.stage_id === "total" ? "bg-indigo-500/5 font-semibold" : ""}">
                  <td class="py-2.5 px-3 capitalize font-bold text-white">${r.video_type}</td>
                  <td class="py-2.5 px-3">
                    <span class="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase ${r.studio_mode === "test" ? "bg-amber-500/15 text-amber-500" : "bg-indigo-500/15 text-indigo-400"}">${r.studio_mode}</span>
                  </td>
                  <td class="py-2.5 px-3 text-slate-200">${stageLabels[r.stage_id] || r.stage_id}</td>
                  <td class="py-2.5 px-3 font-mono text-[11px] text-indigo-400">${r.model_name}</td>
                  <td class="py-2.5 px-3 text-right text-slate-400">${r.samples}</td>
                  <td class="py-2.5 px-3 text-right font-semibold text-white">${r.max_artifacts || "-"}</td>
                  <td class="py-2.5 px-3 text-right text-slate-300">${fmtRuntime(r.max_runtime_sec) || "-"}</td>
                  <td class="py-2.5 px-3 text-right font-bold text-white">⏱ ${fmtSec(r.max_sec)}</td>
                  <td class="py-2.5 px-3 text-right text-slate-300">${r.max_sec_per_artifact != null ? `${r.max_sec_per_artifact}s` : "-"}</td>
                  <td class="py-2.5 px-3 text-right font-bold ${r.est_cost_usd > 0 ? "text-emerald-500" : "text-slate-400"}">$${Number(r.est_cost_usd || 0).toFixed(3)}</td>
                </tr>`).join("") : `<tr><td colspan="10" class="py-8 text-center text-slate-400">No benchmark records match this filter yet.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    </div>`;
}

// ============================================================================
// ENTERPRISE TWO-PANE PRODUCTION & ADVANCED SETTINGS MODAL
// ============================================================================
const SETTINGS_DEFAULT_DRAFT = {
  image_backend: "fal_zimage",
  edit_backend_image: "gemini",
  style: "realistic",
  resolution: "1080p",
  upscale: "none",
  tts_narrator: "gemini",
  narrator: "auto",
  suno: true,
  suno_tags: "",
  map_overlay: "auto",
  map_style: "dark",
  video_format: "long",
  create_short: true,
  studio_mode: "prod",
};

const SETTINGS_CATEGORIES = [
  { id: "visuals", icon: "image", label: "Visuals & Models", desc: "Image generation, edit model, style & resolution" },
  { id: "audio", icon: "mic", label: "Audio & Voiceover", desc: "TTS engine, narrator gender & Suno BGM" },
  { id: "maps", icon: "map", label: "Maps & Format", desc: "GPS overlays, aspect format & highlight Shorts" },
  { id: "pipeline", icon: "cpu", label: "Pipeline & Mode", desc: "Test vs Prod quality mode & defaults" },
];

window.openSettingsModal = (mode = "create") => {
  const wf = state.workflowData;
  const isProd = mode === "production" && wf && wf.production_id;
  let draft = { ...SETTINGS_DEFAULT_DRAFT, ...state.advSettings };
  if (isProd) {
    const ui = wf.user_inputs || {};
    draft = {
      ...SETTINGS_DEFAULT_DRAFT,
      image_backend: ui.image_backend || "",
      edit_backend_image: ui.edit_backend_image || "gemini",
      style: ui.style || "realistic",
      resolution: ui.resolution || "1080p",
      upscale: ui.upscale || "none",
      tts_narrator: ui.tts_narrator || "gemini",
      narrator: ui.narrator || "auto",
      suno: ui.suno !== undefined ? Boolean(ui.suno) : true,
      suno_tags: ui.suno_tags || "",
      map_overlay: ui.map_overlay || "auto",
      map_style: ui.map_style || "dark",
      video_format: ui.video_format || "long",
      create_short: ui.create_short !== undefined ? Boolean(ui.create_short) : true,
      studio_mode: ui.studio_mode || state.studioMode || "prod",
    };
  }
  state.settingsModal = {
    open: true,
    mode: isProd ? "production" : "create",
    prodId: isProd ? wf.production_id : "",
    prodTitle: isProd ? (wf.title || wf.production_id) : "New Production",
    tab: state.settingsModal?.tab || "visuals",
    draft,
    saving: false,
  };
  renderSettingsModal();
  const modal = document.getElementById("prod-settings-modal");
  if (modal) modal.classList.remove("hidden");
};

window.closeSettingsModal = () => {
  state.settingsModal.open = false;
  const modal = document.getElementById("prod-settings-modal");
  if (modal) modal.classList.add("hidden");
};

window.setSettingsTab = (tabId) => {
  state.settingsModal.tab = tabId;
  renderSettingsModal();
};

window.updateSettingsDraft = (key, value) => {
  state.settingsModal.draft[key] = value;
};

window.resetSettingsModalDraft = () => {
  state.settingsModal.draft = { ...SETTINGS_DEFAULT_DRAFT };
  renderSettingsModal();
  showToast("Settings reset to defaults (click Save Settings to apply).", "info");
};

window.saveSettingsModal = async () => {
  const sm = state.settingsModal;
  if (sm.saving) return;
  const d = { ...sm.draft };
  if (sm.mode === "production" && sm.prodId) {
    sm.saving = true;
    const btn = document.getElementById("psm-save-btn");
    if (btn) btn.textContent = "Saving...";
    try {
      const r = await fetch(`/api/productions/${encodeURIComponent(sm.prodId)}/settings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(d),
      });
      const res = await r.json().catch(() => ({}));
      if (!r.ok || !res.ok) {
        showToast(res.detail || "Failed to save production settings.", "error");
        return;
      }
      showToast("Production settings saved to PostgreSQL.", "success");
      closeSettingsModal();
      pollWorkflow(true);
    } catch (e) {
      showToast(`Save error: ${e.message}`, "error");
    } finally {
      sm.saving = false;
    }
  } else {
    state.advSettings = { ...state.advSettings, ...d };
    if (d.suno_tags !== undefined) state.createSunoTags = d.suno_tags;
    if (d.style) state.selectedStyle = d.style;
    if (d.studio_mode) setStudioMode(d.studio_mode);
    showToast("Advanced settings saved for new production.", "success");
    closeSettingsModal();
    render();
  }
};

function renderSettingsModal() {
  const sm = state.settingsModal;
  const d = sm.draft || {};
  const titleEl = document.getElementById("psm-title");
  const subEl = document.getElementById("psm-subtitle");
  const sideEl = document.getElementById("psm-sidebar");
  const bodyEl = document.getElementById("psm-body");
  if (!sideEl || !bodyEl) return;

  if (titleEl) titleEl.textContent = sm.mode === "production" ? `Production Settings — ${sm.prodTitle}` : "Advanced Production Settings";
  if (subEl) subEl.textContent = sm.mode === "production" ? "Saved to PostgreSQL & applied to Resume / Artifact Regenerate" : "Applied when launching a new production";

  sideEl.innerHTML = SETTINGS_CATEGORIES.map((cat) => {
    const active = sm.tab === cat.id;
    return `
      <button type="button" onclick="setSettingsTab('${cat.id}')" class="w-full text-left px-3 py-2.5 rounded-xl flex items-center gap-2.5 transition shrink-0 ${
        active ? "bg-indigo-600 text-white shadow-sm" : "text-slate-300 hover:bg-slate-800/70"
      }">
        <i data-lucide="${cat.icon}" class="w-4 h-4 shrink-0 ${active ? "text-white" : "text-indigo-400"}"></i>
        <span class="text-xs font-semibold truncate">${cat.label}</span>
      </button>`;
  }).join("");

  const propRow = (label, hint, controlHtml) => `
    <div class="grid grid-cols-1 sm:grid-cols-12 gap-2 sm:gap-4 items-center py-3 border-b border-slate-800/70 last:border-b-0">
      <div class="sm:col-span-5">
        <div class="text-xs font-bold text-white">${label}</div>
        ${hint ? `<div class="text-[11px] text-slate-400 mt-0.5">${hint}</div>` : ""}
      </div>
      <div class="sm:col-span-7">${controlHtml}</div>
    </div>`;

  const selCls = "w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500";
  const escAttr = (s) => String(s || "").replace(/&/g, "&amp;").replace(/"/g, "&quot;");
  const activeCat = SETTINGS_CATEGORIES.find((c) => c.id === sm.tab) || SETTINGS_CATEGORIES[0];

  let rowsHtml = "";
  if (sm.tab === "visuals") {
    const styles = state.meta?.styles || ["realistic", "anime", "3d_pixar", "watercolor", "noir", "cyberpunk_scifi", "mythological_realism"];
    rowsHtml = [
      propRow("Image Backend Override", "Primary still-image model for keyframes & sets",
        `<select onchange="updateSettingsDraft('image_backend', this.value)" class="${selCls}">
          <option value="" ${!d.image_backend ? "selected" : ""}>Smart Default (Gemini Docs / fal.ai Z-Image / FLUX Sets)</option>
          <option value="fal_zimage" ${d.image_backend === "fal_zimage" ? "selected" : ""}>⚡ Z-Image-Turbo (fal.ai Cloud — ~1.5s, 8x Parallel)</option>
          <option value="gemini" ${d.image_backend === "gemini" ? "selected" : ""}>✨ Gemini 3.1 Flash Image (Fast, ~4x Cheaper Photorealism)</option>
          <option value="zimage" ${d.image_backend === "zimage" ? "selected" : ""}>🔥 Z-Image-Turbo (Local RTX 5090)</option>
          <option value="flux" ${d.image_backend === "flux" ? "selected" : ""}>🎨 FLUX.2-klein-4B (Local RTX 5090)</option>
        </select>`),
      propRow("Image Edit Backend", "Model used for reference-preserving scene edits",
        `<select onchange="updateSettingsDraft('edit_backend_image', this.value)" class="${selCls}">
          <option value="gemini" ${(d.edit_backend_image || "gemini") === "gemini" ? "selected" : ""}>Gemini 3.1 Flash Edit (Default — Best Action & Props)</option>
          <option value="flux" ${d.edit_backend_image === "flux" ? "selected" : ""}>FLUX (Local GPU)</option>
        </select>`),
      propRow("Visual Style", "Artistic & cinematic rendering style",
        `<select onchange="updateSettingsDraft('style', this.value)" class="${selCls}">
          ${styles.map((st) => `<option value="${st}" ${d.style === st ? "selected" : ""}>${st}</option>`).join("")}
        </select>`),
      propRow("Video Resolution", "Native LTX-2.5 render resolution",
        `<select onchange="updateSettingsDraft('resolution', this.value)" class="${selCls}">
          <option value="1080p" ${(d.resolution || "1080p") === "1080p" ? "selected" : ""}>1080p Native HD (Default)</option>
          <option value="720p" ${d.resolution === "720p" ? "selected" : ""}>720p Fast Draft</option>
        </select>`),
      propRow("4K Upscale Output", "Optional Lanczos/AI 4K master export",
        `<select onchange="updateSettingsDraft('upscale', this.value)" class="${selCls}">
          <option value="none" ${(d.upscale || "none") === "none" ? "selected" : ""}>1080p Only (Default)</option>
          <option value="4k" ${d.upscale === "4k" ? "selected" : ""}>4K Master Only</option>
          <option value="both" ${d.upscale === "both" ? "selected" : ""}>Both 1080p + 4K</option>
        </select>`),
    ].join("");
  } else if (sm.tab === "audio") {
    rowsHtml = [
      propRow("TTS Voiceover Engine", "Narration synthesis engine ($0 GPU)",
        `<select onchange="updateSettingsDraft('tts_narrator', this.value)" class="${selCls}">
          <option value="gemini" ${(d.tts_narrator || "gemini") === "gemini" ? "selected" : ""}>✨ Gemini 2.5 Natural TTS (Default)</option>
          <option value="azure" ${d.tts_narrator === "azure" ? "selected" : ""}>☁ Azure Speech SSML</option>
          <option value="edge" ${d.tts_narrator === "edge" ? "selected" : ""}>🎙 Edge-TTS (Free)</option>
          <option value="elevenlabs" ${d.tts_narrator === "elevenlabs" ? "selected" : ""}>🔊 ElevenLabs</option>
        </select>`),
      propRow("Narrator Voice Gender", "Voice profile for documentary & tour narration",
        `<select onchange="updateSettingsDraft('narrator', this.value)" class="${selCls}">
          <option value="auto" ${(d.narrator || "auto") === "auto" ? "selected" : ""}>Auto (Most Natural per Language)</option>
          <option value="male" ${d.narrator === "male" ? "selected" : ""}>Male Neural Voice</option>
          <option value="female" ${d.narrator === "female" ? "selected" : ""}>Female Neural Voice</option>
        </select>`),
      propRow("Suno Music / Pooled BGM", "Auto-ducked continuous studio background score",
        `<label class="inline-flex items-center gap-2.5 text-xs font-semibold text-white cursor-pointer">
          <input type="checkbox" ${d.suno ? "checked" : ""} onchange="updateSettingsDraft('suno', this.checked)" class="w-4 h-4 rounded accent-indigo-600" />
          <span>Enable Suno Music / Pooled BGM</span>
        </label>`),
      propRow("Custom Suno Music Tags", "Optional instrumentation or genre override",
        `<input type="text" value="${escAttr(d.suno_tags || "")}" oninput="updateSettingsDraft('suno_tags', this.value)" placeholder="e.g. warm documentary acoustic strings, or 142 BPM psytrance" class="${selCls}" />`),
    ].join("");
  } else if (sm.tab === "maps") {
    rowsHtml = [
      propRow("Video Format", "Aspect ratio for YouTube Long vs Shorts/Reels",
        `<select onchange="updateSettingsDraft('video_format', this.value)" class="${selCls}">
          <option value="long" ${(d.video_format || "long") === "long" ? "selected" : ""}>16:9 YouTube Long</option>
          <option value="short" ${d.video_format === "short" ? "selected" : ""}>9:16 Shorts / Reels</option>
        </select>`),
      propRow("Auto 20s 9:16 Highlight Short", "Automatically cut a vertical teaser after assembly ($0 GPU)",
        `<label class="inline-flex items-center gap-2.5 text-xs font-semibold text-white cursor-pointer">
          <input type="checkbox" ${d.create_short ? "checked" : ""} onchange="updateSettingsDraft('create_short', this.checked)" class="w-4 h-4 rounded accent-indigo-600" />
          <span>Auto-generate 20s 9:16 Highlight Short</span>
        </label>`),
      propRow("GPS Map Overlay (Tours)", "Animated route transitions for Tours & Travel",
        `<select onchange="updateSettingsDraft('map_overlay', this.value)" class="${selCls}">
          <option value="auto" ${(d.map_overlay || "auto") === "auto" ? "selected" : ""}>Smart Hybrid (Auto — PiP + Full Overview)</option>
          <option value="pip" ${d.map_overlay === "pip" ? "selected" : ""}>5.5s Large PiP</option>
          <option value="slide" ${d.map_overlay === "slide" ? "selected" : ""}>Full-Screen Route Slides</option>
          <option value="none" ${d.map_overlay === "none" ? "selected" : ""}>No Map Overlay</option>
        </select>`),
      propRow("Map Visual Theme", "Cartographic tile palette",
        `<select onchange="updateSettingsDraft('map_style', this.value)" class="${selCls}">
          <option value="dark" ${(d.map_style || "dark") === "dark" ? "selected" : ""}>Dark Cinema (Default)</option>
          <option value="voyager" ${d.map_style === "voyager" ? "selected" : ""}>Light Street (Voyager)</option>
        </select>`),
    ].join("");
  } else {
    rowsHtml = [
      propRow("Studio Quality Mode", "Test Mode (Z-Image + 720p) vs Prod Mode (Gemini + 1080p)",
        `<select onchange="updateSettingsDraft('studio_mode', this.value)" class="${selCls}">
          <option value="prod" ${(d.studio_mode || "prod") === "prod" ? "selected" : ""}>🚀 Prod Mode (Gemini 3.1 Flash Image + 1080p)</option>
          <option value="test" ${d.studio_mode === "test" ? "selected" : ""}>🧪 Test Mode (fal.ai Z-Image + 720p Draft)</option>
        </select>`),
      propRow("Metadata Storage Engine", "Enterprise multi-user SaaS persistence",
        `<div class="px-3 py-2 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs font-semibold text-emerald-500">PostgreSQL 17 (Single Source of Truth) • Media: Local Disk (Azure Blob / S3 Ready)</div>`),
    ].join("");
  }

  bodyEl.innerHTML = `
    <div class="pb-2 border-b border-slate-800/70">
      <div class="text-sm font-extrabold text-white">${activeCat.label}</div>
      <div class="text-xs text-slate-400 mt-0.5">${activeCat.desc}</div>
    </div>
    <div>${rowsHtml}</div>`;
  lucide.createIcons();
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && state.settingsModal?.open) {
    closeSettingsModal();
    return;
  }
  const modal = document.getElementById("lightbox-modal");
  if (!modal || modal.classList.contains("hidden")) return;
  if (e.target && ["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName)) return;
  if (e.key === "ArrowLeft") lightboxStep(-1);
  else if (e.key === "ArrowRight") lightboxStep(1);
  else if (e.key === "Escape") closeLightbox();
});

function _formatAskLuminaMarkdown(md) {
  const blocks = [];
  let safe = String(md || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  safe = safe.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
    const idx = blocks.length;
    blocks.push({ lang: (lang || "").toLowerCase(), code: code.trim() });
    return `@@CODEBLOCK_${idx}@@`;
  });
  safe = safe
    .replace(/\*\*(.+?)\*\*/g, '<strong class="font-bold">$1</strong>')
    .replace(/`([^`]+)`/g, '<code class="px-1 py-0.5 rounded bg-indigo-500/15 text-indigo-400 text-[11px]">$1</code>')
    .replace(/^#### (.+)$/gm, '<div class="text-[11px] font-extrabold text-indigo-400 mt-2 mb-0.5">$1</div>')
    .replace(/^### (.+)$/gm, '<div class="text-xs font-extrabold text-indigo-400 mt-2.5 mb-1">$1</div>')
    .replace(/^[-*] (.+)$/gm, '<div class="pl-3 relative"><span class="absolute left-0 text-indigo-400">•</span>$1</div>')
    .replace(/^---$/gm, '<hr class="border-slate-700/50 my-2" />')
    .replace(/\n/g, "<br>");
  blocks.forEach((b, i) => {
    const b64 = btoa(unescape(encodeURIComponent(b.code)));
    const isScript = b.lang.includes("script") || b.lang.includes("lyric");
    const html = `
      <div class="my-2 rounded-xl border border-indigo-500/40 overflow-hidden" style="background:#0f172a">
        <div class="px-2.5 py-1.5 border-b border-slate-800 flex items-center justify-between gap-1.5" style="background:#1e293b">
          <span class="text-[10px] font-bold uppercase" style="color:#a5b4fc">${b.lang || "prompt"}</span>
          <div class="flex items-center gap-1">
            <button type="button" onclick="copyAskLuminaSnippet('${b64}', this)" class="px-2 py-0.5 rounded text-[10px] font-semibold" style="background:#334155;color:#f8fafc">📋 Copy</button>
            <button type="button" onclick="applyAskLuminaSnippet('${b64}', 'theme', this)" class="px-2 py-0.5 rounded bg-indigo-600 hover:bg-indigo-500 text-[10px] font-bold" style="color:#ffffff">✨ To Theme</button>
            <button type="button" onclick="applyAskLuminaSnippet('${b64}', 'script', this)" class="px-2 py-0.5 rounded bg-emerald-600 hover:bg-emerald-500 text-[10px] font-bold" style="color:#ffffff">📝 To Script</button>
          </div>
        </div>
        <pre class="p-2.5 text-[11px] whitespace-pre-wrap font-mono leading-relaxed" style="color:#f1f5f9">${b.code.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")}</pre>
      </div>`;
    safe = safe.replace(`@@CODEBLOCK_${i}@@`, html);
  });
  return safe;
}

window.copyAskLuminaSnippet = async (b64, btn) => {
  try {
    const txt = decodeURIComponent(escape(atob(b64)));
    await navigator.clipboard.writeText(txt);
    if (btn) { const old = btn.textContent; btn.textContent = "✓ Copied"; setTimeout(() => { btn.textContent = old; }, 1400); }
  } catch {}
};

window.applyAskLuminaSnippet = (b64, target, btn = null) => {
  try {
    const txt = decodeURIComponent(escape(atob(b64))).trim();
    if (!txt) return;
    if (target === "script") {
      state.createCustomScript = txt;
      state.showCustomScript = true;
    } else {
      state.createTheme = txt;
    }
    if (btn) {
      const old = btn.textContent;
      btn.textContent = target === "script" ? "✓ Sent to Script" : "✓ Sent to Theme";
      setTimeout(() => { btn.textContent = old; }, 1600);
    }
    if (state.view !== "create") {
      navigate("create");
    } else {
      render();
      setTimeout(() => {
        const el = document.getElementById(target === "script" ? "prod-custom-script" : "prod-theme");
        if (el) {
          el.value = txt;
          el.scrollIntoView({ behavior: "smooth", block: "center" });
          el.classList.add("ring-2", "ring-emerald-500");
          setTimeout(() => el.classList.remove("ring-2", "ring-emerald-500"), 1500);
        }
      }, 40);
    }
  } catch {}
};

function renderAskLuminaDrawer() {
  const drawer = document.getElementById("ask-lumina-drawer");
  if (!drawer) return;
  if (!state.askLuminaOpen) {
    drawer.classList.add("hidden");
    return;
  }
  drawer.classList.remove("hidden");
  const prodTitle = state.workflowData?.title || "";
  const ctxEl = document.getElementById("ask-lumina-ctx-badge");
  if (ctxEl) {
    ctxEl.textContent = prodTitle && state.view === "workflow"
      ? `Viewing: ${prodTitle}`
      : `Screen: ${state.view} • Producer & Prompt AI`;
  }
  const chipsEl = document.getElementById("ask-lumina-chips");
  if (chipsEl) {
    const hasProd = Boolean((state.workflowData?.production_id || state.activeProductionId) && (state.view === "workflow" || state.view === "timeline"));
    const chips = hasProd
      ? [
          ["🎬 Evaluate Video & Visuals", "Evaluate this production's visuals, continuity, props, pacing, and technical specs, and give me 2-3 specific improvements.", true],
          ["🔍 Fact-Check Script", "Fact-check every factual claim, place, and detail in this production's storyboard script and flag anything inaccurate or hallucinated.", false],
          ["🔥 Viral YouTube Titles", "Give me 5 high-CTR YouTube titles, a punchy description, and hashtags for this production.", false],
          ["🛠️ Diagnose Issues", "Check the current production status and explain any issues or recommendations.", false],
        ]
      : [
          ["✨ Write a Viral Reel Prompt", "Write a ready-to-use 30s comedy Reel prompt + Telugu dialogue script in ```script``` format.", false],
          ["🎤 Write a Concert Prompt", "Write a ready-to-use 30s energetic indoor fusion concert prompt + bilingual lyrics.", false],
          ["🌍 BBC Documentary Idea", "Suggest a fresh BBC-style country documentary angle with a ready-to-use prompt.", false],
          ["💡 Platform Tips", "How do I get the sharpest lip-sync and best video quality in Lumina Studio?", false],
        ];
    chipsEl.innerHTML = chips.map(([lbl, promptTxt, vis]) => `
      <button type="button" onclick="sendAskLumina(${JSON.stringify(promptTxt).replace(/"/g, "&quot;")}, ${vis})" class="px-2 py-1 rounded-lg bg-slate-800/90 hover:bg-indigo-600/30 border border-slate-700/80 hover:border-indigo-500/60 text-[10px] font-semibold text-slate-200 transition">${lbl}</button>
    `).join("");
  }
  const msgEl = document.getElementById("ask-lumina-messages");
  if (msgEl) {
    if (!state.askLuminaMessages.length) {
      msgEl.innerHTML = `
        <div class="p-3.5 rounded-xl bg-indigo-500/10 border border-indigo-500/30 text-slate-300 space-y-1.5">
          <div class="font-bold text-white">👋 Hi! I'm Ask Lumina.</div>
          <div>I can see your current screen${prodTitle ? ` (<strong class="text-indigo-300">${prodTitle}</strong>)` : ""} and help you:</div>
          <div class="text-[11px] text-slate-400">• Evaluate finished videos &amp; keyframes visually<br>• Fact-check documentary scripts<br>• Generate ready-to-paste Prompts, Scripts &amp; Lyrics<br>• Answer any question about Lumina Studio</div>
        </div>`;
    } else {
      msgEl.innerHTML = state.askLuminaMessages.map((m) => {
        const msgB64 = m.role === "assistant" ? btoa(unescape(encodeURIComponent(String(m.text || "").replace(/```[a-zA-Z0-9_-]*\n?|```/g, "").trim()))) : "";
        return `
        <div class="${m.role === "user" ? "ml-8 bg-indigo-600/25 border-indigo-500/40 text-white" : "mr-2 bg-slate-900/90 border-slate-800 text-slate-200"} p-3 rounded-xl border leading-relaxed">
          <div class="text-[10px] font-bold uppercase mb-1 ${m.role === "user" ? "text-indigo-300" : "text-emerald-400"}">${m.role === "user" ? "You" : "✨ Ask Lumina"}${m.visual_note ? ` <span class="text-[9px] text-indigo-400 font-normal">• 👁 Visuals inspected</span>` : ""}</div>
          <div>${m.role === "user" ? String(m.text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/\n/g, "<br>") : _formatAskLuminaMarkdown(m.text)}</div>
          ${m.role === "assistant" && !String(m.text || "").startsWith("⚠️") ? `
            <div class="mt-2.5 pt-2 border-t border-slate-800/80 flex flex-wrap items-center gap-1.5">
              <button type="button" onclick="copyAskLuminaSnippet('${msgB64}', this)" class="px-2 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-[10px] font-semibold text-slate-200">📋 Copy All</button>
              <button type="button" onclick="applyAskLuminaSnippet('${msgB64}', 'theme', this)" class="px-2 py-1 rounded-md bg-indigo-600/90 hover:bg-indigo-500 text-[10px] font-bold text-white">✨ Send to Theme</button>
              <button type="button" onclick="applyAskLuminaSnippet('${msgB64}', 'script', this)" class="px-2 py-1 rounded-md bg-emerald-600/90 hover:bg-emerald-500 text-[10px] font-bold text-white">📝 Send to Script</button>
            </div>` : ""}
        </div>`;
      }).join("") + (state.askLuminaLoading ? `<div class="p-3 rounded-xl bg-slate-900 border border-slate-800 text-indigo-400 flex items-center gap-2"><span class="w-3.5 h-3.5 rounded-full border-2 border-indigo-400 border-t-transparent animate-spin inline-block"></span><span>Lumina is thinking &amp; inspecting context...</span></div>` : "");
      msgEl.scrollTop = msgEl.scrollHeight;
    }
  }
  lucide.createIcons();
}

window.toggleAskLumina = (forceState = null) => {
  state.askLuminaOpen = forceState !== null ? Boolean(forceState) : !state.askLuminaOpen;
  renderAskLuminaDrawer();
  if (state.askLuminaOpen) setTimeout(() => document.getElementById("ask-lumina-input")?.focus(), 50);
};

window.clearAskLumina = () => {
  state.askLuminaMessages = [];
  renderAskLuminaDrawer();
};

window.sendAskLumina = async (presetText = null, forceVisuals = null) => {
  if (state.askLuminaLoading) return;
  const inp = document.getElementById("ask-lumina-input");
  const text = (presetText !== null ? String(presetText) : (inp?.value || "")).trim();
  if (!text) return;
  if (inp && presetText === null) inp.value = "";
  const history = state.askLuminaMessages.slice(-8).map((m) => ({ role: m.role, text: m.text }));
  state.askLuminaMessages.push({ role: "user", text });
  state.askLuminaLoading = true;
  renderAskLuminaDrawer();
  try {
    const include_visuals = forceVisuals !== null ? Boolean(forceVisuals) : Boolean(document.getElementById("ask-lumina-visuals")?.checked);
    const r = await fetch("/api/ask-lumina", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text,
        history,
        view: state.view,
        production_id: state.workflowData?.production_id || state.activeProductionId || "",
        include_visuals,
      }),
    });
    const d = await r.json();
    if (r.ok && d.reply) {
      state.askLuminaMessages.push({ role: "assistant", text: d.reply, visual_note: d.inspected_visuals ? d.visual_note : "" });
    } else {
      state.askLuminaMessages.push({ role: "assistant", text: `⚠️ ${d.detail || "Could not reach Ask Lumina."}` });
    }
  } catch (err) {
    state.askLuminaMessages.push({ role: "assistant", text: `⚠️ Network error: ${err.message}` });
  } finally {
    state.askLuminaLoading = false;
    renderAskLuminaDrawer();
  }
};


state.walletData = null;
state.billingTab = "overview";
state.usageGranularity = "daily";
state.usageData = null;
state.lastPaymentReceipt = null;

async function loadUsageAnalytics(granularity = "daily") {
  state.usageGranularity = granularity;
  try {
    const r = await fetch(`/api/analytics/usage?granularity=${encodeURIComponent(granularity)}`);
    if (r.ok) {
      state.usageData = await r.json();
      if (state.view === "billing") render();
    }
  } catch {}
}

window.setBillingTab = (tab) => {
  state.billingTab = tab;
  if (tab === "usage" && !state.usageData) loadUsageAnalytics(state.usageGranularity || "daily");
  render();
};

window.setUsageGranularity = (g) => {
  state.usageGranularity = g;
  loadUsageAnalytics(g);
  render();
};

window._submitScreenCheckout = async (paymentProvider, presetAmt = null) => {
  const amtInput = document.getElementById("bs-amount-input");
  const poolSel = document.getElementById("bs-pool-select");
  const amount = presetAmt !== null ? Number(presetAmt) : Number(amtInput?.value || 0);
  const targetPool = poolSel?.value || "wallet";
  if (!amount || amount <= 0) {
    alert("Enter a valid USD amount (e.g. 25).");
    return;
  }
  try {
    const r = await fetch("/api/billing/checkout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        payment_provider: paymentProvider,
        target_pool: targetPool,
        amount_usd: amount,
        auto_complete_sandbox: true,
      }),
    });
    const res = await r.json().catch(() => ({}));
    if (!r.ok) {
      alert(res.detail || `${paymentProvider} payment failed`);
      return;
    }
    if (res.checkout_url) {
      window.open(res.checkout_url, "_blank");
    }
    state.lastPaymentReceipt = {
      provider: paymentProvider,
      amount_usd: amount,
      ai_credits: Math.round(amount * 100),
      target_pool: targetPool,
      transaction_id: res.transaction_id || "",
      external_id: res.external_id || "",
      mode: res.mode || "sandbox",
      status: res.status || "completed",
    };
    await refreshWallet();
    render();
  } catch (err) {
    alert(`Payment error: ${err.message}`);
  }
};

function renderBillingView() {
  const w = state.walletData || {
    org_id: "org_personal",
    balance_usd: 0,
    ai_credits: 0,
    used_balance_usd: 0,
    used_ai_credits: 0,
    credits_per_usd: 100,
    live_hourly_usd: 0,
    healthy_workers: 0,
    vast_live_balance_usd: null,
    provider_allocations: {},
    payment_providers: [],
    ledger: [],
    transactions: [],
  };
  const tab = state.billingTab || "overview";
  const bal = Number(w.balance_usd || 0);
  const cpu = Number(w.credits_per_usd || 100);
  const cr = Number(w.ai_credits || Math.round(bal * cpu));
  const usedUsd = Number(w.used_balance_usd ?? w.spent_total_usd ?? 0);
  const usedCr = Number(w.used_ai_credits || Math.round(usedUsd * cpu));
  const rate = Number(w.live_hourly_usd || 0);
  const alloc = w.provider_allocations || {};
  const providers = w.payment_providers || [];
  const u = state.usageData || { granularity: state.usageGranularity || "daily", series: [], by_type: [], summary: {} };
  const series = u.series || [];
  const maxCost = Math.max(0.01, ...series.map((s) => Number(s.cost_usd || 0)));

  return `
    <div class="w-full space-y-4">
      <!-- Header & Sub-Tabs -->
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 class="text-2xl font-extrabold text-white flex items-center gap-2.5">
            <i data-lucide="credit-card" class="w-6 h-6 text-indigo-400"></i> Billing, Usage &amp; AI Credits
          </h1>
          <p class="text-sm text-slate-400 mt-1">Manage available balance, add credits via <strong>Stripe</strong> or <strong>PayPal</strong>, and monitor hourly, daily, and weekly consumption.</p>
        </div>
        <div class="flex items-center gap-1.5 bg-slate-900/80 p-1 rounded-xl border border-slate-800 self-start">
          <button onclick="setBillingTab('overview')" class="px-3.5 py-1.5 rounded-lg text-xs font-bold transition ${tab === "overview" ? "bg-indigo-600 text-white shadow" : "text-slate-300 hover:text-white"}">💳 Billing &amp; Add Credits</button>
          <button onclick="setBillingTab('usage')" class="px-3.5 py-1.5 rounded-lg text-xs font-bold transition ${tab === "usage" ? "bg-indigo-600 text-white shadow" : "text-slate-300 hover:text-white"}">📈 Usage (Hourly/Daily/Weekly)</button>
          <button onclick="setBillingTab('credits')" class="px-3.5 py-1.5 rounded-lg text-xs font-bold transition ${tab === "credits" ? "bg-indigo-600 text-white shadow" : "text-slate-300 hover:text-white"}">🪙 Credits &amp; Transactions</button>
        </div>
      </div>

      <!-- Persistent 4 KPI Cards -->
      <div class="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div class="glass rounded-2xl p-4 border border-emerald-500/30">
          <div class="text-[11px] font-bold uppercase text-slate-400">Available Balance</div>
          <div class="text-2xl font-extrabold text-emerald-400 mt-1">$${bal.toFixed(2)}</div>
          <div class="text-[11px] text-indigo-400 font-bold mt-0.5">${cr.toLocaleString()} AI Credits (${cpu} cr/$1)</div>
        </div>
        <div class="glass rounded-2xl p-4 border border-amber-500/30">
          <div class="text-[11px] font-bold uppercase text-slate-400">Used Balance (All-Time)</div>
          <div class="text-2xl font-extrabold text-amber-400 mt-1">$${usedUsd.toFixed(2)}</div>
          <div class="text-[11px] text-slate-400 mt-0.5">${usedCr.toLocaleString()} AI Credits consumed</div>
        </div>
        <div class="glass rounded-2xl p-4">
          <div class="text-[11px] font-bold uppercase text-slate-400">Live GPU Burn Rate</div>
          <div class="text-2xl font-extrabold ${rate > 0 ? "text-amber-400" : "text-slate-200"} mt-1">$${rate.toFixed(2)}<span class="text-xs font-semibold">/hr</span></div>
          <div class="text-[11px] text-slate-400 mt-0.5">${w.healthy_workers || 0} active GPU worker(s)</div>
        </div>
        <div class="glass rounded-2xl p-4">
          <div class="text-[11px] font-bold uppercase text-slate-400">Upstream Vast.ai Balance</div>
          <div class="text-2xl font-extrabold text-sky-400 mt-1">${w.vast_live_balance_usd !== null && w.vast_live_balance_usd !== undefined ? `$${Number(w.vast_live_balance_usd).toFixed(2)}` : "Synced"}</div>
          <div class="text-[11px] text-slate-400 mt-0.5">Org: ${escapeHtml(w.org_id || "org_personal")}</div>
        </div>
      </div>

      ${tab === "overview" ? `
        <!-- Add Credits Checkout Card (Stripe & PayPal) -->
        <div class="glass rounded-2xl p-5 space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 class="text-base font-extrabold text-white">⚡ Add Credits (Stripe &amp; PayPal)</h2>
              <p class="text-xs text-slate-400">Top up your unified Lumina wallet or pre-allocate credits directly to Vast.ai, Google Gemini, fal.ai, or Suno Music.</p>
            </div>
            <div class="flex items-center gap-2">
              ${providers.map((pp) => `
                <span class="px-2.5 py-1 rounded-full text-[10px] font-bold ${pp.online ? "bg-emerald-500/15 text-emerald-400 border border-emerald-500/30" : "bg-rose-500/15 text-rose-400"}">
                  ${pp.provider.toUpperCase()} • ${pp.online ? pp.mode : "offline"}
                </span>`).join("")}
            </div>
          </div>

          ${state.lastPaymentReceipt ? `
            <div class="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/40 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div class="text-emerald-300 font-semibold">
                ✅ Payment ${escapeHtml(state.lastPaymentReceipt.status)} via <strong>${escapeHtml(state.lastPaymentReceipt.provider.toUpperCase())}</strong> (${escapeHtml(state.lastPaymentReceipt.mode)}):
                Added <strong>$${Number(state.lastPaymentReceipt.amount_usd).toFixed(2)}</strong> (${Number(state.lastPaymentReceipt.ai_credits).toLocaleString()} AI Credits) → <strong>${escapeHtml(state.lastPaymentReceipt.target_pool.toUpperCase())}</strong>
                <span class="text-[10px] text-slate-400 ml-1">Tx: ${escapeHtml(state.lastPaymentReceipt.transaction_id)}</span>
              </div>
              <button onclick="state.lastPaymentReceipt = null; render();" class="text-slate-400 hover:text-white font-bold">✕</button>
            </div>` : ""}

          <div class="grid grid-cols-1 md:grid-cols-12 gap-3">
            <div class="md:col-span-5">
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Credit Pool Destination</label>
              <select id="bs-pool-select" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2.5 text-xs text-white">
                <option value="wallet">🌐 Lumina Unified Wallet (Auto-Route All Providers)</option>
                <option value="vast">🖥️ Vast.ai GPU Compute Pool</option>
                <option value="gemini">✨ Google Gemini (Scripts, Images, Ask Lumina)</option>
                <option value="fal">🎨 fal.ai (FLUX / Z-Image / Qwen)</option>
                <option value="suno">🎵 Suno AI Music &amp; Vocals</option>
              </select>
            </div>
            <div class="md:col-span-3">
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Amount (USD)</label>
              <input id="bs-amount-input" type="number" min="1" step="1" value="25" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2.5 text-xs text-white font-bold" />
            </div>
            <div class="md:col-span-4 flex items-end gap-2">
              <button onclick="_submitScreenCheckout('stripe')" class="flex-1 py-2.5 px-3 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold shadow cursor-pointer">💳 Pay with Stripe</button>
              <button onclick="_submitScreenCheckout('paypal')" class="flex-1 py-2.5 px-3 rounded-xl bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold shadow cursor-pointer">🅿️ Pay with PayPal</button>
            </div>
          </div>

          <div class="flex flex-wrap items-center gap-2 pt-1">
            <span class="text-[11px] text-slate-400 font-semibold">Quick Credit Packs:</span>
            ${[10, 25, 50, 100, 250].map((v) => `
              <div class="inline-flex items-center rounded-xl border border-slate-700/80 overflow-hidden bg-slate-900/70">
                <span class="px-2.5 py-1.5 text-[11px] font-bold text-white">$${v} <span class="text-indigo-400 font-normal">(${(v * cpu).toLocaleString()} cr)</span></span>
                <button onclick="_submitScreenCheckout('stripe', ${v})" class="px-2 py-1.5 bg-indigo-600/80 hover:bg-indigo-500 text-white text-[10px] font-bold border-l border-slate-700">Stripe</button>
                <button onclick="_submitScreenCheckout('paypal', ${v})" class="px-2 py-1.5 bg-sky-600/80 hover:bg-sky-500 text-white text-[10px] font-bold border-l border-slate-700">PayPal</button>
              </div>`).join("")}
          </div>

          <!-- Per-Provider Allocated Credit Pools -->
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-2">
            ${[
              ["vast", "🖥️ Vast.ai GPU Pool", alloc.vast || 0],
              ["gemini", "✨ Google Gemini Pool", alloc.gemini || 0],
              ["fal", "🎨 fal.ai Image Pool", alloc.fal || 0],
              ["suno", "🎵 Suno Music Pool", alloc.suno || 0],
            ].map(([, label, amt]) => `
              <div class="p-3 rounded-xl bg-slate-900/70 border border-slate-800">
                <div class="text-[11px] font-semibold text-slate-300">${label}</div>
                <div class="text-lg font-extrabold text-emerald-400 mt-0.5">$${Number(amt).toFixed(2)}</div>
                <div class="text-[10px] text-indigo-400 font-semibold">${Math.round(Number(amt) * cpu).toLocaleString()} AI Credits</div>
              </div>`).join("")}
          </div>
        </div>
      ` : tab === "usage" ? `
        <!-- Hourly / Daily / Weekly Usage Analytics -->
        <div class="glass rounded-2xl p-5 space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 class="text-base font-extrabold text-white">📈 Compute &amp; AI Credit Usage (${escapeHtml(u.granularity || "daily")})</h2>
              <p class="text-xs text-slate-400">Powered by <code class="text-indigo-400">lumina-analytics</code> • Window: <strong>${escapeHtml(u.lookback || "14 days")}</strong></p>
            </div>
            <div class="flex items-center gap-1.5 bg-slate-900 p-1 rounded-xl border border-slate-800">
              ${[["hourly", "Hourly (24h)"], ["daily", "Daily (14d)"], ["weekly", "Weekly (8w)"]].map(([g, lbl]) => `
                <button onclick="setUsageGranularity('${g}')" class="px-3 py-1 rounded-lg text-xs font-bold transition ${state.usageGranularity === g ? "bg-indigo-600 text-white" : "text-slate-300 hover:text-white"}">${lbl}</button>`).join("")}
            </div>
          </div>

          <!-- Period Summary -->
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div class="p-3 rounded-xl bg-slate-900/70 border border-slate-800">
              <div class="text-[10px] uppercase font-bold text-slate-400">Period Spend</div>
              <div class="text-lg font-extrabold text-emerald-400 mt-0.5">$${Number(u.summary?.total_cost_usd || 0).toFixed(2)}</div>
            </div>
            <div class="p-3 rounded-xl bg-slate-900/70 border border-slate-800">
              <div class="text-[10px] uppercase font-bold text-slate-400">Period AI Credits</div>
              <div class="text-lg font-extrabold text-indigo-400 mt-0.5">${Number(u.summary?.total_ai_credits || 0).toLocaleString()} cr</div>
            </div>
            <div class="p-3 rounded-xl bg-slate-900/70 border border-slate-800">
              <div class="text-[10px] uppercase font-bold text-slate-400">GPU Compute Mins</div>
              <div class="text-lg font-extrabold text-white mt-0.5">${Number(u.summary?.total_gpu_mins || 0).toFixed(1)}m</div>
            </div>
            <div class="p-3 rounded-xl bg-slate-900/70 border border-slate-800">
              <div class="text-[10px] uppercase font-bold text-slate-400">Artifacts Metered</div>
              <div class="text-lg font-extrabold text-white mt-0.5">${Number(u.summary?.total_artifacts || 0)}</div>
            </div>
          </div>

          <!-- Interactive Bar Chart -->
          ${series.length ? `
            <div class="p-4 rounded-xl bg-slate-950/60 border border-slate-800">
              <div class="flex items-end gap-2 h-44 pt-4">
                ${series.map((pt) => {
                  const hPct = Math.max(8, Math.round((Number(pt.cost_usd || 0) / maxCost) * 100));
                  return `
                    <div class="flex-1 flex flex-col items-center justify-end h-full gap-1 min-w-[28px]" title="${escapeHtml(pt.label)}: $${Number(pt.cost_usd).toFixed(3)} (${pt.ai_credits} cr, ${pt.gpu_mins}m GPU)">
                      <div class="text-[10px] font-bold text-emerald-400">$${Number(pt.cost_usd).toFixed(2)}</div>
                      <div class="w-full max-w-[44px] rounded-t-lg lumina-grad transition-all" style="height:${hPct}%"></div>
                      <div class="text-[10px] text-slate-400 truncate w-full text-center">${escapeHtml(pt.label)}</div>
                    </div>`;
                }).join("")}
              </div>
            </div>` : `<div class="py-10 text-center text-xs text-slate-400 rounded-xl border border-slate-800 bg-slate-900/30">No metered usage in this ${escapeHtml(u.granularity)} window yet.</div>`}

          <!-- Model Type Breakdown + Bucket Table -->
          <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
            <div class="lg:col-span-5 rounded-xl border border-slate-800 bg-slate-900/40 p-3.5 space-y-2">
              <div class="text-xs font-bold uppercase text-slate-300">Usage by Model Type</div>
              ${(u.by_type || []).length ? (u.by_type || []).map((bt) => `
                <div class="flex items-center justify-between text-xs py-1.5 border-b border-slate-800/60 last:border-0">
                  <div>
                    <span class="px-1.5 py-0.5 rounded bg-indigo-500/20 text-indigo-400 text-[10px] font-bold uppercase">${escapeHtml(bt.model_type)}</span>
                    <span class="text-[11px] text-slate-400 ml-1.5">${bt.artifacts} artifacts • ${bt.gpu_mins}m GPU</span>
                  </div>
                  <div class="text-right">
                    <span class="font-bold text-emerald-400">$${Number(bt.cost_usd).toFixed(3)}</span>
                    <span class="text-[10px] text-indigo-400 ml-1">(${bt.ai_credits} cr)</span>
                  </div>
                </div>`).join("") : `<div class="text-xs text-slate-500 py-4 text-center">No breakdown rows yet.</div>`}
            </div>
            <div class="lg:col-span-7 rounded-xl border border-slate-800 overflow-hidden">
              <table class="w-full text-left text-xs">
                <thead class="bg-slate-950/70 text-[10px] uppercase text-slate-400 border-b border-slate-800">
                  <tr><th class="px-3 py-2">Period</th><th class="px-3 py-2 text-right">Artifacts</th><th class="px-3 py-2 text-right">GPU Mins</th><th class="px-3 py-2 text-right">Cost ($)</th><th class="px-3 py-2 text-right">AI Credits</th></tr>
                </thead>
                <tbody class="divide-y divide-slate-800/70">
                  ${series.slice().reverse().map((pt) => `
                    <tr class="hover:bg-slate-800/30">
                      <td class="px-3 py-2 font-semibold text-white">${escapeHtml(pt.label)}</td>
                      <td class="px-3 py-2 text-right text-slate-300">${pt.artifacts}</td>
                      <td class="px-3 py-2 text-right text-slate-300">${Number(pt.gpu_mins).toFixed(2)}m</td>
                      <td class="px-3 py-2 text-right font-bold text-emerald-400">$${Number(pt.cost_usd).toFixed(3)}</td>
                      <td class="px-3 py-2 text-right font-bold text-indigo-400">${Number(pt.ai_credits).toLocaleString()} cr</td>
                    </tr>`).join("")}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ` : `
        <!-- Credits & Payment Transactions Screen -->
        <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div class="glass rounded-2xl p-4 space-y-3">
            <div class="text-sm font-bold text-white">💳 Payment Transactions (Stripe &amp; PayPal)</div>
            ${(w.transactions || []).length ? `
              <div class="overflow-x-auto rounded-xl border border-slate-800">
                <table class="w-full text-left text-[11px]">
                  <thead class="bg-slate-950/70 text-[10px] uppercase text-slate-400 border-b border-slate-800">
                    <tr><th class="px-3 py-2">Provider</th><th class="px-3 py-2">Pool</th><th class="px-3 py-2">Status</th><th class="px-3 py-2 text-right">Amount</th><th class="px-3 py-2 text-right">Credits</th></tr>
                  </thead>
                  <tbody class="divide-y divide-slate-800/70">
                    ${(w.transactions || []).map((tx) => `
                      <tr>
                        <td class="px-3 py-2 font-bold uppercase text-indigo-400">${escapeHtml(tx.payment_provider)} <span class="text-[9px] text-slate-400">(${escapeHtml(tx.mode)})</span></td>
                        <td class="px-3 py-2 uppercase text-slate-300">${escapeHtml(tx.target_pool)}</td>
                        <td class="px-3 py-2"><span class="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-400 text-[10px] font-bold uppercase">${escapeHtml(tx.status)}</span></td>
                        <td class="px-3 py-2 text-right font-bold text-emerald-400">$${Number(tx.amount_usd).toFixed(2)}</td>
                        <td class="px-3 py-2 text-right font-semibold text-indigo-400">+${Number(tx.ai_credits).toLocaleString()} cr</td>
                      </tr>`).join("")}
                  </tbody>
                </table>
              </div>` : `<div class="text-xs text-slate-400 py-6 text-center">No Stripe or PayPal transactions yet.</div>`}
          </div>
          <div class="glass rounded-2xl p-4 space-y-3">
            <div class="text-sm font-bold text-white">🪙 AI Credits Ledger</div>
            ${(w.ledger || []).length ? `
              <div class="overflow-x-auto rounded-xl border border-slate-800">
                <table class="w-full text-left text-[11px]">
                  <thead class="bg-slate-950/70 text-[10px] uppercase text-slate-400 border-b border-slate-800">
                    <tr><th class="px-3 py-2">Pool</th><th class="px-3 py-2">Description</th><th class="px-3 py-2 text-right">USD</th><th class="px-3 py-2 text-right">Credits</th></tr>
                  </thead>
                  <tbody class="divide-y divide-slate-800/70">
                    ${(w.ledger || []).map((row) => `
                      <tr>
                        <td class="px-3 py-2 font-bold uppercase text-indigo-400">${escapeHtml(row.provider)}</td>
                        <td class="px-3 py-2 text-slate-300">${escapeHtml(row.description)}</td>
                        <td class="px-3 py-2 text-right font-bold text-emerald-400">+$${Number(row.amount_usd).toFixed(2)}</td>
                        <td class="px-3 py-2 text-right font-semibold text-indigo-400">+${Number(row.ai_credits).toLocaleString()} cr</td>
                      </tr>`).join("")}
                  </tbody>
                </table>
              </div>` : `<div class="text-xs text-slate-400 py-6 text-center">No credit ledger entries yet.</div>`}
          </div>
        </div>
      `}
    </div>`;
}


// ============================================================================
// SUBSCRIPTION PLANS, BRAND KIT & VOICES, SOCIAL SCHEDULER & ENTERPRISE HUB
// ============================================================================
state.billingPlansData = null;
state.brandData = null;
state.schedulerData = null;
state.collabData = null;
state.lastCreatedApiKey = null;

async function loadBillingPlans() {
  try {
    const r = await fetch("/api/billing/plans");
    if (r.ok) {
      state.billingPlansData = await r.json();
      if (state.view === "billing") render();
    }
  } catch {}
}

window.subscribePlan = async (planCode) => {
  const r = await fetch("/api/billing/subscribe", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ plan_code: planCode, payment_provider: "stripe" }),
  });
  if (r.ok) {
    state.billingPlansData = await r.json();
    await refreshWallet();
    render();
  }
};

window.saveBillingControls = async () => {
  const body = {
    auto_topup_enabled: !!document.getElementById("bc-autotopup")?.checked,
    auto_topup_threshold_credits: Number(document.getElementById("bc-thresh")?.value || 500),
    auto_topup_amount_usd: Number(document.getElementById("bc-amt")?.value || 25),
    auto_topup_provider: "stripe",
    monthly_spend_cap_usd: Number(document.getElementById("bc-cap")?.value || 250),
    alert_pct: 80,
  };
  const r = await fetch("/api/billing/controls", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (r.ok) {
    state.billingPlansData = await r.json();
    showToast("Billing guardrails & Auto-Top-Up saved!", "success");
    render();
  }
};

async function loadBrandOverview() {
  try {
    const r = await fetch("/api/brand/overview");
    if (r.ok) {
      state.brandData = await r.json();
      if (state.view === "brand") render();
    }
  } catch {}
}

window.saveBrandKit = async () => {
  const body = {
    brand_name: document.getElementById("bk-name")?.value || "Lumina Studio",
    primary_color: document.getElementById("bk-primary")?.value || "#6366f1",
    accent_color: document.getElementById("bk-accent")?.value || "#10b981",
    font_family: document.getElementById("bk-font")?.value || "Inter",
    watermark_position: document.getElementById("bk-pos")?.value || "top-right",
    watermark_opacity: Number(document.getElementById("bk-op")?.value || 0.85),
    auto_apply_export: !!document.getElementById("bk-auto")?.checked,
  };
  const r = await fetch("/api/brand/kit", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (r.ok) {
    await loadBrandOverview();
    showToast("Brand Kit saved!", "success");
  }
};

window.uploadBrandLogo = async () => {
  const f = document.getElementById("bk-logo-file")?.files?.[0];
  if (!f) return;
  const fd = new FormData();
  fd.append("file", f);
  const r = await fetch("/api/brand/logo", { method: "POST", body: fd });
  if (r.ok) {
    await loadBrandOverview();
    showToast("Brand logo uploaded!", "success");
  }
};

window.uploadVoiceClone = async () => {
  const f = document.getElementById("vc-file")?.files?.[0];
  const name = document.getElementById("vc-name")?.value?.trim();
  if (!f || !name) { alert("Provide a voice name and audio sample (.wav/.mp3)."); return; }
  const fd = new FormData();
  fd.append("name", name);
  fd.append("language", document.getElementById("vc-lang")?.value || "English");
  fd.append("gender", document.getElementById("vc-gender")?.value || "neutral");
  fd.append("character_tag", document.getElementById("vc-char")?.value || "");
  fd.append("file", f);
  const r = await fetch("/api/brand/voices", { method: "POST", body: fd });
  if (r.ok) {
    await loadBrandOverview();
    showToast("Voice clone sample registered!", "success");
  }
};

window.deleteVoiceClone = async (vid) => {
  await fetch(`/api/brand/voices/${encodeURIComponent(vid)}`, { method: "DELETE" });
  await loadBrandOverview();
};

function renderBrandVoiceView() {
  const bd = state.brandData || { brand_kit: {}, voices: [], sfx: [] };
  const bk = bd.brand_kit || {};
  return `
    <div class="w-full space-y-4">
      <div>
        <h1 class="text-2xl font-extrabold text-white flex items-center gap-2.5"><i data-lucide="palette" class="w-6 h-6 text-indigo-400"></i> Brand Kit, Voice Cloning &amp; SFX Library</h1>
        <p class="text-sm text-slate-400 mt-1">Powered by standalone microservice <code class="text-indigo-400">lumina-brand-voice</code> (:8773).</p>
      </div>
      <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div class="glass rounded-2xl p-5 space-y-3">
          <h2 class="text-sm font-extrabold text-white uppercase tracking-wider">🏷️ Organization Brand Kit</h2>
          <div class="grid grid-cols-2 gap-2.5">
            <div><label class="text-[10px] text-slate-400 uppercase font-bold">Brand Name</label><input id="bk-name" value="${escapeHtml(bk.brand_name || "Lumina Studio")}" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white mt-1" /></div>
            <div><label class="text-[10px] text-slate-400 uppercase font-bold">Watermark Position</label>
              <select id="bk-pos" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white mt-1">
                ${["top-right", "top-left", "bottom-right", "bottom-left"].map((p) => `<option value="${p}" ${bk.watermark_position === p ? "selected" : ""}>${p}</option>`).join("")}
              </select>
            </div>
            <div><label class="text-[10px] text-slate-400 uppercase font-bold">Primary Color</label><input id="bk-primary" type="color" value="${bk.primary_color || "#6366f1"}" class="w-full h-9 bg-slate-900 border border-slate-700 rounded-xl p-1 mt-1" /></div>
            <div><label class="text-[10px] text-slate-400 uppercase font-bold">Accent Color</label><input id="bk-accent" type="color" value="${bk.accent_color || "#10b981"}" class="w-full h-9 bg-slate-900 border border-slate-700 rounded-xl p-1 mt-1" /></div>
          </div>
          <div class="flex items-center gap-3 pt-1">
            ${bk.logo_url ? `<img src="${bk.logo_url}" class="w-12 h-12 rounded-xl object-contain bg-slate-950 border border-slate-700 p-1" />` : `<div class="w-12 h-12 rounded-xl bg-slate-900 border border-dashed border-slate-700 flex items-center justify-center text-[10px] text-slate-500">Logo</div>`}
            <input id="bk-logo-file" type="file" accept="image/*" onchange="uploadBrandLogo()" class="text-xs text-slate-300" />
          </div>
          <label class="flex items-center gap-2 text-xs text-slate-300 cursor-pointer"><input id="bk-auto" type="checkbox" ${bk.auto_apply_export ? "checked" : ""} class="accent-indigo-500" /> Auto-apply brand watermark on Timeline Studio exports</label>
          <button onclick="saveBrandKit()" class="px-4 py-2 rounded-xl lumina-grad text-white text-xs font-bold cursor-pointer">Save Brand Kit</button>
        </div>

        <div class="glass rounded-2xl p-5 space-y-3">
          <h2 class="text-sm font-extrabold text-white uppercase tracking-wider">🎙️ Voice Cloning Registry (30s Sample)</h2>
          <div class="grid grid-cols-2 gap-2">
            <input id="vc-name" placeholder="Voice Name (e.g. Divya Natural)" class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
            <input id="vc-char" placeholder="Character Tag (e.g. Divya)" class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
            <select id="vc-lang" class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">${["English", "Telugu", "Hindi", "Tamil", "Spanish", "Japanese"].map((l) => `<option>${l}</option>`).join("")}</select>
            <select id="vc-gender" class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"><option value="female">Female</option><option value="male">Male</option><option value="neutral">Neutral</option></select>
          </div>
          <div class="flex items-center gap-2">
            <input id="vc-file" type="file" accept="audio/*" class="flex-1 text-xs text-slate-300" />
            <button onclick="uploadVoiceClone()" class="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold cursor-pointer shrink-0">Upload Voice</button>
          </div>
          <div class="space-y-2 max-h-48 overflow-y-auto">
            ${(bd.voices || []).length ? (bd.voices || []).map((v) => `
              <div class="p-2.5 rounded-xl bg-slate-900/70 border border-slate-800 flex items-center justify-between gap-2 text-xs">
                <div><div class="font-bold text-white">${escapeHtml(v.name)} <span class="text-[10px] text-indigo-400">(${escapeHtml(v.language)})</span></div><audio controls src="${v.sample_url}" class="h-7 mt-1"></audio></div>
                <button onclick="deleteVoiceClone('${v.id}')" class="px-2 py-1 rounded bg-rose-500/15 text-rose-400 text-[10px] font-bold">Delete</button>
              </div>`).join("") : `<div class="text-xs text-slate-400 py-3 text-center">No cloned voices yet — upload a 30s audio sample above.</div>`}
          </div>
        </div>
      </div>

      <div class="glass rounded-2xl p-5 space-y-3">
        <h2 class="text-sm font-extrabold text-white uppercase tracking-wider">🔊 Sound Effects (SFX) Library (${(bd.sfx || []).length} tracks)</h2>
        <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
          ${(bd.sfx || []).map((s) => `
            <div class="p-3 rounded-xl bg-slate-900/60 border border-slate-800">
              <div class="text-xs font-bold text-white">${escapeHtml(s.name)}</div>
              <div class="text-[10px] text-indigo-400 uppercase font-bold mt-0.5">${escapeHtml(s.category)} • ${s.duration_sec}s</div>
              <div class="text-[10px] text-slate-400 mt-1 truncate">${escapeHtml(s.tags)}</div>
            </div>`).join("")}
        </div>
      </div>
    </div>`;
}

async function loadScheduledPosts() {
  try {
    const r = await fetch("/api/publish/schedule");
    if (r.ok) {
      state.schedulerData = await r.json();
      if (state.view === "scheduler") render();
    }
  } catch {}
}

window.createScheduledPost = async () => {
  const prodSel = document.getElementById("sc-prod");
  const pid = prodSel?.value || "";
  const ptitle = prodSel?.options?.[prodSel.selectedIndex]?.text || pid;
  const body = {
    production_id: pid,
    production_title: ptitle,
    platform: document.getElementById("sc-platform")?.value || "youtube_shorts",
    post_title: document.getElementById("sc-title")?.value || ptitle,
    caption_hashtags: document.getElementById("sc-tags")?.value || "#shorts #lumina",
    scheduled_for: document.getElementById("sc-time")?.value || new Date(Date.now() + 3600000).toISOString().slice(0, 16),
  };
  if (!pid) { alert("Select a production."); return; }
  const r = await fetch("/api/publish/schedule", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (r.ok) {
    state.schedulerData = await r.json();
    showToast("Post scheduled!", "success");
    render();
  }
};

window.publishScheduledNow = async (postId) => {
  const r = await fetch(`/api/publish/schedule/${encodeURIComponent(postId)}/publish-now`, { method: "POST" });
  if (r.ok) { state.schedulerData = await r.json(); render(); }
};

window.deleteScheduledPost = async (postId) => {
  await fetch(`/api/publish/schedule/${encodeURIComponent(postId)}`, { method: "DELETE" });
  await loadScheduledPosts();
};

function renderSchedulerView() {
  const prods = state.dashboard?.productions || [];
  const posts = state.schedulerData?.posts || [];
  const defTime = new Date(Date.now() + 3600000).toISOString().slice(0, 16);
  return `
    <div class="w-full space-y-4">
      <div>
        <h1 class="text-2xl font-extrabold text-white flex items-center gap-2.5"><i data-lucide="calendar-clock" class="w-6 h-6 text-indigo-400"></i> Multi-Platform Social Scheduler</h1>
        <p class="text-sm text-slate-400 mt-1">Powered by standalone microservice <code class="text-indigo-400">lumina-publishing</code> (:8774) — schedule YouTube Long, YouTube Shorts, TikTok &amp; Instagram Reels.</p>
      </div>
      <div class="glass rounded-2xl p-5 space-y-3">
        <div class="grid grid-cols-1 md:grid-cols-12 gap-2.5">
          <select id="sc-prod" class="md:col-span-4 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">
            ${prods.map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.title)}</option>`).join("")}
          </select>
          <select id="sc-platform" class="md:col-span-2 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">
            <option value="youtube_shorts">YouTube Shorts</option>
            <option value="youtube_long">YouTube Long</option>
            <option value="tiktok">TikTok</option>
            <option value="instagram_reels">Instagram Reels</option>
          </select>
          <input id="sc-time" type="datetime-local" value="${defTime}" class="md:col-span-3 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
          <input id="sc-tags" value="#shorts #reels #viral" placeholder="Hashtags" class="md:col-span-3 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
        </div>
        <div class="flex items-center gap-2">
          <input id="sc-title" placeholder="Optional custom platform title..." class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
          <button onclick="createScheduledPost()" class="px-4 py-2 rounded-xl lumina-grad text-white text-xs font-bold cursor-pointer">Schedule Post</button>
        </div>
      </div>
      <div class="glass rounded-2xl p-5 space-y-2.5">
        <div class="text-sm font-bold text-white">Scheduled Queue (${posts.length})</div>
        ${posts.length ? posts.map((pt) => `
          <div class="p-3 rounded-xl bg-slate-900/60 border border-slate-800 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div>
              <div class="font-bold text-white">${escapeHtml(pt.post_title || pt.production_title)} <span class="px-2 py-0.5 rounded bg-indigo-500/20 text-indigo-400 text-[10px] uppercase ml-1">${escapeHtml(pt.platform.replace("_", " "))}</span></div>
              <div class="text-[11px] text-slate-400 mt-0.5">Scheduled: <strong>${escapeHtml(pt.scheduled_for)}</strong> • ${escapeHtml(pt.caption_hashtags)}</div>
            </div>
            <div class="flex items-center gap-2">
              <span class="px-2 py-0.5 rounded text-[10px] font-bold uppercase ${pt.status === "published" ? "bg-emerald-500/20 text-emerald-400" : "bg-amber-500/20 text-amber-400"}">${escapeHtml(pt.status)}</span>
              ${pt.status !== "published" ? `<button onclick="publishScheduledNow('${pt.id}')" class="px-2.5 py-1 rounded-lg bg-emerald-600 text-white text-[10px] font-bold">Publish Now</button>` : ""}
              <button onclick="deleteScheduledPost('${pt.id}')" class="px-2 py-1 rounded-lg bg-rose-500/15 text-rose-400 text-[10px] font-bold">Remove</button>
            </div>
          </div>`).join("") : `<div class="text-xs text-slate-400 py-6 text-center">No posts scheduled yet.</div>`}
      </div>
    </div>`;
}

async function loadCollabOverview() {
  try {
    const r = await fetch("/api/collab/overview");
    if (r.ok) {
      state.collabData = await r.json();
      if (state.view === "enterprise") render();
    }
  } catch {}
}

window.createReviewLink = async () => {
  const sel = document.getElementById("eh-rev-prod");
  const pid = sel?.value || "";
  const ptitle = sel?.options?.[sel.selectedIndex]?.text || pid;
  if (!pid) return;
  const r = await fetch("/api/collab/reviews", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ production_id: pid, production_title: ptitle }) });
  if (r.ok) { await loadCollabOverview(); showToast("Shareable client review link created!", "success"); }
};

window.approveReviewLink = async (tok, status) => {
  await fetch(`/api/collab/reviews/${encodeURIComponent(tok)}/approve`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ approved_by: state.dashboard?.user?.email || "Director", status }) });
  await loadCollabOverview();
};

window.createOrgApiKey = async () => {
  const name = document.getElementById("eh-key-name")?.value?.trim();
  if (!name) return;
  const r = await fetch("/api/collab/api-keys", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
  if (r.ok) {
    const d = await r.json();
    state.lastCreatedApiKey = d.plain_key;
    await loadCollabOverview();
  }
};

window.deleteOrgApiKey = async (id) => { await fetch(`/api/collab/api-keys/${encodeURIComponent(id)}`, { method: "DELETE" }); await loadCollabOverview(); };

window.createOrgWebhook = async () => {
  const url = document.getElementById("eh-wh-url")?.value?.trim();
  if (!url) return;
  await fetch("/api/collab/webhooks", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }) });
  await loadCollabOverview();
};

window.deleteOrgWebhook = async (id) => { await fetch(`/api/collab/webhooks/${encodeURIComponent(id)}`, { method: "DELETE" }); await loadCollabOverview(); };

function renderEnterpriseHubView() {
  const cd = state.collabData || { reviews: [], api_keys: [], webhooks: [], audit_logs: [] };
  const prods = state.dashboard?.productions || [];
  return `
    <div class="w-full space-y-4">
      <div>
        <h1 class="text-2xl font-extrabold text-white flex items-center gap-2.5"><i data-lucide="shield-check" class="w-6 h-6 text-indigo-400"></i> Enterprise Hub — Reviews, API Keys, Webhooks &amp; Audit Logs</h1>
        <p class="text-sm text-slate-400 mt-1">Powered by standalone microservice <code class="text-indigo-400">lumina-collab</code> (:8775).</p>
      </div>
      <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div class="glass rounded-2xl p-5 space-y-3">
          <h2 class="text-sm font-extrabold text-white uppercase">🔗 Shareable Client Review Links &amp; Approvals</h2>
          <div class="flex items-center gap-2">
            <select id="eh-rev-prod" class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">
              ${prods.map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.title)}</option>`).join("")}
            </select>
            <button onclick="createReviewLink()" class="px-3.5 py-2 rounded-xl lumina-grad text-white text-xs font-bold shrink-0">Create Link</button>
          </div>
          <div class="space-y-2 max-h-56 overflow-y-auto">
            ${(cd.reviews || []).map((rv) => `
              <div class="p-2.5 rounded-xl bg-slate-900/70 border border-slate-800 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div>
                  <div class="font-bold text-white">${escapeHtml(rv.production_title || rv.production_id)}</div>
                  <div class="text-[10px] text-indigo-400 font-mono">/review/${escapeHtml(rv.token)} • ${rv.comment_count || 0} comments</div>
                </div>
                <div class="flex items-center gap-1.5">
                  <span class="px-2 py-0.5 rounded text-[10px] font-bold uppercase ${rv.status === "approved" ? "bg-emerald-500/20 text-emerald-400" : "bg-amber-500/20 text-amber-400"}">${escapeHtml(rv.status)}</span>
                  ${rv.status !== "approved" ? `<button onclick="approveReviewLink('${rv.token}','approved')" class="px-2 py-0.5 rounded bg-emerald-600 text-white text-[10px] font-bold">Approve</button>` : ""}
                </div>
              </div>`).join("") || `<div class="text-xs text-slate-400 py-4 text-center">No client review links yet.</div>`}
          </div>
        </div>

        <div class="glass rounded-2xl p-5 space-y-3">
          <h2 class="text-sm font-extrabold text-white uppercase">🔑 Public API Keys &amp; 🪝 Webhooks</h2>
          ${state.lastCreatedApiKey ? `<div class="p-2.5 rounded-xl bg-emerald-500/15 border border-emerald-500/40 text-xs text-emerald-300 font-mono break-all">New Key (copy now): ${escapeHtml(state.lastCreatedApiKey)}</div>` : ""}
          <div class="flex items-center gap-2">
            <input id="eh-key-name" placeholder="API Key name (e.g. Zapier / n8n)" class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
            <button onclick="createOrgApiKey()" class="px-3 py-2 rounded-xl bg-indigo-600 text-white text-xs font-bold">Generate Key</button>
          </div>
          ${(cd.api_keys || []).map((k) => `<div class="p-2 rounded-lg bg-slate-900/60 border border-slate-800 flex items-center justify-between text-xs"><div><strong class="text-white">${escapeHtml(k.name)}</strong> <span class="font-mono text-indigo-400 ml-1">${escapeHtml(k.key_prefix)}</span></div><button onclick="deleteOrgApiKey('${k.id}')" class="text-rose-400 text-[10px] font-bold">Revoke</button></div>`).join("")}
          <div class="flex items-center gap-2 pt-2 border-t border-slate-800">
            <input id="eh-wh-url" placeholder="https://hooks.zapier.com/..." class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
            <button onclick="createOrgWebhook()" class="px-3 py-2 rounded-xl bg-slate-800 hover:bg-indigo-600 text-white text-xs font-bold">Add Webhook</button>
          </div>
          ${(cd.webhooks || []).map((w) => `<div class="p-2 rounded-lg bg-slate-900/60 border border-slate-800 flex items-center justify-between text-xs"><span class="truncate text-slate-300 font-mono">${escapeHtml(w.url)}</span><button onclick="deleteOrgWebhook('${w.id}')" class="text-rose-400 text-[10px] font-bold ml-2">Remove</button></div>`).join("")}
        </div>
      </div>

      <div class="glass rounded-2xl p-5 space-y-2.5">
        <h2 class="text-sm font-extrabold text-white uppercase">📜 Immutable Enterprise Audit Logs</h2>
        <div class="overflow-x-auto rounded-xl border border-slate-800">
          <table class="w-full text-left text-xs">
            <thead class="bg-slate-950/70 text-[10px] uppercase text-slate-400 border-b border-slate-800"><tr><th class="px-3 py-2">Actor</th><th class="px-3 py-2">Action</th><th class="px-3 py-2">Resource</th><th class="px-3 py-2">Detail</th></tr></thead>
            <tbody class="divide-y divide-slate-800/70">
              ${(cd.audit_logs || []).map((l) => `<tr><td class="px-3 py-2 text-slate-300">${escapeHtml(l.actor_email || "system")}</td><td class="px-3 py-2 font-bold text-indigo-400">${escapeHtml(l.action)}</td><td class="px-3 py-2 text-white font-mono text-[11px]">${escapeHtml(l.resource)}</td><td class="px-3 py-2 text-slate-400">${escapeHtml(l.detail)}</td></tr>`).join("") || `<tr><td colspan="4" class="px-3 py-4 text-center text-slate-500">No audit events recorded yet.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    </div>`;
}

// ============================================================================
// AI CREDIT ESTIMATOR & PACK PLANNER (15s-2m x Genres x 720p/1080p/4K)
// ============================================================================
state.estGenre = "skit";
state.estDuration = 30;
state.estRes = "1080p";
state.estImgModel = "gemini";
state.estPackRes = "1080p";

function _estimateVideoCredits({ genre = "skit", duration = 30, res = "1080p", imgModel = "gemini" } = {}) {
  const cm = {};
  (state.costMatrix || []).forEach((m) => { cm[m.model_key] = Number(m.billed_usd ?? m.cogs_usd ?? 0); });
  const imgUnit = imgModel === "fal" ? (cm.fal_zimage || 0.008) : (cm.gemini_flash_image || 0.039);
  const gpuSecRate = cm.ltx25_1080p_lipsync || 0.00016; // ~$0.576/hr RTX 5090
  const sunoUnit = cm.suno_music || 0.05;
  const llmUnit = cm.gemini_llm_run || 0.015;

  const avgSceneSec = genre === "documentary" ? 6.0 : (genre === "concert" ? 6.0 : 5.0);
  const scenes = Math.max(2, Math.round(duration / avgSceneSec));
  const castImgs = genre === "documentary" ? 1 : 2;
  const envImgs = genre === "documentary" ? 0 : 1;
  const totalImgs = scenes + castImgs + envImgs + 1; // +1 thumbnail

  // Real measured RTX 5090 render seconds per scene by resolution & pipeline
  const isLipSync = ["skit", "concert", "webseries", "music"].includes(genre);
  const secPerScene1080 = isLipSync ? 250 : 145;
  const resFactor = res === "720p" ? 0.42 : 1.0; // 4K uses local FFmpeg upscale ($0 extra GPU!)
  const totalGpuSec = scenes * secPerScene1080 * resFactor;

  const imagesUsd = totalImgs * imgUnit;
  const motionUsd = totalGpuSec * gpuSecRate;
  const musicUsd = ["concert", "music", "skit", "documentary", "webseries"].includes(genre) ? sunoUnit : 0.0;
  const ttsUsd = 0.0; // Edge-TTS free
  const totalUsd = imagesUsd + motionUsd + musicUsd + ttsUsd + llmUnit;
  const credits = Math.max(1, Math.round(totalUsd * 100));

  return {
    scenes,
    totalImgs,
    gpuMins: +(totalGpuSec / 60).toFixed(1),
    imagesUsd: +imagesUsd.toFixed(3),
    motionUsd: +motionUsd.toFixed(3),
    musicUsd: +musicUsd.toFixed(3),
    llmUsd: +llmUnit.toFixed(3),
    totalUsd: +totalUsd.toFixed(2),
    credits,
  };
}

function renderCreditEstimatorView() {
  const cur = _estimateVideoCredits({
    genre: state.estGenre,
    duration: state.estDuration,
    res: state.estRes,
    imgModel: state.estImgModel,
  });

  const genres = [
    ["skit", "🎬 Viral Reel / Skit (9:16 Lip-Sync)", "Static smartphone framing, 2 cast, dialogue lip-sync + subtle BGM"],
    ["concert", "🎸 Live Arena Concert (16:9 A2Vid)", "Suno full song + vocal timestamp scan + stage lip-sync choreography"],
    ["documentary", "🌍 World Documentary (16:9 Cinema)", "Cinematic I2V scenes + GPS animated maps + narration + BGM"],
    ["webseries", "🎭 Web Series Episode (16:9)", "Recurring cast sheets, multi-scene dialogue lip-sync + dramatic score"],
    ["music", "💃 Music & Dance Video (16:9)", "High-energy dance & vocal performance synced to Suno track"],
  ];

  const durations = [15, 30, 45, 60, 90, 120];
  const sampleExamples = [
    { title: "Kitchen Comedy Reel", genre: "skit", badge: "9:16 Reel", emoji: "🎬", desc: "2 recurring characters, lip-sync dialogue, static camera" },
    { title: "Indoor Telugu-English Concert", genre: "concert", badge: "16:9 Concert", emoji: "🎸", desc: "Duet vocals, stage lighting, Suno track + Gemini vocal sync" },
    { title: "BBC-Style Country Documentary", genre: "documentary", badge: "16:9 Doc", emoji: "🌍", desc: "Cinematic landscapes, GPS map transitions, narration" },
    { title: "Drama Web Series Episode", genre: "webseries", badge: "16:9 Series", emoji: "🎭", desc: "Consistent cast turnarounds, multi-angle dialogue cuts" },
  ];

  const packRes = state.estPackRes || "1080p";
  const cImgGemini = 4; // 4 cr ($0.039)
  const cImgFal = 1;    // 1 cr ($0.008)
  const cSuno = 5;      // 5 cr ($0.050)
  const cClipMotion = Math.max(1, Math.round((packRes === "720p" ? 60 : 145) * 0.00016 * 100));
  const cClipLip = Math.max(1, Math.round((packRes === "720p" ? 105 : 250) * 0.00016 * 100));
  const cReel15 = _estimateVideoCredits({ genre: "skit", duration: 15, res: packRes, imgModel: state.estImgModel }).credits;
  const cReel30 = _estimateVideoCredits({ genre: "skit", duration: 30, res: packRes, imgModel: state.estImgModel }).credits;
  const cConcert30 = _estimateVideoCredits({ genre: "concert", duration: 30, res: packRes, imgModel: state.estImgModel }).credits;
  const cDoc60 = _estimateVideoCredits({ genre: "documentary", duration: 60, res: packRes, imgModel: state.estImgModel }).credits;
  const cDoc120 = _estimateVideoCredits({ genre: "documentary", duration: 120, res: packRes, imgModel: state.estImgModel }).credits;
  const creditTiers = [250, 500, 1000, 2500, 5000, 10000];

  return `
    <div class="w-full space-y-5">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 class="text-2xl font-extrabold text-white flex items-center gap-2.5"><i data-lucide="calculator" class="w-6 h-6 text-indigo-400"></i> AI Credit Estimator &amp; Pack Planner</h1>
          <p class="text-sm text-slate-400 mt-1">Transparent credit estimates across genres, durations (15s – 2 min), and resolutions (720p / 1080p / 4K) calculated live from your <code class="text-indigo-400">model_cost_matrix</code> (100 AI Credits = $1.00).</p>
        </div>
        <button onclick="navigate('billing',{billingTab:'overview'})" class="px-4 py-2 rounded-xl lumina-grad text-white text-xs font-bold shadow cursor-pointer">💳 Add Credits (Stripe / PayPal)</button>
      </div>

      <!-- 1. Interactive Production Cost Estimator -->
      <div class="glass rounded-2xl p-5 grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div class="lg:col-span-7 space-y-4">
          <div>
            <label class="text-[11px] font-bold uppercase text-slate-400 block mb-1.5">1. Choose Genre</label>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
              ${genres.map(([k, lbl, sub]) => `
                <button onclick="state.estGenre='${k}'; render();" class="p-2.5 rounded-xl border text-left transition ${state.estGenre === k ? "border-indigo-500 bg-indigo-500/15 ring-1 ring-indigo-500/40" : "border-slate-800 bg-slate-900/50 hover:border-slate-700"}">
                  <div class="text-xs font-bold text-white">${lbl}</div>
                  <div class="text-[10px] text-slate-400 mt-0.5">${sub}</div>
                </button>`).join("")}
            </div>
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label class="text-[11px] font-bold uppercase text-slate-400 block mb-1.5">2. Duration</label>
              <div class="flex flex-wrap gap-1.5">
                ${durations.map((d) => `<button onclick="state.estDuration=${d}; render();" class="px-2.5 py-1.5 rounded-lg text-xs font-bold ${state.estDuration === d ? "bg-indigo-600 text-white" : "bg-slate-900 border border-slate-700 text-slate-300"}">${d >= 60 ? `${d / 60}m` : `${d}s`}</button>`).join("")}
              </div>
            </div>
            <div>
              <label class="text-[11px] font-bold uppercase text-slate-400 block mb-1.5">3. Resolution</label>
              <div class="flex flex-wrap gap-1.5">
                ${[["720p", "720p Fast"], ["1080p", "1080p Pro"], ["4K", "4K Upscale"]].map(([r, lbl]) => `<button onclick="state.estRes='${r}'; render();" class="px-2.5 py-1.5 rounded-lg text-xs font-bold ${state.estRes === r ? "bg-emerald-600 text-white" : "bg-slate-900 border border-slate-700 text-slate-300"}">${lbl}</button>`).join("")}
              </div>
            </div>
            <div>
              <label class="text-[11px] font-bold uppercase text-slate-400 block mb-1.5">4. Image Model</label>
              <div class="flex flex-wrap gap-1.5">
                <button onclick="state.estImgModel='gemini'; render();" class="px-2.5 py-1.5 rounded-lg text-xs font-bold ${state.estImgModel === "gemini" ? "bg-indigo-600 text-white" : "bg-slate-900 border border-slate-700 text-slate-300"}">Gemini Flash</button>
                <button onclick="state.estImgModel='fal'; render();" class="px-2.5 py-1.5 rounded-lg text-xs font-bold ${state.estImgModel === "fal" ? "bg-indigo-600 text-white" : "bg-slate-900 border border-slate-700 text-slate-300"}">fal.ai Budget</button>
              </div>
            </div>
          </div>
        </div>

        <!-- Live Estimate Output Card -->
        <div class="lg:col-span-5 p-5 rounded-2xl bg-slate-900/80 border border-indigo-500/40 flex flex-col justify-between gap-4">
          <div>
            <div class="text-[11px] font-bold uppercase text-indigo-400">Estimated End-to-End Cost</div>
            <div class="flex items-baseline gap-3 mt-1">
              <span class="text-4xl font-extrabold text-white">${cur.credits.toLocaleString()}</span>
              <span class="text-sm font-bold text-indigo-400">AI Credits</span>
              <span class="text-sm font-bold text-emerald-400">(~$${cur.totalUsd.toFixed(2)})</span>
            </div>
            <div class="text-xs text-slate-400 mt-1">${cur.scenes} scenes • ${cur.totalImgs} images • ~${cur.gpuMins} GPU mins • ${state.estRes}${state.estRes === "4K" ? " (4K upscale is $0 extra GPU)" : ""}</div>
            <div class="mt-4 space-y-2 text-xs border-t border-slate-800 pt-3">
              <div class="flex justify-between"><span class="text-slate-300">🖼️ Visual Assets (${cur.totalImgs} imgs)</span><strong class="text-white">${Math.round(cur.imagesUsd * 100)} cr ($${cur.imagesUsd.toFixed(2)})</strong></div>
              <div class="flex justify-between"><span class="text-slate-300">🎬 Motion / Lip-Sync (${cur.scenes} shots)</span><strong class="text-white">${Math.round(cur.motionUsd * 100)} cr ($${cur.motionUsd.toFixed(2)})</strong></div>
              <div class="flex justify-between"><span class="text-slate-300">🎵 Suno AI Music Track</span><strong class="text-white">${Math.round(cur.musicUsd * 100)} cr ($${cur.musicUsd.toFixed(2)})</strong></div>
              <div class="flex justify-between"><span class="text-slate-300">🧠 Script, Packaging &amp; TTS</span><strong class="text-white">${Math.round(cur.llmUsd * 100)} cr ($${cur.llmUsd.toFixed(2)})</strong></div>
            </div>
          </div>
          <button onclick="navigate('create',{createTab:'${state.estGenre}'})" class="w-full py-2.5 rounded-xl lumina-grad text-white text-xs font-bold shadow cursor-pointer">🚀 Create This Production Now &rarr;</button>
        </div>
      </div>

      <!-- 2. Example Videos & Credits Across Durations (15s to 2 min) & Resolutions -->
      <div class="glass rounded-2xl p-5 space-y-3">
        <div>
          <h2 class="text-base font-extrabold text-white">🎞️ Example Productions: Credits by Genre, Duration (15s – 2 min) &amp; Resolution</h2>
          <p class="text-xs text-slate-400">Quick reference for full end-to-end productions (includes script, cast sheets, keyframes, video render, music, TTS &amp; assembly).</p>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          ${sampleExamples.map((ex) => `
            <div class="p-4 rounded-xl bg-slate-900/60 border border-slate-800 space-y-2.5">
              <div class="flex items-center justify-between gap-2">
                <div class="font-extrabold text-sm text-white">${ex.emoji} ${ex.title}</div>
                <span class="px-2 py-0.5 rounded-full bg-indigo-500/20 text-indigo-400 text-[10px] font-bold">${ex.badge}</span>
              </div>
              <div class="text-[11px] text-slate-400">${ex.desc}</div>
              <div class="overflow-x-auto rounded-lg border border-slate-800">
                <table class="w-full text-left text-[11px]">
                  <thead class="bg-slate-950/70 text-[9px] uppercase text-slate-400">
                    <tr><th class="px-2.5 py-1.5">Duration</th><th class="px-2.5 py-1.5 text-right">720p Fast</th><th class="px-2.5 py-1.5 text-right">1080p Studio</th><th class="px-2.5 py-1.5 text-right">4K Upscale</th></tr>
                  </thead>
                  <tbody class="divide-y divide-slate-800/70">
                    ${[15, 30, 60, 120].map((dur) => {
                      const e720 = _estimateVideoCredits({ genre: ex.genre, duration: dur, res: "720p", imgModel: state.estImgModel });
                      const e1080 = _estimateVideoCredits({ genre: ex.genre, duration: dur, res: "1080p", imgModel: state.estImgModel });
                      return `
                        <tr>
                          <td class="px-2.5 py-1.5 font-bold text-slate-200">${dur >= 60 ? `${dur / 60} min` : `${dur} sec`}</td>
                          <td class="px-2.5 py-1.5 text-right text-emerald-400 font-semibold">${e720.credits} cr <span class="text-[9px] text-slate-500">($${e720.totalUsd.toFixed(2)})</span></td>
                          <td class="px-2.5 py-1.5 text-right text-indigo-400 font-bold">${e1080.credits} cr <span class="text-[9px] text-slate-500">($${e1080.totalUsd.toFixed(2)})</span></td>
                          <td class="px-2.5 py-1.5 text-right text-violet-400 font-bold">${e1080.credits} cr <span class="text-[9px] text-slate-500">(+$0)</span></td>
                        </tr>`;
                    }).join("")}
                  </tbody>
                </table>
              </div>
            </div>`).join("")}
        </div>
      </div>

      <!-- 3. Sample AI Credit Packs: What Can I Build With 250 / 500 / 1,000 / 2,500 / 5,000 / 10,000 Credits? -->
      <div class="glass rounded-2xl p-5 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 class="text-base font-extrabold text-white">🪙 What Can I Build With Sample AI Credit Packs?</h2>
            <p class="text-xs text-slate-400">See how many standalone images, motion/lip-sync clips, songs, or full end-to-end videos each credit pack delivers at <strong>${packRes}</strong>.</p>
          </div>
          <div class="flex items-center gap-1.5 bg-slate-900 p-1 rounded-xl border border-slate-800">
            ${["720p", "1080p", "4K"].map((r) => `<button onclick="state.estPackRes='${r}'; render();" class="px-3 py-1 rounded-lg text-xs font-bold ${packRes === r ? "bg-indigo-600 text-white" : "text-slate-300"}">${r}</button>`).join("")}
          </div>
        </div>
        <div class="overflow-x-auto rounded-xl border border-slate-800">
          <table class="w-full text-left text-xs">
            <thead class="bg-slate-950/80 text-[10px] uppercase text-slate-400 border-b border-slate-800">
              <tr>
                <th class="px-3 py-2.5">AI Credit Pack</th>
                <th class="px-2.5 py-2.5 text-right">Images (Gemini / fal)</th>
                <th class="px-2.5 py-2.5 text-right">5s Motion / Lip-Sync</th>
                <th class="px-2.5 py-2.5 text-right">Suno Songs</th>
                <th class="px-2.5 py-2.5 text-right">15s Reels (E2E)</th>
                <th class="px-2.5 py-2.5 text-right">30s Concerts (E2E)</th>
                <th class="px-2.5 py-2.5 text-right">60s Docs (E2E)</th>
                <th class="px-2.5 py-2.5 text-right">2m Docs (E2E)</th>
                <th class="px-3 py-2.5 text-right">Top Up</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-800/70">
              ${creditTiers.map((cr) => {
                const usd = cr / 100;
                return `
                  <tr class="hover:bg-slate-800/30">
                    <td class="px-3 py-2.5 font-extrabold text-white">${cr.toLocaleString()} cr <span class="text-emerald-400 font-bold ml-1">($${usd.toFixed(0)})</span></td>
                    <td class="px-2.5 py-2.5 text-right text-slate-200">${Math.floor(cr / cImgGemini)} / <span class="text-emerald-400">${Math.floor(cr / cImgFal)}</span></td>
                    <td class="px-2.5 py-2.5 text-right text-slate-200">${Math.floor(cr / cClipMotion)} / <span class="text-pink-400">${Math.floor(cr / cClipLip)}</span></td>
                    <td class="px-2.5 py-2.5 text-right text-amber-400 font-semibold">${Math.floor(cr / cSuno)}</td>
                    <td class="px-2.5 py-2.5 text-right font-bold text-indigo-400">~${Math.floor(cr / cReel15)}</td>
                    <td class="px-2.5 py-2.5 text-right font-bold text-indigo-400">~${Math.floor(cr / cConcert30)}</td>
                    <td class="px-2.5 py-2.5 text-right font-bold text-emerald-400">~${Math.floor(cr / cDoc60)}</td>
                    <td class="px-2.5 py-2.5 text-right font-bold text-emerald-400">~${Math.floor(cr / cDoc120)}</td>
                    <td class="px-3 py-2.5 text-right"><button onclick="navigate('billing',{billingTab:'overview'})" class="px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-[10px] font-bold">Buy $${usd.toFixed(0)}</button></td>
                  </tr>`;
              }).join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>`;
}

// ============================================================================
// SUBSCRIPTION PLANS, BRAND KIT & VOICES, SOCIAL SCHEDULER & ENTERPRISE HUB

// ============================================================================
// AUDIO / VIDEO -> AUTO-SCRIPT -> NEW VIDEO OR LIP-SYNC DUBBING (lumina-ingest-dub)
// ============================================================================
async function loadIngestDubJobs() {
  try {
    const r = await fetch("/api/ingest-dub/jobs");
    if (r.ok) {
      const d = await r.json();
      state.ingestDubJobs = d.jobs || [];
      if (!state.activeIngestJobId && state.ingestDubJobs.length) {
        state.activeIngestJobId = state.ingestDubJobs[0].id;
      }
      if (state.view === "ingest_dub") render();
    }
  } catch {}
}

window.uploadAndTranscribeMedia = async () => {
  const inp = document.getElementById("ingest-media-file");
  const file = inp?.files?.[0];
  if (!file) return alert("Please choose an Audio (.mp3/.wav/.m4a) or Video (.mp4/.mov/.webm) file first.");
  state.ingestBusy = "Uploading & transcribing with Gemini 2.5 Flash...";
  render();
  try {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("source_language", document.getElementById("ingest-src-lang")?.value || "Auto");
    fd.append("target_style", document.getElementById("ingest-target-style")?.value || "documentary");
    const r = await fetch("/api/ingest-dub/upload", { method: "POST", body: fd });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Upload failed");
    state.activeIngestJobId = d.id;
    await loadIngestDubJobs();
  } catch (e) {
    alert("Error: " + e.message);
  } finally {
    state.ingestBusy = "";
    render();
  }
};

window.saveIngestScript = async (jobId) => {
  const tr = document.getElementById("ingest-edit-transcript")?.value || "";
  const r = await fetch(`/api/ingest-dub/jobs/${encodeURIComponent(jobId)}/script`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ transcript: tr }),
  });
  if (r.ok) {
    await loadIngestDubJobs();
    alert("Script saved!");
  }
};

window.sendIngestScriptToNewProduction = (jobId) => {
  const job = (state.ingestDubJobs || []).find((j) => j.id === jobId);
  if (!job) return;
  const targetStudio = document.getElementById("ingest-send-studio")?.value || "documentary";
  const tr = document.getElementById("ingest-edit-transcript")?.value || job.transcript || "";
  state.createTab = targetStudio;
  state.createTheme = tr;
  navigate("create", { createTab: targetStudio });
};

window.runIngestDub = async (jobId) => {
  const lang = document.getElementById("dub-target-lang")?.value || "Spanish";
  const gender = document.getElementById("dub-voice-gender")?.value || "female";
  const lipSync = Boolean(document.getElementById("dub-lipsync-toggle")?.checked);
  const preserveBgm = Boolean(document.getElementById("dub-bgm-toggle")?.checked);
  const customScript = document.getElementById("ingest-edit-transcript")?.value || "";
  state.ingestBusy = `Dubbing into ${lang}${lipSync ? " (with Lip-Sync)" : " ($0 GPU Fast Dub)"}...`;
  render();
  try {
    const r = await fetch(`/api/ingest-dub/jobs/${encodeURIComponent(jobId)}/dub`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target_language: lang, voice_gender: gender, lip_sync: lipSync, preserve_bgm: preserveBgm, custom_script: customScript }),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Dubbing failed");
    await loadIngestDubJobs();
  } catch (e) {
    alert("Dub error: " + e.message);
  } finally {
    state.ingestBusy = "";
    render();
  }
};

function renderIngestDubView() {
  const jobs = state.ingestDubJobs || [];
  const active = jobs.find((j) => j.id === state.activeIngestJobId) || jobs[0] || null;
  const langs = ["Spanish", "Telugu", "Hindi", "Tamil", "Kannada", "Malayalam", "English", "French", "German", "Japanese", "Korean", "Portuguese", "Arabic"];
  return `
    <div class="p-6 max-w-7xl mx-auto space-y-6">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 class="text-2xl font-extrabold text-white flex items-center gap-2.5"><i data-lucide="file-audio-2" class="w-6 h-6 text-fuchsia-400"></i> Audio / Video → Auto-Script &amp; Lip-Sync Dubbing</h1>
          <p class="text-xs text-slate-400 mt-1">Upload any Audio or Video → Auto-generate editable script &amp; scenes → Produce a full new AI video OR dub into any language with optional Lip-Sync</p>
        </div>
        <span class="px-3 py-1 rounded-full bg-fuchsia-500/15 border border-fuchsia-500/30 text-fuchsia-300 text-xs font-bold">Microservice :8784 • lumina-ingest-dub</span>
      </div>

      <div class="p-5 rounded-2xl bg-slate-900/60 border border-fuchsia-500/30 space-y-4">
        <div class="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
          <div class="md:col-span-2">
            <label class="text-[11px] font-bold uppercase text-slate-400 block mb-1">1. Upload Audio (.mp3/.wav/.m4a) or Video (.mp4/.mov/.webm)</label>
            <input id="ingest-media-file" type="file" accept="audio/*,video/*" class="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-200" />
          </div>
          <div>
            <label class="text-[11px] font-bold uppercase text-slate-400 block mb-1">Source Language</label>
            <select id="ingest-src-lang" class="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">
              <option value="Auto">Auto-Detect</option>
              ${langs.map((l) => `<option value="${l}">${l}</option>`).join("")}
            </select>
          </div>
          <div>
            <label class="text-[11px] font-bold uppercase text-slate-400 block mb-1">Target Script Style</label>
            <select id="ingest-target-style" class="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">
              <option value="documentary">Documentary</option>
              <option value="podcast">Podcast</option>
              <option value="virtual_teacher">Virtual Teacher</option>
              <option value="explainer">SaaS / Explainer</option>
              <option value="skit">Reel / Short</option>
              <option value="training_hr">Training &amp; HR</option>
              <option value="event_film">Weddings &amp; Events</option>
            </select>
          </div>
        </div>
        <div class="flex items-center gap-3">
          <button onclick="uploadAndTranscribeMedia()" ${state.ingestBusy ? "disabled" : ""} class="px-5 py-2.5 rounded-xl bg-gradient-to-r from-fuchsia-600 to-indigo-600 text-white text-xs font-extrabold hover:opacity-90 transition">
            ${state.ingestBusy ? `⏳ ${esc(state.ingestBusy)}` : "✨ Upload & Auto-Generate Script"}
          </button>
          <span class="text-[11px] text-slate-400">Uses Gemini 2.5 Flash multimodal transcription + scene visual prompt generation</span>
        </div>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div class="p-4 rounded-2xl bg-slate-900/50 border border-slate-800 space-y-2.5">
          <div class="text-xs font-bold uppercase tracking-wider text-slate-400">Recent Uploads (${jobs.length})</div>
          ${jobs.length === 0 ? `<div class="text-xs text-slate-500 py-6 text-center">No uploads yet. Upload an audio or video file above!</div>` : jobs.map((j) => `
            <button onclick="state.activeIngestJobId='${j.id}'; render();" class="w-full text-left p-3 rounded-xl border transition ${active?.id === j.id ? "bg-fuchsia-500/15 border-fuchsia-500/50" : "bg-slate-950/60 border-slate-800 hover:border-slate-700"}">
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-bold text-white truncate">${j.source_kind === "video" ? "🎬" : "🎙️"} ${esc(j.source_filename)}</span>
                <span class="text-[10px] px-2 py-0.5 rounded-full font-bold ${j.status === "dubbed" ? "bg-emerald-500/20 text-emerald-300" : "bg-indigo-500/20 text-indigo-300"}">${esc(j.status)}</span>
              </div>
              <div class="text-[10px] text-slate-400 mt-1">${esc(j.detected_language)} • ${j.duration_sec || 0}s ${j.dub_language ? `→ Dubbed: ${esc(j.dub_language)}` : ""}</div>
            </button>`).join("")}
        </div>

        <div class="lg:col-span-2 space-y-4">
          ${!active ? `<div class="p-10 rounded-2xl bg-slate-900/40 border border-slate-800 text-center text-xs text-slate-400">Select or upload a file to edit its auto-generated script, produce a new AI video, or dub into another language.</div>` : `
            <div class="p-5 rounded-2xl bg-slate-900/60 border border-slate-800 space-y-4">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div class="text-sm font-extrabold text-white">${esc(active.source_filename)}</div>
                  <div class="text-[11px] text-slate-400">Detected: ${esc(active.detected_language)} • Duration: ${active.duration_sec}s • ${(active.scene_script || []).length} Auto-Scenes</div>
                </div>
                <div class="flex items-center gap-2">
                  <select id="ingest-send-studio" class="px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-white">
                    <option value="documentary">Documentary</option>
                    <option value="virtual_teacher">Virtual Teacher</option>
                    <option value="podcast">Podcast</option>
                    <option value="explainer">SaaS Explainer</option>
                    <option value="training_hr">Training &amp; HR</option>
                    <option value="tutoring">Tutoring</option>
                    <option value="skit">Reel / Short</option>
                    <option value="event_film">Weddings &amp; Events</option>
                  </select>
                  <button onclick="sendIngestScriptToNewProduction('${active.id}')" class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold">🎬 Produce New Video →</button>
                </div>
              </div>

              <div>
                <div class="flex items-center justify-between mb-1">
                  <label class="text-[11px] font-bold uppercase text-slate-400">Auto-Generated Editable Script / Transcript</label>
                  <button onclick="saveIngestScript('${active.id}')" class="text-[11px] font-bold text-indigo-400 hover:text-indigo-300">💾 Save Edits</button>
                </div>
                <textarea id="ingest-edit-transcript" rows="5" class="w-full p-3 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-100">${esc(active.transcript || "")}</textarea>
              </div>

              ${(active.scene_script || []).length ? `
                <div class="space-y-1.5">
                  <div class="text-[11px] font-bold uppercase text-slate-400">Auto-Generated Scene Breakdown (${active.scene_script.length} scenes)</div>
                  <div class="grid grid-cols-1 md:grid-cols-2 gap-2 max-h-48 overflow-y-auto pr-1">
                    ${active.scene_script.map((sc) => `
                      <div class="p-2.5 rounded-xl bg-slate-950/70 border border-slate-800 text-[11px] space-y-1">
                        <div class="font-bold text-fuchsia-300">Scene ${sc.scene} (${sc.start_sec}s–${sc.end_sec}s) • ${esc(sc.speaker || "Speaker")}</div>
                        <div class="text-slate-200">${esc(sc.text || "")}</div>
                        <div class="text-slate-400 italic">🎥 ${esc(sc.visual_prompt || "")}</div>
                      </div>`).join("")}
                  </div>
                </div>` : ""}

              <div class="p-4 rounded-xl bg-slate-950/70 border border-emerald-500/30 space-y-3">
                <div class="text-xs font-extrabold text-emerald-400">🌍 Dub Into Another Language (+ Optional Lip-Sync)</div>
                <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                  <div>
                    <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Target Language</label>
                    <select id="dub-target-lang" class="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-xs text-white">
                      ${langs.map((l) => `<option value="${l}" ${l === (active.dub_language || "Spanish") ? "selected" : ""}>${l}</option>`).join("")}
                    </select>
                  </div>
                  <div>
                    <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Voice Style</label>
                    <select id="dub-voice-gender" class="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-xs text-white">
                      <option value="female">Neural Female Voice</option>
                      <option value="male">Neural Male Voice</option>
                    </select>
                  </div>
                  <div class="flex flex-col justify-center gap-1.5 pt-2">
                    <label class="flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                      <input id="dub-lipsync-toggle" type="checkbox" ${active.lip_sync ? "checked" : ""} class="rounded" />
                      <span>👄 Enable Lip-Sync (GPU)</span>
                    </label>
                    <label class="flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                      <input id="dub-bgm-toggle" type="checkbox" ${active.preserve_bgm !== false ? "checked" : ""} class="rounded" />
                      <span>🎵 Preserve Original BGM</span>
                    </label>
                  </div>
                </div>
                <button onclick="runIngestDub('${active.id}')" ${state.ingestBusy ? "disabled" : ""} class="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-extrabold">
                  ${state.ingestBusy ? `⏳ ${esc(state.ingestBusy)}` : "🎙️ Translate & Dub Now"}
                </button>
                ${active.dub_log ? `<div class="text-[11px] text-emerald-300 bg-emerald-500/10 border border-emerald-500/20 rounded-lg p-2.5">${esc(active.dub_log)}</div>` : ""}
                ${active.output_path ? `
                  <div class="pt-2 space-y-2">
                    ${active.source_kind === "video"
                      ? `<video controls class="w-full max-h-72 rounded-xl bg-black" src="/api/ingest-dub/jobs/${active.id}/media/output?t=${Date.now()}"></video>`
                      : `<audio controls class="w-full" src="/api/ingest-dub/jobs/${active.id}/media/output?t=${Date.now()}"></audio>`}
                    <a href="/api/ingest-dub/jobs/${active.id}/media/output" download class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-bold text-white">⬇️ Download Dubbed Output</a>
                  </div>` : ""}
              </div>
            </div>`}
        </div>
      </div>
    </div>`;
}

// ============================================================================
// UNIVERSAL MEDIA & FOOTAGE ENHANCER (Weddings, Any Video, Photo, or Audio)
// ============================================================================
async function loadEnhancerJobs() {
  try {
    const r = await fetch("/api/enhancer/jobs");
    if (r.ok) {
      const d = await r.json();
      state.enhancerJobs = d.jobs || [];
      if (!state.activeEnhancerJobId && state.enhancerJobs.length) {
        state.activeEnhancerJobId = state.enhancerJobs[0].id;
      }
      if (state.view === "enhancer") render();
    }
  } catch {}
}

window.runUniversalEnhance = async () => {
  const f = document.getElementById("enh-main-file")?.files?.[0];
  if (!f) return alert("Please upload any Video, Photo, or Audio file to enhance.");
  const bgm = document.getElementById("enh-bgm-file")?.files?.[0];
  state.enhancerBusy = "Enhancing media with FFmpeg ($0 GPU)...";
  render();
  try {
    const fd = new FormData();
    fd.append("file", f);
    if (bgm) fd.append("bgm_file", bgm);
    fd.append("preset", document.getElementById("enh-preset")?.value || "wedding_cinematic");
    fd.append("color_grade", document.getElementById("enh-grade")?.value || "warm_golden");
    fd.append("slow_mo", document.getElementById("enh-slowmo")?.value || "none");
    fd.append("smooth_zoom", String(Boolean(document.getElementById("enh-zoom")?.checked)));
    fd.append("audio_cleanup", String(Boolean(document.getElementById("enh-audio")?.checked)));
    fd.append("aspect", document.getElementById("enh-aspect")?.value || "original");
    fd.append("animate_photo", String(Boolean(document.getElementById("enh-animate")?.checked)));
    const r = await fetch("/api/enhancer/enhance", { method: "POST", body: fd });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Enhancement failed");
    state.activeEnhancerJobId = d.id;
    await loadEnhancerJobs();
  } catch (e) {
    alert("Enhance error: " + e.message);
  } finally {
    state.enhancerBusy = "";
    render();
  }
};

function renderMediaEnhancerView() {
  const jobs = state.enhancerJobs || [];
  const active = jobs.find((j) => j.id === state.activeEnhancerJobId) || jobs[0] || null;
  return `
    <div class="p-6 max-w-7xl mx-auto space-y-6">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 class="text-2xl font-extrabold text-white flex items-center gap-2.5"><i data-lucide="wand-2" class="w-6 h-6 text-amber-400"></i> Universal Media &amp; Footage Enhancer</h1>
          <p class="text-xs text-slate-400 mt-1">Upload ANY raw Video, Photo, or Audio (Weddings, Events, Vlogs, Phone Clips, Portraits, Voice) — auto-enhance with slow-mo, zooms, film color grade, audio cleanup &amp; BGM at $0 GPU cost</p>
        </div>
        <span class="px-3 py-1 rounded-full bg-amber-500/15 border border-amber-500/30 text-amber-300 text-xs font-bold">Microservice :8785 • $0 GPU FFmpeg</span>
      </div>

      <div class="p-5 rounded-2xl bg-slate-900/60 border border-amber-500/30 space-y-4">
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label class="text-[11px] font-bold uppercase text-slate-400 block mb-1">1. Upload Anything (Video / Photo / Audio)</label>
            <input id="enh-main-file" type="file" accept="video/*,image/*,audio/*" class="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-200" />
          </div>
          <div>
            <label class="text-[11px] font-bold uppercase text-slate-400 block mb-1">2. Optional Background Music Track (.mp3/.wav)</label>
            <input id="enh-bgm-file" type="file" accept="audio/*" class="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-slate-200" />
          </div>
        </div>

        <div class="grid grid-cols-2 md:grid-cols-4 gap-3">
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Enhancement Preset</label>
            <select id="enh-preset" class="w-full px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">
              <option value="general_auto">✨ General Auto-Enhance (Any Media)</option>
              <option value="wedding_cinematic">💍 Wedding Cinematic Film</option>
              <option value="indian_wedding">🪷 Indian Wedding Vibrant</option>
              <option value="event_highlight">🎉 Event / Birthday / Gala</option>
              <option value="travel_vlog">🌍 Travel &amp; Vlog Reel</option>
              <option value="product_commercial">📦 Product / Commercial Polish</option>
              <option value="podcast_voice">🎙️ Studio Voice / Podcast Cleanup</option>
            </select>
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Film Color Grade</label>
            <select id="enh-grade" class="w-full px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">
              <option value="warm_golden">☀️ Warm Golden Hour</option>
              <option value="vibrant_wedding">🌺 Vibrant Celebration</option>
              <option value="classic_kodak">🎞️ Classic Kodak Film</option>
              <option value="moody_editorial">🌙 Moody Editorial</option>
              <option value="crisp_clean">💎 Crisp Studio Clean</option>
              <option value="none">None (Original Color)</option>
            </select>
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Cinematic Slow-Motion</label>
            <select id="enh-slowmo" class="w-full px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">
              <option value="none">Normal Speed (1.0x)</option>
              <option value="0.75x">Smooth Slow-Mo (0.75x)</option>
              <option value="0.5x">Dramatic Wedding Slow-Mo (0.5x)</option>
            </select>
          </div>
          <div>
            <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Output Aspect Ratio</label>
            <select id="enh-aspect" class="w-full px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">
              <option value="original">Keep Original</option>
              <option value="16:9">16:9 Cinematic Highlight</option>
              <option value="9:16">9:16 Vertical Reel / Shorts</option>
            </select>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-5 text-xs text-slate-200">
          <label class="flex items-center gap-2 cursor-pointer"><input id="enh-zoom" type="checkbox" checked /> <span>🎥 Smooth Push-In Framing</span></label>
          <label class="flex items-center gap-2 cursor-pointer"><input id="enh-audio" type="checkbox" checked /> <span>🔊 Studio Audio Cleanup (-14 LUFS)</span></label>
          <label class="flex items-center gap-2 cursor-pointer"><input id="enh-animate" type="checkbox" /> <span>🖼️ Animate Photo → 6s Cinematic Zoom MP4</span></label>
        </div>

        <button onclick="runUniversalEnhance()" ${state.enhancerBusy ? "disabled" : ""} class="px-5 py-2.5 rounded-xl bg-gradient-to-r from-amber-500 to-pink-600 text-white text-xs font-extrabold hover:opacity-90 transition">
          ${state.enhancerBusy ? `⏳ ${esc(state.enhancerBusy)}` : "✨ Enhance Now ($0 GPU)"}
        </button>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div class="p-4 rounded-2xl bg-slate-900/50 border border-slate-800 space-y-2.5">
          <div class="text-xs font-bold uppercase tracking-wider text-slate-400">Enhanced History (${jobs.length})</div>
          ${jobs.length === 0 ? `<div class="text-xs text-slate-500 py-6 text-center">No enhanced media yet. Upload any file above!</div>` : jobs.map((j) => `
            <button onclick="state.activeEnhancerJobId='${j.id}'; render();" class="w-full text-left p-3 rounded-xl border transition ${active?.id === j.id ? "bg-amber-500/15 border-amber-500/50" : "bg-slate-950/60 border-slate-800 hover:border-slate-700"}">
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-bold text-white truncate">${j.output_kind === "video" ? "🎬" : j.output_kind === "image" ? "🖼️" : "🎵"} ${esc(j.source_filename)}</span>
                <span class="text-[10px] px-2 py-0.5 rounded-full font-bold bg-emerald-500/20 text-emerald-300">${esc(j.status)}</span>
              </div>
              <div class="text-[10px] text-slate-400 mt-1">${esc(j.preset)} • ${esc(j.media_kind)} → ${esc(j.output_kind)}</div>
            </button>`).join("")}
        </div>

        <div class="lg:col-span-2">
          ${!active ? `<div class="p-10 rounded-2xl bg-slate-900/40 border border-slate-800 text-center text-xs text-slate-400">Upload any raw video, wedding clip, photo, or audio track above to preview and download the enhanced master.</div>` : `
            <div class="p-5 rounded-2xl bg-slate-900/60 border border-slate-800 space-y-3">
              <div class="flex items-center justify-between gap-2">
                <div>
                  <div class="text-sm font-extrabold text-white">${esc(active.source_filename)}</div>
                  <div class="text-[11px] text-slate-400">${esc(active.log || "")}</div>
                </div>
                <a href="/api/enhancer/jobs/${active.id}/media/output" download class="px-3 py-1.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-extrabold">⬇️ Download Enhanced</a>
              </div>
              ${active.output_kind === "video"
                ? `<video controls class="w-full max-h-96 rounded-xl bg-black" src="/api/enhancer/jobs/${active.id}/media/output?t=${Date.now()}"></video>`
                : active.output_kind === "image"
                  ? `<img class="w-full max-h-96 object-contain rounded-xl bg-slate-950" src="/api/enhancer/jobs/${active.id}/media/output?t=${Date.now()}" />`
                  : `<audio controls class="w-full" src="/api/enhancer/jobs/${active.id}/media/output?t=${Date.now()}"></audio>`}
            </div>`}
        </div>
      </div>
    </div>`;
}

window.addCustomLanguage = async () => {
  const inp = document.getElementById("custom-lang-input");
  const raw = (inp?.value || "").trim();
  if (!raw) return;
  const clean = raw.split(/\s+/).map((w) => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase()).join(" ");
  if (state.createTab === "documentary" || state.createTab === "tour") {
    if (!state.selectedLangs.includes(clean)) state.selectedLangs.push(clean);
  } else {
    state.selectedLangs = [clean];
  }
  if (inp) inp.value = "";
  try {
    const r = await fetch("/api/languages/use", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: clean }),
    });
    if (r.ok) {
      const d = await r.json();
      if (d.promoted_list) state.promotedLanguages = d.promoted_list;
      showToast(d.promoted ? `🌍 "${clean}" reached ${d.use_count} uses and is now permanently promoted to Languages!` : `🌍 Added "${clean}" (${d.use_count}/3 uses to auto-promote)`, "success");
    }
  } catch {}
  render();
};

// ============================================================================
// AI PLATFORM HUB (Video Router, Digital Twin & CSV Bulk, Marketplace & White-Label, Approvals & C2PA)
// ============================================================================
async function loadPlatformHub() {
  try {
    const [r1, r2, r3, r4] = await Promise.all([
      fetch("/api/video-router/providers").then((r) => r.ok ? r.json() : null).catch(() => null),
      fetch("/api/personalization/overview").then((r) => r.ok ? r.json() : null).catch(() => null),
      fetch("/api/marketplace/overview").then((r) => r.ok ? r.json() : null).catch(() => null),
      fetch("/api/governance/overview").then((r) => r.ok ? r.json() : null).catch(() => null),
    ]);
    state.hubVideoRouter = r1 || state.hubVideoRouter;
    state.hubPersonalization = r2 || state.hubPersonalization;
    state.hubMarketplace = r3 || state.hubMarketplace;
    state.hubGovernance = r4 || state.hubGovernance;
    if (state.view === "platform_hub") render();
  } catch {}
}

window.saveVideoRouterPolicy = async () => {
  const r = await fetch("/api/video-router/policy", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mode: document.getElementById("vr-mode")?.value || "balanced",
      default_provider: document.getElementById("vr-default")?.value || "vast_ltx",
      hero_provider: document.getElementById("vr-hero")?.value || "veo3",
      allow_cloud_burst: Boolean(document.getElementById("vr-burst")?.checked),
    }),
  });
  if (r.ok) { showToast("Hybrid Video Router policy saved!", "success"); loadPlatformHub(); }
};

window.trainPersonalAvatar = async () => {
  const f = document.getElementById("twin-file")?.files?.[0];
  if (!f) return showToast("Upload a 2-min talking video or portrait photo first.", "error");
  const fd = new FormData();
  fd.append("file", f);
  fd.append("name", document.getElementById("twin-name")?.value || "My Digital Twin");
  fd.append("role_label", document.getElementById("twin-role")?.value || "Founder / Teacher");
  fd.append("language", document.getElementById("twin-lang")?.value || "English");
  const r = await fetch("/api/personalization/avatars/train", { method: "POST", body: fd });
  if (r.ok) { showToast("Digital Twin avatar cloned & ready!", "success"); loadPlatformHub(); }
};

window.launchCsvPersonalization = async () => {
  const r = await fetch("/api/personalization/campaigns/csv", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: document.getElementById("csv-name")?.value || "Personalized Batch",
      avatar_id: document.getElementById("csv-avatar")?.value || "",
      script_template: document.getElementById("csv-template")?.value || "",
      csv_text: document.getElementById("csv-data")?.value || "",
    }),
  });
  if (r.ok) { showToast("Bulk CSV Personalized Video campaign queued!", "success"); loadPlatformHub(); }
};

window.saveWhiteLabelConfig = async () => {
  const r = await fetch("/api/marketplace/whitelabel", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      agency_name: document.getElementById("wl-name")?.value || "Lumina Studio",
      custom_domain: document.getElementById("wl-domain")?.value || "",
      primary_color: document.getElementById("wl-color")?.value || "#6366f1",
      client_markup_pct: parseFloat(document.getElementById("wl-markup")?.value || "25"),
      hide_lumina_badge: Boolean(document.getElementById("wl-hide")?.checked),
    }),
  });
  if (r.ok) { showToast("White-Label Agency settings saved!", "success"); loadPlatformHub(); }
};

window.installMarketplaceListing = async (id) => {
  const r = await fetch(`/api/marketplace/listings/${encodeURIComponent(id)}/install`, { method: "POST" });
  if (r.ok) {
    const d = await r.json();
    showToast(`Installed "${d.listing?.title}" (Creator rev-share: ${d.creator_rev_share_credits} cr)!`, "success");
    loadPlatformHub();
  }
};

window.logViralPerfMetric = async () => {
  const r = await fetch("/api/marketplace/performance", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      production_title: document.getElementById("pf-title")?.value || "Latest Video",
      platform: document.getElementById("pf-plat")?.value || "youtube",
      hook_style: document.getElementById("pf-hook")?.value || "Curiosity Question",
      ctr_pct: parseFloat(document.getElementById("pf-ctr")?.value || "8.2"),
      retention_pct: parseFloat(document.getElementById("pf-ret")?.value || "68"),
      views: parseInt(document.getElementById("pf-views")?.value || "15000", 10),
    }),
  });
  if (r.ok) { showToast("Channel performance synced to AI Director!", "success"); loadPlatformHub(); }
};

window.addTimestampComment = async () => {
  const r = await fetch("/api/governance/comments", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      production_id: document.getElementById("gov-prod")?.value || "default_prod",
      timestamp_sec: parseFloat(document.getElementById("gov-ts")?.value || "12.4"),
      note: document.getElementById("gov-note")?.value || "",
    }),
  });
  if (r.ok) { showToast("Timestamped review note pinned!", "success"); loadPlatformHub(); }
};

window.updateApprovalGate = async () => {
  const sel = document.getElementById("gov-apr-prod");
  const r = await fetch("/api/governance/approvals", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      production_id: sel?.value || "default_prod",
      production_title: sel?.options?.[sel.selectedIndex]?.text || "Production",
      stage: document.getElementById("gov-apr-stage")?.value || "brand_review",
      notes: document.getElementById("gov-apr-notes")?.value || "",
    }),
  });
  if (r.ok) { showToast("Approval workflow gate updated!", "success"); loadPlatformHub(); }
};

window.signC2paCredential = async () => {
  const sel = document.getElementById("gov-apr-prod");
  const r = await fetch("/api/governance/c2pa/sign", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      production_id: sel?.value || "default_prod",
      production_title: sel?.options?.[sel.selectedIndex]?.text || "Production",
    }),
  });
  if (r.ok) {
    const d = await r.json();
    showToast(`C2PA Manifest Signed! SHA-256: ${(d.sha256_digest || "").slice(0, 14)}...`, "success");
    loadPlatformHub();
  }
};

function renderPlatformHubView() {
  const tab = state.hubTab || "router";
  const vr = state.hubVideoRouter || { providers: [], policy: {} };
  const ps = state.hubPersonalization || { avatars: [], campaigns: [] };
  const mk = state.hubMarketplace || { whitelabel: {}, listings: [], performance: [], director_insights: {} };
  const gv = state.hubGovernance || { comments: [], approvals: [], c2pa_manifests: [] };
  const prods = state.productions || [];
  const prodOpts = prods.length ? prods.map((p) => `<option value="${esc(p.id)}">${esc(p.title)}</option>`).join("") : `<option value="demo_prod">Current Production</option>`;

  return `
    <div class="p-6 max-w-7xl mx-auto space-y-5">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 class="text-2xl font-extrabold text-white flex items-center gap-2.5"><i data-lucide="rocket" class="w-6 h-6 text-emerald-400"></i> Lumina AI Platform Hub</h1>
          <p class="text-xs text-slate-400 mt-1">Hybrid Multi-Model Video Router (:8786) • Digital Twin &amp; CSV Bulk (:8787) • Marketplace &amp; White-Label (:8788) • Approvals &amp; C2PA Shield (:8789)</p>
        </div>
        <div class="flex flex-wrap gap-1.5">
          ${[
            ["router", "⚡ Multi-Model Video Router"],
            ["twin", "🧬 Digital Twin & CSV Bulk"],
            ["market", "🏪 Marketplace & White-Label"],
            ["gov", "🛡️ Approvals & C2PA Shield"],
          ].map(([id, lbl]) => `
            <button onclick="state.hubTab='${id}'; render();" class="px-3.5 py-2 rounded-xl text-xs font-bold border transition ${tab === id ? "bg-indigo-600 text-white border-indigo-400" : "bg-slate-900 text-slate-300 border-slate-700 hover:border-slate-500"}">${lbl}</button>`).join("")}
        </div>
      </div>

      ${tab === "router" ? `
        <div class="grid grid-cols-1 lg:grid-cols-3 gap-5">
          <div class="p-5 rounded-2xl bg-slate-900/60 border border-indigo-500/30 space-y-3">
            <div class="text-sm font-extrabold text-white">🎛️ Hybrid Routing Policy</div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Optimization Mode</label>
              <select id="vr-mode" class="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">
                <option value="budget" ${vr.policy?.mode === "budget" ? "selected" : ""}>💰 Budget (100% Local Vast GPU)</option>
                <option value="balanced" ${(vr.policy?.mode || "balanced") === "balanced" ? "selected" : ""}>⚖️ Balanced (Local B-Roll + Cloud Hero Shots)</option>
                <option value="cinema_max" ${vr.policy?.mode === "cinema_max" ? "selected" : ""}>🎬 Cinema Max (Frontier Cloud Models)</option>
              </select>
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Default B-Roll Engine</label>
              <select id="vr-default" class="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">
                ${(vr.providers || []).map((p) => `<option value="${p.id}" ${vr.policy?.default_provider === p.id ? "selected" : ""}>${esc(p.name)} ($${p.cost_per_sec_usd}/s)</option>`).join("")}
              </select>
            </div>
            <div>
              <label class="text-[10px] font-bold uppercase text-slate-400 block mb-1">Hero / Action Shot Engine</label>
              <select id="vr-hero" class="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">
                ${(vr.providers || []).map((p) => `<option value="${p.id}" ${vr.policy?.hero_provider === p.id ? "selected" : ""}>${esc(p.name)} ($${p.cost_per_sec_usd}/s)</option>`).join("")}
              </select>
            </div>
            <label class="flex items-center gap-2 text-xs text-slate-200"><input id="vr-burst" type="checkbox" ${vr.policy?.allow_cloud_burst !== false ? "checked" : ""} /> Allow automatic Cloud Burst on hero shots</label>
            <button onclick="saveVideoRouterPolicy()" class="w-full py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-extrabold">💾 Save Routing Policy</button>
          </div>
          <div class="lg:col-span-2 p-5 rounded-2xl bg-slate-900/60 border border-slate-800 space-y-3">
            <div class="text-sm font-extrabold text-white">🎬 Connected Video Models &amp; Start→End Frame Capabilities</div>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
              ${(vr.providers || []).map((p) => `
                <div class="p-3.5 rounded-xl bg-slate-950/70 border border-slate-800 space-y-1.5">
                  <div class="flex items-center justify-between"><span class="text-xs font-extrabold text-white">${esc(p.name)}</span><span class="px-2 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 text-[10px] font-bold">${esc(p.max_res)}</span></div>
                  <div class="text-[11px] text-emerald-400 font-bold">$${p.cost_per_sec_usd}/sec • ${p.credits_per_5s} cr per 5s clip • Start→End Frame ✓</div>
                  <div class="text-[11px] text-slate-400">${esc(p.best_for)}</div>
                </div>`).join("")}
            </div>
          </div>
        </div>` : ""}

      ${tab === "twin" ? `
        <div class="grid grid-cols-1 lg:grid-cols-2 gap-5">
          <div class="p-5 rounded-2xl bg-slate-900/60 border border-cyan-500/30 space-y-3">
            <div class="text-sm font-extrabold text-cyan-300">🧬 2-Minute Personal Digital Twin Clone</div>
            <p class="text-[11px] text-slate-400">Upload a 2-minute talking clip (or portrait) to lock face + 30s voice print for Virtual Teacher, Sales &amp; Training studios.</p>
            <div class="grid grid-cols-2 gap-2">
              <input id="twin-name" placeholder="Avatar Name (e.g. Krishna CEO)" class="px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white" />
              <input id="twin-role" placeholder="Role (Founder / Teacher)" class="px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white" />
            </div>
            <div class="grid grid-cols-2 gap-2">
              <input id="twin-file" type="file" accept="video/*,image/*" class="px-2.5 py-1.5 rounded-xl bg-slate-950 border border-slate-700 text-[11px] text-slate-200" />
              <input id="twin-lang" value="English" placeholder="Language" class="px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white" />
            </div>
            <button onclick="trainPersonalAvatar()" class="px-4 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-500 text-white text-xs font-extrabold">✨ Clone Digital Twin</button>
            <div class="grid grid-cols-2 gap-2 pt-2">
              ${(ps.avatars || []).map((a) => `
                <div class="p-2.5 rounded-xl bg-slate-950/70 border border-slate-800 flex items-center gap-2.5">
                  <img src="/api/personalization/avatars/${a.id}/portrait" onerror="this.style.display='none'" class="w-11 h-11 rounded-lg object-cover bg-slate-800" />
                  <div class="min-w-0"><div class="text-xs font-bold text-white truncate">${esc(a.name)}</div><div class="text-[10px] text-slate-400 truncate">${esc(a.role_label)} • ${esc(a.language)}</div></div>
                </div>`).join("")}
            </div>
          </div>

          <div class="p-5 rounded-2xl bg-slate-900/60 border border-emerald-500/30 space-y-3">
            <div class="text-sm font-extrabold text-emerald-300">📊 Bulk CSV / CRM Personalized Video Engine</div>
            <div class="grid grid-cols-2 gap-2">
              <input id="csv-name" value="Q1 Enterprise Outreach" class="px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white" />
              <select id="csv-avatar" class="px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">
                <option value="">Default Presenter</option>
                ${(ps.avatars || []).map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join("")}
              </select>
            </div>
            <textarea id="csv-template" rows="2" class="w-full p-2.5 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">Hi {{name}}, welcome from {{company}}! Here is your custom {{offer}} walkthrough.</textarea>
            <textarea id="csv-data" rows="4" class="w-full p-2.5 rounded-xl bg-slate-950 border border-slate-700 text-[11px] font-mono text-emerald-200">name,company,offer\nAarav,Acme AI,Enterprise Demo\nSophia,Nova Labs,Annual Credit Pack\nLiam,CloudScale,Dedicated GPU Plan</textarea>
            <button onclick="launchCsvPersonalization()" class="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-extrabold">🚀 Queue Personalized Video Batch</button>
            ${(ps.campaigns || []).slice(0, 3).map((c) => `
              <div class="p-2.5 rounded-xl bg-slate-950/70 border border-slate-800 text-[11px]">
                <div class="font-bold text-white">${esc(c.name)} <span class="text-emerald-400">(${c.total_rows} personalized videos queued)</span></div>
                <div class="text-slate-400 truncate mt-0.5">Sample: ${esc(c.rows_preview?.[0]?.rendered_script || "")}</div>
              </div>`).join("")}
          </div>
        </div>` : ""}

      ${tab === "market" ? `
        <div class="grid grid-cols-1 lg:grid-cols-3 gap-5">
          <div class="p-5 rounded-2xl bg-slate-900/60 border border-violet-500/30 space-y-3">
            <div class="text-sm font-extrabold text-violet-300">🏷️ White-Label Agency Portal</div>
            <input id="wl-name" value="${esc(mk.whitelabel?.agency_name || "Lumina Studio")}" placeholder="Agency Name" class="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white" />
            <input id="wl-domain" value="${esc(mk.whitelabel?.custom_domain || "")}" placeholder="studio.myagency.com" class="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white" />
            <div class="grid grid-cols-2 gap-2">
              <input id="wl-color" type="color" value="${esc(mk.whitelabel?.primary_color || "#6366f1")}" class="w-full h-9 rounded-lg bg-slate-950 border border-slate-700" />
              <input id="wl-markup" type="number" value="${mk.whitelabel?.client_markup_pct ?? 25}" placeholder="Markup %" class="px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white" />
            </div>
            <label class="flex items-center gap-2 text-xs text-slate-200"><input id="wl-hide" type="checkbox" ${mk.whitelabel?.hide_lumina_badge ? "checked" : ""} /> Hide Powered-by-Lumina badge</label>
            <button onclick="saveWhiteLabelConfig()" class="w-full py-2 rounded-xl bg-violet-600 hover:bg-violet-500 text-white text-xs font-extrabold">💾 Save Agency Branding</button>

            <div class="pt-3 border-t border-slate-800 space-y-2">
              <div class="text-xs font-extrabold text-amber-300">📈 Post-Publish Viral Feedback Loop</div>
              <div class="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-[11px] text-amber-200">
                <strong>AI Director Insight:</strong> ${esc(mk.director_insights?.recommendation || "Log channel metrics to tune hooks.")}
              </div>
              <div class="grid grid-cols-2 gap-1.5">
                <input id="pf-title" placeholder="Video Title" class="px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-[11px] text-white" />
                <input id="pf-hook" value="Curiosity Question" placeholder="Hook Style" class="px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-[11px] text-white" />
                <input id="pf-ctr" type="number" step="0.1" value="8.4" placeholder="CTR %" class="px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-[11px] text-white" />
                <input id="pf-ret" type="number" value="68" placeholder="Retention %" class="px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-[11px] text-white" />
              </div>
              <button onclick="logViralPerfMetric()" class="w-full py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-white text-xs font-bold">+ Sync Channel Metrics</button>
            </div>
          </div>

          <div class="lg:col-span-2 p-5 rounded-2xl bg-slate-900/60 border border-slate-800 space-y-3">
            <div class="text-sm font-extrabold text-white">🏪 Creator Blueprint &amp; Preset Marketplace (70/30 Rev-Share)</div>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
              ${(mk.listings || []).map((l) => `
                <div class="p-3.5 rounded-xl bg-slate-950/70 border border-slate-800 flex flex-col justify-between gap-2">
                  <div>
                    <div class="flex items-center justify-between gap-2"><span class="text-xs font-extrabold text-white">${esc(l.title)}</span><span class="px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-300 text-[10px] font-bold">${l.price_credits ? `${l.price_credits} cr` : "FREE"}</span></div>
                    <div class="text-[10px] text-slate-400 mt-0.5">by ${esc(l.creator_name)} • ${esc(l.category)} • ${l.installs} installs</div>
                    <div class="text-[11px] text-slate-300 mt-1.5">${esc(l.description)}</div>
                  </div>
                  <button onclick="installMarketplaceListing('${l.id}')" class="w-full py-1.5 rounded-lg bg-indigo-600/80 hover:bg-indigo-500 text-white text-xs font-bold">⚡ Install Blueprint</button>
                </div>`).join("")}
            </div>
          </div>
        </div>` : ""}

      ${tab === "gov" ? `
        <div class="grid grid-cols-1 lg:grid-cols-2 gap-5">
          <div class="p-5 rounded-2xl bg-slate-900/60 border border-sky-500/30 space-y-3">
            <div class="text-sm font-extrabold text-sky-300">💬 Frame-Accurate Timestamped Review</div>
            <div class="grid grid-cols-3 gap-2">
              <select id="gov-prod" class="col-span-2 px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">${prodOpts}</select>
              <input id="gov-ts" type="number" step="0.1" value="12.4" placeholder="Sec" class="px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white" />
            </div>
            <div class="flex gap-2">
              <input id="gov-note" placeholder="e.g. Swap camera angle to wide shot at 00:12.4" class="flex-1 px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white" />
              <button onclick="addTimestampComment()" class="px-4 py-2 rounded-xl bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold">Pin Note</button>
            </div>
            <div class="space-y-1.5 max-h-60 overflow-y-auto">
              ${(gv.comments || []).map((c) => `
                <div class="p-2.5 rounded-xl bg-slate-950/70 border border-slate-800 flex items-center justify-between gap-2 text-xs">
                  <div><span class="px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-300 font-mono text-[10px]">${c.timestamp_sec}s</span> <span class="text-slate-200 ml-1">${esc(c.note)}</span></div>
                  <span class="text-[10px] ${c.resolved ? "text-emerald-400" : "text-amber-400"} font-bold">${c.resolved ? "✓ Resolved" : "Open"}</span>
                </div>`).join("") || `<div class="text-xs text-slate-500 py-4 text-center">No timestamped comments yet.</div>`}
            </div>
          </div>

          <div class="p-5 rounded-2xl bg-slate-900/60 border border-emerald-500/30 space-y-3">
            <div class="text-sm font-extrabold text-emerald-300">🛡️ Approval Gates &amp; C2PA Content Credentials</div>
            <div class="grid grid-cols-2 gap-2">
              <select id="gov-apr-prod" class="px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">${prodOpts}</select>
              <select id="gov-apr-stage" class="px-2.5 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white">
                <option value="draft">Draft</option>
                <option value="brand_review">Brand Review</option>
                <option value="legal_review">Legal Review</option>
                <option value="approved">✅ Approved</option>
                <option value="published">🚀 Published</option>
              </select>
            </div>
            <input id="gov-apr-notes" placeholder="Approval or compliance notes..." class="w-full px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs text-white" />
          </div>
        </div>
        </div>` : ""}
    </div>`;
}
// ============================================================================

// ============================================================================
// TOP-RIGHT WALLET PILL & MULTI-PROVIDER BILLING / AI CREDITS MODAL
// ============================================================================
state.walletData = null;

async function refreshWallet() {
  try {
    const r = await fetch("/api/billing/wallet");
    if (!r.ok) return;
    const d = await r.json();
    state.walletData = d;
    const usdEl = document.getElementById("top-wallet-usd");
    const crEl = document.getElementById("top-wallet-credits");
    const rateEl = document.getElementById("top-wallet-rate");
    const bal = Number(d.balance_usd ?? 0);
    const cr = Number(d.ai_credits ?? Math.round(bal * (d.credits_per_usd || 100)));
    const rate = Number(d.live_hourly_usd ?? 0);
    if (usdEl) usdEl.textContent = `$${bal.toFixed(2)}`;
    if (crEl) crEl.textContent = `${cr.toLocaleString()} cr`;
    if (rateEl) {
      rateEl.textContent = rate > 0 ? `⚡ $${rate.toFixed(2)}/hr` : `$0.00/hr`;
      rateEl.className = rate > 0
        ? "hidden md:inline px-1.5 py-0.5 rounded bg-amber-500/20 text-[10px] font-bold text-amber-400"
        : "hidden md:inline px-1.5 py-0.5 rounded bg-slate-800 text-[10px] font-bold text-slate-400";
    }
    if (document.getElementById("billing-wallet-modal")) _renderBillingModal();
  } catch {}
}

window.openBillingModal = async () => {
  if (!state.walletData) await refreshWallet();
  _renderBillingModal();
};

window.closeBillingModal = () => {
  const el = document.getElementById("billing-wallet-modal");
  if (el) el.remove();
};

window._submitCreditTopup = async (presetAmt = null) => {
  const amtInput = document.getElementById("bm-amount-input");
  const provSel = document.getElementById("bm-provider-select");
  const amount = presetAmt !== null ? Number(presetAmt) : Number(amtInput?.value || 0);
  const provider = provSel?.value || "wallet";
  if (!amount || amount <= 0) {
    alert("Enter a valid USD amount (e.g. 25).");
    return;
  }
  const btn = document.getElementById("bm-topup-btn");
  if (btn) { btn.disabled = true; btn.textContent = "Adding..."; }
  try {
    const r = await fetch("/api/billing/topup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ amount_usd: amount, provider }),
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      alert(err.detail || "Failed to add credits");
    } else {
      await refreshWallet();
      _renderBillingModal();
    }
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "Add Credits"; }
  }
};

function _renderBillingModal() {
  const d = state.walletData || { balance_usd: 0, ai_credits: 0, credits_per_usd: 100, live_hourly_usd: 0, vast_live_balance_usd: null, provider_allocations: {}, ledger: [] };
  const bal = Number(d.balance_usd || 0);
  const cpu = Number(d.credits_per_usd || 100);
  const cr = Number(d.ai_credits || Math.round(bal * cpu));
  const rate = Number(d.live_hourly_usd || 0);
  const alloc = d.provider_allocations || {};
  const ledger = d.ledger || [];

  let modal = document.getElementById("billing-wallet-modal");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "billing-wallet-modal";
    modal.className = "fixed inset-0 z-[125] bg-slate-950/80 backdrop-blur-sm flex items-center justify-center p-4";
    modal.addEventListener("click", (e) => { if (e.target === modal) window.closeBillingModal(); });
    document.body.appendChild(modal);
  }

  modal.innerHTML = `
    <div class="glass w-full max-w-3xl max-h-[88vh] rounded-2xl border border-slate-700/80 shadow-2xl flex flex-col overflow-hidden">
      <div class="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between gap-3">
        <div>
          <h2 class="text-base font-extrabold text-white flex items-center gap-2">💳 Lumina Billing, Balance &amp; AI Credits</h2>
          <p class="text-[11px] text-slate-400">Unified studio wallet — add credits once and route to Vast.ai GPUs, Google Gemini, fal.ai, and Suno Music (${cpu} AI Credits = $1.00).</p>
        </div>
        <button onclick="closeBillingModal()" class="w-8 h-8 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 font-bold">✕</button>
      </div>

      <div class="flex-1 overflow-y-auto p-5 space-y-4">
        <!-- KPI Cards -->
        <div class="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <div class="p-3 rounded-xl bg-slate-900/70 border border-emerald-500/30">
            <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">Available Balance</div>
            <div class="text-xl font-extrabold text-emerald-400 mt-0.5">$${bal.toFixed(2)}</div>
            <div class="text-[10px] text-slate-400 mt-0.5">Org: ${escapeHtml(d.org_id || "org_personal")}</div>
          </div>
          <div class="p-3 rounded-xl bg-slate-900/70 border border-indigo-500/30">
            <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">Equivalent AI Credits</div>
            <div class="text-xl font-extrabold text-indigo-400 mt-0.5">${cr.toLocaleString()} <span class="text-xs font-bold">cr</span></div>
            <div class="text-[10px] text-slate-400 mt-0.5">${cpu} credits per $1.00</div>
          </div>
          <div class="p-3 rounded-xl bg-slate-900/70 border border-slate-700/80">
            <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">Live GPU Burn</div>
            <div class="text-xl font-extrabold ${rate > 0 ? "text-amber-400" : "text-slate-300"} mt-0.5">$${rate.toFixed(2)}<span class="text-xs font-semibold">/hr</span></div>
            <div class="text-[10px] text-slate-400 mt-0.5">${d.healthy_workers || 0} active GPU worker(s)</div>
          </div>
          <div class="p-3 rounded-xl bg-slate-900/70 border border-slate-700/80">
            <div class="text-[10px] font-bold uppercase tracking-wider text-slate-400">Vast.ai Account Live</div>
            <div class="text-xl font-extrabold text-sky-400 mt-0.5">${d.vast_live_balance_usd !== null && d.vast_live_balance_usd !== undefined ? `$${Number(d.vast_live_balance_usd).toFixed(2)}` : "N/A"}</div>
            <div class="text-[10px] text-slate-400 mt-0.5">Synced from Vast.ai API</div>
          </div>
        </div>

        <!-- Add Credits / Provider Top-Up -->
        <div class="p-4 rounded-xl bg-slate-900/50 border border-slate-800 space-y-3">
          <div class="flex items-center justify-between gap-2">
            <div class="text-xs font-bold text-white uppercase tracking-wider">⚡ Add Credits / Allocate to Provider</div>
            <span class="text-[10px] text-slate-400">Stripe / Invoice pipeline hook ready</span>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-12 gap-2">
            <select id="bm-provider-select" class="sm:col-span-5 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white">
              <option value="wallet">🌐 Lumina Unified Wallet (Auto-Route All)</option>
              <option value="vast">🖥️ Vast.ai GPU Compute Pool</option>
              <option value="gemini">✨ Google Gemini (Scripts, Images, Ask Lumina)</option>
              <option value="fal">🎨 fal.ai (FLUX / Qwen / Image Models)</option>
              <option value="suno">🎵 Suno AI Music &amp; Vocals</option>
            </select>
            <input id="bm-amount-input" type="number" min="1" step="1" value="25" placeholder="USD amount" class="sm:col-span-4 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white" />
            <button id="bm-topup-btn" onclick="_submitCreditTopup()" class="sm:col-span-3 px-4 py-2 rounded-xl lumina-grad text-white text-xs font-bold shadow cursor-pointer">Add Credits</button>
          </div>
          <div class="flex flex-wrap gap-1.5">
            ${[10, 25, 50, 100].map((v) => `<button onclick="_submitCreditTopup(${v})" class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-indigo-600 text-[11px] font-semibold text-slate-200 transition">+$${v} (${(v * cpu).toLocaleString()} cr)</button>`).join("")}
          </div>
          <!-- Provider Allocation Breakdown -->
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1">
            ${[
              ["vast", "🖥️ Vast.ai", alloc.vast || 0],
              ["gemini", "✨ Gemini", alloc.gemini || 0],
              ["fal", "🎨 fal.ai", alloc.fal || 0],
              ["suno", "🎵 Suno", alloc.suno || 0],
            ].map(([, label, amt]) => `
              <div class="px-2.5 py-2 rounded-lg bg-slate-950/60 border border-slate-800/90 flex items-center justify-between text-[11px]">
                <span class="text-slate-300 font-semibold">${label}</span>
                <span class="text-emerald-400 font-bold">$${Number(amt).toFixed(2)}</span>
              </div>`).join("")}
          </div>
        </div>

        <!-- Recent Billing Ledger -->
        <div class="space-y-2">
          <div class="text-xs font-bold text-slate-300 uppercase tracking-wider">Recent Credit &amp; Usage Ledger</div>
          ${ledger.length ? `
            <div class="rounded-xl border border-slate-800 overflow-hidden">
              <table class="w-full text-left text-[11px]">
                <thead class="bg-slate-900/90 text-slate-400 uppercase text-[10px]">
                  <tr><th class="px-3 py-2">Provider</th><th class="px-3 py-2">Description</th><th class="px-3 py-2 text-right">Amount</th><th class="px-3 py-2 text-right">AI Credits</th></tr>
                </thead>
                <tbody class="divide-y divide-slate-800/70">
                  ${ledger.slice(0, 10).map((row) => `
                    <tr class="bg-slate-950/40">
                      <td class="px-3 py-2 font-bold uppercase text-indigo-400">${escapeHtml(row.provider)}</td>
                      <td class="px-3 py-2 text-slate-300">${escapeHtml(row.description)}</td>
                      <td class="px-3 py-2 text-right font-bold text-emerald-400">+$${Number(row.amount_usd || 0).toFixed(2)}</td>
                      <td class="px-3 py-2 text-right text-slate-200">+${Number(row.ai_credits || 0).toLocaleString()} cr</td>
                    </tr>`).join("")}
                </tbody>
              </table>
            </div>` : `<div class="text-xs text-slate-400 py-4 text-center rounded-xl border border-slate-800/80 bg-slate-900/30">No ledger entries yet — add credits above to test your billing pipeline.</div>`}
        </div>
      </div>
    </div>`;
}

// Boot Lumina Studio (Light theme + collapsed icon-rail sidebar by default)
fetch("/api/presets").then((r) => r.ok ? r.json() : null).then((d) => {
  if (d && d.cultures) {
    state.culturePresets = d;
    if (state.view === "create") render();
  }
}).catch(() => {});
fetch("/api/me/access").then((r) => r.ok ? r.json() : null).then((a) => {
  if (a && a.role_code) {
    state.userAccess = a;
    if (a.selected_languages?.length && !a.selected_languages.includes(state.selectedLangs[0])) {
      state.selectedLangs = [a.selected_languages[0]];
    }
    renderAuthArea();
    if (state.view === "create" || state.view === "dashboard") render();
  }
}).catch(() => {});
applyTheme(localStorage.getItem("lumina_theme") || "light");
applySidebar(localStorage.getItem("lumina_sidebar_collapsed") !== "0");
initLocaleSelector();
navigate("dashboard");
refreshGpu();
refreshWallet();
setInterval(refreshGpu, 15000);
setInterval(refreshWallet, 30000);

state.walletData = null;
state.costMatrix = [];
state.billingTab = "overview";
state.usageGranularity = "daily";
state.usageData = null;
state.lastPaymentReceipt = null;

async function loadCostMatrix() {
  try {
    const r = await fetch("/api/billing/cost-matrix");
    if (r.ok) {
      const d = await r.json();
      state.costMatrix = d.items || [];
      if (state.view === "billing") render();
    }
  } catch {}
}

window.saveCostMatrixRow = async (modelKey) => {
  const cogsEl = document.getElementById(`cm-cogs-${modelKey}`);
  const multEl = document.getElementById(`cm-mult-${modelKey}`);
  const cogs = Number(cogsEl?.value ?? 0);
  const mult = Number(multEl?.value ?? 1);
  const r = await fetch("/api/billing/cost-matrix", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ model_key: modelKey, cogs_usd: cogs, markup_multiplier: mult }),
  });
  if (r.ok) {
    const d = await r.json();
    state.costMatrix = d.items || [];
    render();
  }
};


window.runViralRepurposer = async () => {
  const sel = document.getElementById("rep-prod");
  const pid = sel?.value || "";
  const ptitle = sel?.options?.[sel.selectedIndex]?.text || pid;
  const num_clips = Number(document.getElementById("rep-num")?.value || 3);
  const clip_sec = Number(document.getElementById("rep-sec")?.value || 12);
  if (!pid) return;
  showToast(`Repurposing "${ptitle}" into ${num_clips} viral 9:16 Shorts ($0 GPU)...`, "info");
  const r = await fetch("/api/repurpose/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ production_id: pid, production_title: ptitle, num_clips, clip_sec }),
  });
  if (r.ok) {
    const d = await r.json();
    state.repurposedData = d;
    showToast(`Created ${d.created_count || 0} vertical 9:16 Shorts!`, "success");
    refreshNotifications();
    render();
  }
};

async function refreshNotifications() {
  try {
    const r = await fetch("/api/notifications");
    if (!r.ok) return;
    const d = await r.json();
    state.notifData = d;
    const b = document.getElementById("top-notif-badge");
    if (b) {
      const cnt = Number(d.unread_count || 0);
      b.textContent = String(cnt);
      b.classList.toggle("hidden", cnt <= 0);
    }
  } catch {}
}

window.openNotificationsModal = async () => {
  await refreshNotifications();
  const d = state.notifData || { items: [], unread_count: 0 };
  let m = document.getElementById("notif-modal");
  if (!m) {
    m = document.createElement("div");
    m.id = "notif-modal";
    m.className = "fixed inset-0 z-[130] bg-slate-950/75 backdrop-blur-sm flex items-center justify-center p-4";
    m.addEventListener("click", (e) => { if (e.target === m) m.remove(); });
    document.body.appendChild(m);
  }
  m.innerHTML = `
    <div class="glass w-full max-w-lg max-h-[80vh] rounded-2xl border border-slate-700/80 shadow-2xl flex flex-col overflow-hidden">
      <div class="px-4 py-3 border-b border-slate-800 flex items-center justify-between">
        <div class="font-extrabold text-sm text-white">🔔 Notifications &amp; Alerts (${d.unread_count || 0} unread)</div>
        <div class="flex items-center gap-2">
          <button onclick="fetch('/api/notifications/mark-read',{method:'POST'}).then(()=>openNotificationsModal())" class="text-[11px] text-indigo-400 hover:underline font-bold">Mark all read</button>
          <button onclick="document.getElementById('notif-modal')?.remove()" class="w-7 h-7 rounded-lg bg-slate-800 text-slate-300 font-bold">✕</button>
        </div>
      </div>
      <div class="flex-1 overflow-y-auto p-4 space-y-2">
        ${(d.items || []).length ? (d.items || []).map((n) => `
          <div class="p-3 rounded-xl border ${n.is_read ? "bg-slate-900/40 border-slate-800" : "bg-indigo-500/10 border-indigo-500/40"} text-xs">
            <div class="flex items-center justify-between gap-2"><strong class="text-white">${escapeHtml(n.title)}</strong><span class="text-[9px] uppercase font-bold px-1.5 py-0.5 rounded bg-slate-800 text-indigo-400">${escapeHtml(n.category)}</span></div>
            <div class="text-slate-300 mt-1">${escapeHtml(n.message)}</div>
          </div>`).join("") : `<div class="text-xs text-slate-400 text-center py-8">All caught up — no alerts yet!</div>`}
      </div>
    </div>`;
};

// Boot Lumina Studio (Light theme + collapsed icon-rail sidebar by default)

state.referralsData = null;
state.tplTab = "gallery";
state.tplCategory = "all";

async function loadBillingReferrals() {
  try {
    const r = await fetch("/api/billing/referrals");
    if (r.ok) {
      state.referralsData = await r.json();
      if (state.view === "billing") render();
    }
  } catch {}
}

window.redeemPromoCode = async () => {
  const code = document.getElementById("promo-code-inp")?.value?.trim();
  if (!code) return;
  const r = await fetch("/api/billing/promo/redeem", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code }),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    alert(d.detail || "Promo redemption failed");
    return;
  }
  showToast(`Redeemed ${d.code}! Added +${Number(d.bonus_credits || 0).toLocaleString()} AI Credits!`, "success");
  await refreshWallet();
  await loadBillingReferrals();
  render();
};

const _STUDIO_TEMPLATES = [
  { id: "tpl_reel_kitchen", cat: "skit", title: "Viral Couple Kitchen Satire", badge: "9:16 Reel • 15s", credits: 36, tab: "skit", duration: 15, lang: "English", prompt: "Warm sunlit home kitchen, relatable playful couple banter while cooking breakfast with a deadpan comedic twist at the end, natural smartphone framing." },
  { id: "tpl_concert_fusion", cat: "concert", title: "Indoor Arena Fusion Concert", badge: "16:9 Concert • 30s", credits: 86, tab: "concert", duration: 30, lang: "Telugu", prompt: "Energetic indoor arena concert with male and female vocalists performing an electrifying Telugu-English rock-pop fusion duet under warm golden stage beams and cheering crowd." },
  { id: "tpl_doc_country", cat: "documentary", title: "BBC-Style Country Documentary", badge: "16:9 Doc • 60s", credits: 95, tab: "documentary", duration: 60, lang: "English", prompt: "Cinematic BBC Earth-style visual documentary exploring the hidden history, architecture, and modern innovation of Japan with sweeping aerial transitions." },
  { id: "tpl_ugc_skincare", cat: "ugc", title: "Product-in-Hand UGC Ad", badge: "9:16 UGC Ad • 15s", credits: 38, tab: "skit", duration: 15, lang: "English", prompt: "Authentic creator speaking directly to a static phone camera in a bright modern bedroom, holding up a minimalist skincare serum bottle, demonstrating the glow effect with genuine excitement." },
  { id: "tpl_webseries_ep", cat: "webseries", title: "Mystery Thriller Episode 1", badge: "16:9 Series • 45s", credits: 112, tab: "webseries", duration: 45, lang: "English", prompt: "Cinematic rainy night detective office, two partners uncover a mysterious encrypted drive that changes the entire case, moody 35mm film lighting." },
  { id: "tpl_pet_reel", cat: "skit", title: "Cozy Cat & Coffee Morning", badge: "9:16 Reel • 15s", credits: 35, tab: "skit", duration: 15, lang: "English", prompt: "Cozy sunlit apartment morning, a playful ginger cat curiously knocking over a spoon next to a steaming coffee mug while the owner reacts with amused disbelief." },
];

window.applyStudioTemplate = (tplId) => {
  const tpl = _STUDIO_TEMPLATES.find((x) => x.id === tplId);
  if (!tpl) return;
  state.createTab = tpl.tab;
  state.selectedLangs = [tpl.lang];
  state.selectedDuration = tpl.duration;
  state.selectedFormat = tpl.tab === "skit" ? "short" : "long";
  navigate("create", { createTab: tpl.tab });
  setTimeout(() => {
    const ta = document.getElementById("create-theme");
    if (ta) { ta.value = tpl.prompt; ta.dispatchEvent(new Event("input", { bubbles: true })); }
    showToast(`Template "${tpl.title}" loaded! Click Generate to start.`, "success");
  }, 150);
};

window.launchUgcProductAd = () => {
  const prod = document.getElementById("ugc-prod-name")?.value?.trim() || "Premium Product";
  const benefit = document.getElementById("ugc-benefit")?.value?.trim() || "solves everyday problems effortlessly";
  const tone = document.getElementById("ugc-tone")?.value || "Authentic Testimonial";
  const dur = Number(document.getElementById("ugc-dur")?.value || 15);
  const prompt = `Authentic 9:16 UGC product-in-hand commercial (${tone}) for "${prod}". Creator holds "${prod}" clearly in hand while speaking naturally to a static smartphone camera in a bright real-life home setting, demonstrating how it ${benefit}, ending with an enthusiastic genuine recommendation.`;
  state.createTab = "skit";
  state.selectedDuration = dur;
  state.selectedFormat = "short";
  navigate("create", { createTab: "skit" });
  setTimeout(() => {
    const ta = document.getElementById("create-theme");
    if (ta) { ta.value = prompt; ta.dispatchEvent(new Event("input", { bubbles: true })); }
    showToast(`UGC Product Ad for "${prod}" ready in New Production!`, "success");
  }, 150);
};

function renderTemplatesAndUgcView() {
  const tab = state.tplTab || "gallery";
  const cat = state.tplCategory || "all";
  const list = cat === "all" ? _STUDIO_TEMPLATES : _STUDIO_TEMPLATES.filter((t) => t.cat === cat);
  return `
    <div class="w-full space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 class="text-2xl font-extrabold text-white flex items-center gap-2.5"><i data-lucide="layout-grid" class="w-6 h-6 text-indigo-400"></i> Blueprint Templates &amp; UGC Product Ad Studio</h1>
          <p class="text-sm text-slate-400 mt-1">Launch proven high-performing video blueprints in 1 click, or build Product-in-Hand UGC ads for brands &amp; e-commerce.</p>
        </div>
        <div class="flex items-center gap-1.5 bg-slate-900 p-1 rounded-xl border border-slate-800">
          <button onclick="state.tplTab='gallery'; render();" class="px-3.5 py-1.5 rounded-lg text-xs font-bold ${tab === "gallery" ? "bg-indigo-600 text-white" : "text-slate-300"}">🧩 Template Gallery</button>
          <button onclick="state.tplTab='ugc'; render();" class="px-3.5 py-1.5 rounded-lg text-xs font-bold ${tab === "ugc" ? "bg-indigo-600 text-white" : "text-slate-300"}">🛍️ UGC Product-in-Hand Ad</button>
        </div>
      </div>

      ${tab === "gallery" ? `
        <div class="flex flex-wrap gap-1.5">
          ${[["all", "All Templates"], ["skit", "Reels / Skits"], ["concert", "Concerts"], ["documentary", "Documentaries"], ["ugc", "UGC Ads"], ["webseries", "Web Series"]].map(([k, lbl]) => `
            <button onclick="state.tplCategory='${k}'; render();" class="px-3 py-1 rounded-full text-xs font-bold ${cat === k ? "bg-indigo-600 text-white" : "bg-slate-900 border border-slate-700 text-slate-300"}">${lbl}</button>`).join("")}
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          ${list.map((t) => `
            <div class="glass rounded-2xl p-4 flex flex-col justify-between gap-3 border border-slate-800 hover:border-indigo-500/60 transition">
              <div class="space-y-2">
                <div class="flex items-center justify-between gap-2">
                  <span class="px-2 py-0.5 rounded-full bg-indigo-500/20 text-indigo-400 text-[10px] font-bold">${t.badge}</span>
                  <span class="px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400 text-[10px] font-bold">~${t.credits} AI Credits</span>
                </div>
                <div class="text-base font-extrabold text-white">${t.title}</div>
                <p class="text-xs text-slate-400 line-clamp-3">${t.prompt}</p>
              </div>
              <button onclick="applyStudioTemplate('${t.id}')" class="w-full py-2 rounded-xl lumina-grad text-white text-xs font-bold shadow cursor-pointer">✨ Use Template &rarr;</button>
            </div>`).join("")}
        </div>
      ` : `
        <div class="glass rounded-2xl p-5 max-w-3xl space-y-4">
          <div>
            <h2 class="text-base font-extrabold text-white">🛍️ Product-in-Hand UGC Commercial Builder</h2>
            <p class="text-xs text-slate-400">Turn any product + selling point into an authentic 9:16 creator testimonial reel with static smartphone framing and lip-sync.</p>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div><label class="text-[10px] uppercase font-bold text-slate-400">Product Name</label><input id="ugc-prod-name" placeholder="e.g. GlowDrop Vitamin C Serum" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white mt-1" /></div>
            <div><label class="text-[10px] uppercase font-bold text-slate-400">Ad Style / Hook</label>
              <select id="ugc-tone" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white mt-1">
                <option>Authentic Testimonial</option><option>Problem → Solution Hook</option><option>First-Impression Unboxing</option><option>Before &amp; After Demo</option>
              </select>
            </div>
            <div><label class="text-[10px] uppercase font-bold text-slate-400">Duration</label>
              <select id="ugc-dur" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white mt-1">
                <option value="15">15 sec (~38 AI Credits)</option><option value="30">30 sec (~68 AI Credits)</option>
              </select>
            </div>
            <div><label class="text-[10px] uppercase font-bold text-slate-400">Product Reference Photo (Optional)</label><input id="ugc-photo" type="file" accept="image/*" class="w-full text-xs text-slate-300 mt-1.5" /></div>
          </div>
          <div><label class="text-[10px] uppercase font-bold text-slate-400">Key Selling Point / Benefit</label><textarea id="ugc-benefit" rows="2" placeholder="e.g. brightens skin in 7 days without sticky residue" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white mt-1"></textarea></div>
          <button onclick="launchUgcProductAd()" class="px-5 py-2.5 rounded-xl lumina-grad text-white text-xs font-bold shadow cursor-pointer">🚀 Load UGC Ad into Studio &rarr;</button>
        </div>
      `}
    </div>`;
}

// ============================================================================
// AI CREDIT ESTIMATOR & PACK PLANNER (15s-2m x Genres x 720p/1080p/4K)

// Boot Lumina Studio (Light theme + collapsed icon-rail sidebar by default)
fetch("/api/presets").then((r) => r.ok ? r.json() : null).then((d) => {
  if (d && d.cultures) {
    state.culturePresets = d;
    if (state.view === "create") render();
  }
}).catch(() => {});
fetch("/api/me/access").then((r) => r.ok ? r.json() : null).then((a) => {
  if (a && a.role_code) {
    state.userAccess = a;
    if (a.selected_languages?.length && !a.selected_languages.includes(state.selectedLangs[0])) {
      state.selectedLangs = [a.selected_languages[0]];
    }
    renderAuthArea();
    if (state.view === "create" || state.view === "dashboard") render();
  }
}).catch(() => {});
applyTheme(localStorage.getItem("lumina_theme") || "light");
applySidebar(localStorage.getItem("lumina_sidebar_collapsed") !== "0");
initLocaleSelector();
navigate("dashboard");
refreshGpu();
refreshWallet();
refreshNotifications();
setInterval(refreshGpu, 15000);
setInterval(refreshWallet, 30000);
setInterval(refreshNotifications, 25000);
