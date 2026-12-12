/* miniGPT front-end: playground + training dashboard (vanilla JS, no deps) */

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

/* ------------------------------------------------------- model switching */
const REGISTRY = window.MINIGPT_REGISTRY || {};
const state = {
  model: window.MINIGPT_ACTIVE || Object.keys(REGISTRY)[0],
  available: {},
  mode: "chat",
  conversations: [],
  conversationId: null,
  capabilities: {},
};

function promptFor(modelKey) {
  const spec = REGISTRY[modelKey] || {};
  if (!spec.placeholder) {
    spec.placeholder =
      "def train(model, data):\n    # code, trading table ekak hari Romeo line ekak…";
  }
  return spec.placeholder;
}

function setModel(key, { silent = false } = {}) {
  if (!REGISTRY[key] || key === state.model) return;
  state.model = key;
  $$(".model-chip").forEach((chip) =>
    chip.classList.toggle("active", chip.dataset.model === key)
  );
  const picker = $("#model-select");
  if (picker) picker.value = key;
  const context = $("#model-context");
  if (context) context.textContent = (REGISTRY[key] || {}).subtitle || "Local model";
  const accent = (REGISTRY[key] || {}).accent || "#8b5cf6";
  document.documentElement.style.setProperty("--model-accent", accent);
  const area = $("#prompt");
  if (area) {
    area.placeholder = promptFor(key);
    const tag = $("#model-tag");
    if (tag) tag.textContent = `model: ${(REGISTRY[key] || {}).label || key}`;
  }
  applySampling((REGISTRY[key] || {}).sampling);
  if (!silent) toast(`${(REGISTRY[key] || {}).label || key} model එකට මාරු වුණා`);
  const activeChat = state.conversations.find((chat) => chat.id === state.conversationId);
  if (activeChat) {
    activeChat.model = key;
    saveConversations();
    renderConversationList();
  }
  loadSources(key);
  refreshStatus();
}

function applySampling(defaults) {
  if (!defaults) return;
  const map = {
    temperature: "temperature",
    top_k: "top_k",
    top_p: "top_p",
    max_tokens: "max_tokens",
    repetition_penalty: "repetition_penalty",
    no_repeat_ngram: "no_repeat_ngram",
  };
  Object.entries(map).forEach(([key, id]) => {
    const input = document.getElementById(id);
    if (input && defaults[key] !== undefined && defaults[key] !== null) {
      input.value = defaults[key];
      input.dispatchEvent(new Event("input"));
    }
  });
}

function bindModelSwitch() {
  document.querySelectorAll(".model-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      if (chip.classList.contains("unavailable")) {
        toast("This checkpoint is not available in this installation yet.", true);
        return;
      }
      setModel(chip.dataset.model);
    });
  });
  const picker = $("#model-select");
  if (picker) {
    picker.value = state.model;
    picker.addEventListener("change", () => setModel(picker.value));
  }
  const context = $("#model-context");
  if (context) context.textContent = (REGISTRY[state.model] || {}).subtitle || "Local model";
  const area = $("#prompt");
  if (area) area.placeholder = promptFor(state.model);
}

/* -------------------------------------------------- training-data sources */
let sourcesLoadedFor = null;

function domainChip(domain) {
  const labels = {
    shakespeare: "Shakespeare",
    github: "GitHub code",
    "github-code": "GitHub code",
    trading: "Trading data",
    "trading-code": "Trading repos",
    sinhala: "Sinhala text",
    assistant: "Assistant",
    tables: "Dataset tables",
    database: "SQLite",
    knowledge: "Sinhala + knowledge",
  };
  const cls = domain.startsWith("trading")
    ? "trading"
    : ["sinhala", "assistant", "tables", "database", "knowledge"].includes(domain)
      ? "sinhala"
      : domain.replace("-code", "");
  return `<span class="src-lang domain-${cls}">${escapeHtml(labels[domain] || domain)}</span>`;
}

async function loadSources(modelKey) {
  const grid = $("#sources-grid");
  if (!grid || sourcesLoadedFor === modelKey) return;
  sourcesLoadedFor = modelKey;
  try {
    const res = await fetch(`/api/sources?model=${encodeURIComponent(modelKey)}`);
    const data = await res.json();
    const foot = $("#sources-foot");
    if (!data.available) {
      grid.innerHTML = `<p class="muted small">${data.message || "මූලාශ්‍ර තොරතුරු නැහැ."}</p>`;
      if (foot) foot.textContent = "";
      return;
    }
    const cards = [];
    for (const dom of data.domains || []) {
      const mb = (dom.bytes / 1024 / 1024).toFixed(2);
      cards.push(`
        <div class="src-card domain-card">
          <span class="src-head"><b>${escapeHtml(dom.domain)}</b>
            <span class="src-stars">${mb} MB</span></span>
          <span class="src-owner">${escapeHtml(dom.path || "")}</span>
          <span class="src-meta">
            <span class="src-lang">${dom.documents || 0} documents</span>
            <span>merged corpus</span>
          </span>
        </div>`);
    }
    for (const doc of (data.knowledge_sources || []).slice(0, 6)) {
      cards.push(`
        <div class="src-card">
          <span class="src-head"><b>${escapeHtml(truncate(doc.name, 30))}</b>
            <span class="src-stars">${((doc.bytes || 0) / 1048576).toFixed(1)} MB</span></span>
          <span class="src-owner">${escapeHtml(doc.repo || "same repo / generated")}</span>
          <span class="src-meta">
            ${domainChip("sinhala")}
            <span>${escapeHtml(doc.kind || "")}</span>
            <span>${escapeHtml(truncate(doc.license || "", 22))}</span>
          </span>
        </div>`);
    }
    for (const doc of data.trading_documents || []) {
      cards.push(`
        <div class="src-card">
          <span class="src-head"><b>${escapeHtml(truncate(doc.name, 34))}</b>
            <span class="src-stars">${((doc.bytes || 0) / 1024).toFixed(0)} KB</span></span>
          <span class="src-owner">${escapeHtml(doc.origin || "your documents")}</span>
          <span class="src-meta">
            ${domainChip("trading")}
            <span>${escapeHtml(doc.kind || "prose")}</span>
          </span>
        </div>`);
    }
    for (const src of (data.sources || []).slice(0, 6)) {
      const name = src.repo || src.name || "";
      const [owner, repo] = name.includes("/") ? name.split("/") : ["", name];
      cards.push(`
        <a class="src-card" href="${src.url || "#"}" target="_blank" rel="noopener">
          <span class="src-head">
            <b>${escapeHtml(repo)}</b>
            <span class="src-stars">★ ${fmt.num(src.stars)}</span>
          </span>
          <span class="src-owner">${escapeHtml(owner)}</span>
          <span class="src-meta">
            ${domainChip(src.domain || "github-code")}
            <span>${escapeHtml(src.license || "")}</span>
            <span>${((src.bytes || 0) / 1024).toFixed(0)} KB</span>
          </span>
        </a>`);
    }
    grid.innerHTML = cards.join("");
    if (foot) {
      const parts = [];
      if (data.corpus_bytes) parts.push(`${(data.corpus_bytes / 1024 / 1024).toFixed(1)} MB merged corpus`);
      if (data.documents) parts.push(`${data.documents.toLocaleString()} documents`);
      if (data.repos) parts.push(`${data.repos} GitHub repos`);
      if (data.files) parts.push(`${data.files.toLocaleString()} files`);
      if (data.trading_synthetic) parts.push("market tables are synthetic (format teaching, not live prices)");
      if ((data.license_policy || []).length) parts.push(`licences: ${data.license_policy.join(", ")}`);
      foot.textContent = parts.join(" · ");
    }
  } catch (err) {
    grid.innerHTML = `<p class="muted small">මූලාශ්‍ර load කරන්න බැරි වුණා: ${escapeHtml(err.message)}</p>`;
  }
}

function truncate(text, max) {
  const s = String(text || "");
  return s.length > max ? s.slice(0, max - 1) + "…" : s;
}

/* ------------------------------------------------------------------ toast */
let toastTimer;
function toast(message, isError = false) {
  let el = $(".toast");
  if (!el) {
    el = document.createElement("div");
    el.className = "toast";
    document.body.appendChild(el);
  }
  el.textContent = message;
  el.classList.toggle("error", isError);
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 3800);
}

const fmt = {
  num(n) {
    if (n === null || n === undefined) return "—";
    if (n >= 1e6) return (n / 1e6).toFixed(2) + "M";
    if (n >= 1e3) return (n / 1e3).toFixed(1) + "k";
    return String(n);
  },
  fixed(n, d = 3) {
    return n === null || n === undefined || Number.isNaN(n) ? "—" : Number(n).toFixed(d);
  },
};

/* ------------------------------------------------------------ status poll */
async function refreshStatus() {
  try {
    const res = await fetch(`/api/status?model=${encodeURIComponent(state.model)}`);
    const data = await res.json();
    updateStatusChrome(data.model);
    if (document.body.dataset.page === "home") updateHero(data.model);
    if (document.body.dataset.page === "training") updateDashboard(data);
    return data;
  } catch (err) {
    const el = $("#nav-status-text");
    if (el) el.textContent = "offline";
    return null;
  }
}

function updateStatusChrome(model) {
  if (model && model.key) state.model = model.key;
  const wrap = $("#nav-status");
  const text = $("#nav-status-text");
  if (!wrap || !text) return;
  const notice = $("#not-ready");
  const banner = $("#readiness-banner");
  const bannerText = $("#readiness-text");
  if (model && model.ready) {
    wrap.classList.add("ready");
    text.textContent = model.step ? `step ${model.step}` : "model ready";
    if (notice) notice.hidden = true;
    if (banner) banner.hidden = true;
  } else {
    wrap.classList.remove("ready");
    text.textContent = "model unavailable";
    if (notice) notice.hidden = false;
    if (banner) banner.hidden = false;
    if (bannerText) bannerText.textContent = "Selected checkpoint is not available here.";
  }
}

function updateHero(model) {
  if (!model || !model.ready) return;
  const cfg = model.config || {};
  const set = (key, value) => {
    const el = document.querySelector(`[data-stat="${key}"]`);
    if (el) el.textContent = value;
  };
  set("params", fmt.num(model.params));
  set("layers", `${cfg.n_layer} / ${cfg.n_head}`);
  set("context", `${cfg.block_size}`);
  set("val_loss", fmt.fixed(model.val_loss, 3));
  const tag = $("#model-tag");
  if (tag) tag.textContent = `checkpoint: ${model.file} · step ${model.step ?? "?"}`;
}

/* ---------------------------------------------------------------- generate */
const CHAT_STORAGE_KEY = "minigpt-conversations-v1";

function saveConversations() {
  try {
    localStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify(state.conversations.slice(0, 50)));
  } catch (_) {
    toast("Could not save chat history in this browser.", true);
  }
}

function activeConversation() {
  return state.conversations.find((chat) => chat.id === state.conversationId) || null;
}

function renderConversationList() {
  const list = $("#conversation-list");
  if (!list) return;
  list.replaceChildren();
  state.conversations.slice(0, 30).forEach((chat) => {
    const row = document.createElement("div");
    row.className = `conversation-row${chat.id === state.conversationId ? " active" : ""}`;
    const open = document.createElement("button");
    open.className = "conversation-open";
    open.type = "button";
    open.textContent = chat.title || "New conversation";
    open.title = open.textContent;
    open.addEventListener("click", () => openConversation(chat.id));
    const remove = document.createElement("button");
    remove.className = "conversation-delete";
    remove.type = "button";
    remove.textContent = "×";
    remove.setAttribute("aria-label", `Delete ${chat.title || "conversation"}`);
    remove.addEventListener("click", (event) => {
      event.stopPropagation();
      state.conversations = state.conversations.filter((item) => item.id !== chat.id);
      if (state.conversationId === chat.id) startNewChat();
      saveConversations();
      renderConversationList();
    });
    row.append(open, remove);
    list.append(row);
  });
}

function renderMessages() {
  const list = $("#message-list");
  const welcome = $("#welcome-screen");
  const chat = activeConversation();
  if (!list || !chat) return;
  list.replaceChildren();
  (chat.messages || []).forEach((message) => {
    const article = document.createElement("article");
    article.className = `message message-${message.role}`;
    const avatar = document.createElement("span");
    avatar.className = `message-avatar ${message.role === "assistant" ? "assistant-avatar" : "user-avatar"}`;
    avatar.textContent = message.role === "assistant" ? "✳" : "Y";
    const content = document.createElement("div");
    content.className = "message-content";
    const label = document.createElement("b");
    label.className = "message-label";
    label.textContent = message.role === "assistant" ? "miniGPT · experimental" : "You";
    const body = document.createElement("p");
    body.className = "message-text";
    body.textContent = message.content;
    content.append(label, body);
    if (Array.isArray(message.links) && message.links.length) {
      const links = document.createElement("div");
      links.className = "research-links";
      message.links.forEach((item) => {
        try {
          const url = new URL(item.url);
          if (url.protocol !== "https:" || url.hostname !== "github.com") return;
          const link = document.createElement("a");
          link.href = url.href;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = `${item.name} ↗`;
          links.append(link);
        } catch (_) { /* ignore malformed external links */ }
      });
      if (links.childElementCount) content.append(links);
    }
    if (Array.isArray(message.media) && message.media.length) {
      const media = document.createElement("div");
      media.className = `generated-media ${message.mediaType === "video" ? "generated-video" : "generated-images"}`;
      message.media.forEach((rawUrl) => {
        let url;
        try {
          url = new URL(rawUrl, location.origin);
        } catch (_) {
          return;
        }
        if (url.protocol !== "https:") return;
        const link = document.createElement("a");
        link.href = url.href;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = message.mediaType === "video" ? "Open video ↗" : "Open image ↗";
        if (message.mediaType === "video") {
          const video = document.createElement("video");
          video.src = url.href;
          video.controls = true;
          video.playsInline = true;
          media.append(video, link);
        } else {
          const image = document.createElement("img");
          image.src = url.href;
          image.alt = "Generated image";
          image.loading = "lazy";
          media.append(image, link);
        }
      });
      if (media.childElementCount) content.append(media);
    }
    article.append(avatar, content);
    list.append(article);
  });
  const hasMessages = Boolean(chat.messages && chat.messages.length);
  if (welcome) welcome.hidden = hasMessages;
  list.hidden = !hasMessages;
  const main = $("#chat-main");
  if (main) main.scrollTop = main.scrollHeight;
}

function startNewChat() {
  state.mode = "chat";
  $$(".mode-item").forEach((button) => button.classList.toggle("active", button.dataset.mode === "chat"));
  const notice = $("#mode-notice");
  if (notice) notice.hidden = true;
  const id = `chat-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
  state.conversationId = id;
  state.conversations.unshift({ id, title: "New chat", model: state.model, messages: [] });
  saveConversations();
  renderConversationList();
  renderMessages();
  const prompt = $("#prompt");
  if (prompt) {
    prompt.value = "";
    prompt.focus();
  }
  closeMobileSidebar();
}

function openConversation(id) {
  const chat = state.conversations.find((item) => item.id === id);
  if (!chat) return;
  state.conversationId = id;
  if (chat.model && REGISTRY[chat.model]) setModel(chat.model, { silent: true });
  renderConversationList();
  renderMessages();
  closeMobileSidebar();
}

function closeMobileSidebar() {
  document.body.classList.remove("sidebar-open");
}

function showMode(mode) {
  state.mode = mode;
  $$(".mode-item").forEach((button) => button.classList.toggle("active", button.dataset.mode === mode));
  const notice = $("#mode-notice");
  const promptInput = $("#prompt");
  if (promptInput && mode !== "chat") {
    promptInput.placeholder = mode === "image" ? "Describe an image to create…"
      : mode === "video" ? "Describe a video to create…"
      : mode === "agent" ? "Search this repository (e.g. where is tokenizer loading?)…"
      : mode === "github-models" ? "Message GitHub Models AI…"
      : mode === "research" ? "Search public GitHub repositories…"
      : "Message miniGPT…";
  }
  if (mode === "chat") {
    if (notice) notice.hidden = true;
    const prompt = $("#prompt");
    if (prompt) prompt.placeholder = "Message miniGPT… (Enter to send)";
    return;
  }
  const capability = (state.capabilities.modes || []).find((item) => item.id === mode);
  if (capability?.available && mode === "agent") {
    if (notice) {
      notice.hidden = false;
      notice.textContent = "Repo research is read-only: it searches local source files and returns file/line citations. It never runs code or accesses the network.";
    }
    return;
  }
  if (capability?.available && mode === "research") {
    if (notice) {
      notice.hidden = false;
      notice.textContent = "Search public GitHub repositories with its unauthenticated free API. This does not search code or the wider web; GitHub rate limits apply.";
    }
    return;
  }
  if (capability?.available && mode === "github-models") {
    if (notice) {
      notice.hidden = false;
      notice.textContent = "Hosted chat through GitHub Models. Prompts are sent to GitHub; access and any free quota depend on your account and current plan.";
    }
    return;
  }
  if (capability?.available && ["image", "video"].includes(mode)) {
    if (notice) {
      notice.hidden = false;
      notice.textContent = `${capability.label} generation is configured through ${capability.provider || "Replicate"}. Enter a prompt below; generation may take a few minutes.`;
    }
    return;
  }
  if (notice) {
    notice.hidden = false;
    notice.innerHTML = `<b>${escapeHtml(capability?.label || mode)} isn’t connected yet.</b> ${escapeHtml(capability?.detail || "No backend is configured.")} <a href="/integrations">See integration notes.</a>`;
  }
  toast(capability?.detail || "This tool has no generation backend configured yet.", true);
}

async function loadCapabilities() {
  try {
    const response = await fetch("/api/capabilities");
    state.capabilities = await response.json();
    (state.capabilities.modes || []).forEach((mode) => {
      const badge = $(`.mode-item[data-mode="${mode.id}"] small`);
      if (badge && mode.available) badge.textContent = mode.provider || (mode.id === "agent" ? "local" : "ready");
    });
  } catch (_) {
    state.capabilities = { modes: [] };
  }
}

function bindPlayground() {
  const form = $("#prompt");
  if (!form) return;
  const rangeInputs = $$('#settings-panel input[type="range"]');
  rangeInputs.forEach((input) => {
    const label = $(`#v-${input.id}`);
    const paint = () => {
      if (label) label.textContent = Number(input.value).toFixed(input.step.includes(".") ? 2 : 0);
    };
    input.addEventListener("input", paint);
    paint();
  });

  try {
    state.conversations = JSON.parse(localStorage.getItem(CHAT_STORAGE_KEY) || "[]")
      .filter((chat) => chat && chat.id && Array.isArray(chat.messages));
  } catch (_) {
    state.conversations = [];
  }
  state.conversationId = state.conversations[0]?.id || null;
  const restoredChat = activeConversation();
  if (restoredChat?.model && REGISTRY[restoredChat.model]) setModel(restoredChat.model, { silent: true });
  if (!state.conversationId) startNewChat();
  renderConversationList();
  renderMessages();

  $("#new-chat")?.addEventListener("click", startNewChat);
  $$(".mode-item").forEach((button) => button.addEventListener("click", () => showMode(button.dataset.mode)));
  $$(".suggestion-card").forEach((button) => button.addEventListener("click", () => {
    form.value = button.dataset.prompt || "";
    form.focus();
    resizeComposer();
  }));
  $("#image-tool")?.addEventListener("click", () => showMode("image"));
  $("#research-tool")?.addEventListener("click", () => showMode("research"));
  $("#settings-toggle")?.addEventListener("click", (event) => {
    const panel = $("#settings-panel");
    if (!panel) return;
    panel.hidden = !panel.hidden;
    event.currentTarget.setAttribute("aria-expanded", String(!panel.hidden));
  });
  $("#menu-toggle")?.addEventListener("click", () => document.body.classList.add("sidebar-open"));
  $("#sidebar-close")?.addEventListener("click", closeMobileSidebar);
  $("#mobile-scrim")?.addEventListener("click", closeMobileSidebar);

  const send = async () => {
    const question = form.value.trim();
    if (!question) return;
    const useRepoAgent = state.mode === "agent";
    const useGitHubSearch = state.mode === "research";
    const useGitHubModels = state.mode === "github-models";
    const mediaType = ["image", "video"].includes(state.mode) ? state.mode : null;
    if (useGitHubModels && !(state.capabilities.modes || []).find((item) => item.id === "github-models")?.available) {
      showMode("github-models");
      return;
    }
    if (state.mode !== "chat" && !useRepoAgent && !useGitHubSearch && !useGitHubModels && !mediaType) {
      showMode(state.mode);
      return;
    }
    const chat = activeConversation();
    if (!chat) return;
    chat.model = state.model;
    if (!chat.messages.length) chat.title = truncate(question.replace(/\s+/g, " "), 34);
    chat.messages.push({ role: "user", content: question });
    const historyForPrompt = chat.messages.slice(-8).map((message) =>
      `${message.role === "user" ? "### Human" : "### Assistant"}:\n${message.content}`
    ).join("\n\n");
    const prompt = `${historyForPrompt}\n\n### Assistant:`;
    const assistantMessage = { role: "assistant", content: "Thinking…", pending: true };
    chat.messages.push(assistantMessage);
    form.value = "";
    resizeComposer();
    renderConversationList();
    renderMessages();
    saveConversations();

    const button = $("#generate");
    const meta = $("#chat-meta");
    button.disabled = true;
    button.textContent = "…";
    meta.textContent = useRepoAgent ? "Searching local source files" : useGitHubSearch ? "Searching public GitHub repositories" : useGitHubModels ? "Sending chat to GitHub Models" : mediaType ? `Submitting ${mediaType} job to Replicate` : "Generating locally";
    const body = useRepoAgent || useGitHubSearch ? { query: question }
      : useGitHubModels ? {
          messages: chat.messages.filter((message) => !message.pending).slice(-16)
            .map((message) => ({ role: message.role, content: message.content })),
          temperature: Number($("#temperature")?.value || 0.7),
          max_tokens: Number($("#max_tokens")?.value || 500),
        }
      : mediaType ? { prompt: question } : {
      model: state.model,
      prompt,
      temperature: Number($("#temperature")?.value || 0.7),
      top_k: Number($("#top_k")?.value || 40),
      top_p: Number($("#top_p")?.value || 0.92),
      max_tokens: Number($("#max_tokens")?.value || 160),
      repetition_penalty: Number($("#repetition_penalty")?.value || 1.12),
      no_repeat_ngram: Number($("#no_repeat_ngram")?.value || 3),
      seed: $("#seed")?.value ? Number($("#seed").value) : null,
    };
    try {
      const endpoint = useRepoAgent ? "/api/agent" : useGitHubSearch ? "/api/github/search" : useGitHubModels ? "/api/github/models/chat" : mediaType ? `/api/media/${mediaType}` : "/api/generate";
      const response = await fetch(endpoint, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      let data = await response.json();
      if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
      if (mediaType) {
        for (let attempt = 0; ["starting", "processing"].includes(data.status) && attempt < 120; attempt += 1) {
          meta.textContent = `${mediaType === "video" ? "Video" : "Image"} generating… ${attempt * 2}s`;
          await new Promise((resolve) => setTimeout(resolve, 2000));
          const statusResponse = await fetch(`/api/media/${mediaType}/${encodeURIComponent(data.id)}`);
          const statusData = await statusResponse.json();
          if (!statusResponse.ok) throw new Error(statusData.error || `HTTP ${statusResponse.status}`);
          data = statusData;
        }
        if (data.status !== "succeeded") throw new Error(data.error || `Generation ended with status: ${data.status || "unknown"}`);
        const urls = collectMediaUrls(data.output);
        if (!urls.length) throw new Error("Provider completed the job but returned no HTTPS media URL.");
        assistantMessage.content = mediaType === "image" ? "Generated image" : "Generated video";
        assistantMessage.media = urls;
        assistantMessage.mediaType = mediaType;
        meta.textContent = `${mediaType === "video" ? "Video" : "Image"} ready · Replicate`;
      } else if (useGitHubModels) {
        assistantMessage.content = data.completion || "";
        const usage = data.usage || {};
        meta.textContent = `GitHub Models · ${data.model || "configured model"}` +
          (usage.total_tokens ? ` · ${usage.total_tokens} tokens` : "");
      } else if (useGitHubSearch) {
        const repos = data.results || [];
        assistantMessage.content = repos.length
          ? `Public GitHub repository search for “${question}” · ${repos.length} results\n\n` +
            repos.map((repo) => `• ${repo.name} · ★ ${Number(repo.stars || 0).toLocaleString()} · ${repo.language || "mixed"}${repo.license ? ` · ${repo.license}` : ""}\n  ${repo.description || "No description provided."}`).join("\n\n")
          : `No public repositories matched “${question}”. Try a shorter query or GitHub qualifiers like topic:python.`;
        assistantMessage.links = repos.map((repo) => ({ name: repo.name, url: repo.url }));
        meta.textContent = `${repos.length} public repos · GitHub free API${data.cached ? " · cached" : ""}`;
      } else if (useRepoAgent) {
        const matches = data.results || [];
        assistantMessage.content = matches.length
          ? `Read-only repository search for “${question}” · ${matches.length} matches\n\n` +
            matches.map((hit) => `• ${hit.path}:${hit.line}\n  ${hit.excerpt}`).join("\n\n")
          : `No matching source lines found for “${question}”. Try a distinctive function, file, or term.`;
        meta.textContent = `Local search · ${data.scanned_files} files · ${matches.length} matches`;
      } else {
        assistantMessage.content = data.completion || "";
        meta.textContent = `${data.elapsed_ms} ms · ${data.generated_tokens} tokens · ${data.model?.label || "local model"}`;
      }
      assistantMessage.pending = false;
      saveConversations();
      renderMessages();
    } catch (error) {
      chat.messages = chat.messages.filter((message) => message !== assistantMessage);
      const err = $("#generation-error");
      if (err) {
        err.textContent = error.message;
        err.hidden = false;
      }
      meta.textContent = "";
      saveConversations();
      renderMessages();
    } finally {
      button.disabled = false;
      button.textContent = "↑";
      form.focus();
    }
  };
  $("#generate")?.addEventListener("click", send);
  form.addEventListener("input", resizeComposer);
  form.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      send();
    }
  });
}

let deferredInstallPrompt = null;

function bindPwa() {
  const install = $("#install-app");
  const isIOS = /iphone|ipad|ipod/i.test(navigator.userAgent);
  const isStandalone = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  if (install && isIOS && !isStandalone) install.hidden = false;
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredInstallPrompt = event;
    if (install) install.hidden = false;
  });
  install?.addEventListener("click", async () => {
    if (!deferredInstallPrompt) {
      toast("To install, use your browser menu and choose ‘Install app’ or ‘Add to Home Screen’.");
      return;
    }
    deferredInstallPrompt.prompt();
    await deferredInstallPrompt.userChoice;
    deferredInstallPrompt = null;
    install.hidden = true;
  });
  window.addEventListener("appinstalled", () => {
    if (install) install.hidden = true;
    toast("miniGPT was added to your device.");
  });
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js", { scope: "/" })
      .catch(() => toast("Offline app shell could not be enabled in this browser."));
  }
  window.addEventListener("offline", () => toast("You’re offline. The app shell is cached; generation needs a connection."));
  window.addEventListener("online", () => toast("Connection restored."));
}

function resizeComposer() {
  const input = $("#prompt");
  if (!input) return;
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 180)}px`;
}

function collectMediaUrls(value) {
  const found = [];
  const visit = (item) => {
    if (typeof item === "string") {
      try {
        const url = new URL(item);
        if (url.protocol === "https:") found.push(url.href);
      } catch (_) { /* output may contain non-URL strings */ }
    } else if (Array.isArray(item)) {
      item.forEach(visit);
    } else if (item && typeof item === "object") {
      Object.values(item).forEach(visit);
    }
  };
  visit(value);
  return [...new Set(found)];
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/* -------------------------------------------------------------- dashboard */
function updateDashboard(payload) {
  const model = payload.model || {};
  const history = payload.history || {};
  const cfg = model.config || {};

  const active = (payload.model || {}).key;
  const chip = document.querySelector(`.model-chip[data-model="${active}"]`);
  document.querySelectorAll(".model-chip").forEach((c) =>
    c.classList.toggle("active", c.dataset.model === active)
  );
  if (chip) {
    window.history.replaceState({}, "", `/training?model=${encodeURIComponent(active)}`);
  }

  const steps = (history.steps || []).length ? history.steps : null;
  const lastStep = steps ? steps[steps.length - 1] : model.step;
  $("#kpi-steps").textContent = lastStep != null ? String(lastStep) : "—";
  const trainLoss = (history.train_loss || []).slice(-1)[0];
  const valLoss = model.val_loss ?? (history.val_loss || []).slice(-1)[0];
  $("#kpi-train").textContent = fmt.fixed(trainLoss, 4);
  $("#kpi-val").textContent = fmt.fixed(valLoss, 4);
  $("#kpi-ppl").textContent = valLoss ? fmt.fixed(Math.exp(valLoss), 1) : "—";
  $("#kpi-params").textContent = fmt.num(model.params);
  $("#kpi-ctx").textContent = cfg.block_size ? `${cfg.block_size} tok` : "—";

  drawLoss(history);
  drawLr(history);

  const table = $("#config-table").querySelector("tbody");
  const rows = [
    ["Layers", cfg.n_layer],
    ["Heads", cfg.n_head],
    ["Embedding dim", cfg.n_embd],
    ["Block size", cfg.block_size],
    ["Vocabulary", cfg.vocab_size],
    ["Dropout", cfg.dropout],
    ["Tied embeddings", cfg.tie_embeddings ? "yes" : "no"],
    ["Checkpoint", model.file || "—"],
  ];
  table.innerHTML = rows
    .map(([k, v]) => `<tr><td class="muted">${k}</td><td>${v ?? "—"}</td></tr>`)
    .join("");
}

function drawLoss(history) {
  const svg = $("#loss-chart");
  const note = $("#chart-note");
  if (!svg) return;
  const steps = history.steps || [];
  const train = history.train_loss || [];
  const val = history.val_loss || [];
  if (steps.length < 2) {
    svg.innerHTML = "";
    if (note) note.textContent =
      "Training දැනටමත් background එකේ දුවනවා — history file එක ලැබුණු ගමන් මෙතන curve එක පෙන්නයි.";
    return;
  }

  const W = 900, H = 320, padL = 52, padR = 16, padT = 18, padB = 34;
  const all = train.concat(val).filter((v) => Number.isFinite(v));
  const maxY = Math.max(...all) * 1.04;
  const minY = Math.max(0, Math.min(...all) * 0.9);
  const maxX = steps[steps.length - 1] || 1;

  const x = (s) => padL + (s / maxX) * (W - padL - padR);
  const y = (v) => padT + (1 - (v - minY) / (maxY - minY || 1)) * (H - padT - padB);

  const path = (values, domain) => {
    const parts = [];
    values.forEach((v, i) => {
      if (!Number.isFinite(v)) return;
      const px = x(domain[i]);
      const py = y(v);
      parts.push(`${parts.length ? "L" : "M"}${px.toFixed(1)},${py.toFixed(1)}`);
    });
    return parts.join(" ");
  };

  const gridLines = 5;
  let grid = "";
  for (let i = 0; i <= gridLines; i++) {
    const value = minY + ((maxY - minY) * i) / gridLines;
    const py = y(value);
    grid += `<line x1="${padL}" y1="${py.toFixed(1)}" x2="${W - padR}" y2="${py.toFixed(1)}"
      stroke="rgba(255,255,255,0.07)" stroke-dasharray="3 6" />`;
    grid += `<text x="${padL - 10}" y="${(py + 4).toFixed(1)}" fill="#807c9c" font-size="11"
      font-family="JetBrains Mono, monospace" text-anchor="end">${value.toFixed(2)}</text>`;
  }
  const xTicks = 5;
  for (let i = 0; i <= xTicks; i++) {
    const s = (maxX * i) / xTicks;
    const px = x(s);
    grid += `<text x="${px.toFixed(1)}" y="${H - padB + 20}" fill="#807c9c" font-size="11"
      font-family="JetBrains Mono, monospace" text-anchor="middle">${Math.round(s)}</text>`;
  }

  const trainPath = path(train, steps);
  const valPath = path(val, steps);

  svg.innerHTML = `
    <defs>
      <linearGradient id="grad-train" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="rgba(139,92,246,0.35)" />
        <stop offset="100%" stop-color="rgba(139,92,246,0)" />
      </linearGradient>
    </defs>
    ${grid}
    <path d="${trainPath} L${x(maxX)},${H - padB} L${padL},${H - padB} Z" fill="url(#grad-train)" />
    <path d="${trainPath}" fill="none" stroke="#a78bfa" stroke-width="2" stroke-linejoin="round" />
    <path d="${valPath}" fill="none" stroke="#22d3ee" stroke-width="2" stroke-dasharray="5 4" />
  `;
  if (note) {
    note.textContent =
      `${steps.length} logged points · final val loss ${fmt.fixed(val.slice(-1)[0], 4)} · ` +
      `lower is better (0 = perfect, ${Math.log(256).toFixed(2)} = random guessing)`;
  }
}

function drawLr(history) {
  const svg = $("#lr-chart");
  if (!svg) return;
  const lr = history.lr || [];
  const steps = history.steps || [];
  if (lr.length < 2) {
    svg.innerHTML = "";
    return;
  }
  const W = 460, H = 200, padL = 44, padR = 12, padT = 14, padB = 26;
  const maxLr = Math.max(...lr);
  const maxX = steps[steps.length - 1] || 1;
  const x = (s) => padL + (s / maxX) * (W - padL - padR);
  const y = (v) => padT + (1 - v / (maxLr || 1)) * (H - padT - padB);
  const pts = lr.map((v, i) => `${i ? "L" : "M"}${x(steps[i]).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  svg.innerHTML = `
    <line x1="${padL}" y1="${H - padB}" x2="${W - padR}" y2="${H - padB}" stroke="rgba(255,255,255,0.12)" />
    <text x="${padL - 8}" y="${y(maxLr) + 4}" fill="#807c9c" font-size="10"
      font-family="JetBrains Mono, monospace" text-anchor="end">${maxLr.toExponential(1)}</text>
    <text x="${padL - 8}" y="${H - padB + 4}" fill="#807c9c" font-size="10"
      font-family="JetBrains Mono, monospace" text-anchor="end">0</text>
    <path d="${pts}" fill="none" stroke="#f472b6" stroke-width="2" />
  `;
}

/* -------------------------------------------------------------------- init */
document.addEventListener("DOMContentLoaded", () => {
  const page = location.pathname === "/training"
    ? "training"
    : location.pathname === "/integrations" ? "integrations" : "home";
  document.body.dataset.page = page;
  bindPwa();
  bindModelSwitch();
  applySampling((REGISTRY[state.model] || {}).sampling);
  bindPlayground();
  loadCapabilities();
  loadSources(state.model);
  refreshStatus();
  setInterval(refreshStatus, 15000);
});
