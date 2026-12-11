# Aladdin AI 🪔

A magical, genie-inspired personal AI agent. Talk or type in **Sinhala, English or Singlish**, make a wish, and the Genie plans it, hands each step to a specialist agent, and reports back.

- **Wishes:** "I wish…", "wish: …" or "මට මේක කරන්න…" → plan → research / code / create / organise → summary.
- **Multi-agent:** Genie (orchestrator), Research, Coding, Creative, Task.
- **Tools:** web search, read web pages, run JavaScript, calculator, notes, calendar, image generation, memory, read attached text files.
- **Long-term memory:** remembers preferences, goals and facts you tell it. Never stores passwords or OTPs.
- **Voice in and out**, streaming replies, dark purple-and-gold UI with lamp glow and gold dust.
- **Works offline:** the app shell is cached, and messages sent without a connection are delivered when you reconnect.
- **Runs with no API key** (offline demo model), and uses a real LLM when you add one.

Full design notes: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · Genie system prompt: [`docs/GENIE_SYSTEM_PROMPT.md`](docs/GENIE_SYSTEM_PROMPT.md)

---

## 1. Run it

Requirements: **Node.js 20.9+** and npm.

```bash
git clone https://github.com/Rusindu11/1234.git
cd 1234
npm install
cp .env.example .env.local     # optional: add API keys (see §2)
npm run dev                    # http://localhost:3000
```

Open `http://localhost:3000` on your computer, or on your phone on the same network at `http://<your-computer-ip>:3000`.

Production:

```bash
npm run build
npm start                      # http://localhost:3000
```

Tests and type-check:

```bash
npm test          # 66 Vitest tests (language, routing, memory, planner, tools, sandbox, SSRF, streaming, real-model path)
npm run llm:check # smoke-test your language model configuration
npm run typecheck
```

### Install on your phone
Open the app in Chrome (Android) or Safari (iOS) over **HTTPS** (or `localhost`), then choose *Add to Home Screen*. Voice input needs HTTPS or localhost.

---

## 2. Configure (`.env.local`)

Keys are read **only on the server**. They are never sent to the browser.

| Variable | Purpose | Default |
|---|---|---|
| `GENIE_LLM_PROVIDER` | `openai`, `openrouter`, `groq`, `ollama`, `lmstudio`, `custom` or `offline` (see above) | auto: `custom` when a key is set, otherwise offline |
| `GENIE_LLM_API_KEY` | Key for the chosen provider | empty → offline demo (except local providers) |
| `GENIE_LLM_BASE_URL` | Overrides the preset endpoint | preset |
| `GENIE_LLM_MODEL` | Overrides the preset model | preset |
| `GENIE_LLM_TEMPERATURE` / `GENIE_LLM_MAX_TOKENS` | Optional generation settings | model default |
| `GENIE_IMAGE_API_KEY` | Image generation (`/images/generations`) | empty → prompt only |
| `GENIE_IMAGE_MODEL` | Image model | `gpt-image-1` |
| `TAVILY_API_KEY` | Better web search | empty → DuckDuckGo instant answers |
| `GENIE_ENABLE_CODE_EXEC` | Allow the JavaScript sandbox | `true` |
| `GENIE_DATA_DIR` | Where memory, notes, calendar, files and images are stored | `./data` |

> Without any key the Genie still works end to end in **offline demo mode**: it routes intents, runs every tool, saves notes and events, and speaks Sinhala, English and Singlish phrases. It cannot write essays or hold a free conversation. Add `GENIE_LLM_API_KEY` for that.

Your data lives in `data/` (git-ignored). Delete that folder to reset the Genie completely.

---

### Connect a real language model

The Genie becomes a full conversational agent once it has a model. Any OpenAI-compatible service works.

| `GENIE_LLM_PROVIDER` | Where it runs | Key needed | Default model |
|---|---|---|---|
| `openai` | OpenAI | yes | `gpt-4o-mini` |
| `openrouter` | OpenRouter (many models, one key) | yes | `openai/gpt-4o-mini` |
| `groq` | Groq (fast, free tier) | yes | `llama-3.3-70b-versatile` |
| `ollama` | Your own machine (`ollama serve`) | no | `qwen2.5:7b` |
| `lmstudio` | Your own machine (LM Studio server) | no | `local-model` |
| `custom` | Any other endpoint (set `GENIE_LLM_BASE_URL`) | yes | `gpt-4o-mini` |

Example, OpenRouter:

```bash
# .env.local
GENIE_LLM_PROVIDER=openrouter
GENIE_LLM_API_KEY=sk-or-...
GENIE_LLM_MODEL=openai/gpt-4o-mini     # any model that supports tool calling
```

Check the setup before relying on it:

```bash
npm run llm:check
# PASS  streamed chat
# PASS  tool calling          ← the Genie needs this
# PASS  Sinhala / Singlish reply
```

Pick a model with **tool calling** and good Sinhala. For fully local use, `qwen2.5` (7B or larger) through Ollama works well for English and Singlish. Restart the server after changing `.env.local`. The health panel in *Settings* shows which provider is active. If a key is missing, it says why.

Reliability built in: 429 and 5xx responses are retried with backoff (honouring `Retry-After`), long conversations are trimmed from the oldest turns without breaking tool-call history, and stream errors are reported to the chat instead of hanging.

## 3. Using it

| Try saying | What happens |
|---|---|
| `I wish you could research Galle Fort hotels and remind me on Friday at 6pm` | Wish: research step, then calendar event |
| `මට මේක කරන්න: කෝපි ෂොප් එකක් ගැන research කරලා note එකක් ගහන්න` | Wish in Sinhala: research and a saved note |
| `Remember that I love hoppers` | Saved to memory (Vault → Memory) |
| `What do you know about my favourite food?` | Recall from memory |
| `Calculate 12*(3+4)` | Calculator |
| `Write a Python script that…` | Coding agent |
| `Draw a lamp glowing over the Galle lighthouse` | Creative agent (image if configured) |
| 📎 attach a `.txt` / `.md` / `.csv` | The Genie reads it |
| 🎤 tap the mic | Speak instead of typing |

**Tabs:** *Genie* (chat) · *Wishes* (wish log with live step progress) · *Vault* (memory, calendar, notes, files; add or delete) · *Settings* (voice, language, speed, provider status, privacy, clear conversation).

---

## 4. How the multi-agent system works

1. **One Genie orchestrates.** It is the only agent you talk to. It reads your message, recalls relevant memories, and picks a path.
2. **Chat path:** the Genie answers directly, or calls `delegate_to_agent` to hand a focused brief to a specialist. The specialist runs its own tool loop and returns a short result. The Genie folds it into the reply.
3. **Wish path:** a planner turns the wish into 2–6 steps. Each step names an agent (research, coding, creative or task). The steps run in order, and each step's brief includes the results of the steps before it. The Genie then summarises everything.
4. **Same loop everywhere:** each agent calls the model, runs any tool calls, feeds results back, and repeats up to 4 rounds. This keeps the code small and makes every agent behave the same way.
5. **Guard rails:** only the Genie can delegate (so there are no agent loops). Tool arguments are validated. Errors become text the model can recover from. Wish plans are validated by zod, and an invalid plan falls back to a keyword planner.

Details, diagrams and the security model are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## 5. Project structure

```
src/
  app/            routes (UI shell + /api/chat, /api/vault, /api/files, /api/media, /api/health)
  components/     LampOrb, ParticleField, ChatView, Composer, MessageBubble, WishCard, Vault, Settings…
  hooks/          useGenieChat (streaming), useSpeech, useSettings, useOnlineStatus
  lib/
    prompts/      genie-system-prompt.ts  ← the main Genie system prompt
    agents/       orchestrator, runner, planner, agent definitions, heuristics
    tools/        web, code, productivity (notes, calendar), creative, memory, files, delegate
    llm/          provider interface, OpenAI-compatible streaming client, offline model
    memory/       extraction and ranking
    store/        JSON data store (repository pattern)
    i18n/         Sinhala / English / Singlish phrases
    client/       browser-only helpers (NDJSON, offline reply, markdown, storage)
  lib/__tests__/  Vitest suites
public/           manifest, service worker (offline shell), icon
docs/             ARCHITECTURE.md, GENIE_SYSTEM_PROMPT.md
```

---

## 6. Security notes

- **Secrets:** keep keys in `.env.local` on the server. Never prefix them with `NEXT_PUBLIC_`.
- **Code execution:** `run_code` is a JavaScript sandbox with a time limit, no network, and no host access. Node's `vm` is **not** a security boundary. If you expose this beyond your own device, set `GENIE_ENABLE_CODE_EXEC=false` or run the snippet in a container or microVM.
- **Web browsing:** private, loopback and link-local addresses are blocked, including after redirects.
- **Access:** one shared password (`GENIE_ACCESS_PASSWORD`, HTTP Basic auth) guards every page and API route. A production server with no password refuses all requests. Use a long random password. There are no accounts.
- **Hosted data:** on Vercel the personal data lives in Supabase with the service role key, and RLS is on with no policies. The key is server-side only.
- **Code execution:** off by default on Vercel (`VERCEL=1`), on locally unless `GENIE_ENABLE_CODE_EXEC=false`.
- **Memory:** the Genie refuses to store passwords, OTPs, card numbers and API keys.

## 6b. Deploy to Vercel (private)

1. **Supabase:** create a project. In the SQL editor run `supabase/migrations/20261211000000_aladdin_store.sql`.
2. **Vercel:** import this repo as a project (framework: Next.js). Set these environment variables for Production:
   - `GENIE_ACCESS_PASSWORD`: a long random password (mark it sensitive).
   - `SUPABASE_URL`: the project URL.
   - `SUPABASE_SERVICE_ROLE_KEY`: the service role key (mark it sensitive).
   - Optional: `GENIE_LLM_PROVIDER`, `GENIE_LLM_API_KEY` and `GENIE_LLM_MODEL` for a hosted model. Without them the app runs in offline demo mode.
3. Deploy. Open the URL, enter the password once, and the browser remembers it.

Local models (Ollama, LM Studio) cannot be reached from Vercel. For a local model, run the app on your own machine instead.

## 7. Roadmap

- Real-time two-way sync with Google Calendar.
- Embeddings-based memory search (pgvector / sqlite-vec).
- Per-user accounts and database storage (Supabase).
- Native shell with Capacitor for App Store / Play Store builds.
- Sinhala-first voice models for higher-quality speech.

## Licence

See [`LICENSE`](LICENSE).
