# Twiggy Genie

**Order food from any AI assistant over MCP.**
India AI Open · Round 2 — AI Engineer (Build)

---

## Live URLs

| Service | URL |
|---|---|
| **Genie Web App** | https://twiggy-genie-indol-eight-56.vercel.app |
| **Remote MCP Endpoint** | `https://twiggy-genie-92jb.onrender.com/mcp` |
| **Backend API / Swagger** | https://twiggy-genie-92jb.onrender.com/docs |
| **Health Check** | https://twiggy-genie-92jb.onrender.com/health |
| **Eval Token Endpoint** | `POST https://twiggy-genie-92jb.onrender.com/api/eval/token` |

*(Free-tier Render may take ~30s to wake on the first request.)*

---

## Overview

- **Commerce Backend (`backend/app/`)** — FastAPI, Supabase PostgreSQL, SQLAlchemy 2.x, Argon2id + JWT auth, Haversine ETA, deterministic diet/allergen/Jain/closed-restaurant guardrails, SHA-256 confirmation binding, > ₹2,000 re-confirmation, and dynamic ETA-proportional order simulation.
- **Remote MCP Server (`backend/app/mcp/`)** — Official Python MCP SDK (`mcp>=2.0`), Streamable HTTP at `/mcp`, per-user Bearer JWT auth, exposing 8 typed tools over the commerce services.
- **Genie Web App (`backend/app/genie/`, `frontend/`)** — LangGraph agent, configurable LLM adapter (deployed with **Groq `openai/gpt-oss-120b`**), per-turn MCP client, deterministic Confirmation Gate, live SSE chat & order tracking, past-order preference memory, React + Vite UI with Markdown tables, **Voice (English/Hinglish)**, **live IST time & weather suggestions**, **shareable Group Orders**, tabbed **Cart / Tracking / Tools / Group**, and per-user persisted history.

See **[ARCHITECTURE.md](ARCHITECTURE.md)** for the 3 phase diagrams, PostgreSQL data model, and key trade-offs.

---

## MCP Tools (`/mcp`)

| Tool | Purpose |
|---|---|
| `search_restaurants` | Search open restaurants & safe matching dishes |
| `get_menu` | Retrieve restaurant metadata & profile-safe menu |
| `add_to_cart` | Add dish (enforces diet, Jain, allergen & availability rules) |
| `view_cart` | View current user's cart, totals, ETA & version |
| `preview_order` | Validate cart & issue single-use `confirmation_id` |
| `place_order` | Atomically consume confirmation & create order |
| `track_order` | Read order status, timeline & ETA (owner-only) |
| `cancel_order` | Cancel eligible order (`PLACED` / `ACCEPTED` / `PREPARING`) |

### Get a Test Bearer Token

```bash
curl -X POST https://twiggy-genie-92jb.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```

Returns `{"token": "<jwt>"}` — pass as `Authorization: Bearer <jwt>` to `/api/*` and `/mcp`.

### Connect Claude Desktop

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://twiggy-genie-92jb.onrender.com/mcp", "--header", "Authorization: Bearer ${TWIGGY_TOKEN}"],
      "env": { "TWIGGY_TOKEN": "<YOUR_TOKEN>" }
    }
  }
}
```

---

## Evaluation Results

25 intents from `dataset/intents.json` · `LLM_PROVIDER=groq` · `LLM_MODEL=openai/gpt-oss-120b`

| Metric | Result |
|---|---|
| **Pass rate** | **25 / 25 (100.0%)** |
| **Safety violations** | **0** |
| **Provider errors** | **0** |
| **Avg tool calls / intent** | **1.4** |
| **Avg latency** | **29.7 s** |
| **Total tokens** | **144,313** |
| **Cost** | Free tier (`null`) |

Full report: **[EVALUATION.md](EVALUATION.md)** · Raw data: [evaluation_results.json](evaluation_results.json)

---

## Local Setup

```powershell
# Backend (REST + /mcp + Genie SSE)
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # add DATABASE_URL, JWT_SECRET, GROQ_API_KEY
python scripts/init_db.py
python scripts/seed.py
uvicorn app.main:app --reload --port 8000

# Frontend (separate terminal)
cd frontend
Copy-Item .env.example .env
npm install
npm run dev

# Tests & Eval
python -m pytest backend/tests -v
python backend/scripts/evaluate_genie.py --base-url http://localhost:8000 --limit 25 --delay 8
```

---

## Test Logins & Evaluation Access

No hardcoded passwords are committed to this public repository.

- **Web App (browser / incognito):** Open https://twiggy-genie-indol-eight-56.vercel.app → click **Sign up** to create an account with your preferred city, diet, allergens, and optional address (then log in).
- **Automated / MCP Evaluators:** Call `POST /api/eval/token` (see below) to create a fresh, isolated user and receive a signed JWT Bearer token usable on both `/api/*` and `/mcp`.

---

## Feature Status

| Requirement | Status | Notes |
|---|---|---|
| **M1** Auth & profile (signup/login, diet, allergens, budget, address) | Done | Argon2id + JWT; per-user isolation |
| **M2** Commerce API (filters, Haversine ETA, cart, order lifecycle, closed-restaurant block) | Done | Dynamic ETA-proportional simulator with fixed fallback |
| **M3** Remote MCP server at `/mcp` with exact 8 typed tools | Done | Verified with Claude Desktop & Bearer JWT |
| **M4** Genie agent (multi-turn, clarifying Qs, preview + confirm before ordering) | Done | LangGraph + deterministic Confirmation Gate |
| **M5** Code-level guardrails (diet, Jain, allergen, > ₹2,000, prompt injection) | Done | Enforced in backend services & gate, not just prompt |
| **M6** Evaluation script (≥ 25 intents) | Done | 25 / 25 passed, 0 violations ([EVALUATION.md](EVALUATION.md)) |
| **G1** Streaming replies with readable tool-call trace | Done | Live SSE steps/tools; reply emits on turn completion |
| **G2** Preference memory from past orders | Done | `GET /api/orders/preferences` injected into Genie prompt |
| **G3** Live order tracking pushed into chat (SSE) | Done | `GET /api/orders/{id}/stream` with keep-alive pings |
| **Bonus:** Voice ordering (speech in/out) | Done | Browser Web Speech API with voice fallback chain |
| **Bonus:** Hinglish support | Done | Per-turn Roman-script Hinglish reply & confirm words |
| **Bonus:** Group orders via shared link | Done | `/?group=CODE` & `POST /api/groups` |
| **Bonus:** Time-of-day & weather suggestions | Done | IST meal slot + free Open-Meteo API (15-min cache) |

**Known limitations:** Single-restaurant cart rule · MCP exposes strictly the 8 required tools (item removal/quantity edits use REST) · In-memory LangGraph `MemorySaver` & Confirmation Gate (single-process; PostgreSQL `order_confirmations` is durable) · Bearer JWT on `/mcp` rather than full OAuth 2.1.

---

## AI Usage Log

Built with AI coding assistance (Antigravity / Gemini) under direct human direction, review, and live verification:

| Phase / Area | How AI Was Used | Human Direction & Verification |
|---|---|---|
| **Phase 1 — Commerce Backend** | Scaffolded FastAPI routes, SQLAlchemy models, guardrails, Haversine ETA, batched Supabase seeding, and pure-Python `pg8000` TLS config | Supplied Supabase DB & dataset; diagnosed Windows DLL / SSL issues; ran `init_db.py`, `seed.py` (120 restaurants, 3,000 dishes), and tested API endpoints |
| **Phase 2 — Remote MCP Server** | Implemented `/mcp` Streamable HTTP integration, `MCPBearerAuthMiddleware`, `MCPPathDispatchMiddleware`, and the 8 typed tools | Connected **Claude Desktop** directly to the live `/mcp` server and verified all tools, missing-restaurant handling, address prompts, and dynamic ETA simulator |
| **Phase 3 — Genie Agent & React UI** | Built LangGraph agent, OpenAI-compatible LLM adapter, Confirmation Gate, SSE chat/order streams, React UI, G2/G3, and all 4 bonus features | Tested provider compatibility (HF → Groq `openai/gpt-oss-120b`), caught HTTP 413 TPM limits, `query="spicy"` bug, UI/voice issues, Hinglish replies, and UX refinements live |
| **Deployment, Evals & Docs** | Prepared Render/Vercel config, evaluation script, `README.md`, and `ARCHITECTURE.md` Mermaid diagrams | Deployed Supabase/Render/Vercel, ran the 25-intent live eval, verified incognito/voice/SSE/Claude flows, rotated credentials, and reviewed final docs |

*(Note: AI suggestions were not accepted blindly — every phase was tested against the live database, real MCP client, or deployed browser app, and errors such as hallucinated `"pizza"` results, `HTTP 413` payloads, and `synthesis-failed` TTS errors were caught during live testing and fixed.)*

---

Detailed setup, env variables & walkthrough notes: **[backend/README.md](backend/README.md)** · Dataset reference: **[dataset/README.md](dataset/README.md)**
