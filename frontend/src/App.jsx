import React, { useCallback, useEffect, useState } from "react";
import AuthForm from "./components/AuthForm.jsx";
import CartPanel from "./components/CartPanel.jsx";
import ChatPanel from "./components/ChatPanel.jsx";
import OrderStatus from "./components/OrderStatus.jsx";
import ToolTrace from "./components/ToolTrace.jsx";
import { useGenieStream } from "./hooks/useGenieStream.js";
import { useOrderStream } from "./hooks/useOrderStream.js";
import { api } from "./services/api.js";

const TOKEN_STORAGE_KEY = "twiggy_genie_token";

function stateKeyForUser(userId) {
  return `twiggy_genie_history_${userId}`;
}

function loadUserHistory(userId) {
  if (!userId) return { conversationId: null, messages: [], trace: [] };
  try {
    const raw = localStorage.getItem(stateKeyForUser(userId));
    if (!raw) return { conversationId: null, messages: [], trace: [] };
    const parsed = JSON.parse(raw);
    return {
      conversationId: typeof parsed.conversationId === "string" ? parsed.conversationId : null,
      messages: Array.isArray(parsed.messages) ? parsed.messages : [],
      trace: Array.isArray(parsed.trace) ? parsed.trace : [],
    };
  } catch {
    return { conversationId: null, messages: [], trace: [] };
  }
}

function saveUserHistory(userId, { conversationId, messages, trace }) {
  if (!userId) return;
  try {
    localStorage.setItem(
      stateKeyForUser(userId),
      JSON.stringify({
        conversationId,
        messages: messages.slice(-100),
        trace: trace.slice(0, 50),
      })
    );
  } catch {
    // Ignore quota errors cleanly.
  }
}

export default function App() {
  const [token, setToken] = useState(() => localStorage.getItem(TOKEN_STORAGE_KEY) || "");
  const [user, setUser] = useState(null);
  const [authReady, setAuthReady] = useState(false);
  const skipNextHydrateRef = React.useRef(false);

  const [conversationId, setConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [trace, setTrace] = useState([]);
  const [cart, setCart] = useState(null);
  const [latestOrder, setLatestOrder] = useState(null);
  const [sideTab, setSideTab] = useState("cart"); // cart | tracking | tools

  const refreshCart = useCallback(async (activeToken) => {
    const t = activeToken || token;
    if (!t) return;
    try {
      const data = await api.getCart(t);
      setCart(data);
    } catch {
      // Keep last valid cart state on transient error.
    }
  }, [token]);

  const refreshOrder = useCallback(async (orderId) => {
    if (!token || !orderId) return;
    try {
      const data = await api.trackOrder(token, orderId);
      setLatestOrder(data);
    } catch {
      // Keep last known order state.
    }
  }, [token]);

  useEffect(() => {
    let active = true;
    async function hydrate() {
      if (!token) {
        if (active) setAuthReady(true);
        return;
      }
      if (skipNextHydrateRef.current) {
        skipNextHydrateRef.current = false;
        if (active) setAuthReady(true);
        return;
      }
      try {
        const me = await api.getMe(token);
        if (!active) return;
        setUser(me);
        const saved = loadUserHistory(me.id);
        setConversationId(saved.conversationId);
        setMessages(saved.messages);
        setTrace(saved.trace);
        const [cartData, orders] = await Promise.all([
          api.getCart(token).catch(() => null),
          api.listOrders(token).catch(() => []),
        ]);
        if (active && cartData) setCart(cartData);
        if (active && orders.length > 0) setLatestOrder(orders[0]);
      } catch {
        localStorage.removeItem(TOKEN_STORAGE_KEY);
        if (active) {
          setToken("");
          setUser(null);
        }
      } finally {
        if (active) setAuthReady(true);
      }
    }
    hydrate();
    return () => {
      active = false;
    };
  }, [token]);

  // Persist per-user chat, tool trace, and conversationId across page refreshes.
  useEffect(() => {
    if (!authReady || !user?.id) return;
    saveUserHistory(user.id, { conversationId, messages, trace });
  }, [authReady, user?.id, conversationId, messages, trace]);

  const { isStreaming, statusMessage, error, setError, sendMessage, stopStream } = useGenieStream({
    token,
    onCartUpdate: (c) => {
      setCart(c);
      if ((c?.items || []).length > 0) {
        setSideTab("cart");
      }
    },
    onOrderUpdate: (o) => {
      setLatestOrder(o);
      setSideTab("tracking");
    },
  });

  // G3: Push live order stage transitions over SSE directly into Tracking + Chat.
  const handleLiveOrderUpdate = useCallback((orderData, isNewTransition) => {
    setLatestOrder(orderData);
    if (!isNewTransition) return;
    const shortId = String(orderData.id || "").slice(0, 8);
    const etaText =
      orderData.estimated_remaining_minutes > 0 && !["DELIVERED", "CANCELLED"].includes(orderData.status)
        ? ` · ~${orderData.estimated_remaining_minutes} min remaining`
        : "";
    const msgId = `ord-${orderData.id}-${orderData.status}`;
    setMessages((prev) =>
      prev.some((m) => m.id === msgId)
        ? prev
        : [
            ...prev,
            {
              id: msgId,
              role: "status",
              content: `Order #${shortId} · ${orderData.status.replaceAll("_", " ")} — ${orderData.status_description}${etaText}`,
            },
          ]
    );
  }, []);

  useOrderStream({
    token,
    order: latestOrder,
    onOrderUpdate: handleLiveOrderUpdate,
  });

  const handleAuthenticated = (newToken, newUser, options = {}) => {
    skipNextHydrateRef.current = Boolean(options.skipHydrate);
    localStorage.setItem(TOKEN_STORAGE_KEY, newToken);
    setToken(newToken);
    setUser(newUser);
    const saved = options.skipHydrate
      ? { conversationId: null, messages: [], trace: [] }
      : loadUserHistory(newUser?.id);
    setMessages(saved.messages);
    setTrace(saved.trace);
    setConversationId(saved.conversationId);
    setCart(null);
    setLatestOrder(null);
    setSideTab("cart");
  };

  const handleNewChat = () => {
    if (user?.id) {
      localStorage.removeItem(stateKeyForUser(user.id));
    }
    setConversationId(null);
    setMessages([]);
    setTrace([]);
    setError(null);
  };

  const handleLogout = () => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken("");
    setUser(null);
    setMessages([]);
    setTrace([]);
    setConversationId(null);
    setCart(null);
    setLatestOrder(null);
    setError(null);
    setSideTab("cart");
  };

  const handleSend = async (text) => {
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: "user", content: text }]);
    const assistantId = `g-${Date.now()}`;
    let hasAssistantBubble = false;

    await sendMessage({
      message: text,
      conversationId,
      onToken: (chunk) => {
        if (!hasAssistantBubble) {
          hasAssistantBubble = true;
          setMessages((prev) => [...prev, { id: assistantId, role: "assistant", content: chunk }]);
        } else {
          setMessages((prev) =>
            prev.map((m) => (m.id === assistantId ? { ...m, content: m.content + chunk } : m))
          );
        }
      },
      onToolStart: (ev) => {
        setTrace((prev) => [
          {
            id: `${ev.tool}-${Date.now()}-${Math.random()}`,
            tool: ev.tool,
            arguments: ev.arguments,
            status: "running",
          },
          ...prev,
        ]);
      },
      onToolResult: (ev) => {
        setTrace((prev) => {
          const idx = prev.findIndex((item) => item.status === "running" && item.tool === ev.tool);
          if (idx === -1) {
            return [{ id: `${ev.tool}-${Date.now()}`, ...ev, status: "done" }, ...prev];
          }
          const copy = [...prev];
          copy[idx] = { ...copy[idx], ...ev, status: "done" };
          return copy;
        });
      },
      onDone: (ev) => {
        if (ev.conversation_id) setConversationId(ev.conversation_id);
        refreshCart();
      },
    });
  };

  if (!authReady) {
    return <div className="loading-screen">Loading Twiggy Genie...</div>;
  }

  if (!token || !user) {
    return <AuthForm onAuthenticated={handleAuthenticated} />;
  }

  const cartCount = cart?.item_count ?? (cart?.items || []).reduce((acc, i) => acc + (i.quantity || 1), 0);

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-inline">
          <span className="brand-badge">TG</span>
          <div>
            <strong>Twiggy Genie</strong>
            <div className="muted small">
              {user.city} ·{" "}
              {user.dietary_preference === "nonveg"
                ? "Non-veg"
                : user.dietary_preference
                ? user.dietary_preference.charAt(0).toUpperCase() + user.dietary_preference.slice(1)
                : ""}
              {user.allergens?.length ? ` · No ${user.allergens.join(", ")}` : ""}
            </div>
          </div>
        </div>
        <div className="topbar-right">
          <button type="button" className="btn-secondary" onClick={handleLogout}>
            Logout
          </button>
        </div>
      </header>

      <main className="dashboard-grid">
        <ChatPanel
          messages={messages}
          isStreaming={isStreaming}
          statusMessage={statusMessage}
          error={error}
          onSend={handleSend}
          onStop={stopStream}
          onNewChat={handleNewChat}
        />

        <aside className="panel side-panel">
          <div className="side-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={sideTab === "cart"}
              className={`side-tab ${sideTab === "cart" ? "active" : ""}`}
              onClick={() => setSideTab("cart")}
            >
              Cart
              {cartCount > 0 && <span className="tab-count">{cartCount}</span>}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={sideTab === "tracking"}
              className={`side-tab ${sideTab === "tracking" ? "active" : ""}`}
              onClick={() => setSideTab("tracking")}
            >
              Tracking
              {latestOrder && <span className="tab-dot" />}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={sideTab === "tools"}
              className={`side-tab ${sideTab === "tools" ? "active" : ""}`}
              onClick={() => setSideTab("tools")}
            >
              Tools
              {trace.length > 0 && <span className="tab-count neutral">{trace.length}</span>}
            </button>
          </div>

          <div className="side-tab-content">
            {sideTab === "cart" && <CartPanel cart={cart} onRefresh={() => refreshCart()} embedded />}
            {sideTab === "tracking" && (
              <OrderStatus order={latestOrder} onRefresh={refreshOrder} embedded />
            )}
            {sideTab === "tools" && <ToolTrace trace={trace} embedded />}
          </div>
        </aside>
      </main>
    </div>
  );
}
