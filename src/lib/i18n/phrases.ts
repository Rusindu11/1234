import type { Lang } from "../types";

/**
 * Genie phrase bank in Sinhala script (si), English (en) and Singlish /
 * code-mixed (mixed). Used by the offline model and the browser fallback.
 */
const PHRASES = {
  greet: {
    si: "ආයුබෝවන්! මම Aladdin AI. ඔබේ ආශාව මට කියන්න, ඒක ඉෂ්ට කරන්න මම උත්සාහ කරන්නම්.",
    en: "Ayubowan! I'm Aladdin AI. Tell me your wish, and I'll help make it real.",
    mixed: "Ayubowan! Mama Aladdin AI. Oyage wish eka kiyanna, mama help karannam.",
  },
  thanks: {
    si: "ඔබට ස්තූතියි! ඕනෑම වෙලාවක ආයෙත් කතා කරන්න.",
    en: "You're welcome! Call on me anytime.",
    mixed: "Welcome machan! Ayeth kiyanna, mama inne.",
  },
  help: {
    si: "මට පුළුවන් දේවල්: වෙබ් සෙවීම සහ පිටු කියවීම, කේත ධාවනය, සටහන් සහ කැලැන්ඩරය, රූප සහ කතා සෑදීම, ඔබ කියන දේවල් මතක තබා ගැනීම, සහ ඔබේ ආශාවන් පියවරෙන් පියවර ඉෂ්ට කිරීම.",
    en: "I can search and read the web, run small code snippets, keep notes and calendar events, create images and stories, remember what matters to you, and split your wishes into steps for my specialist agents.",
    mixed: "Mata puluwan: web search, page read karanna, code run karanna, notes & calendar, image/story hadanna, memory ekata gannawa, saha wish eka steps walata karanna.",
  },
  time: {
    si: "දැන් වෙලාව {time} (කොළඹ වේලාව).",
    en: "It's {time} in Colombo.",
    mixed: "Dan time eka {time} (Colombo).",
  },
  offlineNotice: {
    si: "දැනට මම ඔෆ්ලයින් ආදර්ශ මාදිලියේ ඉන්නේ (LLM යතුරක් නැත), ඒ නිසා සරල විධාන පමණයි මට හසුරුවන්න පුළුවන්.",
    en: "I'm in offline demo mode (no LLM key is set), so I can handle simple commands only.",
    mixed: "Mama offline demo mode eke (LLM key ekak nethi nisa). Simple commands witharai handle karanne.",
  },
  fallback: {
    si: "මට හරියටම තේරුණේ නැහැ. ඔබට වෙනස් ආකාරයකට කියන්න පුළුවන්ද?",
    en: "I didn't quite catch that. Could you phrase it differently?",
    mixed: "Mata hariyatama therune naha. Weni widihakata kiyanna puluwanda?",
  },
  stepFailed: {
    si: "මේ පියවර අසාර්ථක වුණා: {error}",
    en: "That step failed: {error}",
    mixed: "Eka fail una: {error}",
  },
  memorySaved: {
    si: "හරි, මම ඒක මතක තියාගන්නම්: {text}",
    en: "Got it, I'll remember: {text}",
    mixed: "Ok, mama eka memory ekata gannawa: {text}",
  },
  noteSaved: {
    si: "සටහන සුරකින ලදි: {title}",
    en: "Saved the note: {title}",
    mixed: "Note eka save kara: {title}",
  },
  eventSaved: {
    si: "කැලැන්ඩරයට එක් කළා: {title} — {time}",
    en: "Added to your calendar: {title} — {time}",
    mixed: "Calendar ekata add kara: {title} — {time}",
  },
  foundResults: {
    si: "මෙන්න මට හම්බුණු දේවල්:",
    en: "Here's what I found:",
    mixed: "Mokada hamu una:",
  },
  wishDone: {
    si: "ඔබේ ආශාව ඉෂ්ට වුණා! මෙන්න කළ දේවල්:",
    en: "Your wish is granted! Here's what I did:",
    mixed: "Wish eka complete! Mama karapu deval:",
  },
  wishPlanIntro: {
    si: "ඔබේ ආශාව: {goal}. මම මේ පියවර සැලසුම් කළා:",
    en: "Your wish: {goal}. Here is the plan I made:",
    mixed: "Wish eka: {goal}. Mama mehema plan karala thiyenne:",
  },
  noTool: {
    si: "ඒක කරන්න මට දැනට සාක්ෂාත් ක්‍රියාවක් නැහැ. LLM යතුරක් සකසා ගත්තොත් මට වඩාත් හොඳින් උදව් කරන්න පුළුවන්.",
    en: "I don't have a live action for that in offline mode. Set an LLM key and I can help much more.",
    mixed: "Eka karanna offline mode eke tool ekak nehe. LLM key ekak set kaloth better help karanna puluwan.",
  },
  offlineNow: {
    si: "දැන් ඔබ අන්තර්ජාලයෙන් බැහැරයි (offline). ඔබේ පණිවිඩය ගබඩා කර ඇත.",
    en: "You're offline right now. Your message is saved.",
    mixed: "Ippara internet naha (offline). Oyage message eka save kara.",
  },
  queued: {
    si: "ඔන්ලයින් වූ විගස මම ඒක සකස් කරන්නම්.",
    en: "I'll work on it as soon as you're back online.",
    mixed: "Online una gaman mama eka karannam.",
  },
  creativeOutline: {
    si: "ඔබේ ඉල්ලීම: {text}",
    en: "Your request: {text}",
    mixed: "Oyage request eka: {text}",
  },
} as const;

export type PhraseKey = keyof typeof PHRASES;

/** Returns the phrase in `lang`, filling {placeholders}. Mixed falls back to Singlish. */
export function t(lang: Lang, key: PhraseKey, vars: Record<string, string> = {}): string {
  const entry = PHRASES[key];
  let text: string = entry[lang] ?? entry.en;
  for (const [k, v] of Object.entries(vars)) text = text.split(`{${k}}`).join(v);
  return text;
}
