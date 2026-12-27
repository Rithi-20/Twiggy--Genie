import React, { useEffect, useRef, useState } from "react";
import ChatMessage from "./ChatMessage.jsx";

const STARTER_PROMPTS = [
  "Find vegetarian spicy food under ₹300.",
  "Kuch spicy veg 300 ke andar dikhao.",
  "Suggest something for this weather.",
  "Show Jain-friendly food nearby.",
  "Find food without peanuts.",
  "What is in my cart?",
];

export default function ChatPanel({
  messages,
  isStreaming,
  statusMessage,
  error,
  onSend,
  onStop,
  onNewChat,
  ambient,
  voiceOutEnabled,
  onToggleVoiceOut,
  onSpeakMessage,
}) {
  const [input, setInput] = useState("");
  const [isListening, setIsListening] = useState(false);
  const [voiceError, setVoiceError] = useState("");
  const recognitionRef = useRef(null);
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isStreaming, statusMessage]);

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
    };
  }, []);

  const submit = (text, options = {}) => {
    const clean = (text ?? input).trim();
    if (!clean || isStreaming) return;
    setInput("");
    onSend(clean, options);
  };

  const handleKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  const toggleVoiceInput = () => {
    setVoiceError("");
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setVoiceError("Voice input requires Chrome or Edge.");
      return;
    }

    if (isListening && recognitionRef.current) {
      recognitionRef.current.stop();
      setIsListening(false);
      return;
    }

    // Cancel any ongoing speech while the user starts speaking into the mic.
    try {
      if ("speechSynthesis" in window) {
        window.speechSynthesis.cancel();
        window.speechSynthesis.getVoices();
      }
    } catch {
      // Ignore failures.
    }

    try {
      const recognition = new SpeechRecognition();
      recognition.lang = "en-IN";
      recognition.interimResults = true;
      recognition.maxAlternatives = 1;
      let finalTranscript = "";
      let alreadySent = false;

      recognition.onstart = () => setIsListening(true);
      recognition.onresult = (event) => {
        let interim = "";
        for (let i = event.resultIndex; i < event.results.length; i += 1) {
          const chunk = event.results[i][0].transcript;
          if (event.results[i].isFinal) {
            finalTranscript += chunk;
          } else {
            interim += chunk;
          }
        }
        setInput((finalTranscript + interim).trimStart());
      };
      recognition.onerror = (event) => {
        setIsListening(false);
        if (event.error === "not-allowed") {
          setVoiceError("Microphone permission denied.");
        } else if (event.error !== "no-speech" && event.error !== "aborted") {
          setVoiceError(`Voice error: ${event.error}`);
        }
      };
      recognition.onend = () => {
        setIsListening(false);
        const text = finalTranscript.trim();
        if (text && !alreadySent && !isStreaming) {
          alreadySent = true;
          recognitionRef.current = null;
          setInput("");
          onSend(text, { fromVoice: true });
        }
      };

      recognitionRef.current = recognition;
      recognition.start();
    } catch {
      setIsListening(false);
      setVoiceError("Could not start microphone.");
    }
  };

  const ambientLabel = ambient
    ? [
        ambient.weather?.temperature_c != null ? `${ambient.weather.temperature_c}°C` : null,
        ambient.weather?.condition || null,
        ambient.meal_slot ? ambient.meal_slot.charAt(0).toUpperCase() + ambient.meal_slot.slice(1) : null,
      ]
        .filter(Boolean)
        .join(" · ")
    : "";

  return (
    <section className="panel chat-panel">
      <div className="panel-header">
        <div className="header-left-group">
          <h2>Chat with Genie</h2>
          {ambientLabel && <span className="pill ambient-pill">{ambientLabel}</span>}
        </div>
        <div className="topbar-right">
          {onToggleVoiceOut && (
            <button
              type="button"
              className={`btn-icon ${voiceOutEnabled ? "active" : ""}`}
              onClick={onToggleVoiceOut}
              title={voiceOutEnabled ? "Mute Genie voice replies" : "Enable Genie voice replies"}
              aria-label="Toggle voice replies"
            >
              {voiceOutEnabled ? "🔊" : "🔇"}
            </button>
          )}
          {messages.length > 0 && !isStreaming && onNewChat && (
            <button type="button" className="btn-link" onClick={onNewChat}>
              New Chat
            </button>
          )}
        </div>
      </div>

      <div className="messages-scroll">
        {messages.map((msg, idx) => (
          <ChatMessage key={msg.id || idx} message={msg} onSpeak={onSpeakMessage} />
        ))}
        {!messages.some((m) => m.role === "user" || m.role === "assistant") && (
          <div className="empty-chat">
            <h3>What are you craving today?</h3>
            <p className="muted">
              Type or tap the mic — English or Hinglish supported.
            </p>
            <div className="starter-grid">
              {STARTER_PROMPTS.map((prompt) => (
                <button key={prompt} type="button" className="starter-chip" onClick={() => submit(prompt)}>
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        )}
        {isStreaming && (
          <div className="thinking-row">
            <span className="dot-pulse" />
            <span>{statusMessage || "Finding the best options for you..."}</span>
          </div>
        )}
        <div ref={endRef} />
      </div>

      {voiceError && <div className="error-banner">{voiceError}</div>}
      {error && <div className="error-banner">{error}</div>}

      <div className="chat-composer">
        <div className="composer-input-wrap">
          <textarea
            rows={2}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={isStreaming}
            placeholder={
              isListening
                ? "Listening... speak now"
                : "Type or speak your order... (English / Hinglish · Enter to send)"
            }
          />
          <button
            type="button"
            className={`btn-mic-inside ${isListening ? "listening" : ""}`}
            onClick={toggleVoiceInput}
            disabled={isStreaming}
            title={isListening ? "Stop listening" : "Speak your order (English / Hinglish)"}
            aria-label="Voice input"
          >
            {isListening ? "■" : "🎤"}
          </button>
        </div>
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

