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


def _tokens(text: str) -> set[str]:
    return {
        match.group(0).casefold()
        for match in _WORD.finditer(text)
        if match.group(0).casefold() not in _STOP_WORDS
    }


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

    question_terms = _tokens(question)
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
    candidates.sort(key=lambda item: (-item.score, item.source_name))
    return candidates[:limit]


def answer_from_retrieval(question: str, *, limit: int = 3) -> dict[str, object]:
    """Build a grounded response and exact source excerpts, or abstain."""
    passages = retrieve_passages(question, limit=limit)
    if not passages:
        return {
            "answer": "I couldn't find an approved source for that. Please ask Fish Fello staff to confirm.",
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
        "answer": "Here is the information found in the approved source. Please note any stated limits.",
        "citations": [
            {"source_name": passage.source_name, "quote": passage.text}
            for passage in approved
        ],
        "abstained": False,
    }

