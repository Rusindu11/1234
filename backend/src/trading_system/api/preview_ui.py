"""Ultra-simple bilingual (English / Sinhala) AI Trader Dashboard served at GET /.

Default view is Simple Mode: shows ONLY Balance, Today's Profit/Loss, Trade Approvals, and Open Positions.
All technical/developer panels (AI Agents, ML Training, News Shield, Backtest, Portfolio Risk, Audit Logs)
run automatically in the background and stay hidden unless the user toggles 'Advanced'.
"""

PREVIEW_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>AI Futures Trader</title>
<style>
  :root { --bg:#0b1120; --card:#111827; --border:#1f2937; --text:#f8fafc; --muted:#94a3b8; --green:#10b981; --red:#ef4444; --amber:#f59e0b; --blue:#38bdf8; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui,-apple-system,"Noto Sans Sinhala",sans-serif; background:var(--bg); color:var(--text); }
  header { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:10px; padding:14px 20px; border-bottom:1px solid var(--border); background:#0f172a; }
  .brand { font-size:17px; font-weight:700; display:flex; align-items:center; gap:8px; }
  .badge { padding:4px 10px; border-radius:999px; font-size:11px; font-weight:700; }
  .b-paper { background:#1e3a8a; color:#bfdbfe; }
  .b-testnet { background:#78350f; color:#fde68a; }
  .b-live { background:#7f1d1d; color:#fecaca; }
  .b-ok { background:#064e3b; color:#a7f3d0; }
  .b-warn { background:#7f1d1d; color:#fecaca; }
  main { max-width:960px; margin:20px auto; padding:0 16px 40px; display:grid; gap:16px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr)); gap:16px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:14px; padding:18px; }
  h2 { margin:0 0 12px; font-size:15px; color:var(--blue); font-weight:600; }
  .metric { font-size:30px; font-weight:700; margin:4px 0; }
  .sub { font-size:13px; color:var(--muted); }
  input, button { font-family:inherit; font-size:14px; border-radius:10px; }
  input { background:#0f172a; color:var(--text); border:1px solid var(--border); padding:10px 12px; width:100%; margin-bottom:10px; }
  button { cursor:pointer; border:none; padding:10px 16px; font-weight:600; color:#fff; background:#2563eb; }
  button:hover { opacity:.92; }
  button.green { background:var(--green); color:#052e16; }
  button.red { background:var(--red); }
  button.amber { background:var(--amber); color:#1f2937; }
  button.ghost { background:transparent; border:1px solid var(--border); color:var(--text); padding:7px 12px; font-size:12px; }
  button.active-toggle { background:#1e293b; border:1px solid var(--blue); color:var(--blue); }
  .row { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
  .item { border:1px solid var(--border); border-radius:10px; padding:12px; margin-bottom:8px; background:#0f172a; }
  pre { background:#090d16; border:1px solid var(--border); padding:10px; border-radius:8px; overflow:auto; max-height:220px; font-size:12px; color:#cbd5e1; }
  a { color:var(--blue); text-decoration:none; }
  .adv-banner { font-size:12px; color:var(--muted); padding:8px 12px; border:1px dashed var(--border); border-radius:10px; text-align:center; }
</style>
</head>
<body>
<header>
  <div class="brand">
    <span id="t_title">AI Trader</span>
    <span id="modeBadge" class="badge b-paper">PAPER</span>
    <span id="ksBadge" class="badge b-ok">AI ON</span>
  </div>
  <div class="row">
    <button class="ghost" onclick="setLang('en')">EN</button>
    <button class="ghost" onclick="setLang('si')">සිංහල</button>
    <button id="advBtn" class="ghost" onclick="toggleAdvanced()" style="display:none;">⚙ Advanced</button>
  </div>
</header>

<main>
  <!-- SIMPLE LOGIN -->
  <div id="loginCard" class="card" style="max-width:440px; margin:24px auto; width:100%;">
    <h2 id="t_login">Sign In</h2>
    <label class="sub" id="t_user">Username</label>
    <input id="u" value="operator" />
    <label class="sub" id="t_pass">Password</label>
    <input id="p" type="password" value="ChangeMeStrongPass!2026" />
    <label class="sub" id="t_totp">2FA Code</label>
    <input id="totp" placeholder="6-digit code" />
    <div class="row" style="margin-top:6px;">
      <button onclick="doLogin()" id="t_signin" style="flex:1;">Sign In</button>
      <button class="ghost" onclick="fillDemoTotp()" id="t_demo_totp">Auto 2FA</button>
    </div>
    <div id="loginMsg" class="sub" style="margin-top:10px;"></div>
  </div>

  <!-- SIMPLE DEFAULT HOME -->
  <div id="appArea" style="display:none;">
    <div class="grid">
      <div class="card">
        <h2 id="t_equity">My Balance</h2>
        <div id="equityVal" class="metric">0.00 USDT</div>
        <div id="pnlVal" class="sub">Today's Profit: 0.00 USDT</div>
      </div>
      <div class="card">
        <h2 id="t_quick">Auto Trading</h2>
        <div class="row">
          <button class="green" id="autoToggleBtn" onclick="toggleAutoTrading()" style="flex:1;">▶ Start Auto Trading</button>
          <button class="ghost" onclick="refreshAll()" id="t_refresh">Refresh</button>
        </div>
        <div id="actionMsg" class="sub" style="margin-top:10px;">Tap Start to let all 8 AI agents trade automatically 24/7.</div>
      </div>
    </div>

    <div class="grid" style="margin-top:16px;">
      <div class="card">
        <h2 id="t_approvals">Trades Waiting for Approval</h2>
        <div id="approvalsList" class="sub">No trades waiting right now.</div>
      </div>
      <div class="card">
        <h2 id="t_positions">Active Open Trades</h2>
        <div id="positionsList" class="sub">No open trades right now.</div>
      </div>
    </div>

    <!-- HIDDEN BY DEFAULT: ADVANCED / PRO PANELS -->
    <div id="advancedArea" style="display:none; margin-top:20px;">
      <div class="adv-banner" id="t_adv_note">Advanced Controls (Optional — everything below runs automatically in the background)</div>

      <div class="grid" style="margin-top:14px;">
        <div class="card">
          <h2 id="t_golive">Go-Live Gate (Real Money)</h2>
          <div id="gateVal" class="metric" style="font-size:18px; color:var(--amber);">LOCKED</div>
          <div id="gateSub" class="sub">Complete checks to unlock LIVE.</div>
        </div>
        <div class="card">
          <h2 id="t_agents">AI Agents (8 Agents)</h2>
          <div id="agentsList" class="sub">Loading...</div>
        </div>
      </div>

      <div class="grid" style="margin-top:14px;">
        <div class="card">
          <h2 id="t_ml_panel">ML Quant Model</h2>
          <div id="mlStatusBox" class="sub">Abstain mode until trained.</div>
          <div class="row" style="margin-top:10px;">
            <button class="green" onclick="trainPaperMl()" id="t_ml_train">Train Paper ML</button>
            <button onclick="runBacktest()" id="t_run_bt">Run Backtest</button>
            <button class="ghost" onclick="runStrategyCompare()" id="t_cmp">Compare Strategies</button>
          </div>
        </div>
        <div class="card">
          <h2 id="t_news_panel">News &amp; Macro Shield</h2>
          <div id="newsBanner" class="sub" style="margin-bottom:8px;">Normal</div>
          <div class="row" style="margin-bottom:8px;">
            <button class="ghost" onclick="ingestDemoNews()" id="t_news_bull">+ Test News</button>
            <button class="amber" onclick="scheduleDemoFomc()" id="t_news_fomc">+ Test FOMC</button>
          </div>
          <div id="newsList" class="sub">No headlines.</div>
        </div>
      </div>

      <div class="card" style="margin-top:14px;">
        <div class="row" style="justify-content:space-between; margin-bottom:8px;">
          <h2 id="t_bt_out" style="margin:0;">System Output &amp; Audit</h2>
          <div class="row">
            <a href="/docs" target="_blank"><button class="ghost">API Docs</button></a>
            <a href="/metrics" target="_blank"><button class="ghost">/metrics</button></a>
          </div>
        </div>
        <div id="auditBadge" class="sub" style="margin-bottom:8px;"></div>
        <pre id="outputBox">Ready.</pre>
      </div>
    </div>
  </div>
</main>

<script>
const I18N = {
  en: {
    t_title: "AI Trader",
    t_login: "Sign In",
    t_user: "Username", t_pass: "Password", t_totp: "2FA Code",
    t_signin: "Sign In", t_demo_totp: "Auto 2FA",
    t_equity: "My Balance", t_quick: "Auto Trading",
    auto_start: "▶ Start Auto Trading", auto_stop: "⏸ Stop Auto Trading",
    t_refresh: "Refresh",
    t_approvals: "Trades Waiting for Approval",
    t_positions: "Active Open Trades",
    t_adv_note: "Advanced Controls (Optional — everything below runs automatically in the background)",
    t_golive: "Go-Live Gate (Real Money)",
    t_agents: "AI Agents (8 Agents)",
    t_ml_panel: "ML Quant Model", t_ml_train: "Train Paper ML",
    t_run_bt: "Run Backtest", t_cmp: "Compare Strategies",
    t_news_panel: "News & Macro Shield",
    t_news_bull: "+ Test News", t_news_fomc: "+ Test FOMC",
    t_bt_out: "System Output & Audit",
    adv_off: "⚙ Advanced", adv_on: "✕ Hide Advanced",
    approve: "Approve", reject: "Reject",
    no_approvals: "No trades waiting right now.",
    no_positions: "No open trades right now.",
    pnl_prefix: "Today's Profit: ",
    ai_note: "Tap Start to let all 8 AI agents trade automatically 24/7."
  },
  si: {
    t_title: "AI වෙළඳ යෙදුම",
    t_login: "පිවිසෙන්න",
    t_user: "පරිශීලක නාමය", t_pass: "මුරපදය", t_totp: "2FA කේතය",
    t_signin: "පිවිසෙන්න", t_demo_totp: "ස්වයං 2FA",
    t_equity: "මගේ ශේෂය", t_quick: "ස්වයංක්‍රීය වෙළඳාම",
    auto_start: "▶ ස්වයංක්‍රීය වෙළඳාම අරඹන්න", auto_stop: "⏸ ස්වයංක්‍රීය වෙළඳාම නවත්වන්න",
    t_refresh: "යාවත්කාලීන",
    t_approvals: "අනුමැතිය බලාපොරොත්තු වන ගනුදෙනු",
    t_positions: "දැනට විවෘත ගනුදෙනු",
    t_adv_note: "උසස් සැකසුම් (අවශ්‍ය නම් පමණක් — මේ සියල්ල පසුබිමෙන් ස්වයංක්‍රීයව ක්‍රියාත්මක වේ)",
    t_golive: "Go-Live දොරටුව",
    t_agents: "AI නියෝජිතයන් (8)",
    t_ml_panel: "ML Quant ආකෘතිය", t_ml_train: "ML පුහුණු කරන්න",
    t_run_bt: "පසු-පරීක්ෂණය", t_cmp: "උපාය සංසන්දනය",
    t_news_panel: "පුවත් ආරක්ෂාව",
    t_news_bull: "+ පුවත් පරීක්ෂා", t_news_fomc: "+ FOMC පරීක්ෂා",
    t_bt_out: "පද්ධති ප්‍රතිදානය",
    adv_off: "⚙ උසස්", adv_on: "✕ සරල පෙනුම",
    approve: "අනුමත කරන්න", reject: "ප්‍රතික්ෂේප",
    no_approvals: "අනුමැතිය බලාපොරොත්තු වන ගනුදෙනු නැත.",
    no_positions: "දැනට විවෘත ගනුදෙනු නැත.",
    pnl_prefix: "අද ලාභය/අලාභය: ",
    ai_note: "AI නියෝජිතයන් 8 දෙනාට ස්වයංක්‍රීයව 24/7 trade කරන්න අරඹන්න ඔබන්න."
  }
};

let lang = "en";
let token = "";
let showAdvanced = false;
let autoRunning = false;

function setLang(l) {
  lang = l;
  const dict = I18N[l];
  for (const [k, v] of Object.entries(dict)) {
    const el = document.getElementById(k);
    if (el) el.textContent = v;
  }
  const ab = document.getElementById("advBtn");
  if (ab) ab.textContent = showAdvanced ? dict.adv_on : dict.adv_off;
  document.getElementById("actionMsg").textContent = dict.ai_note;
  if (token) refreshAll();
}

function toggleAdvanced() {
  showAdvanced = !showAdvanced;
  document.getElementById("advancedArea").style.display = showAdvanced ? "block" : "none";
  const ab = document.getElementById("advBtn");
  ab.textContent = showAdvanced ? I18N[lang].adv_on : I18N[lang].adv_off;
  ab.className = showAdvanced ? "ghost active-toggle" : "ghost";
  if (showAdvanced && token) refreshAdvanced();
}

async function fillDemoTotp() {
  const r = await fetch("/api/v1/demo/preview-totp");
  if (!r.ok) { document.getElementById("loginMsg").textContent = "Preview TOTP disabled"; return; }
  const d = await r.json();
  document.getElementById("totp").value = d.totp_code;
}

async function doLogin() {
  const res = await fetch("/api/v1/auth/login", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({
      username: document.getElementById("u").value,
      password: document.getElementById("p").value,
      totp_code: document.getElementById("totp").value
    })
  });
  const data = await res.json();
  if (!res.ok) {
    document.getElementById("loginMsg").textContent = data.detail || "Login failed";
    return;
  }
  token = data.access_token;
  document.getElementById("loginCard").style.display = "none";
  document.getElementById("appArea").style.display = "block";
  document.getElementById("advBtn").style.display = "inline-block";
  await refreshAll();
  setInterval(refreshAll, 5000);
}

async function api(path, opts={}) {
  opts.headers = Object.assign({"Authorization": "Bearer " + token, "Content-Type": "application/json"}, opts.headers || {});
  const r = await fetch(path, opts);
  return {ok: r.ok, data: await r.json()};
}

async function refreshAll() {
  if (!token) return;
  const dash = await api("/api/v1/dashboard");
  if (!dash.ok) return;
  const d = dash.data;
  const m = d.account.mode;
  const mb = document.getElementById("modeBadge");
  mb.textContent = m;
  mb.className = "badge " + (m === "LIVE" ? "b-live" : (m === "TESTNET" ? "b-testnet" : "b-paper"));

  const ks = document.getElementById("ksBadge");
  const at = d.auto_trading || {};
  autoRunning = !!at.running;
  ks.textContent = d.kill_switch.active ? "STOPPED" : (autoRunning ? "AUTO ON" : "READY");
  ks.className = "badge " + (d.kill_switch.active ? "b-warn" : "b-ok");

  const btn = document.getElementById("autoToggleBtn");
  if (btn) {
    btn.textContent = autoRunning ? I18N[lang].auto_stop : I18N[lang].auto_start;
    btn.className = autoRunning ? "amber" : "green";
  }
  if (autoRunning) {
    document.getElementById("actionMsg").textContent =
      `AUTO RUNNING • Scans: ${at.ticks_processed || 0} | Auto Trades: ${at.trades_opened_auto || 0} | ML: ${at.ml_ready ? "READY" : "WARMING"}`;
  } else {
    document.getElementById("actionMsg").textContent = I18N[lang].ai_note;
  }

  document.getElementById("equityVal").textContent = d.account.equity_usdt.toFixed(2) + " USDT";
  document.getElementById("pnlVal").textContent = I18N[lang].pnl_prefix + d.account.daily_pnl_usdt.toFixed(2) + " USDT";

  const al = document.getElementById("approvalsList");
  if (!d.pending_approvals.length) {
    al.innerHTML = `<div class='sub'>${I18N[lang].no_approvals}</div>`;
  } else {
    al.innerHTML = d.pending_approvals.map(a => `
      <div class="item">
        <div><strong>${a.signal.symbol} • ${a.signal.direction}</strong></div>
        <div class="sub">Entry: ${a.signal.entry_price} | SL: ${a.signal.stop_loss} | TP: ${a.signal.take_profit}</div>
        <div class="row" style="margin-top:10px;">
          <button class="green" onclick="decide('${a.approval_id}','approve')">${I18N[lang].approve}</button>
          <button class="red" onclick="decide('${a.approval_id}','reject')">${I18N[lang].reject}</button>
        </div>
      </div>`).join("");
  }

  const pl = document.getElementById("positionsList");
  if (!d.positions.length) {
    pl.innerHTML = `<div class='sub'>${I18N[lang].no_positions}</div>`;
  } else {
    pl.innerHTML = d.positions.map(p => `
      <div class="item">
        <div><strong>${p.symbol} (${p.side})</strong> • ${p.unrealized_pnl >= 0 ? "+" : ""}${p.unrealized_pnl.toFixed(2)} USDT</div>
        <div class="sub">Entry: ${p.entry_price} | SL: ${p.stop_loss} | TP: ${p.take_profit}</div>
      </div>`).join("");
  }

  if (showAdvanced) {
    document.getElementById("gateVal").textContent = d.golive_gate.unlocked ? "UNLOCKED" : `LOCKED (${d.golive_gate.failed_checks.length} left)`;
    document.getElementById("gateSub").textContent = d.golive_gate.unlocked ? "Real LIVE unlocked." : d.golive_gate.failed_checks.slice(0,4).join(", ");
    await refreshAdvanced();
  }
}

async function refreshAdvanced() {
  const ag = await api("/api/v1/agents");
  if (ag.ok) {
    document.getElementById("agentsList").innerHTML = Object.values(ag.data.agents).map(x => `
      <div class="item"><strong>${x.name}</strong> — ${x.active ? "ON" : "PAUSED"} | Win: ${(x.rolling_win_rate*100).toFixed(0)}%</div>`).join("");
  }
  const ml = await api("/api/v1/ml/status");
  if (ml.ok) {
    const ch = ml.data.champion;
    document.getElementById("mlStatusBox").innerHTML = ch
      ? `<div class="item"><strong>${ch.version}</strong> (${ch.symbol}) • Win ${(ch.metrics.oos_win_rate*100).toFixed(1)}%</div>`
      : "<div class='sub'>No champion loaded.</div>";
  }
  const nw = await api("/api/v1/news");
  if (nw.ok) {
    const bo = nw.data.active_macro_blackout;
    document.getElementById("newsBanner").innerHTML = bo
      ? `<span class="badge b-warn">BLACKOUT: ${bo.title}</span>`
      : `<span class="badge b-ok">CLEAR</span>`;
    const items = nw.data.recent_items || [];
    document.getElementById("newsList").innerHTML = !items.length ? "<div class='sub'>No headlines.</div>" : items.slice(0,3).map(it => `<div class="item">${it.title}</div>`).join("");
  }
  const lg = await api("/api/v1/logs");
  if (lg.ok) {
    document.getElementById("auditBadge").textContent = lg.data.audit_chain_valid ? "Audit Chain: VERIFIED" : "AUDIT TAMPER";
  }
}

async function toggleAutoTrading() {
  const path = autoRunning ? "/api/v1/auto-trading/stop" : "/api/v1/auto-trading/start";
  document.getElementById("actionMsg").textContent = autoRunning ? "Stopping..." : "Starting AI & training ML...";
  const r = await api(path, {method:"POST", body: JSON.stringify({})});
  if (!r.ok) {
    document.getElementById("actionMsg").textContent = r.data.detail || "Action failed";
  }
  await refreshAll();
}

async function simulateSignal() {
  const r = await api("/api/v1/demo/simulate-signal", {method:"POST"});
  document.getElementById("actionMsg").textContent = r.ok ? "New trade ready for approval!" : (r.data.detail || "Failed");
  await refreshAll();
}

async function decide(id, act) {
  const opts = act === "reject" ? {method:"POST", body: JSON.stringify({note:"Rejected"})} : {method:"POST"};
  await api(`/api/v1/approvals/${id}/${act}`, opts);
  await refreshAll();
}

async function trainPaperMl() {
  const ver = "v" + Date.now().toString().slice(-4);
  const r = await api("/api/v1/ml/train", {method:"POST", body: JSON.stringify({symbol:"ETHUSDT", version: ver, use_paper_synthetic_if_empty:true, promote_if_passed:true})});
  document.getElementById("outputBox").textContent = JSON.stringify(r.data, null, 2);
  await refreshAll();
}

async function runBacktest() {
  const r = await api("/api/v1/backtest/run", {method:"POST", body: JSON.stringify({symbol:"ETHUSDT", bars:150, initial_equity:10000})});
  document.getElementById("outputBox").textContent = JSON.stringify(r.data, null, 2);
}

async function runStrategyCompare() {
  const r = await api("/api/v1/backtest/compare-strategies", {method:"POST", body: JSON.stringify({symbol:"ETHUSDT", bars:150, initial_equity:10000})});
  document.getElementById("outputBox").textContent = JSON.stringify(r.data, null, 2);
}

async function ingestDemoNews() {
  const r = await api("/api/v1/news/ingest", {method:"POST", body: JSON.stringify({source:"CoinDesk", title:"Bitcoin Spot ETF Approved With Record Inflows"})});
  document.getElementById("outputBox").textContent = JSON.stringify(r.data, null, 2);
  await refreshAll();
}

async function scheduleDemoFomc() {
  const in5m = new Date(Date.now() + 5 * 60 * 1000).toISOString();
  const r = await api("/api/v1/news/macro-events", {method:"POST", body: JSON.stringify({title:"FOMC Interest Rate Decision", scheduled_at: in5m, impact:"HIGH"})});
  document.getElementById("outputBox").textContent = JSON.stringify(r.data, null, 2);
  await refreshAll();
}
</script>
</body>
</html>
"""
