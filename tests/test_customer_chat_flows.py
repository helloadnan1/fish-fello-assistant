"""Unit tests for customer chat flows."""

from __future__ import annotations

import unittest
from contextlib import contextmanager
from unittest.mock import patch

from langgraph.checkpoint.memory import MemorySaver

from fish_fello.graph import build_fish_fello_graph
from fish_fello.guardrails import RateLimitExceeded, check_rate_limit
from fish_fello.retrieval import answer_from_retrieval
from fish_fello.tools import check_inventory


SAMPLE_STOCK = [
    {
        "id": "ilish",
        "name_en": "Hilsa",
        "name_bn": "ইলিশ",
        "price_per_kg": 1400.0,
        "stock_kg": 10.0,
        "listed": True,
        "name_variants": ["ilish", "elish", "hilsa"],
    },
    {
        "id": "rui",
        "name_en": "Rui",
        "name_bn": "রুই",
        "price_per_kg": 420.0,
        "stock_kg": 0.0,
        "listed": True,
        "name_variants": ["rui", "rohu"],
    },
]

SAMPLE_IMAGES = {
    "ilish": ["https://example.com/ilish-1.jpg"],
    "rui": ["https://example.com/rui-1.jpg"],
}


class _FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def execute(self, query, params=None):
        pass

    def fetchall(self):
        return self._rows


def _fake_get_cursor(rows=SAMPLE_STOCK):
    @contextmanager
    def _ctx(commit=False):
        yield _FakeCursor(rows)

    return _ctx


class CustomerChatFlowTests(unittest.TestCase):
    def _build_graph(self):
        return build_fish_fello_graph(
            checkpointer=MemorySaver(),
            primary_model=None,
            fallback_model=None,
        )

    def _invoke(self, graph, text: str, thread_id: str = "test-thread") -> dict:
        result = graph.invoke(
            {"user_text": text, "requested_tool_calls": []},
            {"configurable": {"thread_id": thread_id}},
        )
        return result["response"]

    def test_greetings_in_bangla_english_banglish(self):
        graph = self._build_graph()
        for idx, msg in enumerate(["hi", "hello", "হ্যালো", "salam vai", "আসসালামু আলাইকুম"]):
            res = self._invoke(graph, msg, thread_id=f"greet-{idx}")
            self.assertIn("কীভাবে সাহায্য করতে পারি", res["answer"], msg=f"Failed for {msg}")
        salam_res = self._invoke(graph, "salam vai", thread_id="greet-salam")
        self.assertIn("ওয়ালাইকুম আসসালাম", salam_res["answer"])

    def test_specific_fish_available_returns_name_price_and_images(self):
        graph = self._build_graph()
        with (
            patch("fish_fello.tools.get_cursor", _fake_get_cursor()),
            patch("fish_fello.tools.get_images_for_all_fish", return_value=SAMPLE_IMAGES),
        ):
            res = self._invoke(graph, "ilish er dam koto?", thread_id="fish-ok")

        self.assertIn("ইলিশ", res["answer"])
        self.assertIn("1400", res["answer"])
        self.assertNotIn("মজুত", res["answer"])
        self.assertEqual(
            res["images"],
            [{"fish_id": "ilish", "name_bn": "ইলিশ", "url": "https://example.com/ilish-1.jpg"}],
        )

    def test_specific_fish_out_of_stock_or_missing_returns_unavailable(self):
        graph = self._build_graph()
        with (
            patch("fish_fello.tools.get_cursor", _fake_get_cursor()),
            patch("fish_fello.tools.get_images_for_all_fish", return_value=SAMPLE_IMAGES),
        ):
            out_res = self._invoke(graph, "rui ache?", thread_id="fish-oos")
            missing_res = self._invoke(graph, "tuna fish price", thread_id="fish-missing")

        for res in (out_res, missing_res):
            self.assertIn("স্টকে নেই", res["answer"])
            self.assertEqual(res.get("images", []), [])

    def test_order_intent_suggests_pressing_button(self):
        graph = self._build_graph()
        for idx, msg in enumerate(["mach order korbo", "I want to order", "অর্ডার করতে চাই"]):
            res = self._invoke(graph, msg, thread_id=f"order-{idx}")
            self.assertIn("স্টাফের কাছে অর্ডার অনুরোধ পাঠান", res["answer"], msg=f"Failed for {msg}")

    def test_freshness_retrieval_in_banglish_and_english(self):
        for query in ("mach taja kina", "is the fish fresh?"):
            res = answer_from_retrieval(query)
            self.assertFalse(res["abstained"], msg=f"Abstained for {query}")
            self.assertIn("তাজা", res["answer"])

    def test_delivery_charge_retrieval(self):
        for query in ("delivery charge koto?", "mirsarai delivery charge"):
            res = answer_from_retrieval(query)
            self.assertFalse(res["abstained"], msg=f"Abstained for {query}")
            self.assertIn("১০০ টাকা", res["answer"])
            self.assertIn("৩০০ টাকা", res["answer"])

    def test_rate_limit_blocks_spam_within_minute(self):
        key = "test-rate-limit-client"
        for _ in range(3):
            check_rate_limit(key, max_requests=3, window_seconds=60)
        with self.assertRaises(RateLimitExceeded):
            check_rate_limit(key, max_requests=3, window_seconds=60)


if __name__ == "__main__":
    unittest.main()
