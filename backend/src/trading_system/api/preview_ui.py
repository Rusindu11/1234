"""Lightweight bilingual (English / Sinhala) Paper & Operator Preview Dashboard served at GET /.

Uses ONLY relative URLs (no localhost/127.0.0.1) so it works behind Nginx and Arena live preview proxies.
"""

PREVIEW_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>AI USD-M Futures Trader — Paper &amp; Go-Live Console</title>
<style>
  :root { --bg:#0b1120; --card:#111827; --border:#1f2937; --text:#f8fafc; --muted:#94a3b8; --green:#10b981; --red:#ef4444; --amber:#f59e0b; --blue:#38bdf8; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui,-apple-system,"Noto Sans Sinhala",sans-serif; background:var(--bg); color:var(--text); }
  header { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px; padding:16px 24px; border-bottom:1px solid var(--border); background:#0f172a; }
  .brand { font-size:18px; font-weight:700; display:flex; align-items:center; gap:10px; }
  .badge { padding:4px 10px; border-radius:999px; font-size:12px; font-weight:700; }
  .b-paper { background:#1e3a8a; color:#bfdbfe; }
  .b-testnet { background:#78350f; color:#fde68a; }
  .b-live { background:#7f1d1d; color:#fecaca; }
  .b-ok { background:#064e3b; color:#a7f3d0; }
  .b-warn { background:#7f1d1d; color:#fecaca; }
  main { max-width:1180px; margin:20px auto; padding:0 16px 40px; display:grid; gap:16px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr)); gap:16px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; }
  h2 { margin:0 0 12px; font-size:15px; color:var(--blue); }
  .metric { font-size:26px; font-weight:700; margin:4px 0; }
  .sub { font-size:12px; color:var(--muted); }
  input, button, select { font-family:inherit; font-size:13px; border-radius:8px; }
  input { background:#0f172a; color:var(--text); border:1px solid var(--border); padding:8px 10px; width:100%; margin-bottom:8px; }
  button { cursor:pointer; border:none; padding:8px 14px; font-weight:600; color:#fff; background:#2563eb; }
  button:hover { opacity:.92; }
  button.green { background:var(--green); color:#052e16; }
  button.red { background:var(--red); }
  button.amber { background:var(--amber); color:#1f2937; }
  button.ghost { background:transparent; border:1px solid var(--border); color:var(--text); }
  .row { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
  .item { border:1px solid var(--border); border-radius:8px; padding:10px; margin-bottom:8px; background:#0f172a; }
  pre { background:#090d16; border:1px solid var(--border); padding:10px; border-radius:8px; overflow:auto; max-height:220px; font-size:12px; color:#cbd5e1; }
  a { color:var(--blue); text-decoration:none; }
</style>
</head>
<body>
<header>
  <div class="brand">
    <span id="t_title">AI USD-M Futures Trader</span>
    <span id="modeBadge" class="badge b-paper">PAPER</span>
    <span id="execBadge" class="badge b-ok">MANUAL_APPROVAL</span>
    <span id="ksBadge" class="badge b-ok">NORMAL</span>
  </div>
  <div class="row">
    <button class="ghost" onclick="setLang('en')">English</button>
    <button class="ghost" onclick="setLang('si')">සිංහල</button>
    <a href="/docs" target="_blank"><button class="ghost">API Docs (/docs)</button></a>
    <a href="/metrics" target="_blank"><button class="ghost">/metrics</button></a>
  </div>
</header>

<main>
  <div id="loginCard" class="card">
    <h2 id="t_login">Operator Sign In (JWT + 2FA TOTP)</h2>
    <div class="grid">
      <div><label class="sub" id="t_user">Username</label><input id="u" value="operator" /></div>
      <div><label class="sub" id="t_pass">Password</label><input id="p" type="password" value="ChangeMeStrongPass!2026" /></div>
      <div><label class="sub" id="t_totp">2FA TOTP Code</label><input id="totp" placeholder="6-digit TOTP" /></div>
    </div>
    <div class="row">
      <button onclick="doLogin()" id="t_signin">Sign In</button>
      <button class="ghost" onclick="fillDemoTotp()" id="t_demo_totp">Auto-fill Paper Preview 2FA</button>
      <span id="loginMsg" class="sub"></span>
    </div>
  </div>

  <div id="appArea" style="display:none; gap:16px;" class="grid-root">
    <div class="grid">
      <div class="card">
        <h2 id="t_equity">Account Equity</h2>
        <div id="equityVal" class="metric">0.00 USDT</div>
        <div id="pnlVal" class="sub">Daily PnL: 0.00 USDT</div>
        <div id="capVal" class="sub">Intended Capital: 100.00 USDT | Cap: 3x</div>
      </div>
      <div class="card">
        <h2 id="t_golive">Go-Live Gate (Real Money)</h2>
        <div id="gateVal" class="metric" style="font-size:18px; color:var(--amber);">LOCKED</div>
        <div id="gateSub" class="sub">Complete all 16 checks to unlock LIVE.</div>
      </div>
      <div class="card">
        <h2 id="t_actions">Paper Mode Quick Actions</h2>
        <div class="row">
          <button class="green" onclick="simulateSignal()" id="t_sim_sig">+ Simulate Paper Signal</button>
          <button onclick="runBacktest()" id="t_run_bt">Run Backtest</button>
          <button class="ghost" onclick="refreshAll()" id="t_refresh">Refresh</button>
        </div>
        <div id="actionMsg" class="sub" style="margin-top:8px;"></div>
      </div>
    </div>

    <div class="grid" style="margin-top:16px;">
      <div class="card">
        <h2 id="t_approvals">Pending Signal Approvals (60s Auto-Expire)</h2>
        <div id="approvalsList" class="sub">No pending signals.</div>
      </div>
      <div class="card">
        <h2 id="t_positions">Open Positions (with Live SL/TP)</h2>
        <div id="positionsList" class="sub">No open positions.</div>
      </div>
    </div>

    <div class="grid" style="margin-top:16px;">
      <div class="card">
        <h2 id="t_agents">AI Agents &amp; Weights</h2>
        <div id="agentsList" class="sub">Loading...</div>
      </div>
      <div class="card">
        <h2 id="t_bt_out">Backtest / Weekly Report / Audit Chain</h2>
        <div id="auditBadge" class="sub" style="margin-bottom:8px;"></div>
        <pre id="outputBox">Ready in PAPER + MANUAL_APPROVAL mode.</pre>
      </div>
    </div>
  </div>
</main>

<script>
const I18N = {
  en: {
    t_title: "AI USD-M Futures Trader",
    t_login: "Operator Sign In (JWT + 2FA TOTP)",
    t_user: "Username", t_pass: "Password", t_totp: "2FA TOTP Code",
    t_signin: "Sign In", t_demo_totp: "Auto-fill Paper Preview 2FA",
    t_equity: "Account Equity", t_golive: "Go-Live Gate (Real Money)",
    t_actions: "Paper Mode Quick Actions", t_sim_sig: "+ Simulate Paper Signal",
    t_run_bt: "Run Backtest", t_refresh: "Refresh",
    t_approvals: "Pending Signal Approvals (60s Auto-Expire)",
    t_positions: "Open Positions (with Live SL/TP)",
    t_agents: "AI Agents & Weights",
    t_bt_out: "Backtest / Weekly Report / Audit Chain",
    approve: "Approve", reject: "Reject"
  },
  si: {
    t_title: "AI Futures වෙළඳ පද්ධතිය",
    t_login: "ක්‍රියාකරු පිවිසුම (JWT + 2FA TOTP)",
    t_user: "පරිශීලක නාමය", t_pass: "මුරපදය", t_totp: "2FA TOTP කේතය",
    t_signin: "පිවිසෙන්න", t_demo_totp: "Paper Preview 2FA ස්වයංක්‍රීයව පුරවන්න",
    t_equity: "ගිණුම් ශේෂය (Equity)", t_golive: "Go-Live දොරටුව (ඇත්ත සල්ලි)",
    t_actions: "Paper මාදිලියේ ක්ෂණික ක්‍රියා", t_sim_sig: "+ Paper සංඥාවක් සාදන්න",
    t_run_bt: "පසු-පරීක්ෂණය අරඹන්න", t_refresh: "යාවත්කාලීන කරන්න",
    t_approvals: "අනුමැතිය බලාපොරොත්තු වන සංඥා (තත්පර 60)",
    t_positions: "විවෘත ස්ථාන (SL/TP සමඟ)",
    t_agents: "AI නියෝජිතයන් සහ බර",
    t_bt_out: "පසු-පරීක්ෂණ / සතිපතා වාර්තාව / විගණන දාමය",
    approve: "අනුමත කරන්න", reject: "ප්‍රතික්ෂේප කරන්න"
  }
};
let lang = "en";
let token = "";

function setLang(l) {
  lang = l;
  const dict = I18N[l];
  for (const [k, v] of Object.entries(dict)) {
    const el = document.getElementById(k);
    if (el) el.textContent = v;
  }
  if (token) refreshAll();
}

async function fillDemoTotp() {
  const r = await fetch("/api/v1/demo/preview-totp");
  if (!r.ok) { document.getElementById("loginMsg").textContent = "Preview TOTP disabled in production"; return; }
  const d = await r.json();
  document.getElementById("totp").value = d.totp_code;
  document.getElementById("loginMsg").textContent = "Paper Preview 2FA filled.";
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
  document.getElementById("execBadge").textContent = d.account.execution_mode;
  const ks = document.getElementById("ksBadge");
  ks.textContent = d.kill_switch.active ? "KILL SWITCH ON" : "NORMAL";
  ks.className = "badge " + (d.kill_switch.active ? "b-warn" : "b-ok");

  document.getElementById("equityVal").textContent = d.account.equity_usdt.toFixed(2) + " USDT";
  document.getElementById("pnlVal").textContent = "Daily PnL: " + d.account.daily_pnl_usdt.toFixed(2) + " USDT";
  document.getElementById("capVal").textContent = `Intended Capital: ${d.config.intended_capital_usdt} USDT | Leverage Cap: ${d.config.leverage_cap}x | Risk: ${d.config.risk_per_trade_pct}%`;

  document.getElementById("gateVal").textContent = d.golive_gate.unlocked ? "UNLOCKED (10% 14d Ramp)" : `LOCKED (${d.golive_gate.failed_checks.length} checks left)`;
  document.getElementById("gateSub").textContent = d.golive_gate.unlocked ? "Real LIVE mode unlocked." : "Remaining: " + d.golive_gate.failed_checks.slice(0,4).join(", ") + "...";

  const al = document.getElementById("approvalsList");
  if (!d.pending_approvals.length) {
    al.innerHTML = "<div class='sub'>No pending signals. Click '+ Simulate Paper Signal' to test.</div>";
  } else {
    al.innerHTML = d.pending_approvals.map(a => `
      <div class="item">
        <div><strong>${a.signal.symbol} • ${a.signal.direction}</strong> (Conf ${(a.signal.confidence*100).toFixed(0)}%)</div>
        <div class="sub">Entry: ${a.signal.entry_price} | SL: ${a.signal.stop_loss} | TP: ${a.signal.take_profit} | Risk: ${a.risk_usdt.toFixed(2)} USDT</div>
        <div class="row" style="margin-top:8px;">
          <button class="green" onclick="decide('${a.approval_id}','approve')">${I18N[lang].approve}</button>
          <button class="red" onclick="decide('${a.approval_id}','reject')">${I18N[lang].reject}</button>
        </div>
      </div>`).join("");
  }

  const pl = document.getElementById("positionsList");
  if (!d.positions.length) {
    pl.innerHTML = "<div class='sub'>No open positions.</div>";
  } else {
    pl.innerHTML = d.positions.map(p => `
      <div class="item">
        <div><strong>${p.symbol} (${p.side})</strong> Qty: ${p.quantity} | ${p.leverage}x</div>
        <div class="sub">Entry: ${p.entry_price} | SL: ${p.stop_loss} | TP: ${p.take_profit}</div>
        <div class="sub">uPnL: ${p.unrealized_pnl.toFixed(2)} USDT | Regime: ${p.regime_at_entry}</div>
      </div>`).join("");
  }

  const ag = await api("/api/v1/agents");
  if (ag.ok) {
    document.getElementById("agentsList").innerHTML = Object.values(ag.data.agents).map(x => `
      <div class="item">
        <strong>${x.name}</strong> — ${x.active ? "ACTIVE" : "SUSPENDED"} | Weight: ${x.effective_weight} | WinRate: ${(x.rolling_win_rate*100).toFixed(0)}%
      </div>`).join("");
  }

  const lg = await api("/api/v1/logs");
  if (lg.ok) {
    document.getElementById("auditBadge").textContent = (lg.data.audit_chain_valid ? "Audit Hash-Chain: VERIFIED — " : "AUDIT TAMPER — ") + lg.data.audit_chain_message;
  }
}

async function simulateSignal() {
  const r = await api("/api/v1/demo/simulate-signal", {method:"POST"});
  document.getElementById("actionMsg").textContent = r.ok ? ("Queued approval: " + r.data.approval_id) : (r.data.detail || "Failed");
  await refreshAll();
}

async function decide(id, act) {
  const opts = act === "reject" ? {method:"POST", body: JSON.stringify({note:"Rejected in console"})} : {method:"POST"};
  const r = await api(`/api/v1/approvals/${id}/${act}`, opts);
  document.getElementById("outputBox").textContent = JSON.stringify(r.data, null, 2);
  await refreshAll();
}

async function runBacktest() {
  document.getElementById("actionMsg").textContent = "Running backtest...";
  const r = await api("/api/v1/backtest/run", {method:"POST", body: JSON.stringify({symbol:"ETHUSDT", bars:150, initial_equity:10000})});
  document.getElementById("actionMsg").textContent = "Backtest finished.";
  document.getElementById("outputBox").textContent = JSON.stringify(r.data, null, 2);
}
</script>
</body>
</html>
"""
