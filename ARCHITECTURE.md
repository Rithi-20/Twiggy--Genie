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
