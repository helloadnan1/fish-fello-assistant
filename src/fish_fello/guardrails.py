"""Small input, output, and tool-routing guardrails for the demo assistant."""

from __future__ import annotations

import re
import threading
import time
from collections import defaultdict, deque
from typing import Any

from fish_fello.schemas import AssistantReply, ToolRequest
from fish_fello.tools import check_inventory, lookup_order_status, prepare_order_request

MAX_INPUT_CHARACTERS = 2000
MAX_TOOL_CALLS_PER_TURN = 3
RATE_LIMIT_MAX_REQUESTS = 10
RATE_LIMIT_WINDOW_SECONDS = 60

_rate_lock = threading.Lock()
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)


class RateLimitExceeded(Exception):
    """Raised when a customer sends too many messages within the rate window."""


def check_rate_limit(
    key: str,
    *,
    max_requests: int = RATE_LIMIT_MAX_REQUESTS,
    window_seconds: int = RATE_LIMIT_WINDOW_SECONDS,
) -> None:
    """Enforce a sliding-window per-minute message limit per client."""
    now = time.monotonic()
    cutoff = now - window_seconds
    with _rate_lock:
        bucket = _rate_buckets[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= max_requests:
            raise RateLimitExceeded(
                "অনেক দ্রুত বার্তা পাঠানো হচ্ছে। অনুগ্রহ করে ১ মিনিট পর আবার চেষ্টা করুন।"
            )
        bucket.append(now)

_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{7,}\d)(?!\w)")
_ORDER_CLAIM = re.compile(r"\b(order|booking)\b.{0,35}\b(confirmed|placed|accepted)\b", re.I)
_PROMISE = re.compile(r"\b(guarantee|guaranteed|definitely available|will be delivered by)\b", re.I)


def validate_customer_input(text: str) -> str:
    """Reject empty or oversized input and return trimmed text."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Please enter a message.")
    cleaned = text.strip()
    if len(cleaned) > MAX_INPUT_CHARACTERS:
        raise ValueError(f"Message is too long; limit it to {MAX_INPUT_CHARACTERS} characters.")
    return cleaned


def redact_personal_data(text: str) -> str:
    """Replace common email and phone patterns before optional tracing."""
    return _PHONE.sub("[PHONE REDACTED]", _EMAIL.sub("[EMAIL REDACTED]", text))


def validate_customer_reply(reply: AssistantReply) -> AssistantReply:
    """Escalate risky generated claims instead of displaying them as facts."""
    text = reply.customer_facing_text
    if _ORDER_CLAIM.search(text) or _PROMISE.search(text):
        reply.customer_facing_text = (
            "I can't confirm an order or guarantee availability or delivery. "
            "A staff member must review this request."
        )
        reply.escalation.needed = True
        reply.escalation.reason = "unsafe order or availability claim removed"
    return reply


def run_allowed_tools(requests: list[ToolRequest]) -> list[dict[str, Any]]:
    """Run only the three planned tools, with a strict per-turn call limit."""
    if len(requests) > MAX_TOOL_CALLS_PER_TURN:
        raise ValueError(f"Too many tool requests; limit is {MAX_TOOL_CALLS_PER_TURN} per turn.")
    allowed = {
        "check_inventory": check_inventory,
        "lookup_order_status": lookup_order_status,
        "prepare_order_request": prepare_order_request,
    }
    results = []
    for request in requests:
        tool = allowed.get(request.name)
        if tool is None:  # Defensive check in addition to the Pydantic Literal.
            raise ValueError(f"Tool is not allowed: {request.name}")
        try:
            result = tool(**request.arguments)
        except TypeError as exc:
            raise ValueError(f"Invalid arguments for tool '{request.name}'.") from exc
        results.append({"name": request.name, "result": result})
    return results

