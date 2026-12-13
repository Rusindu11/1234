// Compare the last 1, 3 and 12 five-minute returns with non-overlapping outcomes.
function predict(p) {
  if (p.length < 200 || !p.every((x) => Number.isFinite(x) && x > 0))
    throw Error("Invalid candles");
  const features = (i) =>
    [1, 3, 12].map((k) => Math.log(p[i] / p[i - k]) / Math.sqrt(k));
  const now = features(p.length - 1),
    samples = [];
  for (let i = p.length - 16; i >= 12; i -= 3) {
    const distance = features(i).reduce((s, v, j) => s + (v - now[j]) ** 2, 0);
    samples.push({ distance, change: p[i + 3] / p[i] - 1 });
  }
  const near = samples.sort((a, b) => a.distance - b.distance).slice(0, 21);
  const up = near.filter((x) => x.change > 0).length,
    down = near.filter((x) => x.change < 0).length;
  return { up, down, signal: up >= 14 ? "BUY" : down >= 14 ? "SELL" : "HOLD" };
}
function step(wallet, price, stamp, signal) {
  if (!(price > 0 && isFinite(price)) || stamp <= wallet.last) return;
  wallet.last = stamp;
  if (signal === "BUY" && !wallet.position && wallet.cash >= 10) {
    wallet.position = 9.99 / price;
    wallet.cash -= 10;
  } else if (signal === "SELL" && wallet.position > 0) {
    wallet.cash += wallet.position * price * 0.999;
    wallet.position = 0;
  } else return;
  wallet.log.unshift({ signal, stamp, price });
  wallet.log.length = Math.min(wallet.log.length, 50);
}
if (typeof module !== "undefined") module.exports = { predict, step };
