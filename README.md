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
- **Genie Web App (`backend/app/genie/`, `frontend/`)** — LangGraph agent, configurable LLM (`groq` \| `gemini` \| `huggingface`), per-turn MCP client, deterministic Confirmation Gate, live SSE chat & order tracking, past-order preference memory, React + Vite UI with Markdown tables, **Voice (English/Hinglish)**, **live IST time & weather suggestions**, **shareable Group Orders**, tabbed **Cart / Tracking / Tools / Group**, and per-user persisted history.

See **[ARCHITECTURE.md](ARCHITECTURE.md)** for system, agent, confirmation, ER, and lifecycle diagrams.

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

## Status

| Requirement | Status |
|---|---|
| **M1–M6** (Auth, Commerce API, Remote MCP, Genie Agent, Code Guardrails, 25/25 Evals) | Done |
| **G1** Streaming + Tool Trace · **G2** Past-Order Memory · **G3** Live Order Tracking (SSE in chat) | Done |
| **Bonus:** Voice Ordering · Hinglish · Group Orders (shared link) · Time-of-Day & Weather (\$0) | Done |

Detailed setup, env variables & walkthrough notes: **[backend/README.md](backend/README.md)** · Dataset reference: **[dataset/README.md](dataset/README.md)**
