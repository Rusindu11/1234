"use client";
import { useCallback, useEffect, useState, FormEvent } from "react";
import {
  Activity,
  ArrowDownToLine,
  ArrowLeft,
  ChartNoAxesCombined,
  Check,
  ChevronLeft,
  ChevronRight,
  Cpu,
  CreditCard,
  Database,
  FileText,
  Layers3,
  LockKeyhole,
  Plus,
  RefreshCw,
  Save,
  Settings2,
  ShieldCheck,
  Users,
} from "lucide-react";
import { api, ApiError, date, err, money, User } from "./data";
import { Dialog } from "./Dialog";
import { AuthDialog } from "./AuthDialog";
type Row = Record<string, any>;
type Tab =
  | "Finance"
  | "Journal"
  | "Payments"
  | "Accounts"
  | "Model gateway"
  | "Packages"
  | "System";
type Edit = {
  type: "expense" | "plan" | "model" | "adjust" | "cost" | "settings";
  row: Row;
  id?: string;
};
type Spec = {
  key: string;
  label: string;
  kind?: "number" | "bool" | "list" | "select";
  options?: string[];
  optional?: boolean;
  min?: number;
  max?: number;
};
const tabs: [Tab, typeof Activity][] = [
  ["Finance", ChartNoAxesCombined],
  ["Journal", FileText],
  ["Payments", CreditCard],
  ["Accounts", Users],
  ["Model gateway", Cpu],
  ["Packages", Layers3],
  ["System", Activity],
];
const expenses = [
  "gpu",
  "hosting",
  "database",
  "storage",
  "gateway fees",
  "marketing",
  "ai provider",
  "other expense",
  "other income",
  "payable settlement",
];
const fields: Record<Edit["type"], Spec[]> = {
  expense: [
    {
      key: "category",
      label: "Posting category",
      kind: "select",
      options: expenses,
    },
    {
      key: "amount_minor",
      label: "Amount in minor units (100 = 1.00)",
      kind: "number",
      min: 1,
    },
    {
      key: "currency",
      label: "Currency",
      kind: "select",
      options: ["LKR", "USD"],
    },
    { key: "reference", label: "Invoice or settlement reference" },
    { key: "unpaid", label: "Unpaid provider invoice", kind: "bool" },
  ],
  plan: [
    { key: "id", label: "Unique package ID" },
    { key: "name", label: "Package name" },
    {
      key: "interval",
      label: "Billing period",
      kind: "select",
      options: ["month", "year", "pack"],
    },
    {
      key: "months",
      label: "Duration in months (0 for packs)",
      kind: "number",
      min: 0,
      max: 120,
    },
    {
      key: "price_minor",
      label: "Price in minor units",
      kind: "number",
      min: 1,
    },
    {
      key: "currency",
      label: "Currency",
      kind: "select",
      options: ["LKR", "USD"],
    },
    { key: "credits", label: "Included credits", kind: "number", min: 1 },
    {
      key: "daily_limit",
      label: "Daily request limit",
      kind: "number",
      min: 1,
    },
    { key: "discount", label: "Discount (%)", kind: "number", min: 0, max: 95 },
    {
      key: "models",
      label: "Allowed model IDs (comma-separated; empty = all)",
      kind: "list",
      optional: true,
    },
    {
      key: "tools",
      label: "Allowed feature IDs (empty = all)",
      kind: "list",
      optional: true,
    },
    { key: "enabled", label: "Available for purchase", kind: "bool" },
  ],
  model: [
    { key: "id", label: "Unique model ID" },
    { key: "name", label: "Display name" },
    {
      key: "provider",
      label: "Provider connection",
      kind: "select",
      options: ["ollama", "compatible", "openai", "search"],
    },
    { key: "engine", label: "Upstream model identifier" },
    {
      key: "tools",
      label: "Supported feature IDs (comma-separated)",
      kind: "list",
    },
    { key: "credits", label: "Credits per success", kind: "number", min: 0 },
    {
      key: "priority",
      label: "Routing priority (lower = earlier)",
      kind: "number",
      min: 0,
    },
    {
      key: "estimate_minor",
      label: "Estimated cost per request, minor units (blank = unknown)",
      kind: "number",
      min: 0,
      optional: true,
    },
    {
      key: "currency",
      label: "Cost currency",
      kind: "select",
      options: ["LKR", "USD"],
    },
    { key: "premium", label: "Require paid plan", kind: "bool" },
    { key: "enabled", label: "Enable model", kind: "bool" },
  ],
  adjust: [
    {
      key: "amount",
      label: "Credit change (negative to deduct)",
      kind: "number",
    },
    {
      key: "kind",
      label: "Credit source",
      kind: "select",
      options: ["bonus", "promotion", "adjustment"],
    },
    { key: "days", label: "Days until expiry", kind: "number", min: 1 },
    { key: "reason", label: "Audit reason (at least four characters)" },
  ],
  cost: [
    {
      key: "amount_minor",
      label: "Actual provider cost in minor units",
      kind: "number",
      min: 0,
    },
    { key: "reference", label: "Provider invoice reference" },
  ],
  settings: [
    {
      key: "signup_credits",
      label: "New account credits",
      kind: "number",
      min: 0,
    },
    {
      key: "free_daily_limit",
      label: "Free daily operations",
      kind: "number",
      min: 1,
    },
    {
      key: "free_expiry_days",
      label: "Welcome credit expiry (days)",
      kind: "number",
      min: 1,
    },
  ],
};
function Grid({
  rows,
  columns,
  actions,
}: {
  rows: Row[];
  columns: [string, string][];
  actions?: (r: Row) => React.ReactNode;
}) {
  return (
    <div className="table-scroll">
      <table className="table">
        <thead>
          <tr>
            {columns.map(([k, n]) => (
              <th key={k}>{n}</th>
            ))}
            {actions && <th>Actions</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.id || i}>
              {columns.map(([k]) => (
                <td key={k} title={String(r[k] ?? "")}>
                  {r[k] == null
                    ? "—"
                    : typeof r[k] === "boolean"
                      ? r[k]
                        ? "Yes"
                        : "No"
                      : k.includes("_at")
                        ? date(String(r[k]))
                        : k === "id" || k === "user_id"
                          ? String(r[k]).slice(0, 12)
                          : String(r[k])}
                </td>
              ))}
              {actions && (
                <td>
                  <div className="cell-actions">{actions(r)}</div>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && (
        <div className="table-empty">No records match this view.</div>
      )}
    </div>
  );
}
function Bars({
  rows,
  currency,
  label,
}: {
  rows: Row[];
  currency: string;
  label: string;
}) {
  const m = Math.max(
    1,
    ...rows.flatMap((r) => [Number(r.sales), Number(r.expenses)]),
  );
  return (
    <div className="panel">
      <h3>{label}</h3>
      <div className="chart-key">
        <i />
        Income <i />
        Expenses
      </div>
      {rows.length ? (
        <div className="bars">
          {rows.slice(-30).map((r, i) => (
            <div
              key={i}
              title={`${date(r.date)} · ${money(r.sales, currency)} income / ${money(r.expenses, currency)} expenses`}
            >
              <i
                style={{
                  height: Math.max(2, (Number(r.sales) * 100) / m) + "%",
                }}
              />
              <i
                style={{
                  height: Math.max(2, (Number(r.expenses) * 100) / m) + "%",
                }}
              />
            </div>
          ))}
        </div>
      ) : (
        <div className="chart-empty">
          Chart begins with the first posted entry.
        </div>
      )}
    </div>
  );
}
function FinanceCharts({ fin, c }: { fin: Row; c: string }) {
  const [metric, setMetric] = useState("Monthly profit");
  let data: { label: string; value: number }[] = [];
  if (metric === "Monthly profit" || metric === "Yearly profit")
    data = (metric === "Monthly profit" ? fin.monthly : fin.yearly).map(
      (r: Row) => ({
        label: String(r.date).slice(0, metric === "Monthly profit" ? 7 : 4),
        value: r.sales - r.refunds - r.expenses,
      }),
    );
  if (metric === "Plan revenue")
    data = fin.plans.map((r: Row) => ({
      label: r.plan_id,
      value: r.sales - r.refunds,
    }));
  if (metric === "Expense categories")
    data = fin.categories
      .filter((r: Row) => r.debit.startsWith("expense:"))
      .map((r: Row) => ({ label: r.category, value: r.amount_minor }));
  if (metric === "Provider costs" || metric === "Feature contribution") {
    const sums: Record<string, number> = {};
    for (const r of fin.by_service) {
      const label = metric === "Provider costs" ? r.provider : r.tool;
      if (
        (metric === "Provider costs" && r.actual_cost == null) ||
        (metric === "Feature contribution" && r.unreconciled)
      )
        continue;
      sums[label] =
        (sums[label] || 0) +
        (metric === "Provider costs"
          ? Number(r.actual_cost)
          : r.attributed_revenue - r.actual_cost);
    }
    data = Object.entries(sums).map(([label, value]) => ({ label, value }));
  }
  const max = Math.max(1, ...data.map((r) => Math.abs(r.value)));
  return (
    <div className="panel">
      <div className="section-head">
        <h3>Financial charts</h3>
        <select
          aria-label="Financial chart"
          value={metric}
          onChange={(e) => setMetric(e.target.value)}
        >
          {[
            "Monthly profit",
            "Yearly profit",
            "Plan revenue",
            "Expense categories",
            "Provider costs",
            "Feature contribution",
          ].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
      </div>
      {data.length ? (
        data.slice(-24).map((r, i) => (
          <div className="bar-row" key={i}>
            <small>{r.label}</small>
            <span>
              <i
                style={{
                  width: (Math.abs(r.value) * 100) / max + "%",
                  background: r.value < 0 ? "#cf8d80" : undefined,
                }}
              />
            </span>
            <b>{money(r.value, c)}</b>
          </div>
        ))
      ) : (
        <div className="table-empty">No posted data for this chart.</div>
      )}
      <p className="muted micro">
        Provider costs include reconciled amounts only. Feature contribution
        compares estimated allocated revenue with reconciled cost.
      </p>
    </div>
  );
}
export default function AdminConsole() {
  const [me, setMe] = useState<User | null>(null),
    [loading, setLoading] = useState(true),
    [signin, setSignin] = useState(false),
    [tab, setTab] = useState<Tab>("Finance"),
    [currency, setCurrency] = useState("LKR"),
    [period, setPeriod] = useState("month"),
    [q, setQ] = useState(""),
    [query, setQuery] = useState(""),
    [page, setPage] = useState(1),
    [status, setStatus] = useState(""),
    [sort, setSort] = useState("newest"),
    [fin, setFin] = useState<Row | null>(null),
    [config, setConfig] = useState<Row>({}),
    [sys, setSys] = useState<Row>({}),
    [rows, setRows] = useState<Row[]>([]),
    [edit, setEdit] = useState<Edit | null>(null),
    [error, setError] = useState(""),
    [info, setInfo] = useState(""),
    [saving, setSaving] = useState(false),
    [confirm, setConfirm] = useState<{
      title: string;
      message: string;
      fn: () => Promise<void>;
    } | null>(null);
  const [account, setAccount] = useState<Row | null>(null);
  async function review(r: Row) {
    try {
      setAccount({
        ...(await api<Row>("/admin/users/" + r.id + "/detail")),
        name: r.name,
        id: r.id,
      });
    } catch (e) {
      setError(err(e));
    }
  }
  const identity = useCallback(async () => {
    try {
      setMe(await api<User>("/me"));
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 401)) setError(err(e));
      setMe(null);
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => {
    void identity();
  }, [identity]);
  const params = new URLSearchParams({
    q: query,
    page: String(page),
    currency,
    sort,
    category: status,
  });
  const load = useCallback(async () => {
    if (me?.role !== "admin") return;
    setError("");
    try {
      if (tab === "Finance")
        setFin(await api<Row>("/admin/finance?currency=" + currency));
      else if (tab === "Journal")
        setRows(
          await api<Row[]>(
            "/admin/records?" +
              new URLSearchParams({
                currency,
                q: query,
                sort,
                page: String(page),
                category: status,
              }),
          ),
        );
      else if (tab === "Payments")
        setRows(
          await api<Row[]>(
            "/admin/payments?" +
              new URLSearchParams({ q: query, status, page: String(page) }),
          ),
        );
      else if (tab === "Accounts")
        setRows(
          await api<Row[]>(
            "/admin/users?" +
              new URLSearchParams({ q: query, page: String(page) }),
          ),
        );
      else {
        setConfig(await api<Row>("/admin/config"));
        if (tab === "System") setSys(await api<Row>("/admin/system"));
      }
    } catch (e) {
      setError(err(e));
      if (e instanceof ApiError && [401, 403].includes(e.status)) setMe(null);
    }
  }, [me?.role, tab, currency, page, query, status, sort]);
  useEffect(() => {
    void load();
  }, [load]);
  function change(t: Tab) {
    setTab(t);
    setPage(1);
    setQ("");
    setQuery("");
    setStatus("");
    setRows([]);
    setError("");
    setInfo("");
  }
  async function mutate(path: string, body: Row, msg: string, key?: string) {
    setSaving(true);
    setError("");
    try {
      const res = await api<Row>(path, body, key ?? crypto.randomUUID());
      setInfo(res.message || msg);
      await load();
      return true;
    } catch (e) {
      setError(err(e));
      return false;
    } finally {
      setSaving(false);
    }
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!edit) return;
    const d = new FormData(e.currentTarget),
      ob: Row = {};
    for (const f of fields[edit.type]) {
      const v = String(d.get(f.key) ?? "").trim();
      ob[f.key] =
        f.kind === "bool"
          ? d.has(f.key)
          : f.kind === "number"
            ? v === "" && f.optional
              ? null
              : Number(v)
            : f.kind === "list"
              ? v
                  .split(",")
                  .map((x) => x.trim())
                  .filter(Boolean)
              : v;
    }
    const path = {
      plan: "plans",
      model: "models",
      expense: "expenses",
      adjust: `users/${edit.id}/credits`,
      cost: `usage/${edit.id}/reconcile`,
      settings: "settings",
    }[edit.type];
    if (
      await mutate(
        "/admin/" + path,
        ob,
        "Changes saved and audited.",
        String(d.get("operationKey")),
      )
    )
      setEdit(null);
  }
  const newEdit = (type: Edit["type"], row: Row = {}, id?: string) => {
    setError("");
    setEdit({ type, row: { ...row, _key: crypto.randomUUID() }, id });
  };
  const ask = (title: string, message: string, path: string, body: Row) => {
    setConfirm({
      title,
      message,
      fn: async () => {
        await mutate(path, body, "Operation recorded.");
        setConfirm(null);
      },
    });
  };
  if (loading || !me || me.role !== "admin")
    return (
      <main className="admin-gate">
        <div className="gate-card">
          <div className="brand">
            <img src="/mark.svg" alt="" />
            <b>RS AI</b>
          </div>
          <ShieldCheck size={34} />
          <small className="eyebrow">RESTRICTED WORKSPACE</small>
          <h1>Admin console</h1>
          <p className="muted">
            {loading
              ? "Checking your session…"
              : "Financial, model, and account management require an administrator session verified with multi-factor authentication."}
          </p>
          {error && <p className="error">{error}</p>}
          {!loading && (
            <button className="primary" onClick={() => setSignin(true)}>
              <LockKeyhole size={15} />
              Administrator sign-in
            </button>
          )}
          <a className="text-btn" href="/">
            <ArrowLeft size={14} />
            Back to workspace
          </a>
        </div>
        {signin && (
          <AuthDialog
            admin
            onClose={() => setSignin(false)}
            after={async () => {
              await identity();
              setSignin(false);
            }}
          />
        )}
      </main>
    );
  const stats = fin?.periods?.[period],
    code = fin?.currency || currency;
  const kpi = (n: string, v: string) => (
    <div className="kpi" key={n}>
      <small>{n}</small>
      <b>{v}</b>
    </div>
  );
  return (
    <div className="admin-body">
      <header className="admin-header">
        <a className="brand" href="/">
          <img src="/mark.svg" alt="RS AI" />
          <b>RS AI</b>
        </a>
        <span className="brand-tag">CONTROL ROOM</span>
        <span className="admin-auth">
          <ShieldCheck size={14} /> MFA verified
        </span>
      </header>
      <div className="admin-content">
        <div className="page-heading">
          <div className="kicker">
            <i />
            ADMINISTRATION
          </div>
          <h1>Business console</h1>
          <p>One control center for operations, intelligence, and finance.</p>
        </div>
        <nav className="admin-tabs">
          {tabs.map(([t, I]) => (
            <button
              className={t === tab ? "active" : ""}
              onClick={() => change(t)}
              key={t}
            >
              <I size={15} />
              {t}
            </button>
          ))}
        </nav>
        <div className="section-head">
          <h2>{tab === "Finance" ? "Financial overview" : tab}</h2>
          <div className="cell-actions">
            {["Finance", "Journal"].includes(tab) && (
              <select
                aria-label="Report currency"
                value={currency}
                onChange={(e) => setCurrency(e.target.value)}
              >
                <option>LKR</option>
                <option>USD</option>
              </select>
            )}
            <button className="btn" aria-label="Refresh data" onClick={load}>
              <RefreshCw size={14} />
            </button>
            {tab === "Finance" && (
              <button
                className="primary"
                onClick={() => newEdit("expense", { currency })}
              >
                <Plus size={14} />
                Post entry
              </button>
            )}
            {tab === "Model gateway" && (
              <button
                className="primary"
                onClick={() =>
                  newEdit("model", {
                    enabled: true,
                    priority: 10,
                    credits: 1,
                    currency,
                  })
                }
              >
                <Plus size={14} />
                Add model
              </button>
            )}
            {tab === "Packages" && (
              <button
                className="primary"
                onClick={() =>
                  newEdit("plan", {
                    enabled: true,
                    months: 1,
                    discount: 0,
                    daily_limit: 100,
                    currency,
                  })
                }
              >
                <Plus size={14} />
                Add package
              </button>
            )}
          </div>
        </div>
        {error && !edit && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {info && (
          <p className="success-note" role="status">
            <Check size={14} />
            {info}
          </p>
        )}
        {tab === "Finance" && fin && stats && (
          <>
            <div className="filters">
              {[
                ["today", "Today"],
                ["month", "This month"],
                ["year", "This year"],
                ["all", "All time"],
              ].map(([id, n]) => (
                <button
                  className={period === id ? "selected" : ""}
                  key={id}
                  onClick={() => setPeriod(id)}
                >
                  {n}
                </button>
              ))}
            </div>
            <div className="kpi-grid">
              {[
                ["Net revenue", stats.revenue],
                ["Posted expenses", stats.expenses],
                ["Gross profit", stats.gross_profit],
                ["Net profit", stats.net_profit],
                ["Refunds", stats.refunds],
                ["Outstanding invoices", fin.outstanding_minor],
              ].map(([n, v]) => kpi(n, money(Number(v), code)))}
              {kpi(
                "Profit margin",
                stats.margin == null
                  ? "—"
                  : Number(stats.margin).toFixed(1) + "%",
              )}
              {kpi("Trial balance", money(fin.trial_balance, code))}
            </div>
            <p className="muted micro">
              Cash-basis management view: verified gross sales less refunds,
              less posted costs. Unreconciled AI estimates are never counted as
              ledger expenses. Outstanding invoices and trial balance are
              all-time.
            </p>
            <div className="two-cols">
              <Bars
                rows={fin.daily}
                currency={code}
                label="Daily income vs. expenses"
              />
              <div className="panel">
                <h3>Posted category breakdown</h3>
                <Grid
                  rows={fin.categories}
                  columns={[
                    ["category", "Category"],
                    ["amount_minor", `Total (${code} minor)`],
                  ]}
                />
              </div>
            </div>
            <FinanceCharts fin={fin} c={code} />
            <div className="panel">
              <h3>Profit by period</h3>
              <Grid
                rows={[
                  ...fin.monthly.map((r: Row) => ({
                    ...r,
                    label: String(r.date).slice(0, 7),
                  })),
                  ...fin.yearly.map((r: Row) => ({
                    ...r,
                    label: String(r.date).slice(0, 4),
                  })),
                ].map((r) => ({
                  ...r,
                  income: money(r.sales - r.refunds, code),
                  profit: money(r.sales - r.refunds - r.expenses, code),
                }))}
                columns={[
                  ["label", "Period"],
                  ["income", "Net revenue"],
                  ["profit", "Net profit"],
                ]}
              />
            </div>
            <div className="two-cols">
              <div className="panel">
                <h3>Payments by status</h3>
                <Grid
                  rows={fin.payments}
                  columns={[
                    ["status", "Status"],
                    ["n", "Orders"],
                    ["amount_minor", "Minor units"],
                  ]}
                />
              </div>
              <div className="panel">
                <h3>Per account · {period}</h3>
                {[
                  ["Revenue", stats.revenue],
                  ["Expense", stats.expenses],
                  ["Net profit", stats.net_profit],
                ].map(([n, v]) => (
                  <div className="data-line" key={n}>
                    <span>{n}</span>
                    <b>
                      {money(
                        Math.round(Number(v) / Math.max(fin.users, 1)),
                        code,
                      )}
                    </b>
                  </div>
                ))}
              </div>
            </div>
            <div className="panel">
              <h3>AI service economics · all time</h3>
              <p className="muted micro">
                Attributed revenue is an estimate from consumed paid-credit
                lots, not new income. Unknown provider costs are shown
                separately.
              </p>
              <Grid
                rows={fin.by_service.map((r: Row) => ({
                  ...r,
                  margin: r.unreconciled
                    ? "Unreconciled"
                    : money(r.attributed_revenue - r.actual_cost, code),
                }))}
                columns={[
                  ["model_id", "Model"],
                  ["provider", "Provider"],
                  ["tool", "Feature"],
                  ["requests", "Attempts"],
                  ["credits", "Credits"],
                  ["attributed_revenue", "Est. revenue¹"],
                  ["estimated_cost", "Est. cost¹"],
                  ["actual_cost", "Actual cost¹"],
                  ["margin", "Est. contribution"],
                ]}
              />
              <p className="muted micro">¹ {code} minor units.</p>
            </div>
            <div className="panel">
              <h3>Package contribution · all time</h3>
              <Grid
                rows={fin.plans.map((r: Row) => ({
                  ...r,
                  est: r.unknown
                    ? "Unreconciled"
                    : money(r.sales - r.refunds - r.attributed_cost, code),
                }))}
                columns={[
                  ["plan_id", "Package"],
                  ["sales", "Sales¹"],
                  ["refunds", "Refunds¹"],
                  ["attributed_cost", "Attributed AI cost¹"],
                  ["est", "Estimated contribution"],
                ]}
              />
            </div>
          </>
        )}
        {["Journal", "Payments", "Accounts"].includes(tab) && (
          <>
            <form
              className="admin-filter"
              onSubmit={(e) => {
                e.preventDefault();
                setPage(1);
                setQuery(q);
              }}
            >
              <input
                className="admin-input"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder={
                  tab === "Accounts"
                    ? "Search name or email…"
                    : "Search ID or reference…"
                }
                aria-label="Search records"
              />
              <button className="btn">Search</button>
              {tab === "Journal" && (
                <>
                  <input
                    className="admin-input"
                    placeholder="Exact category"
                    value={status}
                    onChange={(e) => {
                      setPage(1);
                      setStatus(e.target.value);
                    }}
                  />
                  <select
                    aria-label="Sort records"
                    value={sort}
                    onChange={(e) => setSort(e.target.value)}
                  >
                    <option value="newest">Newest first</option>
                    <option value="oldest">Oldest first</option>
                    <option value="largest">Largest first</option>
                  </select>
                  {["csv", "pdf"].map((fmt) => (
                    <a
                      className="btn"
                      key={fmt}
                      href={"/api/admin/records?" + params + "&export=" + fmt}
                    >
                      <ArrowDownToLine size={13} />
                      {fmt.toUpperCase()}
                    </a>
                  ))}
                </>
              )}
              {tab === "Payments" && (
                <select
                  value={status}
                  onChange={(e) => {
                    setStatus(e.target.value);
                    setPage(1);
                  }}
                  aria-label="Filter by payment status"
                >
                  <option value="">All statuses</option>
                  {[
                    "pending",
                    "paid",
                    "failed",
                    "cancelled",
                    "refund_pending",
                    "refunded",
                    "disputed",
                  ].map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              )}
            </form>
            {tab === "Journal" && (
              <Grid
                rows={rows}
                columns={[
                  ["created_at", "Posted"],
                  ["id", "Journal ID"],
                  ["user_id", "Account ID"],
                  ["reference", "Reference"],
                  ["category", "Category"],
                  ["debit", "Debit"],
                  ["credit", "Credit"],
                  ["amount_minor", "Minor units"],
                  ["currency", "Currency"],
                ]}
              />
            )}
            {tab === "Accounts" && (
              <Grid
                rows={rows}
                columns={[
                  ["name", "Name"],
                  ["email", "Email"],
                  ["role", "Role"],
                  ["suspended", "Suspended"],
                  ["created_at", "Joined"],
                ]}
                actions={(r) => (
                  <>
                    <button onClick={() => review(r)}>Review</button>
                    <button
                      onClick={() => newEdit("adjust", { days: 30 }, r.id)}
                    >
                      Credits
                    </button>
                    {r.role !== "admin" && !r.deleted && (
                      <button
                        onClick={() =>
                          ask(
                            r.suspended ? "Restore account" : "Suspend account",
                            `Change access for ${r.email}? Active sessions will be revoked.`,
                            `/admin/users/${r.id}`,
                            { suspended: !r.suspended },
                          )
                        }
                      >
                        {r.suspended ? "Restore" : "Suspend"}
                      </button>
                    )}
                  </>
                )}
              />
            )}{" "}
            {tab === "Payments" && (
              <Grid
                rows={rows}
                columns={[
                  ["created_at", "Date"],
                  ["id", "Order"],
                  ["name", "Package"],
                  ["amount_minor", "Minor units"],
                  ["currency", "Currency"],
                  ["provider_ref", "Provider ref."],
                  ["card_brand", "Brand"],
                  ["card_last4", "Last four"],
                  ["status", "Status"],
                ]}
                actions={(r) => (
                  <>
                    <button
                      disabled={saving}
                      onClick={() =>
                        mutate(
                          `/admin/payments/${r.id}/reconcile`,
                          {},
                          "Verified against provider.",
                        )
                      }
                    >
                      Reconcile
                    </button>
                    {r.status === "paid" && (
                      <button
                        onClick={() =>
                          ask(
                            "Request full refund",
                            `Refund ${money(r.amount_minor, r.currency)} for order ${r.id}? This contacts the payment provider.`,
                            `/admin/payments/${r.id}/refund`,
                            {},
                          )
                        }
                      >
                        Refund
                      </button>
                    )}
                  </>
                )}
              />
            )}
            <div className="pager">
              <button
                className="btn"
                disabled={page === 1}
                onClick={() => setPage(page - 1)}
              >
                <ChevronLeft size={14} />
                Previous
              </button>
              <span>Page {page}</span>
              <button
                className="btn"
                disabled={rows.length < 50}
                onClick={() => setPage(page + 1)}
              >
                Next
                <ChevronRight size={14} />
              </button>
            </div>
          </>
        )}
        {tab === "Model gateway" && (
          <>
            <div className="provider-note">
              <ShieldCheck size={17} />
              <p>
                Configure provider URLs and private keys on the server only.
                Lower priority numbers route first; disabled models are removed
                from routing.
              </p>
            </div>
            <Grid
              rows={config.models || []}
              columns={[
                ["name", "Model"],
                ["provider", "Provider"],
                ["engine", "Engine"],
                ["priority", "Priority"],
                ["credits", "Credits"],
                ["health", "Health"],
                ["enabled", "Enabled"],
              ]}
              actions={(r) => (
                <>
                  <button onClick={() => newEdit("model", r, r.id)}>
                    Configure
                  </button>
                  <button
                    onClick={() =>
                      ask(
                        "Retire model",
                        `Remove ${r.name} from new requests? Historical usage is preserved.`,
                        `/admin/models/${r.id}/retire`,
                        {},
                      )
                    }
                  >
                    Retire
                  </button>
                </>
              )}
            />
            <div className="panel after">
              <h3>Feature availability</h3>
              <div className="feature-toggles">
                {config.features?.map((f: Row) => (
                  <label key={f.id}>
                    <input
                      type="checkbox"
                      checked={f.enabled}
                      disabled={saving}
                      onChange={() =>
                        mutate(
                          "/admin/features/" + f.id,
                          { enabled: !f.enabled },
                          "Feature availability updated.",
                        )
                      }
                    />
                    {f.id}
                  </label>
                ))}
              </div>
            </div>
          </>
        )}
        {tab === "Packages" && (
          <Grid
            rows={config.plans || []}
            columns={[
              ["name", "Package"],
              ["interval", "Term"],
              ["price_minor", "Base price¹"],
              ["currency", "Currency"],
              ["discount", "Discount %"],
              ["credits", "Credits"],
              ["daily_limit", "Daily limit"],
              ["enabled", "Enabled"],
            ]}
            actions={(r) => (
              <button onClick={() => newEdit("plan", r, r.id)}>
                Configure
              </button>
            )}
          />
        )}
        {tab === "System" && (
          <>
            <div className="kpi-grid">
              {kpi("Database", sys.database || "Checking…")}
              {kpi(
                "Responsive workers",
                String((sys.workers || []).filter((w: Row) => w.online).length),
              )}
              {kpi(
                "Queued jobs",
                String(
                  sys.queue?.find((r: Row) => r.status === "queued")?.n || 0,
                ),
              )}
              {kpi(
                "Running jobs",
                String(
                  sys.queue?.find((r: Row) => r.status === "running")?.n || 0,
                ),
              )}
            </div>
            <button
              className="btn"
              onClick={() => newEdit("settings", config.settings || {})}
            >
              <Settings2 size={15} />
              Platform limits
            </button>
            <div className="panel after">
              <h3>Provider usage & invoice reconciliation</h3>
              <Grid
                rows={sys.usage || []}
                columns={[
                  ["id", "ID"],
                  ["user_id", "User"],
                  ["model_id", "Model"],
                  ["tool", "Feature"],
                  ["quantity", "Quantity"],
                  ["unit", "Unit"],
                  ["estimated_cost_minor", "Est. cost¹"],
                  ["actual_cost_minor", "Actual cost¹"],
                  ["currency", "Currency"],
                  ["status", "Status"],
                ]}
                actions={(r) =>
                  r.actual_cost_minor == null ? (
                    <button onClick={() => newEdit("cost", {}, r.id)}>
                      Reconcile cost
                    </button>
                  ) : (
                    <span>Posted</span>
                  )
                }
              />
            </div>
            <div className="panel">
              <h3>Error log</h3>
              <Grid
                rows={sys.errors || []}
                columns={[
                  ["finished_at", "Date"],
                  ["id", "Job"],
                  ["tool", "Feature"],
                  ["error", "Error"],
                ]}
              />
            </div>
            <div className="panel">
              <h3>Security & admin audit</h3>
              <Grid
                rows={sys.audit || []}
                columns={[
                  ["created_at", "Date"],
                  ["user_id", "Actor"],
                  ["action", "Action"],
                  ["reference", "Reference"],
                ]}
              />
            </div>
          </>
        )}
        <footer className="page-footer">
          <span>RS AI / Admin workspace</span>
          <a href="/">Back to workspace →</a>
        </footer>
      </div>
      {edit && (
        <Dialog
          title={
            {
              model: "Configure AI model",
              plan: "Configure package",
              expense: "Post journal entry",
              adjust: "Adjust credits",
              cost: "Reconcile provider cost",
              settings: "Platform limits",
            }[edit.type]
          }
          kicker="ADMIN OPERATION"
          onClose={() => {
            if (!saving) setEdit(null);
          }}
        >
          <form onSubmit={submit} className="form-stack">
            <input type="hidden" name="operationKey" value={edit.row._key} />
            {fields[edit.type].map((f) =>
              f.kind === "bool" ? (
                <label className="check-line" key={f.key}>
                  <input
                    type="checkbox"
                    defaultChecked={!!edit.row[f.key]}
                    name={f.key}
                  />
                  {f.label}
                </label>
              ) : (
                <label key={f.key}>
                  {f.label}
                  {f.kind === "select" ? (
                    <select
                      name={f.key}
                      defaultValue={edit.row[f.key] ?? f.options?.[0]}
                    >
                      {f.options?.map((v) => (
                        <option key={v}>{v}</option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type={f.kind === "number" ? "number" : "text"}
                      min={f.min}
                      max={f.max}
                      step={
                        f.key === "estimate_minor"
                          ? "0.0001"
                          : f.kind === "number"
                            ? 1
                            : undefined
                      }
                      required={!f.optional}
                      name={f.key}
                      readOnly={f.key === "id" && !!edit.id}
                      defaultValue={
                        Array.isArray(edit.row[f.key])
                          ? edit.row[f.key].join(", ")
                          : (edit.row[f.key] ?? "")
                      }
                    />
                  )}
                </label>
              ),
            )}
            {error && <div className="error">{error}</div>}
            <button className="primary" disabled={saving}>
              <Save size={15} />
              {saving ? "Saving…" : "Save and record"}
            </button>
          </form>
        </Dialog>
      )}
      {account && (
        <Dialog
          wide
          title={account.name}
          kicker="ACCOUNT REVIEW"
          onClose={() => setAccount(null)}
        >
          <p className="muted">
            {account.balance} available credits · {account.id}
          </p>
          <h3>Subscription terms</h3>
          <Grid
            rows={account.subscriptions}
            columns={[
              ["name", "Plan"],
              ["start_at", "Starts"],
              ["end_at", "Ends"],
              ["reminders", "Renewal reminders"],
            ]}
            actions={(r) => (
              <button
                onClick={async () => {
                  if (
                    await mutate(
                      "/admin/subscriptions/" + r.id + "/reminders",
                      { enabled: !r.reminders },
                      "Reminder preference saved.",
                    )
                  )
                    await review(account);
                }}
              >
                Toggle reminders
              </button>
            )}
          />
          <h3>Recent requests</h3>
          <Grid
            rows={account.jobs}
            columns={[
              ["id", "Job"],
              ["tool", "Feature"],
              ["status", "Status"],
              ["created_at", "Date"],
            ]}
          />
          <h3>Credit history</h3>
          <Grid
            rows={account.credits}
            columns={[
              ["kind", "Reason"],
              ["delta", "Credits"],
              ["created_at", "Date"],
            ]}
          />
        </Dialog>
      )}
      {confirm && (
        <Dialog
          title={confirm.title}
          kicker="CONFIRM ACTION"
          onClose={() => setConfirm(null)}
        >
          <p className="muted">{confirm.message}</p>
          <div className="guide-actions">
            <button className="btn" onClick={() => setConfirm(null)}>
              Cancel
            </button>
            <button className="primary" disabled={saving} onClick={confirm.fn}>
              Confirm
            </button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
