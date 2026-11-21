"""A small LangGraph workflow for the Fish Fello student demo."""

from __future__ import annotations

import re
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal, TypedDict

# Checkpoint state only contains demo-safe values. Restrict msgpack decoding
# as an additional safeguard if the local SQLite file is ever untrusted.
os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import interrupt

from fish_fello.guardrails import (
    run_allowed_tools,
    validate_customer_input,
    validate_customer_reply,
)
from fish_fello.models import invoke_with_fallback
from fish_fello.retrieval import answer_from_retrieval
from fish_fello.schemas import AssistantReply, ToolRequest
from fish_fello.config import PROJECT_ROOT


class FishFelloState(TypedDict, total=False):
    user_text: str
    conversation_history: str
    intent: str
    standalone_question: str
    tool_requests: list[dict[str, Any]]
    requested_tool_calls: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]
    retrieval: dict[str, Any]
    pending_request: dict[str, Any]
    approval: dict[str, Any]
    response: dict[str, Any]
    last_user_text: str
    last_answer: str
    last_intent: str


def _follow_up(question: str) -> bool:
    words = question.casefold().split()
    cues = {"it", "that", "those", "they", "them", "what", "about", "also", "there", "and"}
    return len(words) <= 7 and bool(set(words) & cues)


def _classify(question: str) -> str:
    text = question.casefold()
    if any(word in text for word in ("order", "অর্ডার")) and any(
        word in text for word in ("status", "track", "where", "অবস্থা", "কোথায়")
    ):
        return "order_status"
    if any(word in text for word in ("delivery", "fresh", "freshness", "loyalty", "policy", "ডেলিভারি", "সতেজ", "লয়্যালটি")):
        return "policy"
    if any(word in text for word in ("stock", "available", "availability", "price", "fish", "মাছ", "দাম", "আছে")):
        return "inventory"
    if any(word in text for word in ("order", "অর্ডার")):
        return "prepare_order"
    return "chitchat"


def build_fish_fello_graph(*, checkpointer: Any, primary_model: Any, fallback_model: Any):
    """Build the workflow with a caller-supplied persistent checkpointer.

    The checkpointer is deliberately passed in so its SQLite connection can
    stay open for the lifetime of the compiled graph.
    """

    def classify(state: FishFelloState) -> dict[str, Any]:
        clean_text = validate_customer_input(state["user_text"])
        intent = _classify(clean_text)
        if state.get("last_intent") == "policy" and _follow_up(clean_text):
            intent = "policy"
        history = state.get("conversation_history", "")
        if not history and state.get("last_user_text"):
            history = (
                f"Customer: {state['last_user_text']}\n"
                f"Assistant: {state.get('last_answer', '')}"
            )
        requests = list(state.get("requested_tool_calls", []))
        if not requests and intent == "inventory":
            requests = [ToolRequest(name="check_inventory", arguments={}).model_dump()]
        elif not requests and intent == "order_status":
            match = re.search(r"FF-DEMO-\d+", clean_text, re.I)
            if match:
                requests = [ToolRequest(name="lookup_order_status", arguments={"order_id": match.group(0)}).model_dump()]
        return {
            "user_text": clean_text,
            "intent": intent,
            "conversation_history": history,
            "tool_requests": requests,
            "requested_tool_calls": [],
            "standalone_question": "",
            "tool_results": [],
            "pending_request": {},
            "approval": {},
            "retrieval": {},
            "response": {},
        }

    def route_after_classify(
        state: FishFelloState,
    ) -> Literal["rewrite_follow_up", "run_tools", "retrieve", "draft_response"]:
        if state["intent"] == "policy":
            return (
                "rewrite_follow_up"
                if _follow_up(state["user_text"]) and state.get("conversation_history")
                else "retrieve"
            )
        if state.get("tool_requests"):
            return "run_tools"
        return "draft_response"

    def rewrite_follow_up(state: FishFelloState) -> dict[str, str]:
        prompt = (
            "Rewrite the latest customer question as a standalone search question. "
            "Use only the conversation history for context. Keep the same language. "
            "Return only the rewritten question; do not answer it.\n\n"
            f"Conversation history:\n{state.get('conversation_history', '')}\n\n"
            f"Latest question:\n{state['user_text']}"
        )
        result = invoke_with_fallback(
            [SystemMessage(content="You rewrite follow-up questions for document search."), HumanMessage(content=prompt)],
            primary=primary_model,
            fallback=fallback_model,
        )
        rewritten = result.content if isinstance(result.content, str) else ""
        return {"standalone_question": rewritten.strip() or state["user_text"]}

    def retrieve(state: FishFelloState) -> dict[str, Any]:
        # An empty string is used to clear an earlier rewritten question at
        # the start of each turn; in that case retrieve the current user text.
        question = state.get("standalone_question") or state["user_text"]
        return {"standalone_question": question, "retrieval": answer_from_retrieval(question)}

    def run_tools(state: FishFelloState) -> dict[str, Any]:
        parsed = [ToolRequest.model_validate(item) for item in state.get("tool_requests", [])]
        results = run_allowed_tools(parsed)
        pending = next(
            (item["result"] for item in results if item["name"] == "prepare_order_request"),
            None,
        )
        return {"tool_results": results, "pending_request": pending or {}}

    def needs_review(state: FishFelloState) -> Literal["staff_approval", "draft_response"]:
        return "staff_approval" if state.get("pending_request") else "draft_response"

    def staff_approval(state: FishFelloState) -> dict[str, Any]:
        # interrupt() checkpoints the graph and returns this staff decision on resume.
        decision = interrupt(
            {
                "kind": "staff_order_review",
                "request": state["pending_request"],
                "allowed_decisions": ["approve", "reject"],
            }
        )
        if not isinstance(decision, dict) or decision.get("decision") not in {"approve", "reject"}:
            raise ValueError("Staff must resume with decision='approve' or decision='reject'.")
        return {"approval": decision}

    def draft(state: FishFelloState) -> dict[str, Any]:
        if state.get("retrieval"):
            response = state["retrieval"]
        elif state.get("approval"):
            approved = state["approval"]["decision"] == "approve"
            response = {
                "answer": (
                    "Staff approved this demo request. The assistant has not confirmed an order; "
                    "staff must separately confirm actual stock and delivery."
                    if approved
                    else "Staff rejected this demo request. It is not an order."
                ),
                "citations": [],
                "abstained": False,
                "status": "approved" if approved else "rejected",
            }
        elif state.get("tool_results"):
            inventory_tool = next(
                (item for item in state["tool_results"] if item["name"] == "check_inventory"),
                None,
            )
            status_tool = next(
                (item for item in state["tool_results"] if item["name"] == "lookup_order_status"),
                None,
            )
            if inventory_tool:
                items = inventory_tool["result"].get("items", [])
                if items:
                    item_lines = [
                        f"- {item.get('name_en', item.get('id', 'Fish'))} ({item.get('name_bn', '')}): "
                        f"৳{item.get('price_per_kg')} per kg; demo-listed stock {item.get('stock_kg')} kg"
                        for item in items
                    ]
                    answer = (
                        "Fictional demo inventory (not live availability):\n"
                        + "\n".join(item_lines)
                        + "\nPlease ask staff to check current stock before ordering."
                    )
                else:
                    answer = "No fish are listed in the fictional demo inventory. Please ask staff to confirm current stock."
            elif status_tool:
                order = status_tool["result"].get("order", {})
                answer = (
                    f"Synthetic demo order {order.get('order_id', '')} has status "
                    f"'{order.get('status', 'unknown')}'. This is not a live Fish Fello order record."
                )
            else:
                answer = "A fictional demo tool result is available. It does not guarantee live availability."
            response = {
                "answer": answer,
                "citations": [],
                "abstained": False,
                "tool_results": state["tool_results"],
            }
        else:
            if state["intent"] == "prepare_order":
                answer = "Please provide the fish, quantity in kg, and delivery area. I can prepare a request for staff review, but cannot confirm an order."
            elif state["intent"] == "order_status":
                answer = "Please provide a synthetic demo order ID such as FF-DEMO-1001 so I can look it up."
            else:
                answer = "I can help check fictional demo stock, look up a demo order ID, or find information in the demo documents."
            response = {"answer": answer, "citations": [], "abstained": False}
        return {
            "response": response,
            "last_user_text": state["user_text"],
            "last_answer": str(response.get("answer", "")),
            "last_intent": state["intent"],
        }

    def validate_response(state: FishFelloState) -> dict[str, Any]:
        response = state["response"]
        text = str(response.get("answer", ""))
        language = "bn" if re.search(r"[\u0980-\u09FF]", state["user_text"]) else "en"
        checked = validate_customer_reply(
            AssistantReply(
                intent=state["intent"],
                language=language,
                customer_facing_text=text or "A staff member needs to help with this request.",
                citations=response.get("citations", []),
                confidence=1.0,
            )
        )
        validated = {
            **response,
            "answer": checked.customer_facing_text,
            "escalation": checked.escalation.model_dump(),
        }
        return {"response": validated, "last_answer": checked.customer_facing_text}

    workflow = StateGraph(FishFelloState)
    workflow.add_node("classify", classify)
    workflow.add_node("rewrite_follow_up", rewrite_follow_up)
    workflow.add_node("retrieve", retrieve)
    workflow.add_node("run_tools", run_tools)
    workflow.add_node("staff_approval", staff_approval)
    workflow.add_node("draft_response", draft)
    workflow.add_node("validate_response", validate_response)
    workflow.add_edge(START, "classify")
    workflow.add_conditional_edges("classify", route_after_classify)
    workflow.add_edge("rewrite_follow_up", "retrieve")
    workflow.add_edge("retrieve", "draft_response")
    workflow.add_conditional_edges("run_tools", needs_review)
    workflow.add_edge("staff_approval", "draft_response")
    workflow.add_edge("draft_response", "validate_response")
    workflow.add_edge("validate_response", END)
    return workflow.compile(checkpointer=checkpointer)


@contextmanager
def open_persistent_fish_fello_graph(
    database_path: Path | str | None = None,
    *,
    primary_model: Any,
    fallback_model: Any,
):
    """Open a local SQLite-backed graph that can resume after a restart.

    Keep the `with` block open while using the graph. The database contains
    checkpointed conversation state, so this project must use fictional data.
    """
    path = Path(database_path) if database_path else PROJECT_ROOT / ".checkpoints" / "fish_fello.sqlite"
    path.parent.mkdir(parents=True, exist_ok=True)
    with SqliteSaver.from_conn_string(str(path)) as checkpointer:
        yield build_fish_fello_graph(
            checkpointer=checkpointer,
            primary_model=primary_model,
            fallback_model=fallback_model,
        )

