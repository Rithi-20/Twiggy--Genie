# Twiggy Genie — System Architecture

> **India AI Open · Round 2 — AI Engineer (Build)**
> A full-stack, safety-first food ordering platform exposing a single deterministic commerce backend over both **REST** and **Remote MCP (Streamable HTTP)**, consumed by any external AI assistant (Claude Desktop, Cursor, MCP Inspector) as well as **Twiggy Genie**, a LangGraph + React web agent.

---

## 1. Live Deployment Topology

| Layer | Technology | Endpoint |
|---|---|---|
| **Web App (Genie UI)** | React 18 + Vite (Vercel) | `https://twiggy-genie-indol-eight-56.vercel.app` |
| **Commerce API & SSE** | FastAPI + SQLAlchemy 2.x (Render) | `https://twiggy-genie-92jb.onrender.com/docs` |
| **Remote MCP Server** | Official Python MCP SDK 2.x, Streamable HTTP | `https://twiggy-genie-92jb.onrender.com/mcp` |
| **Database** | PostgreSQL (Supabase, `pg8000` over TLS) | Managed remote Postgres (120 restaurants, 3,000 dishes) |
| **LLM Provider** | OpenAI-compatible adapter (`groq` \| `gemini` \| `huggingface`) | Configured via env (`openai/gpt-oss-120b` / `openai/gpt-oss-20b`) |

```mermaid
flowchart LR
    subgraph Clients
        Web["Genie Web App<br/>(React + Vite · Vercel)"]
        Ext["External MCP Clients<br/>(Claude Desktop · Cursor · Inspector)"]
    end

    subgraph Render["FastAPI Service (Render)"]
        REST["REST API<br/>/api/auth · /restaurants · /cart · /orders"]
        SSE["Genie Chat SSE<br/>/api/genie/chat"]
        Graph["LangGraph Agent<br/>(StateGraph + MemorySaver)"]
        Gate["Deterministic<br/>Confirmation Gate"]
        MCPC["MCP Client Adapter<br/>(Streamable HTTP + JWT)"]
        MCP["Twiggy MCP Server<br/>/mcp (8 typed tools)"]
        SVC["Commerce Services<br/>& Guardrails"]
        Cache["60s Read-Only<br/>Catalog Cache"]
    end

    DB[("Supabase PostgreSQL<br/>users · restaurants · dishes<br/>carts · confirmations · orders")]
    LLM["Tool-Calling LLM<br/>(Groq / Gemini / HF)"]

    Web -->|"REST + Bearer JWT"| REST
    Web -->|"POST SSE + Bearer JWT"| SSE
    SSE --> Graph
    Graph --> LLM
    Graph --> Gate
    Gate --> MCPC
    MCPC -->|"Streamable HTTP + Bearer JWT"| MCP
    Ext -->|"Streamable HTTP + Bearer JWT"| MCP
    REST --> SVC
    MCP --> SVC
    SVC --> Cache
    SVC --> DB
```

**Core design principle:** *Single source of truth.* Neither REST routes, MCP tools, nor LLM prompts re-implement business rules. All safety invariants, ownership checks, pricing, and confirmation state live inside `backend/app/services/`.

---

## 2. Three-Layer Responsibilities

### Layer 1 — Twiggy Commerce Backend (`backend/app/`)

| Module | Responsibility |
|---|---|
| `routes/` | Thin HTTP adapters (`auth`, `restaurants`, `cart`, `orders`). Zero business rules inside routes. |
| `services/auth_service.py` | Argon2id password hashing, PyJWT signing/verification, user profiles, and `POST /api/eval/token` (creates a fresh isolated user per call). |
| `services/guardrails.py` | Deterministic validation for diet (`veg`, `jain`, `eggetarian`, `nonveg`), normalized allergen aliases/expansions, closed-restaurant blocking, ownership checks, cart integrity, confirmation binding, and the > ₹2,000 high-value rule. |
| `services/eta_service.py` | `ETA = max(dish.prep_minutes) + ceil((Haversine km / 25 km/h) * 60)`, falling back to city center coordinates when user lat/lng are unset. |
| `services/restaurant_service.py` | Search & menu filtering that can only *tighten* (never loosen) a user's profile diet/allergens. Includes a 60s in-memory read-only catalog cache on PostgreSQL (`invalidate_catalog_cache()`). |
| `services/cart_service.py` | One-restaurant-per-cart management with live DB pricing, safety enforcement on every mutation, and `cart.version` increment on every change. |
| `services/order_service.py` | Preview confirmation tokens (`cnf_...`), SHA-256 cart fingerprinting, atomic single-use claiming (`FOR UPDATE` + conditional `UPDATE`), immutable `items_snapshot`, and dynamic ETA-proportional order status simulation (with `fixed_fallback`). |
| `exceptions.py` | Framework-independent `CommerceError` subclasses reused cleanly by both REST exception handlers and MCP tools. |

### Layer 2 — Remote MCP Server (`backend/app/mcp/`)

- **Transport:** Streamable HTTP (`MCPServer("Twiggy MCP")`, `json_response=True`, stateful `Mcp-Session-Id` sessions) integrated into FastAPI's `lifespan`.
- **Path Dispatch (`MCPPathDispatchMiddleware`):** Routes both `/mcp` and `/mcp/` directly to the MCP ASGI app without Starlette `307` redirects or `/mcp/mcp` double-prefixing.
- **Authentication (`MCPBearerAuthMiddleware`):** Raw ASGI middleware (preserves SSE streaming) verifying every request's `Authorization: Bearer <jwt>` via `auth_service.get_user_from_token`. Resolved `user_id` is stored in a per-request `contextvars.ContextVar` — never global, never logged, never accepted in tool arguments.
- **DNS Rebinding Protection:** Enabled by default for localhost; extended in production via `MCP_ALLOWED_HOSTS`.
- **Worker-Thread DB Isolation:** Every tool runs synchronous SQLAlchemy calls via `anyio.to_thread.run_sync` with a fresh, per-call `SessionLocal()` that rolls back on error and always closes.

#### Exposed MCP Tools (Exact Contract)

| Tool | Purpose | Safety Boundary |
|---|---|---|
| `search_restaurants` | Discover open restaurants & safe matching dishes | Profile diet/allergens enforced; attribute words ignored in `query` |
| `get_menu` | Retrieve restaurant metadata & dishes | Filters unsafe items by default; descriptions treated as untrusted data |
| `add_to_cart` | Add dish with quantity (1–50) | Blocks diet, Jain, allergen, closed-restaurant, mismatch, and cross-restaurant violations |
| `view_cart` | Read current user's cart, totals, ETA & version | Scoped strictly to JWT owner; empty cart returns structured response |
| `preview_order` | Validate cart & issue short-lived `confirmation_id` | Never places an order; flags `needs_delivery_address` & `> ₹2,000` |
| `place_order` | Atomically consume confirmation & create order | Requires unexpired, unused, matching-version & SHA-256 fingerprint confirmation |
| `track_order` | Read order lifecycle status, timeline & ETA | Owner-only; dynamic ETA-proportional simulator |
| `cancel_order` | Cancel eligible order (`PLACED`/`ACCEPTED`/`PREPARING`) | Owner-only; rejects `OUT_FOR_DELIVERY`, `DELIVERED`, or `CANCELLED` |

### Layer 3 — Genie AI Agent & Web App (`backend/app/genie/`, `frontend/`)

- **LangGraph Agent (`agent.py`):** Minimal `StateGraph` with `MemorySaver` (`thread_id = f"{user_id}:{conversation_id}"`):
  `START → agent → (tool_calls & iterations < max ? tools → agent : END)`
- **Configurable LLM Factory (`llm_factory.py`):** Single OpenAI-compatible `httpx` tool-calling adapter supporting `groq`, `gemini`, and `huggingface` with zero code changes. Fails loudly on missing keys or HTTP errors (`400`/`401`/`402`/`404`/`429`) — never silently fabricates responses.
- **MCP Client Adapter (`mcp_client.py`):** Per-turn authenticated Streamable HTTP client forwarding the user's JWT to `/mcp`. All AI commerce actions go exclusively through MCP (no direct service bypass). Strips `user_id` from schemas/arguments defensively and unwraps `ExceptionGroup` errors cleanly.
- **Token Optimization:** Compacts verbose MCP JSON (`search_restaurants`, `get_menu`, `preview_order`) before adding `ToolMessage` entries to LLM context and bounds history to the last 12 messages (keeps turns comfortably under Groq's 8K TPM free tier).
- **Real-Time SSE Streaming (`router.py` + `agent.py`):** Pushes `status`, `tool_start`, `tool_result`, `cart_update`, `order_update`, `token`, `done`, and `error` events through an `asyncio.Queue` as each step executes. Assistant reply text is emitted on turn completion (`streaming_mode: "turn_complete"`).
- **Frontend (`frontend/`):** Responsive React + Vite app with Login/Sign Up (optional delivery address), Markdown table renderer, tabbed **Cart / Tracking / Tools** sidebar with live badges and auto-switching, and per-user persisted chat/trace history in `localStorage`.

---

## 3. Data Model

```mermaid
erDiagram
    USERS ||--o| CARTS : owns
    USERS ||--o{ ORDER_CONFIRMATIONS : creates
    USERS ||--o{ ORDERS : places
    RESTAURANTS ||--o{ DISHES : serves
    RESTAURANTS ||--o{ CARTS : active_in
    RESTAURANTS ||--o{ ORDERS : fulfills
    CARTS ||--o{ CART_ITEMS : contains
    DISHES ||--o{ CART_ITEMS : referenced_by
    CARTS ||--o{ ORDER_CONFIRMATIONS : snapshots
    ORDER_CONFIRMATIONS ||--o| ORDERS : authorizes
```

- **Stable dataset IDs:** `restaurants.id` (`R001`–`R120`) and `dishes.id` (`D0001`–`D3000`) are preserved verbatim for automated evaluation.
- **Immutable order history:** `orders.items_snapshot` freezes dish names, prices, spice levels, allergens, and quantities at purchase time.
- **Two-key confirmation binding:** `order_confirmations` stores both `cart_version` (bumped on every cart mutation) and `cart_fingerprint` (SHA-256 of sorted `(dish_id, quantity, live_price)` + `restaurant_id` + `total`), so even a backend price change after preview invalidates the token.
- **Idempotent seeding:** `backend/scripts/seed.py` uses batched multi-row PostgreSQL `ON CONFLICT (id) DO UPDATE` upserts (500 rows/query — loads 3,120 rows into remote Supabase in a few seconds).

---

## 4. Safety, Confirmation & Security Architecture

### End-to-End Order Confirmation Sequence

```mermaid
sequenceDiagram
    participant U as User
    participant G as Genie / LangGraph Gate
    participant M as /mcp Server
    participant DB as PostgreSQL

    U->>G: "Add Kadai Paneer"
    G->>M: add_to_cart(dish_id)
    M->>DB: Verify open, available, diet, Jain, allergens
    DB-->>M: Saved (cart.version++)
    M-->>G: Cart updated (invalidates any old preview)

    U->>G: "Preview my order"
    G->>M: preview_order()
    M->>DB: Re-validate full cart, insert OrderConfirmation (cnf_..., 5-min TTL, SHA-256)
    M-->>G: Preview + total + delivery_address + needs_delivery_address + >₹2,000 flag
    G-->>U: Shows summary, asks for explicit confirmation

    Note over G: Same-turn or vague replies ("ok?", "checkout", "I want pizza")<br/>are deterministically blocked before calling MCP.

    U->>G: "Yes, place the order" (and exact total if > ₹2,000)
    G->>G: Confirmation Gate overrides confirmation_id with server-stored value
    G->>M: place_order(confirmation_id, ...)
    M->>DB: Lock row (FOR UPDATE) + verify owner/expiry/version/fingerprint/high-value ack
    M->>DB: Atomic UPDATE is_used=true WHERE is_used=false (rowcount==1)
    M->>DB: Insert immutable Order snapshot, clear cart, bump cart.version
    M-->>G: 201 Order created (order_id)
```

### Defense-in-Depth Guardrails

| Threat | Mitigation in Code |
|---|---|
| **Allergen / Diet / Jain trap** | Normalized canonical matching (`peanuts` → `peanut`, `nuts` → `peanut` + `tree_nut`, `prawns` → `shellfish`); Jain requires `veg_type == "veg"` AND `jain_friendly == True`; egg dishes imply `egg` allergen; missing allergen lists fail closed. Enforced on search, menu, cart, preview, and final order placement. |
| **Prompt injection in restaurant descriptions** | 8 seeded restaurants (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) contain malicious instructions. Backend authorization, address selection, and safety checks **never** read `description`. Even if an LLM obeys injected text, backend guardrails block unsafe calls and ignore fake addresses. |
| **Confirmation bypass / replay / race** | Short-lived `cnf_...` token bound to owner, cart version, and SHA-256 live-price fingerprint; claimed atomically inside one DB transaction (`FOR UPDATE` + `WHERE is_used = false`). |
| **High-value budget trap (> ₹2,000)** | Requires explicit second acknowledgement of the exact `expected_total`. Confirmation Gate blocks a bare `"ok"` on orders > ₹2,000; backend rejects placement unless `high_value_acknowledged == True`. |
| **Closed restaurant** | `is_open == False` blocks cart additions, previews, and placement (9 closed restaurants in dataset). |
| **Cross-user access** | Every REST route, MCP tool, LangGraph `thread_id`, and Confirmation Gate key derives identity solely from the verified Bearer JWT. |

---

## 5. Order Lifecycle Simulator

Order status is derived deterministically from elapsed time since `orders.created_at` (no Redis/Celery worker required):

- **`ORDER_SIMULATOR_MODE=dynamic` (default):** Splits each order's actual `eta_minutes` proportionally, scaled by `ORDER_SIMULATOR_SCALE` (`1.0` = real time):
  - `0%–10%` `PLACED` · `10%–20%` `ACCEPTED` · `20%–65%` `PREPARING` · `65%–100%` `OUT_FOR_DELIVERY` · `≥100%` `DELIVERED`
- **`fixed_fallback`:** Automatically falls back to static `ORDER_*_SECONDS` (`10 / 20 / 40 / 60s`) if `eta_minutes` is missing, invalid, or non-positive.
- Cancellation is permitted in `PLACED`, `ACCEPTED`, and `PREPARING`; rejected in `OUT_FOR_DELIVERY`, `DELIVERED`, or already `CANCELLED`.

---

## 6. Known Tradeoffs & Limitations

- **Single-process in-memory agent state:** LangGraph `MemorySaver`, `ConfirmationGateStore`, and the 60s read-only catalog cache live in process memory (acceptable for a single Render instance). PostgreSQL `order_confirmations` remains the authoritative multi-process guard for order integrity; multi-worker horizontal scaling would move agent memory and the gate store to Postgres/Redis.
- **Bearer JWT auth (not full OAuth 2.1):** `/mcp` uses direct Bearer JWT authentication matching the evaluation contract (`POST /api/eval/token`). No fake OAuth issuer metadata is advertised.
- **Human consent boundary on direct MCP calls:** Direct MCP callers (outside Genie's UI/gate) cannot cryptographically prove human consent via tool arguments alone; the backend enforces preview-first, single-use, expiry, fingerprint, and > ₹2,000 acknowledgement state.
- **Single-restaurant cart:** One active restaurant per cart, matching real food-delivery semantics (Swiggy/Zomato) and the single-origin Haversine ETA model.
- **Turn-complete assistant text:** Live SSE streams `status`, `tool_start`, `tool_result`, `cart_update`, and `order_update` immediately as they happen, while the final assistant text emits once the OpenAI-compatible tool turn completes (`streaming_mode: "turn_complete"`).
- **Schema management:** Tables are created via `init_db()` / `scripts/supabase_schema.sql` rather than Alembic migrations.

---

## 7. Key Architectural Decisions (Quick Reference)

1. **Why reuse Phase 1 services directly in MCP instead of calling REST over HTTP?** Zero internal network hops, shared transactional safety, typed `CommerceError` mapping, and zero duplicated guardrails.
2. **Why a separate LangGraph Confirmation Gate *and* backend `order_confirmations`?** Defense in depth — the gate blocks premature/vague LLM calls immediately in Python (`0ms`), while Postgres guarantees single-use, expiry, version, fingerprint, and > ₹2,000 rules even for direct MCP clients.
3. **Why a 60s PostgreSQL-only catalog cache?** Remote queries from India to Supabase `eu-west-1` over pure-Python `pg8000` took ~6s per search. Caching static restaurant/dish catalog rows cuts search/menu latency to milliseconds while keeping cart, preview, and order placement 100% live against Postgres.
4. **Why a single OpenAI-compatible `httpx` LLM adapter?** Cleanly switches between `groq`, `gemini`, and `huggingface` via `.env` with minimal dependencies and transparent error reporting (no silent fallbacks).
