/**
 * Browser-side fallback used when the device has no connection to the server.
 * Answers the basics locally and queues anything that needs the server.
 */
import { mathExpression } from "../agents/heuristics";
import { evaluateExpression } from "../tools/calc";
import { t } from "../i18n/phrases";
import { detectLanguage } from "../util/lang";

const GREET_RE = /^\s*(hi|hello|hey|ayubowan)\b|ආයුබෝවන්|හෙලෝ/i;
const THANKS_RE = /thank|thanks|ස්තූතියි/i;
const HELP_RE = /\b(help|what can you do)\b|මොනවද|කරන්න පුළුවන්/i;
const TIME_RE = /\b(what time|time now)\b|දැන් කීයද|වෙලාව/i;

export function offlineReply(text: string, now: Date = new Date()): { reply: string; queued: boolean } {
  const lang = detectLanguage(text);
  const head = t(lang, "offlineNow");

  if (GREET_RE.test(text)) return { reply: `${t(lang, "greet")}\n\n${head}`, queued: false };
  if (THANKS_RE.test(text)) return { reply: t(lang, "thanks"), queued: false };
  if (HELP_RE.test(text)) return { reply: t(lang, "help"), queued: false };
  if (TIME_RE.test(text)) {
    const time = now.toLocaleTimeString("en-GB", { timeZone: "Asia/Colombo", hour: "2-digit", minute: "2-digit" });
    return { reply: t(lang, "time", { time }), queued: false };
  }
  const math = mathExpression(text);
  if (math) {
    try {
      const value = evaluateExpression(math);
      return { reply: `${math} = ${Number(value.toPrecision(12))}`, queued: false };
    } catch {
      /* fall through to queueing */
    }
  }
  return { reply: `${head} ${t(lang, "queued")}`, queued: true };
}
