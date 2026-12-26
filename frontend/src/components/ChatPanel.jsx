import React, { useEffect, useRef, useState } from "react";
import ChatMessage from "./ChatMessage.jsx";

const STARTER_PROMPTS = [
  "Find vegetarian spicy food under ₹300.",
  "Show Jain-friendly food nearby.",
  "Find food without peanuts.",
  "What is in my cart?",
  "Track my latest order.",
];

export default function ChatPanel({ messages, isStreaming, statusMessage, error, onSend, onStop, onNewChat }) {
  const [input, setInput] = useState("");
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isStreaming, statusMessage]);

  const submit = (text) => {
    const clean = (text ?? input).trim();
    if (!clean || isStreaming) return;
    setInput("");
    onSend(clean);
  };

  const handleKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  return (
    <section className="panel chat-panel">
      <div className="panel-header">
        <h2>Chat with Genie</h2>
        <div className="topbar-right">
          {isStreaming && <span className="pill pill-live">{statusMessage || "Working..."}</span>}
          {messages.length > 0 && !isStreaming && onNewChat && (
            <button type="button" className="btn-link" onClick={onNewChat}>
              New Chat
            </button>
          )}
        </div>
      </div>

      <div className="messages-scroll">
        {messages.length === 0 ? (
          <div className="empty-chat">
            <h3>What are you craving today?</h3>
            <p className="muted">
              Genie uses the live Twiggy MCP server to find safe options, preview totals, and place orders only after your explicit confirmation.
            </p>
            <div className="starter-grid">
              {STARTER_PROMPTS.map((prompt) => (
                <button key={prompt} type="button" className="starter-chip" onClick={() => submit(prompt)}>
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg, idx) => <ChatMessage key={msg.id || idx} message={msg} />)
        )}
        {isStreaming && (
          <div className="thinking-row">
            <span className="dot-pulse" />
            <span>{statusMessage || "Finding the best options for you..."}</span>
          </div>
        )}
        <div ref={endRef} />
      </div>

      {error && <div className="error-banner">{error}</div>}

      <div className="chat-composer">
        <textarea
          rows={2}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={isStreaming}
          placeholder="Ask Genie to find food, update cart, preview, or track an order... (Enter to send)"
        />
        {isStreaming ? (
          <button type="button" className="btn-secondary" onClick={onStop}>
            Stop
          </button>
        ) : (
          <button type="button" className="btn-primary" onClick={() => submit()} disabled={!input.trim()}>
            Send
          </button>
        )}
      </div>
    </section>
  );
}

