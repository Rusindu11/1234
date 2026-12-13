"use strict";
const $ = (s) => document.querySelector(s),
  all = (s) => [...document.querySelectorAll(s)];
const text = (s, t) => ($(s).textContent = t);
const fmt = (n) =>
  n.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
const native = window.Spot;
let seed = 46,
  mock = 60210;
function nextSample(i) {
  seed = (seed * 16807) % 2147483647;
  mock += 145 * (seed / 2147483647 - 0.47) + 10 * Math.cos(i / 7);
  return mock;
}
const demo = Array.from({ length: 500 }, (_, i) => nextSample(i));
let simulating = false,
  savedWallet,
  tick = 500;
let data = demo,
  hours = 12,
  stamp = 0,
  running = false,
  live = false,
  pending = false,
  error = false;
const fresh = () =>
  stamp > 0 && Date.now() - stamp < 370000 && Date.now() >= stamp;
const empty = () => ({ cash: 1000, position: 0, log: [], last: 0 });
let base = "BTC",
  quote = "USDT",
  symbol = "BTCUSDT",
  generation = 1;
let markets =
  "BTC ETH BNB SOL XRP DOGE ADA TRX LINK LTC BCH AVAX SHIB PEPE SUI DOT NEAR UNI AAVE ATOM XLM ETC FIL ICP ARB OP TON POL INJ RENDER WIF BONK HBAR SEI USDC"
    .split(" ")
    .map((asset) => [asset, "USDT", false]);
let catalogStatus = "Offline examples",
  loading = false;
const pairName = () => base + " / " + quote;
function marketPrice(n) {
  const digits =
    n >= 100
      ? 2
      : n >= 1
        ? 5
        : Math.min(16, Math.max(6, 5 - Math.floor(Math.log10(n))));
  return n.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: digits,
  });
}
function loadWallet() {
  try {
    const saved = JSON.parse(
      localStorage.getItem("paper:" + symbol) ||
        (symbol === "BTCUSDT" ? localStorage.paper : null) ||
        "null",
    );
    if (saved) return { ...saved, position: saved.position ?? saved.btc ?? 0 };
  } catch {}
  return empty();
}
let wallet = loadWallet();
function save() {
  if (!simulating)
    try {
      localStorage.setItem("paper:" + symbol, JSON.stringify(wallet));
    } catch {}
}
function selectMarket(b, q) {
  $("#picker").close();
  if (b === base && q === quote) return;
  stopSimulation();
  running = false;
  pending = false;
  error = false;
  stamp = 0;
  generation++;
  base = b;
  quote = q;
  symbol = b + q;
  wallet = loadWallet();
  data = demo;
  render();
  refresh();
}
function filterMarkets() {
  const term = $("#search")
      .value.toUpperCase()
      .replace(/[\s/\-]/g, ""),
    filter = $("#quote").value;
  const list = markets.filter(
    ([b, q]) =>
      (!filter || q === filter) && (b + q).toUpperCase().includes(term),
  );
  text(
    "#count",
    `${loading ? "Loading…" : catalogStatus} · ${list.length} pairs`,
  );
  const panel = $("#pairs");
  panel.replaceChildren();
  panel.scrollTop = 0;
  let offset = 0;
  function append() {
    for (const [b, q] of list.slice(offset, offset + 60)) {
      const button = document.createElement("button");
      button.textContent = b + " / " + q;
      if (b === base && q === quote) button.className = "active";
      button.onclick = () => selectMarket(b, q);
      panel.append(button);
    }
    offset += 60;
  }
  append();
  panel.onscroll = () => {
    if (
      offset < list.length &&
      panel.scrollTop + panel.clientHeight >= panel.scrollHeight - 200
    )
      append();
  };
  if (!list.length) panel.textContent = "No matching markets";
}
function updateFilters() {
  const select = $("#quote"),
    old = select.value;
  select.replaceChildren(
    new Option("All quotes", ""),
    ...[...new Set(markets.map((m) => m[1]))]
      .sort()
      .map((q) => new Option(q, q)),
  );
  select.value = old;
  if (select.selectedIndex < 0) select.selectedIndex = 0;
  filterMarkets();
}
window.catalogLoaded = (rows) => {
  loading = false;
  $("#reload").disabled = false;
  if (rows?.length) {
    markets = rows.sort(
      ([b, q], [c, r]) =>
        Number(r === "USDT") - Number(q === "USDT") ||
        b.localeCompare(c) ||
        q.localeCompare(r),
    );
    catalogStatus = "Binance";
    try {
      localStorage.setItem(
        "pairs",
        JSON.stringify(markets.map(([b, q]) => [b, q, false])),
      );
    } catch {}
  } else if (catalogStatus === "Binance") {
    catalogStatus = "Cached";
    markets.forEach((m) => (m[2] = false));
  }
  updateFilters();
  render();
};
async function loadMarkets() {
  if (loading) return;
  loading = true;
  $("#reload").disabled = true;
  filterMarkets();
  if (native) {
    native.catalog();
    return;
  }
  try {
    const res = await fetch(
      "https://api.binance.com/api/v3/exchangeInfo?symbolStatus=TRADING&showPermissionSets=false",
      { signal: AbortSignal.timeout(20000) },
    );
    const info = await res.json();
    catalogLoaded(
      info.symbols
        .filter((m) => m.status === "TRADING" && m.isSpotTradingAllowed)
        .map((m) => [m.baseAsset, m.quoteAsset, false]),
    );
  } catch {
    catalogLoaded(null);
  }
}
try {
  const cached = JSON.parse(localStorage.pairs);
  if (cached?.length) {
    markets = cached.map(([b, q]) => [b, q, false]);
    catalogStatus = "Cached";
  }
} catch {}
$("#pair").onclick = () => {
  $("#search").value = "";
  $("#quote").value = "";
  filterMarkets();
  $("#picker").showModal();
};
$("#dismiss").onclick = () => $("#picker").close();
$("#search").oninput = $("#quote").onchange = filterMarkets;
$("#reload").onclick = loadMarkets;
updateFilters();
function tab(index) {
  all("section").forEach((s, i) => (s.hidden = i !== index));
  all("nav button").forEach((b, i) =>
    b.classList.toggle("active", i === index),
  );
  scrollTo(0, 0);
  render();
}
all("nav button").forEach((b, i) => (b.onclick = () => tab(i)));
all(".periods button").forEach(
  (b) =>
    (b.onclick = () => {
      hours = parseInt(b.textContent);
      all(".periods button").forEach((x) =>
        x.classList.toggle("active", x === b),
      );
      draw();
    }),
);
function draw() {
  const c = $("canvas"),
    w = c.clientWidth,
    h = c.clientHeight;
  if (!w) return;
  const d = devicePixelRatio;
  c.width = w * d;
  c.height = h * d;
  const ctx = c.getContext("2d");
  ctx.scale(d, d);
  const p = data.slice(-hours * 12 - 1),
    last = p[p.length - 1],
    change = (last / p[0] - 1) * 100;
  const minutes = (p.length - 1) * 5;
  const elapsed = (n) => (n % 60 ? Math.round(n) + "m" : n / 60 + "h");
  const color = change >= 0 ? "#c0fa65" : "#ff8d85";
  $("#change").style.color = color;
  text(
    "#change",
    `${change >= 0 ? "↗ +" : "↘ "}${change.toFixed(2)}%  ·  ${elapsed(minutes)}`,
  );
  const max = Math.max(...p),
    min = Math.min(...p),
    range = max - min || 1;
  const x = (i) => (i * (w - 12)) / (p.length - 1),
    y = (v) => 12 + ((max - v) / range) * (h - 48);
  ctx.fillStyle = "#899399";
  ctx.font = "11px Arial";
  ctx.strokeStyle = "#2b3134";
  ctx.setLineDash([4, 5]);
  for (let i = 0; i <= 4; i++) {
    const yy = 12 + (i * (h - 48)) / 4;
    ctx.beginPath();
    ctx.moveTo(0, yy);
    ctx.lineTo(w, yy);
    ctx.stroke();
    ctx.textAlign = i === 0 ? "left" : i === 4 ? "right" : "center";
    ctx.fillText(
      i === 4
        ? stamp
          ? "Close"
          : "Sample"
        : `−${elapsed((minutes * (4 - i)) / 4)}`,
      (w * i) / 4,
      h - 3,
    );
  }
  ctx.setLineDash([]);
  ctx.beginPath();
  p.forEach((v, i) => ctx.lineTo(x(i), y(v)));
  ctx.lineWidth = 2.2;
  ctx.strokeStyle = color;
  ctx.lineJoin = "round";
  ctx.stroke();
  const gradient = ctx.createLinearGradient(0, 0, 0, h - 20);
  gradient.addColorStop(0, color + "45");
  gradient.addColorStop(1, color + "00");
  ctx.lineTo(w - 12, h - 20);
  ctx.lineTo(0, h - 20);
  ctx.closePath();
  ctx.fillStyle = gradient;
  ctx.fill();
  for (const r of [10, 4]) {
    ctx.beginPath();
    ctx.arc(w - 12, y(last), r, 0, Math.PI * 2);
    ctx.fillStyle = color + (r === 10 ? "33" : "");
    ctx.fill();
  }
}
window.onresize = draw;
function render() {
  const price = data[data.length - 1],
    enough = data.length >= 200,
    { signal, up } =
      enough && (simulating || (fresh() && !error))
        ? predict(data)
        : { signal: "WAIT", up: 0 },
    ready = fresh() && !error;
  text(
    "#source",
    simulating
      ? "Simulation"
      : !stamp
        ? error
          ? "Sample · Retry"
          : "Sample data"
        : ready
          ? "Close " + new Date(stamp).toLocaleTimeString()
          : "Stale · Retry",
  );
  const eligible = markets.some(
    ([b, q, ok]) => b === base && q === quote && ok,
  );
  text("#pairName", pairName());
  text(".coin", base === "BTC" ? "₿" : Array.from(base)[0]);
  text("#historyTitle", "Paper activity · " + pairName());
  text("#equityLabel", `Equity (${quote})`);
  text("#cashLabel", `Cash (${quote})`);
  text("#positionLabel", `Position (${base})`);
  text("#price", (!stamp ? "Demo · " : "") + marketPrice(price) + " " + quote);
  draw();
  text(
    "#mode",
    simulating ? "Simulation" : live ? "Live trading" : "Paper mode",
  );
  $("#mode").classList.toggle("red", live);
  text("#signal", signal[0] + signal.slice(1).toLowerCase());
  $("#signal").className =
    signal === "BUY" ? "green" : signal === "SELL" ? "red" : "";
  text(
    "#reason",
    !enough
      ? `${data.length} / 200 closed candles available.`
      : signal === "WAIT"
        ? "Waiting for market data."
        : `${up} of 21 similar patterns moved up.`,
  );
  $(".meter").replaceChildren(
    ...Array.from({ length: 21 }, (_, i) => {
      const div = document.createElement("div");
      if (i < up) div.className = "lit";
      return div;
    }),
  );
  text("#bot", live ? "Spot order" : "Paper bot");
  text("#state", live ? "Manual" : running ? "Running" : "Stopped");
  text(
    "#hint",
    simulating
      ? "Synthetic prices · One step every 2 seconds. Demo trades are discarded when stopped."
      : !enough
        ? "New listing · Signals start after 200 closed candles."
        : !stamp && !live
          ? "Binance unavailable. Try the bot with synthetic prices, or tap refresh."
          : !ready
            ? "Waiting for fresh Binance data. Trading is disabled."
            : live
              ? eligible
                ? `Market · ≈10 USDT in ${quote}. Check exact amount before confirming.`
                : "Live unavailable · Reload markets or choose another pair."
              : `10 ${quote} per simulated entry · 0.1% fee per side. Runs while open.`,
  );
  text(
    "#run",
    live
      ? signal === "HOLD" || signal === "WAIT"
        ? "No trade signal"
        : `Review ${signal} · ${symbol}`
      : simulating
        ? "End simulation"
        : running
          ? "Stop paper bot"
          : !stamp
            ? "Run simulation"
            : "Start paper bot",
  );
  $("#run").disabled =
    (!enough && !running) ||
    !(ready || running || (!live && !stamp)) ||
    (live && (!eligible || signal === "HOLD"));
  $("#account").hidden = live;
  const total = wallet.cash + wallet.position * price;
  text("#cash", fmt(wallet.cash));
  text(
    "#position",
    wallet.position.toLocaleString("en-US", { maximumSignificantDigits: 8 }),
  );
  text("#equity", wallet.position && !ready && !simulating ? "—" : fmt(total));
  text(
    "#profit",
    wallet.position && !ready && !simulating ? "—" : fmt(total - 1000),
  );
  $("#profit").className = total >= 1000 ? "green" : "red";
  text(
    "#log",
    simulating
      ? "Synthetic simulation · temporary history"
      : wallet.log.length
        ? ""
        : "No paper trades yet. Start the bot on Overview.",
  );
  for (const t of wallet.log) {
    const line = document.createElement("div");
    line.className = "row";
    line.textContent = `${t.signal}  ·  ${marketPrice(t.price)} ${quote}  ·  ${new Date(t.stamp).toLocaleString()}`;
    $("#log").append(line);
  }
  text(
    "#connection",
    !native
      ? "Browser preview only. API keys are accepted exclusively inside the Android app."
      : live
        ? "Live session active. Every order requires separate approval. Check fills in Binance."
        : "Connect to review AI signals as real orders. Paper automation will stop.",
  );
  $("#connect").disabled = !native;
  text("#connect", live ? "Disconnect and clear keys" : "Connect Binance");
}
function processSignal() {
  if (
    running &&
    data.length >= 200 &&
    !live &&
    (simulating || (fresh() && !error)) &&
    !document.hidden
  ) {
    step(
      wallet,
      data[data.length - 1],
      simulating ? Date.now() : stamp,
      predict(data).signal,
    );
    save();
  }
  render();
}
$("#run").onclick = () => {
  if (live) {
    if (data.length >= 200 && fresh() && !error)
      native.review(symbol, generation, predict(data).signal, stamp);
    return;
  }
  if (simulating) {
    stopSimulation();
    refresh();
    return;
  }
  if (!stamp) {
    savedWallet = wallet;
    wallet = empty();
    simulating = true;
    data = demo.slice();
  }
  running = !running;
  processSignal();
};
function stopSimulation() {
  if (!simulating) return;
  simulating = false;
  running = false;
  wallet = savedWallet;
  data = demo;
  render();
}
setInterval(() => {
  if (!simulating || document.hidden) return;
  data.shift();
  data.push(nextSample(tick++));
  processSignal();
}, 2000);
$("#reset").onclick = () => {
  if (simulating) {
    stopSimulation();
    refresh();
    return;
  }
  if (confirm("Stop bot and clear simulated trades?")) {
    running = false;
    wallet = empty();
    save();
    render();
  }
};
$("#connect").onclick = () => {
  stopSimulation();
  native.session(!live);
};
window.sessionChanged = (on) => {
  stopSimulation();
  live = on;
  running = false;
  tab(0);
};
window.candles = (token, rows) => {
  if (token !== generation) return;
  pending = false;
  if (simulating) return;
  try {
    const closed = rows.filter((r) => Number(r[6]) < Date.now());
    const p = closed.map((r) => Number(r[4]));
    if (p.length < 2 || p.some((v) => !Number.isFinite(v) || v <= 0))
      throw Error();
    const end = Number(closed[closed.length - 1][6]);
    if (
      end < stamp ||
      Date.now() - end > 370000 ||
      closed.some((r, i) => end - r[6] !== 300000 * (p.length - 1 - i))
    )
      throw Error();
    data = p;
    stamp = end;
    error = false;
  } catch {
    error = true;
  }
  processSignal();
};
async function refresh() {
  if (simulating || pending || document.hidden) return;
  pending = true;
  const token = generation;
  if (native) {
    native.refresh(symbol, token);
    return;
  }
  try {
    const res = await fetch(
      `https://api.binance.com/api/v3/klines?symbol=${encodeURIComponent(symbol)}&interval=5m&limit=500`,
      { signal: AbortSignal.timeout(10000) },
    );
    candles(token, await res.json());
  } catch {
    candles(token, null);
  }
}
$("#refresh").onclick = refresh;
document.onvisibilitychange = refresh;
render();
refresh();
loadMarkets();
setInterval(refresh, 30000);
setInterval(() => {
  if (!fresh()) render();
}, 10000);
