/* AladdinAI dashboard — polls /api/status (5s) + /api/dashboard (12s) */
"use strict";

const $ = (s) => document.querySelector(s);
const PAL = ["#38e1a6", "#5ab0ff", "#ffb454", "#b48cff", "#ff5d73",
             "#4fd1c5", "#f6ad55", "#90cdf4", "#68d391"];
const charts = {};
let nextTs = 0;
let lastTraining = null;
let trainBusy = false;

const usd = (v) =>
  v == null ? "—" : "$" + (v / 1e6).toFixed(2) + "M";
const pct = (v, d = 2) =>
  v == null ? "—" : Number(v).toFixed(d) + "%";
const signPct = (v, d = 2) =>
  v == null ? "—" : (v > 0 ? "+" : "") + Number(v).toFixed(d) + "%";

/* ------------------------------------------------------------------ status */
async function pollStatus() {
  try {
    const s = await fetch("/api/status").then((r) => r.json());
    renderStatus(s);
    if (s.last_training && s.last_training !== lastTraining) {
      const first = lastTraining === null;
      lastTraining = s.last_training;
      if (!first) pollDash();          // model refreshed → reload dashboard
    }
  } catch (e) { console.warn("status poll failed", e); }
}

function renderStatus(s) {
  $("#pillModel").textContent =
    `MODEL v${s.champion_version ?? "—"} · AUC ${
      s.champion_auc != null ? s.champion_auc.toFixed(4) : "—"}`;
  $("#pillTrained").textContent = s.last_training
    ? `LAST TRAINED ${s.last_training.slice(11, 16)} · ${s.last_training_date}`
    : "MODEL — training…";
  nextTs = new Date(s.next_training).getTime();
  $("#trainAt").textContent = s.train_time;
  $("#pillData").textContent =
    `DATA ${s.data_asof ?? "—"} · ${s.data_rows ?? 0} rows`;

  trainBusy = !!s.is_training;
  $("#trainBanner").classList.toggle("hidden", !s.is_training);
  $("#btnTrain").disabled = s.is_training;
  if (s.is_training) $("#trainStep").textContent = s.current_step || "working…";

  renderJournal(s.journal || []);
}

function tickCountdown() {
  if (!nextTs) return;
  let d = Math.max(0, nextTs - Date.now());
  const h = String(Math.floor(d / 3600000)).padStart(2, "0");
  const m = String(Math.floor(d / 60000) % 60).padStart(2, "0");
  const sec = String(Math.floor(d / 1000) % 60).padStart(2, "0");
  $("#pillNext").textContent = `NEXT AUTO-TRAIN ${h}:${m}:${sec}`;
}

function renderJournal(rows) {
  const box = $("#journal");
  const stick = box.scrollTop + box.clientHeight >= box.scrollHeight - 24;
  box.innerHTML = rows.map((r) => `
    <div class="row ${r.level === "error" ? "error" : ""}">
      <span class="ts">${r.ts.slice(11)}</span>
      <span class="scope ${r.scope}">${r.scope}</span>
      <span class="msg">${escapeHtml(r.msg)}</span>
    </div>`).join("");
  if (stick) box.scrollTop = box.scrollHeight;
}
const escapeHtml = (t) => String(t).replace(/[&<>]/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

/* ---------------------------------------------------------------- dashboards */
async function pollDash() {
  try {
    const d = await fetch("/api/dashboard").then((r) => r.json());
    renderKpis(d.kpi);
    renderEquity(d.equity);
    renderVol(d.vol_forecast);
    renderVar(d.rolling_var);
    renderMetrics(d.metrics);
    renderImportance(d.importance);
    renderAlloc(d.allocation);
    renderExposures(d.exposures);
    renderMacro(d.kpi, d.champion);
    renderStress(d.stress, d.risk_limit_pct);
    renderSignals(d.signals);
    renderTrades(d.trades, d.last_rebalance);
  } catch (e) { console.error("dashboard poll failed", e); }
}

function renderKpis(k) {
  const cards = [
    ["Portfolio Value", usd(k.port_value), `AI total ${signPct(k.total_return_pct)} · bench ${signPct(k.benchmark_return_pct)}`,
      k.total_return_pct >= 0 ? "up" : "down"],
    ["VaR 95% (1d)", pct(k.var95_pct), `parametric ${pct(k.param_var95_pct)}`, "flat"],
    ["CVaR 95% (1d)", pct(k.cvar95_pct), `VaR 99% ${pct(k.var99_pct)}`, "down"],
    ["Portfolio Vol", pct(k.vol_ann_pct, 1), `Sharpe ${k.sharpe ?? "—"}`, "flat"],
    ["Max Drawdown", pct(k.maxdd_pct, 1), `win rate ${pct(k.win_rate_pct, 1)}`, "down"],
    ["Model AUC", k.auc != null ? k.auc.toFixed(4) : "—",
      `acc ${k.acc != null ? k.acc.toFixed(3) : "—"} · base ${k.baseline_acc != null ? k.baseline_acc.toFixed(3) : "—"}`,
      "up"],
    ["Regime", k.regime ?? "—", `vol-pct ${k.regime_pct != null ? (k.regime_pct * 100).toFixed(0) : "—"}%`,
      k.regime === "RISK-ON" ? "up" : k.regime === "RISK-OFF" ? "down" : "flat"],
    ["VIX / HY OAS", `${k.vix ?? "—"} / ${k.oas ?? "—"}bp`, `UST10Y ${k.yld ?? "—"}%`, "flat"],
  ];
  $("#kpis").innerHTML = cards.map(([label, val, sub, cls]) => `
    <div class="kpi">
      <div class="k-label">${label}</div>
      <div class="k-value ${cls}">${val}</div>
      <div class="k-sub">${sub}</div>
    </div>`).join("");
}

function upsert(id, cfg) {
  if (charts[id]) {
    const c = charts[id];
    c.data = cfg.data;
    if (cfg.options) c.options = cfg.options;
    c.update();
  } else {
    charts[id] = new Chart($(id), cfg);
  }
}
const grid = { color: "#1a2233" };
const tick = { color: "#5c6880", font: { size: 9 } };
const baseOpts = (extra = {}) => Object.assign({
  responsive: true, maintainAspectRatio: false,
  animation: { duration: 300 },
  plugins: {
    legend: { labels: { color: "#9aa7bd", boxWidth: 10, font: { size: 10 } } },
  },
  scales: {
    x: { ticks: tick, grid: { display: false }, maxTicksLimit: 8 },
    y: { ticks: tick, grid },
  },
}, extra);

function renderEquity(eq) {
  upsert("chartEquity", {
    type: "line",
    data: {
      labels: eq.dates,
      datasets: [
        { label: "AI Portfolio", data: eq.portfolio, borderColor: "#38e1a6",
          backgroundColor: "rgba(56,225,166,.08)", borderWidth: 2,
          pointRadius: 0, fill: true, tension: .25 },
        { label: "S&P Benchmark", data: eq.benchmark, borderColor: "#5ab0ff",
          borderWidth: 1.4, pointRadius: 0, borderDash: [4, 3], tension: .25 },
      ],
    },
    options: baseOpts({
      plugins: { legend: { labels: { color: "#9aa7bd", boxWidth: 10, font: { size: 10 } } },
        tooltip: { callbacks: { label: (c) =>
          `${c.dataset.label}: ${(c.parsed.y * 100).toFixed(1)} (indexed=100)` } } },
    }),
  });
}

function renderVol(rows) {
  if (!rows.length) return;
  upsert("chartVol", {
    type: "line",
    data: {
      labels: rows.map((r) => r.date),
      datasets: [
        { label: "AI forecast", data: rows.map((r) => r.forecast),
          borderColor: "#ffb454", borderWidth: 2, pointRadius: 0, tension: .3 },
        { label: "Realized 20d", data: rows.map((r) => r.realized),
          borderColor: "#5ab0ff", borderWidth: 1.3, pointRadius: 0,
          borderDash: [4, 3], tension: .3 },
      ],
    },
    options: baseOpts({ plugins: { legend: { labels: { color: "#9aa7bd", boxWidth: 10, font: { size: 10 } } } },
      scales: { x: { ticks: tick, grid: { display: false }, maxTicksLimit: 6 },
                y: { ticks: { ...tick, callback: (v) => v + "%" }, grid } } }),
  });
}

function renderVar(rows) {
  if (!rows.length) return;
  upsert("chartVar", {
    type: "bar",
    data: {
      labels: rows.map((r) => r.date),
      datasets: [
        { type: "line", label: "60d VaR95", data: rows.map((r) => r.var95),
          borderColor: "#ff5d73", borderWidth: 1.6, pointRadius: 0, tension: .3 },
        { type: "bar", label: "daily return", data: rows.map((r) => r.ret),
          backgroundColor: rows.map((r) => r.ret < 0 ? "rgba(255,93,115,.55)" : "rgba(56,225,166,.5)"),
          borderWidth: 0 },
      ],
    },
    options: baseOpts({ scales: { x: { ticks: tick, grid: { display: false }, maxTicksLimit: 6 },
      y: { ticks: { ...tick, callback: (v) => v + "%" }, grid } } }),
  });
}

function renderMetrics(rows) {
  if (!rows.length) return;
  upsert("chartMetrics", {
    type: "line",
    data: {
      labels: rows.map((r) => `#${r.run}`),
      datasets: [
        { label: "AUC", data: rows.map((r) => r.auc), borderColor: "#38e1a6",
          borderWidth: 2, pointRadius: 3, pointBackgroundColor: "#38e1a6", tension: .25 },
        { label: "Accuracy", data: rows.map((r) => r.acc), borderColor: "#5ab0ff",
          borderWidth: 1.5, pointRadius: 2, tension: .25 },
        { label: "Baseline", data: rows.map((r) => r.baseline_acc),
          borderColor: "#7d8aa3", borderWidth: 1, borderDash: [4, 3],
          pointRadius: 0, tension: .25 },
      ],
    },
    options: baseOpts({ scales: {
      x: { ticks: tick, grid: { display: false } },
      y: { ticks: tick, grid, suggestedMin: 0.45, suggestedMax: 0.65 } } }),
  });
}

function renderImportance(rows) {
  if (!rows || !rows.length) return;
  upsert("chartImp", {
    type: "bar",
    data: {
      labels: rows.map((r) => r[0]),
      datasets: [{ label: "AUC drop", data: rows.map((r) => r[1]),
        backgroundColor: "#5ab0ff", borderWidth: 0 }],
    },
    options: baseOpts({ indexAxis: "y",
      plugins: { legend: { display: false } },
      scales: { x: { ticks: tick, grid },
                y: { ticks: { ...tick, font: { size: 9 } }, grid: { display: false } } } }),
  });
}

function renderAlloc(a) {
  upsert("chartAlloc", {
    type: "doughnut",
    data: {
      labels: a.symbols,
      datasets: [
        { label: "Current", data: a.current, backgroundColor: PAL,
          borderColor: "#111723", borderWidth: 1 },
        { label: "AI Target", data: a.target, backgroundColor: PAL.map((c) => c + "55"),
          borderColor: "#111723", borderWidth: 1 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false, animation: { duration: 300 },
      plugins: { legend: { position: "right",
        labels: { color: "#9aa7bd", boxWidth: 9, font: { size: 10 } } },
        tooltip: { callbacks: { label: (c) =>
          `${c.label}: ${(c.parsed * 100).toFixed(1)}%` } } },
    },
  });
}

function renderExposures(exp) {
  upsert("chartExp", {
    type: "bar",
    data: {
      labels: exp.map((e) => e.factor),
      datasets: [{ label: "% per 100% factor move", data: exp.map((e) => e.pct_per_100),
        backgroundColor: exp.map((e) => e.pct_per_100 >= 0 ? "#38e1a6" : "#ff5d73"),
        borderWidth: 0 }],
    },
    options: baseOpts({ plugins: { legend: { display: false } } }),
  });
}

function renderMacro(k, champ) {
  $("#macroBox").innerHTML = `
    <div class="macro-item regime-${k.regime}">
      <div class="m-label">Market Regime</div>
      <div class="m-value">${k.regime}</div>
      <div class="m-sub">20d vol percentile ${(k.regime_pct * 100).toFixed(0)}%</div>
    </div>
    <div class="macro-item">
      <div class="m-label">VIX</div><div class="m-value">${k.vix}</div>
      <div class="m-sub">implied vol index</div>
    </div>
    <div class="macro-item">
      <div class="m-label">HY OAS</div><div class="m-value">${k.oas}bp</div>
      <div class="m-sub">credit spread</div>
    </div>
    <div class="macro-item">
      <div class="m-label">US 10Y</div><div class="m-value">${k.yld}%</div>
      <div class="m-sub">champion v${champ?.version ?? "—"} · ${
        champ?.trained_at ? champ.trained_at.slice(0, 10) : ""}</div>
    </div>`;
}

function renderStress(rows, limit) {
  $("#tblStress tbody").innerHTML = rows.map((r) => `
    <tr>
      <td>${r.name} ${r.kind === "ai" ? '<span class="badge ai">AI</span>' : ""}</td>
      <td class="num ${r.pnl_pct < 0 ? "down" : "up"}">${signPct(r.pnl_pct)}</td>
      <td class="num ${r.pnl_pct < 0 ? "down" : "up"}">${usd(r.pnl_value)}</td>
      <td>${r.driver}</td>
      <td>${r.breach
        ? `<span class="badge breach">BREACH &lt; ${limit}%</span>`
        : '<span class="badge ok">OK</span>'}</td>
    </tr>`).join("");
}

function renderSignals(rows) {
  if (!rows || !rows.length) return;
  $("#tblSignals tbody").innerHTML = rows.map((s) => {
    const p = s.symbol === "CASH" ? 1 : s.p_up;
    const w = ((p - 0.4) / 0.2) * 100;   // 40%..60% mapped to bar width
    const cls = s.action === "BUY" ? "buy" : s.action === "SELL" ? "sell" : "hold";
    const lbl = s.label === "HOLD" ? "hold"
      : ["ACCUMULATE", "BUY"].includes(s.label) ? "buy" : "sell";
    return `<tr>
      <td>${s.symbol} <span style="color:#7d8aa3">${s.name}</span></td>
      <td>${(p * 100).toFixed(1)}%</td>
      <td><span class="pbar ${p < 0.5 ? "neg" : ""}"><i style="width:${Math.max(4, Math.min(100, w))}%"></i></span></td>
      <td>${s.vol_pred != null ? pct(s.vol_pred * 100) : "—"}</td>
      <td><span class="badge ${lbl}">${s.label}</span></td>
      <td class="num">${pct(s.current * 100, 1)}</td>
      <td class="num">${pct(s.target * 100, 1)}</td>
      <td class="num ${s.drift > 0.005 ? "up" : s.drift < -0.005 ? "down" : "flat"}">${signPct(s.drift * 100, 1)}</td>
      <td><span class="badge ${cls}">${s.action}</span></td>
    </tr>`;
  }).join("");
}

function renderTrades(rows, lastReb) {
  const body = $("#tblTrades tbody");
  if (!rows || !rows.length) {
    body.innerHTML = `<tr><td colspan="4" style="color:#7d8aa3">no rebalance yet · next auto-run due${
      lastReb ? " (cadence 5d)" : " at first training"}</td></tr>`;
    return;
  }
  body.innerHTML = rows.slice(0, 10).map((t) => `
    <tr>
      <td>${t.date.slice(5)}</td>
      <td>${t.symbol}</td>
      <td><span class="badge ${t.side === "BUY" ? "buy" : "sell"}">${t.side}</span></td>
      <td class="num">${(t.from * 100).toFixed(1)}→${(t.to * 100).toFixed(1)}%</td>
    </tr>`).join("");
}

/* ---------------------------------------------------------------- wiring */
$("#btnTrain").addEventListener("click", async () => {
  $("#btnTrain").disabled = true;
  try {
    const r = await fetch("/api/train", { method: "POST" }).then((x) => x.json());
    if (!r.ok) console.warn(r.error);
    setTimeout(pollStatus, 400);
  } catch (e) { console.warn(e); }
});

pollStatus();
pollDash();
setInterval(pollStatus, 5000);
setInterval(pollDash, 12000);
setInterval(tickCountdown, 1000);
