# Aladdin AI — Architecture

## 1. Stack decision

| Layer | Choice | Why |
|---|---|---|
| App / UI | **Next.js 16 (App Router) + React 19 + Tailwind v4** | One codebase for the mobile-first UI and the agent server. Installable as a PWA, so it runs on Android and iOS without an app-store build. |
| Language | **TypeScript** end to end | Shared types between the browser and the agents (`src/lib/types.ts`). |
| Streaming | **NDJSON over `fetch`** | Each line is one event (`token`, `agent`, `tool`, `wish`, `wish_step`, `memory`, `error`, `done`). Works through any proxy and needs no WebSocket server. |
| Voice | **Web Speech API** (recognition + synthesis) | Free, on-device in most browsers, supports `si-LK`. |
| Memory / data | **JSON file store** behind repository objects (`src/lib/store/store.ts`) | Zero native dependencies. Swap in SQLite, Postgres or Supabase by replacing `memoryRepo`, `noteRepo`, `eventRepo`, `fileRepo`. |
| Validation | **zod** | Model output (wish plans), request bodies and API inputs. |
| Tests | **Vitest** | 66 tests: language, routing, memory, planner, tools, sandbox, SSRF guard, streaming parser, end-to-end turns. |

Why not React Native / Flutter? The brief allows a web stack. A PWA gives the same home-screen install and mic access with one codebase and no signing. A native shell (Capacitor) can wrap the same app later.

## 2. Folder layout

```
src/
├─ app/                      Next.js routes
│  ├─ page.tsx               → <GenieApp/>
│  ├─ layout.tsx             fonts, theme colour, PWA metadata
│  ├─ globals.css            Tailwind v4 theme: night, plum, gold, ember
│  └─ api/
│     ├─ chat/route.ts       POST → streams one Genie turn (NDJSON)
│     ├─ vault/route.ts      GET/POST/DELETE memory, notes, calendar
│     ├─ files/route.ts      POST text attachments
│     ├─ media/route.ts      GET generated images
│     └─ health/route.ts     provider status (never returns secrets)
├─ components/               UI: LampOrb, ParticleField, ChatView, Composer,
│                            MessageBubble, WishCard, ActivityList, Vault, Settings…
├─ hooks/                    useGenieChat (streaming state), useSpeech, useSettings…
└─ lib/
   ├─ types.ts               shared domain + stream event types
   ├─ prompts/               ★ genie-system-prompt.ts, planner-prompt.ts, build-prompt.ts
   ├─ agents/                ★ orchestrator, runner, planner, definitions, heuristics
   ├─ tools/                 web, code, productivity, creative, memory, files, delegate + registry
   ├─ llm/                   provider interface, OpenAI-compatible client, offline model
   ├─ memory/                extraction, retrieval (ranking)
   ├─ store/                 persistent data (JSON file, atomic writes)
   ├─ i18n/phrases.ts        Sinhala / English / Singlish phrase bank
   ├─ util/                  language detection, wish detection, ids, text
   ├─ client/                browser-only: NDJSON reader, offline reply, markdown, storage
   └─ __tests__/             Vitest suites
```

Dependency rule: `components` → `hooks` → `lib/client`, and `app/api` → `lib/agents` → `lib/tools` / `lib/llm` / `lib/store`. Pure modules (`util`, `agents/heuristics`, `tools/calc`, `i18n`, `memory/retrieval`) import nothing server-only, so the browser can use them for offline mode.

## 3. Request lifecycle (one turn)

```
Browser                              Server (/api/chat)
───────                              ──────────────────
user text (+ voice, + file ids)
  │ POST {message, history, attachmentIds}
  ▼
useGenieChat ─────────────────────▶ runGenieTurn()
                                     1. detect language (si | en | mixed)
                                     2. auto-remember self-disclosure
                                     3. wish?  yes → planWish → run steps → synthesise
                                               no  → Genie agent (may delegate)
                                     4. every token / tool / step → NDJSON line
  ◀──────────────────────────────── {"type":"token"} {"type":"tool"} … {"type":"done"}
  apply each event to the assistant message
  speak the reply (if voice output is on)
```

If the network drops mid-turn, the client answers with the offline reply, keeps the user message as *pending*, and resends it automatically when the browser reports `online`.

### Real model path

```
resolveLLMConfig(env)            pure: preset + key + endpoint + model
  └─ OpenAICompatibleProvider    streams SSE, assembles tool-call deltas,
        │                        retries 429/5xx (Retry-After aware),
        │                        raises mid-stream error frames,
        │                        trims history (trimMessages: whole turns only)
        └─ runAgent loop         tools → results → next model call
```

Verification: `llm-e2e.test.ts` runs the real orchestrator against a local fake OpenAI-compatible server (429 retry, index-less tool calls, tool round-trip, error frames). `npm run llm:check` runs the same three checks against your real endpoint.

## 4. Multi-agent system

Every agent runs the **same loop** (`agents/runner.ts`):

```
messages = [system(role + memory + time + language), ...history]
for round in 0..4:
    reply = llm.complete(messages, tools = agent.tools)   // tokens streamed for the Genie
    if no tool calls → return reply.content
    for each call: validate args → execute → append tool result
```

| Agent | Role | Tools |
|---|---|---|
| **Genie** (orchestrator) | Talks to the user, plans wishes, decides when to delegate, writes the final answer | `delegate_to_agent`, `remember`, `recall`, `calculate`, `read_file` |
| **Research** | Facts, comparisons, current information; cites sources | `web_search`, `browse_url`, `recall` |
| **Coding** | Writes, runs and checks code; calculations | `run_code`, `calculate`, `read_file` |
| **Creative** | Images, stories, posts, captions (in Sinhala, English or Singlish) | `generate_image`, `note_create`, `recall`, `read_file` |
| **Task** | Calendar, notes, reminders, saved preferences | `calendar_add`, `calendar_list`, `note_create`, `note_search`, `remember`, `recall` |

Design rules:

1. **Only the Genie delegates.** Specialists cannot call other specialists, so the call graph stays one level deep. This avoids runaway loops and keeps every action traceable to a user request.
2. **Specialists get one brief and return one result.** Their output is summarised into the Genie's context, not streamed to the user.
3. **Tools never throw into the loop.** Bad arguments or failures come back as `Error: …` text, so the model can recover.
4. **Budget limits.** At most 4 tool rounds per agent and 6 wish steps per wish.

### Wish flow

```
"I wish …" / "මට මේක කරන්න …"
  │
  ▼ isWishMessage()  (Sinhala, Singlish, English triggers)
  │
  ▼ planWish()       model returns JSON {goal, steps[{agent,title,instruction}]}
  │                  zod validates it; invalid → keyword planner (heuristicPlan)
  ▼
  for each step (in order):
      step.status = running        → wish_step event (card updates live)
      runAgent(step.agent, brief + results of earlier steps)
      step.status = done | failed
  ▼
  Genie reads all step results and writes the answer (streamed)
```

## 5. Long-term memory

| Source | Mechanism |
|---|---|
| Explicit self-disclosure ("My name is…", "I love hoppers", "මගේ නම…") | `extractMemories()` – heuristic patterns, deduplicated |
| "Remember that…" / "මතක තියාගන්න…" | `remember` tool, with a refusal for secrets (password, OTP, card, API key) |
| Recall | `retrieveMemories()` ranks by keyword overlap + kind boost (goals, preferences) + recency decay |

Upgrade path: replace `retrieveMemories` with embeddings (pgvector or sqlite-vec). Callers do not change.

## 6. Language handling

- `detectLanguage()` → `si` (Sinhala script), `en`, or `mixed` (Sinhala script with Latin, or Singlish with ≥ 2 common romanised Sinhala words).
- The detected hint goes into the Genie's system prompt. The prompt tells the model to mirror the user's mix.
- Offline replies come from `i18n/phrases.ts`, which has Sinhala, English and Singlish versions of each phrase.
- Speech: `si-LK` recognition by default (switchable to `en-LK` / `en-US`). Replies are spoken with a Sinhala voice when the device has one, otherwise with an English one.

## 7. Offline operation

| Situation | Behaviour |
|---|---|
| No LLM key (server) | The **offline demo model** (`llm/offline.ts`) routes intents and emits real tool calls. Every tool and UI state works. |
| Device offline | `offlineReply()` answers greetings, help, time and arithmetic locally. Other messages are saved and sent automatically on reconnect. The app shell is cached by the service worker. |

## 8. Security model

- **Access gate** (`src/proxy.ts` → `src/lib/security/access.ts`): one shared password via HTTP Basic auth, checked on every page and API route. Production without `GENIE_ACCESS_PASSWORD` returns 503 (fail closed). `GENIE_ALLOW_OPEN_ACCESS` is ignored on Vercel. `/api/health` is behind the gate too, and returns booleans only.
- **Keys stay on the server.** The service role key and LLM keys are read only in route handlers and tools.
- **Storage backends** (`src/lib/store/backend.ts`): a JSON file folder locally, or Supabase Postgres (`aladdin_state` + `aladdin_blobs`, RLS on, no policies) on Vercel. The store refuses to start on Vercel without Supabase instead of writing to an ephemeral disk.
- **Input validation** with zod on every API route. Upload limit 512 KB, text only.
- **SSRF guard** in `browse_url`: only http/https, and loopback, private, link-local and `.local` / `.internal` hosts are refused, including after redirects.
- **Code execution** runs JavaScript in a Node `vm` context with a 1.5 s timeout, no host functions exposed, and `eval`/`Function` disabled inside. **`vm` is not a hardened sandbox.** It is off by default on Vercel (`codeExecutionEnabled()` in `tools/code.ts`). For untrusted input, run the snippet in an isolated container or microVM.
- **Secret refusal** for memories, both in extraction and in the tool.
- **Output safety:** markdown is rendered to React nodes only. No `dangerouslySetInnerHTML`.
- **Headers:** `nosniff`, `X-Frame-Options: DENY` (see Known limits: this blocks the in-app preview frame), restricted `Permissions-Policy`.
- **Single-user by design.** One shared password, no accounts and no per-user storage. Anyone with the password sees all the data. Before adding other users, add real authentication (for example Supabase Auth) and per-user row policies.
- **Brute force:** the password gate has no rate limit. Rely on a long random password, or put Vercel firewall rules in front.

## 9. Known limits

- The offline model is rule-based. Real conversation needs an LLM key.
- Web search without `TAVILY_API_KEY` uses DuckDuckGo instant answers, which are thin.
- Sinhala TTS quality depends on the voices installed on the device.
- The store saves the whole personal data set as one document. That suits one person. Two devices writing at the same time can overwrite each other (last write wins). Split the rows per record before going multi-user.
- `X-Frame-Options: DENY` stops any page from framing the app, so the sandbox live preview cannot show it. Remove the header only if you need to embed the app.
- Calendar is stored in the app. There is no two-way sync with Google Calendar yet.
