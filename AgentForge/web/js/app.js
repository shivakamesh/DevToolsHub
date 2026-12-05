/* AgentForge - no-code custom agent builder (front-end). */
(() => {
  "use strict";

  const DRAFT_KEY = "agentforge:draft";
  const LIB_KEY = "agentforge:library";
  const MAX_KNOWLEDGE = 60000;
  const PROVIDERS = window.PROVIDERS;

  let META = null;
  let DEFAULTS = null;
  let state = null;
  let currentId = null;
  let stepIndex = 0;
  let dirty = false;
  let tested = false;
  let pgHistory = [];
  let pgBusy = false;

  // ---------------------------------------------------------------- helpers
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const clone = (o) => JSON.parse(JSON.stringify(o));
  const isObj = (v) => v && typeof v === "object" && !Array.isArray(v);

  function deepMerge(base, over) {
    const out = clone(base);
    if (!isObj(over)) return out;
    for (const [k, v] of Object.entries(over)) {
      out[k] = isObj(v) && isObj(out[k]) ? deepMerge(out[k], v) : clone(v);
    }
    return out;
  }
  const getPath = (obj, path) => path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj);
  function setPath(obj, path, value) {
    const keys = path.split(".");
    let o = obj;
    keys.slice(0, -1).forEach((k) => { if (!isObj(o[k])) o[k] = {}; o = o[k]; });
    o[keys[keys.length - 1]] = value;
  }
  function h(tag, attrs = {}, children = []) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "text") el.textContent = v;
      else if (k === "html") el.innerHTML = v;
      else if (k === "class") el.className = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else el.setAttribute(k, v);
    }
    (Array.isArray(children) ? children : [children]).forEach((c) => c != null && el.append(c));
    return el;
  }
  function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
  function newId() { return (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2)); }
  function escapeHtml(s) { return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }

  let toastTimer;
  function toast(msg, isError = false) {
    const t = $("#toast");
    t.textContent = msg;
    t.className = "toast show" + (isError ? " error" : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (t.className = "toast"), isError ? 5000 : 2500);
  }

  // "server" = python server.py is serving the app; "browser" = static hosting, js/local-api.js does the work.
  let apiMode = "server";

  async function detectApiMode() {
    if (!window.AgentForgeLocal) return "server";
    if (location.protocol === "file:") return "browser";
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 3000);
    try {
      const res = await fetch("/api/health", { signal: ctrl.signal, cache: "no-store" });
      const data = res.ok && (res.headers.get("Content-Type") || "").includes("json") ? await res.json() : null;
      return data && data.ok && data.mode !== "browser" ? "server" : "browser";
    } catch { return "browser"; } finally { clearTimeout(timer); }
  }

  async function api(path, body) {
    const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    const res = apiMode === "browser" ? await window.AgentForgeLocal.handle(path, body) : await fetch(path, opts);
    if (!res.ok) {
      let msg = `${res.status} ${res.statusText}`;
      try { msg = (await res.json()).error || msg; } catch { /* not JSON */ }
      throw new Error(msg);
    }
    return res;
  }

  function saveBlob(blob, filename) {
    const a = h("a", { href: URL.createObjectURL(blob), download: filename });
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  }

  function renderMarkdown(text) {
    const blocks = [];
    let src = escapeHtml(text).replace(/```(\w*)\n?([\s\S]*?)```/g, (_, lang, code) => { blocks.push(`<pre><code>${code}</code></pre>`); return `\u0000${blocks.length - 1}\u0000`; });
    src = src.replace(/`([^`\n]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>")
      .replace(/^#{1,6} (.*)$/gm, "<strong>$1</strong>")
      .replace(/^\s*[-*] (.*)$/gm, "• $1")
      .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    src = src.split(/\n{2,}/).map((p) => `<p>${p.replace(/\n/g, "<br>")}</p>`).join("");
    return src.replace(/\u0000(\d+)\u0000/g, (_, i) => blocks[+i]);
  }

  // ---------------------------------------------------------------- persistence
  const saveDraft = debounce(() => {
    localStorage.setItem(DRAFT_KEY, JSON.stringify({ id: currentId, step: stepIndex, config: state }));
  }, 300);
  const loadLibrary = () => { try { return JSON.parse(localStorage.getItem(LIB_KEY) || "[]"); } catch { return []; } };
  function storeLibrary(items) {
    localStorage.setItem(LIB_KEY, JSON.stringify(items));
    $("#libCount").textContent = items.length;
  }
  function exportableConfig(cfg) {
    const c = clone(cfg);
    if (c.model) delete c.model.api_key;
    return c;
  }

  function loadConfig(cfg, id = null) {
    state = deepMerge(DEFAULTS, cfg || {});
    currentId = id;
    dirty = false;
    tested = false;
    renderAll();
    pgReset();
    saveDraft();
  }

  // ---------------------------------------------------------------- change handling
  function onChange(path) {
    dirty = true;
    $$(`[data-out="${path}"]`).forEach((o) => (o.textContent = getPath(state, path)));
    if (path === "avatar") renderEmoji();
    if (path === "knowledge") updateKnowledgeMeter();
    saveDraft();
    updatePreview();
    if (stepIndex === stepCount() - 1) renderValidation();
  }

  function bindFields() {
    $$("[data-path]").forEach((el) => {
      const evt = el.type === "checkbox" || el.tagName === "SELECT" ? "change" : "input";
      el.addEventListener(evt, () => {
        let value;
        if (el.type === "checkbox") value = el.checked;
        else if (el.type === "range" || el.type === "number") value = el.value === "" ? 0 : Number(el.value);
        else value = el.value;
        setPath(state, el.dataset.path, value);
        onChange(el.dataset.path);
      });
    });
  }

  function renderFields() {
    $$("[data-path]").forEach((el) => {
      const v = getPath(state, el.dataset.path);
      if (el.type === "checkbox") el.checked = !!v;
      else el.value = v == null ? "" : v;
    });
    $$("[data-out]").forEach((o) => (o.textContent = getPath(state, o.dataset.out)));
  }

  function renderAll() {
    renderFields();
    renderEmoji();
    $$("[data-chips]").forEach(renderChips);
    $$("[data-list]").forEach(renderList);
    renderKnowledge();
    renderExamples();
    renderProviders();
    renderTools();
    updatePreview();
  }

  // ---------------------------------------------------------------- steps
  const steps = () => $$(".step");
  const stepCount = () => steps().length;

  function buildStepNav() {
    const nav = $("#stepNav");
    steps().forEach((s, i) => {
      nav.appendChild(h("button", { class: "step-link", "data-index": i, onclick: () => showStep(i) }, [
        h("span", { class: "num", text: s.dataset.icon }), h("span", { class: "label", text: s.dataset.title }),
      ]));
    });
  }

  function showStep(i) {
    stepIndex = Math.max(0, Math.min(stepCount() - 1, i));
    steps().forEach((s, j) => s.classList.toggle("active", j === stepIndex));
    $$(".step-link").forEach((l, j) => { l.classList.toggle("active", j === stepIndex); l.classList.toggle("done", j < stepIndex); });
    $("#btnPrev").style.visibility = stepIndex === 0 ? "hidden" : "visible";
    $("#btnNext").style.visibility = stepIndex === stepCount() - 1 ? "hidden" : "visible";
    $("#btnNext").textContent = stepIndex === stepCount() - 2 ? "Test & download →" : "Next →";
    $(".editor").scrollTop = 0;
    if (stepIndex === stepCount() - 1) { renderValidation(); if (!$("#pgChat").children.length) pgReset(); }
    saveDraft();
  }

  function switchView(name) {
    $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.view === name));
    $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${name}`));
    if (name === "library") renderLibrary();
    if (name !== "help") pauseAllVideos();
  }

  // ---------------------------------------------------------------- help videos
  const DEMOS = window.DEMO_VIDEOS || [];
  const YT_SECTIONS = window.YOUTUBE_SECTIONS || [];
  const YT_INDEX = {};
  YT_SECTIONS.forEach((s) => s.videos.forEach((v) => { YT_INDEX[v.id] = v; }));
  const ytWatch = (id) => `https://www.youtube.com/watch?v=${encodeURIComponent(id)}`;
  const ytSearch = (q) => `https://www.youtube.com/results?search_query=${encodeURIComponent(q)}`;
  let modalReturnFocus = null;

  function pauseAllVideos() { $$("video").forEach((v) => { if (!v.paused) v.pause(); }); }
  const demoForStep = (step) => DEMOS.find((d) => d.steps.includes(step));

  function relatedYouTube(stepNames) {
    const ids = [];
    stepNames.forEach((s) => ((window.STEP_YOUTUBE || {})[s] || []).forEach((id) => { if (!ids.includes(id)) ids.push(id); }));
    return ids.map((id) => YT_INDEX[id]).filter(Boolean).slice(0, 4);
  }

  function ytCard(v) {
    return h("a", {
      class: "yt-card", href: ytWatch(v.id), target: "_blank", rel: "noopener", "data-yt": v.id, title: `${v.title} — ${v.channel}`,
      onclick: (e) => { if (e.ctrlKey || e.metaKey || e.shiftKey) return; e.preventDefault(); openYouTube(v); },
    }, [
      h("div", { class: "yt-thumb" }, [
        h("img", { src: `https://i.ytimg.com/vi/${encodeURIComponent(v.id)}/hqdefault.jpg`, alt: "", loading: "lazy",
          onerror: (e) => e.target.parentElement.classList.add("noimg") }),
        h("span", { class: "yt-play", text: "▶" }),
      ]),
      h("div", { class: "yt-meta" }, [h("b", { text: v.title }), h("span", { text: v.channel })]),
    ]);
  }

  function demoCard(d) {
    return h("div", { class: "demo-card", "data-demo": d.id }, [
      h("video", { src: d.file, controls: "", preload: "metadata", playsinline: "" }),
      h("div", { class: "demo-meta" }, [
        h("div", { class: "demo-title" }, [h("b", { text: d.title }), h("span", { class: "dur", text: d.duration })]),
        h("p", { text: d.blurb }),
        h("button", { class: "btn small", type: "button", text: "⛶ Watch larger", onclick: () => openDemo(d, { playlist: true }) }),
      ]),
    ]);
  }

  function renderHelpVideos() {
    const root = $("#helpVideos");
    if (!root) return;
    root.replaceChildren(
      h("h2", { text: "🎬 Sample videos – AgentForge walkthrough" }),
      h("p", { class: "hint", text: "Short screen recordings of this app, from template to download. The AI replies in the recordings are simulated so the videos work without a model – your agent answers with the model you choose." }),
      h("div", { class: "demo-grid" }, DEMOS.map(demoCard)),
      h("h2", { text: "▶ Learn more on YouTube" }),
      h("p", { class: "hint", html: "Hand-picked free tutorials from other creators. These are <b>third-party videos hosted on YouTube</b> (not affiliated with AgentForge). They load only when you click one and play in YouTube's privacy-enhanced player. <b>Ctrl+click</b> opens a video in a new tab. Internet access is needed." }),
      ...YT_SECTIONS.map((s) => h("div", { class: "yt-section", id: `yt-${s.id}` }, [
        h("h3", { text: `${s.icon} ${s.title}` }),
        h("div", { class: "yt-grid" }, s.videos.map(ytCard)),
      ])),
      h("h3", { text: "🔎 Search YouTube for more" }),
      h("div", { class: "yt-searches" }, (window.YOUTUBE_SEARCHES || []).map((q) =>
        h("a", { class: "chip", href: ytSearch(q), target: "_blank", rel: "noopener", text: `🔎 ${q}` }))),
    );
  }

  function openModal(title, player, externalUrl, footer) {
    const m = $("#videoModal");
    if (m.hidden) modalReturnFocus = document.activeElement;
    $("#vmTitle").textContent = title;
    const ext = $("#vmExternal");
    ext.hidden = !externalUrl;
    if (externalUrl) ext.href = externalUrl;
    $("#vmPlayer").replaceChildren(player);
    $("#vmRelated").replaceChildren(...footer);
    $("#vmRelated").hidden = !footer.length;
    m.hidden = false;
    $("#vmClose").focus();
  }

  function closeModal() {
    const m = $("#videoModal");
    if (m.hidden) return;
    m.hidden = true;
    $("#vmPlayer").replaceChildren(); // removing the player stops playback
    $("#vmRelated").replaceChildren();
    if (modalReturnFocus && document.contains(modalReturnFocus)) modalReturnFocus.focus();
  }

  function openDemo(d, opts = {}) {
    pauseAllVideos();
    const video = h("video", { src: d.file, controls: "", autoplay: "", playsinline: "" });
    const next = DEMOS[DEMOS.indexOf(d) + 1];
    if (opts.playlist && next) video.addEventListener("ended", () => openDemo(next, opts));
    const footer = [h("div", { class: "vm-row" }, [
      h("span", { class: "vm-label", text: "Walkthrough:" }),
      ...DEMOS.map((x) => h("button", { class: "chip" + (x === d ? " active" : ""), type: "button", text: x.title, onclick: () => openDemo(x, opts) })),
    ])];
    const related = relatedYouTube(opts.step ? [opts.step] : d.steps);
    if (related.length) {
      footer.push(h("div", { class: "vm-row" }, [
        h("span", { class: "vm-label", text: "Related on YouTube:" }),
        ...related.map((v) => h("button", { class: "chip", type: "button", title: v.channel, text: `▶ ${v.title}`, onclick: () => openYouTube(v) })),
      ]));
    }
    openModal(`${d.title} (${d.duration})`, video, null, footer);
  }

  function openYouTube(v) {
    pauseAllVideos();
    const frame = h("iframe", {
      src: `https://www.youtube-nocookie.com/embed/${encodeURIComponent(v.id)}?autoplay=1&rel=0`,
      title: v.title, allow: "autoplay; encrypted-media; picture-in-picture; fullscreen", allowfullscreen: "",
      referrerpolicy: "strict-origin-when-cross-origin",
    });
    openModal(`${v.title} — ${v.channel}`, frame, ytWatch(v.id), [
      h("p", { class: "vm-note", text: "Third-party video from YouTube. If it doesn't load (for example on a restricted network), use “Open on YouTube ↗”." }),
    ]);
  }

  function addStepVideoButtons() {
    steps().forEach((s) => {
      const d = demoForStep(s.dataset.step);
      const title = $("h2", s);
      if (!d || !title || $(".step-head", s)) return;
      const head = h("div", { class: "step-head" });
      title.replaceWith(head);
      head.append(title, h("button", {
        class: "btn small watch-btn", type: "button", text: "🎬 Watch how", title: `Watch: ${d.title}`,
        onclick: () => openDemo(d, { step: s.dataset.step }),
      }));
    });
  }

  // ---------------------------------------------------------------- widgets
  function renderTemplates() {
    const grid = $("#templateGrid");
    window.AGENT_TEMPLATES.forEach((t) => {
      grid.appendChild(h("button", { class: "template", type: "button", onclick: () => applyTemplate(t) }, [
        h("div", { class: "ti", text: t.icon }), h("b", { text: t.title }), h("small", { text: t.blurb }),
      ]));
    });
  }

  function applyTemplate(t) {
    if (dirty && !confirm(`Replace the current settings with the “${t.title}” template?`)) return;
    loadConfig(t.config, null);
    toast(`Template “${t.title}” loaded – customise it in the next steps.`);
    showStep(1);
  }

  function renderEmoji() {
    const row = $("#emojiRow");
    row.innerHTML = "";
    window.AGENT_EMOJIS.forEach((e) => {
      row.appendChild(h("button", {
        type: "button", text: e, class: state.avatar === e ? "active" : "",
        onclick: () => { state.avatar = e; $("[data-path=avatar]").value = e; onChange("avatar"); },
      }));
    });
  }

  function renderChips(box) {
    const path = box.dataset.chips;
    const selected = getPath(state, path) || [];
    const options = [...new Set([...box.dataset.options.split(","), ...selected])];
    box.innerHTML = "";
    const toggle = (o) => {
      const cur = getPath(state, path) || [];
      setPath(state, path, cur.includes(o) ? cur.filter((x) => x !== o) : [...cur, o]);
      renderChips(box);
      onChange(path);
    };
    options.forEach((o) => box.appendChild(h("button", { type: "button", class: "chip" + (selected.includes(o) ? " active" : ""), text: o, onclick: () => toggle(o) })));
    const add = h("input", { class: "chip-add", placeholder: "+ custom, Enter" });
    add.addEventListener("keydown", (e) => {
      const v = add.value.trim();
      if (e.key !== "Enter" || !v) return;
      e.preventDefault();
      const cur = getPath(state, path) || [];
      if (!cur.includes(v)) setPath(state, path, [...cur, v]);
      renderChips(box);
      onChange(path);
      $(".chip-add", box).focus();
    });
    box.appendChild(add);
  }

  function renderList(box) {
    const path = box.dataset.list;
    const max = Number(box.dataset.max || 50);
    const items = getPath(state, path) || [];
    box.innerHTML = "";
    const addItem = () => {
      const arr = [...(getPath(state, path) || [])];
      if (arr.length >= max) return toast(`Maximum ${max} items.`);
      arr.push("");
      setPath(state, path, arr);
      renderList(box);
      const inputs = $$("input", box);
      inputs[inputs.length - 1].focus();
    };
    items.forEach((val, i) => {
      const input = h("input", { value: val, placeholder: box.dataset.placeholder || "" });
      input.addEventListener("input", () => { const arr = [...getPath(state, path)]; arr[i] = input.value; setPath(state, path, arr); onChange(path); });
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addItem(); } });
      const rm = h("button", { type: "button", class: "icon-btn", title: "Remove", text: "✕", onclick: () => {
        const arr = [...getPath(state, path)]; arr.splice(i, 1); setPath(state, path, arr); renderList(box); onChange(path);
      } });
      box.appendChild(h("div", { class: "list-row" }, [input, rm]));
    });
    if (items.length < max) box.appendChild(h("div", {}, h("button", { type: "button", class: "btn small", text: "＋ Add", onclick: addItem })));
  }

  // ---------------------------------------------------------------- knowledge
  function knowledgeChars() { return state.knowledge.reduce((n, k) => n + (k.content || "").length, 0); }
  function updateKnowledgeMeter() {
    const used = knowledgeChars();
    const pct = Math.min(100, (used / MAX_KNOWLEDGE) * 100);
    const bar = $("#knowledgeMeter");
    bar.style.width = pct + "%";
    bar.style.background = used > MAX_KNOWLEDGE ? "var(--bad)" : pct > 80 ? "var(--warn)" : "var(--ok)";
    $("#knowledgeSize").textContent = `${used.toLocaleString()} / ${MAX_KNOWLEDGE.toLocaleString()} chars` + (used > MAX_KNOWLEDGE ? " – extra will be truncated" : "");
  }

  function renderKnowledge() {
    const list = $("#knowledgeList");
    list.innerHTML = "";
    if (!state.knowledge.length) list.appendChild(h("div", { class: "empty", text: "No knowledge yet – add text or upload files. (Optional)" }));
    state.knowledge.forEach((k, i) => {
      const meta = h("div", { class: "meta", text: `${(k.content || "").length.toLocaleString()} characters` });
      const title = h("input", { value: k.title || "", placeholder: "Title, e.g. Return policy" });
      title.addEventListener("input", () => { state.knowledge[i].title = title.value; onChange("knowledge"); });
      const ta = h("textarea", { rows: 7, placeholder: "Paste reference text here…" });
      ta.value = k.content || "";
      ta.addEventListener("input", () => { state.knowledge[i].content = ta.value; meta.textContent = `${ta.value.length.toLocaleString()} characters`; onChange("knowledge"); });
      const rm = h("button", { type: "button", class: "icon-btn", title: "Remove", text: "✕", onclick: () => { state.knowledge.splice(i, 1); renderKnowledge(); onChange("knowledge"); } });
      list.appendChild(h("div", { class: "card" }, [h("div", { class: "card-head" }, [title, rm]), ta, meta]));
    });
    updateKnowledgeMeter();
  }

  async function uploadKnowledge(files) {
    let added = 0;
    for (const f of files) {
      if (f.size > 2 * 1024 * 1024) { toast(`${f.name} is larger than 2 MB – skipped.`, true); continue; }
      const text = await f.text();
      if (text.includes("\u0000")) { toast(`${f.name} doesn't look like a text file – skipped.`, true); continue; }
      state.knowledge.push({ title: f.name, content: text });
      added++;
    }
    if (added) { renderKnowledge(); onChange("knowledge"); toast(`Added ${added} file(s).`); }
  }

  // ---------------------------------------------------------------- examples
  function renderExamples() {
    const list = $("#exampleList");
    list.innerHTML = "";
    if (!state.examples.length) list.appendChild(h("div", { class: "empty", text: "No examples yet. Add a sample question and the ideal answer. (Optional)" }));
    state.examples.forEach((ex, i) => {
      const u = h("textarea", { rows: 2, placeholder: "User says…" }); u.value = ex.user || "";
      const a = h("textarea", { rows: 4, placeholder: "Agent ideally answers…" }); a.value = ex.assistant || "";
      u.addEventListener("input", () => { state.examples[i].user = u.value; onChange("examples"); });
      a.addEventListener("input", () => { state.examples[i].assistant = a.value; onChange("examples"); });
      const rm = h("button", { type: "button", class: "icon-btn", title: "Remove", text: "✕", onclick: () => { state.examples.splice(i, 1); renderExamples(); onChange("examples"); } });
      list.appendChild(h("div", { class: "card" }, [h("div", { class: "card-head" }, [h("b", { text: `Example ${i + 1}` }), h("div", { class: "spacer" }), rm]), u, a]));
    });
  }

  // ---------------------------------------------------------------- model
  function renderProviders() {
    const grid = $("#providerGrid");
    grid.innerHTML = "";
    Object.entries(PROVIDERS).forEach(([id, p]) => {
      grid.appendChild(h("button", { type: "button", class: "provider" + (state.model.provider === id ? " active" : ""), onclick: () => selectProvider(id) }, [
        h("b", { text: p.label }), h("small", { text: p.sub }), h("div", {}, h("span", { class: "pill" + (p.free ? " free" : ""), text: p.free ? "Free option" : "Your own key" })),
      ]));
    });
    renderProviderInfo();
  }

  function renderProviderInfo() {
    const p = PROVIDERS[state.model.provider] || PROVIDERS.ollama;
    $("#providerHelp").innerHTML = p.help;
    $("#modelLabel").textContent = p.modelLabel || "Model name";
    $("#baseLabel").textContent = p.baseLabel || "Base URL (leave empty for default)";
    $("#baseUrl").placeholder = p.base || "https://…";
    $("#envField").style.display = p.key || state.model.provider === "openai_compatible" ? "" : "none";
    $("#versionField").style.display = p.version ? "" : "none";
    $("#btnDetectModels").style.display = ["ollama", "lmstudio", "gemini", "groq", "openrouter", "openai", "openai_compatible"].includes(state.model.provider) ? "" : "none";
    fillModelSuggestions(p.models);
  }

  function fillModelSuggestions(models) {
    const dl = $("#modelSuggestions");
    dl.innerHTML = "";
    models.forEach((m) => dl.appendChild(h("option", { value: m })));
  }

  function selectProvider(id) {
    if (state.model.provider === id) return;
    const p = PROVIDERS[id];
    state.model.provider = id;
    state.model.model = p.models[0] || "";
    state.model.base_url = "";
    state.model.api_key_env = p.env || "";
    state.model.api_version = p.version ? "2024-10-21" : "";
    renderFields();
    renderProviders();
    onChange("model.provider");
  }

  async function detectModels() {
    const btn = $("#btnDetectModels");
    btn.disabled = true;
    try {
      const res = await api("/api/models", { provider: state.model.provider, base_url: state.model.base_url, api_key: $("#pgKey").value || null });
      const { models } = await res.json();
      if (!models.length) { toast("No models found. Download one first (e.g. ollama pull llama3.2).", true); return; }
      fillModelSuggestions(models);
      if (!models.includes(state.model.model)) { state.model.model = models[0]; renderFields(); onChange("model.model"); }
      toast(`Found ${models.length} model(s) – pick one from the Model name list.`);
    } catch (e) {
      toast(e.message, true);
    } finally { btn.disabled = false; }
  }

  // ---------------------------------------------------------------- tools
  function renderTools() {
    const rows = $("#toolRows");
    rows.innerHTML = "";
    const yes = (b) => h("td", { class: "c", text: b ? "✔" : "—" });
    Object.entries(META.tools).forEach(([name, desc]) => {
      const cb = h("input", { type: "checkbox" });
      cb.checked = state.tools.builtin.includes(name);
      cb.addEventListener("change", () => {
        state.tools.builtin = cb.checked ? [...new Set([...state.tools.builtin, name])] : state.tools.builtin.filter((t) => t !== name);
        onChange("tools.builtin");
      });
      rows.appendChild(h("tr", {}, [h("td", {}, cb), h("td", {}, h("code", { text: name })), h("td", { text: desc }),
        yes(true), yes(META.browser_tools.includes(name)), yes(META.playground_tools.includes(name))]));
    });
    const grid = $("#copilotTools");
    grid.innerHTML = "";
    META.copilot_tools.forEach((name) => {
      const cb = h("input", { type: "checkbox" });
      cb.checked = state.tools.copilot.includes(name);
      cb.addEventListener("change", () => {
        state.tools.copilot = cb.checked ? [...new Set([...state.tools.copilot, name])] : state.tools.copilot.filter((t) => t !== name);
        onChange("tools.copilot");
      });
      grid.appendChild(h("label", {}, [cb, h("span", { text: name })]));
    });
  }

  // ---------------------------------------------------------------- preview & validation
  function validationIssues() {
    const errors = [];
    const m = state.model;
    if (!state.name.trim()) errors.push("Give your agent a name (Identity step).");
    if (!m.model.trim()) errors.push("Choose a model (Model step).");
    if ((PROVIDERS[m.provider] || {}).needsBase && !m.base_url.trim()) errors.push("Enter the endpoint / base URL for your provider (Model step).");
    if (!Object.values(state.exports).some(Boolean)) errors.push("Select at least one download format.");
    return errors;
  }

  function renderValidation() {
    const errs = validationIssues();
    const box = $("#validation");
    box.hidden = !errs.length;
    box.innerHTML = errs.length ? "<b>Before downloading:</b><br>" + errs.map((e) => "• " + escapeHtml(e)).join("<br>") : "";
    $("#btnDownload").disabled = !!errs.length;
  }

  const fetchPrompt = debounce(async () => {
    try {
      const { prompt } = await (await api("/api/prompt", { config: state })).json();
      $("#pvPrompt").textContent = prompt;
      $("#pvTokens").textContent = `≈ ${Math.ceil(prompt.length / 4).toLocaleString()} tokens`;
    } catch (e) { $("#pvPrompt").textContent = "Preview unavailable: " + e.message; }
  }, 350);

  function updatePreview() {
    const p = PROVIDERS[state.model.provider] || {};
    document.documentElement.style.setProperty("--accent", state.theme_color || "#6d5efc");
    $("#pvAvatar").textContent = state.avatar || "🤖";
    $("#pvName").textContent = state.name || "Unnamed agent";
    $("#pvDesc").textContent = state.description || "No description yet";
    const tags = $("#pvTags");
    tags.innerHTML = "";
    const tag = (t, cls = "") => tags.appendChild(h("span", { class: "tag " + cls, text: t }));
    tag(`${p.label || state.model.provider} · ${state.model.model || "no model"}`, p.free ? "free" : "");
    if (state.tools.builtin.length) tag(`${state.tools.builtin.length} tool(s)`);
    if (state.knowledge.length) tag(`${state.knowledge.length} knowledge doc(s)`);
    if (state.examples.length) tag(`${state.examples.length} example(s)`);
    tag(state.memory.enabled ? `memory: ${state.memory.max_turns} turns` : "no memory");

    const ins = state.instructions;
    const checks = [
      [!!state.name.trim(), "Name", true],
      [!!state.persona.role.trim(), "Role defined"],
      [!!(ins.custom.trim() || ins.rules_do.some((r) => r.trim()) || ins.rules_dont.some((r) => r.trim())), "Instructions or rules"],
      [!!state.model.model.trim() && !((p.needsBase) && !state.model.base_url.trim()), "Model configured", true],
      [state.knowledge.length > 0, "Knowledge (optional)"],
      [state.examples.length > 0, "Examples (optional)"],
      [tested, "Tested in playground"],
    ];
    $("#pvChecklist").innerHTML = "";
    checks.forEach(([ok, label, required]) => $("#pvChecklist").appendChild(h("li", { class: ok ? "ok" : required ? "err" : "todo", text: label })));
    fetchPrompt();
  }

  // ---------------------------------------------------------------- playground
  function pgAdd(role, text) {
    const div = h("div", { class: "msg " + role });
    if (role === "assistant") div.innerHTML = renderMarkdown(text); else div.textContent = text;
    $("#pgChat").appendChild(div);
    $("#pgChat").scrollTop = $("#pgChat").scrollHeight;
    return div;
  }

  function pgReset() {
    pgHistory = [];
    const chat = $("#pgChat");
    chat.innerHTML = "";
    if (state.greeting) pgAdd("assistant", state.greeting);
    const starters = state.starters.filter((s) => s.trim());
    if (starters.length) chat.appendChild(h("div", { class: "starters" }, starters.map((s) => h("button", { type: "button", class: "chip", text: s, onclick: () => pgSend(s) }))));
    const p = PROVIDERS[state.model.provider] || {};
    if (p.key && !$("#pgKey").value) pgAdd("tool", `ℹ️ ${p.label} needs an API key to test. Paste it in the box above – it is used only for this test and never saved.`);
    if (apiMode === "browser" && state.model.provider === "ollama") pgAdd("tool", `ℹ️ This page talks to Ollama directly from your browser. If the test fails, set the environment variable OLLAMA_ORIGINS=${location.origin} (or *) and restart Ollama.`);
    if (apiMode === "browser" && state.model.provider === "lmstudio") pgAdd("tool", "ℹ️ This page talks to LM Studio directly from your browser – turn on “Enable CORS” in LM Studio's server settings.");
    const offline = state.tools.builtin.filter((t) => !META.playground_tools.includes(t));
    if (offline.length) pgAdd("tool", `ℹ️ Tools ${offline.join(", ")} work in the downloaded terminal app but are disabled in this playground.`);
  }

  async function pgSend(textArg) {
    const input = $("#pgInput");
    const text = (textArg != null ? textArg : input.value).trim();
    if (!text || pgBusy) return;
    pgBusy = true;
    $("#btnPgSend").disabled = true;
    input.value = "";
    const st = $(".starters", $("#pgChat"));
    if (st) st.remove();
    pgAdd("user", text);
    const pending = pgAdd("assistant", "");
    pending.innerHTML = '<span class="typing">thinking…</span>';
    try {
      const res = await api("/api/chat", { config: exportableConfig(state), history: pgHistory, message: text, api_key: $("#pgKey").value || null });
      const { reply, tool_events } = await res.json();
      (tool_events || []).forEach((ev) => $("#pgChat").insertBefore(
        h("div", { class: "msg tool", text: `🔧 ${ev.tool}(${JSON.stringify(ev.arguments)}) → ${ev.result.slice(0, 200)}` }), pending));
      pending.innerHTML = renderMarkdown(reply || "(empty reply)");
      pgHistory.push({ role: "user", content: text }, { role: "assistant", content: reply });
      if (!tested) { tested = true; updatePreview(); }
    } catch (e) {
      pending.className = "msg error";
      pending.textContent = e.message;
    } finally {
      pgBusy = false;
      $("#btnPgSend").disabled = false;
      input.focus();
    }
  }

  // ---------------------------------------------------------------- export & library
  async function downloadZip(cfg) {
    try {
      const res = await api("/api/export", { config: exportableConfig(cfg) });
      const blob = await res.blob();
      const match = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "");
      saveBlob(blob, match ? match[1] : "agent.zip");
      toast("Agent package downloaded – unzip it and open README.md to get started.");
    } catch (e) { toast("Download failed: " + e.message, true); }
  }

  function downloadJson(cfg) {
    const c = exportableConfig(cfg);
    const slug = (c.name || "agent").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "agent";
    saveBlob(new Blob([JSON.stringify(c, null, 2)], { type: "application/json" }), `${slug}.agent.json`);
  }

  function saveToLibrary() {
    if (!state.name.trim()) return toast("Give your agent a name first.", true);
    const items = loadLibrary();
    const entry = { id: currentId || newId(), updated: new Date().toISOString(), config: exportableConfig(state) };
    const idx = items.findIndex((x) => x.id === entry.id);
    if (idx >= 0) items[idx] = entry; else items.unshift(entry);
    currentId = entry.id;
    storeLibrary(items);
    dirty = false;
    saveDraft();
    toast(`“${state.name}” saved to My Agents.`);
  }

  function renderLibrary() {
    const grid = $("#libraryGrid");
    const items = loadLibrary();
    grid.innerHTML = "";
    if (!items.length) {
      grid.appendChild(h("div", { class: "empty", text: "No saved agents yet. Build one and click “Save to My Agents”." }));
      return;
    }
    items.forEach((item) => {
      const c = item.config;
      const p = PROVIDERS[c.model?.provider] || {};
      const edit = () => {
        if (dirty && !confirm("Open this agent? Unsaved changes in the builder will be lost.")) return;
        loadConfig(c, item.id); switchView("builder"); showStep(1);
      };
      const duplicate = () => {
        const copy = clone(c); copy.name = `${c.name} (copy)`;
        const all = loadLibrary(); all.unshift({ id: newId(), updated: new Date().toISOString(), config: copy });
        storeLibrary(all); renderLibrary();
      };
      const remove = () => {
        if (!confirm(`Delete “${c.name}”? This cannot be undone.`)) return;
        storeLibrary(loadLibrary().filter((x) => x.id !== item.id));
        if (currentId === item.id) currentId = null;
        renderLibrary();
      };
      const card = h("div", { class: "lib-card" }, [
        h("div", { class: "top" }, [h("div", { class: "avatar", text: c.avatar || "🤖" }), h("div", {}, [h("div", { class: "pv-name", text: c.name }), h("div", { class: "pv-desc", text: c.description || "" })])]),
        h("div", { class: "pv-tags" }, [h("span", { class: "tag" + (p.free ? " free" : ""), text: `${p.label || c.model?.provider} · ${c.model?.model}` }), h("span", { class: "tag", text: "Updated " + new Date(item.updated).toLocaleString() })]),
        h("div", { class: "btns" }, [
          h("button", { class: "btn small primary", text: "✎ Edit", onclick: edit }),
          h("button", { class: "btn small", text: "⬇ Download", onclick: () => downloadZip(deepMerge(DEFAULTS, c)) }),
          h("button", { class: "btn small", text: "⧉ Duplicate", onclick: duplicate }),
          h("button", { class: "btn small danger", text: "🗑 Delete", onclick: remove }),
        ]),
      ]);
      card.style.borderTopColor = c.theme_color || "";
      grid.appendChild(card);
    });
  }

  async function importFile(file) {
    try {
      const data = JSON.parse(await file.text());
      if (!isObj(data) || typeof data.name !== "string") throw new Error("This is not an AgentForge agent.json file.");
      ["slug", "exported_at", "created_with"].forEach((k) => delete data[k]);
      if (dirty && !confirm("Import this agent? Unsaved changes in the builder will be lost.")) return;
      loadConfig(data, null);
      switchView("builder");
      showStep(1);
      toast(`Imported “${data.name}”.`);
    } catch (e) { toast("Import failed: " + e.message, true); }
  }

  // ---------------------------------------------------------------- init
  function wireEvents() {
    $$(".tab").forEach((t) => t.addEventListener("click", () => switchView(t.dataset.view)));
    $("#btnPrev").addEventListener("click", () => showStep(stepIndex - 1));
    $("#btnNext").addEventListener("click", () => showStep(stepIndex + 1));
    $("#btnNew").addEventListener("click", () => {
      if (dirty && !confirm("Start a new agent? Unsaved changes will be lost (use “Save to My Agents” first to keep them).")) return;
      loadConfig({}, null); switchView("builder"); showStep(0);
    });
    $("#importFile").addEventListener("change", (e) => { if (e.target.files[0]) importFile(e.target.files[0]); e.target.value = ""; });
    $("#btnAddKnowledge").addEventListener("click", () => { state.knowledge.push({ title: "", content: "" }); renderKnowledge(); onChange("knowledge"); });
    $("#knowledgeFiles").addEventListener("change", (e) => { uploadKnowledge(Array.from(e.target.files)); e.target.value = ""; });
    $("#btnAddExample").addEventListener("click", () => { state.examples.push({ user: "", assistant: "" }); renderExamples(); onChange("examples"); });
    $("#btnDetectModels").addEventListener("click", (e) => { e.preventDefault(); detectModels(); });
    $("#btnPgSend").addEventListener("click", () => pgSend());
    $("#btnPgReset").addEventListener("click", pgReset);
    $("#pgInput").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); pgSend(); } });
    $("#btnDownload").addEventListener("click", () => downloadZip(state));
    $("#btnDownloadJson").addEventListener("click", () => downloadJson(state));
    $("#btnSaveLib").addEventListener("click", saveToLibrary);
    $("#btnCopyPrompt").addEventListener("click", async () => {
      try { await navigator.clipboard.writeText($("#pvPrompt").textContent); toast("Instructions copied."); } catch { toast("Copy failed.", true); }
    });
    $("#btnWatchIntro").addEventListener("click", () => { if (DEMOS.length) openDemo(DEMOS[0], { playlist: true }); });
    $("#btnAllVideos").addEventListener("click", () => switchView("help"));
    $("#vmClose").addEventListener("click", closeModal);
    $("#videoModal").addEventListener("click", (e) => { if (e.target.id === "videoModal") closeModal(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });
    // only one video plays at a time
    document.addEventListener("play", (e) => { $$("video").forEach((v) => { if (v !== e.target && !v.paused) v.pause(); }); }, true);
    wireFullscreen();
  }

  // Browsers only allow full screen after a click, so this is a button rather than automatic.
  function wireFullscreen() {
    const btn = $("#btnFullscreen");
    const root = document.documentElement;
    if (!btn || !(document.fullscreenEnabled || document.webkitFullscreenEnabled)) return;
    const isFull = () => !!(document.fullscreenElement || document.webkitFullscreenElement);
    const sync = () => {
      btn.textContent = isFull() ? "✕ Exit full screen" : "⛶ Full screen";
      btn.title = isFull() ? "Exit full screen (Esc)" : "Full screen";
    };
    btn.hidden = false;
    btn.addEventListener("click", async () => {
      try {
        if (isFull()) await (document.exitFullscreen || document.webkitExitFullscreen).call(document);
        else await (root.requestFullscreen || root.webkitRequestFullscreen).call(root);
      } catch { toast("Full screen is not available here.", true); }
    });
    document.addEventListener("fullscreenchange", sync);
    document.addEventListener("webkitfullscreenchange", sync);
    sync();
  }

  async function init() {
    apiMode = await detectApiMode();
    try {
      META = await (await api("/api/meta")).json();
    } catch {
      document.body.innerHTML = '<div class="help" style="padding:40px"><h2>AgentForge could not start</h2><p>Run it locally with <code>python server.py</code> and open <a href="http://127.0.0.1:8765">http://127.0.0.1:8765</a>.</p></div>';
      return;
    }
    DEFAULTS = META.defaults;
    let draft = null;
    try { draft = JSON.parse(localStorage.getItem(DRAFT_KEY) || "null"); } catch { draft = null; }
    state = deepMerge(DEFAULTS, draft && draft.config);
    currentId = draft ? draft.id : null;

    buildStepNav();
    addStepVideoButtons();
    renderHelpVideos();
    renderTemplates();
    bindFields();
    wireEvents();
    renderAll();
    storeLibrary(loadLibrary());
    showStep(draft ? draft.step || 0 : 0);
  }

  init();
})();
