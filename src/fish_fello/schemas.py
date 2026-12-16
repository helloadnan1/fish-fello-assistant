"""Pydantic shapes for model output (Session 3).

The model may return text that *looks* like JSON. We still parse it with
these classes. If a field is missing, the wrong type, or an unknown intent
label, Pydantic raises an error instead of letting bad data continue.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator


class Intent(str, Enum):
    """What the customer appears to want."""

    inventory = "inventory"
    policy = "policy"
    order_status = "order_status"
    prepare_order = "prepare_order"
    chitchat = "chitchat"
    greeting = "greeting"
    unknown = "unknown"


class ReplyLanguage(str, Enum):
    english = "en"
    bangla = "bn"


class Citation(BaseModel):
    """A pointer to a document we actually retrieved.

    In this milestone the list will usually be empty. Later (RAG) we fill it
    only from real retrieved passages — never invented policy text.
    """

    source_name: str = Field(description="File or document name, for example demo_delivery.md")
    quote: str = Field(default="", description="Short excerpt copied from that source")


class ToolRequest(BaseModel):
    """A tool the assistant wants to call. Names must match our allow-list later."""

    name: Literal["check_inventory", "lookup_order_status", "prepare_order_request"]
    arguments: dict[str, Any] = Field(default_factory=dict)


class Escalation(BaseModel):
    """Staff should review when the assistant cannot safely finish the turn."""

    needed: bool = False
    reason: str = Field(default="", description="Empty when needed is false")


class AssistantReply(BaseModel):
    """One structured turn from the assistant.

    customer_facing_text is what we may show the customer.
    The other fields are for our program (routing, tools, staff review).
    """

    intent: Intent
    language: ReplyLanguage
    customer_facing_text: str = Field(min_length=1)
    citations: list[Citation] = Field(default_factory=list)
    tool_requests: list[ToolRequest] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0, description="0.0 = guess, 1.0 = certain")
    escalation: Escalation = Field(default_factory=Escalation)

    @field_validator("customer_facing_text")
    @classmethod
    def text_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("customer_facing_text cannot be only whitespace")
        return cleaned

    model_config = {"extra": "forbid"}


def strip_markdown_fence(raw: str) -> str:
    """Models sometimes wrap JSON in ```json ... ```. That is not valid JSON by itself."""
    text = raw.strip()
    if not text.startswith("```"):
        return text
    lines = text.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def parse_assistant_reply(raw: str) -> AssistantReply:
    """Validate model text. Raises pydantic.ValidationError or json errors."""
    return AssistantReply.model_validate_json(strip_markdown_fence(raw))


def format_validation_error(error: ValidationError) -> str:
    """Beginner-friendly list of what went wrong."""
    parts = [f"{err['loc']}: {err['msg']}" for err in error.errors()]
    return "Validation failed:\n- " + "\n- ".join(parts)
