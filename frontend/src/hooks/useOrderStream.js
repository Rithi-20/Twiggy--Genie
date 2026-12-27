import { useEffect, useRef } from "react";
import { getApiBase } from "../services/api.js";

const TERMINAL_STATUSES = new Set(["DELIVERED", "CANCELLED"]);

/**
 * Subscribes to GET /api/orders/{orderId}/stream (SSE with Bearer JWT)
 * whenever there is an active non-terminal order.
 *
 * Calls onOrderUpdate(orderData) on every stage transition so both the
 * Tracking tab and chat timeline update live without manual refresh.
 */
export function useOrderStream({ token, order, onOrderUpdate }) {
  const seenStagesRef = useRef(new Set());
  const orderId = order?.id || order?.order_id || null;
  const orderStatus = order?.status || "";

  useEffect(() => {
    if (!token || !orderId || TERMINAL_STATUSES.has(orderStatus)) {
      return undefined;
    }

    const controller = new AbortController();
    let cancelled = false;

    async function connect() {
      try {
        const resp = await fetch(`${getApiBase()}/api/orders/${orderId}/stream`, {
          method: "GET",
          headers: {
            Authorization: `Bearer ${token}`,
            Accept: "text/event-stream",
          },
          signal: controller.signal,
        });

        if (!resp.ok || !resp.body) return;

        const reader = resp.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";

        while (!cancelled) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          const blocks = buffer.split("\n\n");
          buffer = blocks.pop() || "";

          for (const rawBlock of blocks) {
            const lines = rawBlock.split("\n");
            let eventType = "message";
            const dataLines = [];

            for (const line of lines) {
              if (line.startsWith("event:")) eventType = line.slice(6).trim();
              else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
            }
            if (dataLines.length === 0) continue;

            let payload = {};
            try {
              payload = JSON.parse(dataLines.join("\n"));
            } catch {
              continue;
            }

            if (eventType === "order_status" && payload?.id && payload?.status) {
              const stageKey = `${payload.id}:${payload.status}`;
              const isNewTransition = !seenStagesRef.current.has(stageKey);
              seenStagesRef.current.add(stageKey);
              onOrderUpdate?.(payload, isNewTransition);
            }
          }
        }
      } catch {
        // Ignore abort or transient stream drop; user can still refresh manually.
      }
    }

    connect();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [token, orderId, orderStatus, onOrderUpdate]);
}

