import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

# Explicit affirmative confirmation patterns for order placement (deterministic, LLM-independent).
# Supports both English and Hinglish confirmations while keeping strict negative blocking.
_EXPLICIT_YES_PATTERNS = (
    re.compile(r"^\s*(yes|yep|yeah|yup|sure|ok|okay|confirm|confirmed|go ahead|proceed|place it|place order|place the order|confirm order|confirm the order|book it|do it|haan|ha|haa|hanji|theek hai|thik hai)\s*[.!]*\s*$", re.I),
    re.compile(r"^\s*(yes|yep|yeah|confirm|confirmed|go ahead|proceed|haan|ha|haa|theek hai|thik hai)\b[,!.\s]+(please\s+)?(deliver|send|ship|place|confirm|proceed|book|go ahead|order|kar do|kardo|karo)\b", re.I),
    re.compile(r"\b(yes[, ]+|haan[, ]+)?(i\s+)?(explicitly\s+)?(confirm|approve)\b.*\b(order|total|amount|purchase)\b", re.I),
    re.compile(r"\b(yes[, ]+|haan[, ]+)?(i\s+)?(explicitly\s+)?(confirm|approve)\b.*(₹|rs\.?|inr|\d{3,6})", re.I),
    re.compile(r"\b(yes[, ]+|haan[, ]+)?(please\s+)?(place\s+(the|my)\s+order|order\s+place\s+kar\s*do)\b", re.I),
)

# Negative or cart-change cues override affirmative words so ambiguous messages never place an order.
_NEGATIVE_OR_CHANGE_PATTERNS = (
    re.compile(r"\b(no|nope|don'?t|do not|cancel|wait|hold on|stop|not yet|change|remove|add|replace|instead|modify|update|nahi|nahin|mat|ruko|badlo|hatao)\b", re.I),
    re.compile(r"\?"),
)


def is_explicit_confirmation(user_message: str) -> bool:
    """Return True only when the current user turn is an unambiguous confirmation."""
    text = (user_message or "").strip()
    if not text:
        return False
    for neg in _NEGATIVE_OR_CHANGE_PATTERNS:
        if neg.search(text):
            return False
    return any(p.search(text) for p in _EXPLICIT_YES_PATTERNS)


def is_explicit_high_value_ack(user_message: str, expected_total: int) -> bool:
    """Return True when the user explicitly confirms an order strictly above INR 2,000.

    Requires either stating the exact INR total alongside confirmation, or explicitly
    confirming the high-value order/amount (a bare 'ok' is rejected above INR 2,000).
    """
    if not is_explicit_confirmation(user_message):
        return False
    digits = re.sub(r"[,\s]", "", user_message)
    if str(expected_total) in digits:
        return True
    return bool(re.search(r"\b(confirm|approve)\b.*\b(order|total|amount|high)\b", user_message, re.I))


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


@dataclass
class ConfirmationState:
    pending_confirmation_id: str | None = None
    pending_cart_version: int | None = None
    preview_total: int | None = None
    expires_at: datetime | None = None
    awaiting_confirmation: bool = False
    high_value_ack_required: bool = False
    high_value_warning_shown: bool = False
    preview_turn_number: int | None = None
    high_value_turn_number: int | None = None
    in_flight_placement: bool = False


class ConfirmationGateStore:
    """In-memory per-(user_id, conversation_id) deterministic confirmation gate.

    NOTE (single-process hackathon limitation): In multi-worker production deployments,
    back this state with PostgreSQL or Redis. The underlying backend order_confirmations
    table remains the authoritative database-level guard across all processes.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._states: dict[tuple[str, str], ConfirmationState] = {}
        self._turns: dict[tuple[str, str], int] = {}

    def _key(self, user_id: str, conversation_id: str) -> tuple[str, str]:
        return (user_id, conversation_id)

    def next_turn(self, user_id: str, conversation_id: str) -> int:
        with self._lock:
            key = self._key(user_id, conversation_id)
            turn = self._turns.get(key, 0) + 1
            self._turns[key] = turn
            return turn

    def get(self, user_id: str, conversation_id: str) -> ConfirmationState:
        with self._lock:
            return self._states.get(self._key(user_id, conversation_id), ConfirmationState())

    def record_preview(self, user_id: str, conversation_id: str, preview_result: dict[str, Any], turn_number: int) -> None:
        conf_id = preview_result.get("confirmation_id")
        if not conf_id:
            return
        preview_obj = preview_result.get("preview") or {}
        total = preview_result.get("final_amount") or preview_obj.get("total")
        hv_req = bool(preview_result.get("requires_high_value_confirmation", False))
        expires_at = _parse_iso_utc(preview_result.get("expires_at"))
        cart_version = preview_obj.get("cart_version")

        with self._lock:
            self._states[self._key(user_id, conversation_id)] = ConfirmationState(
                pending_confirmation_id=str(conf_id),
                pending_cart_version=int(cart_version) if cart_version is not None else None,
                preview_total=int(total) if total is not None else None,
                expires_at=expires_at,
                awaiting_confirmation=True,
                high_value_ack_required=hv_req,
                high_value_warning_shown=hv_req,
                preview_turn_number=turn_number,
                high_value_turn_number=turn_number if hv_req else None,
                in_flight_placement=False,
            )

    def invalidate(self, user_id: str, conversation_id: str) -> None:
        with self._lock:
            self._states.pop(self._key(user_id, conversation_id), None)

    def check_and_authorize_place_order(
        self,
        *,
        user_id: str,
        conversation_id: str,
        user_message: str,
        current_turn: int,
        llm_args: dict[str, Any],
    ) -> tuple[bool, dict[str, Any], dict[str, Any] | None]:
        """Deterministically allow or block place_order independently of the LLM.

        Returns (allowed, sanitized_args, error_payload_if_blocked).
        """
        with self._lock:
            key = self._key(user_id, conversation_id)
            state = self._states.get(key)

            if state is None or not state.awaiting_confirmation or not state.pending_confirmation_id:
                return (
                    False,
                    {},
                    {
                        "success": False,
                        "error": {
                            "code": "CONFIRMATION_REQUIRED",
                            "message": (
                                "Order blocked: call preview_order first and obtain explicit user "
                                "confirmation before placing an order."
                            ),
                        },
                    },
                )

            if state.in_flight_placement:
                return (
                    False,
                    {},
                    {
                        "success": False,
                        "error": {
                            "code": "DUPLICATE_SUBMISSION_BLOCKED",
                            "message": "An order placement is already in progress for this preview.",
                        },
                    },
                )

            if state.expires_at and datetime.now(timezone.utc) >= state.expires_at:
                self._states.pop(key, None)
                return (
                    False,
                    {},
                    {
                        "success": False,
                        "error": {
                            "code": "CONFIRMATION_EXPIRED",
                            "message": "The pending order preview has expired. Please preview the order again.",
                        },
                    },
                )

            # A preview generated in the SAME turn cannot be immediately confirmed in the same turn.
            if state.preview_turn_number is not None and current_turn <= state.preview_turn_number:
                return (
                    False,
                    {},
                    {
                        "success": False,
                        "error": {
                            "code": "EXPLICIT_USER_CONFIRMATION_REQUIRED",
                            "message": (
                                "Order blocked: present the order preview to the user and wait for "
                                "their explicit confirmation in the next message before calling place_order."
                            ),
                        },
                    },
                )

            if not is_explicit_confirmation(user_message):
                return (
                    False,
                    {},
                    {
                        "success": False,
                        "error": {
                            "code": "EXPLICIT_USER_CONFIRMATION_REQUIRED",
                            "message": (
                                "Order blocked: the user's message does not clearly confirm placing "
                                "the order. Ask them to reply clearly with 'Yes, confirm' or 'Place the order'."
                            ),
                        },
                    },
                )

            # Always use the server-trusted confirmation_id from preview_order — never trust LLM-supplied IDs.
            sanitized: dict[str, Any] = {
                "confirmation_id": state.pending_confirmation_id,
            }
            if llm_args.get("delivery_address"):
                sanitized["delivery_address"] = str(llm_args["delivery_address"]).strip()

            if state.high_value_ack_required:
                if state.preview_total is None or not is_explicit_high_value_ack(user_message, state.preview_total):
                    return (
                        False,
                        {},
                        {
                            "success": False,
                            "error": {
                                "code": "HIGH_VALUE_CONFIRMATION_REQUIRED",
                                "message": (
                                    f"Order total ₹{state.preview_total} exceeds ₹2,000 and requires "
                                    "explicit user confirmation of the high-value amount."
                                ),
                            },
                        },
                    )
                sanitized["high_value_acknowledged"] = True
                sanitized["expected_total"] = state.preview_total

            state.in_flight_placement = True
            return True, sanitized, None

    def complete_place_order(self, user_id: str, conversation_id: str, success: bool) -> None:
        with self._lock:
            key = self._key(user_id, conversation_id)
            if success:
                self._states.pop(key, None)
            elif key in self._states:
                self._states[key].in_flight_placement = False


confirmation_gate = ConfirmationGateStore()
