/**
 * Safe arithmetic evaluator (recursive descent). Supports + - * / % ^ ( ),
 * decimals, unary minus, and sqrt / abs / round / min / max. Never uses eval.
 * Pure: safe to run in the browser (offline mode) and on the server.
 */
type Token = { t: "num"; v: number } | { t: "id"; v: string } | { t: "op"; v: string };

function tokenize(src: string): Token[] {
  const out: Token[] = [];
  let i = 0;
  while (i < src.length) {
    const c = src[i];
    if (/\s/.test(c)) { i++; continue; }
    if (/[0-9.]/.test(c)) {
      let j = i;
      while (j < src.length && /[0-9.]/.test(src[j])) j++;
      const v = Number(src.slice(i, j));
      if (Number.isNaN(v)) throw new Error("Bad number");
      out.push({ t: "num", v });
      i = j;
      continue;
    }
    if (/[a-zA-Z_]/.test(c)) {
      let j = i;
      while (j < src.length && /[a-zA-Z_]/.test(src[j])) j++;
      out.push({ t: "id", v: src.slice(i, j).toLowerCase() });
      i = j;
      continue;
    }
    if ("+-*/%^(),".includes(c)) { out.push({ t: "op", v: c }); i++; continue; }
    throw new Error(`Unexpected character "${c}"`);
  }
  return out;
}

const FUNCS: Record<string, (...a: number[]) => number> = {
  sqrt: (x) => Math.sqrt(x),
  abs: (x) => Math.abs(x),
  round: (x, d = 0) => Number(x.toFixed(d)),
  min: (...a) => Math.min(...a),
  max: (...a) => Math.max(...a),
};

export function evaluateExpression(src: string): number {
  const tokens = tokenize(src);
  let pos = 0;
  const peek = () => tokens[pos];
  const eat = (v?: string) => {
    const tok = tokens[pos];
    if (!tok) throw new Error("Unexpected end");
    if (v !== undefined && !(tok.t === "op" && tok.v === v)) throw new Error(`Expected "${v}"`);
    pos++;
    return tok;
  };

  function parseExpr(): number {
    let v = parseTerm();
    while (peek()?.t === "op" && (peek()!.v === "+" || peek()!.v === "-")) {
      const op = eat().v;
      const r = parseTerm();
      v = op === "+" ? v + r : v - r;
    }
    return v;
  }
  function parseTerm(): number {
    let v = parseUnary();
    while (peek()?.t === "op" && ["*", "/", "%"].includes(String(peek()!.v))) {
      const op = eat().v;
      const r = parseUnary();
      if (op === "*") v *= r;
      else if (op === "/") {
        if (r === 0) throw new Error("Division by zero");
        v /= r;
      } else v %= r;
    }
    return v;
  }
  function parseUnary(): number {
    if (peek()?.t === "op" && peek()!.v === "-") { eat(); return -parseUnary(); }
    if (peek()?.t === "op" && peek()!.v === "+") { eat(); return parseUnary(); }
    return parsePow();
  }
  function parsePow(): number {
    const base = parsePrimary();
    if (peek()?.t === "op" && peek()!.v === "^") {
      eat();
      return Math.pow(base, parseUnary());
    }
    return base;
  }
  function parsePrimary(): number {
    const tok = peek();
    if (!tok) throw new Error("Unexpected end");
    if (tok.t === "num") { eat(); return tok.v; }
    if (tok.t === "op" && tok.v === "(") {
      eat("(");
      const v = parseExpr();
      eat(")");
      return v;
    }
    if (tok.t === "id") {
      eat();
      const fn = FUNCS[tok.v];
      if (!fn) throw new Error(`Unknown name "${tok.v}"`);
      eat("(");
      const args: number[] = [parseExpr()];
      while (peek()?.t === "op" && peek()!.v === ",") { eat(); args.push(parseExpr()); }
      eat(")");
      return fn(...args);
    }
    throw new Error("Unexpected token");
  }

  const result = parseExpr();
  if (pos !== tokens.length) throw new Error("Unexpected trailing input");
  if (!Number.isFinite(result)) throw new Error("Result is not finite");
  return result;
}
