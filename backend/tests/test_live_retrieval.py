"""Checks the sample questions against the real database and embedding API (read-only).

Skipped by default because it needs backend/.env and makes paid (tiny) OpenAI calls.
Run with: RUN_LIVE_TESTS=1 pytest tests/test_live_retrieval.py
"""
import asyncio
import os

import pytest

from app.config import get_settings
from app.core.provider_factory import build_embedding_provider, build_llm_provider
from app.core.retrieval import LawRetriever
from app.db.supabase_client import Database

pytestmark = pytest.mark.skipif(not os.getenv("RUN_LIVE_TESTS"), reason="set RUN_LIVE_TESTS=1 to run")

DEPOSIT = "Can a landlord keep my security deposit in Washington?"
DUI = "What is the DUI blood alcohol limit in Washington?"

# (question, earlier questions in the chat, citation that must be found or None for any)
ANSWERABLE = [
    ("What is assault in the fourth degree in Washington?", [], "9A.36.041"),
    ("How is child custody decided in Washington State?", [], None),
    (DEPOSIT, [], "59.18.280"),
    (DUI, [], "46.61.502"),
    ("Who is prohibited from owning a firearm in Washington?", [], None),
    ("How does Washington calculate child support?", [], None),
    ("What injuries are covered by workers' compensation in Washington?", [], None),
    ("What happens to property when someone dies without a will in Washington?", [], None),
    ("What protections do whistleblowers have under Washington law?", [], None),
    ("What does RCW 9A.36.041 say?", [], "9A.36.041"),
    ("How many days do they have to return it?", [DEPOSIT], "59.18.280"),
    ("And what is it for drivers under 21?", [DUI], "46.61.503"),
    ("What is the minimum wage in Washington?", [DEPOSIT], "49.46.020"),
    (DUI, [DEPOSIT], "46.61.502"),
]
OFF_TOPIC = [
    "What is the best pizza recipe?",
    "Who won the Super Bowl last year?",
    "How do I train a neural network?",
    "What is the weather in Seattle?",
    "Write me a poem about the ocean",
]


async def _retrieve_all(cases: list[tuple[str, list[str]]]) -> list[list[str]]:
    settings = get_settings()
    database = Database(settings)
    await database.connect()
    try:
        retriever = LawRetriever(database, build_embedding_provider(settings))
        llm = build_llm_provider(settings)

        async def retrieve(question: str, previous: list[str]):
            if previous:
                history = [{"role": "user", "content": earlier} for earlier in previous]
                question = await llm.rewrite_question(question, history)
            return await retriever.retrieve(question)

        results = await asyncio.gather(*(retrieve(*case) for case in cases))
    finally:
        await database.close()
    return [[item.law.citation for item in laws] for laws in results]


def test_sample_questions_find_relevant_law() -> None:
    found = asyncio.run(_retrieve_all([(question, previous) for question, previous, _ in ANSWERABLE]))

    failures = [
        (question, expected, citations)
        for (question, _, expected), citations in zip(ANSWERABLE, found)
        if not citations or (expected and expected not in citations)
    ]
    assert failures == []


def test_off_topic_questions_find_nothing() -> None:
    found = asyncio.run(_retrieve_all([(question, []) for question in OFF_TOPIC]))

    assert dict(zip(OFF_TOPIC, found)) == {question: [] for question in OFF_TOPIC}
