/* Futures AI Desk console. Plain browser JS, no build step, no dependencies. */
(() => {
  "use strict";

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const state = {
    token: localStorage.getItem("fai_token") || "",
    challenge: "",
    lang: localStorage.getItem("fai_lang") || "en",
    snap: null,
    symbol: "BTCUSDT",
    ws: null,
    wsRetry: 0,
  };

  const fmt = (n, d = 2) =>
    n === null || n === undefined || Number.isNaN(n)
      ? "—"
      : Number(n).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
  const pct = (n, d = 2) => (n === null || n === undefined ? "—" : `${Number(n).toFixed(d)}%`);
  const money = (n) => fmt(n, 2);
  const arrow = (d) => (d > 0.05 ? "▲" : d < -0.05 ? "▼" : "•");

  /* ---------------- API ---------------- */
  async function api(path, opts = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    if (state.token) headers.Authorization = `Bearer ${state.token}`;
    const res = await fetch(path, Object.assign({}, opts, { headers }));
    if (res.status === 401 && state.token) {
      logout();
      throw new Error("session expired");
    }
    const body = res.status === 204 ? {} : await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || `${res.status}`);
    return body;
  }

  function toast(msg, kind = "") {
    const el = $("#toast");
    el.textContent = msg;
    el.className = `toast ${kind}`;
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.add("hidden"), 4200);
  }

  /* ---------------- auth ---------------- */
  function showLogin() {
    $("#login").classList.remove("hidden");
    $("#app").classList.add("hidden");
  }
  function showApp() {
    $("#login").classList.add("hidden");
    $("#app").classList.remove("hidden");
  }
  function logout() {
    state.token = "";
    localStorage.removeItem("fai_token");
    showLogin();
  }

  $("#loginBtn").onclick = async () => {
    const err = $("#loginErr");
    err.textContent = "";
    try {
      if (state.challenge) {
        const r = await api("/api/auth/verify", {
          method: "POST",
          body: JSON.stringify({ challenge_token: state.challenge, code: $("#totp").value.trim() }),
        });
        state.token = r.access_token;
        localStorage.setItem("fai_token", state.token);
        showApp();
        boot();
        return;
      }
      const r = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ username: $("#username").value.trim(), password: $("#password").value }),
      });
      if (r.step === "2fa") {
        state.challenge = r.challenge_token;
        $("#step2fa").classList.remove("hidden");
        $("#totp").focus();
        err.textContent = "";
        return;
      }
      state.token = r.access_token;
      localStorage.setItem("fai_token", state.token);
      showApp();
      boot();
    } catch (e) {
      err.textContent = e.message;
    }
  };
  $("#totp").addEventListener("keydown", (e) => e.key === "Enter" && $("#loginBtn").click());
  $("#password").addEventListener("keydown", (e) => e.key === "Enter" && $("#loginBtn").click());

  /* ---------------- nav / lang ---------------- */
  $$(".tab").forEach((tab) => {
    tab.onclick = () => {
      $$(".tab").forEach((x) => x.classList.toggle("active", x === tab));
      $$(".view").forEach((v) => v.classList.add("hidden"));
      $(`#view-${tab.dataset.view}`).classList.remove("hidden");
      if (tab.dataset.view === "audit") loadAudit();
      if (tab.dataset.view === "gate") loadGate();
    };
  });
  $("#lang").value = state.lang;
  applyLang(state.lang);
  $("#lang").onchange = (e) => {
    state.lang = e.target.value;
    localStorage.setItem("fai_lang", state.lang);
    applyLang(state.lang);
    if (state.snap) render(state.snap);
  };

  /* ---------------- data ---------------- */
  async function boot() {
    try {
      await refresh();
      connectWs();
      loadMarket();
      setInterval(refresh, 3000);
      setInterval(() => (freshTab() === "audit" ? loadAudit() : null), 5000);
      setInterval(() => (freshTab() === "gate" ? loadGate() : null), 8000);
    } catch (e) {
      toast(`load failed: ${e.message}`, "bad");
    }
  }
  const freshTab = () => $(".tab.active").dataset.view;

  async function refresh() {
    const s = await api("/api/state");
    state.snap = s;
    render(s);
    if (freshTab() === "positions") loadPositions();
  }

  function connectWs() {
    if (state.ws && state.ws.readyState <= 1) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    state.ws = ws;
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.kind === "snapshot") {
        state.snap = msg.payload;
        render(msg.payload);
      } else if (msg.kind === "decision" || msg.kind === "risk" || msg.kind === "execution") {
        // snapshot follows shortly; nothing to do
      }
    };
    ws.onclose = () => {
      state.wsRetry = Math.min(state.wsRetry + 1, 6);
      setTimeout(connectWs, 800 * state.wsRetry);
    };
    ws.onopen = () => (state.wsRetry = 0);
  }

  /* ---------------- render ---------------- */
  const AGENTS = [
    ["trend", "a.trend"], ["ml_quant", "a.ml"], ["scalping", "a.scalp"],
    ["mean_reversion", "a.mr"], ["news_sentiment", "a.news"],
    ["regime_classifier", "a.regime"], ["anomaly_detector", "a.anomaly"],
  ];

  function render(s) {
    // header chips
    chip("chipMode", s.mode.toUpperCase(), s.mode === "live" ? "bad" : s.mode === "testnet" ? "warn" : "");
    chip("chipArmed", s.armed ? "ARMED" : "DISARMED", s.armed ? "on" : "warn");
    const feed = s.feed || {};
    chip("chipFeed", `${feed.name || "?"} ${feed.healthy ? "live" : "down"}`, feed.healthy ? "on" : "bad");
    const r = s.risk || {};
    chip("chipEquity", `eq $${money(r.equity)}`, "");
    chip("chipDd", `dd ${pct(r.drawdown_pct)}`, (r.drawdown_pct || 0) > 5 ? "warn" : "");
    chip("chipKill", r.killed ? "KILLED" : "safe", r.killed ? "bad" : "on");

    // pick a symbol that has a decision
    const syms = Object.keys(s.prices || {});
    if (!syms.includes(state.symbol) && syms.length) state.symbol = syms[0];
    const sym = state.symbol;
    const dec = (s.decisions || {})[sym] || null;
    const sigs = (dec && dec.signals) || [];
    $("#marketSym").textContent = `${sym} · 15m`;

    renderAgents(sigs, dec);

    // consensus
    const cons = $("#consensus");
    if (!dec) {
      cons.innerHTML = `<span class="muted">no decision yet</span>`;
    } else {
      const net = dec.net_score || 0;
      const agree = dec.agreement || 0;
      const verdictKey = `verdict.${dec.action}`;
      cons.innerHTML = `
        <div class="verdict ${dec.action}">${t(verdictKey, state.lang)} ${arrow(net)}</div>
        <div class="muted small">net score <b class="mono">${net >= 0 ? "+" : ""}${net.toFixed(3)}</b></div>
        <div class="bar"><i style="width:${Math.min(100, Math.abs(net) * 100)}%;background:${net >= 0 ? "linear-gradient(90deg,#2fd58a,#3ee0d0)" : "linear-gradient(90deg,#ff5f6d,#9b7bff)"}"></i></div>
        <div class="muted small">agreement <b class="mono">${(agree * 100).toFixed(0)}%</b></div>
        <div class="bar"><i style="width:${agree * 100}%"></i></div>
        ${(dec.vetoes || []).map((v) => `<div class="veto ${v === "anomaly" || v === "circuit_breaker" ? "bad" : ""}">⛔ ${v}</div>`).join("")}
      `;
    }
    $("#regimeBadge").textContent = dec && dec.regime ? `regime: ${dec.regime.regime} (${(dec.regime.confidence * 100).toFixed(0)}%)` : "";

    // risk
    $("#riskBox").innerHTML = `
      <span>${t("h.equity", state.lang)}</span><b>$${money(r.equity)}</b>
      <span>${t("h.daily", state.lang)}</span><b class="${r.daily_pnl_pct >= 0 ? "pos" : "neg"}">${pct(r.daily_pnl_pct)}</b>
      <span>${t("h.drawdown", state.lang)}</span><b>${pct(r.drawdown_pct)}</b>
      <span>${t("h.heat", state.lang)}</span><b>${pct(r.open_risk_pct)}</b>
      <span>${t("h.positions", state.lang)}</span><b>${r.open_positions} / ${(r.limits || {}).max_leverage ? 3 : 3}</b>
      <span>${t("h.streak", state.lang)}</span><b>${r.consecutive_losses}</b>
      <span>${t("h.limits", state.lang)}</span><b>${(r.limits || {}).max_leverage || 3}x · ${(r.limits || {}).risk_per_trade_pct || 0.5}%</b>
      <span>daily stop</span><b>${(r.limits || {}).max_daily_loss_pct || 2}%</b>
      <span>max DD</span><b>${(r.limits || {}).max_drawdown_pct || 10}%</b>
    `;

    // pipeline
    const pipe = [];
    const fs = s.market && s.market[sym];
    pipe.push(["FEATURES", fs ? `${fs.bars["15m"] || 0} closed 15m bars · same engine as backtest` : "warming up"]);
    if (dec) {
      pipe.push(["AGENTS", `${(dec.signals || []).filter((x) => Math.abs(x.direction) > 0.01).length} voting · ${(dec.signals || []).length} evaluated`]);
      pipe.push(["META", `net ${(dec.net_score || 0).toFixed(3)} · ${(dec.vetoes || []).length} veto(s)`]);
      pipe.push(["RISK", dec.action === "enter" ? "approved (0.5% risk / 3x cap)" : "not requested"]);
      pipe.push(["EXEC", dec.action === "enter" ? "bracket placed (SL + TP)" : "no order"]);
    }
    $("#pipeline").innerHTML = pipe
      .map(([k, v]) => `<li><span class="step">${k}</span><span class="txt">${v}</span></li>`)
      .join("") + (dec && dec.explain ? dec.explain.map((e) => `<li><span class="step">·</span><span class="txt muted">${e}</span></li>`).join("") : "");

    // approvals
    renderApprovals(s.approvals || []);

    // positions quick view
    renderPositions(s.positions || []);
  }

  function chip(id, text, cls) {
    const el = $(`#${id}`);
    el.textContent = text;
    el.className = `chip ${cls || ""}`;
  }

  function renderAgents(signals, dec) {
    const host = $("#agents");
    const byName = {};
    (signals || []).forEach((s) => (byName[s.agent] = s));
    host.innerHTML = AGENTS.map(([key, label]) => {
      const s = byName[key];
      const d = s ? s.direction : 0;
      const c = s ? s.confidence : 0;
      const cls = Math.abs(d) < 0.05 ? "flat" : d > 0 ? "long" : "short";
      const col = cls === "long" ? "var(--green)" : cls === "short" ? "var(--red)" : "var(--muted)";
      const veto = s && s.veto;
      return `<div class="agent ${cls}">
        <div class="an">${t(label, state.lang)}${veto ? ' <span class="tag SHORT">VETO</span>' : ""}</div>
        <div class="ad" style="color:${veto ? "var(--red)" : col}">${veto ? "⛔" : arrow(d)} ${d >= 0 ? "+" : ""}${d.toFixed(2)}</div>
        <div class="ab"><i style="width:${Math.round(c * 100)}%;background:${veto ? "var(--red)" : col}"></i></div>
        <div class="ar">${(s && (s.veto ? s.veto_reason : s.rationale)) || "abstain"}</div>
      </div>`;
    }).join("");
  }

  function renderApprovals(items) {
    const host = $("#approvals");
    const badge = $("#apprCount");
    badge.textContent = String(items.length);
    badge.className = `chip ${items.length ? "warn" : ""}`;
    if (!items.length) {
      host.innerHTML = `<div class="muted small">${t("appr.empty", state.lang)}</div>`;
      return;
    }
    host.innerHTML = items
      .map(
        (a) => `<div class="approval">
        <div class="ap-h"><b>${a.symbol}</b> <span class="tag ${a.side}">${a.side}</span>
          <span class="muted">${a.remaining_s}s</span></div>
        <div class="ap-b mono">qty ${a.qty} @ ~${fmt(a.entry_ref, 2)} · SL ${fmt(a.stop_loss, 2)} · ${a.leverage}x · risk $${fmt(a.risk_amount, 2)}</div>
        <div class="ap-a">
          <button class="btn primary" data-approve="${a.id}">${t("appr.approve", state.lang)}</button>
          <button class="btn" data-reject="${a.id}">${t("appr.reject", state.lang)}</button>
        </div>
      </div>`
      )
      .join("");
    host.querySelectorAll("[data-approve]").forEach(
      (b) => (b.onclick = () => decideApproval(b.dataset.approve, true))
    );
    host.querySelectorAll("[data-reject]").forEach(
      (b) => (b.onclick = () => decideApproval(b.dataset.reject, false))
    );
  }

  async function decideApproval(id, approve) {
    try {
      await api(`/api/control/${approve ? "approve" : "reject"}`, {
        method: "POST",
        body: JSON.stringify({ approval_id: id, note: "console" }),
      });
      toast(`${approve ? "approved" : "rejected"} ${id}`, "ok");
      await refresh();
    } catch (e) {
      toast(e.message, "bad");
    }
  }

  function renderPositions(positions) {
    const tb = $("#posTable tbody");
    if (!positions.length) {
      tb.innerHTML = `<tr><td colspan="9" class="muted">flat — no open positions</td></tr>`;
    } else {
      tb.innerHTML = positions
        .map(
          (p) => `<tr>
        <td>${p.symbol}</td><td><span class="tag ${p.side}">${p.side}</span></td>
        <td>${p.qty}</td><td>${fmt(p.entry, 2)}</td><td>${fmt(p.stop, 2)}</td>
        <td>${(p.tps || []).map((x) => fmt(x, 2)).join(" / ") || "—"}</td>
        <td>${p.leverage}x</td>
        <td class="${p.unrealized >= 0 ? "pos" : "neg"}">${fmt(p.unrealized, 2)}</td>
        <td><button class="btn" data-close="${p.symbol}">close</button></td>
      </tr>`
        )
        .join("");
    }
    tb.querySelectorAll("[data-close]").forEach((b) => (b.onclick = () => closePos(b.dataset.close)));
  }

  async function loadPositions() {
    const s = state.snap;
    if (!s) return;
    const tb = $("#priceTable tbody");
    tb.innerHTML = Object.entries(s.prices || {})
      .map(
        ([sym, p]) => `<tr><td>${sym}</td><td>${fmt(p.price, 2)}</td><td>${fmt(p.spread_bps, 2)}</td>
        <td>${p.funding_rate === null ? "—" : (p.funding_rate * 100).toFixed(4) + "%"}</td></tr>`
      )
      .join("");
    renderPositions(s.positions || []);
  }

  /* ---------------- market chart ---------------- */
  let chartData = [];
  async function loadMarket() {
    try {
      const d = await api(`/api/market/${state.symbol}?limit=160`);
      chartData = d.candles || [];
      drawChart();
    } catch (e) { /* ignore */ }
  }
  function drawChart() {
    const canvas = $("#chart");
    if (!canvas || !chartData.length) return;
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth || 600;
    const h = 220;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const lo = Math.min(...chartData.map((c) => c.l));
    const hi = Math.max(...chartData.map((c) => c.h));
    const pad = (hi - lo) * 0.08 || 1;
    const y = (v) => h - ((v - lo + pad) / (hi - lo + 2 * pad)) * (h - 12) - 6;
    const bw = Math.max(1.2, (w - 8) / chartData.length - 1);
    chartData.forEach((c, i) => {
      const x = 4 + i * ((w - 8) / chartData.length);
      const up = c.c >= c.o;
      ctx.strokeStyle = up ? "#2fd58a" : "#ff5f6d";
      ctx.fillStyle = up ? "rgba(47,213,138,.75)" : "rgba(255,95,109,.75)";
      ctx.beginPath();
      ctx.moveTo(x + bw / 2, y(c.h));
      ctx.lineTo(x + bw / 2, y(c.l));
      ctx.stroke();
      const top = y(Math.max(c.o, c.c));
      const bot = y(Math.min(c.o, c.c));
      ctx.fillRect(x, top, bw, Math.max(1.5, bot - top));
    });
    const last = chartData[chartData.length - 1];
    ctx.fillStyle = "#8aa0bd";
    ctx.font = "11px ui-monospace, monospace";
    ctx.fillText(`${fmt(last.c, 2)}`, 8, 14);
    ctx.fillText(`low ${fmt(lo, 0)}`, 8, h - 8);
  }
  window.addEventListener("resize", () => drawChart());
  setInterval(() => { if (freshTab() === "desk") loadMarket(); }, 15000);

  /* ---------------- audit / gate ---------------- */
  async function loadAudit() {
    try {
      const d = await api("/api/audit?limit=120");
      const chain = d.chain || {};
      const badge = $("#chainBadge");
      badge.textContent = chain.ok ? `chain verified · ${chain.count}` : `BROKEN · ${chain.detail}`;
      badge.className = `chip ${chain.ok ? "on" : "bad"}`;
      $("#auditList").innerHTML = (d.records || [])
        .map(
          (r) => `<div class="aud-row">
        <span class="muted">${new Date(r.ts).toLocaleTimeString()}</span>
        <span>${r.stage}</span>
        <span>${r.kind}${r.symbol ? " · " + r.symbol : ""}</span>
        <span class="h" title='${JSON.stringify(r.payload).replace(/'/g, "")}'>${r.hash.slice(0, 18)}…</span>
      </div>`
        )
        .join("");
    } catch (e) {
      toast(e.message, "bad");
    }
  }

  async function loadGate() {
    try {
      const g = await api("/api/gate");
      const badge = $("#gateBadge");
      badge.textContent = g.passed ? "READY" : "BLOCKED";
      badge.className = `chip ${g.passed ? "on" : "bad"}`;
      $("#gateList").innerHTML = (g.checks || [])
        .map(
          (c) => `<div class="gate-item ${c.passed ? "pass" : "fail"}">
        <span class="ic">${c.passed ? "✓" : "✕"}</span>
        <span><div class="t">${c.label}</div><div class="d">${c.code}${c.detail ? " · " + c.detail : ""}</div></span>
      </div>`
        )
        .join("");
    } catch (e) {
      toast(e.message, "bad");
    }
  }

  /* ---------------- controls ---------------- */
  async function control(action, opts = {}) {
    try {
      const r = await api(`/api/control/${action}`, { method: "POST", body: JSON.stringify(opts) });
      toast(`${action}: ok`, "ok");
      if (action === "arm" && r.gate && !r.armed) toast(`arm blocked — gate failed`, "bad");
      await refresh();
    } catch (e) {
      toast(`${action}: ${e.message}`, "bad");
    }
  }

  $("#btnArm").onclick = () => {
    if (!confirm(t("word.arm", state.lang))) return;
    control("arm", { reason: "operator arm" });
  };
  $("#btnPanic").onclick = () => {
    const code = prompt(t("word.flatten", state.lang));
    if (code === null) return;
    const totp = prompt("2FA code (leave blank if not configured)") || "";
    control("flatten", { reason: "panic", confirm: code, code: totp });
  };
  async function closePos(symbol) {
    const totp = prompt(`Close ${symbol}. 2FA code (blank if not configured)`) || "";
    try {
      await api("/api/control/close", { method: "POST", body: JSON.stringify({ symbol, reason: "manual close", confirm: "CLOSE", code: totp }) });
      toast(`${symbol} closed`, "ok");
      await refresh();
    } catch (e) {
      toast(e.message, "bad");
    }
  }

  /* ---------------- backtest ---------------- */
  $("#btnRunBt").onclick = async () => {
    const btn = $("#btnRunBt");
    btn.disabled = true;
    btn.textContent = "…";
    try {
      const body = {
        symbols: $("#btSymbols").value.split(",").map((s) => s.trim()).filter(Boolean),
        bars: Number($("#btBars").value),
        fee_bps: Number($("#btFee").value),
      };
      const r = await api("/api/backtest", { method: "POST", body: JSON.stringify(body) });
      const m = r.metrics || {};
      const keys = [
        ["trades", "trades"], ["win_rate", "win rate"], ["profit_factor", "profit factor"],
        ["avg_r", "avg R"], ["expectancy", "expectancy $"], ["total_return_pct", "return %"],
        ["max_drawdown_pct", "max DD %"], ["sharpe", "sharpe"], ["fees_paid", "fees $"],
      ];
      $("#btMetrics").innerHTML = keys
        .map(([k, label]) => {
          let v = m[k];
          if (k === "win_rate") v = `${(v * 100).toFixed(1)}%`;
          else if (typeof v === "number") v = fmt(v, 2);
          return `<div class="metric"><div class="k">${label}</div><div class="v">${v}</div></div>`;
        })
        .join("");
      $("#btMetrics").innerHTML += `<div class="metric"><div class="k">ml valid acc</div><div class="v">${((r.ml || {}).valid_accuracy || 0).toFixed(3)}</div></div>
        <div class="metric"><div class="k">hit after cost</div><div class="v">${((r.ml || {}).hit_after_cost || 0).toFixed(3)}</div></div>`;
      drawEquity(r.equity_curve || []);
    } catch (e) {
      toast(e.message, "bad");
    } finally {
      btn.disabled = false;
      btn.textContent = t("bt.run", state.lang);
    }
  };

  function drawEquity(curve) {
    const c = $("#btChart");
    const dpr = window.devicePixelRatio || 1;
    const w = c.clientWidth || 600, h = 200;
    c.width = w * dpr; c.height = h * dpr;
    const ctx = c.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (curve.length < 2) return;
    const vals = curve.map((x) => x[1]);
    const lo = Math.min(...vals), hi = Math.max(...vals);
    const y = (v) => h - 12 - ((v - lo) / Math.max(hi - lo, 1e-9)) * (h - 24);
    const x = (i) => 8 + (i / (curve.length - 1)) * (w - 16);
    ctx.beginPath();
    curve.forEach((p, i) => (i ? ctx.lineTo(x(i), y(p[1])) : ctx.moveTo(x(i), y(p[1]))));
    ctx.strokeStyle = "#3ee0d0";
    ctx.lineWidth = 1.8;
    ctx.stroke();
    ctx.lineTo(x(curve.length - 1), h); ctx.lineTo(x(0), h); ctx.closePath();
    ctx.fillStyle = "rgba(62,224,208,.12)";
    ctx.fill();
  }

  /* ---------------- clock ---------------- */
  setInterval(() => {
    const d = new Date();
    $("#clock").textContent = `${d.toUTCString().slice(17, 25)} UTC`;
  }, 1000);

  /* ---------------- start ---------------- */
  if (state.token) {
    api("/api/auth/me")
      .then(() => { showApp(); boot(); })
      .catch(() => logout());
  } else {
    showLogin();
  }
})();
