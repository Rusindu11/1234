/**
 * Web tools (SERVER ONLY): search and read pages.
 *  - web_search uses Tavily when TAVILY_API_KEY is set, else DuckDuckGo instant answers.
 *  - browse_url fetches a public http(s) page and returns its readable text.
 *    Private, loopback and link-local addresses are refused (SSRF guard).
 */
import { htmlToText, truncate } from "../util/text";
import { obj, str, type ToolDef } from "./types";

interface SearchHit {
  title: string;
  url: string;
  snippet: string;
}

async function searchTavily(query: string, key: string): Promise<{ answer?: string; hits: SearchHit[] }> {
  const res = await fetch("https://api.tavily.com/search", {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${key}` },
    body: JSON.stringify({ query, max_results: 5, include_answer: true, search_depth: "basic" }),
    signal: AbortSignal.timeout(15_000),
  });
  if (!res.ok) throw new Error(`search provider returned ${res.status}`);
  const json = (await res.json()) as {
    answer?: string;
    results?: Array<{ title: string; url: string; content: string }>;
  };
  return {
    answer: json.answer,
    hits: (json.results ?? []).map((r) => ({ title: r.title, url: r.url, snippet: truncate(r.content, 300) })),
  };
}

async function searchDuckDuckGo(query: string): Promise<{ answer?: string; hits: SearchHit[] }> {
  const url = `https://api.duckduckgo.com/?q=${encodeURIComponent(query)}&format=json&no_html=1&skip_disambig=1`;
  const res = await fetch(url, { headers: { Accept: "application/json" }, signal: AbortSignal.timeout(10_000) });
  if (!res.ok) throw new Error(`DuckDuckGo returned ${res.status}`);
  const json = (await res.json()) as {
    Heading?: string;
    AbstractText?: string;
    AbstractURL?: string;
    Answer?: string;
    RelatedTopics?: Array<{ Text?: string; FirstURL?: string; Topics?: Array<{ Text?: string; FirstURL?: string }> }>;
  };
  const hits: SearchHit[] = [];
  if (json.AbstractText && json.AbstractURL) {
    hits.push({ title: json.Heading || "Summary", url: json.AbstractURL, snippet: json.AbstractText });
  }
  for (const topic of json.RelatedTopics ?? []) {
    const list = topic.Topics ?? [topic];
    for (const t of list) {
      if (t.Text && t.FirstURL) hits.push({ title: t.Text.slice(0, 80), url: t.FirstURL, snippet: t.Text });
      if (hits.length >= 5) break;
    }
    if (hits.length >= 5) break;
  }
  return { answer: json.Answer || undefined, hits };
}

/** Returns true when the host is a loopback, private, link-local or local-only name. */
export function isPrivateHost(hostname: string): boolean {
  const h = hostname.toLowerCase().replace(/^\[|\]$/g, "");
  if (h === "localhost" || h.endsWith(".localhost") || h.endsWith(".local") || h.endsWith(".internal")) return true;
  if (h === "::1" || h === "::" || h.startsWith("fc") || h.startsWith("fd") || h.startsWith("fe80")) return true;
  const m = h.match(/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/);
  if (!m) return false;
  const [a, b] = [Number(m[1]), Number(m[2])];
  return (
    a === 0 || a === 10 || a === 127 ||
    (a === 169 && b === 254) ||
    (a === 172 && b >= 16 && b <= 31) ||
    (a === 192 && b === 168) ||
    (a === 100 && b >= 64 && b <= 127)
  );
}

export const webTools: ToolDef[] = [
  {
    name: "web_search",
    description: "Search the public web for current facts, news, prices or background. Returns numbered results with URLs.",
    parameters: obj({ query: str("The search query, in English or Sinhala.") }, ["query"]),
    run: async (args) => {
      const query = String(args.query).slice(0, 300);
      const key = process.env.TAVILY_API_KEY?.trim();
      const { answer, hits } = key ? await searchTavily(query, key) : await searchDuckDuckGo(query);
      if (!hits.length && !answer) return { text: `No results found for "${query}".` };
      const lines = hits.map((h, i) => `${i + 1}. ${h.title} — ${h.url}\n   ${h.snippet}`);
      return {
        text: [answer ? `Summary: ${answer}` : "", ...lines].filter(Boolean).join("\n"),
      };
    },
  },
  {
    name: "browse_url",
    description: "Open a public web page and return its readable text (truncated). Use after web_search for detail.",
    parameters: obj({ url: str("Absolute http or https URL.") }, ["url"]),
    run: async (args) => {
      let url: URL;
      try {
        url = new URL(String(args.url));
      } catch {
        throw new Error("that is not a valid URL");
      }
      if (url.protocol !== "http:" && url.protocol !== "https:") throw new Error("only http and https URLs are allowed");
      if (isPrivateHost(url.hostname)) throw new Error("local and private network addresses are blocked");

      const res = await fetch(url, {
        headers: { "User-Agent": "AladdinAI/0.1 (personal assistant)", Accept: "text/html,text/plain" },
        redirect: "follow",
        signal: AbortSignal.timeout(12_000),
      });
      if (!res.ok) throw new Error(`the page returned ${res.status}`);
      const finalUrl = new URL(res.url || url.href);
      if (isPrivateHost(finalUrl.hostname)) throw new Error("redirected to a blocked address");

      const raw = (await res.text()).slice(0, 2_000_000);
      const text = res.headers.get("content-type")?.includes("html") ? htmlToText(raw) : raw;
      return { text: `Source: ${finalUrl.href}\n\n${truncate(text, 6000)}` };
    },
  },
];
