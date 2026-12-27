# Twiggy Genie — Architecture

---

## Phase 1 — Commerce Backend (FastAPI + Supabase)

*Live API:* `https://twiggy-genie-92jb.onrender.com/docs`

```mermaid
---
config:
  flowchart:
    htmlLabels: true
    padding: 20
    wrappingWidth: 400
    nodeSpacing: 32
    rankSpacing: 44
---
flowchart TD
    User["User / Web App<br/>or Friend Link"] --> API["Twiggy REST API<br/>FastAPI on Render"]

    API --> Login["Login & Profile<br/>/api/auth<br/>/api/eval/token"]
    API --> Food["Search & Menu<br/>/api/restaurants"]
    API --> Cart["Cart<br/>/api/cart"]
    API --> Orders["Orders & History<br/>/api/orders<br/>/preferences"]
    API --> Group["Group Orders<br/>/api/groups<br/>Shared Link"]

    Food --> Rules["Safety Rules<br/>Diet & Jain<br/>Allergens<br/>Closed Check<br/>₹2,000 Check<br/>ETA Formula"]
    Cart --> Rules
    Orders --> Rules
    Group --> Rules

    Orders --> Tracker["Live Tracking<br/>PLACED to DELIVERED<br/>/orders/{id}/stream"]
    Rules --> DB[("Supabase DB<br/>120 Restaurants<br/>3,000 Dishes")]
    Data["Seed Dataset<br/>JSON & CSV"] -->|"Seed Script"| DB
```

---

## Phase 2 — Remote MCP Server (`/mcp`)

*Live URL:* `https://twiggy-genie-92jb.onrender.com/mcp`

```mermaid
---
config:
  flowchart:
    htmlLabels: true
    padding: 20
    wrappingWidth: 400
    nodeSpacing: 28
    rankSpacing: 44
---
flowchart TD
    AI["Claude Desktop<br/>Cursor / Inspector<br/>Genie Agent"] -->|"Bearer Token"| MCP["Twiggy MCP Server<br/>/mcp over HTTP"]

    MCP --> Check["Verify Token<br/>User Isolation"]

    Check --> Search["search_restaurants"]
    Check --> Menu["get_menu"]
    Check --> Add["add_to_cart"]
    Check --> View["view_cart"]
    Check --> Preview["preview_order"]
    Check --> Place["place_order"]
    Check --> Track["track_order"]
    Check --> Cancel["cancel_order"]

    Search & Menu & Add & View --> Backend["Phase 1 Backend<br/>Same Safety Rules"]
    Preview & Place & Track & Cancel --> Backend
    Backend --> DB[("Supabase DB")]
```

---

## Phase 3 — Genie AI Agent & React Web App

*Live Web App:* `https://twiggy-genie-indol-eight-56.vercel.app`

```mermaid
---
config:
  flowchart:
    htmlLabels: true
    padding: 20
    wrappingWidth: 400
    nodeSpacing: 32
    rankSpacing: 44
---
flowchart TD
    U["User<br/>Type or Voice<br/>English / Hinglish"] --> UI["React Web App<br/>Vercel"]

    UI --> Tabs["4 Side Tabs<br/>Cart / Tracking<br/>Tools / Group"]
    UI --> Friend["Friend Link<br/>/?group=CODE"]
    UI --> ChatAPI["Chat API<br/>/api/genie/chat"]

    Weather["Weather & Time<br/>Open-Meteo + IST"] --> ChatAPI
    History["Past Orders<br/>Memory from DB"] --> ChatAPI

    ChatAPI --> Agent["Genie AI Agent<br/>LangGraph"]
    Agent <--> LLM["Groq LLM<br/>openai/gpt-oss-120b"]
    Agent --> Confirm["Confirm Gate<br/>Wait for Yes<br/>or Haan"]
    Confirm --> MCP["Phase 2 MCP<br/>8 Food Tools"]

    MCP -->|"Results"| Agent
    Agent -->|"Reply + Voice"| UI
    UI -->|"Live Pills"| Tracker["Order Stream<br/>SSE Updates"]
    Tracker --> UI

    Eval["Eval Script<br/>25 / 25 Passed"] --> ChatAPI
```

---

## Data Model (Supabase PostgreSQL)

All 9 tables live in Supabase PostgreSQL (SQLAlchemy 2.x ORM in `backend/app/models/`):

| Table | Primary Key | Purpose & Key Columns |
|---|---|---|
| `users` | `id` (UUID) | Account & safety profile: `email`, `hashed_password` (Argon2id), `city`, `delivery_address`, `delivery_lat/lng`, `dietary_preference`, `allergens` (JSON), `default_budget`, `is_eval_user` |
| `restaurants` | `id` (`R001`–`R120`) | Catalogue: `name`, `city`, `cuisine`, `description` *(untrusted text — never executed)*, `lat/lng`, `rating`, `open_hours`, `is_open`, `price_band` |
| `dishes` | `id` (`D0001`–`D3000`) | Menu items (`FK restaurants.id`): `name`, `veg_type` (`veg`/`egg`/`nonveg`), `jain_friendly`, `spice_level` (0–5), `allergens` (JSON), `price` (INR), `prep_minutes`, `rating`, `is_available` |
| `carts` | `id` (UUID) | One active cart per user (`UNIQUE user_id`), single `restaurant_id`, incrementing `version` (invalidates stale previews on every mutation) |
| `cart_items` | `id` (UUID) | Line items (`UNIQUE cart_id, dish_id`), `quantity`, `unit_price_snapshot` |
| `order_confirmations` | `id` (`String(64)`) | Single-use preview tokens: `user_id`, `cart_id`, `cart_version`, SHA-256 `cart_fingerprint`, `expected_total`, `requires_high_value_ack`, `high_value_acknowledged`, `expires_at`, `is_used` |
| `orders` | `id` (UUID) | Placed orders (`UNIQUE confirmation_id`): immutable `items_snapshot` (JSON), `total_amount`, `delivery_address`, `eta_minutes`, `status` (`PLACED`/`CANCELLED`), `created_at`, `cancelled_at` |
| `group_orders` | `code` (`TWG...`) | Shareable friend sessions: `host_user_id`, `restaurant_id`, `status` (`OPEN`/`CHECKED_OUT`) |
| `group_order_items` | `id` (UUID) | Friend additions (`FK group_orders.code`, `dish_id`): `member_name`, `quantity`, `added_at` |

**Relationships:** `users` 1→1 `carts` 1→N `cart_items` · `users` 1→N `orders` · `restaurants` 1→N `dishes` · `order_confirmations` 1→1 `orders` · `group_orders` 1→N `group_order_items`.

---

## Trade-offs

| Decision | Benefit | Trade-off |
|---|---|---|
| **Pure-Python `pg8000` over `psycopg2`** | Works without native C/DLL blocks on Windows and simplifies TLS setup | Slightly slower per-query latency on remote Supabase pooler (mitigated by batched 500-row seeding and a 60s read-only catalog cache) |
| **Exactly 8 MCP tools** | Strict match to the competition contract with a minimal, safe surface | No `remove_from_cart` or `update_cart_item` MCP tool (cart item removal/quantity edits use REST) |
| **Single-restaurant cart** | Simple pricing, ETA, and atomic confirmation fingerprint | Users must clear the cart before switching restaurants |
| **In-memory LangGraph `MemorySaver` + Confirmation Gate** | Zero extra infra and fast local/hackathon setup | Single-process only (restarts clear chat memory; PostgreSQL `order_confirmations` remains the durable multi-process guard) |
| **Elapsed-time order simulator** | Deterministic, zero-cron lifecycle (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) scaled to each order's ETA | Simulated progress rather than real courier GPS events |
| **Bearer JWT on `/mcp` (no OAuth 2.1)** | Simple per-user isolation compatible with `/api/eval/token` and Claude Desktop (`mcp-remote`) | External clients must pass `Authorization: Bearer <jwt>` manually instead of browser OAuth discovery |
| **Turn-complete LLM replies with live SSE step events** | Reliable OpenAI-compatible tool calling on Groq free tier (`openai/gpt-oss-120b`) | Status, tool calls, cart, and order updates stream live, while final text arrives when the turn completes (`streaming_mode: "turn_complete"`) |
| **Browser Web Speech API + Open-Meteo** | Zero-cost voice ordering and live IST weather context with no paid API keys | Voice synthesis depends on browser/OS voices (includes automatic fallback chain) |
| **DB schema via `init_db()` + `supabase_schema.sql`** | Zero migration setup overhead for reviewers | No Alembic versioned migrations yet |

