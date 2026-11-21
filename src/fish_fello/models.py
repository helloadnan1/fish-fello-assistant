"""LangChain chat models with a simple primary/fallback choice.

Keep prompts and messages free of real customer details when tracing is enabled.
"""

from __future__ import annotations

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import HumanMessage

from fish_fello.config import (
    FALLBACK_MODEL,
    MODEL_API_KEY,
    PRIMARY_MODEL,
    langsmith_tracing_enabled,
)
from fish_fello.guardrails import redact_personal_data


def build_chat_models() -> tuple[ChatGoogleGenerativeAI, ChatGoogleGenerativeAI]:
    """Build the configured Gemini models through LangChain.

    Returns primary first and fallback second. The fallback is used only when
    invoking the primary fails; it is not a second provider.
    """
    if not MODEL_API_KEY.strip():
        raise RuntimeError("MODEL_API_KEY is missing; add it to the project .env file.")

    primary = ChatGoogleGenerativeAI(
        model=PRIMARY_MODEL,
        google_api_key=MODEL_API_KEY,
        temperature=0.3,
    )
    fallback = ChatGoogleGenerativeAI(
        model=FALLBACK_MODEL,
        google_api_key=MODEL_API_KEY,
        temperature=0.3,
    )
    return primary, fallback


def invoke_with_fallback(
    messages: list[BaseMessage],
    *,
    primary: BaseChatModel,
    fallback: BaseChatModel,
) -> BaseMessage:
    """Invoke the primary model, trying the configured fallback on failure."""
    # LangSmith records inputs and outputs. Apply basic redaction before the
    # model call when tracing is enabled; this is only a backup to using demo data.
    safe_messages = messages
    if langsmith_tracing_enabled():
        safe_messages = [
            HumanMessage(content=redact_personal_data(message.content))
            if isinstance(message.content, str) and message.type == "human"
            else message
            for message in messages
        ]
    try:
        return primary.invoke(safe_messages)
    except Exception:
        try:
            return fallback.invoke(safe_messages)
        except Exception as fallback_error:
            raise RuntimeError(
                "Both the primary and fallback model calls failed. Check the "
                "model names, network connection, and API key."
            ) from fallback_error


