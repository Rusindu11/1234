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
const empty = () => ({ cash: 1000, btc: 0, log: [], last: 0 });
let wallet = empty();
try {
  wallet = JSON.parse(localStorage.paper || "null") || empty();
} catch {}
function save() {
  if (simulating) return;
  try {
    localStorage.paper = JSON.stringify(wallet);
  } catch {}
}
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
  const color = change >= 0 ? "#c0fa65" : "#ff8d85";
  $("#change").style.color = color;
  text(
    "#change",
    `${change >= 0 ? "↗ +" : "↘ "}${change.toFixed(2)}%  ·  ${hours}h`,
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
        : `−${(hours * 15 * (4 - i)) % 60 ? hours * 15 * (4 - i) + "m" : (hours * (4 - i)) / 4 + "h"}`,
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
    { signal, up } = predict(data),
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
  text("#price", "$" + fmt(price));
  draw();
  text(
    "#mode",
    simulating ? "Simulation" : live ? "Live trading" : "Paper mode",
  );
  $("#mode").classList.toggle("red", live);
  text("#signal", signal[0] + signal.slice(1).toLowerCase());
  $("#signal").className =
    signal === "BUY" ? "green" : signal === "SELL" ? "red" : "";
  text("#reason", `${up} of 21 similar patterns moved up.`);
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
      : !stamp && !live
        ? "Binance unavailable. Try the bot with synthetic prices, or tap refresh."
        : !ready
          ? "Waiting for fresh Binance data. Trading is disabled."
          : live
            ? "Market order · 10 USDT target. Fees and slippage apply."
            : "10 USDT per entry · 0.1% simulated fee per side. Runs while open.",
  );
  text(
    "#run",
    live
      ? signal === "HOLD"
        ? "No trade signal"
        : `Review ${signal} · 10 USDT`
      : simulating
        ? "End simulation"
        : running
          ? "Stop paper bot"
          : !stamp
            ? "Run simulation"
            : "Start paper bot",
  );
  $("#run").disabled =
    !(ready || running || (!live && !stamp)) || (live && signal === "HOLD");
  $("#account").hidden = live;
  const total = wallet.cash + wallet.btc * price;
  text("#cash", fmt(wallet.cash));
  text("#btc", wallet.btc.toFixed(8));
  text("#equity", wallet.btc && !ready ? "—" : fmt(total));
  text("#profit", wallet.btc && !ready ? "—" : fmt(total - 1000));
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
    line.textContent = `${t.signal}  ·  $${fmt(t.price)}  ·  ${new Date(t.stamp).toLocaleString()}`;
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
    if (fresh() && !error) native.review(predict(data).signal, stamp);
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
window.candles = (rows) => {
  pending = false;
  if (simulating) return;
  try {
    const closed = rows.filter((r) => Number(r[6]) < Date.now());
    const p = closed.map((r) => Number(r[4]));
    predict(p);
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
  if (native) {
    native.refresh();
    return;
  }
  try {
    const res = await fetch(
      "https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=5m&limit=500",
      { signal: AbortSignal.timeout(10000) },
    );
    candles(await res.json());
  } catch {
    candles(null);
  }
}
$("#refresh").onclick = refresh;
document.onvisibilitychange = refresh;
render();
refresh();
setInterval(refresh, 30000);
setInterval(() => {
  if (!fresh()) render();
}, 10000);
