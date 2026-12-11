const $ = (id) => document.getElementById(id);
const PRESETS = ["ශ්‍රී ලංකාව", "අම්මා", "රාත්‍රියේ", "The ", "කාලගුණය", "I love"];

let stats = null;

// ---------------------------------------------------------------- setup
function fmt(n) {
  if (n >= 1e6) return (n / 1e6).toFixed(2) + "M";
  if (n >= 1e3) return (n / 1e3).toFixed(1) + "K";
  return String(n);
}

function chips() {
  const wrap = $("chips");
  PRESETS.forEach((p) => {
    const b = document.createElement("button");
    b.className = "chip";
    b.textContent = p;
    b.onclick = () => { $("prompt").value = p; $("prompt").focus(); };
    wrap.appendChild(b);
  });
}

function badges(s) {
  const b = $("badges");
  b.innerHTML = "";
  const items = [
    ["params", fmt(s.params)],
    ["layers", s.config.n_layer],
    ["vocab", s.config.vocab_size],
    ["step", fmt(s.step)],
  ];
  items.forEach(([k, v]) => {
    const d = document.createElement("span");
    d.className = "badge";
    d.innerHTML = `${k} <b>${v}</b>`;
    b.appendChild(d);
  });
}

function statsBlock(s) {
  const rows = [
    ["val loss", (s.val_loss ?? 0).toFixed(3)],
    ["tokens", fmt(s.tokens_seen)],
    ["params", fmt(s.params)],
    ["context", s.config.block_size],
  ];
  $("stats").innerHTML = rows
    .map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`)
    .join("");
}

function chart(points) {
  const svg = $("chart");
  if (!points.length) return;
  const W = 320, H = 140, pad = 6;
  const xs = points.map((p) => p.step);
  const ys = points.flatMap((p) => [p.train, p.val]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs) || 1;
  const y0 = Math.min(...ys), y1 = Math.max(...ys);
  const sx = (v) => pad + ((v - x0) / Math.max(1e-6, x1 - x0)) * (W - 2 * pad);
  const sy = (v) => H - pad - ((v - y0) / Math.max(1e-6, y1 - y0)) * (H - 2 * pad);

  const line = (key, color) => {
    const d = points.map((p, i) => `${i ? "L" : "M"}${sx(p.step).toFixed(1)},${sy(p[key]).toFixed(1)}`).join(" ");
    return `<path d="${d}" fill="none" stroke="${color}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" opacity="0.95"/>`;
  };

  svg.innerHTML = `
    <defs>
      <linearGradient id="g" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#22d3a5" stop-opacity="0.22"/>
        <stop offset="100%" stop-color="#22d3a5" stop-opacity="0"/>
      </linearGradient>
    </defs>
    <path d="${points.map((p, i) => `${i ? "L" : "M"}${sx(p.step).toFixed(1)},${sy(p.train).toFixed(1)}`).join(" ")} L${sx(x1)},${H - pad} L${sx(x0)},${H - pad} Z" fill="url(#g)" stroke="none"/>
    ${line("train", "#22d3a5")}
    ${line("val", "#ffb347")}
    <circle cx="${sx(points[points.length - 1].step)}" cy="${sy(points[points.length - 1].train)}" r="3" fill="#22d3a5"/>
  `;
}

// ---------------------------------------------------------------- data
async function loadStats() {
  try {
    const r = await fetch("api/stats", { cache: "no-store" });
    const s = await r.json();
    stats = s;
    badges(s);
    statsBlock(s);
    chart(s.loss || []);
    $("stepLabel").textContent = `step ${s.step}${s.steps_planned ? " / " + s.steps_planned : ""}`;
  } catch (e) {
    console.error(e);
  }
}

const safeHTML = (t) =>
  t.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

async function generate() {
  const btn = $("go");
  const prompt = $("prompt").value;
  const out = $("out");
  const meta = $("meta");
  let text = "";

  const render = () => {
    out.innerHTML =
      `<span class="prompt-part">${safeHTML(prompt)}</span>` +
      `<span class="new-part">${safeHTML(text)}</span><span class="caret"></span>`;
    out.scrollTop = out.scrollHeight;
  };

  btn.disabled = true;
  render();
  meta.textContent = "streaming…";

  const body = JSON.stringify({
    prompt,
    max_new_tokens: Number($("len").value),
    temperature: Number($("temp").value),
    top_k: Number($("topk").value),
  });

  try {
    const res = await fetch("api/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
    });
    if (!res.ok || !res.body) throw new Error("no stream");

    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    let finished = false;

    while (!finished) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const events = buf.split("\n\n");
      buf = events.pop();
      for (const raw of events) {
        const line = raw.trim();
        if (!line.startsWith("data:")) continue;
        let ev;
        try { ev = JSON.parse(line.slice(5).trim()); } catch { continue; }
        if (ev.t !== undefined) {
          text += ev.t;
          render();
        } else if (ev.done) {
          meta.textContent = `${ev.ms} ms · ${ev.tok_per_s} ch/s`;
          finished = true;
        }
      }
    }
    render();
  } catch (err) {
    // fallback: plain (non-streaming) endpoint
    try {
      const r = await fetch("api/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
      });
      const d = await r.json();
      if (d.error) throw new Error(d.error);
      text = d.completion;
      render();
      meta.textContent = `${d.ms} ms · ${d.tok_per_s} ch/s`;
    } catch (e2) {
      out.innerHTML = `<span class="muted">error: ${e2.message}</span>`;
      meta.textContent = "—";
    }
  } finally {
    btn.disabled = false;
  }
}

// ---------------------------------------------------------------- wiring
function wire() {
  chips();

  const bind = (id, label, decimals) => {
    const el = $(id);
    const upd = () => { $(label).textContent = decimals ? Number(el.value).toFixed(decimals) : el.value; };
    el.addEventListener("input", upd);
    upd();
  };
  bind("temp", "tempVal", 2);
  bind("topk", "topkVal", 0);
  bind("len", "lenVal", 0);

  $("go").onclick = generate;
  $("prompt").addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); generate(); }
  });

  loadStats();
  setInterval(loadStats, 10000);
}

wire();
