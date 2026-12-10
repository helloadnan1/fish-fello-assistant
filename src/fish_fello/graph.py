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
    if any(word in text for word in ("order", "অর্ডার", " অর্ডার", "ordar")) and any(
        word in text for word in ("status", "track", "where", "অবস্থা", "কোথায়", "kothay")
    ):
        return "order_status"
    if any(word in text for word in (
        "delivery", "fresh", "freshness", "loyalty", "policy", "ডেলিভারি", "সতেজ", "লয়্যালটি",
        "koy dine", "koydin", "kobe pabo", "porer din", "jelly", "জেলি", "চিংড়ি", "চিংড়ি",
        "elish er dim", "ilish er dim", "ইলিশের ডিম", "টাটকা", "taja", "taza",
    )):
        return "policy"
    if any(word in text for word in (
        "stock", "available", "availability", "price", "fish", "মাছ", "দাম", "আছে",
        "ilish", "elish", "mach", "machh", "ase", "ache", "ki mach", "ki ki mach",
        "dam", "daam", "bazarer rate", "price ta",
    )):
        return "inventory"
    if any(word in text for word in ("order", "অর্ডার", "ordar", "nibo", "niben", "pathan")):
        return "prepare_order"
    return "chitchat"


def _is_greeting_only(question: str) -> bool:
    """Match a short greeting without swallowing a greeting plus a question."""
    normalized = re.sub(r"[^\w\u0980-\u09FF]+", " ", question.casefold()).strip()
    words = normalized.split()
    greeting_words = {"hi", "hello", "hey", "হাই", "হ্যালো", "আসসালামু", "সালাম", "salam", "assalamu", "ji"}
    return bool(words) and len(words) <= 3 and all(word in greeting_words for word in words)


def build_fish_fello_graph(*, checkpointer: Any, primary_model: Any, fallback_model: Any):
    """Build the workflow with a caller-supplied persistent checkpointer.

    The checkpointer is deliberately passed in so its SQLite connection can
    stay open for the lifetime of the compiled graph.
    """

    def classify(state: FishFelloState) -> dict[str, Any]:
        clean_text = validate_customer_input(state["user_text"])
        greeting_only = _is_greeting_only(clean_text)
        intent = "greeting" if greeting_only else _classify(clean_text)
        if greeting_only and state.get("last_intent"):
            intent = state["last_intent"]
        if state.get("last_intent") == "policy" and _follow_up(clean_text):
            intent = "policy" if not greeting_only else state["last_intent"]
        history = state.get("conversation_history", "")
        if not history and state.get("last_user_text"):
            history = (
                f"Customer: {state['last_user_text']}\n"
                f"Assistant: {state.get('last_answer', '')}"
            )
        requests = list(state.get("requested_tool_calls", []))
        if not requests and intent == "order_status":
            match = re.search(r"FF-DEMO-\d+", clean_text, re.I)
            if match:
                requests = [ToolRequest(name="lookup_order_status", arguments={"order_id": match.group(0)}).model_dump()]
        return {
            "user_text": clean_text,
            "intent": intent,
            "greeting_only": greeting_only,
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
        if state.get("greeting_only"):
            return "draft_response"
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
        if state.get("greeting_only"):
            response = {
                "answer": "হ্যালো! কীভাবে সাহায্য করতে পারি? মাছ, দাম বা অর্ডার সম্পর্কে জিজ্ঞাসা করুন।",
                "citations": [],
                "abstained": False,
            }
        elif state.get("retrieval"):
            response = state["retrieval"]
        elif state.get("approval"):
            approved = state["approval"]["decision"] == "approve"
            response = {
                "answer": (
                    "আপনার অনুরোধটি স্টাফ পর্যালোচনা করেছেন। এটি এখনো নিশ্চিত অর্ডার নয়; "
                    "স্টাফকে মাছের মজুত ও ডেলিভারি আলাদাভাবে নিশ্চিত করতে হবে।"
                    if approved
                    else "স্টাফ আপনার অনুরোধটি গ্রহণ করেননি। এটি কোনো অর্ডার নয়।"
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
                        f"- {item.get('name_bn') or item.get('name_en', item.get('id', 'মাছ'))}: "
                        f"প্রতি কেজি ৳{item.get('price_per_kg')}; ডেমো তালিকায় মজুত {item.get('stock_kg')} কেজি"
                        for item in items
                    ]
                    answer = (
                        "ডেমো তালিকার তথ্য (বর্তমান মজুত নয়):\n"
                        + "\n".join(item_lines)
                        + "\nঅর্ডারের আগে স্টাফের কাছ থেকে বর্তমান মজুত নিশ্চিত করে নিন।"
                    )
                else:
                    answer = "ডেমো তালিকায় কোনো মাছ পাওয়া যায়নি। বর্তমান মজুত জানতে স্টাফের সঙ্গে যোগাযোগ করুন।"
            elif status_tool:
                order = status_tool["result"].get("order", {})
                answer = (
                    f"ডেমো অর্ডার {order.get('order_id', '')}-এর অবস্থা: "
                    f"{order.get('status', 'অজানা')}। এটি Fish Fello-র প্রকৃত অর্ডার রেকর্ড নয়।"
                )
            else:
                answer = "ডেমো তথ্য পাওয়া গেছে। এটি বর্তমান মজুত নিশ্চিত করে না।"
            response = {
                "answer": answer,
                "citations": [],
                "abstained": False,
                "tool_results": state["tool_results"],
            }
        else:
            if state["intent"] == "prepare_order":
                answer = "অর্ডার এখন Messenger বা WhatsApp-এ নেওয়া হচ্ছে। এই অ্যাপে অর্ডার গ্রহণ এখনো চালু হয়নি। মাছ, পরিমাণ ও ডেলিভারি এলাকা জানিয়ে সেখানে অর্ডার করুন।"
            elif state["intent"] == "order_status":
                answer = "অর্ডার Messenger বা WhatsApp-এ ম্যানুয়ালি পরিচালিত হচ্ছে। আপনার অর্ডারের বর্তমান অবস্থা জানতে যে মাধ্যমে অর্ডার করেছিলেন সেখানে যোগাযোগ করুন।"
            elif state["intent"] == "inventory":
                answer = "মাছের তালিকা, দাম ও মজুত প্রতিদিন বদলায়। এই অ্যাপে দোকানের বর্তমান তালিকা যুক্ত করা হয়নি, তাই আজকের তথ্য নিশ্চিত করতে Messenger বা WhatsApp-এ যোগাযোগ করুন।"
            elif state["intent"] == "policy":
                answer = "অর্ডার আগের দিন করলে সাধারণত পরের দিন পাঠানো হয়। আপনার এলাকার ডেলিভারি, মাছের সতেজতা ও নির্দিষ্ট পণ্যের তথ্য Messenger বা WhatsApp-এ নিশ্চিত করে নিন।"
            else:
                answer = "আমি মাছের তালিকা, প্রতিদিনের দাম, ডেলিভারি ও অর্ডার সম্পর্কে সাহায্য করতে পারি। বর্তমান দাম বা মজুত জানতে Messenger বা WhatsApp-এ যোগাযোগ করুন।"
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
        checked = validate_customer_reply(
            AssistantReply(
                intent=state["intent"],
                language="bn",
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

