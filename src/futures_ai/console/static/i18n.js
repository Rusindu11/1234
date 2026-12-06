/* Bilingual UI strings: English + Sinhala (සිංහල). */
const I18N = {
  en: {
    "login.sub": "Operator sign-in · two-factor required",
    "login.user": "Username",
    "login.pass": "Password",
    "login.code": "6-digit authenticator code",
    "login.submit": "Sign in",
    "tab.desk": "Desk", "tab.positions": "Positions", "tab.audit": "Audit",
    "tab.gate": "Go-Live Gate", "tab.backtest": "Backtest",
    "desk.agents": "Seven agents", "desk.consensus": "Consensus",
    "desk.market": "Market", "desk.risk": "Risk",
    "desk.pipeline": "Decision pipeline",
    "desk.pipelineSub": "features → agents → meta → risk → execution",
    "appr.title": "Approval queue",
    "appr.note": "Live entries wait for your approval within 60 seconds; expired intents are discarded and audited.",
    "appr.approve": "Approve", "appr.reject": "Reject", "appr.empty": "nothing waiting",
    "desk.controls": "Controls",
    "ctl.arm": "Arm live", "ctl.panic": "Panic: flatten all",
    "ctl.note": "Destructive actions require typing the confirmation word and a fresh 2FA code.",
    "pos.open": "Open positions", "pos.prices": "Prices & exposure",
    "pos.symbol": "Symbol", "pos.side": "Side", "pos.entry": "Entry", "pos.stop": "Stop",
    "pos.tp": "TP", "pos.lev": "Lev", "pos.pnl": "Unrealized", "pos.price": "Price",
    "pos.spread": "Spread (bps)", "pos.funding": "Funding",
    "audit.title": "Audit chain",
    "audit.note": "Each record is hash-chained to the previous one; verifying the chain detects edits, deletions or reordering.",
    "gate.title": "Go-live gate · 16 checks",
    "bt.title": "Backtest", "bt.bars": "Bars", "bt.fee": "Fee bps", "bt.run": "Run",
    "bt.note": "Synthetic data by default. Results validate the plumbing, not profitability — use real candles via scripts/backtest.py for that.",
    "foot.note": "Low-latency · Audit-first · Deterministic logic",
    "word.arm": "Arming live trading applies the hard risk envelope (0.5% risk/trade, 2% daily stop, 10% max drawdown).",
    "word.flatten": "Type FLATTEN to close every position now.",
    "h.equity": "Equity", "h.drawdown": "Drawdown", "h.daily": "Daily P&L",
    "h.heat": "Open risk", "h.positions": "Positions", "h.streak": "Loss streak",
    "h.limits": "Hard limits",
    "a.trend": "Trend", "a.ml": "ML Quant", "a.scalp": "Scalping", "a.mr": "Mean-Reversion",
    "a.news": "News", "a.regime": "Regime", "a.anomaly": "Anomaly",
    "verdict.enter": "ENTER", "verdict.hold": "HOLD", "verdict.block": "BLOCK", "verdict.exit": "EXIT"
  },
  si: {
    "login.sub": "ක්‍රියාකරු පිවිසුම · අනිවාර්යයෙන් පියවර දෙකක ආරක්ෂාව",
    "login.user": "පරිශීලක නාමය",
    "login.pass": "මුරපදය",
    "login.code": "ජංගම යතුරු උපාංගයේ ඉලක්කම් 6 කේතය",
    "login.submit": "පිවිසෙන්න",
    "tab.desk": "විස්තර පුවරුව", "tab.positions": "තත්ත්වයන්", "tab.audit": "විගණනය",
    "tab.gate": "සජීවී ද්වාරය", "tab.backtest": "පසුපරීක්ෂාව",
    "desk.agents": "AI නියෝජිත හත්දෙනා", "desk.consensus": "පොදු එකඟතාව",
    "desk.market": "වෙළඳපොල", "desk.risk": "අවදානම",
    "desk.pipeline": "තීරණ ගමන් මග",
    "desk.pipelineSub": "ලක්ෂණ → නියෝජිත → පාලකයා → අවදානම → ක්‍රියාත්මක කිරීම",
    "appr.title": "අනුමැති පෝලිම",
    "appr.note": "සජීවී ඇතුල්වීම් තත්පර 60ක් තුළ ඔබගේ අනුමැතිය බලා සිටී; කල් ඉකුත් වූ ඉල්ලීම් ඉවත් කර විගණනය කෙරේ.",
    "appr.approve": "අනුමත කරන්න", "appr.reject": "ප්‍රතික්ෂේප", "appr.empty": "කිසිවක් නැත",
    "desk.controls": "පාලන",
    "ctl.arm": "සජීවී කරන්න", "ctl.panic": "හදිසි: සියල්ල වසන්න",
    "ctl.note": "අනතුරුදායක ක්‍රියා සඳහා තහවුරු කිරීමේ වචනය සහ නව 2FA කේතයක් අවශ්‍යයි.",
    "pos.open": "විවෘත තත්ත්වයන්", "pos.prices": "මිල සහ අවදානම",
    "pos.symbol": "සංකේතය", "pos.side": "දිශාව", "pos.entry": "ඇතුල් මිල", "pos.stop": "නැවතුම් මිල",
    "pos.tp": "ඉළක්කය", "pos.lev": "උත්ප්‍රේරකය", "pos.pnl": "ලාභ/අලාභය", "pos.price": "මිල",
    "pos.spread": "විසිරුම (bps)", "pos.funding": "මූල්‍ය ප්‍රතිශතය",
    "audit.title": "විගණන දාමය",
    "audit.note": "සෑම වාර්තාවක්ම පෙර වාර්තාවට hash මගින් සම්බන්ධයි; වෙනස්කම් හඳුනාගැනේ.",
    "gate.title": "සජීවී ද්වාරය · පරීක්ෂණ 16",
    "bt.title": "පසුපරීක්ෂාව", "bt.bars": "බාර් ගණන", "bt.fee": "ගාස්තු bps", "bt.run": "ධාවනය කරන්න",
    "bt.note": "පෙරනිමියෙන් කෘත්‍රිම දත්ත. පද්ධතිය නිවැරදිද යන්න මිස ලාභදායීතාවය මෙයින් නොපෙන්වයි.",
    "foot.note": "අඩු ප්‍රමාදය · විගණනය මුල් කරගත් · නිශ්චිත තර්කනය",
    "word.arm": "සජීවී කිරීමේදී දැඩි අවදානම් සීමා ක්‍රියාත්මක වේ (වෙළඳාමකට 0.5%, දිනකට 2%, උපරිම පහත වැටීම 10%).",
    "word.flatten": "දැන් සියලු තත්ත්වයන් වසන්නට FLATTEN ලෙස ටයිප් කරන්න.",
    "h.equity": "මුළු ධනය", "h.drawdown": "පහත වැටීම", "h.daily": "දිනක ලාභය",
    "h.heat": "විවෘත අවදානම", "h.positions": "තත්ත්වයන්", "h.streak": "පසුගිය පරාජයන්",
    "h.limits": "දැඩි සීමා",
    "a.trend": "ප්‍රවණතා", "a.ml": "යන්ත්‍ර ඉගෙනුම", "a.scalp": "කෙටි වෙළඳාම", "a.mr": "මධ්‍යයට නැවත",
    "a.news": "පුවත්", "a.regime": "තත්ත්ව කාණ්ඩය", "a.anomaly": "අසාමාන්‍යතා",
    "verdict.enter": "ඇතුල් වන්න", "verdict.hold": "රැඳී සිටින්න", "verdict.block": "අවහිරයි", "verdict.exit": "පිටවන්න"
  }
};

function t(key, lang) {
  const l = lang || document.documentElement.dataset.lang || "en";
  return (I18N[l] && I18N[l][key]) || I18N.en[key] || key;
}

function applyLang(lang) {
  document.documentElement.dataset.lang = lang;
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    const val = t(key, lang);
    if (val) el.textContent = val;
  });
  window.dispatchEvent(new CustomEvent("langchange", { detail: lang }));
}
