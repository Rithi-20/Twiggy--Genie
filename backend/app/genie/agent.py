import asyncio
import json
import logging
import re
import time
import uuid
from typing import Any, AsyncIterator

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.config import settings
from app.database import SessionLocal
from app.genie.confirmation import ConfirmationGateStore, confirmation_gate
from app.genie.context_service import get_ambient_context
from app.genie.events import format_sse
from app.genie.llm_factory import (
    LLMProviderError,
    OpenAICompatibleToolLLM,
    create_llm_client,
    resolve_provider_settings,
)
from app.genie.mcp_client import (
    MCPClientError,
    TwiggyMCPClientAdapter,
    _describe_exception,
    summarize_tool_result,
)
from app.genie.prompts import GENIE_SYSTEM_PROMPT
from app.genie.state import GenieState
from app.models.user import User
from app.services import order_service

logger = logging.getLogger("twiggy.genie")
_checkpointer = MemorySaver()


def _merge_usage(acc: dict[str, int], new: dict[str, int]) -> dict[str, int]:
    if not new:
        return acc
    merged = dict(acc)
    for k, v in new.items():
        merged[k] = merged.get(k, 0) + v
    return merged


_HINGLISH_PATTERN = re.compile(
    r"\b(kuch|dikhao|chahiye|andar|batao|mera|mere|meri|kahan|kitna|kitne|hai|hain|haan|nahi|nahin|karo|kardo|kar do|theek|thik|bhaiya|yaar|mast|aur|mujhe|bhi|se|ke|ko|mein|kaunsa|kaunsi|wala|wali|abhi)\b",
    re.I,
)


def _is_hinglish_message(text: str) -> bool:
    return bool(_HINGLISH_PATTERN.search(text or ""))


def _build_safe_trace_args(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Strip sensitive keys before emitting tool arguments to the SSE Tool Trace UI."""
    blocked = {"user_id", "token", "jwt", "authorization", "password", "api_key"}
    return {k: v for k, v in (args or {}).items() if k.lower() not in blocked}


def _compact_dish(dish: dict[str, Any]) -> dict[str, Any]:
    """Keep essential fields for LLM reasoning while avoiding token bloat."""
    out: dict[str, Any] = {
        "dish_id": dish.get("dish_id"),
        "name": dish.get("name"),
        "price": dish.get("price"),
        "veg_type": dish.get("veg_type"),
        "spice_level": dish.get("spice_level"),
        "eta_min": dish.get("eta_minutes"),
    }
    if dish.get("jain_friendly"):
        out["jain"] = True
    if dish.get("allergens"):
        out["allergens"] = dish["allergens"]
    if dish.get("rating") is not None:
        out["rating"] = dish["rating"]
    return out


def _compact_tool_result_for_llm(tool_name: str, result: dict[str, Any]) -> dict[str, Any]:
    """Shrink verbose MCP JSON before adding it to LLM context (preserves all critical facts)."""
    if not result.get("success", False):
        return result

    if tool_name == "search_restaurants":
        restaurants = result.get("restaurants") or []
        return {
            "success": True,
            "total": result.get("total", len(restaurants)),
            "applied_diet": result.get("applied_diet"),
            "excluded_allergens": result.get("excluded_allergens"),
            "restaurants": [
                {
                    "id": r.get("restaurant_id"),
                    "name": r.get("name"),
                    "city": r.get("city"),
                    "cuisine": r.get("cuisine"),
                    "rating": r.get("rating"),
                    "eta_min": r.get("eta_minutes"),
                    "dishes": [_compact_dish(d) for d in (r.get("matching_dishes") or [])[:3]],
                }
                for r in restaurants[:5]
            ],
        }

    if tool_name == "get_menu":
        r = result.get("restaurant") or {}
        dishes = result.get("dishes") or []
        return {
            "success": True,
            "restaurant": {
                "id": r.get("restaurant_id"),
                "name": r.get("name"),
                "city": r.get("city"),
                "cuisine": r.get("cuisine"),
                "rating": r.get("rating"),
                "is_open": r.get("is_open"),
                "eta_min": r.get("eta_minutes"),
            },
            "total_dishes": result.get("total_dishes", len(dishes)),
            "applied_diet": result.get("applied_diet"),
            "excluded_allergens": result.get("excluded_allergens"),
            "dishes": [_compact_dish(d) for d in dishes[:15]],
        }

    if tool_name == "preview_order":
        prev = result.get("preview") or {}
        return {
            "success": True,
            "confirmation_id": result.get("confirmation_id"),
            "restaurant": prev.get("restaurant_name"),
            "restaurant_id": prev.get("restaurant_id"),
            "items": [
                {
                    "dish_id": i.get("dish_id"),
                    "name": i.get("name"),
                    "qty": i.get("quantity"),
                    "unit_price": i.get("unit_price"),
                    "line_total": i.get("line_total"),
                }
                for i in (prev.get("items") or [])
            ],
            "total": result.get("final_amount"),
            "eta_minutes": prev.get("eta_minutes"),
            "delivery_address": result.get("delivery_address"),
            "needs_delivery_address": result.get("needs_delivery_address"),
            "requires_high_value_confirmation": result.get("requires_high_value_confirmation"),
            "expires_at": result.get("expires_at"),
            "message": result.get("message"),
        }

    return result


class GenieAgentRunner:
    """Minimal, genuine LangGraph StateGraph driving Twiggy's remote MCP server.

    Graph topology:
        START -> agent --(has tool_calls & iterations < max)--> tools -> agent
                         \\--(final text or max iterations)--> END
    """

    def __init__(
        self,
        *,
        llm: OpenAICompatibleToolLLM | None = None,
        gate: ConfirmationGateStore | None = None,
        checkpointer: MemorySaver | None = None,
    ) -> None:
        self.llm = llm or create_llm_client()
        self.gate = gate or confirmation_gate
        self.checkpointer = checkpointer or _checkpointer

    def _compile_graph(
        self,
        *,
        mcp_tools_schema: list[dict[str, Any]],
        mcp_session: Any,
        turn_number: int,
        preference_summary: str = "",
        ambient_summary: str = "",
        event_sink: list[tuple[str, dict[str, Any]]] | None = None,
        event_queue: asyncio.Queue | None = None,
    ):
        system_prompt = GENIE_SYSTEM_PROMPT
        if ambient_summary:
            system_prompt += f"\n\nCurrent time & weather context: {ambient_summary}"
        if preference_summary:
            system_prompt += (
                f"\n\nVerified past-order memory for this user (G2 — suggest 'your usual' when helpful, "
                f"and still verify safety/availability via MCP tools before ordering): {preference_summary}"
            )

        async def emit(event_type: str, data: dict[str, Any]) -> None:
            if event_sink is not None:
                event_sink.append((event_type, data))
            if event_queue is not None:
                await event_queue.put((event_type, data))

        async def agent_node(state: GenieState) -> dict[str, Any]:
            history = list(state["messages"])
            if len(history) > 12:
                history = history[-12:]
                while history and isinstance(history[0], ToolMessage):
                    history = history[1:]
            effective_prompt = system_prompt
            if _is_hinglish_message(state.get("user_message", "")):
                effective_prompt += (
                    "\n\nLANGUAGE REQUIREMENT FOR THIS TURN: The user wrote in Hinglish. "
                    "Reply in natural Hinglish (Roman Hindi + English, NOT pure English and NOT Devanagari). "
                    "Keep dish names, restaurant names, and prices accurate, and omit internal IDs."
                )
            messages: list[BaseMessage] = [SystemMessage(content=effective_prompt), *history]
            await emit("status", {"message": "Finding the best options for you..."})
            llm_resp = await self.llm.invoke(messages, tools=mcp_tools_schema)
            new_usage = _merge_usage(state.get("token_usage") or {}, llm_resp.usage)
            return {
                "messages": [llm_resp.message],
                "token_usage": new_usage,
            }

        friendly_tool_status = {
            "search_restaurants": "Searching nearby restaurants...",
            "get_menu": "Looking through the menu...",
            "add_to_cart": "Adding to your cart...",
            "view_cart": "Checking your cart...",
            "preview_order": "Preparing your order summary...",
            "place_order": "Placing your order...",
            "track_order": "Checking live order status...",
            "cancel_order": "Cancelling your order...",
        }

        async def tools_node(state: GenieState) -> dict[str, Any]:
            last_msg = state["messages"][-1]
            tool_calls = getattr(last_msg, "tool_calls", None) or []
            tool_messages: list[ToolMessage] = []
            tool_events = list(state.get("tool_events") or [])
            latest_cart = state.get("latest_cart")
            latest_order = state.get("latest_order")
            pending_preview = state.get("pending_preview")
            user_id = state["user_id"]
            conversation_id = state["conversation_id"]
            user_message = state["user_message"]

            for tc in tool_calls:
                name = str(tc.get("name") or "")
                raw_args = dict(tc.get("args") or {})
                call_id = str(tc.get("id") or str(uuid.uuid4()))
                safe_args = _build_safe_trace_args(name, raw_args)
                t0 = time.perf_counter()

                await emit("status", {"message": friendly_tool_status.get(name, "Checking details...")})
                await emit("tool_start", {"tool": name, "arguments": safe_args})

                # Deterministic confirmation gate before calling place_order on MCP.
                if name == "place_order":
                    allowed, sanitized_args, blocked_err = self.gate.check_and_authorize_place_order(
                        user_id=user_id,
                        conversation_id=conversation_id,
                        user_message=user_message,
                        current_turn=turn_number,
                        llm_args=raw_args,
                    )
                    if not allowed:
                        duration_ms = round((time.perf_counter() - t0) * 1000)
                        result = blocked_err or {
                            "success": False,
                            "error": {"code": "CONFIRMATION_REQUIRED", "message": "Confirmation required."},
                        }
                        summary = summarize_tool_result(name, result)
                        ev = {
                            "tool": name,
                            "arguments": safe_args,
                            "success": False,
                            "summary": summary,
                            "duration_ms": duration_ms,
                            "gate_blocked": True,
                        }
                        tool_events.append(ev)
                        await emit("tool_result", ev)
                        tool_messages.append(ToolMessage(content=json.dumps(result), tool_call_id=call_id, name=name))
                        continue
                    exec_args = sanitized_args
                else:
                    exec_args = {k: v for k, v in raw_args.items() if k != "user_id"}

                result = await TwiggyMCPClientAdapter.call_tool(mcp_session, name, exec_args)
                duration_ms = round((time.perf_counter() - t0) * 1000)
                success = bool(result.get("success", False))

                if name == "place_order":
                    self.gate.complete_place_order(user_id, conversation_id, success=success)

                # Keep confirmation gate synchronized with cart mutations and previews.
                if name == "add_to_cart" and success:
                    self.gate.invalidate(user_id, conversation_id)
                    pending_preview = None
                    latest_cart = result.get("cart")
                    await emit("cart_update", {"cart": latest_cart})
                elif name == "view_cart" and success:
                    latest_cart = result.get("cart")
                    await emit("cart_update", {"cart": latest_cart})
                elif name == "preview_order" and success:
                    self.gate.record_preview(user_id, conversation_id, result, turn_number)
                    pending_preview = result
                elif name == "place_order" and success:
                    latest_order = result.get("order") or result
                    pending_preview = None
                    await emit("order_update", {"order": latest_order})
                    # Refresh empty cart view implicitly for UI.
                    latest_cart = {"items": [], "item_count": 0, "subtotal": 0, "total": 0, "restaurant_id": None}
                    await emit("cart_update", {"cart": latest_cart})
                elif name in ("track_order", "cancel_order") and success:
                    latest_order = result.get("order") or result
                    await emit("order_update", {"order": latest_order})

                summary = summarize_tool_result(name, result)
                ev = {
                    "tool": name,
                    "arguments": safe_args,
                    "success": success,
                    "summary": summary,
                    "duration_ms": duration_ms,
                }
                tool_events.append(ev)
                await emit("tool_result", ev)
                compact_for_llm = _compact_tool_result_for_llm(name, result)
                tool_messages.append(
                    ToolMessage(
                        content=json.dumps(compact_for_llm, ensure_ascii=False, separators=(",", ":")),
                        tool_call_id=call_id,
                        name=name,
                    )
                )

            return {
                "messages": tool_messages,
                "iterations": state.get("iterations", 0) + 1,
                "tool_events": tool_events,
                "latest_cart": latest_cart,
                "latest_order": latest_order,
                "pending_preview": pending_preview,
            }

        def route_after_agent(state: GenieState) -> str:
            last_msg = state["messages"][-1]
            tool_calls = getattr(last_msg, "tool_calls", None) or []
            if tool_calls and state.get("iterations", 0) < state.get("max_iterations", settings.genie_max_tool_iterations):
                return "tools"
            return END

        graph = StateGraph(GenieState)
        graph.add_node("agent", agent_node)
        graph.add_node("tools", tools_node)
        graph.add_edge(START, "agent")
        graph.add_conditional_edges("agent", route_after_agent, {"tools": "tools", END: END})
        graph.add_edge("tools", "agent")
        return graph.compile(checkpointer=self.checkpointer)

    async def run_turn(
        self,
        *,
        user_id: str,
        bearer_token: str,
        message: str,
        conversation_id: str,
        mcp_url: str | None = None,
        mcp_adapter: TwiggyMCPClientAdapter | None = None,
        event_queue: asyncio.Queue | None = None,
    ) -> dict[str, Any]:
        """Run one Genie turn and return final text, tool events, state, and token usage."""
        turn_number = self.gate.next_turn(user_id, conversation_id)
        thread_id = f"{user_id}:{conversation_id}"
        events: list[tuple[str, dict[str, Any]]] = []
        adapter = mcp_adapter or TwiggyMCPClientAdapter(bearer_token=bearer_token, mcp_url=mcp_url)

        def _load_turn_context() -> tuple[str, str]:
            pref = ""
            ambient = ""
            try:
                with SessionLocal() as db:
                    user = db.get(User, user_id)
                    if user is None:
                        return "", ""
                    prefs = order_service.get_user_order_preferences(db, user)
                    pref = prefs["summary"] if prefs else ""
                    ambient = get_ambient_context(user.city)["summary"]
            except Exception:
                pass
            return pref, ambient

        pref_summary, ambient_summary = await asyncio.to_thread(_load_turn_context)

        async with adapter.session() as mcp_session:
            tools_schema = await adapter.list_tools(mcp_session)
            compiled = self._compile_graph(
                mcp_tools_schema=tools_schema,
                mcp_session=mcp_session,
                turn_number=turn_number,
                preference_summary=pref_summary,
                ambient_summary=ambient_summary,
                event_sink=events,
                event_queue=event_queue,
            )
            final_state = await compiled.ainvoke(
                {
                    "messages": [HumanMessage(content=message)],
                    "user_id": user_id,
                    "conversation_id": conversation_id,
                    "user_message": message,
                    "iterations": 0,
                    "max_iterations": settings.genie_max_tool_iterations,
                    "tool_events": [],
                    "latest_cart": None,
                    "latest_order": None,
                    "pending_preview": None,
                    "token_usage": {},
                },
                config={"configurable": {"thread_id": thread_id}},
            )

        last_msg = final_state["messages"][-1]
        reply_text = str(last_msg.content) if isinstance(last_msg, AIMessage) and last_msg.content else ""
        if not reply_text and final_state.get("iterations", 0) >= final_state.get("max_iterations", 6):
            reply_text = "I hit the maximum tool-call limit for this turn. Please rephrase or narrow your request."

        return {
            "conversation_id": conversation_id,
            "reply": reply_text,
            "tool_events": final_state.get("tool_events") or [],
            "latest_cart": final_state.get("latest_cart"),
            "latest_order": final_state.get("latest_order"),
            "pending_preview": final_state.get("pending_preview"),
            "token_usage": final_state.get("token_usage") or {},
            "events": events,
            "streaming_supported": False,
        }

    async def stream_turn(
        self,
        *,
        user_id: str,
        bearer_token: str,
        message: str,
        conversation_id: str,
        mcp_url: str | None = None,
    ) -> AsyncIterator[str]:
        """Yield live SSE events immediately as each LangGraph step & MCP tool executes.

        Uses an asyncio.Queue so status, tool_start, tool_result, cart_update, and
        order_update events stream in real time instead of buffering until turn end.
        """
        yield format_sse("status", {"message": "Getting ready..."})
        try:
            resolve_provider_settings()
        except LLMProviderError as exc:
            yield format_sse("error", {"code": exc.code, "message": exc.message})
            return

        queue: asyncio.Queue = asyncio.Queue()
        done_sentinel = object()
        result_box: dict[str, Any] = {}
        error_box: dict[str, BaseException] = {}

        async def _worker() -> None:
            try:
                result_box["outcome"] = await self.run_turn(
                    user_id=user_id,
                    bearer_token=bearer_token,
                    message=message,
                    conversation_id=conversation_id,
                    mcp_url=mcp_url,
                    event_queue=queue,
                )
            except BaseException as exc:
                error_box["exc"] = exc
            finally:
                await queue.put((done_sentinel, None))

        task = asyncio.create_task(_worker())
        yield format_sse("status", {"message": "Checking nearby restaurants & menus..."})

        while True:
            ev_type, ev_data = await queue.get()
            if ev_type is done_sentinel:
                break
            yield format_sse(ev_type, ev_data)

        await task

        if "exc" in error_box:
            exc = error_box["exc"]
            if isinstance(exc, LLMProviderError):
                yield format_sse("error", {"code": exc.code, "message": exc.message})
                return
            if isinstance(exc, MCPClientError):
                yield format_sse("error", {"code": exc.code, "message": exc.message})
                return
            logger.exception("Unexpected error while running Genie turn", exc_info=exc)
            root: BaseException = exc
            while hasattr(root, "exceptions") and getattr(root, "exceptions"):
                root = getattr(root, "exceptions")[0]
            if isinstance(root, LLMProviderError):
                yield format_sse("error", {"code": root.code, "message": root.message})
                return
            if isinstance(root, MCPClientError):
                yield format_sse("error", {"code": root.code, "message": root.message})
                return
            safe_detail = _describe_exception(root)
            if "hf_" in safe_detail.lower() or "gsk_" in safe_detail.lower() or "aiza" in safe_detail.lower():
                safe_detail = type(root).__name__
            yield format_sse("error", {"code": "GENIE_ERROR", "message": f"Genie error ({safe_detail})"})
            return

        outcome = result_box["outcome"]
        if outcome["pending_preview"] is not None:
            yield format_sse("status", {"message": "Ready when you are — please confirm to order"})

        if outcome["reply"]:
            yield format_sse("token", {"text": outcome["reply"]})

        yield format_sse(
            "done",
            {
                "conversation_id": conversation_id,
                "token_usage": outcome["token_usage"],
                "streaming_mode": "turn_complete",
            },
        )


genie_runner = GenieAgentRunner()

