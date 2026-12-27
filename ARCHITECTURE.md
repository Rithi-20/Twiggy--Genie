# Twiggy Genie — Architecture

---

## Phase 1 — Commerce Backend (FastAPI + Supabase)

*Live API:* `https://twiggy-genie-92jb.onrender.com/docs`

```mermaid
flowchart TD
    User["User / Web App / Friend Link"] --> API["Twiggy REST API<br/>(FastAPI on Render)"]

    API --> Login["Login & Profile<br/>/api/auth · /api/eval/token"]
    API --> Food["Search & Menu<br/>/api/restaurants"]
    API --> Cart["Cart<br/>/api/cart"]
    API --> Orders["Orders & Past History<br/>/api/orders · /preferences"]
    API --> Group["Group Orders<br/>/api/groups (Shared Link)"]

    Food --> Rules["Safety & Business Rules<br/>Diet · Jain · Allergens<br/>Closed Check · >₹2,000 Check<br/>Delivery Time (ETA)"]
    Cart --> Rules
    Orders --> Rules
    Group --> Rules

    Orders --> Tracker["Live Order Tracker<br/>PLACED → DELIVERED<br/>/api/orders/{id}/stream"]
    Rules --> DB[("Supabase Database<br/>120 Restaurants<br/>3,000 Dishes")]
    Data["Competition Dataset<br/>(JSON files)"] -->|"Seed Script"| DB
```

---

## Phase 2 — Remote MCP Server (`/mcp`)

*Live URL:* `https://twiggy-genie-92jb.onrender.com/mcp`

```mermaid
flowchart TD
    AI["Claude Desktop · Cursor<br/>MCP Inspector · Genie Agent"] -->|"Bearer Token"| MCP["Twiggy MCP Server<br/>(/mcp over HTTP)"]

    MCP --> Check["Verify User Token<br/>(Keep Each User Separate)"]

    Check --> Search["search_restaurants"]
    Check --> Menu["get_menu"]
    Check --> Add["add_to_cart"]
    Check --> View["view_cart"]
    Check --> Preview["preview_order"]
    Check --> Place["place_order"]
    Check --> Track["track_order"]
    Check --> Cancel["cancel_order"]

    Search & Menu & Add & View --> Backend["Phase 1 Backend Rules<br/>(Same Safety Checks)"]
    Preview & Place & Track & Cancel --> Backend
    Backend --> DB[("Supabase Database")]
```

---

## Phase 3 — Genie AI Agent & React Web App

*Live Web App:* `https://twiggy-genie-indol-eight-56.vercel.app`

```mermaid
flowchart TD
    U["User<br/>(Type or Voice · English / Hinglish)"] --> UI["React Web App<br/>(Vercel)"]

    UI --> Tabs["Cart · Tracking · Tools · Group"]
    UI --> Friend["Friend Joins via Link<br/>/?group=CODE"]
    UI --> ChatAPI["Chat API<br/>/api/genie/chat"]

    Weather["Free Weather & Time<br/>(Open-Meteo + IST)"] --> ChatAPI
    History["Past Orders Memory<br/>(From Database)"] --> ChatAPI

    ChatAPI --> Agent["Genie AI Agent<br/>(LangGraph)"]
    Agent <--> LLM["AI Model<br/>(Groq / Gemini / HF)"]
    Agent --> Confirm["Confirmation Check<br/>(Wait for 'Yes' or 'Haan')"]
    Confirm --> MCP["Phase 2 MCP Server<br/>(8 Food Tools)"]

    MCP -->|"Results"| Agent
    Agent -->|"Live Updates + Reply<br/>(Text + Voice Back)"| UI
    UI -->|"Live Order Pills"| Tracker["Order Status Stream<br/>(SSE)"]
    Tracker --> UI

    Eval["Evaluation Script<br/>25 / 25 Intents Passed"] --> ChatAPI
```
