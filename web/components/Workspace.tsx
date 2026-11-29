"use client";
import { useState, useEffect, useRef, useCallback, FormEvent } from "react";
import {
  Activity,
  ArrowDownToLine,
  ArrowRight,
  ArrowUp,
  ArrowUpRight,
  Bell,
  BookOpen,
  Bookmark,
  Boxes,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronsUpDown,
  CircleHelp,
  Coins,
  CornerDownLeft,
  Cpu,
  File,
  FileText,
  Grid2X2,
  History,
  Layers3,
  LayoutDashboard,
  Lightbulb,
  LoaderCircle,
  LogOut,
  Menu,
  MessageCircle,
  MessageSquare,
  Moon,
  PanelLeft,
  Paperclip,
  PenLine,
  Plus,
  Search,
  Settings2,
  ShieldCheck,
  Smartphone,
  Sparkles,
  SquarePen,
  Sun,
  Terminal,
  TriangleAlert,
  UserRound,
  X,
  Zap,
} from "lucide-react";
import {
  api,
  ApiError,
  Catalog,
  Credit,
  Job,
  Model,
  Msg,
  Notice,
  Order,
  Thread,
  Tool,
  User,
  tools,
  studio,
  date,
  money,
  err,
} from "./data";
import { Dialog } from "./Dialog";
import { AuthDialog } from "./AuthDialog";
type View =
  | "overview"
  | "tool"
  | "tools"
  | "history"
  | "saved"
  | "billing"
  | "settings"
  | "prompts";
const labels: Record<View, string> = {
  overview: "Overview",
  tool: "AI Chat",
  tools: "All tools",
  history: "History",
  saved: "Saved items",
  billing: "Credits & plans",
  settings: "Settings",
  prompts: "Prompt library",
};
const snippets = [
  {
    name: "Brainstorm ideas",
    icon: Lightbulb,
    text: "Brainstorm five original ideas for a short creative project and explain what makes each one interesting.",
    tool: "chat",
    cat: "Ideation",
  },
  {
    name: "Write a first draft",
    icon: PenLine,
    text: "Draft a concise project brief for a new creative studio website. Include the audience, goals, and deliverables.",
    tool: "document",
    cat: "Writing",
  },
  {
    name: "Explain some code",
    icon: Terminal,
    text: "Explain how async and await work in JavaScript, with a small example.",
    tool: "code",
    cat: "Development",
  },
  {
    name: "Summarize a document",
    icon: FileText,
    text: "Summarize the attached document in five bullet points and list the key decisions.",
    tool: "pdf",
    cat: "Analysis",
  },
];
function Logo() {
  return (
    <div className="brand">
      <img src="/mark.svg" alt="" />
      <b>
        RS <span>AI</span>
      </b>
    </div>
  );
}
function Kicker({ children }: { children: React.ReactNode }) {
  return (
    <div className="kicker">
      <i />
      {children}
    </div>
  );
}
const initials = (n: string) =>
  (
    n
      .trim()
      .split(/\s+/)
      .slice(0, 2)
      .map((x) => x[0])
      .join("") || "G"
  ).toUpperCase();
function StudioCard({
  tool: t,
  index,
  go,
}: {
  tool: Tool;
  index: number;
  go: () => void;
}) {
  return (
    <button className={"studio-card " + t.color} onClick={go}>
      <div
        className="card-art"
        style={{ backgroundImage: `url(/studio/${t.id}.webp)` }}
      >
        <span className="index">0{index + 1}</span>
      </div>
      <div className="card-foot">
        <div>
          <h3>{t.name}</h3>
          <p>{t.short}</p>
        </div>
        <ArrowUpRight size={17} />
      </div>
    </button>
  );
}
export default function Workspace() {
  const [view, setView] = useState<View>("overview"),
    [toolId, setTool] = useState("chat"),
    [catalog, setCatalog] = useState<Catalog | null>(null),
    [user, setUser] = useState<User | null>(null),
    [history, setHistory] = useState<Thread[]>([]),
    [messages, setMessages] = useState<Msg[]>([]),
    [thread, setThread] = useState(""),
    [title, setTitle] = useState("");
  const [dialog, setDialog] = useState(""),
    [drawer, setDrawer] = useState(false),
    [online, setOnline] = useState(false),
    [theme, setTheme] = useState("dark"),
    [prompt, setPrompt] = useState(""),
    [model, setModel] = useState(""),
    [attachment, setAttachment] = useState<{ id: string; name: string } | null>(
      null,
    ),
    [busy, setBusy] = useState(false),
    [job, setJob] = useState<Job | null>(null),
    [problem, setProblem] = useState(""),
    [toast, setToast] = useState(""),
    [search, setSearch] = useState(""),
    [filter, setFilter] = useState("All"),
    [notices, setNotices] = useState<Notice[]>([]),
    [period, setPeriod] = useState("month"),
    [orders, setOrders] = useState<Order[]>([]),
    [credits, setCredits] = useState<Credit[]>([]);
  const input = useRef<HTMLTextAreaElement>(null),
    fileInput = useRef<HTMLInputElement>(null),
    liveThread = useRef(""),
    bottom = useRef<HTMLDivElement>(null),
    retryKey = useRef<{ payload: string; key: string } | null>(null);
  liveThread.current = thread;
  const tool = tools.find((t) => t.id === toolId) || tools[0];
  const currentTool = view === "overview" ? tools[0] : tool;
  const applicable =
    catalog?.models.filter((m) => m.tools.includes(currentTool.id)) || [];
  const available = applicable.filter(
    (m) =>
      (m.available_tools ?? (m.configured ? m.tools : [])).includes(
        currentTool.id,
      ) &&
      (!m.premium || !!user?.subscription),
  );
  const enabled =
    catalog?.features.find((f) => f.id === currentTool.id)?.enabled !== false;
  const chosen = applicable.find((m) => m.id === model) || available[0];
  const pending = busy || !!job;
  const setMode = useCallback((v: string) => {
    setTheme(v);
    document.documentElement.dataset.theme = v;
    try {
      localStorage.setItem("rs-theme", v);
    } catch {}
  }, []);
  const refresh = useCallback(async () => {
    try {
      const u = await api<User>("/me");
      setUser(u);
      setMode(u.theme);
      setHistory(await api<Thread[]>("/threads"));
      return u;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        setUser(null);
        setHistory([]);
        return null;
      }
      throw e;
    }
  }, [setMode]);
  const loadCatalog = useCallback(async () => {
    try {
      setCatalog(await api<Catalog>("/catalog"));
      setOnline(true);
    } catch {
      setOnline(false);
    }
  }, []);
  useEffect(() => {
    try {
      setMode(localStorage.getItem("rs-theme") === "light" ? "light" : "dark");
    } catch {}
    void loadCatalog();
    void refresh().catch((e) => setToast(err(e)));
    const onpop = () => {
      const q = new URLSearchParams(window.location.search);
      const v = q.get("view");
      setView(v && v in labels ? (v as View) : "overview");
      setTool(
        tools.some((t) => t.id === q.get("tool")) ? q.get("tool")! : "chat",
      );
      setThread("");
      setMessages([]);
      setProblem("");
      setDrawer(false);
    };
    onpop();
    window.addEventListener("popstate", onpop);
    const key = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearch("");
        setDialog((d) => (d === "search" ? "" : "search"));
      }
      if (e.key === "Escape") setDrawer(false);
    };
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("popstate", onpop);
      window.removeEventListener("keydown", key);
    };
  }, [loadCatalog, refresh, setMode]);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(""), 4800);
    return () => clearTimeout(t);
  }, [toast]);
  useEffect(() => {
    if (view === "billing" && user) {
      void Promise.all([
        api<Order[]>("/billing/orders"),
        api<{ events: Credit[] }>("/billing/credits"),
      ])
        .then(([o, c]) => {
          setOrders(o);
          setCredits(c.events);
        })
        .catch((e) => setToast(err(e)));
    }
  }, [view, user?.id, user?.balance]);
  useEffect(() => {
    if (dialog === "notices" && user)
      void api<Notice[]>("/notifications")
        .then(setNotices)
        .catch((e) => setToast(err(e)));
  }, [dialog, user]);
  function navigate(v: View, id = "chat") {
    setView(v);
    setTool(id);
    setProblem("");
    setThread("");
    setMessages([]);
    setTitle("");
    setModel("");
    setPrompt("");
    setAttachment(null);
    setSearch("");
    setFilter("All");
    setDrawer(false);
    setDialog("");
    const q =
      v === "overview"
        ? ""
        : `?view=${v}` + (v === "tool" ? `&tool=${id}` : "");
    window.history.pushState(null, "", window.location.pathname + q);
    window.scrollTo({ top: 0, behavior: "instant" });
  }
  function launch(id: string, text = "") {
    navigate("tool", id);
    setPrompt(text);
    setTimeout(() => input.current?.focus(), 80);
  }
  async function openThread(t: Thread) {
    try {
      const data = await api<Thread & { messages: Msg[]; jobs: Job[] }>(
        `/threads/${t.id}`,
      );
      navigate("tool", t.tool);
      setThread(t.id);
      setTitle(t.title);
      setMessages(data.messages);
      const j = data.jobs[0];
      if (j?.status === "failed") setProblem(j.error || "Generation failed.");
      if (j && ["running", "queued"].includes(j.status)) setJob(j);
    } catch (e) {
      setToast(err(e));
    }
  }
  async function toggleSaved(t: Thread) {
    try {
      await api(`/threads/${t.id}`, { saved: !t.saved });
      setHistory((h) =>
        h.map((r) => (r.id === t.id ? { ...r, saved: !r.saved } : r)),
      );
      setToast(t.saved ? "Removed from saved items" : "Conversation saved");
    } catch (e) {
      setToast(err(e));
    }
  }
  async function ensureSession() {
    if (user) return user;
    await api("/auth/guest", {});
    const u = await refresh();
    if (!u)
      throw new Error(
        "Your browser could not keep the session. Open the workspace in a new tab or allow its cookies.",
      );
    return u;
  }
  async function send(e?: FormEvent) {
    e?.preventDefault();
    if (pending) return;
    if (!prompt.trim()) {
      input.current?.focus();
      return;
    }
    if (!online) {
      setProblem("The gateway is offline. Reconnect and try again.");
      return;
    }
    if (!enabled || !available.length) {
      setDialog("models");
      return;
    }
    setBusy(true);
    setProblem("");
    try {
      await ensureSession();
      const payload = {
        tool: currentTool.id,
        prompt: prompt.trim(),
        model_id: model || null,
        thread_id: thread || null,
        attachment_id: attachment?.id || null,
      };
      const serialized = JSON.stringify(payload);
      if (retryKey.current?.payload !== serialized)
        retryKey.current = { payload: serialized, key: crypto.randomUUID() };
      const j = await api<Job>("/jobs", payload, retryKey.current.key);
      retryKey.current = null;
      const text = prompt.trim();
      if (view === "overview") {
        navigate("tool", "chat");
      }
      setThread(j.thread_id);
      if (!thread) setTitle(text.slice(0, 80));
      setMessages((m) => [
        ...m,
        {
          id: Date.now(),
          role: "user",
          content: text,
          file_id: null,
          file_name: null,
          mime: null,
        },
      ]);
      setPrompt("");
      setAttachment(null);
      setJob(j);
    } catch (e) {
      setProblem(err(e));
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    if (!job?.id) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    let failures = 0;
    const poll = async () => {
      try {
        const j = await api<Job>(`/jobs/${job.id}`);
        if (cancelled) return;
        if (j.status === "succeeded" || j.status === "failed") {
          if (liveThread.current === j.thread_id) {
            const d = await api<{ messages: Msg[] }>(`/threads/${j.thread_id}`);
            if (cancelled) return;
            setMessages(d.messages);
            setProblem(j.error || "");
          }
          setJob(null);
          void refresh();
          return;
        }
        setJob(j);
        failures = 0;
        timer = setTimeout(poll, 1300);
      } catch (e) {
        if (cancelled) return;
        if (++failures >= 3) {
          setJob(null);
          setProblem(
            "Connection interrupted. Open this conversation in History to check its result.",
          );
        } else timer = setTimeout(poll, 2400);
      }
    };
    timer = setTimeout(poll, 500);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [job?.id, refresh]);
  async function upload(f: globalThis.File) {
    try {
      if (f.size > 8 * 1024 * 1024)
        throw new Error("Files must be under 8 MB.");
      setBusy(true);
      await ensureSession();
      const form = new FormData();
      form.append("file", f);
      const a = await api<{ id: string; name: string }>("/files", form);
      setAttachment(a);
      setToast("Attachment added");
    } catch (e) {
      setProblem(err(e));
    } finally {
      setBusy(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }
  async function changeTheme() {
    const next = theme === "dark" ? "light" : "dark";
    try {
      if (user) await api("/me/preferences", { theme: next });
      setMode(next);
    } catch (e) {
      setToast(err(e));
    }
  }
  function chooseAuth(register = false) {
    setDialog(register ? "register" : "auth");
    setDrawer(false);
  }
  function goSearch() {
    setSearch("");
    setDialog("search");
  }
  function snippet(s: (typeof snippets)[number], quick = false) {
    if (quick && s.tool === "chat") {
      setPrompt(s.text);
      input.current?.focus();
    } else launch(s.tool, s.text);
  }
  async function buy(id: string) {
    if (!user || user.is_guest) {
      chooseAuth(true);
      return;
    }
    try {
      setBusy(true);
      const o = await api<{ checkout_path: string }>(
        "/billing/orders",
        { plan_id: id },
        crypto.randomUUID(),
      );
      location.assign(o.checkout_path);
    } catch (e) {
      setToast(err(e));
    } finally {
      setBusy(false);
    }
  }
  const navItem = (
    v: View,
    label: string,
    Icon: typeof LayoutDashboard,
    id = "",
    colored = "",
  ) => (
    <button
      key={label}
      className={
        "nav-item " +
        (view === v && (v !== "tool" || toolId === id) ? "active" : "")
      }
      onClick={() => (v === "tool" ? launch(id) : navigate(v))}
    >
      <Icon size={17} className={colored} />
      <span>{label}</span>
      {view === v && v === "overview" && <i className="nav-dot" />}
    </button>
  );
  const composer = (compact = false) => (
    <>
      <form className={"composer " + (compact ? "quick" : "")} onSubmit={send}>
        <div className="prompt-input">
          <Sparkles size={21} />
          <textarea
            aria-label="Your prompt"
            placeholder={compact ? "Ask RS AI anything…" : currentTool.prompt}
            ref={input}
            value={prompt}
            maxLength={12000}
            rows={compact ? 1 : 2}
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                void send();
              }
            }}
          />
        </div>
        {attachment && (
          <button
            type="button"
            className="attachment"
            onClick={() => setAttachment(null)}
          >
            <File size={13} />
            {attachment.name}
            <X size={13} />
          </button>
        )}
        <div className="composer-foot">
          <div className="compose-tools">
            <button
              disabled={pending}
              type="button"
              className="attach-btn"
              title="Attach a file"
              onClick={() => fileInput.current?.click()}
            >
              <Paperclip size={16} />
              <span>Attach</span>
            </button>
            <i />
            <label className="model-choose" title="Select a model">
              <Layers3 size={15} />
              <select
                aria-label="AI model"
                value={model}
                onChange={(e) => setModel(e.target.value)}
              >
                <option value="">Auto model</option>
                {applicable.map((m) => (
                  <option
                    disabled={
                      !m.configured || (m.premium && !user?.subscription)
                    }
                    value={m.id}
                    key={m.id}
                  >
                    {m.name} · {m.credits} cr
                    {!m.configured
                      ? " · Setup required"
                      : m.premium
                        ? " · Paid"
                        : ""}
                  </option>
                ))}
              </select>
              <ChevronDown size={12} />
            </label>
          </div>
          <div className="send-tools">
            <span>
              <CornerDownLeft size={11} /> to send
            </span>
            <button
              type="submit"
              aria-label="Send prompt"
              className="send"
              disabled={pending}
            >
              {pending ? (
                <LoaderCircle className="spin" size={18} />
              ) : (
                <ArrowUp size={19} />
              )}
            </button>
          </div>
        </div>
      </form>
      <input
        hidden
        ref={fileInput}
        type="file"
        accept=".pdf,.txt,.md,.csv,.json,.js,.ts,.py,.jpg,.jpeg,.png,.webp,.wav,.mp3"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) void upload(f);
        }}
      />
      {problem && (
        <div className="alert" role="alert">
          <TriangleAlert size={16} />
          {problem}
        </div>
      )}
    </>
  );
  const threadList = (list: Thread[]) =>
    list.length ? (
      <div className="rows">
        {list.map((t) => {
          const T = tools.find((x) => x.id === t.tool) || tools[0];
          return (
            <div className="activity-row" key={t.id}>
              <button className="row-go" onClick={() => openThread(t)}>
                <span className={"tile-icon " + T.color}>
                  <T.icon size={18} />
                </span>
                <span>
                  <strong>{t.title}</strong>
                  <small>
                    {T.name} · {date(t.updated_at)}
                  </small>
                </span>
              </button>
              <button
                className={"icon-btn " + (t.saved ? "accent" : "")}
                aria-label={
                  t.saved ? "Unsave conversation" : "Save conversation"
                }
                onClick={() => toggleSaved(t)}
              >
                <Bookmark size={16} fill={t.saved ? "currentColor" : "none"} />
              </button>
            </div>
          );
        })}
      </div>
    ) : (
      <div className="empty">
        <span className="empty-icon">
          <MessageSquare size={22} />
        </span>
        <div>
          <b>{view === "saved" ? "No saved items yet" : "A fresh workspace"}</b>
          <p>
            {view === "saved"
              ? "Bookmark a conversation in History to keep it here."
              : "Your conversations and creations will appear here."}
          </p>
        </div>
      </div>
    );
  return (
    <div className="shell">
      {drawer && (
        <button
          onClick={() => setDrawer(false)}
          className="scrim"
          aria-label="Close navigation"
        />
      )}
      <aside className={"sidebar " + (drawer ? "open" : "")}>
        <a href="/" className="brand-link" aria-label="RS AI overview">
          <Logo />
          <span className="brand-tag">STUDIO</span>
        </a>
        <button className="new-chat" onClick={() => launch("chat")}>
          <Plus size={17} />
          New chat
          <SquarePen size={15} />
        </button>
        <nav>
          <div className="nav-label">Workspace</div>
          {navItem("overview", "Overview", LayoutDashboard)}
          {navItem("tool", "AI Chat", MessageSquare, "chat")}
          {navItem("history", "History", History)}
          {navItem("saved", "Saved items", Bookmark)}
          <div className="nav-label spaced">Creative studio</div>
          {studio.map((t) =>
            navItem("tool", t.name, t.icon, t.id, "nav-" + t.color),
          )}
          {navItem("tools", "All tools", Grid2X2)}
          <div className="nav-rule" />
          {navItem("billing", "Credits & plans", Coins)}
          {navItem("settings", "Settings", Settings2)}
        </nav>
        <div className="side-bottom">
          <div className="credit-widget">
            <div className="credit-cap">
              <span>
                <Zap size={14} />{" "}
                {user ? "Workspace credits" : "Starter credits"}
              </span>
              <small>{user?.subscription ? "PAID" : "FREE"}</small>
            </div>
            <strong>
              {user
                ? user.balance.toLocaleString()
                : (catalog?.signup_credits ?? "—")}{" "}
              <em>credits</em>
            </strong>
            <button
              onClick={() =>
                user && !user.is_guest ? navigate("billing") : chooseAuth(true)
              }
            >
              {user && !user.is_guest
                ? "Manage credits"
                : "Claim your free credits"}
              <ArrowRight size={13} />
            </button>
          </div>
          <button
            className="account"
            onClick={() =>
              user && !user.is_guest ? navigate("settings") : chooseAuth()
            }
          >
            <span className="avatar">
              {user && !user.is_guest ? (
                initials(user.name)
              ) : (
                <UserRound size={17} />
              )}
            </span>
            <span>
              <b>{user?.name || "Guest workspace"}</b>
              <small>
                {user && !user.is_guest
                  ? "Personal account"
                  : "Sign in to sync"}
              </small>
            </span>
            <ChevronsUpDown size={14} />
          </button>
        </div>
      </aside>
      <main className="main">
        <header className="topbar">
          <div className="crumb">
            <button
              aria-label="Open navigation"
              className="icon-btn mobile-menu"
              onClick={() => setDrawer(true)}
            >
              <Menu size={20} />
            </button>
            <PanelLeft size={16} className="desktop-only" />
            <span className="crumb-line" />
            <span>Workspace</span>
            <ChevronRight size={12} />
            <strong>{view === "tool" ? tool.name : labels[view]}</strong>
          </div>
          <div className="header-actions">
            <button className="search-top" onClick={goSearch}>
              <Search size={14} />
              <span>Search</span>
              <kbd>⌘ K</kbd>
            </button>
            <button
              onClick={() => setDialog("models")}
              className={"online " + (online ? "" : "offline")}
            >
              <i />
              {online ? "Gateway online" : "Connecting"}
            </button>
            <i className="vline" />
            <button
              className="icon-btn notify"
              aria-label="Notifications"
              onClick={() => setDialog("notices")}
            >
              <Bell size={17} />
              {!!user?.unread && <i />}
            </button>
            <button
              aria-label="Account"
              onClick={() =>
                user && !user.is_guest ? navigate("settings") : chooseAuth()
              }
              className="avatar small"
            >
              {user && !user.is_guest ? (
                initials(user.name)
              ) : (
                <UserRound size={16} />
              )}
            </button>
          </div>
        </header>
        <div className="content">
          {view === "overview" && (
            <>
              <section className="hero">
                <div className="hero-art" />
                <div className="hero-copy">
                  <div className="hero-tag">
                    <span className="foursquare">✦</span> INTELLIGENCE WORKSPACE
                  </div>
                  <h1>
                    Beyond <em>Intelligence.</em>
                  </h1>
                  <p>Your unified space to think, create, and build with AI.</p>
                  <button className="hero-cta" onClick={() => launch("chat")}>
                    <MessageCircle size={14} /> Start a conversation{" "}
                    <ArrowUpRight size={14} />
                  </button>
                </div>
                <span className="hero-caption">
                  <i /> FIG. 01 &nbsp; / &nbsp; ORBITAL CORE
                </span>
              </section>
              <section className="quick-section">
                {composer(true)}
                <div className="suggestions">
                  <span>Try a prompt</span>
                  {snippets.slice(0, 3).map((s) => (
                    <button key={s.name} onClick={() => snippet(s, true)}>
                      <s.icon size={13} />
                      {s.name}
                    </button>
                  ))}
                </div>
              </section>
              <section className="studio-section">
                <div className="section-head">
                  <div>
                    <Kicker>TOOL DIRECTORY</Kicker>
                    <h2>Creative studio</h2>
                  </div>
                  <button
                    className="view-link"
                    onClick={() => navigate("tools")}
                  >
                    View all tools <ArrowUpRight size={15} />
                  </button>
                </div>
                <div className="studio-grid">
                  {studio.map((t, i) => (
                    <StudioCard
                      tool={t}
                      index={i}
                      key={t.id}
                      go={() => launch(t.id)}
                    />
                  ))}
                </div>
              </section>
              <section className="recent-section">
                <div className="section-head">
                  <div>
                    <Kicker>YOUR WORKSPACE</Kicker>
                    <h2>Recent activity</h2>
                  </div>
                  <button
                    className="view-link"
                    onClick={() => navigate("history")}
                  >
                    View history <ArrowRight size={14} />
                  </button>
                </div>
                {threadList(history.slice(0, 4))}
              </section>
            </>
          )}
          {view === "tool" && (
            <>
              <div className="page-heading">
                <Kicker>INTELLIGENCE SUITE / {tool.group.toUpperCase()}</Kicker>
                <h1>
                  <span className={"title-icon " + tool.color}>
                    <tool.icon size={26} />
                  </span>
                  {tool.name}
                </h1>
                <p>{tool.desc}</p>
              </div>
              <div className="tool-toolbar">
                <span className="pill">
                  <i className={available.length ? "live-dot" : "idle-dot"} />
                  {available.length
                    ? `${available.length} available model${available.length > 1 ? "s" : ""}`
                    : "Provider setup required"}
                </span>
                <button
                  className="text-btn"
                  onClick={() => setDialog("models")}
                >
                  <Cpu size={14} />
                  Model directory
                </button>
              </div>
              {(!enabled || !available.length) && (
                <div className="provider-note">
                  <Boxes size={22} />
                  <div>
                    <b>
                      {!enabled
                        ? "This feature has been disabled"
                        : "This studio needs a provider"}
                    </b>
                    <p>
                      {!enabled
                        ? "An administrator can enable it in the console."
                        : `A compatible ${tool.id === "research" || tool.id === "search" ? "search index" : "model server"} and the required plan access are needed. No credits are charged for unavailable operations.`}
                    </p>
                  </div>
                </div>
              )}
              {messages.length > 0 ? (
                <div className="conversation">
                  <div className="conv-heading">
                    <b>{title}</b>
                    {history.find((t) => t.id === thread) && (
                      <button
                        className="icon-btn"
                        aria-label="Bookmark conversation"
                        onClick={() =>
                          toggleSaved(history.find((t) => t.id === thread)!)
                        }
                      >
                        <Bookmark size={16} />
                      </button>
                    )}
                  </div>
                  {messages.map((m, i) => (
                    <article
                      className={"message " + m.role}
                      key={m.id + "-" + i}
                    >
                      <span className="msg-mark">
                        {m.role === "assistant" ? (
                          <img src="/mark.svg" alt="" />
                        ) : (
                          <UserRound size={15} />
                        )}
                      </span>
                      <div>
                        <small>
                          {m.role === "assistant" ? "RS AI" : "YOU"}
                        </small>
                        <div className="message-text">{m.content}</div>
                        {m.file_id && (
                          <>
                            <Media id={m.file_id} mime={m.mime || ""} />
                            <a
                              className="btn"
                              href={"/api/files/" + m.file_id}
                              download
                            >
                              <ArrowDownToLine size={15} /> {m.file_name}
                            </a>
                          </>
                        )}
                      </div>
                    </article>
                  ))}
                  <div ref={bottom} />
                </div>
              ) : (
                <div className="tool-intro">
                  <div className={"intro-orb " + tool.color}>
                    <tool.icon size={34} />
                  </div>
                  <h2>
                    {tool.id === "chat"
                      ? "Where should we begin?"
                      : `Create with ${tool.name}`}
                  </h2>
                  <p>
                    {tool.id === "chat"
                      ? "Bring a question, a rough idea, or a problem to solve."
                      : tool.prompt}
                  </p>
                </div>
              )}
              {job && (
                <div className="job-line">
                  <LoaderCircle className="spin" size={16} />
                  {job.status === "queued"
                    ? "In the generation queue"
                    : "Working on your request"}{" "}
                  · {job.quote} credits reserved
                </div>
              )}
              {composer()}
              <div className="composer-note">
                <ShieldCheck size={13} />
                {chosen
                  ? `${chosen.credits} credit${chosen.credits !== 1 ? "s" : ""} per successful request. `
                  : ""}
                Failed requests release reserved credits.
              </div>
            </>
          )}
          {view === "tools" && (
            <>
              <div className="page-heading">
                <Kicker>TOOL DIRECTORY</Kicker>
                <h1>All tools</h1>
                <p>
                  Choose a studio, assistant, or research tool for your next
                  project.
                </p>
              </div>
              <div className="filters">
                {[
                  "All",
                  "Creative",
                  "Productivity",
                  "Development",
                  "Research",
                ].map((x) => (
                  <button
                    className={filter === x ? "selected" : ""}
                    onClick={() => setFilter(x)}
                    key={x}
                  >
                    {x}
                  </button>
                ))}
              </div>
              <div className="directory">
                {tools
                  .filter((t) => filter === "All" || t.group === filter)
                  .map((t) => (
                    <button key={t.id} onClick={() => launch(t.id)}>
                      <span className={"tile-icon " + t.color}>
                        <t.icon size={20} />
                      </span>
                      <h3>{t.name}</h3>
                      <p>{t.desc}</p>
                      <span className="tool-status">
                        {catalog?.models.some((m) =>
                          (
                            m.available_tools ?? (m.configured ? m.tools : [])
                          ).includes(t.id),
                        )
                          ? "Connected model"
                          : "Provider required"}{" "}
                        <ArrowUpRight size={14} />
                      </span>
                    </button>
                  ))}
              </div>
            </>
          )}
          {(view === "history" || view === "saved") && (
            <>
              <div className="page-heading">
                <Kicker>YOUR WORKSPACE</Kicker>
                <h1>{labels[view]}</h1>
                <p>
                  {view === "saved"
                    ? "The conversations you have bookmarked."
                    : "Pick up a conversation across web and Android."}
                </p>
              </div>
              <label className="search-field">
                <Search size={16} />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Find a conversation…"
                />
              </label>
              {threadList(
                history.filter(
                  (t) =>
                    (view !== "saved" || t.saved) &&
                    t.title.toLowerCase().includes(search.toLowerCase()),
                ),
              )}
            </>
          )}
          {view === "billing" && (
            <>
              <div className="page-heading">
                <Kicker>ACCOUNT / BILLING</Kicker>
                <h1>Credits & plans</h1>
                <p>
                  Prepaid access with clear pricing. All packages are managed by
                  your workspace.
                </p>
              </div>
              <div className="stat-strip">
                <div>
                  <small>AVAILABLE CREDITS</small>
                  <b>{user?.balance ?? "—"}</b>
                </div>
                <div>
                  <small>CURRENT PLAN</small>
                  <b>{user?.plan || "Guest workspace"}</b>
                </div>
                <div>
                  <small>CHECKOUT</small>
                  <b>
                    {catalog?.billing_available
                      ? catalog.billing_mode === "live"
                        ? "Live"
                        : "Sandbox"
                      : "Not configured"}
                  </b>
                </div>
              </div>
              <div className="section-head">
                <h2>Workspace packages</h2>
                <div className="filters tight">
                  {[
                    ["month", "Monthly"],
                    ["year", "Yearly"],
                    ["pack", "Packs"],
                  ].map(([v, n]) => (
                    <button
                      key={v}
                      className={period === v ? "selected" : ""}
                      onClick={() => setPeriod(v)}
                    >
                      {n}
                    </button>
                  ))}
                </div>
              </div>
              {!catalog?.billing_available && (
                <div className="provider-note">
                  <ShieldCheck size={19} />
                  <p>
                    Checkout stays off until a PayHere merchant and secure
                    callback URL are configured. No card details are collected
                    here.
                  </p>
                </div>
              )}
              <div className="plans">
                {catalog?.plans
                  .filter((p) => p.interval === period)
                  .map((p) => (
                    <div className="plan" key={p.id}>
                      <Coins size={20} />
                      <h3>{p.name}</h3>
                      <b>{money(p.price_minor, p.currency)}</b>
                      <p>
                        {p.credits.toLocaleString()} credits ·{" "}
                        {p.months
                          ? `${p.months} month${p.months !== 1 ? "s" : ""}`
                          : "One-time pack"}
                      </p>
                      <small>{p.daily_limit} operations / day</small>
                      <button
                        className="btn"
                        disabled={busy || !catalog.billing_available}
                        onClick={() => buy(p.id)}
                      >
                        {catalog.billing_available
                          ? "Continue to checkout"
                          : "Checkout unavailable"}
                        <ArrowRight size={14} />
                      </button>
                    </div>
                  ))}
              </div>
              {user?.subscription && (
                <div className="provider-note">
                  <p>
                    Paid term ends {date(user.subscription.end_at)}. Renewal is
                    manual.
                  </p>
                  <button
                    className="btn"
                    disabled={!user.subscription.reminders}
                    onClick={async () => {
                      try {
                        await api("/billing/subscriptions/cancel", {});
                        await refresh();
                        setToast(
                          "Renewal reminders cancelled. Paid access remains active.",
                        );
                      } catch (e) {
                        setToast(err(e));
                      }
                    }}
                  >
                    Cancel renewal reminders
                  </button>
                </div>
              )}
              <div className="two-cols">
                <div className="panel">
                  <h3>Credit activity</h3>
                  {credits.length ? (
                    credits.map((c, i) => (
                      <div className="data-line" key={i}>
                        <span>
                          {c.kind}
                          <small>{date(c.created_at)}</small>
                        </span>
                        <b>
                          {c.delta > 0 ? "+" : ""}
                          {c.delta}
                        </b>
                      </div>
                    ))
                  ) : (
                    <p className="muted">No credit movements yet.</p>
                  )}
                </div>
                <div className="panel">
                  <h3>Payment history</h3>
                  {orders.length ? (
                    orders.map((o) => (
                      <div className="data-line" key={o.id}>
                        <span>
                          {o.name}
                          <small>
                            {o.status} · {date(o.created_at)}
                          </small>
                        </span>
                        <b>{money(o.amount_minor, o.currency)}</b>
                      </div>
                    ))
                  ) : (
                    <p className="muted">No payments yet.</p>
                  )}
                </div>
              </div>
            </>
          )}
          {view === "settings" && (
            <>
              <div className="page-heading">
                <Kicker>WORKSPACE PREFERENCES</Kicker>
                <h1>Settings</h1>
                <p>Manage your identity, appearance, and connected devices.</p>
              </div>
              <div className="panel">
                <h3>Account</h3>
                {user && !user.is_guest ? (
                  <form
                    className="form-stack"
                    onSubmit={async (e) => {
                      e.preventDefault();
                      try {
                        await api("/me/preferences", {
                          name: new FormData(e.currentTarget).get("name"),
                        });
                        await refresh();
                        setToast("Profile updated");
                      } catch (e) {
                        setToast(err(e));
                      }
                    }}
                  >
                    <label>
                      Display name
                      <input
                        name="name"
                        key={user.name}
                        defaultValue={user.name}
                        required
                        maxLength={70}
                      />
                    </label>
                    <p>{user.email}</p>
                    <button className="btn">Save profile</button>
                  </form>
                ) : (
                  <div className="setting-row">
                    <span>Create an account to sync your devices.</span>
                    <button className="btn" onClick={() => chooseAuth(true)}>
                      Create account
                    </button>
                  </div>
                )}
              </div>
              <div className="panel">
                <div className="setting-row">
                  <span>
                    <Sun size={19} /> Appearance
                  </span>
                  <button className="btn" onClick={changeTheme}>
                    {theme === "dark" ? <Moon size={15} /> : <Sun size={15} />}{" "}
                    {theme === "dark" ? "Dark" : "Light"} · Switch
                  </button>
                </div>
                <div className="setting-row">
                  <span>
                    <Smartphone size={19} /> Android connection
                  </span>
                  <button className="btn" onClick={() => setDialog("android")}>
                    Connect a device <ArrowUpRight size={14} />
                  </button>
                </div>
                <div className="setting-row">
                  <span>
                    <Cpu size={19} /> Model routing
                  </span>
                  <button className="btn" onClick={() => setDialog("models")}>
                    View models
                  </button>
                </div>
                {user?.role === "admin" && (
                  <a className="setting-row" href="/admin">
                    <span>
                      <ShieldCheck size={19} />
                      Administrator console
                    </span>
                    <ArrowRight size={16} />
                  </a>
                )}
                {user && (
                  <div className="setting-row">
                    <span>
                      <ShieldCheck size={18} /> Privacy controls
                    </span>
                    <button className="btn" onClick={() => setDialog("erase")}>
                      Delete my workspace
                    </button>
                  </div>
                )}
                {user && (
                  <button
                    className="text-btn"
                    onClick={async () => {
                      try {
                        await api("/auth/logout", {});
                        setUser(null);
                        setHistory([]);
                        setOrders([]);
                        setCredits([]);
                        setNotices([]);
                        setJob(null);
                        navigate("overview");
                        setToast("Signed out");
                      } catch (e) {
                        setToast(err(e));
                      }
                    }}
                  >
                    <LogOut size={15} />
                    Sign out
                  </button>
                )}
              </div>
            </>
          )}
          {view === "prompts" && (
            <>
              <div className="page-heading">
                <Kicker>GET STARTED</Kicker>
                <h1>Prompt library</h1>
              </div>
              <div className="directory">
                {snippets.map((s) => (
                  <button key={s.name} onClick={() => snippet(s)}>
                    <s.icon size={20} />
                    <h3>{s.name}</h3>
                    <p>{s.text}</p>
                  </button>
                ))}
              </div>
            </>
          )}
          <footer className="page-footer">
            <span>
              <span className="tiny-mark">✦</span> RS AI <i>/</i> Beyond
              Intelligence.
            </span>
            <button onClick={() => setDialog("about")}>
              <CircleHelp size={13} /> Workspace guide
            </button>
          </footer>
        </div>
      </main>
      {(dialog === "auth" || dialog === "register") && (
        <AuthDialog
          initial={dialog === "register"}
          google={catalog?.google_client_id}
          onClose={() => setDialog("")}
          after={async () => {
            const u = await refresh();
            if (u?.id !== user?.id) {
              setJob(null);
              setMessages([]);
              setThread("");
              setAttachment(null);
              setOrders([]);
              setCredits([]);
              setNotices([]);
            }
            setDialog("");
            setToast("Welcome to your workspace");
          }}
        />
      )}
      {dialog === "models" && (
        <Dialog
          title="Model directory"
          kicker="INTELLIGENCE GATEWAY"
          onClose={() => setDialog("")}
          wide
        >
          <p className="muted">
            Auto routing uses the first eligible model in priority order, with a
            fallback for text requests. The quoted credit price never increases.
          </p>
          <div className="model-list">
            {catalog?.models.map((m) => (
              <div className="model-line" key={m.id}>
                <span
                  className={"tile-icon " + (m.configured ? "green" : "lilac")}
                >
                  <Cpu size={17} />
                </span>
                <div>
                  <b>{m.name}</b>
                  <small>
                    {m.provider} · {m.premium ? "Paid plan" : "Standard access"}{" "}
                    · {m.credits} cr
                  </small>
                </div>
                <span className={"mini-status " + (m.configured ? "good" : "")}>
                  {m.configured ? m.health : "Setup required"}
                </span>
              </div>
            ))}
          </div>
          <button
            className="btn"
            onClick={async () => {
              await loadCatalog();
              setToast("Model directory refreshed");
            }}
          >
            Refresh status
          </button>
        </Dialog>
      )}
      {dialog === "search" && (
        <Dialog
          title="Search workspace"
          kicker="COMMAND MENU"
          onClose={() => setDialog("")}
        >
          <label className="search-field">
            <Search size={16} />
            <input
              autoFocus
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Find a tool or conversation…"
            />
          </label>
          <div className="command-results">
            {tools
              .filter((t) =>
                [t.name, t.id, t.group, t.desc]
                  .join(" ")
                  .toLowerCase()
                  .includes(search.toLowerCase()),
              )
              .map((t) => (
                <button key={t.id} onClick={() => launch(t.id)}>
                  <t.icon size={16} />
                  {t.name}
                  <span>{t.group}</span>
                </button>
              ))}
            {history
              .filter((t) =>
                t.title.toLowerCase().includes(search.toLowerCase()),
              )
              .map((t) => (
                <button key={t.id} onClick={() => openThread(t)}>
                  <MessageSquare size={15} />
                  {t.title}
                </button>
              ))}
            {!tools.some((t) =>
              [t.name, t.id, t.group, t.desc]
                .join(" ")
                .toLowerCase()
                .includes(search.toLowerCase()),
            ) &&
              !history.some((t) =>
                t.title.toLowerCase().includes(search.toLowerCase()),
              ) && (
                <p className="muted">
                  No matches. Try a tool name or a conversation title.
                </p>
              )}
          </div>
        </Dialog>
      )}
      {dialog === "notices" && (
        <Dialog
          title="Notifications"
          kicker="WORKSPACE INBOX"
          onClose={() => setDialog("")}
        >
          {user && notices.length ? (
            notices.map((n) => (
              <div className="notice" key={n.id}>
                <Bell size={16} />
                <div>
                  <b>{n.title}</b>
                  <p>{n.body}</p>
                  <small>{date(n.created_at)}</small>
                </div>
                {!n.is_read && (
                  <button
                    className="icon-btn"
                    aria-label="Mark as read"
                    onClick={async () => {
                      try {
                        await api(`/notifications/${n.id}/read`, {});
                        await refresh();
                      } catch (e) {
                        setToast(err(e));
                      }
                    }}
                  >
                    <Check size={15} />
                  </button>
                )}
              </div>
            ))
          ) : (
            <div className="empty">
              <Bell size={23} />
              <div>
                <b>You’re all caught up</b>
                <p>Generation updates and billing notices appear here.</p>
              </div>
            </div>
          )}
        </Dialog>
      )}
      {(dialog === "about" || dialog === "android") && (
        <Dialog
          title={dialog === "about" ? "Workspace guide" : "Connect Android"}
          kicker="RS AI / FIELD GUIDE"
          onClose={() => setDialog("")}
        >
          {dialog === "about" ? (
            <>
              <p className="muted">
                Start with a prompt, choose a studio, or return to a saved
                conversation. Guest requests use a limited local-model trial;
                create an account to sync across devices.
              </p>
              <div className="guide-actions">
                <button className="btn" onClick={() => navigate("prompts")}>
                  <BookOpen size={15} />
                  Prompt library
                </button>
                <button className="btn" onClick={() => setDialog("models")}>
                  <Cpu size={15} />
                  Model directory
                </button>
                <button className="btn" onClick={() => setDialog("android")}>
                  <Smartphone size={15} />
                  Get the Android app
                </button>
              </div>
            </>
          ) : (
            <>
              <p className="muted">
                Install the signed preview APK from the project’s GitHub
                release. In Android Settings → Server address, enter this
                workspace’s HTTPS origin. Then sign in with the same account.
              </p>
              <code className="origin-code">
                {typeof location !== "undefined" ? location.origin : ""}
              </code>
              <div className="guide-actions">
                <a
                  className="primary"
                  target="_blank"
                  rel="noreferrer"
                  href="https://github.com/Rusindu12/1234/releases/tag/rs-ai-android-v1.0.0-preview.1"
                >
                  Android release <ArrowUpRight size={15} />
                </a>
                <a
                  className="btn"
                  href={
                    typeof location !== "undefined"
                      ? "rsai://connect?origin=" +
                        encodeURIComponent(location.origin)
                      : undefined
                  }
                >
                  <Smartphone size={15} />
                  Open in RS AI
                </a>
                <button
                  className="btn"
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(location.origin);
                      setToast("Server address copied");
                    } catch {
                      setToast("Select and copy the address above.");
                    }
                  }}
                >
                  Copy address
                </button>
              </div>
            </>
          )}
        </Dialog>
      )}
      {dialog === "erase" && (
        <Dialog
          title="Delete your workspace?"
          kicker="PRIVACY / IRREVERSIBLE"
          onClose={() => setDialog("")}
        >
          <p className="muted">
            This deletes your conversations, files, sign-in identity, and
            access. Required accounting and audit records retain only your
            internal account ID. Finish pending jobs and payments first.
          </p>
          <form
            className="form-stack"
            onSubmit={async (e) => {
              e.preventDefault();
              const body = Object.fromEntries(new FormData(e.currentTarget));
              try {
                await api("/me/delete", body);
                location.assign("/");
              } catch (e) {
                setProblem(err(e));
              }
            }}
          >
            <label>
              Type DELETE MY WORKSPACE
              <input
                required
                name="confirmation"
                pattern="DELETE MY WORKSPACE"
              />
            </label>
            <label>
              Current password (password accounts)
              <input
                name="password"
                type="password"
                autoComplete="current-password"
              />
            </label>
            {problem && <p className="error">{problem}</p>}
            <button className="btn">Permanently delete workspace</button>
          </form>
        </Dialog>
      )}
      {toast && (
        <div className="toast" role="status">
          <Activity size={15} />
          {toast}
          <button aria-label="Dismiss" onClick={() => setToast("")}>
            <X size={14} />
          </button>
        </div>
      )}
    </div>
  );
}
function Media({ id, mime }: { id: string; mime: string }) {
  const src = "/api/files/" + id;
  if (mime.startsWith("image/"))
    return <img className="result-image" src={src} alt="Generated image" />;
  if (mime.startsWith("video/"))
    return <video className="result-image" src={src} controls />;
  if (mime.startsWith("audio/")) return <audio src={src} controls />;
  return null;
}
