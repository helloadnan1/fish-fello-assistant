"""Simple in-process short-term conversation memory for fish fello assistant."""

from __future__ import annotations

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage


class ConversationMemory:
    """Keep a small message history per conversation ID in this Python process.

    This is temporary memory: it is cleared when Python restarts and is not
    suitable for multiple server workers. Later milestones can add persistence.
    """

    def __init__(self, max_messages: int = 12) -> None:
        if max_messages < 2:
            raise ValueError("max_messages must be at least 2")
        self.max_messages = max_messages
        self._histories: dict[str, list[BaseMessage]] = {}

    def add_turn(self, conversation_id: str, user_text: str, assistant_text: str) -> None:
        if not conversation_id.strip():
            raise ValueError("conversation_id cannot be empty")
        if not user_text.strip() or not assistant_text.strip():
            raise ValueError("user_text and assistant_text cannot be empty")
        history = self._histories.setdefault(conversation_id, [])
        history.extend([HumanMessage(content=user_text), AIMessage(content=assistant_text)])
        self._histories[conversation_id] = history[-self.max_messages :]

    def get_messages(self, conversation_id: str, system_prompt: str) -> list[BaseMessage]:
        if not conversation_id.strip():
            raise ValueError("conversation_id cannot be empty")
        history = self._histories.get(conversation_id, [])
        return [SystemMessage(content=system_prompt), *history]

    def clear(self, conversation_id: str) -> None:
        self._histories.pop(conversation_id, None)

