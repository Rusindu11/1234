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
let hours = 12,
  live = false,
  current = 0;
const empty = () => ({ cash: 1000, position: 0, log: [], last: 0 });
function slot(base, quote, token) {
  const symbol = base + quote;
  return {
    base,
    quote,
    symbol,
    token,
    wallet: loadWallet(symbol),
    data: [],
    price: 0,
    trade: 0,
    lastTrade: 0,
    stamp: 0,
    pending: false,
    error: false,
    running: false,
  };
}
const slots = [
  "BTC",
  "ETH",
  "SOL",
  "BNB",
  "XRP",
  "DOGE",
  "ADA",
  "TRX",
  "LINK",
  "LTC",
].map((asset, index) => slot(asset, "USDT", index));
const cards = slots.map(() => {
  const button = document.createElement("button");
  button.innerHTML = "<b></b><em></em><span></span>";
  $("#slots").append(button);
  return button;
});
const monitor = new MarketMonitor(
  () => slots.map((f) => f.symbol),
  async (requestId) => {
    if (native) {
      native.prices(requestId);
      return;
    }
    try {
      const rows = await publicData("ticker/price?symbolStatus=TRADING");
      pricesLoaded(
        requestId,
        rows.map((row) => [row.symbol, row.price]),
      );
    } catch {
      pricesLoaded(requestId, []);
    }
  },
);
window.pricesLoaded = (requestId, rows) => {
  if (requestId === monitor.pending) monitor.seed(rows);
};
const active = () => slots[current];
const tradable = (f) => freshFeed(f) && !!f.prediction && !document.hidden;
let markets =
  "BTC ETH BNB SOL XRP DOGE ADA TRX LINK LTC BCH AVAX SHIB PEPE SUI DOT NEAR UNI AAVE ATOM XLM ETC FIL ICP ARB OP TON POL INJ RENDER WIF BONK HBAR SEI USDC"
    .split(" ")
    .map((asset) => [asset, "USDT", false]);
let catalogStatus = "Offline examples",
  loading = false;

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
function loadWallet(symbol) {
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
function save(f) {
  try {
    localStorage.setItem("paper:" + f.symbol, JSON.stringify(f.wallet));
  } catch {}
}
function focusSlot(i) {
  current = i;
  native?.focus(active().token);
  render();
}
function selectMarket(b, q) {
  $("#picker").close();
  const existing = slots.findIndex((f) => f.symbol === b + q);
  if (existing >= 0) {
    focusSlot(existing);
    cards[existing].scrollIntoView({ block: "nearest", inline: "nearest" });
    return;
  }
  const old = active();
  if (
    old.running &&
    !confirm(`Stop ${old.symbol} and replace it with ${b + q}?`)
  )
    return;
  slots[current] = slot(b, q, old.token + slots.length);
  monitor.reset();
  focusSlot(current);
  refresh(active());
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
      const price = document.createElement("span");
      price.dataset.pair = b + q;
      button.append(price);
      if (slots.some((f) => f.symbol === b + q)) button.className = "active";
      button.onclick = () => selectMarket(b, q);
      panel.append(button);
    }
    offset += 60;
    paintPrices();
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
$("#markets").onclick = $("#pair").onclick = () => {
  $("#search").value = "";
  $("#quote").value = "";
  filterMarkets();
  $("#picker").showModal();
  paintPrices();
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
  const f = active();
  if (!freshFeed(f)) {
    ctx.fillStyle = "#939da1";
    ctx.textAlign = "center";
    ctx.font = "14px Arial";
    ctx.fillText(
      f.error || f.stamp
        ? "Feed paused · Waiting for fresh trades"
        : "Connecting to Binance…",
      w / 2,
      h / 2,
    );
    text("#change", "Live data required");
    $("#change").style.color = "";
    return;
  }
  const p = [...f.data.slice(-hours * 12), f.price],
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
      i === 4 ? "Live" : `−${elapsed((minutes * (4 - i)) / 4)}`,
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
  const f = active(),
    { wallet, base, quote, symbol, running, price, data } = f;
  const ready = freshFeed(f),
    enough = data.length >= 200;
  const { signal, up } = tradable(f) ? f.prediction : { signal: "WAIT", up: 0 };
  text(
    "#source",
    ready
      ? "Live · " + new Date(f.trade).toLocaleTimeString()
      : f.error || f.stamp
        ? "Paused · Retry"
        : "Connecting…",
  );
  $("#source").className = ready ? "green" : "";
  slots.forEach((item, i) => {
    const card = cards[i],
      ok = tradable(item);
    card.classList.toggle("selected", i === current);
    card.setAttribute("aria-pressed", String(i === current));
    card.querySelector("b").textContent = item.base + "/" + item.quote;
    card.querySelector("em").textContent = freshFeed(item)
      ? marketPrice(item.price)
      : "—";
    const label = card.querySelector("span");
    label.textContent = !ok
      ? item.running
        ? "Paused"
        : "Waiting"
      : (item.running ? "● " : "") + item.prediction.signal;
    label.className = ok
      ? item.prediction.signal === "SELL"
        ? "red"
        : item.running || item.prediction.signal === "BUY"
          ? "green"
          : ""
      : "";
  });
  const count = slots.filter((s) => s.running).length;
  text(
    "#summary",
    live
      ? `${slots.length} markets · Confirm individually`
      : `${count} / ${slots.length} paper bots enabled`,
  );
  $("#batch").hidden = live;
  text("#batch", count ? "Stop all" : "Start all ready");
  $("#batch").disabled = !count && !slots.some(tradable);
  const eligible = markets.some(
    ([b, q, ok]) => b === base && q === quote && ok,
  );
  text("#pairName", base + " / " + quote);
  text(".coin", Array.from(base)[0]);
  text("#historyTitle", "Paper activity · " + (base + " / " + quote));
  text("#equityLabel", `Equity (${quote})`);
  text("#cashLabel", `Cash (${quote})`);
  text("#positionLabel", `Position (${base})`);
  text("#price", ready ? marketPrice(price) + " " + quote : "—");
  draw();
  text("#mode", live ? "Live trading" : "Paper mode");
  $("#mode").classList.toggle("red", live);
  text("#signal", signal[0] + signal.slice(1).toLowerCase());
  $("#signal").className =
    signal === "BUY" ? "green" : signal === "SELL" ? "red" : "";
  text(
    "#reason",
    ready && !enough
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
  text(
    "#state",
    live
      ? "Manual"
      : running
        ? tradable(f)
          ? "Running"
          : "Paused"
        : "Stopped",
  );
  text(
    "#hint",
    !ready
      ? "No fresh trade. Trading pauses until Binance data returns."
      : !enough
        ? "Waiting for 200 closed candles."
        : live
          ? eligible
            ? `Market · ≈10 USDT in ${quote}. Confirm the exact amount.`
            : "Live orders unavailable for this market. Reload markets."
          : `10 ${quote} per simulated entry · Live prices · 0.1% fee per side.`,
  );
  text(
    "#run",
    live
      ? signal === "BUY" || signal === "SELL"
        ? `Review ${signal} · ${symbol}`
        : "No trade signal"
      : running
        ? "Stop paper bot"
        : "Start paper bot",
  );
  $("#run").disabled = live
    ? !eligible || !["BUY", "SELL"].includes(signal)
    : !running && !tradable(f);
  $("#account").hidden = live;
  const total = wallet.cash + wallet.position * price;
  text("#cash", fmt(wallet.cash));
  text(
    "#position",
    wallet.position.toLocaleString("en-US", { maximumSignificantDigits: 8 }),
  );
  text("#equity", wallet.position && !ready ? "—" : fmt(total));
  text("#profit", wallet.position && !ready ? "—" : fmt(total - 1000));
  $("#profit").className = total >= 1000 ? "green" : "red";
  text(
    "#log",
    wallet.log.length ? "" : "No paper trades yet. Start the bot on Overview.",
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
function processSignal(f) {
  if (!live && !document.hidden && paperTick(f)) save(f);
}
all("#slots button").forEach(
  (button, i) => (button.onclick = () => focusSlot(i)),
);
$("#batch").onclick = () => {
  if (live) return;
  const start = !slots.some((f) => f.running);
  for (const f of slots) {
    f.running = start && tradable(f);
    processSignal(f);
  }
  render();
};
$("#run").onclick = () => {
  const f = active();
  if (live) {
    if (tradable(f))
      native.review(f.symbol, f.token, f.prediction.signal, f.stamp);
    return;
  }
  f.running = !f.running && tradable(f);
  processSignal(f);
  render();
};
$("#reset").onclick = () => {
  const f = active();
  if (confirm(`Stop ${f.symbol} and clear its paper trades?`)) {
    f.running = false;
    f.wallet = empty();
    save(f);
    render();
  }
};
$("#connect").onclick = () => native.session(!live);
window.sessionChanged = (on) => {
  live = on;
  for (const f of slots) f.running = false;
  tab(0);
};
window.snapshot = (token, time, price, rows) => {
  const f = slots[token % slots.length];
  if (!f || token !== f.token) return;
  f.pending = false;
  try {
    if (document.hidden || !navigator.onLine) throw Error();
    // A REST response can be older than a trade already delivered by the socket.
    if (!rows && time > 0 && time < f.lastTrade && freshFeed(f)) return;
    updateFeed(f, time, price, rows);
    f.error = false;
    processSignal(f);
  } catch {
    f.error = true;
    f.trade = 0;
  }
  scheduleRender();
};
let renderQueued = false;
function scheduleRender() {
  if (!renderQueued) {
    renderQueued = true;
    requestAnimationFrame(() => {
      renderQueued = false;
      render();
    });
  }
}
async function publicData(path) {
  const res = await fetch("https://api.binance.com/api/v3/" + path, {
    cache: "no-store",
    signal: AbortSignal.timeout(8000),
  });
  if (!res.ok) throw Error();
  return res.json();
}
async function refresh(f) {
  if (
    document.hidden ||
    !navigator.onLine ||
    f.pending ||
    Date.now() - (f.lastAttempt || 0) < 900
  )
    return;
  f.lastAttempt = Date.now();
  f.pending = true;
  const history =
    !f.stamp || Date.now() - f.stamp > 300000 || Date.now() < f.stamp;
  if (native) {
    native.refresh(f.symbol, f.token, history);
    return;
  }
  const sym = encodeURIComponent(f.symbol);
  try {
    const rows = history
      ? await publicData(`klines?symbol=${sym}&interval=5m&limit=500`)
      : null;
    const [tick] = await publicData(`aggTrades?limit=1&symbol=${sym}`);
    snapshot(f.token, Number(tick.T), Number(tick.p), rows);
  } catch {
    snapshot(f.token, 0, 0, null);
  }
}
function poll() {
  slots.forEach(refresh);
}
function pause() {
  monitor.reset();
  for (const f of slots) {
    f.trade = 0;
    f.error = true;
  }
  render();
}
$("#refresh").onclick = poll;
function paintPrices() {
  if (!$("#picker").open) return;
  const ok = monitor.available();
  for (const label of all("#pairs [data-pair]")) {
    const tick = monitor.quotes.get(label.dataset.pair);
    const value = ok && tick ? marketPrice(tick.price) : "—";
    if (value !== label.textContent) label.textContent = value;
  }
}
function heartbeat() {
  if (document.hidden || !navigator.onLine) return;
  const now = Date.now();
  monitor.tick(now);
  for (const f of slots) {
    const trade = monitor.trades.get(f.symbol);
    if (
      trade &&
      trade.time >= f.lastTrade &&
      trade.time <= now &&
      now - trade.time < 15000 &&
      f.stamp
    ) {
      try {
        updateFeed(f, trade.time, trade.price, null, now);
        f.error = false;
        processSignal(f);
      } catch {
        f.trade = 0;
        f.error = true;
      }
      monitor.trades.delete(f.symbol);
    }
    // Without the socket, poll timestamped trades at 1s only while the
    // bulk REST endpoint is healthy. Back off on individual errors.
    const fallback =
      !monitor.streaming(now) && monitor.available(now) && !f.error;
    const interval = fallback ? 900 : 4900;
    if (!f.pending && now - (f.lastAttempt || 0) >= interval) refresh(f);
  }
  const online = monitor.available(now);
  text(
    "#streamStatus",
    (catalogStatus === "Binance" ? `${markets.length} pairs · ` : "") +
      (monitor.streaming(now)
        ? "Live · 1s"
        : online
          ? "REST · 1s"
          : "Reconnecting…"),
  );
  $("#streamStatus").className = online ? "green" : "";
  paintPrices();
  scheduleRender();
}
function resume() {
  heartbeat();
  poll();
}
document.onvisibilitychange = () => (document.hidden ? pause() : resume());
window.addEventListener("offline", () => {
  pause();
  text("#streamStatus", "Offline");
  paintPrices();
});
window.addEventListener("online", resume);
focusSlot(0);
resume();
loadMarkets();
setInterval(heartbeat, 1000);

setInterval(() => {
  if (!document.hidden && navigator.onLine && !$("#picker").open) loadMarkets();
}, 900000);
