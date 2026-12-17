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
    greeting_only: bool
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
    if re.search(r"\bff-(?:demo-)?\d+\b", text):
        return "order_status"
    if any(word in text for word in ("order", "অর্ডার", "ordar")) and any(
        word in text for word in ("status", "track", "where", "অবস্থা", "কোথায়", "kothay", "accept", "reject")
    ):
        return "order_status"
    if any(word in text for word in (
        "delivery", "fresh", "freshness", "loyalty", "policy", "ডেলিভারি", "সতেজ", "সতেজতা",
        "লয়্যালটি", "চার্জ", "charge", "fee", "cost", "khoroch", "mirsarai", "baraiyarhat",
        "barayiarhat", "feni", "chittagong", "chattogram", "মিরসরাই", "বারইয়ারহাট", "ফেনী",
        "চট্টগ্রাম", "koy dine", "koydin", "kobe pabo", "porer din", "jelly", "জেলি", "চিংড়ি",
        "elish er dim", "ilish er dim", "ইলিশের ডিম", "টাটকা", "তাজা", "taja", "taza",
        "formalin", "ফরমালিন", "borof", "বরফ", "minimum", "ন্যূনতম",
    )):
        return "policy"
    has_order_intent = any(word in text for word in (
        "order", "অর্ডার", "ordar", "nibo", "niben", "pathan", "kinbo", "kinte chai",
        "নিতে চাই", "কিনতে চাই", "buy",
    ))
    has_price_query = any(word in text for word in ("dam", "daam", "price", "দাম", "koto", "কত"))
    if has_order_intent and not has_price_query:
        return "prepare_order"
    if any(word in text for word in (
        "stock", "available", "availability", "price", "fish", "মাছ", "দাম", "আছে",
        "ilish", "elish", "mach", "machh", "maach", "ase", "ache", "achhe", "ki mach",
        "ki ki mach", "dam", "daam", "bazarer rate", "price ta", "pic", "photo", "image",
        "chobi", "ছবি",
    )):
        return "inventory"
    if has_order_intent:
        return "prepare_order"
    return "chitchat"


def _is_greeting_only(question: str) -> bool:
    """Match a short greeting in Bangla, English, or Banglish."""
    normalized = re.sub(r"[^\w\u0980-\u09FF]+", " ", question.casefold()).strip()
    words = normalized.split()
    if not words or len(words) > 5:
        return False
    greeting_words = {
        "hi", "hello", "hey", "helo", "hii", "hlw", "good", "morning", "afternoon", "evening",
        "হাই", "হ্যালো", "আসসালামু", "আসসালামুয়ালাইকুম", "আলাইকুম", "সালাম", "নমস্কার",
        "কেমন", "আছেন", "salam", "assalamu", "alaikum", "assalamualaikum", "kemon", "achen",
        "kmn", "ji", "জি",
    }
    address_words = {"vai", "bhai", "ভাই", "apu", "আপু", "bro", "dost", "bai", "there", "sir", "madam"}
    has_greeting = any(word in greeting_words for word in words)
    all_recognized = all(word in greeting_words | address_words for word in words)
    return has_greeting and all_recognized


def _is_salam_greeting(question: str) -> bool:
    text = question.casefold()
    return any(word in text for word in ("salam", "assalamu", "alaikum", "সালাম", "আসসালামু"))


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
            match = re.search(r"FF-(?:DEMO-)?\d+", clean_text, re.I)
            if match:
                requests = [ToolRequest(name="lookup_order_status", arguments={"order_id": match.group(0)}).model_dump()]
        if not requests and intent == "inventory":
            requests = [ToolRequest(name="check_inventory", arguments={"query_text": clean_text}).model_dump()]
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
            greeting_answer = (
                "ওয়ালাইকুম আসসালাম! কীভাবে সাহায্য করতে পারি? মাছ, দাম বা অর্ডার সম্পর্কে জিজ্ঞাসা করুন।"
                if _is_salam_greeting(state["user_text"])
                else "হ্যালো! কীভাবে সাহায্য করতে পারি? মাছ, দাম বা অর্ডার সম্পর্কে জিজ্ঞাসা করুন।"
            )
            response = {
                "answer": greeting_answer,
                "citations": [],
                "abstained": False,
            }
        elif state.get("retrieval"):
            retrieval = state["retrieval"]
            if (
                not retrieval.get("abstained")
                and retrieval.get("citations")
                and primary_model is not None
            ):
                context = "\n\n".join(
                    c.get("quote", "") for c in retrieval["citations"] if c.get("quote")
                )
                try:
                    llm_res = invoke_with_fallback(
                        [
                            SystemMessage(
                                content=(
                                    "You are Fish Fello's friendly customer assistant. Answer the customer's question "
                                    "naturally and concisely using ONLY the approved context provided below. "
                                    "Do NOT copy-paste the context verbatim; adapt your tone and wording to match "
                                    "the customer's question and vibe (reply in warm, natural Bangla by default, or "
                                    "Banglish/English if they clearly wrote in English). "
                                    "Never invent prices, delivery areas, or guarantees not present in the context."
                                )
                            ),
                            HumanMessage(
                                content=f"Approved context:\n{context}\n\nCustomer question:\n{state['user_text']}"
                            ),
                        ],
                        primary=primary_model,
                        fallback=fallback_model,
                    )
                    generated = llm_res.content.strip() if isinstance(llm_res.content, str) else ""
                    if generated:
                        response = {**retrieval, "answer": generated}
                    else:
                        response = retrieval
                except Exception:
                    response = retrieval
            else:
                response = retrieval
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
                images: list[dict[str, str]] = []
                if items:
                    item_lines = [
                        f"**{item.get('name_bn') or item.get('id', 'মাছ')}: "
                        f"প্রতি কেজি ৳{item.get('price_per_kg')}**"
                        for item in items
                    ]
                    images = [
                        {
                            "fish_id": str(item.get("id", "")),
                            "name_bn": str(item.get("name_bn") or item.get("id", "মাছ")),
                            "url": str(url),
                        }
                        for item in items
                        for url in (item.get("image_urls") or [])
                    ]
                    answer = (
                        "\n".join(item_lines)
                        + "\nঅর্ডার করতে নিচের 'স্টাফের কাছে অর্ডার অনুরোধ পাঠান' বাটনে চাপুন।"
                    )
                else:
                    answer = "দুঃখিত, এই মাছটি বর্তমানে স্টকে নেই বা পাওয়া যাচ্ছে না। অন্য কোনো মাছের দাম জানতে চাইলে নাম বলুন।"
            elif status_tool:
                status_result = status_tool["result"]
                if not status_result.get("found", True):
                    answer = (
                        f"দুঃখিত, {status_result.get('order_id', '')} নম্বরের কোনো অর্ডার পাওয়া যায়নি। "
                        "সঠিক অর্ডার নম্বর দিন (যেমন: FF-12)।"
                    )
                else:
                    order = status_result.get("order", {})
                    order_ref = order.get("order_id") or f"FF-{order.get('id', '')}"
                    status_labels = {
                        "pending_review": "স্টাফের পর্যালোচনার অপেক্ষায় আছে (এখনো নিশ্চিত নয়)",
                        "approved": "গৃহীত হয়েছে — স্টাফ আপনার অর্ডারটি অনুমোদন করেছেন",
                        "rejected": "বাতিল/অগ্রহণ করা হয়েছে",
                    }
                    raw_status = str(order.get("status", "অজানা"))
                    status_text = status_labels.get(raw_status, raw_status)
                    answer = f"অর্ডার {order_ref}-এর অবস্থা: {status_text}।"
                    if order.get("staff_note"):
                        answer += f"\nস্টাফ নোট: {order['staff_note']}"
            else:
                answer = "তথ্য পাওয়া গেছে।"
            response = {
                "answer": answer,
                "citations": [],
                "abstained": False,
                "tool_results": state["tool_results"],
                "images": images if inventory_tool else [],
            }
        else:
            if state["intent"] == "prepare_order":
                answer = "অর্ডার দিতে চ্যাটের নিচে 'স্টাফের কাছে অর্ডার অনুরোধ পাঠান' বাটনে চাপুন। সেখানে মাছ, পরিমাণ ও এলাকা দিয়ে অনুরোধ পাঠাতে পারবেন।"
            elif state["intent"] == "order_status":
                answer = "আপনার অর্ডার নম্বর (যেমন FF-12) জানালে আমি অবস্থা জানাতে পারব।"
            elif state["intent"] == "policy":
                answer = "অর্ডার আগের দিন করলে সাধারণত পরের দিন পাঠানো হয়। নির্দিষ্ট তথ্যের জন্য স্টাফের সঙ্গে যোগাযোগ করুন।"
            else:
                answer = "আমি মাছের তালিকা, দাম ও অর্ডার সম্পর্কে সাহায্য করতে পারি। মাছের নাম বলুন অথবা অর্ডার করতে বাটনে চাপুন।"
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