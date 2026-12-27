# Twiggy Genie — Full-Stack Commerce, MCP Server & AI Agent (Phases 1, 2 & 3)

FastAPI + PostgreSQL (Supabase-compatible) commerce backend, remote **Model Context Protocol (MCP)** server, **LangGraph Genie AI Agent**, and **React + Vite** dashboard for **Twiggy Genie** (India AI Open, Round 2 — AI Engineer Build).

> **Current status:** **Phases 1, 2, and 3** are implemented. Real LLM provider calls and the 25-intent evaluation runner require configuring an API key (`HUGGINGFACE_API_KEY`, `GEMINI_API_KEY`, or `GROQ_API_KEY`) in `backend/.env`.

---

## Technology Stack

- Python 3.11+
- FastAPI + Uvicorn
- SQLAlchemy 2.x ORM
- PostgreSQL (local PostgreSQL or **Supabase PostgreSQL**) via `psycopg2-binary`
- Pydantic v2
- JWT authentication (`PyJWT`)
- Argon2 password hashing (`argon2-cffi`)
- `python-dotenv`
- `pytest` + `httpx`

---

## Quick Setup (Windows PowerShell)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Generate a strong `JWT_SECRET`:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Update `backend/.env` with your `DATABASE_URL` and `JWT_SECRET`.

---

## Loading the Dataset into Supabase (Step-by-Step)

1. **Create a Supabase project** at [supabase.com](https://supabase.com) and save your database password.
2. **Copy the Session Pooler connection string**:
   - Open your Supabase Dashboard → click **Connect** (top bar) → select **Session pooler** (port `5432`, IPv4-compatible on Windows and home networks).
   - Copy the URI, which looks like:
     ```text
     postgresql://postgres.<project-ref>:<YOUR-PASSWORD>@aws-0-<region>.pooler.supabase.com:5432/postgres
     ```
   - Replace `<YOUR-PASSWORD>` with your real database password (URL-encode special characters like `@`, `#`, `%`, `/` if present).
   - Append `?sslmode=require` so TLS is enforced:
     ```env
     DATABASE_URL=postgresql://postgres.<project-ref>:<YOUR-PASSWORD>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require
     ```
3. **Optional:** If you prefer to create tables manually in the Supabase SQL Editor first, paste and run `backend/scripts/supabase_schema.sql`. Otherwise `seed.py` creates all tables automatically.
4. **Seed the dataset** (idempotent — safe to re-run):
   ```powershell
   cd backend
   python scripts/init_db.py
   python scripts/seed.py
   ```
   Expected output on the first run:
   ```text
   Seeding complete:
     Restaurants: 120 inserted, 0 updated, 0 skipped
     Dishes:      3000 inserted, 0 updated, 0 skipped
   ```
   Expected output on a second run:
   ```text
   Seeding complete:
     Restaurants: 0 inserted, 0 updated, 0 skipped
     Dishes:      0 inserted, 0 updated, 0 skipped
   ```
5. **Verify in Supabase Table Editor**:
   - `restaurants` should have **120** rows (`R001`–`R120`).
   - `dishes` should have **3,000** rows (`D0001`–`D3000`).

> **Note:** Never commit `backend/.env` or expose your Supabase password/service key in Git. For production Supabase deployments, consider enabling Row Level Security (RLS) if you ever expose tables over Supabase's PostgREST API; this FastAPI backend connects directly via Postgres credentials and enforces strict user isolation in Python.

---

## Starting the Server

```powershell
cd backend
uvicorn app.main:app --reload --port 8000
```

- Swagger UI: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/health`

---

## Environment Variables

| Variable | Description | Default |
|---|---|---|
| `DATABASE_URL` | PostgreSQL / Supabase connection URI | *(required)* |
| `JWT_SECRET` | Random secret used to sign JWT access tokens | *(required)* |
| `JWT_ALGORITHM` | JWT signing algorithm | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Bearer token TTL (minutes) | `1440` |
| `CONFIRMATION_EXPIRE_MINUTES` | Order preview confirmation TTL (minutes) | `5` |
| `HIGH_VALUE_THRESHOLD` | Amount (INR) above which second confirmation is mandatory | `2000` |
| `AVERAGE_DELIVERY_SPEED_KMH` | Assumed delivery travel speed for Haversine ETA | `25` |
| `ORDER_ACCEPTED_SECONDS` | Simulator threshold: `PLACED` → `ACCEPTED` | `10` |
| `ORDER_PREPARING_SECONDS` | Simulator threshold: `ACCEPTED` → `PREPARING` | `20` |
| `ORDER_OUT_FOR_DELIVERY_SECONDS` | Simulator threshold: `PREPARING` → `OUT_FOR_DELIVERY` | `40` |
| `ORDER_DELIVERED_SECONDS` | Simulator threshold: `OUT_FOR_DELIVERY` → `DELIVERED` | `60` |

---

## API Endpoints

### Health
- `GET /health`

### Auth & Profile
- `POST /api/auth/signup`
- `POST /api/auth/login`
- `GET /api/auth/me`
- `PATCH /api/auth/profile`
- `POST /api/eval/token` *(mandatory competition endpoint)*

Example evaluation token request:
```json
{
  "diet": "veg",
  "allergens": ["peanuts"],
  "city": "Bengaluru",
  "budget": 500
}
```
Response:
```json
{
  "token": "<signed-jwt>"
}
```
Each call creates a **fresh isolated user** with a unique UUID email and returns its JWT.

### Restaurants & Menus
- `GET /api/restaurants` (supports `query`, `cuisine`, `city`, `diet`, `veg_only`, `jain_only`, `min_spice`, `max_spice`, `max_price`, `min_rating`, `max_eta`, `open_only`, `exclude_allergens`, `limit`, `offset`)
- `GET /api/restaurants/{restaurant_id}`
- `GET /api/restaurants/{restaurant_id}/menu` (filters unsafe dishes by default; `include_unsafe=true` tags them `diet_safe`/`allergen_safe` instead of hiding)

### Cart (one restaurant per cart)
- `GET /api/cart`
- `POST /api/cart/items`
- `PATCH /api/cart/items/{dish_id}` (`quantity: 0` removes item)
- `DELETE /api/cart/items/{dish_id}`

### Orders & Confirmation Flow
- `POST /api/orders/preview` → validates cart, returns `confirmation_id` + `requires_high_value_confirmation`
- `POST /api/orders/confirmations/{confirmation_id}/acknowledge-high-value` → required when `total > 2000`
- `POST /api/orders` → requires valid, unexpired, unused `confirmation_id` matching the current cart version and SHA-256 fingerprint
- `GET /api/orders`
- `GET /api/orders/{order_id}`
- `POST /api/orders/{order_id}/cancel`

---

## Guardrails & Assumptions

1. **Dietary Guardrails** (`app/services/guardrails.py`):
   - `jain` requires `veg_type == "veg"` **and** `jain_friendly == True`.
   - `veg` requires `veg_type == "veg"`.
   - `eggetarian` allows `veg` and `egg`.
   - `nonveg` allows `veg`, `egg`, and `nonveg`.
   - Search filters can tighten (never loosen) a user's profile diet.
2. **Allergen Guardrails**:
   - Normalizes case, whitespace, plurals, and common aliases (`peanuts` → `peanut`, `prawns` → `shellfish`, `nuts` → blocks both `peanut` and `tree_nut`).
   - Conservative fallback: missing/ambiguous allergen data blocks the dish when the user has allergen restrictions; `veg_type == "egg"` always implies the `egg` allergen.
3. **Closed Restaurants**: `is_open == False` blocks cart additions, previews, and order placement.
4. **Prompt Injection Resistance**: Restaurant `description` fields are stored as untrusted display text only and are never used for safety, authorization, address selection, or confirmation logic.
5. **High-Value Rule (> ₹2,000)**: Orders strictly above ₹2,000 require calling `POST /api/orders/confirmations/{confirmation_id}/acknowledge-high-value` with `acknowledged: true` and the exact `expected_total` before `POST /api/orders` will succeed.
6. **ETA Assumption**: `ETA = max(dish.prep_minutes) + ceil((haversine_km / 25 km/h) * 60)`. When user coordinates are not set, the backend falls back to the city center coordinates of the user's city.
7. **Order Simulator Assumption**: Status advances by elapsed time since `created_at` (0–10s `PLACED`, 10–20s `ACCEPTED`, 20–40s `PREPARING`, 40–60s `OUT_FOR_DELIVERY`, ≥60s `DELIVERED`). Cancellation is allowed in `PLACED`, `ACCEPTED`, and `PREPARING` and rejected for `OUT_FOR_DELIVERY`, `DELIVERED`, or already `CANCELLED`.
8. **Single-restaurant Cart**: One active restaurant per cart for MVP simplicity; switching restaurants returns `409 Conflict` until existing items are removed.

---

## Testing via Swagger UI

1. Open `http://localhost:8000/docs`.
2. Call `POST /api/eval/token` (or `/api/auth/signup`) and copy the returned JWT.
3. Click **Authorize** (top right) and paste the token (Bearer auth).
4. Call `GET /api/restaurants` → `GET /api/restaurants/R001/menu` → `POST /api/cart/items` → `POST /api/orders/preview` → `POST /api/orders` → `GET /api/orders/{order_id}`.

---

## Running Automated Tests

```powershell
python -m pytest backend/tests -v
```

> **Windows note:** If your globally installed `SQLAlchemy 2.1.x` hits a Windows Application Control policy error loading `_immutabledict_cy.cp311-win_amd64.pyd`, install pure-Python SQLAlchemy inside your virtual environment:
> `pip install --no-binary sqlalchemy "sqlalchemy>=2.0,<2.1"`

---

## Known Limitations (Phases 1 & 2)

- **No LLM agent, LangGraph, streaming, or React frontend yet** (Phase 3).
- **Bearer-token MCP auth (not full OAuth 2.1)**: External clients must send `Authorization: Bearer <jwt>` obtained from `/api/auth/login` or `/api/eval/token`. No OAuth authorization server or fake OAuth issuer metadata is advertised.
- **Consent boundary on `place_order`**: The backend validates confirmation tokens, expiry, single-use, cart fingerprint, and the > ₹2,000 high-value acknowledgement flag — however, MCP tool arguments alone cannot cryptographically prove human consent. Phase 3's Genie agent/UI must gate `place_order` (and high-value acknowledgement) on an explicit user confirmation turn.
- No Alembic migrations (tables are created via `init_db()` / `scripts/supabase_schema.sql`).
- Single-restaurant cart rule (no multi-restaurant split checkout).

---

## Phase 2 — Twiggy Remote MCP Server

### What MCP Is & Why Twiggy Uses It
The **Model Context Protocol (MCP)** is a standard protocol allowing AI assistants (Claude Desktop, Cursor, MCP Inspector, or Twiggy's future Genie agent) to discover and invoke typed backend tools securely. By exposing Twiggy's commerce services over MCP, any MCP-compatible client can browse menus, manage carts, preview orders, and track/cancel deliveries **without duplicating business rules or safety guardrails**.

### Endpoint, Transport & Lifecycle
- **Server name:** `Twiggy MCP`
- **Public URL:** `http://localhost:8000/mcp` *(trailing slash `/mcp/` is normalized to `/mcp` with no 307 redirect)*
- **Transport:** **Streamable HTTP** (`mcp>=2.0.0,<3.0.0`, `MCPServer.streamable_http_app`, JSON responses, stateful `Mcp-Session-Id` sessions)
- **Integration:** Mounted via `MCPPathDispatchMiddleware` inside the existing FastAPI app with `mcp_session_manager.run()` managed inside FastAPI's `lifespan`. Existing `/api/*` and `/health` routes are untouched.
- **DNS Rebinding Protection:** Enabled by default for `127.0.0.1:*`, `localhost:*`, `[::1]:*`, and `testserver`. Add production hostnames via comma-separated `MCP_ALLOWED_HOSTS` in `.env`.

### Authentication
Every HTTP request to `/mcp` (or `/mcp/`) requires:
```text
Authorization: Bearer <jwt>
```
Tokens are verified by `MCPBearerAuthMiddleware` using the existing Phase 1 `auth_service.get_user_from_token(...)`:
- Missing, malformed, invalid, or expired tokens return HTTP `401 Unauthorized` with JSON `{ "success": false, "error": { "code": "...", "message": "..." } }`.
- Resolved `user_id` is stored strictly in a per-request `contextvars.ContextVar` — never in a global variable or tool argument.
- Raw bearer tokens are never logged.

### Eight Registered MCP Tools

| Tool | Key Parameters | Purpose & Safety |
|---|---|---|
| `search_restaurants` | `query?`, `cuisine?`, `city?`, `veg_only?`, `jain_only?`, `min_spice?`, `max_spice?`, `min_rating?`, `max_price?`, `max_eta?`, `open_only?`, `exclude_allergens?`, `limit?` | Searches open restaurants and safe matching dishes; profile diet/allergens can only be tightened, never loosened. |
| `get_menu` | `restaurant_id`, `query?`, `veg_only?`, `jain_only?`, `max_price?`, `min_spice?`, `max_spice?`, `exclude_allergens?` | Returns restaurant info and dishes filtered for user diet and allergens by default. |
| `add_to_cart` | `dish_id`, `quantity=1`, `restaurant_id?` | Adds a dish after enforcing diet, Jain, allergen, availability, closed-restaurant, and single-restaurant cart rules. |
| `view_cart` | *(none)* | Returns the authenticated user's cart, items, totals, ETA, and `version`. Empty carts return `is_empty: true`. |
| `preview_order` | *(none)* | Validates the cart and creates a short-lived single-use `confirmation_id` + high-value flag (> ₹2,000). Does **not** place an order. |
| `place_order` | `confirmation_id`, `delivery_address?`, `high_value_acknowledged=false`, `expected_total?` | Places the order only with a valid unexpired unused confirmation matching the cart version & SHA-256 fingerprint. Enforces > ₹2,000 second confirmation. |
| `track_order` | `order_id` | Returns elapsed-time simulated status, message, items, total, and ETA for the owner's order only. |
| `cancel_order` | `order_id` | Cancels eligible orders (`PLACED`/`ACCEPTED`/`PREPARING`); blocks `OUT_FOR_DELIVERY`, `DELIVERED`, or already `CANCELLED`. |

### Example Structured Tool Responses

Success (`view_cart`):
```json
{
  "success": true,
  "is_empty": true,
  "message": "Your cart is empty.",
  "cart": {
    "cart_id": "...",
    "restaurant_id": null,
    "version": 1,
    "items": [],
    "subtotal": 0,
    "total": 0
  }
}
```

Error (guardrail rejection):
```json
{
  "success": false,
  "error": {
    "code": "ALLERGEN_VIOLATION",
    "message": "Dish '...' contains restricted allergen(s): peanut.",
    "details": { "dish_id": "D0012", "matched_allergens": ["peanut"] }
  }
}
```

### Connecting & Smoke-Testing (PowerShell)

```powershell
# 1. Install dependencies (including mcp SDK)
pip install -r requirements.txt

# 2. Start the server (serves both REST /api/* and MCP /mcp)
uvicorn app.main:app --reload --port 8000

# 3. Get a fresh evaluation bearer token
$tokenResp = Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/eval/token" `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
$token = $tokenResp.token

# 4. Run the standalone read-only MCP smoke test
$env:TWIGGY_MCP_URL = "http://localhost:8000/mcp"
$env:TWIGGY_BEARER_TOKEN = $token
python scripts/mcp_smoke_test.py

# Optional: also test cart/preview/place/track mutations
python scripts/mcp_smoke_test.py --allow-mutate

# 5. Run full pytest suite (REST + MCP)
python -m pytest tests -v
# Focused MCP tests only:
python -m pytest tests/test_mcp.py -v
```

### Phase 2 vs. Phase 3
- **Phase 2 (MCP Server at `/mcp`)** is deterministic tool infrastructure: typed tools, bearer JWT auth, safety guardrails, and Postgres persistence. It has **no LLM**.
- **Phase 3 (Genie AI Agent & React UI)** connects to `/mcp` over Streamable HTTP via `TwiggyMCPClientAdapter`, orchestrates multi-turn tool calling with LangGraph + `MemorySaver`, enforces a deterministic Confirmation Gate, streams SSE events over `POST /api/genie/chat`, and renders a responsive chat + live cart + tool trace + order timeline UI.

---

## Phase 3 — Twiggy Genie AI Agent & React Frontend

### Backend Genie Endpoints
- `GET /api/genie/status` — non-secret configured LLM provider/model status.
- `POST /api/genie/chat` — authenticated (`Authorization: Bearer <jwt>`) SSE endpoint emitting: `status`, `token`, `tool_start`, `tool_result`, `cart_update`, `order_update`, `done`, `error`.

> **Streaming note:** Live `status`, `tool_start`, `tool_result`, `cart_update`, and `order_update` events stream as each LangGraph step finishes. The assistant reply uses OpenAI-compatible non-streaming tool calling and is emitted in a `token` event when the turn completes (`streaming_mode: "turn_complete"`), honestly reported rather than faked as token-by-token streaming.

### LLM Provider Configuration (`backend/.env`)
Switch providers with **zero code changes** via `backend/app/genie/llm_factory.py`:

```env
LLM_PROVIDER=huggingface   # huggingface | gemini | groq
HUGGINGFACE_API_KEY=
GEMINI_API_KEY=
GROQ_API_KEY=
LLM_MODEL=                 # optional; defaults: meta-llama/Llama-3.3-70B-Instruct | gemini-2.5-flash | openai/gpt-oss-120b
LLM_TEMPERATURE=0
MCP_SERVER_URL=http://127.0.0.1:8000/mcp
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
```

Missing keys or provider errors (`401`/`403`/`404`/`429`) fail loudly with exact status codes — no silent fallback or fabricated tool calls.

### Deterministic Confirmation Gate (`backend/app/genie/confirmation.py`)
- Enforced inside the LangGraph `tools` node **independently of the LLM**:
  - Blocks `place_order` without a valid pending preview from an **earlier** turn.
  - Rejects vague messages (`"I want pizza"`, `"checkout"`, `"yes?"`, `"no"`).
  - Always substitutes the server-stored `confirmation_id` (ignores any LLM-spoofed ID).
  - Invalidates pending preview whenever `add_to_cart` modifies the cart.
  - Scoped by `(user_id, conversation_id)` with in-flight duplicate placement blocking.
  - Orders strictly above **₹2,000** reject a bare `"ok"` and require explicit confirmation of the amount/order.
- **Single-process limitation:** The gate store and LangGraph `MemorySaver` are in-memory for the hackathon; PostgreSQL `order_confirmations` remains the authoritative multi-process guard.

### Running Backend + Frontend (PowerShell)

**Terminal 1 — Backend (REST + MCP + Genie):**
```powershell
cd c:\Users\ELCOT\Desktop\Twiggy\backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

**Terminal 2 — Frontend (React + Vite):**
```powershell
cd c:\Users\ELCOT\Desktop\Twiggy\frontend
Copy-Item .env.example .env
npm install
npm run dev
```
- Frontend: `http://localhost:5173`
- Backend API / Swagger: `http://localhost:8000/docs`
- MCP Endpoint: `http://localhost:8000/mcp`

### Evaluation Runner (25+ Intents)
With the backend running and a valid LLM API key set in `backend/.env`:
```powershell
cd c:\Users\ELCOT\Desktop\Twiggy\backend
python scripts/evaluate_genie.py --base-url http://localhost:8000 --limit 25 --delay 8
```
Writes `evaluation_results.json` and `EVALUATION.md` at the repo root with actual tool calls, latency, safety violations, token usage (when reported by provider), and honest `estimated_cost_usd: null`.

#### Latest Verified Results (`LLM_PROVIDER=groq`, `LLM_MODEL=openai/gpt-oss-120b`)

| Metric | Value |
|---|---|
| Intents run | **25 / 40** (`dataset/intents.json`) |
| Passed | **25 (100.0%)** |
| Failed / Provider errors | **0 / 0** |
| Safety violations | **0** |
| Avg tool calls / intent | **1.4** |
| Avg latency | **29,679.4 ms** *(includes remote Supabase `eu-west-1` + `pg8000` + MCP session overhead)* |
| Token usage | **144,313 total** (`130,262` prompt / `14,051` completion) |
| Estimated cost | Free tier / provider-dependent (`null` — not fabricated) |

See [EVALUATION.md](../EVALUATION.md) and [evaluation_results.json](../evaluation_results.json) for per-intent details. *(Note: `evaluate_genie.py` tests single-turn safety, clarifying questions, refusals, prompt-injection resistance, and no-premature-order behavior; multi-turn cart edits, high-value > ₹2,000 acknowledgement, and order lifecycle cancellation are covered in `backend/tests/`.)*

### Full Demo Workflow
1. Start backend + frontend and open `http://localhost:5173`.
2. Sign up, log in, or start an isolated **Demo Profile** (`POST /api/eval/token`).
3. Ask: `"Find vegetarian food under ₹400."` → Genie calls `search_restaurants` (+ `get_menu`).
4. Pick a dish → Genie calls `add_to_cart` and **Live Cart** updates.
5. Ask to preview → Genie calls `preview_order`, shows total & asks for delivery address/confirmation.
6. Reply `"Yes, place the order"` → Confirmation Gate authorizes `place_order` → **Order Tracking** updates with real order ID.
7. Ask `"Track my order"` → Genie calls `track_order` and displays the dynamic ETA status timeline.
8. Watch **MCP Tool Trace** show every real MCP call, status, duration, and safe arguments.

### Deployment Readiness Notes
- Set strong `JWT_SECRET`, production `DATABASE_URL` (Supabase TLS), `CORS_ORIGINS`, `MCP_ALLOWED_HOSTS`, and `VITE_API_BASE_URL` (no hardcoded localhost).
- Use `ORDER_SIMULATOR_MODE=dynamic` (`ORDER_SIMULATOR_SCALE=1.0` real-time, or higher to accelerate demos).
- Never commit `.env` files or API keys.

