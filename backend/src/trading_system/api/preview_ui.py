"""Modern dark fintech bilingual (English / Sinhala) AI Futures Trader Web App served at GET /.

Simple Mode by default: sleek Hero Portfolio + live SVG Equity Curve, Live BTC/ETH/SOL ticker strip,
1-tap Auto Trading toggle with pulsing AI status, and clean Position/Approval cards.
All advanced/developer controls stay hidden unless the user clicks the gear icon.
"""

PREVIEW_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>AI Trader — Autonomous Crypto Futures</title>
<style>
  :root {
    --bg: #060913;
    --bg-glow: radial-gradient(900px 500px at 15% -10%, rgba(16, 185, 129, 0.12), transparent 60%),
               radial-gradient(800px 500px at 85% 0%, rgba(56, 189, 248, 0.11), transparent 55%);
    --card: rgba(15, 23, 42, 0.76);
    --card-solid: #0f172a;
    --surface: rgba(30, 41, 59, 0.55);
    --border: rgba(148, 163, 184, 0.13);
    --border-strong: rgba(148, 163, 184, 0.24);
    --text: #f8fafc;
    --muted: #94a3b8;
    --dim: #64748b;
    --green: #10b981;
    --green-soft: rgba(16, 185, 129, 0.14);
    --red: #f43f5e;
    --red-soft: rgba(244, 63, 94, 0.14);
    --amber: #f59e0b;
    --amber-soft: rgba(245, 158, 11, 0.14);
    --blue: #38bdf8;
    --blue-soft: rgba(56, 189, 248, 0.14);
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", "Noto Sans Sinhala", Roboto, sans-serif;
    background: var(--bg);
    background-image: var(--bg-glow);
    background-attachment: fixed;
    color: var(--text);
    -webkit-font-smoothing: antialiased;
  }

  /* Top Navigation Bar */
  .topbar {
    position: sticky; top: 0; z-index: 30;
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    background: rgba(6, 9, 19, 0.78);
    border-bottom: 1px solid var(--border);
  }
  .topbar-inner {
    max-width: 1060px; margin: 0 auto;
    padding: 12px 20px;
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
  }
  .brand {
    display: flex; align-items: center; gap: 10px;
    font-weight: 700; font-size: 16px; letter-spacing: -0.02em;
  }
  .logo-mark {
    width: 34px; height: 34px; border-radius: 11px;
    background: linear-gradient(135deg, #10b981 0%, #0ea5e9 100%);
    display: grid; place-items: center;
    box-shadow: 0 6px 20px rgba(16, 185, 129, 0.28);
  }
  .pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 10px; border-radius: 999px;
    font-size: 11px; font-weight: 700; letter-spacing: 0.03em;
  }
  .pill-paper { background: var(--blue-soft); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.28); }
  .pill-testnet { background: var(--amber-soft); color: #fcd34d; border: 1px solid rgba(245,158,11,0.28); }
  .pill-live { background: var(--red-soft); color: #fda4af; border: 1px solid rgba(244,63,94,0.3); }
  .pill-on { background: var(--green-soft); color: #6ee7b7; border: 1px solid rgba(16,185,129,0.3); }
  .pill-off { background: var(--surface); color: var(--muted); border: 1px solid var(--border); }

  .pulse-dot {
    width: 7px; height: 7px; border-radius: 50%; background: var(--green);
    box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7);
    animation: pulse 1.8s infinite;
  }
  @keyframes pulse {
    0% { box-shadow: 0 0 0 0 rgba(16,185,129,0.65); }
    70% { box-shadow: 0 0 0 8px rgba(16,185,129,0); }
    100% { box-shadow: 0 0 0 0 rgba(16,185,129,0); }
  }

  .seg {
    display: inline-flex; padding: 3px; border-radius: 10px;
    background: var(--surface); border: 1px solid var(--border);
  }
  .seg button {
    border: none; background: transparent; color: var(--muted);
    padding: 5px 10px; border-radius: 7px; font-size: 12px; font-weight: 600;
    cursor: pointer; transition: all .18s ease;
  }
  .seg button.active { background: #1e293b; color: #fff; box-shadow: 0 2px 6px rgba(0,0,0,0.25); }
  .icon-btn {
    border: 1px solid var(--border); background: var(--surface); color: var(--muted);
    width: 34px; height: 34px; border-radius: 10px; display: grid; place-items: center;
    cursor: pointer; transition: all .18s ease; font-size: 15px;
  }
  .icon-btn:hover, .icon-btn.active { color: #fff; border-color: var(--blue); background: var(--blue-soft); }

  main { max-width: 1060px; margin: 0 auto; padding: 24px 20px 56px; }

  /* Glass Cards */
  .card {
    background: var(--card);
    backdrop-filter: blur(18px);
    -webkit-backdrop-filter: blur(18px);
    border: 1px solid var(--border);
    border-radius: 20px;
    padding: 22px;
    box-shadow: 0 12px 36px rgba(0, 0, 0, 0.28);
  }
  .card-title {
    display: flex; align-items: center; justify-content: space-between;
    margin-bottom: 14px; font-size: 13px; font-weight: 600;
    color: var(--muted); letter-spacing: 0.02em; text-transform: uppercase;
  }

  /* Login View */
  .login-wrap { max-width: 420px; margin: 48px auto; }
  .login-head { text-align: center; margin-bottom: 24px; }
  .login-head .logo-big {
    width: 58px; height: 58px; border-radius: 18px; margin: 0 auto 14px;
    background: linear-gradient(135deg, #10b981 0%, #0ea5e9 100%);
    display: grid; place-items: center;
    box-shadow: 0 12px 30px rgba(16, 185, 129, 0.3);
  }
  .login-head h1 { margin: 0 0 6px; font-size: 22px; letter-spacing: -0.02em; }
  .login-head p { margin: 0; font-size: 13px; color: var(--muted); }
  .field { margin-bottom: 12px; }
  .field label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 6px; font-weight: 500; }
  .field input {
    width: 100%; padding: 12px 14px; border-radius: 12px;
    background: rgba(6, 9, 19, 0.72); border: 1px solid var(--border);
    color: var(--text); font-size: 14px; outline: none; transition: border .18s;
  }
  .field input:focus { border-color: var(--blue); }

  /* Buttons */
  .btn {
    border: none; border-radius: 13px; padding: 12px 18px;
    font-family: inherit; font-size: 14px; font-weight: 700;
    cursor: pointer; transition: transform .12s ease, opacity .18s ease, box-shadow .18s ease;
    display: inline-flex; align-items: center; justify-content: center; gap: 8px;
  }
  .btn:active { transform: scale(0.98); }
  .btn-primary {
    background: linear-gradient(135deg, #10b981 0%, #059669 100%);
    color: #022c22; box-shadow: 0 8px 24px rgba(16, 185, 129, 0.28);
  }
  .btn-primary:hover { opacity: 0.94; }
  .btn-stop {
    background: linear-gradient(135deg, #f59e0b 0%, #ea580c 100%);
    color: #fff; box-shadow: 0 8px 24px rgba(234, 88, 12, 0.28);
  }
  .btn-danger { background: var(--red); color: #fff; }
  .btn-ghost {
    background: var(--surface); color: var(--text);
    border: 1px solid var(--border); font-weight: 600; font-size: 13px; padding: 9px 14px;
  }
  .btn-ghost:hover { border-color: var(--border-strong); background: rgba(51,65,85,0.6); }
  .btn-full { width: 100%; }

  /* Dashboard Layout */
  .hero-grid { display: grid; grid-template-columns: 1.35fr 1fr; gap: 18px; }
  .two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; margin-top: 18px; }
  @media (max-width: 800px) {
    .hero-grid, .two-col { grid-template-columns: 1fr; }
    .topbar-inner { padding: 10px 14px; }
    main { padding: 16px 14px 48px; }
  }

  .equity-num {
    font-size: 40px; font-weight: 800; letter-spacing: -0.03em;
    font-variant-numeric: tabular-nums; line-height: 1.1; margin: 4px 0 10px;
  }
  .equity-unit { font-size: 16px; font-weight: 600; color: var(--muted); margin-left: 6px; }
  .pnl-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .pnl-chip {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 5px 11px; border-radius: 999px; font-size: 13px; font-weight: 700;
    font-variant-numeric: tabular-nums;
  }
  .pnl-pos { background: var(--green-soft); color: #34d399; }
  .pnl-neg { background: var(--red-soft); color: #fb7185; }

  .chart-wrap {
    margin-top: 16px; height: 96px; width: 100%;
    border-radius: 14px; background: rgba(6, 9, 19, 0.45);
    border: 1px solid rgba(148,163,184,0.08); overflow: hidden;
  }

  /* Market Ticker Strip */
  .ticker-strip {
    display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-top: 14px;
  }
  .ticker {
    background: rgba(6, 9, 19, 0.5); border: 1px solid var(--border);
    border-radius: 14px; padding: 10px 12px;
    display: flex; align-items: center; justify-content: space-between;
  }
  .coin-left { display: flex; align-items: center; gap: 8px; }
  .coin-dot {
    width: 28px; height: 28px; border-radius: 9px;
    display: grid; place-items: center; font-weight: 800; font-size: 12px;
  }
  .c-btc { background: rgba(245,158,11,0.18); color: #fbbf24; }
  .c-eth { background: rgba(99,102,241,0.22); color: #a5b4fc; }
  .c-sol { background: rgba(20,184,166,0.2); color: #5eead4; }
  .coin-sym { font-weight: 700; font-size: 13px; }
  .coin-px { font-size: 13px; font-weight: 700; font-variant-numeric: tabular-nums; color: #e2e8f0; }

  /* Auto Trading Card */
  .auto-hero {
    display: flex; flex-direction: column; justify-content: space-between; height: 100%;
  }
  .auto-status-box {
    display: flex; align-items: center; gap: 12px;
    padding: 14px; border-radius: 14px;
    background: rgba(6, 9, 19, 0.5); border: 1px solid var(--border);
    margin-bottom: 14px;
  }
  .auto-ring {
    width: 42px; height: 42px; border-radius: 14px; flex-shrink: 0;
    display: grid; place-items: center;
    background: var(--surface); color: var(--muted); font-size: 18px;
  }
  .auto-ring.on {
    background: var(--green-soft); color: var(--green);
    box-shadow: 0 0 24px rgba(16, 185, 129, 0.25);
  }
  .mini-stats {
    display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 14px;
  }
  .mini-stat {
    background: rgba(6, 9, 19, 0.45); border: 1px solid var(--border);
    border-radius: 12px; padding: 10px; text-align: center;
  }
  .mini-stat .k { font-size: 11px; color: var(--muted); }
  .mini-stat .v { font-size: 15px; font-weight: 700; margin-top: 3px; font-variant-numeric: tabular-nums; }

  /* Position & Approval Items */
  .trade-item {
    background: rgba(6, 9, 19, 0.52); border: 1px solid var(--border);
    border-radius: 14px; padding: 14px; margin-bottom: 10px;
    transition: border-color .18s;
  }
  .trade-item:hover { border-color: var(--border-strong); }
  .trade-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .side-tag {
    padding: 3px 8px; border-radius: 6px; font-size: 11px; font-weight: 800; letter-spacing: 0.04em;
  }
  .side-long { background: var(--green-soft); color: #34d399; }
  .side-short { background: var(--red-soft); color: #fb7185; }
  .trade-meta {
    display: flex; flex-wrap: wrap; gap: 10px; margin-top: 10px;
    font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums;
  }
  .trade-meta span { background: var(--surface); padding: 4px 8px; border-radius: 7px; }
  .empty-state {
    text-align: center; padding: 28px 12px; color: var(--dim); font-size: 13px;
  }
  .empty-state .em-ico { font-size: 26px; margin-bottom: 8px; opacity: 0.7; }

  /* Hidden Advanced Drawer */
  #advancedArea { margin-top: 22px; }
  .adv-sep {
    text-align: center; font-size: 12px; color: var(--muted);
    padding: 10px; border-radius: 12px; border: 1px dashed var(--border-strong);
    margin-bottom: 16px; background: rgba(15, 23, 42, 0.45);
  }
  pre {
    background: #050811; border: 1px solid var(--border);
    padding: 12px; border-radius: 12px; overflow: auto;
    max-height: 220px; font-size: 12px; color: #cbd5e1; margin: 10px 0 0;
  }
  .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  a { color: var(--blue); text-decoration: none; }
</style>
</head>
<body>
<div class="topbar">
  <div class="topbar-inner">
    <div class="brand">
      <div class="logo-mark">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#022c22" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/></svg>
      </div>
      <span id="t_title">AI Trader</span>
      <span id="modeBadge" class="pill pill-paper">PAPER</span>
      <span id="statusPill" class="pill pill-off" style="display:none;"><span id="statusDot" class="pulse-dot" style="display:none;"></span><span id="statusTxt">READY</span></span>
    </div>
    <div class="row">
      <div class="seg">
        <button id="langEn" class="active" onclick="setLang('en')">EN</button>
        <button id="langSi" onclick="setLang('si')">සිංහල</button>
      </div>
      <button id="advBtn" class="icon-btn" title="Advanced" onclick="toggleAdvanced()" style="display:none;">⚙</button>
    </div>
  </div>
</div>

<main>
  <!-- SLEEK LOGIN -->
  <div id="loginCard" class="login-wrap">
    <div class="card">
      <div class="login-head">
        <div class="logo-big">
          <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#022c22" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/></svg>
        </div>
        <h1 id="t_login_h">Welcome to AI Trader</h1>
        <p id="t_login_sub">24/7 Autonomous Crypto Futures Assistant</p>
      </div>

      <button class="btn btn-primary btn-full" onclick="quickPaperLogin()" id="t_quick_enter" style="margin-bottom:16px;">
        ⚡ Open Paper App (1-Click)
      </button>

      <details style="border-top:1px solid var(--border); padding-top:14px;">
        <summary style="cursor:pointer; font-size:12px; color:var(--muted); margin-bottom:12px; user-select:none;" id="t_manual_login">Operator Login (Username &amp; 2FA)</summary>
        <div class="field"><label id="t_user">Username</label><input id="u" value="operator" /></div>
        <div class="field"><label id="t_pass">Password</label><input id="p" type="password" value="ChangeMeStrongPass!2026" /></div>
        <div class="field"><label id="t_totp">2FA Code</label><input id="totp" placeholder="6-digit TOTP" /></div>
        <div class="row">
          <button class="btn btn-primary" style="flex:1;" onclick="doLogin()" id="t_signin">Sign In</button>
          <button class="btn btn-ghost" onclick="fillDemoTotp()" id="t_demo_totp">Auto 2FA</button>
        </div>
      </details>
      <div id="loginMsg" style="font-size:12px; color:var(--red); margin-top:10px; text-align:center;"></div>
    </div>
  </div>

  <!-- SIMPLE MODERN HOME -->
  <div id="appArea" style="display:none;">
    <div class="hero-grid">
      <!-- Portfolio Hero + Live Sparkline -->
      <div class="card">
        <div class="card-title">
          <span id="t_equity">Total Balance</span>
          <span id="updatedTxt" style="font-size:11px; color:var(--dim); text-transform:none;">Live</span>
        </div>
        <div class="equity-num"><span id="equityVal">1,000.00</span><span class="equity-unit">USDT</span></div>
        <div class="pnl-row">
          <span id="pnlChip" class="pnl-chip pnl-pos">+0.00 USDT (0.00%)</span>
          <span id="t_today_lbl" style="font-size:12px; color:var(--dim);">Today's Profit / Loss</span>
        </div>
        <div class="chart-wrap">
          <svg id="equitySvg" viewBox="0 0 400 96" preserveAspectRatio="none" width="100%" height="96">
            <defs>
              <linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="#10b981" stop-opacity="0.35"/>
                <stop offset="100%" stop-color="#10b981" stop-opacity="0.0"/>
              </linearGradient>
            </defs>
            <path id="eqArea" d="" fill="url(#eqGrad)"></path>
            <path id="eqLine" d="" fill="none" stroke="#10b981" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"></path>
          </svg>
        </div>
        <div class="ticker-strip">
          <div class="ticker"><div class="coin-left"><div class="coin-dot c-btc">B</div><div><div class="coin-sym">BTC</div><div id="sig_BTCUSDT" style="font-size:10px; color:var(--muted);">WAIT</div></div></div><div id="px_BTCUSDT" class="coin-px">—</div></div>
          <div class="ticker"><div class="coin-left"><div class="coin-dot c-eth">E</div><div><div class="coin-sym">ETH</div><div id="sig_ETHUSDT" style="font-size:10px; color:var(--muted);">WAIT</div></div></div><div id="px_ETHUSDT" class="coin-px">—</div></div>
          <div class="ticker"><div class="coin-left"><div class="coin-dot c-sol">S</div><div><div class="coin-sym">SOL</div><div id="sig_SOLUSDT" style="font-size:10px; color:var(--muted);">WAIT</div></div></div><div id="px_SOLUSDT" class="coin-px">—</div></div>
        </div>
      </div>

      <!-- 1-Tap Auto Trading Control -->
      <div class="card auto-hero">
        <div>
          <div class="card-title"><span id="t_auto_hdr">Autonomous AI</span></div>
          <div class="auto-status-box">
            <div id="autoRing" class="auto-ring">⚡</div>
            <div>
              <div id="autoHeadline" style="font-weight:700; font-size:15px;">Ready to Trade</div>
              <div id="actionMsg" style="font-size:12px; color:var(--muted); margin-top:2px;">Tap Start for 24/7 automatic trading.</div>
            </div>
          </div>
          <button id="autoToggleBtn" class="btn btn-primary btn-full" onclick="toggleAutoTrading()">▶ Start Auto Trading</button>
          <div id="ksAlertBox" style="display:none; margin-top:10px; padding:10px 12px; border-radius:12px; background:rgba(244,63,94,.12); border:1px solid rgba(244,63,94,.35); font-size:12px; color:#fda4af;">
            <div id="ksAlertMsg" style="margin-bottom:8px;">Safety Kill Switch Active</div>
            <button class="btn btn-ghost btn-full" style="padding:8px 12px; font-size:12px;" onclick="rearmFromHome()">🔓 Re-Arm &amp; Resume AI</button>
          </div>
        </div>
        <div class="mini-stats">
          <div class="mini-stat"><div class="k" id="t_st_scans">AI Scans</div><div class="v" id="stScans">0</div></div>
          <div class="mini-stat"><div class="k" id="t_st_trades">Auto Trades</div><div class="v" id="stTrades">0</div></div>
          <div class="mini-stat"><div class="k" id="t_st_ml">ML Brain</div><div class="v" id="stMl" style="color:var(--blue);">STANDBY</div></div>
        </div>
      </div>
    </div>

    <!-- Active Trades & Pending Approvals -->
    <div class="two-col">
      <div class="card">
        <div class="card-title">
          <span id="t_positions">Active Open Trades</span>
          <span id="posCount" class="pill pill-off">0</span>
        </div>
        <div id="positionsList">
          <div class="empty-state"><div class="em-ico">📊</div><div id="t_no_pos">No open trades right now.</div></div>
        </div>
      </div>

      <div class="card">
        <div class="card-title">
          <span id="t_history">Recent Closed Trades</span>
          <div style="display:flex; align-items:center; gap:8px;">
            <span id="winRatePill" class="pill pill-on">0% Win</span>
            <button id="resetPaperBtn" onclick="resetPaper()" style="background:rgba(255,255,255,.06); border:1px solid var(--border); color:var(--muted); border-radius:99px; padding:4px 9px; font-size:10px; font-weight:700; cursor:pointer;">↻ Reset</button>
          </div>
        </div>
        <div id="historyList">
          <div class="empty-state"><div class="em-ico">📈</div><div id="t_no_hist">Completed AI trades will appear here automatically.</div></div>
        </div>
      </div>
    </div>

    <div id="approvalsCard" class="card" style="margin-top:18px; display:none;">
      <div class="card-title">
        <span id="t_approvals">Pending Approvals</span>
        <span id="aprCount" class="pill pill-off">0</span>
      </div>
      <div id="approvalsList"></div>
    </div>

    <!-- HIDDEN BY DEFAULT: ADVANCED PRO PANEL -->
    <div id="advancedArea" style="display:none;">
      <div class="adv-sep" id="t_adv_note">Advanced Mode — All 18 institutional AI &amp; risk engines run automatically even when hidden.</div>
      <div class="two-col" style="margin-top:0;">
        <div class="card">
          <div class="card-title"><span id="t_agents">8 AI Agents</span></div>
          <div id="agentsList" style="font-size:13px; color:var(--muted);">Loading...</div>
        </div>
        <div class="card">
          <div class="card-title"><span id="t_lab">AI Validation &amp; Tools</span></div>
          <div id="gateSub" style="font-size:12px; color:var(--amber); margin-bottom:12px;">Go-Live Gate: LOCKED</div>
          <div class="row">
            <button class="btn btn-ghost" onclick="runBacktest()" id="t_run_bt">Backtest</button>
            <button class="btn btn-ghost" onclick="runStrategyCompare()" id="t_cmp">Compare Strategies</button>
            <button class="btn btn-ghost" onclick="trainPaperMl()" id="t_ml_train">Retrain ML</button>
            <a href="/docs" target="_blank"><button class="btn btn-ghost">API Docs</button></a>
          </div>
          <div id="auditBadge" style="font-size:11px; color:var(--green); margin-top:12px;"></div>
          <pre id="outputBox">Ready.</pre>
        </div>
      </div>
    </div>
  </div>
</main>

<script>
const I18N = {
  en: {
    t_title: "AI Trader",
    t_login_h: "Welcome to AI Trader",
    t_login_sub: "24/7 Autonomous Crypto Futures Assistant",
    t_quick_enter: "⚡ Open Paper App (1-Click)",
    t_manual_login: "Operator Login (Username & 2FA)",
    t_user: "Username", t_pass: "Password", t_totp: "2FA Code",
    t_signin: "Sign In", t_demo_totp: "Auto 2FA",
    t_equity: "Total Balance", t_today_lbl: "Today's Profit / Loss",
    t_auto_hdr: "Autonomous AI",
    auto_start: "▶ Start Auto Trading", auto_stop: "⏸ Stop Auto Trading",
    auto_ready_h: "Ready to Trade", auto_on_h: "AI Trading Active",
    auto_ready_s: "Tap Start for 24/7 automatic trading.",
    auto_on_s: "8 AI agents scanning BTC, ETH & SOL with automatic SL/TP.",
    t_st_scans: "AI Scans", t_st_trades: "Auto Trades", t_st_ml: "ML Brain",
    t_positions: "Active Open Trades", t_history: "Recent Closed Trades", t_approvals: "Pending Approvals",
    t_no_pos: "No open trades right now.", t_no_hist: "Completed AI trades will appear here automatically.",
    t_adv_note: "Advanced Mode — All 18 institutional AI & risk engines run automatically even when hidden.",
    t_agents: "8 AI Agents", t_lab: "AI Validation & Tools",
    approve: "Approve", reject: "Reject"
  },
  si: {
    t_title: "AI වෙළඳ යෙදුම",
    t_login_h: "AI වෙළඳ යෙදුමට සාදරයෙන් පිළිගනිමු",
    t_login_sub: "24/7 ස්වයංක්‍රීය Crypto Futures AI පද්ධතිය",
    t_quick_enter: "⚡ Paper App විවෘත කරන්න (1-Click)",
    t_manual_login: "ක්‍රියාකරු පිවිසුම (Username සහ 2FA)",
    t_user: "පරිශීලක නාමය", t_pass: "මුරපදය", t_totp: "2FA කේතය",
    t_signin: "පිවිසෙන්න", t_demo_totp: "ස්වයං 2FA",
    t_equity: "මුළු ශේෂය", t_today_lbl: "අද ලාභය / අලාභය",
    t_auto_hdr: "ස්වයංක්‍රීය AI පාලනය",
    auto_start: "▶ ස්වයංක්‍රීය වෙළඳාම අරඹන්න", auto_stop: "⏸ ස්වයංක්‍රීය වෙළඳාම නවත්වන්න",
    auto_ready_h: "ආරම්භ කිරීමට සූදානම්", auto_on_h: "AI ස්වයංක්‍රීයව ක්‍රියාත්මකයි",
    auto_ready_s: "24/7 ස්වයංක්‍රීය වෙළඳාම සඳහා අරඹන්න ඔබන්න.",
    auto_on_s: "AI නියෝජිතයන් 8 BTC, ETH, SOL ස්වයංක්‍රීයව trade කරයි.",
    t_st_scans: "AI පරීක්ෂා", t_st_trades: "ස්වයං ගනුදෙනු", t_st_ml: "ML ආකෘතිය",
    t_positions: "දැනට විවෘත ගනුදෙනු", t_history: "අවසන් කළ ගනුදෙනු ඉතිහාසය", t_approvals: "අනුමැතිය බලාපොරොත්තු ගනුදෙනු",
    t_no_pos: "දැනට විවෘත ගනුදෙනු නැත.", t_no_hist: "අවසන් වන ස්වයංක්‍රීය AI ගනුදෙනු මෙහි පෙනෙනු ඇත.",
    t_adv_note: "උසස් සැකසුම් — සඟවා තිබුණත් AI සහ ආරක්ෂක පද්ධති 18ම පසුබිමෙන් ක්‍රියාත්මක වේ.",
    t_agents: "AI නියෝජිතයන් 8", t_lab: "AI පරීක්ෂණ සහ මෙවලම්",
    approve: "අනුමත කරන්න", reject: "ප්‍රතික්ෂේප"
  }
};

let lang = "en";
let token = "";
let showAdvanced = false;
let autoRunning = false;
let equityHistory = [1000.0, 1000.0];

function setLang(l) {
  lang = l;
  document.getElementById("langEn").className = l === "en" ? "active" : "";
  document.getElementById("langSi").className = l === "si" ? "active" : "";
  const dict = I18N[l];
  for (const [k, v] of Object.entries(dict)) {
    const el = document.getElementById(k);
    if (el) el.textContent = v;
  }
  if (token) refreshAll();
}

function toggleAdvanced() {
  showAdvanced = !showAdvanced;
  document.getElementById("advancedArea").style.display = showAdvanced ? "block" : "none";
  document.getElementById("advBtn").className = showAdvanced ? "icon-btn active" : "icon-btn";
  if (showAdvanced && token) refreshAdvanced();
}

async function fillDemoTotp() {
  const r = await fetch("/api/v1/demo/preview-totp");
  if (!r.ok) return null;
  const d = await r.json();
  document.getElementById("totp").value = d.totp_code;
  return d.totp_code;
}

async function quickPaperLogin() {
  document.getElementById("loginMsg").textContent = "";
  const code = await fillDemoTotp();
  if (!code) {
    document.getElementById("loginMsg").textContent = "Preview quick login disabled; use Operator Login below.";
    return;
  }
  await doLogin();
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
  document.getElementById("advBtn").style.display = "grid";
  document.getElementById("statusPill").style.display = "inline-flex";
  await refreshAll();
  setInterval(refreshAll, 3500);
}

async function api(path, opts={}) {
  opts.headers = Object.assign({
    "Authorization": "Bearer " + token,
    "X-Session-Token": token,
    "Content-Type": "application/json"
  }, opts.headers || {});
  const r = await fetch(path, opts);
  return {ok: r.ok, status: r.status, data: await r.json()};
}

function renderEquityChart() {
  const pts = equityHistory.slice(-40);
  const w = 400, h = 96, pad = 12;
  const minV = Math.min(...pts) - 0.5;
  const maxV = Math.max(...pts) + 0.5;
  const span = Math.max(1e-6, maxV - minV);
  const coords = pts.map((v, i) => {
    const x = pts.length === 1 ? w : (i / (pts.length - 1)) * w;
    const y = h - pad - ((v - minV) / span) * (h - pad * 2);
    return [x.toFixed(1), y.toFixed(1)];
  });
  const lineD = "M " + coords.map(c => c.join(",")).join(" L ");
  const areaD = lineD + ` L ${w},${h} L 0,${h} Z`;
  const isUp = pts[pts.length - 1] >= pts[0];
  document.getElementById("eqLine").setAttribute("d", lineD);
  document.getElementById("eqLine").setAttribute("stroke", isUp ? "#10b981" : "#f43f5e");
  document.getElementById("eqArea").setAttribute("d", areaD);
}

function coinBadge(sym) {
  if (sym.startsWith("BTC")) return '<div class="coin-dot c-btc">B</div>';
  if (sym.startsWith("ETH")) return '<div class="coin-dot c-eth">E</div>';
  return '<div class="coin-dot c-sol">S</div>';
}

async function refreshAll() {
  if (!token) return;
  const dash = await api("/api/v1/dashboard");
  if (!dash.ok) return;
  const d = dash.data;
  const dict = I18N[lang];

  const m = d.account.mode;
  const mb = document.getElementById("modeBadge");
  mb.textContent = m;
  mb.className = "pill " + (m === "LIVE" ? "pill-live" : (m === "TESTNET" ? "pill-testnet" : "pill-paper"));

  const at = d.auto_trading || {};
  autoRunning = !!at.running;
  const sp = document.getElementById("statusPill");
  const sd = document.getElementById("statusDot");
  const st = document.getElementById("statusTxt");
  if (d.kill_switch.active) {
    sp.className = "pill pill-live"; sd.style.display = "none"; st.textContent = "STOPPED";
  } else if (autoRunning) {
    sp.className = "pill pill-on"; sd.style.display = "inline-block"; st.textContent = "AUTO ON";
  } else {
    sp.className = "pill pill-off"; sd.style.display = "none"; st.textContent = "READY";
  }

  const eq = d.account.equity_usdt;
  const pnl = d.account.daily_pnl_usdt;
  const pct = eq > 0 ? (pnl / Math.max(1, eq - pnl)) * 100 : 0;
  document.getElementById("equityVal").textContent = eq.toLocaleString(undefined, {minimumFractionDigits:2, maximumFractionDigits:2});
  const pc = document.getElementById("pnlChip");
  pc.textContent = `${pnl >= 0 ? "+" : ""}${pnl.toFixed(2)} USDT (${pnl >= 0 ? "+" : ""}${pct.toFixed(2)}%)`;
  pc.className = "pnl-chip " + (pnl >= 0 ? "pnl-pos" : "pnl-neg");

  if (equityHistory[equityHistory.length - 1] !== eq || equityHistory.length < 4) {
    equityHistory.push(eq);
  }
  renderEquityChart();

  document.getElementById("autoRing").className = (autoRunning && !d.kill_switch.active) ? "auto-ring on" : "auto-ring";
  document.getElementById("autoHeadline").textContent = d.kill_switch.active
    ? "Safety Pause (Kill Switch)"
    : (autoRunning ? dict.auto_on_h : dict.auto_ready_h);
  document.getElementById("actionMsg").textContent = d.kill_switch.active
    ? (d.kill_switch.reason || "Safety protection engaged.")
    : (autoRunning ? dict.auto_on_s : dict.auto_ready_s);
  const ksBox = document.getElementById("ksAlertBox");
  if (ksBox) {
    ksBox.style.display = d.kill_switch.active ? "block" : "none";
    const ksMsg = document.getElementById("ksAlertMsg");
    if (ksMsg) ksMsg.textContent = "⚠ " + (d.kill_switch.reason || "Signals paused by Safety Kill Switch");
  }
  const btn = document.getElementById("autoToggleBtn");
  btn.textContent = autoRunning ? dict.auto_stop : dict.auto_start;
  btn.className = autoRunning ? "btn btn-stop btn-full" : "btn btn-primary btn-full";

  document.getElementById("stScans").textContent = at.ticks_processed || 0;
  document.getElementById("stTrades").textContent = at.trades_opened_auto || 0;
  const mlEl = document.getElementById("stMl");
  mlEl.textContent = at.ml_ready ? "READY" : "STANDBY";
  mlEl.style.color = at.ml_ready ? "var(--green)" : "var(--blue)";

  // Live Ticker Strip + AI Pulse
  const mk = await api("/api/v1/market");
  if (mk.ok && mk.data) {
    const syms = mk.data.symbols || mk.data;
    for (const [sym, info] of Object.entries(syms)) {
      if (!info || typeof info !== "object") continue;
      const el = document.getElementById("px_" + sym);
      if (el && info.close) el.textContent = "$" + Number(info.close).toLocaleString(undefined, {maximumFractionDigits:2});
      const sg = document.getElementById("sig_" + sym);
      if (sg && info.rsi != null) {
        const slope = Number(info.ema_trend_slope || 0);
        const bull = slope > 0 && info.rsi >= 45 && info.rsi < 68;
        const bear = slope < 0 && info.rsi <= 55 && info.rsi > 32;
        sg.textContent = bull ? `BUY • RSI ${info.rsi.toFixed(0)}` : (bear ? `SELL • RSI ${info.rsi.toFixed(0)}` : `HOLD • RSI ${info.rsi.toFixed(0)}`);
        sg.style.color = bull ? "var(--green)" : (bear ? "var(--red)" : "var(--muted)");
      }
    }
  }

  // Recent Closed Trades + Win Rate
  const tr = await api("/api/v1/trades");
  if (tr.ok) {
    const list = (tr.data.trades || []).slice().reverse();
    const wins = list.filter(t => t.net_pnl_usdt > 0).length;
    const wr = list.length ? ((wins / list.length) * 100).toFixed(0) : "0";
    document.getElementById("winRatePill").textContent = `${wr}% Win (${list.length})`;
    const hl = document.getElementById("historyList");
    if (!list.length) {
      hl.innerHTML = `<div class="empty-state"><div class="em-ico">📈</div><div>${dict.t_no_hist}</div></div>`;
    } else {
      hl.innerHTML = list.slice(0, 6).map(t => {
        const win = t.net_pnl_usdt >= 0;
        return `<div class="trade-item" style="padding:11px 14px;">
          <div class="trade-top">
            <div class="coin-left">${coinBadge(t.symbol)}<div><strong>${t.symbol}</strong> <span class="side-tag ${t.side==='LONG'?'side-long':'side-short'}">${t.side}</span><div style="font-size:11px; color:var(--dim);">${t.exit_reason || "Closed"}</div></div></div>
            <div style="font-weight:800; color:${win?'var(--green)':'var(--red)'};">${win?'+':''}${Number(t.net_pnl_usdt).toFixed(2)} USDT</div>
          </div>
        </div>`;
      }).join("");
    }
  }

  // Open Positions
  document.getElementById("posCount").textContent = d.positions.length;
  const pl = document.getElementById("positionsList");
  if (!d.positions.length) {
    pl.innerHTML = `<div class="empty-state"><div class="em-ico">📊</div><div>${dict.t_no_pos}</div></div>`;
  } else {
    pl.innerHTML = d.positions.map(p => {
      const up = p.unrealized_pnl >= 0;
      const isLong = p.side === "LONG";
      return `<div class="trade-item">
        <div class="trade-top">
          <div class="coin-left">
            ${coinBadge(p.symbol)}
            <div>
              <div style="font-weight:700; font-size:14px;">${p.symbol} <span class="side-tag ${isLong ? 'side-long' : 'side-short'}">${p.side} ${p.leverage}x</span></div>
              <div style="font-size:11px; color:var(--dim);">Qty: ${p.quantity}</div>
            </div>
          </div>
          <div style="text-align:right; font-weight:800; font-size:15px; color:${up ? 'var(--green)' : 'var(--red)'}; font-variant-numeric:tabular-nums;">
            ${up ? '+' : ''}${p.unrealized_pnl.toFixed(2)} USDT
          </div>
        </div>
        <div class="trade-meta">
          <span>Entry $${Number(p.entry_price).toFixed(2)}</span>
          <span>SL $${Number(p.stop_loss).toFixed(2)}</span>
          <span>TP $${Number(p.take_profit).toFixed(2)}</span>
        </div>
      </div>`;
    }).join("");
  }

  // Pending Approvals (only shown when non-empty so Simple Mode stays clutter-free!)
  const ac = document.getElementById("approvalsCard");
  document.getElementById("aprCount").textContent = d.pending_approvals.length;
  const al = document.getElementById("approvalsList");
  if (!d.pending_approvals.length) {
    ac.style.display = "none";
  } else {
    ac.style.display = "block";
    al.innerHTML = d.pending_approvals.map(a => `
      <div class="trade-item">
        <div class="trade-top">
          <div class="coin-left">${coinBadge(a.signal.symbol)}<strong>${a.signal.symbol}</strong> <span class="side-tag ${a.signal.direction==='LONG'?'side-long':'side-short'}">${a.signal.direction}</span></div>
          <span style="font-size:12px; color:var(--blue); font-weight:700;">${(a.signal.confidence*100).toFixed(0)}% AI</span>
        </div>
        <div class="trade-meta">
          <span>Entry $${a.signal.entry_price}</span><span>SL $${a.signal.stop_loss}</span><span>TP $${a.signal.take_profit}</span>
        </div>
        <div class="row" style="margin-top:10px;">
          <button class="btn btn-primary" style="flex:1; padding:8px;" onclick="decide('${a.approval_id}','approve')">${dict.approve}</button>
          <button class="btn btn-danger" style="flex:1; padding:8px;" onclick="decide('${a.approval_id}','reject')">${dict.reject}</button>
        </div>
      </div>`).join("");
  }

  if (showAdvanced) {
    document.getElementById("gateSub").textContent = d.golive_gate.unlocked
      ? "Go-Live Gate: UNLOCKED"
      : `Go-Live Gate: LOCKED (${d.golive_gate.failed_checks.length} checks remaining)`;
    await refreshAdvanced();
  }
}

async function refreshAdvanced() {
  const ag = await api("/api/v1/agents");
  if (ag.ok) {
    document.getElementById("agentsList").innerHTML = Object.values(ag.data.agents).map(x =>
      `<div class="trade-item" style="padding:10px 12px; display:flex; justify-content:space-between;">
        <strong>${x.name}</strong>
        <span style="color:${x.active?'var(--green)':'var(--red)'};">${x.active?'ON':'PAUSED'} • Win ${(x.rolling_win_rate*100).toFixed(0)}%</span>
      </div>`
    ).join("");
  }
  const lg = await api("/api/v1/logs");
  if (lg.ok) {
    document.getElementById("auditBadge").textContent = lg.data.audit_chain_valid ? "✓ Audit Hash-Chain Verified" : "✗ Audit Tamper";
  }
}

async function toggleAutoTrading() {
  const btn = document.getElementById("autoToggleBtn");
  btn.disabled = true;
  const path = autoRunning ? "/api/v1/auto-trading/stop" : "/api/v1/auto-trading/start";
  document.getElementById("actionMsg").textContent = autoRunning ? "Stopping..." : "Bootstrapping AI & training ML...";
  const r = await api(path, {method:"POST", body: JSON.stringify({})});
  btn.disabled = false;
  if (!r.ok) document.getElementById("actionMsg").textContent = r.data.detail || "Action failed";
  await refreshAll();
}

async function rearmFromHome() {
  let code = "";
  try {
    const t = await fetch("/api/v1/demo/preview-totp");
    if (t.ok) {
      const td = await t.json();
      code = td.totp_code || "";
    }
  } catch (e) {}
  if (!code) code = prompt("Enter 6-digit 2FA code to Re-Arm:") || "";
  const r = await api("/api/v1/emergency/rearm", {method:"POST", body: JSON.stringify({totp_code: code, reason: "Operator re-armed from Home"})});
  if (!r.ok) document.getElementById("actionMsg").textContent = r.data.detail || "Re-arm failed";
  await refreshAll();
}

async function resetPaper() {
  const r = await api("/api/v1/paper/reset", {method:"POST"});
  if (r.ok) {
    equityHistory = [1000, 1000, 1000];
    document.getElementById("actionMsg").textContent = "Paper account reset to $1,000.00";
  }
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
</script>
</body>
</html>
"""
