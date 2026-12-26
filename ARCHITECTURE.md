# Architecture — Twiggy Genie

## System & Deployment

```mermaid
flowchart LR
    subgraph Clients["Clients"]
        UI["React + Vite Web App<br/>twiggy-genie-indol-eight-56.vercel.app"]
        Ext["Claude Desktop · Cursor · MCP Inspector"]
    end

    subgraph Backend["FastAPI Backend · twiggy-genie-92jb.onrender.com"]
        REST["REST API<br/>/api/auth · /restaurants · /cart · /orders"]
        SSE["Genie SSE API<br/>/api/genie/chat"]
        Graph["LangGraph Agent<br/>StateGraph + MemorySaver"]
        Gate["Confirmation Gate<br/>(Python)"]
        MCPC["MCP Client Adapter<br/>(Streamable HTTP + JWT)"]
        MCP["MCP Server · /mcp<br/>(8 typed tools)"]
        SVC["Commerce Services<br/>Guardrails · ETA · Simulator"]
        Cache["60s Catalog Cache"]
    end

    LLM["Tool-Calling LLM<br/>Groq · Gemini · Hugging Face"]
    DB[("Supabase PostgreSQL<br/>120 restaurants · 3,000 dishes")]

    UI -->|"REST + Bearer JWT"| REST
    UI -->|"SSE + Bearer JWT"| SSE
    SSE --> Graph
    Graph --> LLM
    Graph --> Gate
    Gate --> MCPC
    MCPC -->|"Streamable HTTP + JWT"| MCP
    Ext -->|"Streamable HTTP + JWT"| MCP
    REST --> SVC
    MCP --> SVC
    SVC --> Cache
    SVC --> DB
```

## LangGraph Agent Loop

```mermaid
flowchart TD
    S(["START"]) --> A["agent_node<br/>(LLM + Compact Tool Outputs)"]
    A -->|"tool_calls & iterations < 6"| T["tools_node<br/>(Confirmation Gate → MCP Client)"]
    T --> A
    A -->|"final reply or max iterations"| E(["END"])
```

## Order Confirmation & Guardrail Flow

```mermaid
sequenceDiagram
    participant U as User
    participant G as Genie + Gate
    participant M as /mcp Server
    participant DB as Supabase PostgreSQL

    U->>G: "Add Kadai Paneer"
    G->>M: add_to_cart(dish_id)
    M->>DB: Validate open, diet, Jain, allergens
    DB-->>M: Saved (cart.version++)
    M-->>G: Cart updated

    U->>G: "Preview order"
    G->>M: preview_order()
    M->>DB: Save OrderConfirmation (cnf_..., 5-min TTL, SHA-256)
    M-->>G: Preview + total + address + >₹2,000 flag
    G-->>U: Show summary & ask confirmation

    Note over G: Vague, negative, or same-turn replies blocked in Python

    U->>G: "Yes, place the order"
    G->>M: place_order(trusted confirmation_id)
    M->>DB: FOR UPDATE + verify expiry/version/fingerprint/high-value ack
    M->>DB: Atomic UPDATE is_used=true (rowcount=1) + create Order
    M-->>G: Order placed (order_id)
```

## Database Schema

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

## Order Lifecycle Simulator

```mermaid
stateDiagram-v2
    [*] --> PLACED : 0–10% of ETA
    PLACED --> ACCEPTED : 10–20% of ETA
    ACCEPTED --> PREPARING : 20–65% of ETA
    PREPARING --> OUT_FOR_DELIVERY : 65–100% of ETA
    OUT_FOR_DELIVERY --> DELIVERED : ≥100% of ETA
    PLACED --> CANCELLED
    ACCEPTED --> CANCELLED
    PREPARING --> CANCELLED
    DELIVERED --> [*]
    CANCELLED --> [*]
```
