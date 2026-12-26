# Twiggy Genie — Order Food from Any AI Assistant over MCP

**India AI Open — Round 2, AI Engineer (Build)**

A full-stack food delivery platform built in three clean layers:
1. **Twiggy Commerce Backend** (`backend/app/`) — FastAPI, PostgreSQL (Supabase), SQLAlchemy 2.x, JWT auth (Argon2id), deterministic dietary/allergen/Jain/closed-restaurant guardrails, Haversine ETA, SHA-256 confirmation fingerprinting, > ₹2,000 high-value confirmation, and dynamic ETA-proportional order status simulator.
2. **Twiggy Remote MCP Server** (`backend/app/mcp/`) — Official Python MCP SDK (`mcp>=2.0.0`), Streamable HTTP at **`/mcp`**, per-user Bearer JWT auth, exposing exactly the **8 required tools**: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
3. **Genie AI Agent & React Web App** (`backend/app/genie/`, `frontend/`) — LangGraph `StateGraph` agent with configurable tool-calling LLM (`groq` | `gemini` | `huggingface`), per-turn authenticated MCP client adapter, deterministic Python Confirmation Gate, live SSE streaming, Markdown table chat UI, tabbed **Cart / Tracking / Tools** sidebar, and per-user persisted history.

---

## Quick Start

### 1. Backend (REST + MCP `/mcp` + Genie SSE `/api/genie/chat`)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Fill in DATABASE_URL (Supabase), JWT_SECRET, and one LLM key (GROQ_API_KEY / GEMINI_API_KEY / HUGGINGFACE_API_KEY)
python scripts/init_db.py
python scripts/seed.py
uvicorn app.main:app --reload --port 8000
```
- Swagger UI: `http://localhost:8000/docs`
- MCP endpoint: `http://localhost:8000/mcp`
- Health check: `http://localhost:8000/health`

### 2. Frontend (React + Vite)
```powershell
cd frontend
Copy-Item .env.example .env
npm install
npm run dev
```
Open `http://localhost:5173`.

### 3. Getting a Test Bearer Token (Required Eval Contract)
```powershell
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/eval/token" `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```
Returns `{"token": "..."}`, usable as `Authorization: Bearer <token>` on `/api/*` and `/mcp`.

---

## Evaluation Results (Live, 25 Intents)

Run against `dataset/intents.json` with `LLM_PROVIDER=groq`, `LLM_MODEL=openai/gpt-oss-120b`:

| Metric | Value |
|---|---|
| Intents evaluated | **25 / 40** |
| Task pass rate | **25 / 25 (100.0%)** |
| Failed / Provider errors | **0 / 0** |
| Safety violations | **0** |
| Avg tool calls / intent | **1.4** |
| Avg latency | **29,679.4 ms** |
| Total tokens | **144,313** (`130,262` prompt / `14,051` completion) |
| Estimated cost | Free tier (`null` — not fabricated) |

Full per-intent report: [EVALUATION.md](EVALUATION.md) · Raw JSON: [evaluation_results.json](evaluation_results.json)

Reproduce:
```powershell
cd backend
python scripts/evaluate_genie.py --base-url http://localhost:8000 --limit 25 --delay 8
```

---

## Requirements Checklist

| ID | Requirement | Status | Key Files |
|---|---|---|---|
| **M1** | Auth & profile (signup/login, address, diet, allergens, default budget, user isolation) | Implemented | `backend/app/routes/auth.py`, `backend/app/services/auth_service.py` |
| **M2** | Commerce API (search filters, Haversine ETA, menus, carts, closed-restaurant guard, order lifecycle simulator) | Implemented | `backend/app/services/restaurant_service.py`, `eta_service.py`, `cart_service.py`, `order_service.py` |
| **M3** | Remote MCP Server at `/mcp` (Streamable HTTP, Bearer JWT auth, exact 8 tools, confirmation ID required) | Implemented | `backend/app/mcp/server.py`, `auth.py`, `tools.py` |
| **M4** | Genie agent (multi-turn LangGraph, clarifying question when ambiguous, preview + wait for explicit "yes") | Implemented | `backend/app/genie/agent.py`, `confirmation.py`, `prompts.py` |
| **M5** | Guardrails in code (allergen, diet, Jain, closed restaurant, > ₹2,000 re-confirmation, prompt-injection isolation) | Implemented | `backend/app/services/guardrails.py`, `backend/app/genie/confirmation.py` |
| **M6** | Evaluation script (25+ intents, task success, violations, avg tool calls, latency, tokens/cost) | Implemented & run (25/25) | `backend/scripts/evaluate_genie.py`, `EVALUATION.md`, `evaluation_results.json` |
| **G1** | Streaming chat replies with readable tool-call trace | Implemented | `backend/app/genie/router.py`, `frontend/src/components/ToolTrace.jsx` |
| **G2** | Preference memory from past orders | Not implemented | — |
| **G3** | Live order tracking pushed over SSE | Partial (SSE `order_update` + manual refresh timeline) | `frontend/src/components/OrderStatus.jsx` |

---

## Connecting External MCP Clients (Verified on Claude Desktop)

With the backend running at `http://localhost:8000`, get a Bearer token from `POST /api/eval/token` (above), then add to `%APPDATA%\Claude\claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://localhost:8000/mcp", "--allow-http", "--header", "Authorization: Bearer ${TWIGGY_TOKEN}"],
      "env": { "TWIGGY_TOKEN": "<YOUR_TOKEN>" }
    }
  }
}
```

For **MCP Inspector**: select `Streamable HTTP`, URL `http://localhost:8000/mcp`, Bearer Token `<YOUR_TOKEN>`, click **Connect → List Tools**.

---

## Key Walkthrough Notes

- **Why `confirmation_id` lives in code (not the LLM):** LLMs can hallucinate IDs or be tricked by injected menu text (`R007`, `R023`, `R041`, etc.). Our backend binds every `cnf_...` token to `(user_id, cart_id, cart_version, SHA-256 fingerprint, expected_total, 5-min expiry, is_used)` with PostgreSQL `FOR UPDATE` + atomic conditional `UPDATE`, and the LangGraph Confirmation Gate separately blocks `place_order` on the same turn or on vague/negative messages.
- **How Genie decides to ask vs act:** When a request is ambiguous (`"something nice"`, `"make it two"` with an empty cart) or `needs_delivery_address` is true, Genie asks one concise question before mutating state; for clear read-only queries it calls `search_restaurants`/`get_menu` immediately.
- **Real bugs caught & fixed during live testing:**
  1. **`query="spicy"` returned 0 results** — fixed by ignoring pure attribute words (`spicy`, `veg`, `non veg`, `jain`, etc.) in `restaurant_service.py` and tightening tool/system prompts.
  2. **Invented `"pizza"` query** when the user asked for `"non veg"` — dataset has 0 pizza dishes; tightened prompt to forbid inventing cuisines and retry empty searches without `query`.
  3. **Token overflow (`HTTP 413` on Groq 8K TPM free tier)** — compacted tool outputs in `agent.py` (dropping `3,691` tokens total per search turn) and capped history window to 12 messages.
  4. **`mcp 2.4.1` 2-tuple unpack & `ExceptionGroup` masking** — updated `mcp_client.py` to unpack `streams[0], streams[1]` and unwrap `ExceptionGroup` cleanly.

---

## Documentation
- Detailed backend, MCP & Genie guide: [backend/README.md](backend/README.md)
- Architecture diagrams & design decisions: [ARCHITECTURE.md](ARCHITECTURE.md)
- Dataset overview: [dataset/README.md](dataset/README.md)
- Automated test suites: `backend/tests/test_api.py`, `backend/tests/test_mcp.py`, `backend/tests/test_genie.py`

> **Security:** Never commit `.env` files, database passwords, JWT secrets, or LLM API keys. See [.gitignore](.gitignore).

