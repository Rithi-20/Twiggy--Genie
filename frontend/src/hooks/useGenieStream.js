import { useCallback, useRef, useState } from "react";
import { getApiBase } from "../services/api.js";

/**
 * Incremental SSE parser for POST /api/genie/chat.
 * Handles event types: status, token, tool_start, tool_result, cart_update, order_update, done, error.
 */
export function useGenieStream({ token, onCartUpdate, onOrderUpdate }) {
  const [isStreaming, setIsStreaming] = useState(false);
  const [statusMessage, setStatusMessage] = useState("");
  const [error, setError] = useState(null);
  const abortRef = useRef(null);
  const inFlightRef = useRef(false);

  const sendMessage = useCallback(
    async ({ message, conversationId, onToken, onToolStart, onToolResult, onDone }) => {
      // Synchronous ref lock prevents duplicate voice/Enter submissions before React re-renders.
      if (!token || inFlightRef.current) return;
      inFlightRef.current = true;

      setIsStreaming(true);
      setStatusMessage("Understanding your request...");
      setError(null);

      const controller = new AbortController();
      abortRef.current = controller;

      try {
        const resp = await fetch(`${getApiBase()}/api/genie/chat`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
            Accept: "text/event-stream",
          },
          body: JSON.stringify({
            message,
            conversation_id: conversationId || undefined,
          }),
          signal: controller.signal,
        });

        if (!resp.ok || !resp.body) {
          const data = await resp.json().catch(() => ({}));
          throw new Error(data?.error?.message || `Chat failed (${resp.status})`);
        }

        const reader = resp.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          const chunks = buffer.split("\n\n");
          buffer = chunks.pop() || "";

          for (const rawBlock of chunks) {
            const lines = rawBlock.split("\n");
            let eventType = "message";
            const dataLines = [];

            for (const line of lines) {
              if (line.startsWith("event:")) {
                eventType = line.slice(6).trim();
              } else if (line.startsWith("data:")) {
                dataLines.push(line.slice(5).trim());
              }
            }

            if (dataLines.length === 0) continue;
            let payload = {};
            try {
              payload = JSON.parse(dataLines.join("\n"));
            } catch {
              continue;
            }

            switch (eventType) {
              case "status":
                setStatusMessage(payload.message || "");
                break;
              case "token":
                onToken?.(payload.text || "");
                break;
              case "tool_start":
                onToolStart?.(payload);
                break;
              case "tool_result":
                onToolResult?.(payload);
                break;
              case "cart_update":
                if (payload.cart) onCartUpdate?.(payload.cart);
                break;
              case "order_update":
                if (payload.order) onOrderUpdate?.(payload.order);
                break;
              case "done":
                onDone?.(payload);
                setStatusMessage("");
                break;
              case "error":
                setError(payload.message || "Genie encountered an error.");
                setStatusMessage("");
                break;
              default:
                break;
            }
          }
        }
      } catch (err) {
        if (err.name !== "AbortError") {
          setError(err.message || "Unable to reach Twiggy Genie backend.");
        }
        setStatusMessage("");
      } finally {
        inFlightRef.current = false;
        setIsStreaming(false);
        abortRef.current = null;
      }
    },
    [token, onCartUpdate, onOrderUpdate]
  );

  const stopStream = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  return { isStreaming, statusMessage, error, setError, sendMessage, stopStream };
}

