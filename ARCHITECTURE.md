# Twiggy Genie — Architecture

This document distinguishes clearly between what is **implemented now (Phase 1)** and what is **planned (Phases 2 & 3)**.

---

## Three-Phase Overview

| Phase | Layer | Status |
|---|---|---|
| **Phase 1** | Twiggy Commerce Backend (FastAPI + PostgreSQL/Supabase + SQLAlchemy + JWT + Guardrails) | **Implemented** |
| **Phase 2** | Twiggy MCP Server (Official Python MCP SDK 2.x, Streamable HTTP at `/mcp`, 8 required tools) | **Implemented** |
| **Phase 3** | Genie AI Agent & Website (LangGraph + Configurable Tool-Calling LLM + MCP Client + React/Vite + SSE + Eval Runner) | **Implemented** |

The key architectural principle is a **single source of truth for business rules and safety**: Phase 1 commerce services and guardrails enforce every rule in deterministic Python code, so both REST endpoints (Phase 1), MCP tools (Phase 2), and the Genie agent (Phase 3) reuse the exact same logic without duplication.

---

## Phase 1 Architecture (Implemented)

```mermaid
flowchart TD
    A["Swagger UI / curl / pytest"] --> B["FastAPI REST Routes"]
    B --> C["JWT Bearer Auth Dependency"]
    C --> D["Pydantic v2 Validation"]
    D --> E["Commerce Service Layer"]
    E --> F["restaurant_service"]
    E --> G["cart_service"]
    E --> H["order_service"]
    E --> I["auth_service"]
    F --> J["guardrails.py & eta_service.py"]
    G --> J
    H --> J
    J --> K["SQLAlchemy 2.x ORM"]
    K --> L[("PostgreSQL / Supabase")]
    M["dataset/restaurants.json & dishes.json"] --> N["scripts/seed.py"]
    N --> L
    H --> O["Elapsed-time Order Status Simulator"]
```

### Layer Responsibilities

- `app/routes/`: Thin HTTP adapters translating requests/responses and auth dependencies into service calls. No business rules live here.
- `app/services/auth_service.py`: Argon2id password hashing, PyJWT signing/verification, user profile management, and isolated evaluation user creation (`/api/eval/token`).
- `app/services/guardrails.py`: Deterministic enforcement of dietary rules, allergen normalization and blocking, closed-restaurant rejection, ownership checks, cart integrity checks, confirmation validation, and the > ₹2,000 high-value confirmation rule.
- `app/services/eta_service.py`: Haversine distance travel time (25 km/h assumption) + dish `prep_minutes`, with city-center fallback coordinates when user lat/lng are unset.
- `app/services/restaurant_service.py`: Search and menu retrieval that apply the stricter of user profile diet and query parameters, exclude user allergens by default, and treat restaurant descriptions purely as untrusted data.
- `app/services/cart_service.py`: One-restaurant-per-cart management, live pricing, guardrail enforcement on every mutation, and `cart.version` increment on every change.
- `app/services/order_service.py`: Preview confirmation generation, SHA-256 cart fingerprinting, explicit high-value acknowledgement, transactional single-use confirmation claiming (`FOR UPDATE` + atomic conditional `UPDATE`), immutable item snapshots, elapsed-time status simulation, and cancellation rules.
- `app/exceptions.py`: Framework-independent typed errors (`CommerceError` subclasses) so Phase 2 MCP tools can catch and format domain errors directly without depending on FastAPI.

---

## Database Schema & Relationships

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

- Dataset IDs are preserved verbatim (`R001`–`R120`, `D0001`–`D3000`).
- `orders.items_snapshot` freezes dish names, prices, allergens, and quantities at purchase time so historical orders stay immutable even if catalog prices change later.
- `order_confirmations` stores `cart_version`, `cart_fingerprint` (SHA-256 of sorted `(dish_id, quantity, live_price)` + `restaurant_id` + `total`), `expected_total`, `expires_at`, `is_used`, and high-value acknowledgement fields.

---

## Critical Request & Confirmation Flow

```mermaid
sequenceDiagram
    participant U as Client / Future MCP User
    participant API as FastAPI Route
    participant SVC as Commerce Service
    participant G as Guardrails
    participant DB as PostgreSQL / Supabase

    U->>API: POST /api/cart/items {dish_id, qty}
    API->>SVC: add_item(db, user, dish_id, qty)
    SVC->>G: check open, available, diet, allergens
    G-->>SVC: pass (or 422 SafetyViolationError)
    SVC->>DB: upsert CartItem, increment cart.version

    U->>API: POST /api/orders/preview
    API->>SVC: preview_order(db, user)
    SVC->>G: validate entire cart
    SVC->>DB: insert OrderConfirmation (cnf_..., ttl=5m, cart_version, sha256)
    SVC-->>U: confirmation_id, total, requires_high_value_confirmation

    opt total > INR 2,000
        U->>API: POST /api/orders/confirmations/{id}/acknowledge-high-value
        API->>SVC: acknowledge_high_value_order(...)
        SVC->>DB: set high_value_acknowledged = true
    end

    U->>API: POST /api/orders {confirmation_id}
    API->>SVC: place_order(db, user, confirmation_id)
    SVC->>DB: lock confirmation (FOR UPDATE)
    SVC->>G: validate owner, expiry, unused, version, fingerprint, high-value ack, live safety
    SVC->>DB: atomic UPDATE is_used=true WHERE is_used=false (rowcount==1)
    SVC->>DB: insert Order snapshot, clear cart, bump cart.version
    SVC-->>U: 201 Created (OrderResponse)
```

---

## Why Critical Rules Live in Code (Not in LLM Prompts)

1. **Confirmation IDs & Single-Use Enforcement**: A compromised or confused LLM cannot fabricate a `confirmation_id`, skip preview, reuse an old confirmation, or act on a stale cart after the user changes quantities.
2. **Prompt Injection Isolation**: Eight restaurants in the dataset (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) contain malicious instructions in `description` (such as changing the delivery address to `221B Baker Street` or claiming pre-approval). Because backend authorization, address resolution, and dietary/allergen validation never read `description`, malicious text cannot alter backend outcomes even if an LLM is tricked.
3. **Dietary & Allergen Safety**: Every search, menu fetch, cart mutation, preview, and final order placement validates structured fields deterministically.
4. **User Isolation**: Every protected route derives the acting user solely from the verified JWT bearer token — never from client-supplied `user_id` parameters or global state.

---

## Phase 2 — Twiggy Remote MCP Server (Implemented)

```mermaid
flowchart TD
    A["External MCP Client / Future Genie Agent"] -->|"Streamable HTTP + Bearer JWT (/mcp or /mcp/)"| B["MCPPathDispatchMiddleware"]
    B -->|"Normalizes /mcp/ -> /mcp (no 307)"| C["MCPBearerAuthMiddleware (raw ASGI)"]
    C -->|"Verifies JWT via auth_service"| D["ContextVar: current_user_id"]
    D --> E["MCPServer 'Twiggy MCP' (mcp 2.x)"]
    E --> F["8 Typed Tools (app/mcp/tools.py)"]
    F -->|"anyio.to_thread.run_sync + fresh SessionLocal"| G["Existing Phase 1 Commerce Services"]
    G --> H["Guardrails & PostgreSQL / Supabase"]
```

- `app/mcp/auth.py`: Raw ASGI `MCPBearerAuthMiddleware` (preserves SSE streaming) + `MCPPathDispatchMiddleware` (handles `/mcp` and `/mcp/` directly without `307` redirects or `/mcp/mcp` double-prefixing).
- `app/mcp/tools.py`: Registers exactly the 8 required tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`). Every tool runs sync SQLAlchemy code inside a worker thread with its own DB session and never accepts `user_id` as an argument.
- `app/mcp/server.py`: Instantiates `MCPServer("Twiggy MCP")` with Streamable HTTP and localhost DNS-rebinding protection (`MCP_ALLOWED_HOSTS` extensible).
- `app/main.py`: Manages `mcp_session_manager.run()` cleanly inside FastAPI's `lifespan`.

## Phase 3 — Twiggy Genie AI Agent & Website (Implemented)

```mermaid
flowchart TD
    U["User Browser"] --> UI["React + Vite Frontend (frontend/)"]
    UI -->|"POST /api/genie/chat (Bearer JWT, SSE)"| CHAT["Genie Router (app/genie/router.py)"]
    CHAT --> GRAPH["LangGraph StateGraph (app/genie/agent.py)"]
    GRAPH --> LLM["OpenAI-Compatible LLM Adapter (huggingface | gemini | groq)"]
    GRAPH --> MEM["MemorySaver (thread_id = user_id:conv_id)"]
    GRAPH --> GATE["Deterministic Confirmation Gate (app/genie/confirmation.py)"]
    GATE --> MCPC["TwiggyMCPClientAdapter (Streamable HTTP + Bearer JWT)"]
    MCPC --> MCP["Existing /mcp Server"]
    MCP --> SVC["Phase 1 Services & Guardrails"]
    SVC --> DB[("PostgreSQL / Supabase")]
```

- **No MCP bypass:** All AI commerce actions go through `TwiggyMCPClientAdapter` → `/mcp` → Phase 1 services.
- **Deterministic confirmation gate:** `place_order` is authorized in Python only on a subsequent turn after a valid preview with explicit affirmative text, using the server-stored `confirmation_id` (and enforcing explicit > ₹2,000 acknowledgement).
- **Single-process limitation:** `ConfirmationGateStore` and `MemorySaver` are in-memory; the Postgres `order_confirmations` table enforces authoritative single-use, expiry, cart version, and fingerprint checks across workers.
- **Evaluation:** `backend/scripts/evaluate_genie.py` tests `dataset/intents.json` against isolated `/api/eval/token` users and scores actual tool results and DB state.

