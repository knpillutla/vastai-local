import { UI_LOCALES, detectUserLocale } from "/static/i18n.js";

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
  selectedDocMode: "city_tour",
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
  infraData: null,
  wfSearch: "",
  wfFilterStatus: "all",
  wfFilterType: "all",
  wfSceneFilter: "",
  wfSelectedStageIdx: 0,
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
  wfCastOpen: false,
  castingCharIdx: null,
  studioMode: localStorage.getItem("lumina_studio_mode") || "test",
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
  const m = Math.floor(s / 60);
  const r = s % 60;
  return m > 0 ? `${m}m ${r}s` : `${r}s`;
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
    box.innerHTML = `
      <div class="flex items-center gap-2.5 bg-slate-900 border border-slate-700/80 rounded-full pl-1.5 pr-3 py-1">
        <div class="w-7 h-7 rounded-full lumina-grad flex items-center justify-center text-xs font-bold text-white">${initials}</div>
        <div class="hidden lg:block leading-tight">
          <div class="text-xs font-semibold text-white">${user.name}</div>
          <div class="text-[10px] text-amber-400">${user.plan || "Pro Creator"}</div>
        </div>
        <button onclick="signOut()" title="${t("sign_out")}" class="text-slate-400 hover:text-rose-400 ml-1"><i data-lucide="log-out" class="w-3.5 h-3.5"></i></button>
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
    lbl.textContent = `${t("gpu_online")} (RTX 5090)`;
  } else {
    dot.className = "w-2 h-2 rounded-full bg-amber-500";
    lbl.textContent = t("gpu_offline");
  }
}

async function loadDashboard() {
  const [mRes, dRes] = await Promise.all([fetch("/api/meta"), fetch("/api/dashboard")]);
  state.meta = await mRes.json();
  state.dashboard = await dRes.json();
  renderAuthArea();
  render();
}

window.navigate = (view, opts = {}) => {
  state.view = view;
  if (opts.createTab) state.createTab = opts.createTab;
  if (opts.jobId) {
    state.activeJobId = opts.jobId;
    state.activeProductionId = null;
  }
  if (opts.prodId && view === "workflow") {
    state.activeProductionId = opts.prodId;
    state.activeJobId = null;
  }
  if (opts.prodId && view === "timeline") {
    state.timelineProdId = opts.prodId;
    loadTimeline(opts.prodId);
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
    pollWorkflow(true);
    state.workflowTimer = setInterval(() => pollWorkflow(false), 2500);
  }
  if (view === "status") {
    loadInfraStatus();
  }
  if (view === "references" || view === "create") {
    loadReferenceLibrary();
  }
  if (view === "dashboard") loadDashboard();
  else render();
};

function isAnyMediaPlaying() {
  return Array.from(document.querySelectorAll("audio, video")).some((el) => !el.paused && !el.ended);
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
      // Only re-render DOM when a stage/step/artifact actually changes (NEVER on elapsed_sec or log ticks!)
      if (state.view === "workflow") {
        const newlyCreatedProd = nextData.production_id && !(state.dashboard?.productions || []).some((p) => p.id === nextData.production_id);
        const justFinished = prevStatus === "running" && nextData.status !== "running";
        if (newlyCreatedProd || justFinished) {
          fetch("/api/dashboard").then((dr) => dr.ok ? dr.json() : null).then((dd) => {
            if (dd) { state.dashboard = dd; if (state.view === "workflow" && !isAnyMediaPlaying()) render(); }
          }).catch(() => {});
        }
        if (forceRender || (nextSig !== prevSig && !isAnyMediaPlaying())) {
          render();
        } else {
          // Update elapsed timer and live logs in-place with zero image/video flicker
          const elEl = document.getElementById("wf-elapsed");
          if (elEl) elEl.textContent = fmtSec(nextData.elapsed_sec);
          const cntEl = document.getElementById("wf-logs-tab-cnt");
          if (cntEl) cntEl.textContent = String((nextData.logs || []).length);
          const preEl = document.getElementById("wf-logs-pre");
          if (preEl) {
            preEl.textContent = (nextData.logs || ["No live logs for completed archived production."]).join("\n");
            preEl.scrollTop = preEl.scrollHeight;
          }
        }
      }
      // Pause background polling once the job is idle/completed so audio/video playback is 100% uninterrupted
      if (nextData.status !== "running" && state.workflowTimer) {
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
              ["skit", "laugh", "Viral Rom-Com Skit", "Snappy 24s Shorts Banter", "from-amber-500/20 to-orange-500/10"],
              ["music", "music", "Suno Music & Dance", "Lip & Beat-Synced LTX-2.5", "from-emerald-500/20 to-teal-500/10"],
              ["concert", "sparkles", "Psytrance Concert", "142 BPM Laser Festival", "from-pink-500/20 to-purple-500/10"],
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
        <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 xl:grid-cols-6 gap-3">
          ${d.productions.slice(0, 12).map((p) => `
            <div class="glass rounded-xl overflow-hidden flex flex-col glass-hover transition">
              <div onclick="navigate('workflow',{prodId:'${p.id}'})" title="Open Workflow: ${p.title}" class="relative h-28 bg-slate-900 overflow-hidden cursor-pointer group">
                ${p.thumbnail_url ? `<img src="${p.thumbnail_url}" class="w-full h-full object-cover group-hover:scale-105 transition duration-200" />` : `<div class="w-full h-full flex items-center justify-center text-slate-600"><i data-lucide="film" class="w-7 h-7"></i></div>`}
                <div class="absolute top-1.5 left-1.5 flex gap-1">
                  <span class="px-1.5 py-0.5 rounded text-[9px] font-bold uppercase bg-black/70 text-white backdrop-blur">${p.video_type}</span>
                  <span class="px-1.5 py-0.5 rounded text-[9px] font-bold uppercase ${p.status === "completed" ? "bg-emerald-500/90 text-slate-950" : p.status === "in_progress" ? "bg-indigo-500 text-white" : "bg-amber-500/90 text-slate-950"}">${p.status.replace("_", " ")}</span>
                </div>
                <button onclick="event.stopPropagation(); togglePublish('${p.id}', ${p.published})" class="absolute top-1.5 right-1.5 px-1.5 py-0.5 rounded text-[9px] font-bold ${p.published ? "bg-emerald-500 text-slate-950" : "bg-black/65 text-slate-300 hover:text-white"}">
                  ${p.published ? "Published ✓" : "Mark Published"}
                </button>
              </div>
              <div class="p-2.5 flex-1 flex flex-col justify-between">
                <div>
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
window.selectCreateTab = (tab) => { state.createTab = tab; render(); };
window.toggleLangChip = (lg) => {
  if (state.createTab === "documentary") {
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
window.setFormatChip = (f) => { state.selectedFormat = f; render(); };
window.setDurChip = (d) => { state.selectedDuration = d; render(); };
window.setDocMode = (m) => { state.selectedDocMode = m; render(); };
window.toggleAdvanced = () => { state.showAdvanced = !state.showAdvanced; render(); };
window.setStudioMode = (m) => {
  state.studioMode = m === "test" ? "test" : "prod";
  localStorage.setItem("lumina_studio_mode", state.studioMode);
  render();
};

window.submitCreateProduction = async () => {
  const tabMap = {
    documentary: { video_type: "documentary", style: "realistic", suno: true },
    webseries: { video_type: "skit", style: "realistic", suno: false },
    skit: { video_type: "skit", style: "realistic", suno: false },
    music: { video_type: "dance", style: "realistic", suno: true },
    concert: { video_type: "concert", style: "psytrance_concert", suno: true },
    devotional: { video_type: "devotional", style: "mythological_realism", suno: true },
  };
  const preset = tabMap[state.createTab] || tabMap.documentary;
  const val = (id) => (document.getElementById(id)?.value || "").trim();

  const payload = {
    video_type: val("adv-subtype") || preset.video_type,
    doc_mode: state.createTab === "documentary" ? state.selectedDocMode : "auto",
    theme: val("prod-theme"),
    webseries: state.createTab === "webseries" ? (val("prod-webseries") || "MySeries") : "",
    languages: state.selectedLangs,
    native_script: true,
    video_format: state.selectedFormat,
    resolution: val("adv-resolution") || "1080p",
    total_duration: state.selectedDuration,
    style: val("adv-style") || preset.style,
    continent: val("geo-continent"),
    region: val("geo-region"),
    country: val("geo-country"),
    city: val("geo-city"),
    days: document.getElementById("doc-days")?.value ? parseInt(document.getElementById("doc-days").value, 10) : null,
    itinerary_type: val("doc-itin-type"),
    suno: document.getElementById("adv-suno") ? document.getElementById("adv-suno").checked : preset.suno,
    suno_bgm: state.createTab === "skit" || state.createTab === "webseries" ? Boolean(document.getElementById("adv-suno")?.checked) : false,
    suno_tags: val("adv-suno-tags"),
    narrator: val("adv-narrator") || "auto",
    tts_narrator: val("adv-tts") || "edge",
    tts_dialogue: document.getElementById("create-tts-dialogue") ? document.getElementById("create-tts-dialogue").checked : null,
    studio_mode: state.studioMode || "prod",
    create_short: state.selectedFormat === "long" ? Boolean(document.getElementById("create-auto-short")?.checked ?? true) : false,
    character_mode: state.createCharMode,
    ref_character_ids: state.createCharMode === "reuse" ? state.createSelectedRefIds : [],
    image_backend: val("adv-img-be"),
    edit_backend_image: val("adv-edit-be") || "flux",
    map_style: val("adv-map-style") || "dark",
    map_overlay: val("adv-map-overlay") || "pip",
    upscale: val("adv-upscale") || "none",
  };

  const r = await fetch("/api/productions/create", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await r.json();
  if (data.ok) {
    navigate("workflow", { jobId: data.job_id });
  }
};

function renderCreate() {
  const tabs = [
    ["documentary", "globe-2", t("tab_documentary")],
    ["webseries", "users", t("tab_webseries")],
    ["skit", "laugh", t("tab_skit")],
    ["music", "music", t("tab_music")],
    ["concert", "sparkles", t("tab_concert")],
    ["devotional", "flame", t("tab_devotional")],
  ];
  const docModes = (state.meta?.doc_modes || ["city_tour", "encyclopedia", "wildlife", "culture_traditions", "city_tourism_guide"]).filter((m) => m !== "auto");
  const langs = state.meta?.languages || ["English", "Telugu", "Hindi", "Tamil", "Spanish", "French", "Japanese"];
  const seriesList = state.meta?.webseries || [];

  return `
    <div class="w-full space-y-4">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 class="text-2xl font-extrabold text-white">Create New Production</h1>
          <p class="text-sm text-slate-400 mt-1">Minimal inputs — Lumina auto-picks unique non-repeating themes, best image models, Foley, and voiceovers.</p>
        </div>
        <!-- 1-Click Test / Prod Mode Switch -->
        <div class="inline-flex items-center p-1 rounded-xl bg-slate-900/80 border border-slate-700/80 shrink-0">
          <button onclick="setStudioMode('test')" class="px-3 py-1.5 rounded-lg text-xs font-bold transition ${state.studioMode === "test" ? "bg-amber-500 text-slate-950 shadow" : "text-slate-400 hover:text-white"}">
            🧪 Test Mode <span class="font-normal opacity-80">(Z-Image • 720p)</span>
          </button>
          <button onclick="setStudioMode('prod')" class="px-3 py-1.5 rounded-lg text-xs font-bold transition ${state.studioMode === "prod" ? "lumina-grad text-white shadow" : "text-slate-400 hover:text-white"}">
            🚀 Prod Mode <span class="font-normal opacity-80">(Gemini • 1080p)</span>
          </button>
        </div>
      </div>

      <!-- Production Type Tabs -->
      <div class="flex flex-wrap gap-2">
        ${tabs.map(([id, icon, label]) => `
          <button onclick="selectCreateTab('${id}')" class="px-4 py-2.5 rounded-xl text-sm font-semibold flex items-center gap-2 border transition ${
            state.createTab === id ? "lumina-grad text-white border-transparent shadow-lg shadow-indigo-500/25" : "glass text-slate-300 hover:text-white border-slate-800"
          }">
            <i data-lucide="${icon}" class="w-4 h-4"></i> ${label}
          </button>`).join("")}
      </div>

      <!-- Minimal Visible Production Card -->
      <div class="glass rounded-2xl p-6 space-y-5">
        ${state.createTab === "documentary" ? `
          <div>
            <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-2">Documentary Format (25 Built-In Modes)</label>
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
              <input id="geo-continent" placeholder="e.g. Asia, Europe" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500" />
            </div>
            <div>
              <label class="text-xs text-slate-400 block mb-1">Region (optional)</label>
              <input id="geo-region" placeholder="e.g. South India" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500" />
            </div>
            <div>
              <label class="text-xs text-slate-400 block mb-1">Country (optional)</label>
              <input id="geo-country" placeholder="e.g. India, Japan" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500" />
            </div>
            <div>
              <label class="text-xs text-slate-400 block mb-1">City (optional)</label>
              <input id="geo-city" placeholder="e.g. Hyderabad, Ubud" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500" />
            </div>
          </div>
          ${state.selectedDocMode === "itinerary" ? `
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 p-3.5 rounded-xl bg-indigo-500/10 border border-indigo-500/30">
              <div>
                <label class="text-xs font-semibold text-indigo-400 block mb-1">Itinerary Length (Days)</label>
                <input id="doc-days" type="number" min="1" max="14" value="3" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white" />
              </div>
              <div>
                <label class="text-xs font-semibold text-indigo-400 block mb-1">Itinerary Vibe / Type</label>
                <select id="doc-itin-type" class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3 py-2 text-sm text-white">
                  ${(state.meta?.itinerary_types || ["classic", "spiritual", "relaxation", "tranquil_escapes", "romantic", "adventure", "family", "budget", "luxury", "foodie", "solo"]).map((it) => `<option value="${it}">${it.replace(/_/g, " ")}</option>`).join("")}
                </select>
              </div>
            </div>` : ""}
        ` : ""}

        ${state.createTab === "webseries" ? `
          <div>
            <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">Web Series Name (auto-picks existing cast &amp; assets)</label>
            <input id="prod-webseries" list="series-datalist" value="${state.createWebseriesName || ""}" oninput="onCreateWebseriesInput(this.value)" placeholder="Type new series name or pick existing..." class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-indigo-500" />
            <datalist id="series-datalist">${seriesList.map((s) => `<option value="${s}"></option>`).join("")}</datalist>
          </div>
        ` : ""}

        ${["webseries", "skit", "devotional", "music"].includes(state.createTab) ? (() => {
          const allRefs = state.refLibData?.items || [];
          const q = (state.createRefSearch || "").toLowerCase();
          const filteredRefs = allRefs.filter((it) =>
            !q ||
            it.name.toLowerCase().includes(q) ||
            (it.webseries || "").toLowerCase().includes(q) ||
            (it.tags || []).some((tg) => tg.toLowerCase().includes(q))
          );
          const autoCastCount = state.createTab === "webseries" && state.createWebseriesName
            ? allRefs.filter((it) => (it.webseries || "").toLowerCase() === state.createWebseriesName.trim().toLowerCase()).length
            : 0;
          return `
          <div class="p-3.5 rounded-2xl bg-slate-900/40 border border-slate-800 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex items-center gap-2">
                <span class="text-xs font-bold uppercase tracking-wider text-indigo-400">Cast &amp; Characters</span>
                ${autoCastCount > 0 ? `<span class="px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-500 text-[10px] font-bold">Auto-picked ${autoCastCount} cast for "${state.createWebseriesName}"</span>` : ""}
              </div>
              <div class="flex items-center gap-2">
                <button onclick="setCreateCharMode('create')" class="chip px-3 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.createCharMode === "create" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">✨ Create New Cast</button>
                <button onclick="setCreateCharMode('reuse')" class="chip px-3 py-1 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.createCharMode === "reuse" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">📚 Reuse from Library (${state.createSelectedRefIds.length})</button>
                <button onclick="navigate('references')" class="text-[11px] text-indigo-400 hover:underline font-semibold ml-1">Open Library &rarr;</button>
              </div>
            </div>
            <label class="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
              <input id="create-tts-dialogue" type="checkbox" ${["webseries", "skit"].includes(state.createTab) ? "checked" : ""} class="accent-indigo-500 w-3.5 h-3.5" />
              <span><strong>Studio Character Voice Lock</strong> — keep the exact same voice per character across all scenes &amp; episodes</span>
            </label>
            ${state.createCharMode === "reuse" ? `
              <div class="space-y-2.5 pt-1">
                <input value="${state.createRefSearch || ""}" oninput="setCreateRefSearch(this.value)" placeholder="Type-ahead search character name, webseries, or tags..." class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500" />
                ${filteredRefs.length ? `
                  <div class="grid grid-cols-3 sm:grid-cols-5 md:grid-cols-7 gap-2 max-h-48 overflow-y-auto pr-1">
                    ${filteredRefs.map((it) => {
                      const picked = state.createSelectedRefIds.includes(it.id);
                      return `
                        <button onclick="toggleCreateRefChar('${it.id}')" class="rounded-xl overflow-hidden border text-left transition ${picked ? "border-emerald-500 ring-2 ring-emerald-500/50 bg-emerald-500/10" : "border-slate-700/80 bg-slate-900/60 hover:border-indigo-400"}">
                          <div class="relative h-20 bg-slate-950">
                            <img src="${it.image_url}" class="w-full h-full object-cover" />
                            ${picked ? `<span class="absolute top-1 right-1 w-5 h-5 rounded-full bg-emerald-500 text-white text-[10px] font-bold flex items-center justify-center">✓</span>` : ""}
                          </div>
                          <div class="p-1.5">
                            <div class="text-[11px] font-bold text-white truncate">${it.name}</div>
                            <div class="text-[9px] text-slate-400 truncate">${it.webseries || (it.tags || []).slice(0, 2).join(", ") || "Character"}</div>
                          </div>
                        </button>`;
                    }).join("")}
                  </div>` : `<div class="text-xs text-slate-400 py-3 text-center">No matching characters in Reference Library yet. Upload or generate a cast first!</div>`}
              </div>` : ""}
          </div>`;
        })() : ""}

        <!-- Languages + Format + Duration (1-click chips) -->
        <div class="grid grid-cols-1 md:grid-cols-2 gap-5">
          <div>
            <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-2">
              Language ${state.createTab === "documentary" ? "(Select multiple for 1 GPU render -> multi-channel!)" : ""}
            </label>
            <div class="flex flex-wrap gap-1.5">
              ${langs.map((lg) => `
                <button onclick="toggleLangChip('${lg}')" class="chip px-3 py-1.5 rounded-lg text-xs font-medium border border-slate-700/80 ${state.selectedLangs.includes(lg) ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${lg}</button>`).join("")}
            </div>
          </div>
          <div class="space-y-3">
            <div>
              <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-2">Format</label>
              <div class="grid grid-cols-2 gap-2">
                <button onclick="setFormatChip('short')" class="chip py-2 rounded-xl text-xs font-semibold border border-slate-700/80 ${state.selectedFormat === "short" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">9:16 Shorts / Reels</button>
                <button onclick="setFormatChip('long')" class="chip py-2 rounded-xl text-xs font-semibold border border-slate-700/80 ${state.selectedFormat === "long" ? "chip-active" : "bg-slate-900/70 text-slate-300"}">16:9 YouTube Long</button>
              </div>
              ${state.selectedFormat === "long" ? `
                <label class="mt-2 flex items-center gap-2 text-[11px] text-indigo-400 font-semibold cursor-pointer">
                  <input id="create-auto-short" type="checkbox" checked class="accent-indigo-500 w-3.5 h-3.5" />
                  <span>Also auto-create 20s 9:16 Highlight Short after assembly ($0 extra GPU)</span>
                </label>` : ""}
            </div>
            <div>
              <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-2">Target Duration</label>
              <div class="flex gap-2">
                ${[24, 30, 45, 60, 90].map((d) => `
                  <button onclick="setDurChip(${d})" class="chip flex-1 py-1.5 rounded-lg text-xs font-semibold border border-slate-700/80 ${state.selectedDuration === d ? "chip-active" : "bg-slate-900/70 text-slate-300"}">${d}s</button>`).join("")}
              </div>
            </div>
          </div>
        </div>

        <!-- Optional Theme -->
        <div>
          <label class="text-xs font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">Theme / Focus <span class="text-slate-500 font-normal normal-case">(Optional — leave blank to auto-pick a fresh, non-repeating topic)</span></label>
          <textarea id="prod-theme" rows="2" placeholder="Leave blank for smart auto-pick, or describe your exact episode/topic..." class="w-full bg-slate-900 border border-slate-700/80 rounded-xl px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-indigo-500"></textarea>
        </div>

        <!-- Collapsed Advanced Settings Drawer -->
        <div class="border-t border-slate-800 pt-4">
          <button onclick="toggleAdvanced()" class="flex items-center justify-between w-full text-xs font-semibold text-slate-400 hover:text-white">
            <span class="flex items-center gap-2"><i data-lucide="sliders-horizontal" class="w-4 h-4"></i> ${t("advanced_settings")} (Image Model, Voice, Resolution, Suno BGM, 4K)</span>
            <i data-lucide="${state.showAdvanced ? "chevron-up" : "chevron-down"}" class="w-4 h-4"></i>
          </button>
          <div class="${state.showAdvanced ? "grid" : "hidden"} grid-cols-1 sm:grid-cols-3 gap-3 mt-4">
            <div>
              <label class="text-[11px] text-slate-400 block mb-1">Image Backend Override</label>
              <select id="adv-img-be" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-xs">
                <option value="">Smart Default (Gemini Docs / Z-Image Cast / FLUX Sets)</option>
                <option value="gemini">Gemini (Real-World Monuments)</option>
                <option value="flux">FLUX (Local RTX 5090)</option>
                <option value="zimage">Z-Image-Turbo (Local RTX 5090)</option>
                <option value="qwen">Qwen-Image-Edit (Local RTX 5090)</option>
              </select>
            </div>
            <div>
              <label class="text-[11px] text-slate-400 block mb-1">Edit Backend</label>
              <select id="adv-edit-be" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-xs">
                <option value="flux">FLUX (Default Local GPU)</option>
                <option value="qwen">Qwen-Image-Edit</option>
                <option value="gemini">Gemini</option>
              </select>
            </div>
            <div>
              <label class="text-[11px] text-slate-400 block mb-1">Visual Style</label>
              <select id="adv-style" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-xs">
                ${(state.meta?.styles || ["realistic"]).map((st) => `<option value="${st}">${st}</option>`).join("")}
              </select>
            </div>
            <div>
              <label class="text-[11px] text-slate-400 block mb-1">Resolution</label>
              <select id="adv-resolution" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-xs">
                <option value="1080p">1080p Native (Default)</option>
                <option value="720p">720p Fast Draft</option>
              </select>
            </div>
            <div>
              <label class="text-[11px] text-slate-400 block mb-1">Narrator Voice</label>
              <select id="adv-narrator" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-xs">
                <option value="auto">Auto (Most Natural per Language)</option>
                <option value="male">Male Neural Voice</option>
                <option value="female">Female Neural Voice</option>
              </select>
            </div>
            <div>
              <label class="text-[11px] text-slate-400 block mb-1">Map Overlay / Theme / Upscale</label>
              <div class="grid grid-cols-3 gap-1.5">
                <select id="adv-map-overlay" class="bg-slate-900 border border-slate-700 rounded-lg px-1.5 py-2 text-xs">
                  <option value="pip">PiP Map</option>
                  <option value="slide">Map Slides</option>
                  <option value="none">No Map</option>
                </select>
                <select id="adv-map-style" class="bg-slate-900 border border-slate-700 rounded-lg px-1.5 py-2 text-xs">
                  <option value="dark">Dark</option>
                  <option value="voyager">Street</option>
                </select>
                <select id="adv-upscale" class="bg-slate-900 border border-slate-700 rounded-lg px-1.5 py-2 text-xs">
                  <option value="none">1080p</option>
                  <option value="4k">4K</option>
                  <option value="both">Both</option>
                </select>
              </div>
            </div>
            <div class="sm:col-span-2">
              <label class="text-[11px] text-slate-400 block mb-1">Optional Suno Music Tags</label>
              <input id="adv-suno-tags" placeholder="e.g. 142 BPM psytrance, or warm documentary acoustic strings" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs" />
            </div>
            <div class="flex items-end pb-1">
              <label class="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                <input id="adv-suno" type="checkbox" ${["documentary", "music", "concert", "devotional"].includes(state.createTab) ? "checked" : ""} class="rounded bg-slate-900 border-slate-600 text-indigo-500" />
                Enable Suno Music / Pooled BGM
              </label>
            </div>
          </div>
        </div>

        <button onclick="submitCreateProduction()" class="w-full py-3.5 rounded-xl lumina-grad text-base font-bold text-white shadow-xl shadow-indigo-500/25 hover:opacity-95 transition flex items-center justify-center gap-2">
          <i data-lucide="sparkles" class="w-5 h-5"></i> ${t("create_btn")}
        </button>
      </div>
    </div>`;
}

// ============================================================================
// SCREEN 3: LIVE WORKFLOW TRACKER (Searchable Sidebar + Horizontal Stage Pipeline)
// ============================================================================
window.setWfSearch = (q) => { state.wfSearch = q.toLowerCase(); render(); };
window.setWfFilterStatus = (v) => { state.wfFilterStatus = v; render(); };
window.setWfFilterType = (v) => { state.wfFilterType = v; render(); };
window.setWfSceneFilter = (v) => { state.wfSceneFilter = v; render(); };
window.selectWfStage = (idx) => { state.wfSelectedStageIdx = idx; render(); };
window.setWfDetailTab = (tab) => { state.wfDetailTab = tab; render(); };
window.pickWfProd = (id) => {
  state.activeProductionId = id;
  state.activeJobId = null;
  state.wfSelectedStageIdx = 0;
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
  const modelNote = model ? ` using ${model}` : "";
  if (!confirm(`Regenerate only '${filename}'${modelNote} and update final assembly?`)) return;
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
window.stopActiveJob = async (jobId) => {
  await fetch(`/api/workflow/job/${encodeURIComponent(jobId)}/stop`, { method: "POST" });
  pollWorkflow();
};

window.deleteProduction = async (prodId, title = "") => {
  const label = title || prodId;
  const ok = await showConfirmModal({
    title: "Delete Production?",
    message: `Are you sure you want to permanently delete "${label}" and ALL of its artifacts (images, audio, scenes, maps, and final videos)?\n\nThis action cannot be undone.`,
    confirmText: "Delete Permanently",
    danger: true,
  });
  if (!ok) return;
  const r = await fetch(`/api/productions/${prodId}`, { method: "DELETE" });
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    showToast(d.detail || "Failed to delete production.", "error");
    return;
  }
  showToast(`Deleted "${label}"`, "success");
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
      <!-- Left Searchable Productions List (Type-ahead + Filters) -->
      <div class="lg:col-span-2 glass rounded-2xl p-3 flex flex-col gap-2.5 max-h-[88vh]">
        <div class="flex items-center justify-between">
          <div class="text-sm font-bold text-white">Productions</div>
          <span class="text-[11px] text-slate-400">${filteredProds.length} items</span>
        </div>
        <input value="${state.wfSearch}" oninput="setWfSearch(this.value)" placeholder="Type to search title, lang..." class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500" />
        <div class="grid grid-cols-2 gap-1.5">
          <select onchange="setWfFilterStatus(this.value)" class="bg-slate-900 border border-slate-700 rounded-lg px-2 py-1.5 text-[11px]">
            <option value="all" ${state.wfFilterStatus === "all" ? "selected" : ""}>All Status</option>
            <option value="in_progress" ${state.wfFilterStatus === "in_progress" ? "selected" : ""}>In Progress</option>
            <option value="completed" ${state.wfFilterStatus === "completed" ? "selected" : ""}>Completed</option>
            <option value="partial" ${state.wfFilterStatus === "partial" ? "selected" : ""}>Partial</option>
          </select>
          <select onchange="setWfFilterType(this.value)" class="bg-slate-900 border border-slate-700 rounded-lg px-2 py-1.5 text-[11px]">
            <option value="all" ${state.wfFilterType === "all" ? "selected" : ""}>All Types</option>
            <option value="documentary" ${state.wfFilterType === "documentary" ? "selected" : ""}>Documentary</option>
            <option value="skit" ${state.wfFilterType === "skit" ? "selected" : ""}>Skit</option>
            <option value="concert" ${state.wfFilterType === "concert" ? "selected" : ""}>Concert</option>
            <option value="dance" ${state.wfFilterType === "dance" ? "selected" : ""}>Dance</option>
          </select>
        </div>
        <div class="flex-1 overflow-y-auto space-y-2 pr-1">
          ${wf && wf.status === "running" && (!wf.production_id || !filteredProds.some((p) => p.id === wf.production_id)) ? `
            <div class="w-full p-2.5 rounded-xl border bg-indigo-500/10 border-indigo-500/60">
              <div class="flex items-start justify-between gap-1.5">
                <div class="text-xs font-bold text-white line-clamp-2">${wf.title}</div>
                <span class="px-1.5 py-0.5 rounded text-[9px] font-bold uppercase shrink-0 bg-indigo-500 text-white animate-pulse">RUNNING</span>
              </div>
              <div class="text-[10px] text-slate-400 mt-1">Initializing storyboard &amp; assets • ${wf.progress_pct || 0}%</div>
              <div class="h-1 rounded-full bg-slate-800 mt-1.5 overflow-hidden"><div class="h-full bg-indigo-500" style="width:${Math.max(5, wf.progress_pct || 0)}%"></div></div>
            </div>` : ""}
          ${filteredProds.length ? filteredProds.map((p) => {
            const pct = p.status === "completed" ? 100 : Math.round((p.rendered_scenes / Math.max(1, p.scene_count)) * 80);
            const active = wf?.production_id === p.id;
            return `
              <div class="w-full p-2.5 rounded-xl border transition flex items-start gap-2 ${active ? "bg-emerald-500/10 border-emerald-500/60" : "bg-slate-900/60 border-slate-800 hover:border-indigo-400/60"}">
                <button onclick="pickWfProd('${p.id}')" class="flex-1 text-left min-w-0">
                  <div class="flex items-start justify-between gap-1.5">
                    <div class="text-xs font-bold text-white line-clamp-2">${p.title}</div>
                    <span class="px-1.5 py-0.5 rounded text-[9px] font-bold uppercase shrink-0 ${p.status === "completed" ? "bg-emerald-500/20 text-emerald-500" : "bg-indigo-500/20 text-indigo-400"}">${p.status.replace("_", " ")}</span>
                  </div>
                  <div class="text-[10px] text-slate-400 mt-1">${p.languages.join(", ")} • ${p.rendered_scenes}/${p.scene_count} scenes • ${pct}%</div>
                  <div class="h-1 rounded-full bg-slate-800 mt-1.5 overflow-hidden"><div class="h-full bg-emerald-500" style="width:${pct}%"></div></div>
                </button>
                <button onclick="deleteProduction('${p.id}', '${String(p.title || p.id).replace(/'/g, "\\'")}')" title="Delete production" class="p-1 rounded-lg text-slate-500 hover:text-rose-500 hover:bg-rose-500/10 shrink-0 transition">
                  <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
                </button>
              </div>`;
          }).join("") : `<div class="text-xs text-slate-400 text-center py-6">No matching productions.</div>`}
        </div>
      </div>

      <!-- Right Horizontal Pipeline & Stage Inspector -->
      <div class="lg:col-span-10 space-y-3">
        ${!wf ? `<div class="glass rounded-2xl p-12 text-center text-slate-400">Select a production on the left or create a new one to inspect its live workflow.</div>` : `
          <!-- Header + Controls + Horizontal Pipeline Stepper -->
          <div class="glass rounded-2xl p-4 space-y-3">
            <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <div class="flex items-center gap-2.5">
                  <h1 class="text-lg font-extrabold text-white">${wf.title}</h1>
                  <span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold uppercase ${wf.status === "completed" ? "bg-emerald-500/20 text-emerald-500" : wf.status === "running" ? "bg-indigo-500/20 text-indigo-400" : "bg-slate-800 text-slate-400"}">${wf.status}</span>
                </div>
                <div class="text-xs text-slate-400 mt-1">
                  Workflow progress: <strong class="text-white">${doneStages} / ${activeStages} stages completed</strong> • Elapsed: <strong id="wf-elapsed" class="text-white">${fmtSec(wf.elapsed_sec)}</strong> • Est: <strong class="text-white">~${fmtSec(wf.expected_total_sec)}</strong>
                </div>
              </div>
              <div class="flex flex-wrap items-center gap-2">
                ${wf.status === "running" && wf.job_id ? `<button onclick="stopActiveJob('${wf.job_id}')" class="px-3 py-1.5 rounded-xl bg-rose-500/15 text-rose-500 border border-rose-500/30 text-xs font-bold">Stop</button>` : ""}
                ${wf.production_id && wf.status !== "running" ? `
                  <button onclick="resumeProduction('${wf.production_id}')" class="px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-xs font-bold text-white flex items-center gap-1.5"><i data-lucide="play" class="w-3.5 h-3.5"></i> Resume</button>
                  <button onclick="reassembleFinal('${wf.production_id}')" class="px-3 py-1.5 rounded-xl bg-indigo-600/90 hover:bg-indigo-500 text-xs font-bold text-white flex items-center gap-1.5"><i data-lucide="layers" class="w-3.5 h-3.5"></i> Reassemble Final</button>
                  <button onclick="restartProduction('${wf.production_id}')" class="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-200 flex items-center gap-1.5"><i data-lucide="rotate-ccw" class="w-3.5 h-3.5"></i> Restart</button>
                  <button onclick="navigate('timeline',{prodId:'${wf.production_id}'})" class="px-3.5 py-1.5 rounded-xl lumina-grad text-xs font-bold text-white flex items-center gap-1.5"><i data-lucide="scissors" class="w-3.5 h-3.5"></i> Timeline</button>
                  <button onclick="deleteProduction('${wf.production_id}', '${String(wf.title || wf.production_id).replace(/'/g, "\\'")}')" title="Delete production & all artifacts" class="px-3 py-1.5 rounded-xl bg-rose-500/15 hover:bg-rose-500/30 text-rose-500 border border-rose-500/30 text-xs font-bold flex items-center gap-1.5"><i data-lucide="trash-2" class="w-3.5 h-3.5"></i> Delete</button>
                ` : ""}
              </div>
            </div>

            <!-- Overall Progress Bar -->
            <div class="flex items-center gap-3">
              <div class="flex-1 h-2 rounded-full bg-slate-800 overflow-hidden"><div class="h-full bg-emerald-500 transition-all duration-500" style="width:${wf.progress_pct}%"></div></div>
              <span class="text-xs font-bold text-emerald-500">${wf.progress_pct}%</span>
            </div>

            <!-- Horizontal Connected Stage Cards (All 6 fit edge-to-edge without horizontal scroll) -->
            <div class="flex items-stretch gap-1.5 overflow-x-auto pb-0.5">
              ${stages.map((sg, idx) => `
                <button onclick="selectWfStage(${idx})" class="flex-1 min-w-[115px] p-2.5 rounded-xl border text-center flex flex-col items-center justify-between gap-1 transition ${stageCardClass(sg.status, idx === state.wfSelectedStageIdx)}">
                  <i data-lucide="${stageIcons[sg.id] || "layers"}" class="w-4 h-4"></i>
                  <div class="text-xs font-bold leading-tight">${sg.title}</div>
                  <div class="text-[10px] font-semibold capitalize">${sg.status.replace("_", " ")}</div>
                  <div class="text-[10px] opacity-75">${sg.artifact_count || 0} artifacts • ~${fmtSec(sg.expected_sec)}</div>
                </button>
                ${idx < stages.length - 1 ? `<div class="flex items-center text-slate-500 shrink-0"><i data-lucide="arrow-right" class="w-3.5 h-3.5"></i></div>` : ""}
              `).join("")}
            </div>
          </div>

          <!-- Stage Detail Inspector (Fixed Pipeline Above + Internal Vertical Scroll + Scene # Search) -->
          <div class="glass rounded-2xl p-4 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 pb-2.5">
              <div class="flex items-center gap-4 text-xs font-bold">
                <button onclick="setWfDetailTab('artifacts')" class="${state.wfDetailTab === "artifacts" ? "text-indigo-500 border-b-2 border-indigo-500 pb-1" : "text-slate-400 hover:text-white pb-1"}">Stage Details & Artifacts</button>
                <button onclick="setWfDetailTab('logs')" class="${state.wfDetailTab === "logs" ? "text-indigo-500 border-b-2 border-indigo-500 pb-1" : "text-slate-400 hover:text-white pb-1"}">Pipeline Logs (<span id="wf-logs-tab-cnt">${(wf.logs || []).length}</span>)</button>
              </div>
              <div class="flex items-center gap-2">
                ${["pre_production", "tts_narration", "visual_assets", "video_render"].includes(selStage?.id) && state.wfDetailTab === "artifacts" ? `
                  <div class="relative flex items-center">
                    <input value="${state.wfSceneFilter || ""}" oninput="setWfSceneFilter(this.value)" placeholder="Filter scene # (e.g. 3, 1-4, 2,5, or name)..." class="w-56 sm:w-64 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1 text-[11px] text-white focus:outline-none focus:border-indigo-500" />
                    ${state.wfSceneFilter ? `<button onclick="setWfSceneFilter('')" title="Clear scene filter" class="ml-1 px-1.5 py-0.5 rounded bg-slate-800 text-[10px] text-slate-300 hover:text-white">&times;</button>` : ""}
                  </div>` : ""}
                <span class="text-xs text-slate-400">${selStage ? selStage.title : ""}</span>
              </div>
            </div>

            <div class="max-h-[calc(100vh-310px)] overflow-y-auto pr-1 space-y-3">
            ${state.wfDetailTab === "logs" ? `
              <pre id="wf-logs-pre" class="text-[11px] bg-slate-950 text-slate-200 rounded-xl p-4 max-h-[55vh] overflow-y-auto font-mono whitespace-pre-wrap">${(wf.logs || ["No live logs for completed archived production."]).join("\n")}</pre>
            ` : `
              <!-- Step Pills for Selected Stage -->
              ${selStage ? `
                <div class="flex flex-wrap gap-2">
                  ${selStage.steps.map((st) => `
                    <span class="px-3 py-1.5 rounded-full text-xs font-semibold border ${
                      st.status === "completed" ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-500"
                      : st.status === "in_progress" ? "bg-indigo-500/15 border-indigo-400 text-indigo-400 animate-pulse"
                      : st.status === "skipped" ? "bg-slate-900 border-slate-800 text-slate-500 line-through"
                      : "bg-slate-900 border-slate-700 text-slate-400"
                    }">${st.status === "completed" ? "✓ " : st.status === "in_progress" ? "⟳ " : ""}${st.name}${st.expected_sec > 0 ? ` (~${fmtSec(st.expected_sec)})` : ""}</span>`).join("")}
                </div>` : ""}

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
                  <div class="text-xs font-bold text-white">Storyboard (${visScenes.length}/${wf.scenes_summary.length} Scenes) ${wf.thumbnail_hook ? `• Hook: "${wf.thumbnail_hook}"` : ""}</div>
                  <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-2">
                    ${visScenes.map((sc) => `
                      <div class="p-3 rounded-xl bg-slate-900/60 border border-slate-800 text-xs">
                        <div class="font-bold text-white">Scene ${sc.num}: ${sc.title} (${sc.duration}s)</div>
                        ${sc.narration ? `<div class="text-indigo-400 mt-1">"${sc.narration}"</div>` : ""}
                        <div class="text-slate-400 mt-1 line-clamp-2">${sc.prompt}</div>
                      </div>`).join("")}
                  </div>
                </div>`;
              })() : ""}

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
                        ${lockedCnt}/${castList.length} ${lockedCnt === castList.length ? "Cast Locked ✓" : "Needs Casting — Click to Generate 3 Looks"}${envItems.length ? ` • ${envItems.length} Set Plate` : ""}
                      </span>
                    </div>
                    <i data-lucide="${state.wfCastOpen ? "chevron-up" : "chevron-down"}" class="w-4 h-4 text-slate-400"></i>
                  </button>

                  ${state.wfCastOpen ? `
                    <div class="p-4 pt-2 border-t border-slate-800/70 space-y-4">
                      ${envItems.length ? `
                        <div class="rounded-xl border border-slate-800 bg-slate-900/40 p-3 space-y-2">
                          <div class="text-xs font-bold text-indigo-400">Environment Set Plate(s)</div>
                          <div class="grid grid-cols-2 sm:grid-cols-4 gap-3">
                            ${envItems.map(({ a, flatIdx }) => `
                              <div class="rounded-xl overflow-hidden border border-slate-800 hover:border-indigo-400 flex flex-col">
                                <button onclick="openLightbox(${flatIdx})" class="block w-full text-left"><img src="${a.url}" class="w-full h-32 object-cover cursor-zoom-in" /></button>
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
                                  <a href="${v.url}" target="_blank" title="Open full size">
                                    <img src="${v.url}" class="w-full h-40 object-cover cursor-zoom-in" />
                                  </a>
                                  <div class="p-2 flex items-center justify-between gap-2 bg-slate-900 border-t border-slate-800">
                                    <span class="text-[11px] font-bold text-slate-300">Variation ${v.var_num}</span>
                                    <button onclick="selectCastVariation('${wf.production_id}', ${ch.index}, '${escJs(ch.name)}', '${v.name}')" class="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[10px] font-bold">✓ Select This Look</button>
                                  </div>
                                </div>`).join("")}
                            </div>` : (ch.active_sheet ? `
                            <div class="flex items-center gap-3 text-xs text-slate-400">
                              <img src="${ch.active_sheet.url}" class="w-24 h-14 rounded-lg object-cover border border-emerald-500/40" />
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
                  if (art.kind === "video" && art.name.startsWith("final_story")) return [["", "↻ Reassemble"]];
                  if (art.kind === "video") return [["ltx-1080p", "🎬 1080p"], ["ltx-720p", "⚡ 720p"]];
                  if (art.kind === "audio" && art.name.includes("narration")) return [["edge-female", "🎙 Female"], ["edge-male", "🎙 Male"]];
                  if (art.kind === "audio") return [["sonic-v4-5", "🎵 v4.5"], ["sonic-v5", "🔥 v5"]];
                  return [];
                };
                const renderCard = (a, flatIdx, extraCls = "") => {
                  const pills = modelsForArtifact(a).map(([mId, mLbl]) =>
                    `<button onclick="regenerateArtifact('${wf.production_id}','${a.name}','${mId}')" title="Regenerate ${a.name} with ${mLbl}" class="px-1.5 py-0.5 rounded-md bg-slate-800 hover:bg-indigo-600 text-slate-300 hover:text-white text-[9px] font-semibold transition">${mLbl}</button>`
                  ).join("");
                  const footerBar = `<div class="p-2 bg-slate-900 border-t border-slate-800 space-y-1.5"><div class="text-[11px] font-semibold truncate text-white" title="${a.name}">${a.name}</div>${pills ? `<div class="flex flex-wrap gap-1">${pills}</div>` : ""}</div>`;
                  if (a.kind === "image") {
                    return `<div class="rounded-xl overflow-hidden border border-slate-800 hover:border-indigo-400 flex flex-col ${extraCls}"><button onclick="openLightbox(${flatIdx})" class="block w-full text-left"><img src="${a.url}" class="w-full h-36 object-cover cursor-zoom-in" /></button>${footerBar}</div>`;
                  }
                  if (a.kind === "audio") {
                    return `<div class="rounded-xl overflow-hidden border border-slate-800 bg-slate-900/60 flex flex-col ${extraCls}"><div class="p-2.5"><audio src="${a.url}" controls class="w-full h-8"></audio></div>${footerBar}</div>`;
                  }
                  if (a.kind === "video") {
                    return `<div class="rounded-xl overflow-hidden border border-slate-800 hover:border-indigo-400 bg-slate-900/60 flex flex-col relative ${extraCls}"><div class="relative"><video src="${a.url}" muted class="w-full h-36 bg-black object-cover cursor-pointer" onclick="openLightbox(${flatIdx})"></video><button onclick="openLightbox(${flatIdx})" title="Open Full Preview" class="absolute inset-0 flex items-center justify-center bg-black/25 hover:bg-black/40 transition"><span class="w-10 h-10 rounded-full bg-black/70 text-white flex items-center justify-center text-sm shadow-lg">&#9654;</span></button></div>${footerBar}</div>`;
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
                      return scNum !== null && allowed.has(Number(scNum));
                    }
                    return String(textBlob || "").toLowerCase().includes(raw);
                  };
                  const visibleGroups = groups.filter((g) => matchSceneFilter(g.sceneNum, `${g.label} ${g.items.map((x) => x.item.name).join(" ")}`));
                  const anyMulti = visibleGroups.some((g) => g.items.length > 1);
                  const outerGrid = anyMulti
                    ? "grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3 items-stretch"
                    : "grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-3 items-stretch";
                  return visibleGroups.length ? `
                    <div class="${outerGrid}">
                      ${visibleGroups.map((g) => {
                        const multi = g.items.length > 1;
                        const st = g.sceneNum ? (sceneStepStatus[g.sceneNum] || "not_started") : "completed";
                        const isRendering = g.items.length === 0 && (st === "in_progress" || (selStage.status === "in_progress" && g.sceneNum === (groups.find((x) => x.sceneNum && x.items.length === 0)?.sceneNum)));
                        const borderCls = isRendering ? "border-indigo-500 bg-indigo-500/5" : "border-indigo-400/40 bg-slate-900/15";
                        const placeholderHtml = isRendering
                          ? `<div class="rounded-xl border border-indigo-500/40 bg-indigo-500/10 h-48 flex flex-col items-center justify-center gap-2 text-center p-4">
                              <div class="w-8 h-8 rounded-full border-2 border-indigo-400 border-t-transparent animate-spin"></div>
                              <div class="text-xs font-bold text-indigo-400">Rendering in progress...</div>
                              <div class="text-[10px] text-slate-400">${selStage.id === "video_render" ? "LTX-2.5 1080p on RTX 5090" : "Generating scene keyframe"}</div>
                            </div>`
                          : `<div class="rounded-xl border border-dashed border-slate-700/70 bg-slate-900/30 h-48 flex flex-col items-center justify-center gap-1.5 text-center p-4">
                              <i data-lucide="${selStage.id === "video_render" ? "video" : "image"}" class="w-5 h-5 text-slate-500"></i>
                              <div class="text-xs font-semibold text-slate-400">Queued — Waiting</div>
                            </div>`;
                        return `
                          <fieldset class="rounded-2xl border ${borderCls} px-3 pb-3 pt-2 min-w-0">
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

window.searchTimelineProds = (q) => { state.timelineSearch = q.toLowerCase(); render(); };
window.pickTimelineProd = (id) => { state.timelineProdId = id; loadTimeline(id); };
window.selectTimelineClip = (idx) => { state.selectedClipIdx = idx; render(); };
window.moveClip = (idx, dir) => {
  const clips = state.timelineData?.clips;
  if (!clips) return;
  const nxt = idx + dir;
  if (nxt < 0 || nxt >= clips.length) return;
  [clips[idx], clips[nxt]] = [clips[nxt], clips[idx]];
  state.selectedClipIdx = nxt;
  render();
};
window.deleteClip = (idx) => {
  const clips = state.timelineData?.clips;
  if (!clips || clips.length <= 1) return;
  clips.splice(idx, 1);
  state.selectedClipIdx = Math.max(0, idx - 1);
  render();
};
window.updateClipProp = (prop, val) => {
  const c = state.timelineData?.clips?.[state.selectedClipIdx];
  if (c) c[prop] = parseFloat(val);
};

window.exportTimeline = async () => {
  if (!state.timelineData || state.exporting) return;
  state.exporting = true;
  render();
  try {
    const bgmFile = document.getElementById("tl-bgm-select")?.value || "";
    const bgmVol = parseFloat(document.getElementById("tl-bgm-vol")?.value || "0.15");
    const outName = document.getElementById("tl-out-name")?.value || "final_story_edited.mp4";
    const r = await fetch(`/api/timeline/${state.timelineData.id}/export`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clips: state.timelineData.clips, bgm_file: bgmFile, bgm_volume: bgmVol, output_name: outName }),
    });
    const res = await r.json();
    if (res.ok) {
      await loadTimeline(state.timelineData.id);
      alert(`Exported successfully: ${res.file}`);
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
  const narrs = (tl?.audio_tracks || []).filter((a) => a.kind === "narration");

  return `
    <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <!-- Left Production Search Sidebar -->
      <div class="lg:col-span-2 glass rounded-2xl p-3 flex flex-col gap-2.5 max-h-[88vh]">
        <div class="text-sm font-bold text-white flex items-center gap-2"><i data-lucide="folder-search" class="w-4 h-4 text-indigo-400"></i> Productions</div>
        <input value="${state.timelineSearch}" oninput="searchTimelineProds(this.value)" placeholder="${t("search_production")}" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500" />
        <div class="flex-1 overflow-y-auto space-y-1.5 pr-1">
          ${filtered.map((p) => `
            <button onclick="pickTimelineProd('${p.id}')" class="w-full text-left p-2.5 rounded-xl border transition flex items-center gap-2.5 ${state.timelineProdId === p.id ? "bg-indigo-600/25 border-indigo-400" : "bg-slate-900/60 border-slate-800 hover:border-slate-700"}">
              ${p.thumbnail_url ? `<img src="${p.thumbnail_url}" class="w-10 h-10 rounded-lg object-cover shrink-0" />` : `<div class="w-10 h-10 rounded-lg bg-slate-800 shrink-0"></div>`}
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
            <div class="md:col-span-7 glass rounded-2xl p-4 flex flex-col items-center justify-center bg-slate-950/70">
              <div class="w-full flex items-center justify-between mb-2">
                <span class="text-xs font-bold text-white">${tl.title} — ${selClip ? selClip.name : "Preview"}</span>
                <span class="text-[11px] text-slate-400">${tl.format.toUpperCase()} • ${fmtSec(tl.total_duration)}</span>
              </div>
              <video id="tl-player" src="${selClip ? selClip.url : (tl.finals[0]?.url || "")}" controls class="rounded-xl max-h-[360px] bg-black shadow-2xl"></video>
            </div>

            <!-- Clip & Export Inspector -->
            <div class="md:col-span-5 glass rounded-2xl p-4 space-y-4">
              <div class="text-xs font-bold uppercase tracking-wider text-indigo-300">Clip Inspector</div>
              ${selClip ? `
                <div class="space-y-3 text-xs">
                  <div class="font-semibold text-white truncate">${selClip.name}</div>
                  <div class="grid grid-cols-2 gap-2">
                    <div>
                      <label class="text-slate-400 block mb-1">Trim Start (s)</label>
                      <input type="number" step="0.1" min="0" max="${selClip.duration}" value="${selClip.trim_start}" onchange="updateClipProp('trim_start', this.value)" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5" />
                    </div>
                    <div>
                      <label class="text-slate-400 block mb-1">Trim End (s)</label>
                      <input type="number" step="0.1" min="0.2" max="${selClip.duration}" value="${selClip.trim_end}" onchange="updateClipProp('trim_end', this.value)" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5" />
                    </div>
                  </div>
                  <div class="grid grid-cols-2 gap-2">
                    <div>
                      <label class="text-slate-400 block mb-1">Speed (0.5x – 2.0x)</label>
                      <input type="number" step="0.05" min="0.5" max="2.0" value="${selClip.speed}" onchange="updateClipProp('speed', this.value)" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5" />
                    </div>
                    <div>
                      <label class="text-slate-400 block mb-1">Clip Volume (0 – 2)</label>
                      <input type="number" step="0.1" min="0" max="2" value="${selClip.volume}" onchange="updateClipProp('volume', this.value)" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5" />
                    </div>
                  </div>
                  <div class="flex gap-2">
                    <button onclick="moveClip(${state.selectedClipIdx}, -1)" class="flex-1 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 font-semibold">&larr; Move Left</button>
                    <button onclick="moveClip(${state.selectedClipIdx}, 1)" class="flex-1 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 font-semibold">Move Right &rarr;</button>
                    <button onclick="deleteClip(${state.selectedClipIdx})" class="px-3 py-1.5 rounded-lg bg-rose-500/20 text-rose-300 hover:bg-rose-500/30 font-semibold"><i data-lucide="trash-2" class="w-3.5 h-3.5"></i></button>
                  </div>
                </div>` : ""}

              <div class="border-t border-slate-800 pt-3 space-y-2.5 text-xs">
                <div class="font-bold uppercase tracking-wider text-amber-300">Audio & Export</div>
                <div class="grid grid-cols-2 gap-2">
                  <div>
                    <label class="text-slate-400 block mb-1">BGM Track</label>
                    <select id="tl-bgm-select" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2 py-1.5">
                      <option value="">No Extra BGM</option>
                      ${bgms.map((b) => `<option value="${b.name}" selected>${b.name}</option>`).join("")}
                    </select>
                  </div>
                  <div>
                    <label class="text-slate-400 block mb-1">BGM Volume</label>
                    <input id="tl-bgm-vol" type="range" min="0" max="0.5" step="0.02" value="0.15" class="w-full accent-indigo-500 mt-1.5" />
                  </div>
                </div>
                <input id="tl-out-name" value="final_story_edited.mp4" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5" />
                <button onclick="exportTimeline()" ${state.exporting ? "disabled" : ""} class="w-full py-2.5 rounded-xl lumina-grad font-bold text-white shadow-lg flex items-center justify-center gap-2">
                  <i data-lucide="download" class="w-4 h-4"></i> ${state.exporting ? "Exporting MP4..." : t("export_mp4")}
                </button>
              </div>
            </div>
          </div>

          <!-- Multi-Track Visual Timeline -->
          <div class="glass rounded-2xl p-4 space-y-3">
            <div class="flex items-center justify-between">
              <span class="text-xs font-bold uppercase tracking-wider text-slate-400">Multi-Track Timeline</span>
              <span class="text-xs text-slate-400">${tl.clips.length} video/map clips • ${narrs.length} narration tracks • ${bgms.length} BGM tracks</span>
            </div>

            <!-- Track 1: Video & Animated GPS Map Clips -->
            <div class="space-y-1">
              <div class="text-[10px] font-bold uppercase text-indigo-300">Track 1 — Video & GPS Maps</div>
              <div class="flex gap-2 overflow-x-auto pb-2">
                ${tl.clips.map((c, idx) => `
                  <button onclick="selectTimelineClip(${idx})" class="shrink-0 text-left px-3 py-2.5 rounded-xl border transition min-w-[140px] ${
                    idx === state.selectedClipIdx
                      ? "bg-indigo-600/30 border-indigo-400 text-white"
                      : c.kind === "map"
                        ? "bg-amber-500/15 border-amber-500/40 text-amber-200"
                        : "bg-slate-900 border-slate-700/80 text-slate-200"
                  }">
                    <div class="text-[10px] uppercase font-bold opacity-75">${c.kind === "map" ? "GPS Map" : `Clip ${idx + 1}`}</div>
                    <div class="text-xs font-semibold truncate max-w-[150px]">${c.name}</div>
                    <div class="text-[10px] opacity-70 mt-0.5">${(c.trim_end - c.trim_start).toFixed(1)}s • ${c.speed}x</div>
                  </button>`).join("")}
              </div>
            </div>

            <!-- Track 2: Narration Audio -->
            ${narrs.length ? `
              <div class="space-y-1">
                <div class="text-[10px] font-bold uppercase text-emerald-300">Track 2 — Studio Edge-TTS Narration</div>
                <div class="flex gap-2 overflow-x-auto pb-1">
                  ${narrs.map((n) => `<div class="shrink-0 px-3 py-1.5 rounded-lg bg-emerald-500/15 border border-emerald-500/30 text-[11px] text-emerald-200">${n.name} (${n.duration}s)</div>`).join("")}
                </div>
              </div>` : ""}

            <!-- Track 3: Suno BGM -->
            ${bgms.length ? `
              <div class="space-y-1">
                <div class="text-[10px] font-bold uppercase text-violet-300">Track 3 — Suno Music / BGM</div>
                <div class="flex gap-2">
                  ${bgms.map((b) => `<div class="px-3 py-1.5 rounded-lg bg-violet-500/15 border border-violet-500/30 text-[11px] text-violet-200 flex items-center gap-2"><i data-lucide="music" class="w-3.5 h-3.5"></i> ${b.name} (${b.duration}s)</div>`).join("")}
                </div>
              </div>` : ""}
          </div>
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
  alert(`Credentials '${file.name}' uploaded! Now click 'Authorize YouTube' to sign in.`);
};

window.authorizeYouTubeChannel = async (channelId) => {
  const r = await fetch(`/api/channels/${encodeURIComponent(channelId)}/authorize`, { method: "POST" });
  const d = await r.json();
  if (!r.ok) {
    alert(d.detail || "Could not start YouTube OAuth flow.");
    return;
  }
  alert(d.message || "Google OAuth window opened in your browser. Complete sign-in to connect your YouTube channel.");
  // Poll until authorized or error (up to 2 minutes)
  let tries = 0;
  const iv = setInterval(async () => {
    tries += 1;
    const sr = await fetch(`/api/channels/${encodeURIComponent(channelId)}/auth-status`);
    if (sr.ok) {
      const st = await sr.json();
      if (st.oauth_authorized || st.state === "authorized") {
        clearInterval(iv);
        await loadDashboard();
      } else if (st.state === "error") {
        clearInterval(iv);
        alert(`YouTube OAuth failed: ${st.error}`);
      }
    }
    if (tries >= 40) clearInterval(iv);
  }, 3000);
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
    if (confirm("Credentials uploaded! Open Google OAuth now to authorize this YouTube channel?")) {
      authorizeYouTubeChannel(created.channel.id);
    }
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
              <button onclick="openRefLightbox(${idx})" class="block w-full text-left relative group">
                <img src="${it.image_url}" class="w-full h-36 object-cover cursor-zoom-in group-hover:scale-105 transition duration-200" />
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

function render() {
  const root = document.getElementById("app-root");
  if (!state.dashboard || state.dashboard.auth_required || !state.dashboard.user) {
    root.innerHTML = renderSignInGate();
    lucide.createIcons();
    return;
  }
  if (state.view === "dashboard") root.innerHTML = renderDashboard();
  else if (state.view === "create") root.innerHTML = renderCreate();
  else if (state.view === "workflow") root.innerHTML = renderWorkflow();
  else if (state.view === "timeline") root.innerHTML = renderTimeline();
  else if (state.view === "references") root.innerHTML = renderReferences();
  else if (state.view === "channels") root.innerHTML = renderChannels();
  else if (state.view === "status") root.innerHTML = renderStatus();
  lucide.createIcons();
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

  const mSel = document.getElementById("lb-model");
  let opts = [["", "Same Model"]];
  if (item.kind === "image") opts = [["", "Same Model"], ["gemini", "Gemini (Real Monuments)"], ["flux", "FLUX (Local GPU)"], ["zimage", "Z-Image (Local GPU)"], ["qwen", "Qwen (Local GPU)"]];
  else if (item.kind === "video" && (item.name.startsWith("map_") || item.name.includes("_pip"))) opts = [["", "Same Map Theme"], ["dark", "Dark Map"], ["voyager", "Street Map"]];
  else if (item.kind === "video") opts = [["", "Same Model"], ["ltx-1080p", "LTX-2.5 1080p"], ["ltx-720p", "LTX-2.5 720p"]];
  else if (item.kind === "audio" && item.name.includes("narration")) opts = [["", "Same Voice"], ["edge-female", "Edge-TTS Female"], ["edge-male", "Edge-TTS Male"]];
  else if (item.kind === "audio") opts = [["", "Same Model"], ["sonic-v4-5", "Suno v4.5"], ["sonic-v5", "Suno v5"]];
  mSel.innerHTML = opts.map(([v, l]) => `<option value="${v}">${l}</option>`).join("");

  const host = document.getElementById("lb-media-host");
  const bust = item.url.includes("?") ? `&v=${Date.now()}` : `?v=${Date.now()}`;
  const mediaUrl = `${item.url}${bust}`;
  if (item.kind === "image") {
    host.innerHTML = `<img id="lb-active-media" src="${mediaUrl}" class="max-h-[68vh] max-w-full rounded-xl object-contain shadow-2xl" />`;
  } else if (item.kind === "video") {
    host.innerHTML = `<video id="lb-active-media" src="${mediaUrl}" controls autoplay playsinline preload="auto" class="max-h-[68vh] max-w-full rounded-xl shadow-2xl bg-black"></video>`;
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
  const el = document.getElementById("lb-active-media");
  if (el && el.requestFullscreen) el.requestFullscreen();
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

document.addEventListener("keydown", (e) => {
  const modal = document.getElementById("lightbox-modal");
  if (!modal || modal.classList.contains("hidden")) return;
  if (e.target && ["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName)) return;
  if (e.key === "ArrowLeft") lightboxStep(-1);
  else if (e.key === "ArrowRight") lightboxStep(1);
  else if (e.key === "Escape") closeLightbox();
});

// Boot Lumina Studio (Light theme + collapsed icon-rail sidebar by default)
applyTheme(localStorage.getItem("lumina_theme") || "light");
applySidebar(localStorage.getItem("lumina_sidebar_collapsed") !== "0");
initLocaleSelector();
navigate("dashboard");
refreshGpu();
setInterval(refreshGpu, 15000);
