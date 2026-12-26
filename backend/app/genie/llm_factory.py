import json
from dataclasses import dataclass, field
from typing import Any

import httpx
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage

from app.config import settings

PROVIDER_CONFIGS: dict[str, dict[str, str]] = {
    "huggingface": {
        "base_url": "https://router.huggingface.co/v1/chat/completions",
        "default_model": "Qwen/Qwen2.5-7B-Instruct",
        "env_key": "HUGGINGFACE_API_KEY",
    },
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "default_model": "gemini-2.5-flash",
        "env_key": "GEMINI_API_KEY",
    },
    "groq": {
        "base_url": "https://api.groq.com/openai/v1/chat/completions",
        "default_model": "openai/gpt-oss-120b",
        "env_key": "GROQ_API_KEY",
    },
}


class LLMProviderError(Exception):
    """Raised when the configured LLM provider is missing credentials or fails."""

    def __init__(self, message: str, code: str = "LLM_PROVIDER_ERROR", status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class LLMResponse:
    message: AIMessage
    usage: dict[str, int] = field(default_factory=dict)
    streaming_supported: bool = False


def resolve_provider_settings() -> tuple[str, str, str, str]:
    """Return (provider, api_key, model, base_url). Raises LLMProviderError if unconfigured."""
    provider = (settings.llm_provider or "huggingface").strip().lower()
    cfg = PROVIDER_CONFIGS.get(provider)
    if cfg is None:
        raise LLMProviderError(
            f"Unsupported LLM_PROVIDER '{provider}'. Choose one of: {', '.join(sorted(PROVIDER_CONFIGS))}.",
            code="INVALID_LLM_PROVIDER",
            status_code=500,
        )

    key_map = {
        "huggingface": settings.huggingface_api_key,
        "gemini": settings.gemini_api_key,
        "groq": settings.groq_api_key,
    }
    api_key = key_map.get(provider, "").strip()
    if not api_key:
        raise LLMProviderError(
            f"Missing API key for LLM_PROVIDER='{provider}'. Set {cfg['env_key']} in backend/.env "
            "(or switch LLM_PROVIDER to huggingface, gemini, or groq with a valid key).",
            code="MISSING_LLM_API_KEY",
            status_code=503,
        )

    model = settings.llm_model.strip() or cfg["default_model"]
    return provider, api_key, model, cfg["base_url"]


def get_llm_status_summary() -> dict[str, Any]:
    """Return non-secret configuration status for health/debug endpoints."""
    provider = (settings.llm_provider or "huggingface").strip().lower()
    cfg = PROVIDER_CONFIGS.get(provider)
    if cfg is None:
        return {"provider": provider, "configured": False, "model": settings.llm_model or None}
    key_map = {
        "huggingface": settings.huggingface_api_key,
        "gemini": settings.gemini_api_key,
        "groq": settings.groq_api_key,
    }
    has_key = bool(key_map.get(provider, "").strip())
    return {
        "provider": provider,
        "configured": has_key,
        "model": settings.llm_model.strip() or cfg["default_model"],
        "env_key_required": cfg["env_key"],
    }


def _to_openai_messages(messages: list[BaseMessage]) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for msg in messages:
        if isinstance(msg, SystemMessage):
            converted.append({"role": "system", "content": str(msg.content)})
        elif isinstance(msg, HumanMessage):
            converted.append({"role": "user", "content": str(msg.content)})
        elif isinstance(msg, AIMessage):
            entry: dict[str, Any] = {"role": "assistant", "content": msg.content if msg.content else ""}
            if msg.tool_calls:
                entry["tool_calls"] = [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {
                            "name": tc["name"],
                            "arguments": json.dumps(tc.get("args") or {}),
                        },
                    }
                    for tc in msg.tool_calls
                ]
            converted.append(entry)
        elif isinstance(msg, ToolMessage):
            converted.append(
                {
                    "role": "tool",
                    "tool_call_id": msg.tool_call_id,
                    "content": str(msg.content),
                }
            )
    return converted


class OpenAICompatibleToolLLM:
    """Single configurable adapter for Hugging Face Router, Gemini, and Groq.

    Uses the standard OpenAI Chat Completions tool-calling wire format over httpx,
    so switching providers requires only changing LLM_PROVIDER / LLM_MODEL in .env.
    Never silently falls back to another provider or fabricates tool calls.
    """

    def __init__(self, *, timeout_seconds: float = 60.0) -> None:
        self.timeout_seconds = timeout_seconds

    async def invoke(
        self,
        messages: list[BaseMessage],
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        provider, api_key, model, base_url = resolve_provider_settings()

        payload: dict[str, Any] = {
            "model": model,
            "messages": _to_openai_messages(messages),
            "temperature": settings.llm_temperature,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.post(base_url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise LLMProviderError(
                f"LLM request to {provider} ({model}) timed out.",
                code="LLM_TIMEOUT",
                status_code=504,
            ) from exc
        except httpx.RequestError as exc:
            raise LLMProviderError(
                f"Network error contacting {provider}: {exc}",
                code="LLM_NETWORK_ERROR",
                status_code=502,
            ) from exc

        if resp.status_code >= 400:
            # Extract concise provider error without ever exposing request headers/keys.
            try:
                err_json = resp.json()
                detail = (
                    err_json.get("error", {}).get("message")
                    if isinstance(err_json.get("error"), dict)
                    else err_json.get("error") or resp.text[:300]
                )
            except Exception:
                detail = resp.text[:300]
            raise LLMProviderError(
                f"LLM provider '{provider}' (model '{model}') returned HTTP {resp.status_code}: {detail}",
                code=f"LLM_HTTP_{resp.status_code}",
                status_code=502 if resp.status_code >= 500 else resp.status_code,
            )

        try:
            data = resp.json()
            choice = data["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError(
                f"Unexpected response format from {provider} ({model}).",
                code="LLM_BAD_RESPONSE",
                status_code=502,
            ) from exc

        content_text = choice.get("content") or ""
        parsed_tool_calls: list[dict[str, Any]] = []
        for idx, tc in enumerate(choice.get("tool_calls") or []):
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                args = {}
            parsed_tool_calls.append(
                {
                    "id": str(tc.get("id") or f"call_{idx}"),
                    "name": str(fn.get("name") or ""),
                    "args": args,
                    "type": "tool_call",
                }
            )

        raw_usage = data.get("usage") or {}
        usage: dict[str, int] = {}
        for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
            if isinstance(raw_usage.get(k), int):
                usage[k] = raw_usage[k]

        ai_msg = AIMessage(content=content_text, tool_calls=parsed_tool_calls)
        return LLMResponse(message=ai_msg, usage=usage, streaming_supported=False)


def create_llm_client() -> OpenAICompatibleToolLLM:
    return OpenAICompatibleToolLLM()

