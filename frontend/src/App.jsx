import React, { useCallback, useEffect, useState } from "react";
import AuthForm from "./components/AuthForm.jsx";
import CartPanel from "./components/CartPanel.jsx";
import ChatPanel from "./components/ChatPanel.jsx";
import GroupJoinPage from "./components/GroupJoinPage.jsx";
import GroupOrderPanel from "./components/GroupOrderPanel.jsx";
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

function stripMarkdownForSpeech(text) {
  const cleaned = String(text || "")
    .replace(/₹\s*/g, "rupees ")
    .replace(/\|[-:\s|]+\|/g, " ")
    .replace(/[|`*_#•·—–]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (cleaned.length <= 360) return cleaned;
  const cut = cleaned.slice(0, 360);
  const lastPeriod = Math.max(cut.lastIndexOf("."), cut.lastIndexOf("?"), cut.lastIndexOf("!"));
  return lastPeriod > 120 ? cut.slice(0, lastPeriod + 1) : cut;
}

function buildVoiceCandidates(synth) {
  const voices = synth.getVoices() || [];
  const candidates = [
    voices.find((v) => /neerja|prabhat|aria|jenny|guy/i.test(v.name) && /natural/i.test(v.name)),
    voices.find((v) => /natural/i.test(v.name) && /^en-us$/i.test(v.lang) && !/indic/i.test(v.name)),
    null, // browser default voice
    voices.find((v) => /^en-us$/i.test(v.lang) && v.localService),
    voices.find((v) => /^en-/i.test(v.lang) && !/indic/i.test(v.name)),
  ];
  const seen = new Set();
  return candidates.filter((v) => {
    const key = v ? v.voiceURI : "__default__";
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function speakText(text) {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  const clean = stripMarkdownForSpeech(text);
  if (!clean) return;
  const synth = window.speechSynthesis;
  const candidates = buildVoiceCandidates(synth);

  const trySpeak = (idx) => {
    if (idx >= candidates.length) return;
    try {
      const voice = candidates[idx];
      const utter = new SpeechSynthesisUtterance(clean);
      if (voice) {
        utter.voice = voice;
        utter.lang = voice.lang;
      } else {
        utter.lang = "en-US";
      }
      utter.rate = 1.0;
      utter.pitch = 1.0;
      utter.volume = 1.0;
      window.__twiggyUtter = utter;
      utter.onend = () => {
        if (window.__twiggyUtter === utter) window.__twiggyUtter = null;
      };
      utter.onerror = (e) => {
        if (e?.error === "canceled" || e?.error === "interrupted") return;
        console.warn(`[Twiggy Voice] voice failed (${voice?.name || "default"}): ${e?.error}; trying fallback...`);
        trySpeak(idx + 1);
      };
      synth.resume();
      synth.speak(utter);
    } catch {
      trySpeak(idx + 1);
    }
  };

  try {
    if (synth.speaking || synth.pending) {
      synth.cancel();
      setTimeout(() => trySpeak(0), 60);
    } else {
      trySpeak(0);
    }
  } catch {
    trySpeak(0);
  }
}

function detectGroupCodeFromUrl() {
  if (typeof window === "undefined") return null;
  const params = new URLSearchParams(window.location.search);
  const fromQuery = params.get("group");
  if (fromQuery) return fromQuery.trim().toUpperCase();
  const pathMatch = window.location.pathname.match(/^\/group\/([A-Za-z0-9]+)\/?$/);
  return pathMatch ? pathMatch[1].toUpperCase() : null;
}

export default function App() {
  const sharedGroupCode = detectGroupCodeFromUrl();
  if (sharedGroupCode) {
    return <GroupJoinPage code={sharedGroupCode} />;
  }

  return <MainApp />;
}

function MainApp() {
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
  const [ambient, setAmbient] = useState(null);
  const [voiceOutEnabled, setVoiceOutEnabled] = useState(false);

  // Preload browser TTS voices on mount (required by Edge/Chrome).
  useEffect(() => {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) return undefined;
    const loadVoices = () => window.speechSynthesis.getVoices();
    loadVoices();
    window.speechSynthesis.addEventListener?.("voiceschanged", loadVoices);
    return () => {
      window.speechSynthesis.removeEventListener?.("voiceschanged", loadVoices);
    };
  }, []);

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
        const [cartData, orders, ctxData] = await Promise.all([
          api.getCart(token).catch(() => null),
          api.listOrders(token).catch(() => []),
          api.getGenieContext(token).catch(() => null),
        ]);
        if (active && cartData) setCart(cartData);
        if (active && orders.length > 0) setLatestOrder(orders[0]);
        if (active && ctxData) setAmbient(ctxData);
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

  const handleToggleVoiceOut = () => {
    setVoiceOutEnabled((prev) => {
      if (prev && typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
      return !prev;
    });
  };

  const handleSend = async (text, options = {}) => {
    if (isStreaming) return;
    // Voice input always gets a spoken reply; typed input stays quiet unless speaker toggle is on.
    const shouldSpeak = voiceOutEnabled || Boolean(options.fromVoice);
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: "user", content: text }]);
    const assistantId = `g-${Date.now()}`;
    let hasAssistantBubble = false;
    let spokenBuffer = "";

    await sendMessage({
      message: text,
      conversationId,
      onToken: (chunk) => {
        spokenBuffer += chunk;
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
        if (shouldSpeak && spokenBuffer) {
          speakText(spokenBuffer);
        }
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
          ambient={ambient}
          voiceOutEnabled={voiceOutEnabled}
          onToggleVoiceOut={handleToggleVoiceOut}
          onSpeakMessage={speakText}
        />

        <aside className="panel side-panel">
          <div className="side-tabs side-tabs-4" role="tablist">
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
            <button
              type="button"
              role="tab"
              aria-selected={sideTab === "group"}
              className={`side-tab ${sideTab === "group" ? "active" : ""}`}
              onClick={() => setSideTab("group")}
            >
              Group
            </button>
          </div>

          <div className="side-tab-content">
            {sideTab === "cart" && <CartPanel cart={cart} onRefresh={() => refreshCart()} embedded />}
            {sideTab === "tracking" && (
              <OrderStatus order={latestOrder} onRefresh={refreshOrder} embedded />
            )}
            {sideTab === "tools" && <ToolTrace trace={trace} embedded />}
            {sideTab === "group" && (
              <GroupOrderPanel
                token={token}
                userCity={user.city}
                embedded
                onMergedToCart={(mergedCart) => {
                  setCart(mergedCart);
                  setSideTab("cart");
                  setMessages((prev) => [
                    ...prev,
                    {
                      id: `grp-${Date.now()}`,
                      role: "status",
                      content: `Group order moved to your cart (${mergedCart.item_count} item(s), ₹${mergedCart.total}). Ask Genie to preview & place it!`,
                    },
                  ]);
                }}
              />
            )}
          </div>
        </aside>
      </main>
    </div>
  );
}
