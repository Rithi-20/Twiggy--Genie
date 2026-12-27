# Architecture — Twiggy Genie

---

## Phase 1 — Twiggy Commerce Backend

*FastAPI · SQLAlchemy 2.x · Supabase PostgreSQL · Deployed on Render (`twiggy-genie-92jb.onrender.com`)*

```mermaid
flowchart TD
    Client["Swagger UI · REST Clients · React App · Friend Share Link"] --> API["FastAPI REST API<br/>/api/auth · /api/eval/token · /api/restaurants<br/>/api/cart · /api/orders · /api/groups"]
    API --> Auth["JWT Auth Dependency<br/>Argon2id + PyJWT"]
    Auth --> Valid["Pydantic v2 Validation"]

    Valid --> Svc["Commerce Service Layer"]
    Svc --> RS["restaurant_service<br/>(60s Catalog Cache + Filters)"]
    Svc --> ETA["eta_service<br/>(Haversine + prep_minutes)"]
    Svc --> CS["cart_service<br/>(1-Restaurant Rule + version++)"]
    Svc --> OS["order_service<br/>(Preview · Confirmation · Snapshot<br/>G2 Past-Order Preference Memory)"]
    Svc --> GS["group_order_service<br/>(Shared Code · Friend Items<br/>Atomic Host Checkout)"]

    RS --> G["Shared Guardrails (Python)<br/>Diet · Jain · Allergens · Closed<br/>Ownership · Confirmation · >₹2,000"]
    CS --> G
    OS --> G
    GS --> G

    OS --> Sim["Dynamic Order Simulator<br/>PLACED → ACCEPTED → PREPARING →<br/>OUT_FOR_DELIVERY → DELIVERED"]
    Sim --> Stream["G3 Live SSE Stream<br/>GET /api/orders/{id}/stream"]

    G --> ORM["SQLAlchemy 2.x ORM"]
    ORM --> DB[("Supabase PostgreSQL<br/>users · restaurants · dishes · carts<br/>cart_items · order_confirmations · orders<br/>group_orders · group_order_items")]
    Seed["dataset/*.json (120 · 3,000)"] -->|"scripts/seed.py (batched UPSERT)"| DB
```

---

## Phase 2 — Twiggy Remote MCP Server

*Official Python MCP SDK 2.x · Streamable HTTP · `/mcp` (`https://twiggy-genie-92jb.onrender.com/mcp`)*

```mermaid
flowchart TD
    Clients["Claude Desktop · Cursor · MCP Inspector · Genie Agent"] -->|"Streamable HTTP + Bearer JWT"| Path["MCPPathDispatchMiddleware<br/>(/mcp and /mcp/ → /mcp, no 307)"]
    Path --> AuthMW["MCPBearerAuthMiddleware<br/>(Raw ASGI · verifies JWT · 401 on invalid)"]
    AuthMW --> Ctx["contextvars: current_user_id<br/>(per-request isolation)"]
    Ctx --> Server["MCPServer: 'Twiggy MCP'<br/>(Mcp-Session-Id · DNS Rebinding Protection)"]

    Server --> T1["search_restaurants"]
    Server --> T2["get_menu"]
    Server --> T3["add_to_cart"]
    Server --> T4["view_cart"]
    Server --> T5["preview_order"]
    Server --> T6["place_order"]
    Server --> T7["track_order"]
    Server --> T8["cancel_order"]

    T1 & T2 & T3 & T4 & T5 & T6 & T7 & T8 --> Bridge["anyio.to_thread.run_sync<br/>(fresh SessionLocal per tool call)"]
    Bridge --> P1["Existing Phase 1 Commerce Services<br/>& Deterministic Guardrails"]
    P1 --> DB[("Supabase PostgreSQL")]
```

---

## Phase 3 — Genie AI Agent & React Web App

*LangGraph · React 18 + Vite · Vercel (`twiggy-genie-indol-eight-56.vercel.app`)*

```mermaid
flowchart TD
    subgraph UI["React + Vite Web App (Vercel)"]
        AuthUI["Login / Sign Up<br/>(optional Delivery Address)"]
        Chat["Chat Panel<br/>Markdown Tables · Hinglish · Voice In/Out<br/>(Web Speech API · Auto-Speak on Mic)"]
        Pill["Live Context Pill<br/>IST Meal Slot + Weather"]
        Tabs["Right Sidebar Tabs<br/>Cart · Tracking · Tools · Group"]
        GroupPage["Public Group Join Page<br/>/?group=CODE (no login)"]
        Store["Per-User localStorage<br/>(chat & trace history)"]
    end

    subgraph Genie["Genie Orchestration (Render)"]
        Router["POST /api/genie/chat (SSE)<br/>GET /api/genie/context<br/>Per-Conversation Lock"]
        CtxSvc["Ambient Context Service<br/>IST Time + Open-Meteo (free, 15m cache)<br/>+ G2 Past-Order Memory"]
        Graph["LangGraph StateGraph<br/>START → agent → tools → agent → END<br/>(MemorySaver · max 6 iterations)"]
        Lang["Hinglish Detector<br/>& Clean-Reply Prompt (no raw IDs)"]
        Gate["Deterministic Confirmation Gate<br/>(English + Hinglish · >₹2,000 ack<br/>server-trusted confirmation_id)"]
        MCPC["TwiggyMCPClientAdapter<br/>(per-turn Streamable HTTP + JWT)"]
    end

    LLM["Tool-Calling LLM<br/>Groq · Gemini · Hugging Face"]
    Weather["Open-Meteo API<br/>(Free, No Key)"]
    MCP["Phase 2 Remote MCP Server<br/>/mcp (8 tools)"]
    REST["Phase 1 REST & SSE API<br/>/api/cart · /api/orders/{id}/stream · /api/groups"]
    Eval["Evaluation Runner (M6)<br/>scripts/evaluate_genie.py → 25/25 Passed"]

    AuthUI & GroupPage & Tabs --> REST
    Chat <--> Store
    Chat -->|"POST SSE + JWT"| Router
    Pill --> Router
    Router --> CtxSvc
    CtxSvc --> Weather
    CtxSvc --> Graph
    Graph --> Lang --> LLM
    Graph --> Gate --> MCPC --> MCP
    REST -->|"G3 Live Status Pills"| Chat
    Router -->|"asyncio.Queue SSE:<br/>status · tool_start · tool_result<br/>cart_update · order_update · token · done"| Chat
    Eval -->|"POST /api/eval/token + /api/genie/chat"| Router
```
