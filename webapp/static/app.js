/* miniGPT front-end: playground + training dashboard (vanilla JS, no deps) */

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

/* ------------------------------------------------------- model switching */
const REGISTRY = window.MINIGPT_REGISTRY || {};
const state = {
  model: window.MINIGPT_ACTIVE || Object.keys(REGISTRY)[0],
  available: {},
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
        toast("මේ model එක තවම train වෙනවා — checkpoint එක එනකම් ඉන්න 🙂", true);
        return;
      }
      setModel(chip.dataset.model);
    });
  });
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
  if (model && model.ready) {
    wrap.classList.add("ready");
    text.textContent = model.step ? `step ${model.step}` : "model ready";
    if (notice) notice.hidden = true;
  } else {
    wrap.classList.remove("ready");
    text.textContent = "training…";
    if (notice) notice.hidden = false;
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
function bindPlayground() {
  const form = $("#prompt");
  if (!form) return;

  // live slider labels
  $$('input[type="range"]').forEach((input) => {
    const label = $(`#v-${input.id}`);
    const paint = () => {
      if (label) label.textContent = Number(input.value).toFixed(input.step.includes(".") ? 2 : 0);
    };
    input.addEventListener("input", paint);
    paint();
  });

  let exampleIdx = 0;
  const sampleBtn = $("#sample-prompt");
  if (sampleBtn) {
    sampleBtn.addEventListener("click", () => {
      const examples = (REGISTRY[state.model] || {}).prompts || [];
      if (!examples.length) return;
      form.value = examples[exampleIdx % examples.length];
      exampleIdx += 1;
      form.focus();
    });
  }

  const clearBtn = $("#clear");
  if (clearBtn) {
    clearBtn.addEventListener("click", () => {
      $("#output").innerHTML = '<span class="muted">output මෙහෙ පෙන්නයි…</span>';
      $("#chat-meta").textContent = "";
      form.focus();
    });
  }

  const generate = async () => {
    const prompt = form.value.trim();
    if (!prompt) {
      toast("Prompt එකක් දාන්න ඕන 🙂", true);
      form.focus();
      return;
    }

    const button = $("#generate");
    const output = $("#output");
    const meta = $("#chat-meta");
    const caret = $("#caret");
    button.disabled = true;
    button.textContent = "Generating…";
    if (caret) caret.hidden = false;
    meta.textContent = "sampling from the checkpoint…";

    const body = {
      model: state.model,
      prompt,
      temperature: Number($("#temperature").value),
      top_k: Number($("#top_k").value),
      top_p: Number($("#top_p").value),
      max_tokens: Number($("#max_tokens").value),
      repetition_penalty: Number($("#repetition_penalty").value),
      no_repeat_ngram: Number($("#no_repeat_ngram").value),
      seed: $("#seed").value ? Number($("#seed").value) : null,
    };

    try {
      const res = await fetch("/api/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);

      const safePrompt = escapeHtml(prompt);
      const safeGen = escapeHtml(data.completion);
      output.innerHTML =
        `<span class="prompt-text">${safePrompt}</span><span class="gen-text">${safeGen}</span>`;
      const p = data.params || {};
      meta.textContent =
        `${data.elapsed_ms} ms · T=${p.temperature} · top-k=${p.top_k} · ` +
        `rep=${p.repetition_penalty} · nogram=${p.no_repeat_ngram || "off"}` +
        (p.seed !== null && p.seed !== undefined ? ` · seed=${p.seed}` : "");
    } catch (err) {
      output.innerHTML = `<span class="muted">⚠️ ${escapeHtml(err.message)}</span>`;
      meta.textContent = "";
      toast(err.message, true);
    } finally {
      button.disabled = false;
      button.innerHTML = 'Generate <span class="kbd">↵</span>';
      if (caret) caret.hidden = true;
    }
  };

  $("#generate").addEventListener("click", generate);
  form.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && (ev.metaKey || ev.ctrlKey)) {
      ev.preventDefault();
      generate();
    }
  });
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
  const page = location.pathname === "/training" ? "training" : "home";
  document.body.dataset.page = page;
  bindModelSwitch();
  applySampling((REGISTRY[state.model] || {}).sampling);
  bindPlayground();
  loadSources(state.model);
  refreshStatus();
  setInterval(refreshStatus, 15000);
});
