"""A small LangGraph workflow for Fish Fello Assistant"""

from __future__ import annotations

import re
import psycopg
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import interrupt
from psycopg.rows import dict_row

from fish_fello.guardrails import (
    run_allowed_tools,
    validate_customer_input,
    validate_customer_reply,
)
from fish_fello.models import invoke_with_fallback
from fish_fello.retrieval import answer_from_retrieval
from fish_fello.schemas import AssistantReply, ToolRequest
from fish_fello.config import DATABASE_URL


class FishFelloState(TypedDict, total=False):
    user_text: str
    conversation_history: str
    conversation_context: list[dict[str, Any]]
    intent: str
    greeting_only: bool
    needs_context_clarification: bool
    turn_language: str
    standalone_question: str
    tool_requests: list[dict[str, Any]]
    requested_tool_calls: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]
    retrieval: dict[str, Any]
    pending_request: dict[str, Any]
    approval: dict[str, Any]
    response: dict[str, Any]


def _follow_up(question: str) -> bool:
    words = re.sub(r"[^\w\u0980-\u09FF]+", " ", question.casefold()).split()
    cues = {
        "it", "that", "those", "they", "them", "what", "about", "also", "there", "and",
        "eta", "etar", "oita", "oitar", "egula", "ar", "tahole", "এটা", "এটার", "ওটা",
        "ওটার", "সেটা", "সেটার", "আর", "তাহলে", "ওগুলো",
    }
    return len(words) <= 7 and bool(set(words) & cues)


def _policy_topic(question: str) -> str:
    text = question.casefold()
    topics = (
        ("delivery", ("delivery", "ডেলিভারি", "charge", "চার্জ", "ফেনী", "মিরসরাই")),
        ("freshness", ("fresh", "তাজা", "সতেজ", "taja", "taza")),
        ("ordering", ("order", "অর্ডার", "কিনতে", "পাঠান")),
    )
    for topic, cues in topics:
        if any(cue in text for cue in cues):
            return topic
    return "general_policy"


def _language_preference(question: str) -> str:
    if re.search(r"[\u0980-\u09FF]", question):
        return "Bangla"
    banglish_cues = {
        "ache", "ase", "koto", "dam", "daam", "mach", "machh", "taja", "taza", "bhai", "apu",
        "kemon", "nibo", "lagbe",
    }
    if set(re.findall(r"[a-z]+", question.casefold())) & banglish_cues:
        return "Banglish"
    return "English"


def _format_conversation_context(context: list[dict[str, Any]]) -> str:
    lines = []
    language = _preferred_language(context)
    if language != "not set":
        lines.append(f"Customer's usual language: {language}")
    for turn in context[-4:]:
        intent = turn.get("intent", "")
        if intent == "policy":
            lines.append(f"Previous topic: {turn.get('topic', 'general_policy')}")
        elif intent == "inventory":
            fish_ids = turn.get("fish_ids", [])
            if fish_ids:
                lines.append(f"Previously discussed fish IDs: {', '.join(fish_ids)}")
    return "\n".join(lines)


def _preferred_language(context: list[dict[str, Any]]) -> str:
    for turn in reversed(context):
        language = turn.get("language")
        if language:
            return str(language)
    return "not set"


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
    """Match a short greeting with an optional addressee, without swallowing questions."""
    normalized = re.sub(r"[^\w\u0980-\u09FF]+", " ", question.casefold()).strip()
    words = normalized.split()
    if not words or len(words) > 7:
        return False

    greeting_prefixes = (
        ("assalamu", "alaikum"),
        ("assalaamu", "alaikum"),
        ("assalamualaikum",),
        ("assalaamualaikum",),
        ("as", "salamu", "alaikum"),
        ("as", "salaamu", "alaikum"),
        ("as", "salamu", "alaykum"),
        ("as", "salaamu", "alaykum"),
        ("salam", "alaikum"),
        ("salaam", "alaikum"),
        ("সালাম", "আলাইকুম"),
        ("আসসালামু", "আলাইকুম"),
        ("আসসালামুয়ালাইকুম",),
        ("আসসালামু",),
        ("নমস্কার",),
        ("good", "morning"),
        ("good", "afternoon"),
        ("good", "evening"),
        ("hi",),
        ("hello",),
        ("hey",),
        ("helo",),
        ("hii",),
        ("hlw",),
        ("হাই",),
        ("হ্যালো",),
        ("salam",),
        ("salaam",),
        ("assalamualaikum",),
        ("assalaamualaikum",),
        ("assalamu",),
        ("assalaamu",),
        ("alaikum",),
        ("আসসালামু",),
    )
    prefix_length = next(
        (
            len(prefix)
            for prefix in sorted(greeting_prefixes, key=len, reverse=True)
            if tuple(words[: len(prefix)]) == prefix
        ),
        0,
    )
    if not prefix_length:
        return False

    greeting_words = {
        "hi", "hello", "hey", "helo", "hii", "hlw", "good", "morning", "afternoon", "evening",
        "হাই", "হ্যালো", "আসসালামু", "আসসালামুয়ালাইকুম", "আলাইকুম", "সালাম", "নমস্কার",
        "কেমন", "আছেন", "salam", "salaam", "assalamu", "assalaamu", "alaikum",
        "assalamualaikum", "assalaamualaikum", "salamu", "alaykum", "kemon", "achen",
        "kmn", "ji", "জি",
    }
    address_words = {"vai", "bhai", "ভাই", "apu", "আপু", "bro", "dost", "bai", "there", "sir", "madam"}
    suffix = words[prefix_length:]
    if all(word in greeting_words | address_words for word in suffix):
        return True

    if _classify(question) != "chitchat":
        return False

    question_words = {
        "what", "who", "where", "when", "why", "which", "how", "is", "are", "can",
        "price", "cost", "order", "fish", "stock", "দাম", "কত", "কি", "কী", "কোথায়",
        "ache", "ase", "koto", "dam", "daam",
    }
    if any(word in question_words for word in suffix):
        return False

    name_words = [word for word in suffix if word not in greeting_words | address_words]
    return len(name_words) <= 2 and all(
        re.fullmatch(r"[a-z\u0980-\u09ff]+", word) for word in name_words
    )


def _is_salam_greeting(question: str) -> bool:
    normalized = re.sub(r"[^\w\u0980-\u09FF]+", " ", question.casefold()).strip()
    words = normalized.split()
    salam_prefixes = (
        ("assalamu",),
        ("assalaamu",),
        ("assalamualaikum",),
        ("assalaamualaikum",),
        ("as", "salamu"),
        ("as", "salaamu"),
        ("salam",),
        ("salaam",),
        ("alaikum",),
        ("সালাম",),
        ("আসসালামু",),
        ("আসসালামুয়ালাইকুম",),
        ("আলাইকুম",),
    )
    return any(tuple(words[: len(prefix)]) == prefix for prefix in salam_prefixes)


def build_fish_fello_graph(*, checkpointer: Any, primary_model: Any, fallback_model: Any):
    """Build the workflow with a caller-supplied persistent checkpointer.

    The checkpointer is deliberately passed in so its Postgres connection can
    stay open for the lifetime of the compiled graph.
    """

    def classify(state: FishFelloState) -> dict[str, Any]:
        clean_text = validate_customer_input(state["user_text"])
        turn_language = _language_preference(clean_text)
        greeting_only = _is_greeting_only(clean_text)
        intent = "greeting" if greeting_only else _classify(clean_text)
        context = list(state.get("conversation_context", []))
        latest_context = context[-1] if context else {}
        follow_up = _follow_up(clean_text)
        if greeting_only and latest_context:
            intent = latest_context.get("intent", "greeting")
        if follow_up and latest_context:
            previous_intent = latest_context.get("intent")
            if intent == "chitchat" and previous_intent in {"policy", "inventory"}:
                intent = previous_intent
            elif intent == "inventory" and previous_intent == "inventory":
                mentioned_fish = any(
                    word in clean_text.casefold()
                    for word in ("ilish", "elish", "hilsa", "rui", "rohu", "katla", "পাঙ্গাস", "ইলিশ", "রুই")
                )
                fish_ids = latest_context.get("fish_ids", [])
                if not mentioned_fish and len(fish_ids) == 1:
                    clean_text = fish_ids[0]
                elif not mentioned_fish and len(fish_ids) > 1:
                    return {
                        "user_text": validate_customer_input(state["user_text"]),
                        "intent": intent,
                        "greeting_only": greeting_only,
                        "turn_language": turn_language,
                        "conversation_history": _format_conversation_context(context),
                        "conversation_context": context,
                        "needs_context_clarification": True,
                        "tool_requests": [],
                        "requested_tool_calls": [],
                        "tool_results": [],
                        "standalone_question": "",
                        "pending_request": {},
                        "approval": {},
                        "retrieval": {},
                        "response": {},
                    }
        history = _format_conversation_context(context)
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
            "needs_context_clarification": False,
            "turn_language": turn_language,
            "conversation_history": history,
            "conversation_context": context,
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
        if state.get("needs_context_clarification"):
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
                "ওয়া আলাইকুমুস সালাম! কীভাবে হেল্প করতে পারি? মাছ, মাছের ফ্রেশ ছবি, মাছের দাম, অর্ডার, ডেলিভারি - যেকোনো বিষয়ে জিজ্ঞাসা করুন।"
                if _is_salam_greeting(state["user_text"])
                else "হ্যালো! কীভাবে হেল্প করতে পারি? মাছ, মাছের ফ্রেশ ছবি, মাছের দাম, অর্ডার, ডেলিভারি - যেকোনো বিষয়ে জিজ্ঞাসা করুন।"
            )
            response = {
                "answer": greeting_answer,
                "citations": [],
                "abstained": False,
            }
        elif state.get("needs_context_clarification"):
            response = {
                "answer": "কোন মাছের কথা বলছেন? মাছের নাম বললে আমি দাম এবং স্টকে আছে কিনা জানাতে পারব।",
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
                                    "You are Fish Fello's friendly customer assistant. Sound warm, attentive, and "
                                    "natural, like a helpful local shop colleague. Answer concisely using ONLY the "
                                    "approved context below. Use recent context only to resolve a follow-up; do not "
                                    "guess what the customer means when it is ambiguous. Reply in the customer's "
                                    "current language, or use their saved language preference when the current "
                                    "message is too short to tell (Bangla by default). Never "
                                    "invent prices, delivery areas, or guarantees."
                                )
                            ),
                            HumanMessage(
                                content=(
                                    f"Recent conversation context (non-sensitive):\n"
                                    f"{_format_conversation_context(state.get('conversation_context', [])) or 'None'}\n\n"
                                    f"Approved context:\n{context}\n\n"
                                    f"Customer question:\n{state['user_text']}"
                                )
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
                    "আপনার অর্ডারটি পেয়েছি। এটি এখনো নিশ্চিত অর্ডার নয়; "
                    "মাছের মজুত ও ডেলিভারি নিশ্চয়তার ভিত্তিতে অর্ডার কনফার্ম করা হবে।"
                    if approved
                    else "আপনার অর্ডারটি গ্রহণ করা হয়নি।"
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
                    # Only show photos when exactly one specific fish was asked
                    # about — not when the whole catalogue/list comes back.
                    if len(items) == 1:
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
                        + "\nঅর্ডার করতে নিচের 'মাছ অর্ডার করুন' বাটনে চাপুন।"
                    )
                else:
                    answer = "দুঃখিত, এই মাছটি বর্তমানে স্টকে নেই। অন্য কোনো মাছের দাম জানতে চাইলে নাম বলুন।"
            elif status_tool:
                status_result = status_tool["result"]
                if not status_result.get("found", True):
                    answer = (
                        f"দুঃখিত, {status_result.get('order_id', '')} নম্বরের কোনো অর্ডার পাওয়া যায়নি। "
                        "সঠিক অর্ডার আইডি দিন (যেমন: FF-12)।"
                    )
                else:
                    order = status_result.get("order", {})
                    order_ref = order.get("order_id") or f"FF-{order.get('id', '')}"
                    status_labels = {
                        "pending_review": "আপনার অর্ডারটি পেয়েছি। এখন কনফার্ম করা হয়নি।",
                        "approved": "আপনার অর্ডারটি কনফার্ম করা হয়েছে।",
                        "rejected": "আপনার অর্ডারটি বাতিল করা হয়েছে।",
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
                answer = "অর্ডার দিতে নিচের 'মাছ অর্ডার করুন' বাটনে চাপুন। সেখানে মাছ, পরিমাণ, ডেলিভারি ঠিকানা দিয়ে অর্ডার করতে পারবেন।"
            elif state["intent"] == "order_status":
                answer = "আপনার অর্ডার নম্বর (যেমন FF-12) বললে আমি অর্ডারের অবস্থা জানাতে পারব।"
            elif state["intent"] == "policy":
                answer = "অর্ডার আগের দিন করলে সাধারণত পরের দিন পাঠানো হয়। ২৪ ঘন্টার মধ্যে ডেলিভারি সম্পন্ন করা হয়।"
            else:
                answer = "আমি মাছের লিস্ট, দাম, ছবি, অর্ডার ও ডেলিভারি সম্পর্কে হেল্প করতে পারি। মাছের নাম বলুন অথবা অর্ডার করতে 'মাছ অর্ডার করুন' বাটনে চাপুন।"
            response = {"answer": answer, "citations": [], "abstained": False}

        return {"response": response}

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
        context = list(state.get("conversation_context", []))
        if (
            not state.get("greeting_only")
            and not state.get("needs_context_clarification")
            and state["intent"] in {"policy", "inventory", "chitchat"}
        ):
            turn: dict[str, Any] = {
                "intent": state["intent"],
                "language": state.get("turn_language", "Bangla"),
            }
            if state["intent"] == "policy":
                turn["topic"] = _policy_topic(state["user_text"])
            elif state["intent"] == "inventory":
                turn["fish_ids"] = [
                    str(item.get("id"))
                    for result in state.get("tool_results", [])
                    if result.get("name") == "check_inventory"
                    for item in result.get("result", {}).get("items", [])
                    if item.get("id")
                ]
            context.append(turn)
        return {
            "response": validated,
            "conversation_context": context[-6:],
        }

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
    """Open a Postgres-backed graph so conversation state survives redeploys.

    Uses the same Supabase Postgres database as the rest of the app
    (DATABASE_URL), instead of a local SQLite file, so staff-review
    checkpoints are not lost when the backend process restarts or the
    host's filesystem resets. `database_path` is kept for backward
    compatibility with callers but is no longer used.
    """
    conn = psycopg.connect(
        DATABASE_URL,
        autocommit=True,
        prepare_threshold=None,  # required behind Supabase's transaction-mode pooler (port 6543)
        row_factory=dict_row,
    )
    try:
        checkpointer = PostgresSaver(conn)
        checkpointer.setup()  # idempotent: only creates tables if missing
        yield build_fish_fello_graph(
            checkpointer=checkpointer,
            primary_model=primary_model,
            fallback_model=fallback_model,
        )
    finally:
        conn.close()