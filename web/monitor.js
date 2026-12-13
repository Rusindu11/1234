// A ticker reports a market price, not when a trade occurred. Keep these
// values separate: only timestamped trades may enter the bot's feed.
class MarketMonitor {
  constructor(symbols, requestPrices) {
    this.symbols = symbols;
    this.requestPrices = requestPrices;
    this.quotes = new Map();
    this.trades = new Map();
    this.retry = 0;
    this.delay = 2000;
    this.lastStream = 0;
    this.lastSnapshot = 0;
    this.nextSnapshot = 0;
  }
  receive(message, now = Date.now()) {
    const { stream, data } = message;
    if (stream === "!miniTicker@arr" && Array.isArray(data)) {
      for (const item of data) {
        const { s, E, c } = item,
          price = Number(c);
        if (
          typeof s !== "string" ||
          !Number.isSafeInteger(E) ||
          E > now + 1000 ||
          now - E > 10000 ||
          !(price > 0 && Number.isFinite(price))
        )
          continue;
        if (E >= (this.quotes.get(s)?.time || 0))
          this.quotes.set(s, { price, time: E });
        this.lastStream = now;
        this.delay = 2000;
      }
    } else if (data?.e === "aggTrade") {
      const { s, T, p, a } = data,
        price = Number(p);
      if (
        typeof s !== "string" ||
        stream !== s.toLowerCase() + "@aggTrade" ||
        !this.symbols().includes(s) ||
        !Number.isSafeInteger(T) ||
        T > now + 1000 ||
        now - T >= 15000 ||
        !(price > 0 && Number.isFinite(price))
      )
        return;
      const last = this.trades.get(s);
      if (!last || T > last.time || (T === last.time && a > last.id))
        this.trades.set(s, { time: T, price, id: a });
    }
  }
  seed(rows, now = Date.now()) {
    const start = this.pending;
    this.pending = 0;
    if (!start || !Array.isArray(rows) || !rows.length || now - start > 10000) {
      this.nextSnapshot = now + 10000;
      return;
    }
    for (const [symbol, raw] of rows) {
      const price = Number(raw);
      if (
        typeof symbol === "string" &&
        price > 0 &&
        Number.isFinite(price) &&
        (this.quotes.get(symbol)?.time || 0) < start
      ) {
        this.quotes.set(symbol, { price, time: start });
      }
    }
    this.lastSnapshot = now;
  }
  streaming(now = Date.now()) {
    return this.lastStream > 0 && now - this.lastStream < 5000;
  }
  available(now = Date.now()) {
    return (
      this.streaming(now) ||
      (this.lastSnapshot > 0 && now - this.lastSnapshot < 5000)
    );
  }
  connect(now) {
    const streams = [
      "!miniTicker@arr",
      ...this.symbols().map(
        (s) => encodeURIComponent(s.toLowerCase()) + "@aggTrade",
      ),
    ];
    this.opened = now;
    const ws = new WebSocket(
      "wss://stream.binance.com:443/stream?streams=" + streams.join("/"),
    );
    this.socket = ws;
    ws.onopen = () => {
      // Re-seed after a gap: miniTicker only reports changed pairs.
      if (ws === this.socket) this.lastSnapshot = 0;
    };
    ws.onmessage = (event) => {
      if (ws !== this.socket) return;
      try {
        const message = JSON.parse(event.data);
        if (message.stream === "!serverShutdown") {
          ws.close();
          return;
        }
        this.receive(message);
      } catch {
        /* Ignore malformed frames. */
      }
    };
    ws.onclose = () => {
      if (ws !== this.socket) return;
      this.socket = null;
      this.lastStream = 0;
      this.retry = Date.now() + this.delay;
      this.delay = Math.min(60000, this.delay * 2);
    };
  }
  reset() {
    const old = this.socket;
    this.socket = null;
    old?.close();
    this.retry = Date.now() + 1000;
    this.lastStream = 0;
    this.lastSnapshot = 0;
    this.trades.clear();
    this.quotes.clear();
    this.pending = 0;
  }
  tick(now = Date.now()) {
    if (this.pending && now - this.pending > 20000) this.pending = 0;
    if (!this.socket && now >= this.retry) {
      try {
        this.connect(now);
      } catch {
        this.retry = now + 15000;
      }
    }
    if (this.socket && now - Math.max(this.opened, this.lastStream) > 15000)
      this.socket.close();
    // Seed unchanged pairs, then use a single bulk request as a fallback,
    // never one ticker request per symbol.
    if (
      !this.pending &&
      now >= this.nextSnapshot &&
      (!this.streaming(now) || !this.lastSnapshot)
    ) {
      this.pending = now;
      this.nextSnapshot = now + 950;
      this.requestPrices(now);
    }
  }
}
if (typeof module !== "undefined") module.exports = MarketMonitor;
