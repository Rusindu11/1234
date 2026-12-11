import type { ReactNode } from "react";

/**
 * Minimal, SAFE markdown renderer: paragraphs, bullets, numbered lists, headings,
 * **bold**, `code`, fenced code blocks and links. Returns React nodes only
 * (no dangerouslySetInnerHTML), so model output cannot inject markup.
 */
export function renderMarkdown(src: string): ReactNode[] {
  const out: ReactNode[] = [];
  const blocks = src.split(/(```[\s\S]*?```)/g);
  let key = 0;

  for (const block of blocks) {
    if (block.startsWith("```") && block.endsWith("```")) {
      const body = block.slice(3, -3).replace(/^[a-zA-Z]*\n/, "");
      out.push(
        <pre key={key++} className="my-2 overflow-x-auto rounded-xl bg-black/40 p-3 text-xs leading-relaxed text-amber-100 ring-1 ring-gold/20">
          <code>{body.replace(/\n$/, "")}</code>
        </pre>,
      );
      continue;
    }

    const lines = block.split("\n");
    let list: { ordered: boolean; items: string[] } | null = null;
    const flush = () => {
      if (!list) return;
      const Tag = list.ordered ? "ol" : "ul";
      out.push(
        <Tag key={key++} className={`my-1.5 space-y-1 pl-5 ${list.ordered ? "list-decimal" : "list-disc"} marker:text-gold/80`}>
          {list.items.map((item, i) => (
            <li key={i}>{inline(item)}</li>
          ))}
        </Tag>,
      );
      list = null;
    };

    for (const raw of lines) {
      const line = raw.trimEnd();
      const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
      const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
      const heading = line.match(/^(#{1,3})\s+(.*)$/);

      if (bullet || numbered) {
        const ordered = Boolean(numbered);
        const item = (bullet ?? numbered)![1];
        if (!list || list.ordered !== ordered) {
          flush();
          list = { ordered, items: [] };
        }
        list.items.push(item);
        continue;
      }
      flush();
      if (heading) {
        out.push(
          <p key={key++} className="mt-2 font-semibold text-gold-soft">
            {inline(heading[2])}
          </p>,
        );
      } else if (line.trim()) {
        out.push(
          <p key={key++} className="my-1 leading-relaxed">
            {inline(line)}
          </p>,
        );
      }
    }
    flush();
  }
  return out;
}

const TOKEN_RE = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\((https?:\/\/[^\s)]+)\)|https?:\/\/[^\s)]+)/g;

function inline(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let last = 0;
  let k = 0;
  for (const m of text.matchAll(TOKEN_RE)) {
    const start = m.index ?? 0;
    if (start > last) nodes.push(text.slice(last, start));
    const token = m[0];
    if (token.startsWith("**")) {
      nodes.push(<strong key={k++} className="font-semibold text-gold-soft">{token.slice(2, -2)}</strong>);
    } else if (token.startsWith("`")) {
      nodes.push(<code key={k++} className="rounded bg-black/40 px-1 py-0.5 text-[0.85em] text-amber-100">{token.slice(1, -1)}</code>);
    } else if (token.startsWith("[")) {
      const label = token.slice(1, token.indexOf("]"));
      nodes.push(<LinkOut key={k++} href={m[2]!}>{label}</LinkOut>);
    } else {
      nodes.push(<LinkOut key={k++} href={token}>{token}</LinkOut>);
    }
    last = start + token.length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

function LinkOut({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="text-gold underline decoration-gold/40 underline-offset-2 hover:text-gold-soft">
      {children}
    </a>
  );
}

/** Strips markdown so the browser's speech engine reads natural sentences. */
export function toSpeechText(src: string): string {
  return src
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/[*_`#>]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}
