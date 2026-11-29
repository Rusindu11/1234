import {
  MessageSquare,
  Image as ImageIcon,
  Clapperboard,
  AudioLines,
  Code2,
  FileText,
  Globe2,
  ScanEye,
  AlignLeft,
  Languages,
  FilePenLine,
  Mic,
  Volume2,
  FolderSearch,
  Orbit,
} from "lucide-react";
export const tools = [
  {
    id: "chat",
    name: "AI Chat",
    desc: "Think through anything with a conversational assistant.",
    short: "Your thinking partner",
    group: "Productivity",
    icon: MessageSquare,
    color: "lilac",
    prompt: "Ask RS AI anything…",
  },
  {
    id: "image",
    name: "Image Studio",
    desc: "Turn your ideas into original images.",
    short: "Text to image",
    group: "Creative",
    icon: ImageIcon,
    color: "purple",
    prompt: "Describe the image you have in mind…",
  },
  {
    id: "video",
    name: "Video Studio",
    desc: "Bring your imagination to life in motion.",
    short: "Text to video",
    group: "Creative",
    icon: Clapperboard,
    color: "blue",
    prompt: "Describe your scene, motion, and camera angle…",
  },
  {
    id: "voice",
    name: "Voice Lab",
    desc: "Explore speech and voice intelligence.",
    short: "Voice to voice",
    group: "Creative",
    icon: AudioLines,
    color: "green",
    prompt: "What should the assistant do with your recording?",
  },
  {
    id: "code",
    name: "Code Assistant",
    desc: "Write, explain, and improve your code.",
    short: "Code generation",
    group: "Development",
    icon: Code2,
    color: "orange",
    prompt: "Describe a coding task or paste some code…",
  },
  {
    id: "pdf",
    name: "PDF Assistant",
    desc: "Ask questions about your PDF documents.",
    short: "Document Q&A",
    group: "Productivity",
    icon: FileText,
    color: "pink",
    prompt: "Attach a PDF and ask a question…",
  },
  {
    id: "search",
    name: "Web Search",
    desc: "Find relevant sources across the web.",
    short: "Source discovery",
    group: "Research",
    icon: Globe2,
    color: "blue",
    prompt: "What would you like to find?",
  },
  {
    id: "research",
    name: "Research Assistant",
    desc: "Synthesize search results with source links.",
    short: "Sourced answers",
    group: "Research",
    icon: Orbit,
    color: "green",
    prompt: "What topic should we investigate?",
  },
  {
    id: "vision",
    name: "Image Understanding",
    desc: "Explore the details in an uploaded image.",
    short: "Visual analysis",
    group: "Research",
    icon: ScanEye,
    color: "purple",
    prompt: "Attach an image. What should I look for?",
  },
  {
    id: "summary",
    name: "Summarizer",
    desc: "Distill long text into clear takeaways.",
    short: "Key takeaways",
    group: "Productivity",
    icon: AlignLeft,
    color: "blue",
    prompt: "Paste or attach the material to summarize…",
  },
  {
    id: "translate",
    name: "Translator",
    desc: "Translate text into another language.",
    short: "Multilingual text",
    group: "Productivity",
    icon: Languages,
    color: "orange",
    prompt: "Specify a language and the text to translate…",
  },
  {
    id: "document",
    name: "Document Writer",
    desc: "Generate a downloadable Markdown document.",
    short: "Document creation",
    group: "Productivity",
    icon: FilePenLine,
    color: "green",
    prompt: "Describe the document you want to create…",
  },
  {
    id: "transcribe",
    name: "Transcription",
    desc: "Convert an audio recording into text.",
    short: "Speech to text",
    group: "Creative",
    icon: Mic,
    color: "pink",
    prompt: "Attach an MP3 or WAV recording to transcribe…",
  },
  {
    id: "tts",
    name: "Text to Speech",
    desc: "Create a spoken version of your text.",
    short: "Speech generation",
    group: "Creative",
    icon: Volume2,
    color: "green",
    prompt: "Enter the text you want to hear…",
  },
  {
    id: "file",
    name: "File Analysis",
    desc: "Explore text, CSV, and PDF files.",
    short: "File insights",
    group: "Research",
    icon: FolderSearch,
    color: "lilac",
    prompt: "Attach a file and ask a question…",
  },
];
export const studio = tools.slice(1, 5);
export type Tool = (typeof tools)[number];
export type Model = {
  id: string;
  name: string;
  provider: string;
  tools: string[];
  credits: number;
  priority: number;
  premium: boolean;
  enabled: boolean;
  health: string;
  configured: boolean;
  available_tools: string[];
};
export type Plan = {
  id: string;
  name: string;
  interval: string;
  months: number;
  price_minor: number;
  currency: string;
  credits: number;
  discount: number;
  daily_limit: number;
  enabled: boolean;
};
export type Catalog = {
  models: Model[];
  plans: Plan[];
  features: { id: string; enabled: boolean }[];
  google_client_id: string;
  billing_available: boolean;
  billing_mode: string;
  signup_credits: number;
};
export type User = {
  id: string;
  name: string;
  email: string;
  role: string;
  theme: string;
  plan: string;
  balance: number;
  is_guest: boolean;
  unread: number;
  subscription: { end_at: string; reminders: boolean } | null;
};
export type Thread = {
  id: string;
  title: string;
  tool: string;
  saved: boolean;
  updated_at: string;
};
export type Msg = {
  id: number;
  role: string;
  content: string;
  file_id: string | null;
  file_name: string | null;
  mime: string | null;
};
export type Job = {
  id: string;
  thread_id: string;
  tool: string;
  quote: number;
  status: string;
  error: string | null;
};
export type Notice = {
  id: number;
  title: string;
  body: string;
  is_read: boolean;
  created_at: string;
};
export type Order = {
  id: string;
  name: string;
  amount_minor: number;
  currency: string;
  status: string;
  created_at: string;
};
export type Credit = { kind: string; delta: number; created_at: string };
export class ApiError extends Error {
  constructor(
    public status: number,
    msg: string,
  ) {
    super(msg);
  }
}
export async function api<T>(
  path: string,
  body?: unknown,
  key?: string,
): Promise<T> {
  const form = body instanceof FormData;
  const r = await fetch("/api" + path, {
    method: body === undefined ? "GET" : "POST",
    cache: "no-store",
    credentials: "same-origin",
    headers: {
      "X-RS-Client": "web",
      ...(!form && body !== undefined
        ? { "Content-Type": "application/json" }
        : {}),
      ...(key ? { "Idempotency-Key": key } : {}),
    },
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
  });
  let d;
  try {
    d = await r.json();
  } catch {
    throw new ApiError(
      r.status,
      "The gateway is unavailable. Please try again.",
    );
  }
  if (!r.ok)
    throw new ApiError(
      r.status,
      typeof d.detail === "string"
        ? d.detail
        : "Request failed. Please check your input.",
    );
  return d as T;
}
export const money = (v: number, c = "LKR") =>
  new Intl.NumberFormat("en", {
    style: "currency",
    currency: c,
    currencyDisplay: "code",
    minimumFractionDigits: v % 100 === 0 ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(v / 100);
export const date = (s: string) =>
  new Date(s).toLocaleDateString("en", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
export const err = (e: unknown) =>
  e instanceof Error ? e.message : "Something went wrong. Please try again.";
