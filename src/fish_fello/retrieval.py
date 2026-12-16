"""Simple local keyword retrieval over the project's demo knowledge files.

This is an introductory retrieval example, not a production search engine.
Every source is returned as demo/unapproved content unless staff approves it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from fish_fello.config import KNOWLEDGE_DIR

_WORD = re.compile(r"[a-zA-Z0-9]+|[\u0980-\u09FF]+")
_STOP_WORDS = {
    "the", "a", "an", "is", "are", "do", "does", "can", "could", "what",
    "how", "when", "where", "you", "your", "for", "to", "of", "in", "on",
    "and", "or", "i", "we", "it", "this", "that", "please", "tell", "me",
}


@dataclass(frozen=True)
class RetrievedPassage:
    source_name: str
    text: str
    score: int
    approved: bool


_QUERY_SYNONYMS: dict[str, set[str]] = {
    "fresh": {"তাজা", "সতেজ", "সতেজতা", "সাগর", "বোট"},
    "freshness": {"তাজা", "সতেজ", "সতেজতা", "সাগর", "বোট"},
    "taja": {"তাজা", "সতেজ", "সতেজতা"},
    "taza": {"তাজা", "সতেজ", "সতেজতা"},
    "sotej": {"সতেজ", "সতেজতা", "তাজা"},
    "ice": {"বরফ"},
    "borof": {"বরফ"},
    "formalin": {"ফরমালিন"},
    "delivery": {"ডেলিভারি", "পাঠানো"},
    "deliver": {"ডেলিভারি"},
    "charge": {"চার্জ", "ডেলিভারি", "টাকা"},
    "fee": {"চার্জ", "ডেলিভারি", "টাকা"},
    "cost": {"চার্জ", "ডেলিভারি", "টাকা"},
    "khoroch": {"চার্জ", "ডেলিভারি", "টাকা"},
    "tk": {"টাকা"},
    "taka": {"টাকা"},
    "chittagong": {"চট্টগ্রাম"},
    "chattogram": {"চট্টগ্রাম"},
    "ctg": {"চট্টগ্রাম"},
    "mirsarai": {"মিরসরাই"},
    "baraiyarhat": {"বারইয়ারহাট"},
    "barayiarhat": {"বারইয়ারহাট"},
    "feni": {"ফেনী"},
    "bkash": {"বিকাশ", "বিকাশের"},
    "cod": {"ক্যাশ", "ডেলিভারি"},
    "cash": {"ক্যাশ"},
    "order": {"অর্ডার", "অর্ডারের"},
    "minimum": {"ন্যূনতম"},
    "min": {"ন্যূনতম"},
}


def _tokens(text: str, *, expand: bool = False) -> set[str]:
    base = {
        match.group(0).casefold()
        for match in _WORD.finditer(text)
        if match.group(0).casefold() not in _STOP_WORDS
    }
    if not expand:
        return base
    expanded = set(base)
    for token in base:
        expanded.update(_QUERY_SYNONYMS.get(token, ()))
    return expanded


def _passages_from_file(path: Path) -> tuple[list[str], bool]:
    text = path.read_text(encoding="utf-8")
    is_approved = bool(re.search(r"(?im)^\s*Status:\s*approved\s*$", text))
    passages = []
    for part in re.split(r"\n\s*\n", text):
        # Titles and status labels describe a file but do not answer a question.
        lines = [
            line.strip()
            for line in part.splitlines()
            if line.strip()
            and not line.lstrip("\ufeff").startswith("#")
            and not re.match(r"(?i)^\s*Status:", line)
        ]
        cleaned = "\n".join(lines).strip()
        if cleaned:
            passages.append(cleaned)
    return passages, is_approved


def retrieve_passages(
    question: str,
    *,
    limit: int = 3,
    knowledge_dir: Path = KNOWLEDGE_DIR,
) -> list[RetrievedPassage]:
    """Return passages with at least one shared keyword, ranked by overlap."""
    if not isinstance(question, str) or not question.strip():
        raise ValueError("Question cannot be empty.")
    if limit < 1:
        raise ValueError("limit must be at least 1.")

    question_terms = _tokens(question, expand=True)
    if not question_terms:
        return []

    candidates: list[RetrievedPassage] = []
    for path in sorted(knowledge_dir.glob("*.md")):
        paragraphs, is_approved = _passages_from_file(path)
        for paragraph in paragraphs:
            terms = _tokens(paragraph)
            overlap = question_terms & terms
            if overlap:
                candidates.append(
                    RetrievedPassage(
                        source_name=path.name,
                        text=paragraph,
                        score=len(overlap),
                        approved=is_approved,
                    )
                )
    candidates.sort(key=lambda item: (not item.approved, -item.score, item.source_name))
    return candidates[:limit]


def answer_from_retrieval(question: str, *, limit: int = 3) -> dict[str, object]:
    """Build a grounded response and exact source excerpts, or abstain."""
    passages = retrieve_passages(question, limit=limit)
    if not passages:
        return {
            "answer": "এই বিষয়ে অনুমোদিত তথ্য পাওয়া যায়নি। অনুগ্রহ করে Fish Fello স্টাফের সঙ্গে যোগাযোগ করুন।",
            "citations": [],
            "abstained": True,
        }

    approved = [passage for passage in passages if passage.approved]
    if not approved:
        sample_text = "\n\n".join(f"- {passage.text}" for passage in passages)
        return {
            "answer": (
                "Fictional demo draft only — this is not verified Fish Fello policy:\n"
                f"{sample_text}\n\n"
                "Please ask Fish Fello staff to confirm the real policy."
            ),
            "citations": [
                {"source_name": passage.source_name, "quote": passage.text}
                for passage in passages
            ],
            "abstained": True,
        }

    return {
        "answer": "\n\n".join(passage.text for passage in approved),
        "citations": [
            {"source_name": passage.source_name, "quote": passage.text}
            for passage in approved
        ],
        "abstained": False,
    }

