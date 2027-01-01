(() => {
  const $ = (id) => document.getElementById(id);

  const API_BASE = String(window.CAPTION_DA_API_BASE || "").replace(/\/+$/, "");
  function apiUrl(path) {
    if (!path) return "";
    if (/^https?:\/\//i.test(path)) return path;
    return `${API_BASE}${path.startsWith("/") ? "" : "/"}${path}`;
  }

  const defaultStyle = {
    template: "punch",
    animation: "pop",
    highlight: "color",
    font_id: "Poppins-ExtraBold.ttf",
    size: 58,
    x_pos: 50,
    y_pos: 74,
    words_per_line: 3,
    stroke: 6,
    glow: 0,
    text_color: "#FFFFFF",
    active_color: "#B6FF2E",
    bg_color: "#111111",
    uppercase: true,
    shadow: true,
    green_screen: false,
    green_color: "#00FF00",
  };

  const defaultEnhance = {
    enabled: false,
    clarity: 0.65,
    denoise: 0.40,
    contrast: 1.10,
    saturation: 1.15,
    brightness: 0.02,
    smooth: true,
    upscale_4k: true,
  };

  function escHtml(s) {
    return String(s ?? "").replace(/[&<>"']/g, (ch) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
    ));
  }

  const state = {
    page: "home",
    projectId: null,
    projects: [],
    media: null,
    aspect: "9:16",
    words: [],
    cuts: [],
    style: { ...defaultStyle, ...loadPrefs() },
    enhance: { ...defaultEnhance },
    enhancedUrl: null,
    fonts: [],
    languages: [],
    history: [],
    future: [],
    exportRes: "1080p",
    exportFps: 60,
    trimStyle: "natural",
    activeTab: "captions",
    language: "tanglish",
    rafId: null,
    safeZone: false,
    draggingTl: false,
    draggingCap: false,
    dragStartOffset: { x: 0, y: 0 },
    draggingCmp: false,
    cmpPct: 50,
    loadedFonts: new Set(),
    activeWordIdx: -1,
    activeGroupRef: null,
    editingGroup: null,
    editingWordIds: null,
    editingNewSpan: null,
    selectedBlockKey: null,
    saveTimer: null,
    groupsDirty: true,
    groupsCache: [],
    groupsCacheWpl: -1,
    renderDirty: true,
    lastDrawKey: "",
    styleVer: 0,
  };

  function markWordsDirty() {
    state.groupsDirty = true;
    state.renderDirty = true;
  }

  function loadPrefs() {
    try { return JSON.parse(localStorage.getItem("caption_da_style") || "{}"); } catch { return {}; }
  }
  function savePrefs() {
    state.styleVer += 1;
    state.renderDirty = true;
    try { localStorage.setItem("caption_da_style", JSON.stringify(state.style)); } catch {}
    scheduleSessionSave();
  }

  function buildSessionSnapshot() {
    if (!state.media) return null;
    return {
      media_id: state.media.id,
      page: state.page,
      aspect: state.aspect,
      words: state.words,
      cuts: state.cuts,
      style: state.style,
      enhance: state.enhance,
      trimStyle: state.trimStyle,
      activeTab: state.activeTab,
      language: state.language,
      currentTime: Number(document.getElementById("mediaEl")?.currentTime || 0),
    };
  }
  function flushLocal() {
    const s = buildSessionSnapshot();
    if (!s) return;
    try { localStorage.setItem("caption_da_session", JSON.stringify(s)); } catch {}
  }
  function scheduleSessionSave(immediate = false) {
    flushLocal();
    if (state.saveTimer) clearTimeout(state.saveTimer);
    const send = () => {
      const s = buildSessionSnapshot();
      if (!s || !state.projectId) return;
      fetch(apiUrl(`/api/projects/${encodeURIComponent(state.projectId)}`), {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(s),
      }).catch(() => {});
    };
    if (immediate) send();
    else state.saveTimer = setTimeout(send, 350);
  }
  window.addEventListener("beforeunload", flushLocal);

  function toast(msg, kind = "info") {
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    $("toastWrap").appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0"; el.style.transition = "opacity 0.2s";
      setTimeout(() => el.remove(), 220);
    }, 2400);
  }

  function fmtTime(sec) {
    const s = Math.max(0, Number(sec || 0));
    const m = Math.floor(s / 60);
    const rem = s - m * 60;
    return `${m}:${rem < 10 ? "0" : ""}${rem.toFixed(1)}`;
  }

  // Page Navigation (Home / Edit / Enhance / Export)
  function goPage(page, persist = true) {
    if (!state.media && page !== "home") {
      toast("Upload a video first", "err");
      page = "home";
    }
    state.page = page;
    document.querySelectorAll(".nav-pill").forEach((b) => b.classList.toggle("active", b.dataset.page === page));
    document.querySelectorAll(".page").forEach((p) => p.classList.toggle("active", p.id === `page-${page}`));
    const showTools = Boolean(state.media) && page === "edit";
    $("aspectGroup").classList.toggle("hidden", !showTools);
    $("undoBtn").classList.toggle("hidden", !showTools);
    $("redoBtn").classList.toggle("hidden", !showTools);
    $("newBtn").classList.toggle("hidden", !state.media);
    if (page === "home") loadProjects();
    if (page === "edit") {
      setTimeout(() => { resizeCanvas(); renderWaveform(); }, 40);
    }
    if (page === "enhance" && state.media) syncCompareVideos();
    if (page === "export" && state.media) {
      $("expFileName").textContent = state.media.name;
      $("expEnhanceToggle").classList.toggle("active", Boolean(state.enhance.enabled));
      $("expGsToggle").classList.toggle("active", Boolean(state.style.green_screen));
    }
    if (persist) scheduleSessionSave();
  }
  document.querySelectorAll(".nav-pill").forEach((b) => b.addEventListener("click", () => goPage(b.dataset.page)));
  $("brandHomeBtn").addEventListener("click", () => goPage("home"));
  $("newProjectBtn").addEventListener("click", (e) => {
    e.stopPropagation();
    $("mediaInput").click();
  });

  async function loadProjects() {
    try {
      const r = await fetch(apiUrl("/api/projects"));
      if (!r.ok) return;
      const d = await r.json();
      state.projects = d.projects || [];
      renderProjects();
    } catch {}
  }

  function renderProjects() {
    const wrap = $("projectsWrap");
    const grid = $("projectsGrid");
    const count = $("projCount");
    if (!wrap || !grid) return;
    count.textContent = String(state.projects.length);
    wrap.classList.toggle("hidden", state.projects.length === 0);
    grid.innerHTML = "";
    state.projects.forEach((p) => {
      const card = document.createElement("div");
      card.className = `proj-card ${p.id === state.projectId ? "active" : ""}`;
      const safeName = escHtml(p.name || "Project");
      card.innerHTML = `
        <div class="proj-top">
          <span class="proj-name" title="${safeName}">${safeName}</span>
          <button type="button" class="proj-del" title="Delete project">✕</button>
        </div>
        <div class="proj-meta">
          <span class="proj-badge">${escHtml(p.aspect || "9:16")}</span>
          <span>${fmtTime(p.duration)}</span>
          <span>${p.words_count || 0}w</span>
        </div>
      `;
      card.addEventListener("click", () => openProject(p.id));
      card.querySelector(".proj-del").addEventListener("click", async (e) => {
        e.stopPropagation();
        if (!confirm(`Delete "${p.name}"?`)) return;
        await deleteProject(p.id);
      });
      grid.appendChild(card);
    });
  }

  async function openProject(pid) {
    try {
      const r = await fetch(apiUrl(`/api/projects/${encodeURIComponent(pid)}`));
      if (!r.ok) throw new Error("Project not found");
      const data = await r.json();
      const proj = data.project;
      state.projectId = proj.id;
      state.media = data.media;
      state.words = Array.isArray(proj.words) ? proj.words : [];
      state.cuts = Array.isArray(proj.cuts) ? proj.cuts : [];
      markWordsDirty();
      state.aspect = proj.aspect || (data.media.has_video && data.media.width > data.media.height ? "16:9" : "9:16");
      state.trimStyle = proj.trimStyle || "natural";
      state.language = proj.language || "tanglish";
      state.activeTab = proj.activeTab || "captions";
      state.enhancedUrl = null;
      if (proj.style && typeof proj.style === "object") state.style = { ...defaultStyle, ...proj.style };
      if (proj.enhance && typeof proj.enhance === "object") state.enhance = { ...defaultEnhance, ...proj.enhance };
      if ($("langSelect").options.length) $("langSelect").value = state.language;
      renderFontGrid();
      syncEnhanceUI();
      mountMedia(true, Number(proj.currentTime || 0));
      switchTab(state.activeTab, false);
      goPage("edit", false);
      renderProjects();
    } catch (err) { toast(err.message, "err"); }
  }

  async function deleteProject(pid) {
    try {
      const r = await fetch(apiUrl(`/api/projects/${encodeURIComponent(pid)}`), { method: "DELETE" });
      if (!r.ok) throw new Error("Delete failed");
      if (state.projectId === pid) {
        state.projectId = null;
        state.media = null;
        state.words = [];
        state.cuts = [];
        markWordsDirty();
        $("mediaEl").removeAttribute("src");
        $("newBtn").classList.add("hidden");
      }
      await loadProjects();
      toast("Project deleted");
    } catch (err) { toast(err.message, "err"); }
  }

  // Undo / Redo
  function pushUndo() {
    state.history.push(JSON.stringify({ words: state.words, cuts: state.cuts }));
    if (state.history.length > 40) state.history.shift();
    state.future = [];
    syncUndoBtns();
  }
  function syncUndoBtns() {
    $("undoBtn").disabled = state.history.length === 0;
    $("redoBtn").disabled = state.future.length === 0;
  }
  function undo() {
    if (!state.history.length) return;
    state.future.push(JSON.stringify({ words: state.words, cuts: state.cuts }));
    const snap = JSON.parse(state.history.pop());
    state.words = snap.words || []; state.cuts = snap.cuts || [];
    markWordsDirty();
    syncUndoBtns(); renderWordList(); renderCutList(); renderTimeline(); scheduleSessionSave();
  }
  function redo() {
    if (!state.future.length) return;
    state.history.push(JSON.stringify({ words: state.words, cuts: state.cuts }));
    const snap = JSON.parse(state.future.pop());
    state.words = snap.words || []; state.cuts = snap.cuts || [];
    markWordsDirty();
    syncUndoBtns(); renderWordList(); renderCutList(); renderTimeline(); scheduleSessionSave();
  }

  // Fonts (bold-safe variable fonts)
  async function registerFont(f) {
    if (!f || !f.url || state.loadedFonts.has(f.id)) return;
    const fam = `cd_${f.id.replace(/[^a-zA-Z0-9]/g, "_")}`;
    f.family = fam;
    try {
      const ff = new FontFace(fam, `url(${apiUrl(f.url)})`, { weight: "100 900" });
      await ff.load();
      document.fonts.add(ff);
      state.loadedFonts.add(f.id);
      state.styleVer += 1;
      state.renderDirty = true;
      renderFontGrid();
    } catch { f.family = "Poppins"; }
  }
  function renderFontGrid() {
    const grid = $("fontGrid");
    if (!grid) return;
    grid.innerHTML = "";
    state.fonts.forEach((f) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `font-card ${state.style.font_id === f.id ? "active" : ""}`;
      btn.textContent = f.label;
      if (f.family) {
        btn.style.fontFamily = `"${f.family}", "Poppins", sans-serif`;
        btn.style.fontWeight = String(f.weight || 700);
      }
      btn.addEventListener("click", () => {
        state.style.font_id = f.id;
        registerFont(f);
        renderFontGrid();
        savePrefs();
      });
      grid.appendChild(btn);
    });
  }

  function populateMeta(data) {
    state.languages = data.languages || [];
    state.fonts = data.fonts || [];
    const langSel = $("langSelect");
    langSel.innerHTML = state.languages.map((l) => `<option value="${l.id}">${l.label}</option>`).join("");
    langSel.value = state.language || "tanglish";
    if (!state.fonts.some((f) => f.id === state.style.font_id) && state.fonts.length) {
      state.style.font_id = state.fonts[0].id;
    }
    renderFontGrid();
    state.fonts.forEach(registerFont);
  }
  $("langSelect").addEventListener("change", (e) => { state.language = e.target.value; scheduleSessionSave(); });

  async function restoreSession() {
    await loadProjects();
    try {
      const r = await fetch(apiUrl("/api/session"));
      if (!r.ok) return;
      const data = await r.json();
      if (!data.media || !data.session) return;
      const sess = data.session;
      state.projectId = sess.id || null;
      state.media = data.media;
      state.words = Array.isArray(sess.words) ? sess.words : [];
      state.cuts = Array.isArray(sess.cuts) ? sess.cuts : [];
      markWordsDirty();
      state.aspect = sess.aspect || (data.media.has_video && data.media.width > data.media.height ? "16:9" : "9:16");
      state.trimStyle = sess.trimStyle || "natural";
      state.language = sess.language || "tanglish";
      state.activeTab = sess.activeTab || "captions";
      if (sess.style && typeof sess.style === "object") state.style = { ...defaultStyle, ...sess.style };
      if (sess.enhance && typeof sess.enhance === "object") state.enhance = { ...defaultEnhance, ...sess.enhance };
      if ($("langSelect").options.length) $("langSelect").value = state.language;
      renderFontGrid();
      syncEnhanceUI();
      mountMedia(true, Number(sess.currentTime || 0));
      switchTab(state.activeTab, false);
      renderProjects();
      goPage(sess.page && sess.page !== "home" ? sess.page : "edit", false);
    } catch {}
  }

  async function fetchMetaWithRetry(retries = 3) {
    for (let i = 0; i < retries; i++) {
      try {
        const r = await fetch(apiUrl("/api/meta"));
        if (r.ok) return await r.json();
      } catch {}
      if (i === 0 && API_BASE) toast("Waking up backend server…");
      await new Promise((res) => setTimeout(res, 2500 * (i + 1)));
    }
    return null;
  }
  fetchMetaWithRetry().then((d) => { if (d) populateMeta(d); }).finally(() => restoreSession());

  // Theme
  $("themeBtn").addEventListener("click", () => {
    const html = document.documentElement;
    const next = html.getAttribute("data-theme") === "dark" ? "light" : "dark";
    html.setAttribute("data-theme", next);
    localStorage.setItem("caption_da_theme", next);
    renderWaveform();
  });
  const savedTheme = localStorage.getItem("caption_da_theme");
  if (savedTheme) document.documentElement.setAttribute("data-theme", savedTheme);

  // Launch Upload
  document.querySelectorAll("#launchModePills .pill").forEach((b) => {
    b.addEventListener("click", (e) => {
      e.stopPropagation();
      document.querySelectorAll("#launchModePills .pill").forEach((p) => p.classList.remove("active"));
      b.classList.add("active");
      state.style.green_screen = b.dataset.gs === "true";
      syncStyleUI();
    });
  });
  const dz = $("dropzone");
  dz.addEventListener("click", () => $("mediaInput").click());
  ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("dragover"); }));
  ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("dragover"); }));
  dz.addEventListener("drop", (e) => { const f = e.dataTransfer?.files?.[0]; if (f) uploadMedia(f); });
  $("mediaInput").addEventListener("change", (e) => { const f = e.target.files?.[0]; if (f) uploadMedia(f); e.target.value = ""; });
  $("newBtn").addEventListener("click", () => $("mediaInput").click());

  async function uploadMedia(file) {
    $("dzTitle").textContent = "Loading…";
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await fetch(apiUrl("/api/upload"), { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Upload failed");
      state.media = data;
      state.words = []; state.cuts = []; state.history = []; state.future = [];
      markWordsDirty();
      state.enhancedUrl = null;
      if (!data.has_video) state.style.green_screen = true;
      // Create a brand-new project keeping all old projects safely below on Home!
      const pRes = await fetch(apiUrl("/api/projects"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          media_id: data.id,
          name: data.name,
          aspect: data.has_video && data.width > data.height ? "16:9" : "9:16",
          style: state.style,
          enhance: state.enhance,
          language: state.language,
        }),
      });
      const pData = await pRes.json();
      if (!pRes.ok) throw new Error(pData.detail || "Could not create project");
      state.projectId = pData.project.id;
      mountMedia(false, 0);
      await loadProjects();
      goPage("edit");
      if (data.has_audio) setTimeout(() => generateCaptions(), 200);
    } catch (err) {
      $("dzTitle").textContent = "Drop video or audio";
      toast(err.message, "err");
    } finally {
      $("dzTitle").textContent = "Drop video or audio";
    }
  }

  const mediaEl = $("mediaEl");
  function mountMedia(isRestore = false, seekTo = 0) {
    $("totTime").textContent = fmtTime(state.media.duration);
    mediaEl.src = apiUrl(state.media.url);
    mediaEl.playbackRate = Number($("rateSelect").value || 1);
    if (seekTo > 0) {
      mediaEl.addEventListener("loadedmetadata", () => {
        mediaEl.currentTime = Math.min(state.media.duration || seekTo, seekTo);
      }, { once: true });
    }
    if (isRestore && state.aspect) setAspect(state.aspect, false);
    else setAspect(state.media.has_video && state.media.width > state.media.height ? "16:9" : "9:16", false);
    syncUndoBtns(); syncStyleUI(); renderWordList(); renderCutList(); renderTimeline(); startLoop();
  }

  function setAspect(ratio, persist = true) {
    state.aspect = ratio;
    const frame = $("stageFrame");
    frame.classList.remove("ratio-9-16", "ratio-16-9", "ratio-1-1");
    frame.classList.add(`ratio-${ratio.replace(":", "-")}`);
    $("editShell").classList.toggle("capcut-mode", ratio === "16:9");
    document.querySelectorAll("#aspectGroup .seg-btn, #expAspectGroup .chip").forEach((b) =>
      b.classList.toggle("active", b.dataset.aspect === ratio)
    );
    setTimeout(() => { resizeCanvas(); renderWaveform(); }, 30);
    if (persist) scheduleSessionSave();
  }
  document.querySelectorAll("#aspectGroup .seg-btn, #expAspectGroup .chip").forEach((b) =>
    b.addEventListener("click", () => setAspect(b.dataset.aspect))
  );

  // Inspector Tabs
  function switchTab(tab, persist = true) {
    state.activeTab = tab;
    document.querySelectorAll(".insp-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    document.querySelectorAll(".insp-pane").forEach((p) => p.classList.toggle("active", p.id === `pane-${tab}`));
    if (persist) scheduleSessionSave();
  }
  document.querySelectorAll(".insp-tab").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));

  // Transport
  function togglePlay() {
    if (!state.media) return;
    if (mediaEl.paused) mediaEl.play().catch(() => {}); else mediaEl.pause();
  }
  $("playBtn").addEventListener("click", togglePlay);
  mediaEl.addEventListener("play", () => { $("playIcon").innerHTML = '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>'; });
  mediaEl.addEventListener("pause", () => { $("playIcon").innerHTML = '<path d="M7 4v16l13-8z"/>'; });
  $("rateSelect").addEventListener("change", (e) => { mediaEl.playbackRate = Number(e.target.value || 1); });
  $("safeZoneBtn").addEventListener("click", () => {
    state.safeZone = !state.safeZone;
    $("safeZoneBtn").classList.toggle("active", state.safeZone);
    $("safeZone").classList.toggle("hidden", !state.safeZone);
  });
  $("resetPosBtn").addEventListener("click", () => {
    state.style.x_pos = 50; state.style.y_pos = 74;
    syncStyleUI(); savePrefs();
  });
  $("gsToggleBtn").addEventListener("click", () => {
    state.style.green_screen = !state.style.green_screen;
    syncStyleUI(); savePrefs();
  });

  // Style Sync
  function syncStyleUI() {
    const s = state.style;
    document.querySelectorAll("#tplGrid .tpl-card").forEach((b) => b.classList.toggle("active", b.dataset.tpl === s.template));
    document.querySelectorAll("#animGroup .chip").forEach((b) => b.classList.toggle("active", b.dataset.anim === s.animation));
    document.querySelectorAll("#hlGroup .chip").forEach((b) => b.classList.toggle("active", b.dataset.hl === s.highlight));
    $("sizeRange").value = s.size; $("sizeVal").textContent = s.size;
    $("xPosRange").value = s.x_pos; $("xPosVal").textContent = `${Math.round(s.x_pos)}%`;
    $("yPosRange").value = s.y_pos; $("yPosVal").textContent = `${Math.round(s.y_pos)}%`;
    $("wplRange").value = s.words_per_line; $("wplVal").textContent = s.words_per_line;
    $("strokeRange").value = s.stroke; $("strokeVal").textContent = s.stroke;
    $("glowRange").value = s.glow; $("glowVal").textContent = s.glow;
    $("textColor").value = s.text_color;
    $("activeColor").value = s.active_color;
    $("bgColor").value = s.bg_color;
    $("gsColor").value = s.green_color;
    $("capsToggle").classList.toggle("active", s.uppercase);
    $("shadowToggle").classList.toggle("active", s.shadow !== false);
    $("dlSrtBtn").classList.toggle("hidden", state.words.length === 0);
    $("gsToggleBtn").classList.toggle("active", s.green_screen);
    $("gsLayer").classList.toggle("hidden", !s.green_screen);
    $("gsLayer").style.background = s.green_color;
    $("gsColorSection").classList.toggle("hidden", !s.green_screen);
    $("expGsToggle")?.classList.toggle("active", s.green_screen);
  }

  document.querySelectorAll("#tplGrid .tpl-card").forEach((b) => b.addEventListener("click", () => {
    const t = b.dataset.tpl;
    state.style.template = t;
    if (t === "fire") { state.style.active_color = "#FF6B00"; state.style.text_color = "#FFF3C4"; }
    else if (t === "ice") { state.style.active_color = "#38E2FF"; state.style.text_color = "#E8F8FF"; }
    else if (t === "gold") { state.style.active_color = "#FFD02A"; state.style.text_color = "#FFFFFF"; }
    syncStyleUI(); savePrefs();
  }));
  document.querySelectorAll("#colorPresets .preset-dot").forEach((b) => b.addEventListener("click", () => {
    state.style.text_color = b.dataset.text;
    state.style.active_color = b.dataset.active;
    syncStyleUI(); savePrefs();
  }));
  document.querySelectorAll("#animGroup .chip").forEach((b) => b.addEventListener("click", () => { state.style.animation = b.dataset.anim; syncStyleUI(); savePrefs(); }));
  document.querySelectorAll("#hlGroup .chip").forEach((b) => b.addEventListener("click", () => { state.style.highlight = b.dataset.hl; syncStyleUI(); savePrefs(); }));
  $("uploadFontBtn").addEventListener("click", () => $("fontInput").click());
  $("fontInput").addEventListener("change", async (e) => {
    const file = e.target.files?.[0]; if (!file) return;
    const fd = new FormData(); fd.append("file", file);
    try {
      const res = await fetch(apiUrl("/api/fonts/upload"), { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Font upload failed");
      data.font.weight = 700;
      state.fonts.push(data.font); state.style.font_id = data.font.id;
      await registerFont(data.font); renderFontGrid(); savePrefs(); toast("Font added");
    } catch (err) { toast(err.message, "err"); }
    e.target.value = "";
  });
  [["sizeRange", "size"], ["xPosRange", "x_pos"], ["yPosRange", "y_pos"], ["wplRange", "words_per_line"], ["strokeRange", "stroke"], ["glowRange", "glow"]].forEach(([id, key]) => {
    $(id).addEventListener("input", (e) => {
      state.style[key] = Number(e.target.value); syncStyleUI(); savePrefs();
      if (key === "words_per_line") { markWordsDirty(); renderTimelineCaptions(); }
    });
  });
  [["textColor", "text_color"], ["activeColor", "active_color"], ["bgColor", "bg_color"], ["gsColor", "green_color"]].forEach(([id, key]) => {
    $(id).addEventListener("input", (e) => { state.style[key] = e.target.value; syncStyleUI(); savePrefs(); });
  });
  document.querySelectorAll("[data-gshex]").forEach((b) => b.addEventListener("click", () => { state.style.green_color = b.dataset.gshex; syncStyleUI(); savePrefs(); }));
  $("capsToggle").addEventListener("click", () => { state.style.uppercase = !state.style.uppercase; syncStyleUI(); savePrefs(); });
  $("shadowToggle").addEventListener("click", () => { state.style.shadow = state.style.shadow === false; syncStyleUI(); savePrefs(); });

  // Captions Generation
  async function generateCaptions() {
    if (!state.media) return;
    const btn = $("generateBtn");
    if (btn.disabled) return;
    btn.disabled = true; btn.textContent = "Generating…";
    try {
      const res = await fetch(apiUrl("/api/transcribe"), {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          media_id: state.media.id,
          language: $("langSelect").value || state.language || "tanglish",
          two_pass: true,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Transcription failed");
      pushUndo();
      state.words = data.words || [];
      markWordsDirty();
      renderWordList(); renderTimeline(); syncStyleUI(); scheduleSessionSave(true);
      const passTag = data.passes >= 2 ? " · 2-pass" : "";
      const claudeTag = data.claude_polished ? " · Claude QA" : "";
      toast(`${state.words.length} words · ${data.model || data.engine}${passTag}${claudeTag}`);
    } catch (err) { toast(err.message, "err"); }
    finally { btn.disabled = false; btn.textContent = "Generate"; }
  }
  $("generateBtn").addEventListener("click", generateCaptions);
  $("dlSrtBtn").addEventListener("click", () => $("exportSrtBtn").click());
  $("importSrtBtn").addEventListener("click", () => $("srtInput").click());
  $("srtInput").addEventListener("change", async (e) => {
    const file = e.target.files?.[0]; if (!file) return;
    try {
      const text = await file.text();
      const res = await fetch(apiUrl("/api/import-srt"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Invalid SRT");
      pushUndo(); state.words = data.words || []; markWordsDirty(); renderWordList(); renderTimeline(); syncStyleUI(); scheduleSessionSave(true);
      toast(`${state.words.length} words imported`);
    } catch (err) { toast(err.message, "err"); }
    e.target.value = "";
  });

  function renderWordList() {
    const stat = $("capStat");
    if (!stat) return;
    if (!state.words.length) {
      stat.classList.add("hidden");
      return;
    }
    const blocks = buildGroups().length;
    stat.classList.remove("hidden");
    stat.textContent = `${blocks} blocks · ${state.words.length} words`;
  }

  // Auto Trim
  document.querySelectorAll("#trimStyleGroup .chip").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#trimStyleGroup .chip").forEach((c) => c.classList.remove("active"));
    b.classList.add("active"); state.trimStyle = b.dataset.tstyle;
  }));
  $("autoTrimBtn").addEventListener("click", async () => {
    if (!state.media) return;
    const btn = $("autoTrimBtn"); btn.disabled = true; btn.textContent = "Analyzing…";
    try {
      const res = await fetch(apiUrl("/api/autotrim"), {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ media_id: state.media.id, style: state.trimStyle, words: state.words }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Auto trim failed");
      pushUndo(); state.cuts = data.cuts || []; renderCutList(); renderTimelineCuts(); scheduleSessionSave(true);
      toast(`${state.cuts.length} cuts`);
    } catch (err) { toast(err.message, "err"); }
    finally { btn.disabled = false; btn.textContent = "Auto Trim"; }
  });
  function renderCutList() {
    const list = $("cutList"); const sum = $("trimSummary");
    if (!state.cuts.length) { sum.classList.add("hidden"); list.innerHTML = '<div class="empty-mini">No cuts</div>'; return; }
    const removed = state.cuts.filter((c) => c.enabled).reduce((acc, c) => acc + (c.end - c.start), 0);
    sum.classList.remove("hidden");
    sum.textContent = `${state.cuts.filter((c) => c.enabled).length} active · -${removed.toFixed(1)}s`;
    list.innerHTML = "";
    state.cuts.forEach((c) => {
      const row = document.createElement("div");
      row.className = `cut-item ${c.enabled ? "" : "disabled"}`;
      const extraWords = c.words ? " · " + escHtml(c.words) : "";
      row.innerHTML = `<div class="cut-meta"><span class="cut-time">${fmtTime(c.start)} → ${fmtTime(c.end)}</span><span class="cut-reason">${escHtml(c.reason)}${extraWords}</span></div><button type="button" class="cut-toggle">${c.enabled ? "Restore" : "Cut"}</button>`;
      row.addEventListener("click", () => { mediaEl.currentTime = Math.max(0, c.start - 0.3); });
      row.querySelector(".cut-toggle").addEventListener("click", (e) => {
        e.stopPropagation(); pushUndo(); c.enabled = !c.enabled; renderCutList(); renderTimelineCuts(); scheduleSessionSave();
      });
      list.appendChild(row);
    });
  }

  // Group builder matching backend renderer (keeps [sound] Netflix SDH cues separate!)
  function isSfxText(txt) {
    const t = String(txt || "").trim();
    return t.length >= 3 && t.startsWith("[") && t.endsWith("]");
  }
  function buildGroups() {
    const wpl = Math.max(1, Math.min(8, Number(state.style.words_per_line || 3)));
    if (!state.groupsDirty && state.groupsCacheWpl === wpl) return state.groupsCache;
    const groups = []; let cur = [];
    for (let i = 0; i < state.words.length; i++) {
      const w = state.words[i];
      if (!w.text || !w.text.trim()) continue;
      if (w.is_sfx || isSfxText(w.text)) {
        if (cur.length) {
          groups.push({ start: Number(cur[0].start), end: Number(cur[cur.length - 1].end), words: cur });
          cur = [];
        }
        groups.push({ start: Number(w.start), end: Number(w.end), words: [{ ...w, _origIdx: i }], is_sfx: true });
        continue;
      }
      cur.push({ ...w, _origIdx: i });
      const gap = i + 1 < state.words.length ? Number(state.words[i + 1].start) - Number(w.end) : 999;
      if (cur.length >= wpl || /[.!?।]$/.test(w.text.trim()) || gap > 0.45) {
        groups.push({ start: Number(cur[0].start), end: Number(cur[cur.length - 1].end), words: cur }); cur = [];
      }
    }
    if (cur.length) groups.push({ start: Number(cur[0].start), end: Number(cur[cur.length - 1].end), words: cur });
    state.groupsCache = groups;
    state.groupsCacheWpl = wpl;
    state.groupsDirty = false;
    return groups;
  }

  function findActiveGroup(t, groups) {
    for (let i = 0; i < groups.length; i++) {
      const g = groups[i];
      const nextStart = i + 1 < groups.length ? groups[i + 1].start : Infinity;
      const displayEnd = Math.min(g.end + 0.08, nextStart - 0.001);
      if (t >= g.start && t <= displayEnd) return g;
    }
    return null;
  }

  const capCanvas = $("captionCanvas");
  const capCtx = capCanvas.getContext("2d");
  function resizeCanvas() {
    const rect = $("stageFrame").getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    capCanvas.width = Math.max(2, Math.round(rect.width * dpr));
    capCanvas.height = Math.max(2, Math.round(rect.height * dpr));
    state.renderDirty = true;
  }
  window.addEventListener("resize", () => { resizeCanvas(); renderWaveform(); });

  // Drag captions directly anywhere on the video screen!
  capCanvas.addEventListener("pointerdown", (e) => {
    if (!state.words.length) return;
    state.draggingCap = true;
    const rect = $("stageFrame").getBoundingClientRect();
    const px = ((e.clientX - rect.left) / rect.width) * 100;
    const py = ((e.clientY - rect.top) / rect.height) * 100;
    state.dragStartOffset = { x: state.style.x_pos - px, y: state.style.y_pos - py };
    capCanvas.setPointerCapture(e.pointerId);
  });
  capCanvas.addEventListener("pointermove", (e) => {
    if (!state.draggingCap) return;
    const rect = $("stageFrame").getBoundingClientRect();
    const px = ((e.clientX - rect.left) / rect.width) * 100 + state.dragStartOffset.x;
    const py = ((e.clientY - rect.top) / rect.height) * 100 + state.dragStartOffset.y;
    state.style.x_pos = Math.max(10, Math.min(90, px));
    state.style.y_pos = Math.max(10, Math.min(92, py));
    syncStyleUI();
  });
  capCanvas.addEventListener("pointerup", () => {
    if (state.draggingCap) { state.draggingCap = false; savePrefs(); }
  });

  // Inline on-video caption editor (supports edit existing OR create new on timeline dblclick!)
  function openInlineCaptionEditor(newSpan = null) {
    if (newSpan) {
      mediaEl.pause();
      state.editingGroup = null;
      state.editingNewSpan = newSpan;
      const ed = $("inlineCapEditor");
      ed.style.left = `${state.style.x_pos}%`;
      ed.style.top = `${state.style.y_pos}%`;
      $("inlineCapInput").value = "";
      $("inlineCapInput").placeholder = "Type caption or [sound]";
      ed.classList.remove("hidden");
      $("inlineCapInput").focus();
      return;
    }
    const g = state.activeGroupRef;
    if (!g || !g.words.length) return;
    mediaEl.pause();
    state.editingNewSpan = null;
    state.editingGroup = g;
    state.editingWordIds = g.words.map((w) => w.id).filter(Boolean);
    const ed = $("inlineCapEditor");
    ed.style.left = `${state.style.x_pos}%`;
    ed.style.top = `${state.style.y_pos}%`;
    $("inlineCapInput").value = g.words.map((w) => w.text).join(" ");
    $("inlineCapInput").placeholder = "";
    ed.classList.remove("hidden");
    $("inlineCapInput").focus();
    $("inlineCapInput").select();
  }

  function _insertWordTokens(rawTokens, spanStart, spanEnd) {
    // Merge standalone punctuation tokens (e.g. ',') onto previous word cleanly
    const tokens = [];
    for (const raw of rawTokens) {
      if (!isSfxText(raw) && /^[\.,!?;:…—–\-]+$/.test(raw)) {
        if (tokens.length && !isSfxText(tokens[tokens.length - 1])) tokens[tokens.length - 1] += raw;
        continue;
      }
      tokens.push(raw);
    }
    if (!tokens.length) return [];
    const dur = Math.max(0.2, spanEnd - spanStart);
    const out = [];
    const totalChars = Math.max(1, tokens.reduce((a, b) => a + Math.max(1, b.length), 0));
    let cur = spanStart;
    tokens.forEach((tok, i) => {
      const share = dur * (Math.max(1, tok.length) / totalChars);
      const endT = i === tokens.length - 1 ? spanEnd : Math.min(spanEnd, cur + Math.max(0.08, share));
      out.push({
        id: (crypto.randomUUID ? crypto.randomUUID().slice(0, 8) : Math.random().toString(36).slice(2, 10)),
        text: tok,
        start: Number(cur.toFixed(3)),
        end: Number(Math.max(cur + 0.06, endT).toFixed(3)),
        is_sfx: isSfxText(tok),
      });
      cur = endT;
    });
    return out;
  }

  function saveInlineCaptionEditor() {
    const raw = $("inlineCapInput").value.trim();
    const newTokens = raw.match(/\[[^\]]+\]|\S+/g) || [];
    if (state.editingNewSpan) {
      if (newTokens.length) {
        pushUndo();
        const { start, end } = state.editingNewSpan;
        const added = _insertWordTokens(newTokens, start, end);
        if (added.length) {
          state.words.push(...added);
          state.words.sort((a, b) => Number(a.start) - Number(b.start));
          markWordsDirty();
          renderWordList();
          renderTimelineCaptions();
          syncStyleUI();
          scheduleSessionSave(true);
          toast("Caption added");
        }
      }
      closeInlineCaptionEditor();
      return;
    }

    const g = state.editingGroup;
    if (!g) return;
    // Resolve exact current indices using stable word IDs (never stale _origIdx!)
    let idxs = [];
    if (Array.isArray(state.editingWordIds) && state.editingWordIds.length) {
      const idSet = new Set(state.editingWordIds);
      state.words.forEach((w, i) => { if (idSet.has(w.id)) idxs.push(i); });
    }
    if (!idxs.length) {
      const firstIdx = g.words[0]._origIdx;
      const lastIdx = g.words[g.words.length - 1]._origIdx;
      for (let i = firstIdx; i <= lastIdx; i++) if (state.words[i]) idxs.push(i);
    }
    if (!idxs.length) { closeInlineCaptionEditor(); return; }
    const firstIdx = idxs[0];
    const lastIdx = idxs[idxs.length - 1];
    pushUndo();
    if (!newTokens.length) {
      const rmSet = new Set(idxs);
      state.words = state.words.filter((_, i) => !rmSet.has(i));
      toast("Caption deleted");
    } else {
      const spanStart = Number(state.words[firstIdx].start);
      const spanEnd = Number(state.words[lastIdx].end);
      const replacements = _insertWordTokens(newTokens, spanStart, spanEnd);
      const rmSet = new Set(idxs);
      const before = state.words.slice(0, firstIdx).filter((_, i) => !rmSet.has(i));
      const after = state.words.slice(firstIdx).filter((_, off) => !rmSet.has(firstIdx + off));
      state.words = [...before, ...replacements, ...after];
      state.words.sort((a, b) => Number(a.start) - Number(b.start));
    }
    markWordsDirty();
    renderWordList();
    renderTimelineCaptions();
    syncStyleUI();
    scheduleSessionSave(true);
    closeInlineCaptionEditor();
  }

  function closeInlineCaptionEditor() {
    state.editingGroup = null;
    state.editingWordIds = null;
    state.editingNewSpan = null;
    $("inlineCapEditor").classList.add("hidden");
  }

  function deleteCaptionGroup(g) {
    if (!g || !g.words.length) return;
    pushUndo();
    const idSet = new Set(g.words.map((w) => w.id).filter(Boolean));
    if (idSet.size === g.words.length) {
      state.words = state.words.filter((w) => !idSet.has(w.id));
    } else {
      const idxs = new Set(g.words.map((w) => w._origIdx));
      state.words = state.words.filter((_, i) => !idxs.has(i));
    }
    state.selectedBlockKey = null;
    markWordsDirty();
    renderWordList();
    renderTimelineCaptions();
    syncStyleUI();
    scheduleSessionSave(true);
    toast("Caption deleted");
  }

  capCanvas.addEventListener("dblclick", () => openInlineCaptionEditor());
  $("stageEditPill").addEventListener("click", () => openInlineCaptionEditor());
  $("inlineCapSave").addEventListener("click", saveInlineCaptionEditor);
  $("inlineCapCancel").addEventListener("click", closeInlineCaptionEditor);
  $("inlineCapInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") saveInlineCaptionEditor();
    if (e.key === "Escape") closeInlineCaptionEditor();
  });

  function easeOutBack(x) {
    x = Math.max(0, Math.min(1, x));
    const c1 = 1.70158;
    return 1 + (c1 + 1) * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2);
  }
  function currentFontMeta() {
    const f = state.fonts.find((x) => x.id === state.style.font_id);
    return f && f.family ? { family: `"${f.family}", "Poppins", sans-serif`, weight: f.weight || 700 } : { family: '"Poppins", sans-serif', weight: 800 };
  }

  function drawCaptions(t) {
    const W = capCanvas.width; const H = capCanvas.height;
    capCtx.clearRect(0, 0, W, H);
    if (!state.words.length) { state.activeGroupRef = null; $("stageEditPill").classList.add("hidden"); return; }

    // Strict voice-locked display with next-group overlap guard (matches backend renderer!)
    const g = findActiveGroup(t, buildGroups());
    state.activeGroupRef = g || null;
    $("stageEditPill").classList.toggle("hidden", !g || !$("inlineCapEditor").classList.contains("hidden"));
    if (!g) return;

    const s = state.style;
    const baseSize = Math.max(12, Math.round((s.size / 1080) * W));
    const xPct = (s.x_pos ?? 50) / 100;
    const yPct = (s.y_pos ?? 74) / 100;
    const fm = currentFontMeta();

    // Netflix-style SDH pill badge for non-speech sound cues ([laughter], [gunshots], [music], ...)
    if (g.is_sfx) {
      const txt = g.words[0].text.trim();
      const sfxSz = Math.max(11, Math.round(baseSize * 0.72));
      capCtx.save();
      capCtx.font = `italic 600 ${sfxSz}px "Inter", ${fm.family}`;
      capCtx.textBaseline = "middle";
      const tw = capCtx.measureText(txt).width;
      const px = sfxSz * 0.56;
      const py = sfxSz * 0.34;
      const cx = W * xPct;
      const cy = H * yPct;
      capCtx.fillStyle = "rgba(12, 12, 16, 0.80)";
      capCtx.strokeStyle = "rgba(255, 255, 255, 0.32)";
      capCtx.lineWidth = Math.max(1, W / 540);
      roundRect(capCtx, cx - tw / 2 - px, cy - sfxSz / 2 - py, tw + px * 2, sfxSz + py * 2, sfxSz * 0.5);
      capCtx.fill();
      capCtx.stroke();
      capCtx.fillStyle = "#EBF0F5";
      capCtx.fillText(txt, cx - tw / 2, cy + 1);
      capCtx.restore();
      return;
    }

    const strokeW = Math.max(0, (s.stroke / 1080) * W);
    const spaceW = baseSize * 0.28;
    const effectiveGlow = ["neon", "fire", "ice", "gold"].includes(s.template) ? Math.max(14, s.glow) : s.glow;

    let activeIdx = 0;
    g.words.forEach((w, idx) => { if (t >= w.start) activeIdx = idx; });

    const origIdx = g.words[activeIdx]?._origIdx ?? -1;
    state.activeWordIdx = origIdx;

    const gAge = Math.max(0, t - g.start);
    const enterP = Math.min(1, gAge / 0.22);
    let alpha = 1; let yOff = 0;
    if (s.animation === "fade") alpha = enterP;
    else if (s.animation === "bounce") yOff = (1 - easeOutBack(enterP)) * baseSize * 0.65;
    else if (s.animation === "pop") alpha = Math.min(1, 0.25 + (gAge / 0.1) * 0.75);

    capCtx.save();
    capCtx.globalAlpha = alpha;
    capCtx.font = `${fm.weight} ${baseSize}px ${fm.family}`;
    capCtx.textBaseline = "top";
    capCtx.lineJoin = "round";

    const maxW = W * 0.86;
    const lines = []; let curLine = []; let curW = 0;
    g.words.forEach((w, idx) => {
      if (s.animation === "typewriter" && idx > activeIdx) return;
      const tok = s.uppercase ? w.text.toUpperCase() : w.text;
      const tw = capCtx.measureText(tok).width;
      if (s.template === "stairs") { lines.push([{ idx, tok, tw, w }]); return; }
      const extra = curLine.length ? spaceW : 0;
      if (curLine.length && curW + extra + tw > maxW) { lines.push(curLine); curLine = [{ idx, tok, tw, w }]; curW = tw; }
      else { curLine.push({ idx, tok, tw, w }); curW += extra + tw; }
    });
    if (curLine.length) lines.push(curLine);

    const lineH = baseSize * 1.24;
    const topY = H * yPct - (lineH * lines.length) / 2 + yOff;

    lines.forEach((line, lIdx) => {
      const lw = line.reduce((a, b) => a + b.tw, 0) + spaceW * Math.max(0, line.length - 1);
      let x = W * xPct - lw / 2;
      if (s.template === "stairs") x += (lIdx - (lines.length - 1) / 2) * W * 0.08;
      let y = topY + lIdx * lineH;
      if (s.template === "scatter") {
        x += Math.sin(lIdx * 2.1 + g.start) * W * 0.04;
        y += Math.cos(lIdx * 1.7 + g.start) * baseSize * 0.25;
      }
      line.forEach(({ idx, tok, tw, w }) => {
        const isActive = idx === activeIdx; const isPast = idx < activeIdx;
        const wAge = Math.max(0, t - w.start);
        let scale = 1;
        if (isActive && (["punch", "boxpop"].includes(s.template) || ["pop", "zoom"].includes(s.animation))) {
          scale = 1 + (s.animation === "zoom" ? 0.18 : 0.14) * (1 - Math.min(1, wAge / 0.18));
        }
        const wy = isActive && s.template === "slide_glow" ? y - baseSize * 0.08 * (1 - Math.min(1, wAge / 0.2)) : y;

        capCtx.save();
        if (isActive && (s.highlight === "pill" || s.template === "boxpop")) {
          const px = baseSize * 0.22; const py = baseSize * 0.1;
          capCtx.fillStyle = s.active_color;
          roundRect(capCtx, x - px, wy - py, tw + px * 2, baseSize + py * 2, baseSize * 0.24);
          capCtx.fill();
        } else if (s.template === "clean") {
          const px = baseSize * 0.18; const py = baseSize * 0.08;
          capCtx.fillStyle = hexAlpha(s.bg_color, 0.86);
          roundRect(capCtx, x - px, wy - py, tw + px * 2, baseSize + py * 2, baseSize * 0.18);
          capCtx.fill();
        }

        capCtx.translate(x + tw / 2, wy + baseSize / 2);
        capCtx.scale(scale, scale);
        capCtx.translate(-(x + tw / 2), -(wy + baseSize / 2));

        if (s.shadow !== false && !["clean", "neon"].includes(s.template)) {
          capCtx.shadowColor = "rgba(0,0,0,0.72)";
          capCtx.shadowBlur = Math.max(3, baseSize * 0.14);
          capCtx.shadowOffsetX = Math.max(1, baseSize * 0.04);
          capCtx.shadowOffsetY = Math.max(2, baseSize * 0.05);
        }
        if (effectiveGlow > 0 && (isActive || ["slide_glow", "neon", "fire", "ice", "gold"].includes(s.template))) {
          capCtx.shadowColor = isActive ? s.active_color : s.text_color;
          capCtx.shadowBlur = effectiveGlow * (W / 560);
          capCtx.shadowOffsetX = 0; capCtx.shadowOffsetY = 0;
        }
        if (isActive && s.highlight === "outline") {
          capCtx.strokeStyle = s.active_color;
          capCtx.lineWidth = Math.max(2.5, strokeW * 1.4);
          capCtx.strokeText(tok, x, wy);
        } else {
          if (strokeW > 0 && !(isActive && (s.highlight === "pill" || s.template === "boxpop")) && s.template !== "clean") {
            capCtx.strokeStyle = "rgba(0,0,0,0.92)";
            capCtx.lineWidth = strokeW * 2;
            capCtx.strokeText(tok, x, wy);
          }
          if (s.template === "karaoke") capCtx.fillStyle = (isActive || isPast) ? s.active_color : hexAlpha(s.text_color, 0.55);
          else capCtx.fillStyle = isActive ? ((s.highlight === "pill" || s.template === "boxpop") ? "#0C0C10" : s.active_color) : s.text_color;
          capCtx.fillText(tok, x, wy);
        }
        if (isActive && s.highlight === "underline") {
          capCtx.shadowBlur = 0; capCtx.fillStyle = s.active_color;
          const uh = Math.max(3, baseSize * 0.11);
          roundRect(capCtx, x, wy + baseSize * 1.06, tw, uh, uh / 2); capCtx.fill();
        }
        if (isActive && s.highlight === "shine") {
          const sp = (t * 2.1) % 1.4;
          if (sp >= 0 && sp <= 1) {
            capCtx.shadowBlur = 0; capCtx.fillStyle = "rgba(255,255,255,0.42)";
            capCtx.fillRect(x + (tw + 16) * sp - 8, wy, Math.max(4, baseSize * 0.16), baseSize);
          }
        }
        capCtx.restore();
        x += tw + spaceW;
      });
    });
    capCtx.restore();
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath(); ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }
  function hexAlpha(hex, a) {
    const c = (hex || "#111111").replace("#", "");
    return `rgba(${parseInt(c.slice(0,2),16)||17},${parseInt(c.slice(2,4),16)||17},${parseInt(c.slice(4,6),16)||17},${a})`;
  }

  function startLoop() {
    if (state.rafId) cancelAnimationFrame(state.rafId);
    const tick = () => {
      if (state.media && state.page === "edit") {
        let t = mediaEl.currentTime || 0;
        if (!mediaEl.paused && state.cuts.length) {
          const hit = state.cuts.find((c) => c.enabled && t >= c.start && t < c.end - 0.04);
          if (hit) { mediaEl.currentTime = hit.end; t = hit.end; }
        }
        $("curTime").textContent = fmtTime(t);
        $("playhead").style.left = `${Math.min(100, (t / Math.max(0.1, state.media.duration || 1)) * 100)}%`;
        const isShine = state.style.highlight === "shine";
        const drawKey = `${t.toFixed(3)}|${state.styleVer}|${state.words.length}|${capCanvas.width}x${capCanvas.height}`;
        if (!mediaEl.paused || isShine || state.renderDirty || drawKey !== state.lastDrawKey) {
          drawCaptions(t);
          state.lastDrawKey = drawKey;
          state.renderDirty = false;
        }
      }
      state.rafId = requestAnimationFrame(tick);
    };
    state.rafId = requestAnimationFrame(tick);
  }

  // Timeline
  function renderTimeline() { renderRuler(); renderTimelineCaptions(); renderTimelineCuts(); renderWaveform(); }
  function renderRuler() {
    const el = $("tlRuler"); el.innerHTML = "";
    if (!state.media) return;
    const dur = Math.max(1, state.media.duration);
    const step = dur <= 15 ? 2 : dur <= 60 ? 5 : dur <= 180 ? 15 : 30;
    for (let t = 0; t <= dur; t += step) {
      const tick = document.createElement("span");
      tick.className = "tl-tick"; tick.style.left = `${(t / dur) * 100}%`; tick.textContent = fmtTime(t).replace(".0", "");
      el.appendChild(tick);
    }
  }
  function renderTimelineCaptions() {
    const box = $("tlCaptions"); box.innerHTML = "";
    if (!state.media) return;
    const dur = Math.max(0.1, state.media.duration);
    buildGroups().forEach((g) => {
      const key = `${g.start}_${g.end}`;
      const block = document.createElement("div");
      block.className = `tl-cap-block ${g.is_sfx ? "sfx" : ""} ${state.selectedBlockKey === key ? "selected" : ""}`;
      block.style.left = `${(g.start / dur) * 100}%`;
      block.style.width = `${Math.max(2.2, ((g.end - g.start) / dur) * 100)}%`;
      block.title = "Click: jump · Double-click: edit · ✕: delete";

      const txtSpan = document.createElement("span");
      txtSpan.textContent = g.words.map((w) => w.text).join(" ");
      block.appendChild(txtSpan);

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "tl-cap-del";
      delBtn.textContent = "✕";
      delBtn.title = "Delete caption";
      delBtn.addEventListener("pointerdown", (e) => e.stopPropagation());
      delBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        deleteCaptionGroup(g);
      });
      block.appendChild(delBtn);

      block.addEventListener("pointerdown", (e) => e.stopPropagation());
      block.addEventListener("click", (e) => {
        e.stopPropagation();
        state.selectedBlockKey = key;
        mediaEl.currentTime = g.start;
        state.activeGroupRef = g;
        document.querySelectorAll(".tl-cap-block.selected").forEach((el) => el.classList.remove("selected"));
        block.classList.add("selected");
      });
      block.addEventListener("dblclick", (e) => {
        e.stopPropagation();
        mediaEl.currentTime = g.start;
        state.activeGroupRef = g;
        openInlineCaptionEditor();
      });
      block.addEventListener("contextmenu", (e) => {
        e.preventDefault();
        e.stopPropagation();
        if (confirm("Delete this caption?")) deleteCaptionGroup(g);
      });
      box.appendChild(block);
    });
  }

  // Double-click any empty spot on the caption track to CREATE a new caption right there!
  $("tlCaptions").addEventListener("dblclick", (e) => {
    if (!state.media || e.target.closest(".tl-cap-block")) return;
    const rect = $("tlCaptions").getBoundingClientRect();
    const pct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const dur = Math.max(0.5, state.media.duration);
    const start = Number((pct * dur).toFixed(3));
    const end = Number(Math.min(dur, start + 1.5).toFixed(3));
    mediaEl.currentTime = start;
    openInlineCaptionEditor({ start, end });
  });
  function renderTimelineCuts() {
    const box = $("tlCuts"); box.innerHTML = "";
    if (!state.media) return;
    const dur = Math.max(0.1, state.media.duration);
    state.cuts.forEach((c) => {
      if (!c.enabled) return;
      const band = document.createElement("div"); band.className = "tl-cut-band";
      band.style.left = `${(c.start / dur) * 100}%`; band.style.width = `${Math.max(0.3, ((c.end - c.start) / dur) * 100)}%`;
      box.appendChild(band);
    });
  }
  function renderWaveform() {
    const canvas = $("waveCanvas"); if (!state.media) return;
    const rect = canvas.parentElement.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.max(2, Math.round(rect.width * dpr)); canvas.height = Math.max(2, Math.round(rect.height * dpr));
    const ctx = canvas.getContext("2d"); ctx.clearRect(0, 0, canvas.width, canvas.height);
    const peaks = state.media.waveform || []; if (!peaks.length) return;
    const barW = canvas.width / peaks.length; const midY = canvas.height / 2;
    ctx.fillStyle = document.documentElement.getAttribute("data-theme") !== "light" ? "rgba(182, 255, 46, 0.42)" : "rgba(17, 17, 20, 0.35)";
    peaks.forEach((p, i) => {
      const h = Math.max(2, p * canvas.height * 0.78);
      ctx.fillRect(i * barW + 1, midY - h / 2, Math.max(1.5, barW - 2), h);
    });
  }
  const tlInner = $("tlInner");
  function seekTl(e) {
    if (!state.media) return;
    const rect = tlInner.getBoundingClientRect();
    mediaEl.currentTime = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)) * state.media.duration;
  }
  tlInner.addEventListener("pointerdown", (e) => { state.draggingTl = true; seekTl(e); });
  window.addEventListener("pointermove", (e) => { if (state.draggingTl) seekTl(e); });
  window.addEventListener("pointerup", () => { if (state.draggingTl) { state.draggingTl = false; scheduleSessionSave(); } });

  // PAGE 3: ENHANCE (Live Before/After Slider + Real ffmpeg Enhance!)
  const cmpBefore = $("cmpBefore");
  const cmpAfter = $("cmpAfter");
  function syncCompareVideos() {
    if (!state.media) return;
    const beforeSrc = new URL(apiUrl(state.media.url), location.href).href;
    if (cmpBefore.src !== beforeSrc) cmpBefore.src = beforeSrc;
    const afterSrc = new URL(apiUrl(state.enhancedUrl || state.media.url), location.href).href;
    if (cmpAfter.src !== afterSrc) cmpAfter.src = afterSrc;
    applyLiveEnhancePreviewFilter();
  }
  function applyLiveEnhancePreviewFilter() {
    if (state.enhancedUrl) { cmpAfter.style.filter = "none"; return; }
    const e = state.enhance;
    const b = 1 + (e.brightness || 0) * 0.6;
    const c = (e.contrast || 1) + (e.clarity || 0) * 0.08;
    const s = e.saturation || 1;
    cmpAfter.style.filter = `contrast(${c.toFixed(2)}) saturate(${s.toFixed(2)}) brightness(${b.toFixed(2)})`;
  }
  function syncEnhanceUI() {
    const e = state.enhance;
    $("enhClarity").value = Math.round(e.clarity * 100); $("enhClarityVal").textContent = Math.round(e.clarity * 100);
    $("enhDenoise").value = Math.round(e.denoise * 100); $("enhDenoiseVal").textContent = Math.round(e.denoise * 100);
    $("enhContrast").value = Math.round(e.contrast * 100); $("enhContrastVal").textContent = e.contrast.toFixed(2);
    $("enhSat").value = Math.round(e.saturation * 100); $("enhSatVal").textContent = e.saturation.toFixed(2);
    $("enhBright").value = Math.round(e.brightness * 100); $("enhBrightVal").textContent = (e.brightness >= 0 ? "+" : "") + Math.round(e.brightness * 100);
    $("enhUpscaleToggle").classList.toggle("active", Boolean(e.upscale_4k));
    $("enhSmoothToggle").classList.toggle("active", Boolean(e.smooth));
    $("expEnhanceToggle")?.classList.toggle("active", Boolean(e.enabled));
    applyLiveEnhancePreviewFilter();
  }
  [["enhClarity", "clarity", 0.01], ["enhDenoise", "denoise", 0.01], ["enhContrast", "contrast", 0.01], ["enhSat", "saturation", 0.01], ["enhBright", "brightness", 0.01]].forEach(([id, key, scale]) => {
    $(id).addEventListener("input", (ev) => {
      state.enhance[key] = Number(ev.target.value) * scale;
      state.enhancedUrl = null;
      syncEnhanceUI(); scheduleSessionSave();
    });
  });
  document.querySelectorAll("#enhPresets .chip").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#enhPresets .chip").forEach((c) => c.classList.remove("active"));
    b.classList.add("active");
    const p = b.dataset.preset;
    if (p === "4k_hd") Object.assign(state.enhance, { clarity: 0.65, denoise: 0.40, contrast: 1.10, saturation: 1.15, brightness: 0.02, upscale_4k: true, smooth: true });
    else if (p === "clean") Object.assign(state.enhance, { clarity: 0.40, denoise: 0.80, contrast: 1.04, saturation: 1.05, brightness: 0.01, upscale_4k: false, smooth: false });
    else if (p === "cinema") Object.assign(state.enhance, { clarity: 0.55, denoise: 0.30, contrast: 1.18, saturation: 1.22, brightness: -0.02, upscale_4k: true, smooth: true });
    state.enhancedUrl = null;
    syncEnhanceUI(); scheduleSessionSave();
  }));
  $("enhUpscaleToggle").addEventListener("click", () => { state.enhance.upscale_4k = !state.enhance.upscale_4k; syncEnhanceUI(); scheduleSessionSave(); });
  $("enhSmoothToggle").addEventListener("click", () => { state.enhance.smooth = !state.enhance.smooth; syncEnhanceUI(); scheduleSessionSave(); });

  // Draggable Before / After divider
  function setCmpSplit(pct) {
    state.cmpPct = Math.max(2, Math.min(98, pct));
    $("cmpAfterWrap").style.clipPath = `inset(0 0 0 ${state.cmpPct}%)`;
    $("cmpDivider").style.left = `${state.cmpPct}%`;
  }
  const cmpBox = $("compareBox");
  cmpBox.addEventListener("pointerdown", (e) => {
    state.draggingCmp = true;
    const r = cmpBox.getBoundingClientRect();
    setCmpSplit(((e.clientX - r.left) / r.width) * 100);
  });
  window.addEventListener("pointermove", (e) => {
    if (!state.draggingCmp) return;
    const r = cmpBox.getBoundingClientRect();
    setCmpSplit(((e.clientX - r.left) / r.width) * 100);
  });
  window.addEventListener("pointerup", () => { state.draggingCmp = false; });

  $("cmpPlayBtn").addEventListener("click", () => {
    if (cmpBefore.paused) {
      cmpAfter.currentTime = cmpBefore.currentTime;
      cmpBefore.play().catch(() => {}); cmpAfter.play().catch(() => {});
    } else { cmpBefore.pause(); cmpAfter.pause(); }
  });
  cmpBefore.addEventListener("timeupdate", () => {
    if (state.media?.duration) $("cmpSeek").value = (cmpBefore.currentTime / state.media.duration) * 100;
  });
  $("cmpSeek").addEventListener("input", (e) => {
    if (!state.media?.duration) return;
    const t = (Number(e.target.value) / 100) * state.media.duration;
    cmpBefore.currentTime = t; cmpAfter.currentTime = t;
  });

  function watchExportJob(jobId, { onUpdate, onDone, onError }) {
    let closed = false;
    let pollTimer = null;
    const stopAll = () => {
      closed = true;
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      try { es.close(); } catch {}
    };
    const handleMsg = (msg) => {
      if (closed || !msg) return;
      onUpdate(msg);
      if (msg.status === "done") { stopAll(); onDone(msg); }
      else if (msg.status === "error") { stopAll(); onError(msg.error || "Job failed"); }
    };
    const startPollFallback = () => {
      if (closed || pollTimer) return;
      pollTimer = setInterval(async () => {
        if (closed) return;
        try {
          const r = await fetch(apiUrl(`/api/export/${encodeURIComponent(jobId)}`));
          if (r.ok) handleMsg(await r.json());
        } catch {}
      }, 1500);
    };
    const es = new EventSource(apiUrl(`/api/export/${encodeURIComponent(jobId)}/events`));
    es.onmessage = (ev) => {
      try { handleMsg(JSON.parse(ev.data)); } catch {}
    };
    es.onerror = () => {
      try { es.close(); } catch {}
      startPollFallback();
    };
  }

  $("runEnhanceBtn").addEventListener("click", async () => {
    if (!state.media) return;
    const btn = $("runEnhanceBtn"); btn.disabled = true;
    $("enhProgress").classList.remove("hidden"); $("dlEnhancedLink").classList.add("hidden");
    $("enhFill").style.width = "4%"; $("enhLabel").textContent = "Starting…";
    try {
      const res = await fetch(apiUrl("/api/enhance"), {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ media_id: state.media.id, ...state.enhance }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Enhance failed");
      watchExportJob(data.job.id, {
        onUpdate: (msg) => {
          $("enhFill").style.width = `${msg.progress || 0}%`;
          $("enhLabel").textContent = `${Math.round(msg.progress || 0)}% · ${msg.phase || ""}`;
        },
        onDone: (msg) => {
          btn.disabled = false;
          state.enhancedUrl = msg.url; state.enhance.enabled = true;
          syncCompareVideos(); syncEnhanceUI();
          $("dlEnhancedLink").href = apiUrl(msg.url); $("dlEnhancedLink").classList.remove("hidden");
          scheduleSessionSave(); toast("Enhanced video ready");
        },
        onError: (errMsg) => { btn.disabled = false; toast(errMsg || "Enhance failed", "err"); },
      });
    } catch (err) { btn.disabled = false; toast(err.message, "err"); }
  });

  // PAGE 4: EXPORT (4K + 60fps + Enhance + Green Screen + SRT)
  document.querySelectorAll("#resGroup .chip").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#resGroup .chip").forEach((c) => c.classList.remove("active"));
    b.classList.add("active"); state.exportRes = b.dataset.res;
  }));
  document.querySelectorAll("#fpsGroup .chip").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#fpsGroup .chip").forEach((c) => c.classList.remove("active"));
    b.classList.add("active"); state.exportFps = Number(b.dataset.fps);
  }));
  $("expEnhanceToggle").addEventListener("click", () => { state.enhance.enabled = !state.enhance.enabled; syncEnhanceUI(); scheduleSessionSave(); });
  $("expGsToggle").addEventListener("click", () => { state.style.green_screen = !state.style.green_screen; syncStyleUI(); savePrefs(); });

  $("exportSrtBtn").addEventListener("click", async () => {
    if (!state.media || !state.words.length) return toast("No captions", "err");
    try {
      const res = await fetch(apiUrl("/api/export/srt"), {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ media_id: state.media.id, words: state.words, words_per_line: state.style.words_per_line, cuts: state.cuts }),
      });
      if (!res.ok) throw new Error("SRT export failed");
      const blobUrl = URL.createObjectURL(await res.blob());
      const a = document.createElement("a"); a.href = blobUrl; a.download = "caption-da.srt"; a.click();
      setTimeout(() => URL.revokeObjectURL(blobUrl), 2000);
      toast("SRT saved");
    } catch (err) { toast(err.message, "err"); }
  });

  $("exportMp4Btn").addEventListener("click", async () => {
    if (!state.media) return;
    const btn = $("exportMp4Btn"); btn.disabled = true;
    $("exportProgress").classList.remove("hidden"); $("downloadMp4Link").classList.add("hidden");
    $("epFill").style.width = "2%"; $("epLabel").textContent = "Starting…";
    try {
      const res = await fetch(apiUrl("/api/export/mp4"), {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          media_id: state.media.id, words: state.words, cuts: state.cuts, style: state.style,
          aspect: state.aspect, resolution: state.exportRes, fps: state.exportFps,
          green_screen: state.style.green_screen, green_color: state.style.green_color,
          enhance: state.enhance,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Export failed");
      watchExportJob(data.job.id, {
        onUpdate: (msg) => {
          $("epFill").style.width = `${msg.progress || 0}%`;
          $("epLabel").textContent = `${Math.round(msg.progress || 0)}% · ${msg.phase || ""}`;
        },
        onDone: (msg) => {
          btn.disabled = false;
          const link = $("downloadMp4Link"); link.href = apiUrl(msg.url); link.classList.remove("hidden");
          toast("Export ready");
        },
        onError: (errMsg) => { btn.disabled = false; toast(errMsg || "Export failed", "err"); },
      });
    } catch (err) { btn.disabled = false; toast(err.message, "err"); }
  });

  // Shortcuts
  window.addEventListener("keydown", (e) => {
    const inInput = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName);
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") { if (inInput) return; e.preventDefault(); e.shiftKey ? redo() : undo(); return; }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "e") { if (!state.media) return; e.preventDefault(); goPage("export"); return; }
    if (inInput || !state.media || state.page !== "edit") return;
    if (e.code === "Space") { e.preventDefault(); togglePlay(); }
    else if (e.key === "ArrowLeft") mediaEl.currentTime = Math.max(0, mediaEl.currentTime - 1);
    else if (e.key === "ArrowRight") mediaEl.currentTime = Math.min(state.media.duration, mediaEl.currentTime + 1);
    else if ((e.key === "Backspace" || e.key === "Delete") && state.selectedBlockKey) {
      const target = buildGroups().find((g) => `${g.start}_${g.end}` === state.selectedBlockKey);
      if (target) { e.preventDefault(); deleteCaptionGroup(target); }
    }
  });
  $("undoBtn").addEventListener("click", undo);
  $("redoBtn").addEventListener("click", redo);
})();
