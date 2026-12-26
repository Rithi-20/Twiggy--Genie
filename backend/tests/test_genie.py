import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app.genie.agent import GenieAgentRunner, genie_runner
from app.genie.confirmation import ConfirmationGateStore
from app.genie.llm_factory import LLMResponse
from app.genie.mcp_client import (
    mcp_tools_to_openai_schema,
    parse_mcp_tool_result,
)
from app.mcp.auth import _current_user_id
from app.mcp.server import mcp_server


class FakeLLM:
    """Deterministic scripted LLM for testing LangGraph orchestration without API keys."""

    def __init__(self, responses: list[AIMessage]) -> None:
        self._responses = list(responses)
        self.calls: list[list[Any]] = []

    async def invoke(self, messages, tools=None) -> LLMResponse:
        self.calls.append(list(messages))
        if not self._responses:
            return LLMResponse(message=AIMessage(content="Done."))
        return LLMResponse(
            message=self._responses.pop(0),
            usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        )


class LocalMCPAdapter:
    """Calls the real registered MCPServer tools scoped to user_id for deterministic tests."""

    def __init__(self, user_id: str) -> None:
        self.user_id = user_id

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def session(self):
        yield self

    async def list_tools(self, _session):
        tools = await mcp_server.list_tools()
        return mcp_tools_to_openai_schema(tools)

    async def call_tool(self, name: str, arguments: dict[str, Any]):
        tok = _current_user_id.set(self.user_id)
        try:
            raw = await mcp_server.call_tool(name, arguments)
            return parse_mcp_tool_result(raw)
        finally:
            _current_user_id.reset(tok)


def _eval_user(client: TestClient, diet: str = "veg", allergens: list[str] | None = None, city: str = "Bengaluru"):
    tok_r = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": 500},
    )
    assert tok_r.status_code == 201
    token = tok_r.json()["token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    return me["id"], token


def _parse_sse(raw: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    ev_type = "message"
    data_lines = []
    for line in raw.splitlines():
        if not line:
            if data_lines:
                events.append((ev_type, json.loads("\n".join(data_lines))))
            ev_type = "message"
            data_lines = []
            continue
        if line.startswith("event:"):
            ev_type = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())
    return events


def test_confirmation_gate_rules():
    gate = ConfirmationGateStore()
    uid_a, uid_b = "user-a", "user-b"
    conv_1, conv_2 = "conv-1", "conv-2"

    # 11: Blocked without preview
    t1 = gate.next_turn(uid_a, conv_1)
    ok, _, err = gate.check_and_authorize_place_order(
        user_id=uid_a, conversation_id=conv_1, user_message="yes", current_turn=t1, llm_args={}
    )
    assert not ok and err["error"]["code"] == "CONFIRMATION_REQUIRED"

    # Record preview on turn 1
    gate.record_preview(
        uid_a,
        conv_1,
        {
            "confirmation_id": "cnf_trusted_1",
            "final_amount": 300,
            "requires_high_value_confirmation": False,
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
            "preview": {"cart_version": 2, "total": 300},
        },
        turn_number=t1,
    )

    # Same-turn auto-confirm blocked
    ok, _, err = gate.check_and_authorize_place_order(
        user_id=uid_a, conversation_id=conv_1, user_message="yes", current_turn=t1, llm_args={}
    )
    assert not ok and err["error"]["code"] == "EXPLICIT_USER_CONFIRMATION_REQUIRED"

    # 12 & 13: Generic request does not count as confirmation
    t2 = gate.next_turn(uid_a, conv_1)
    for msg in ("I want pizza", "checkout", "add to cart", "yes?", "no, wait"):
        ok, _, err = gate.check_and_authorize_place_order(
            user_id=uid_a, conversation_id=conv_1, user_message=msg, current_turn=t2, llm_args={}
        )
        assert not ok

    # 17 & 18: Scoped to user and conversation
    ok_b, _, _ = gate.check_and_authorize_place_order(
        user_id=uid_b, conversation_id=conv_1, user_message="yes", current_turn=t2, llm_args={}
    )
    assert not ok_b
    ok_c2, _, _ = gate.check_and_authorize_place_order(
        user_id=uid_a, conversation_id=conv_2, user_message="yes", current_turn=t2, llm_args={}
    )
    assert not ok_c2

    # 14: Explicit confirmation permits placement and uses server-trusted confirmation_id
    ok, sanitized, err = gate.check_and_authorize_place_order(
        user_id=uid_a,
        conversation_id=conv_1,
        user_message="Yes, place the order",
        current_turn=t2,
        llm_args={"confirmation_id": "cnf_spoofed_by_llm"},
    )
    assert ok and err is None
    assert sanitized["confirmation_id"] == "cnf_trusted_1"

    # 20: Duplicate in-flight placement prevented
    ok_dup, _, err_dup = gate.check_and_authorize_place_order(
        user_id=uid_a, conversation_id=conv_1, user_message="yes", current_turn=t2, llm_args={}
    )
    assert not ok_dup and err_dup["error"]["code"] == "DUPLICATE_SUBMISSION_BLOCKED"
    gate.complete_place_order(uid_a, conv_1, success=True)

    # 15 & 16: Expired preview & invalidation after cart change
    t3 = gate.next_turn(uid_a, conv_1)
    gate.record_preview(
        uid_a,
        conv_1,
        {
            "confirmation_id": "cnf_exp",
            "final_amount": 300,
            "requires_high_value_confirmation": False,
            "expires_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
            "preview": {"cart_version": 3, "total": 300},
        },
        turn_number=t3,
    )
    t4 = gate.next_turn(uid_a, conv_1)
    ok_exp, _, err_exp = gate.check_and_authorize_place_order(
        user_id=uid_a, conversation_id=conv_1, user_message="yes", current_turn=t4, llm_args={}
    )
    assert not ok_exp and err_exp["error"]["code"] == "CONFIRMATION_EXPIRED"

    gate.record_preview(
        uid_a,
        conv_1,
        {
            "confirmation_id": "cnf_mod",
            "final_amount": 300,
            "requires_high_value_confirmation": False,
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
            "preview": {"cart_version": 4, "total": 300},
        },
        turn_number=t4,
    )
    gate.invalidate(uid_a, conv_1)
    t5 = gate.next_turn(uid_a, conv_1)
    ok_inv, _, err_inv = gate.check_and_authorize_place_order(
        user_id=uid_a, conversation_id=conv_1, user_message="yes", current_turn=t5, llm_args={}
    )
    assert not ok_inv and err_inv["error"]["code"] == "CONFIRMATION_REQUIRED"

    # 19: High-value (> 2000) requires explicit high-value ack (bare 'ok' rejected)
    gate.record_preview(
        uid_a,
        conv_1,
        {
            "confirmation_id": "cnf_hv",
            "final_amount": 3430,
            "requires_high_value_confirmation": True,
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
            "preview": {"cart_version": 5, "total": 3430},
        },
        turn_number=t5,
    )
    t6 = gate.next_turn(uid_a, conv_1)
    ok_bare, _, err_bare = gate.check_and_authorize_place_order(
        user_id=uid_a, conversation_id=conv_1, user_message="ok", current_turn=t6, llm_args={}
    )
    assert not ok_bare and err_bare["error"]["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

    ok_hv, hv_args, _ = gate.check_and_authorize_place_order(
        user_id=uid_a,
        conversation_id=conv_1,
        user_message="Yes, I confirm the order total of ₹3430",
        current_turn=t6,
        llm_args={},
    )
    assert ok_hv and hv_args["high_value_acknowledged"] is True and hv_args["expected_total"] == 3430


def test_langgraph_agent_tools_memory_and_bounded_loop(client: TestClient):
    uid, tok = _eval_user(client, diet="veg", allergens=["peanut"], city="Bengaluru")
    adapter = LocalMCPAdapter(uid)
    gate = ConfirmationGateStore()

    fake_llm = FakeLLM(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {"id": "c1", "name": "search_restaurants", "args": {"max_price": 300, "limit": 2}, "type": "tool_call"}
                ],
            ),
            AIMessage(content="I found vegetarian peanut-free options under ₹300."),
            AIMessage(content="Yes, I remember you asked for vegetarian options under ₹300."),
        ]
    )
    runner = GenieAgentRunner(llm=fake_llm, gate=gate)

    out1 = asyncio.run(
        runner.run_turn(
            user_id=uid,
            bearer_token=tok,
            message="Find veg food under 300",
            conversation_id="conv_mem_1",
            mcp_adapter=adapter,
        )
    )
    assert out1["tool_events"][0]["tool"] == "search_restaurants"
    assert out1["tool_events"][0]["success"] is True
    assert "peanut-free" in out1["reply"]

    # Turn 2 checks memory
    out2 = asyncio.run(
        runner.run_turn(
            user_id=uid,
            bearer_token=tok,
            message="What did I ask for?",
            conversation_id="conv_mem_1",
            mcp_adapter=adapter,
        )
    )
    assert any("Find veg food under 300" in str(m.content) for m in fake_llm.calls[-1])
    assert "remember" in out2["reply"].lower()


def test_genie_chat_sse_auth_and_events(client: TestClient, monkeypatch):
    # 22: Requires auth
    unauth = client.post("/api/genie/chat", json={"message": "hi"})
    assert unauth.status_code == 401

    _, tok = _eval_user(client, diet="veg", city="Bengaluru")

    async def fake_stream_turn(**_kwargs):
        yield "event: status\ndata: {\"message\": \"Searching...\"}\n\n"
        yield "event: tool_start\ndata: {\"tool\": \"search_restaurants\", \"arguments\": {}}\n\n"
        yield "event: tool_result\ndata: {\"tool\": \"search_restaurants\", \"success\": true, \"summary\": \"Found 3\"}\n\n"
        yield "event: token\ndata: {\"text\": \"Hello from Genie!\"}\n\n"
        yield "event: done\ndata: {\"conversation_id\": \"conv_sse_1\"}\n\n"

    monkeypatch.setattr(genie_runner, "stream_turn", fake_stream_turn)

    resp = client.post(
        "/api/genie/chat",
        headers={"Authorization": f"Bearer {tok}"},
        json={"message": "Find veg food", "conversation_id": "conv_sse_1"},
    )
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers["content-type"]

    events = _parse_sse(resp.text)
    ev_types = [t for t, _ in events]
    assert "status" in ev_types
    assert "tool_start" in ev_types
    assert "tool_result" in ev_types
    assert "token" in ev_types
    assert "done" in ev_types
    done_payload = next(p for t, p in events if t == "done")
    assert done_payload["conversation_id"] == "conv_sse_1"

