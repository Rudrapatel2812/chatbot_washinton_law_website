import asyncio
from contextlib import asynccontextmanager

import pytest
from starlette.requests import Request

from app.api import chat
from app.models.chat import Answer, QueryRequest

HISTORY = [
    {"role": "user", "content": "Can a landlord keep my deposit?"},
    {"role": "assistant", "content": "Under certain conditions."},
]
SESSION = "11111111-1111-4111-8111-111111111111"
CONVERSATION = "33333333-3333-4333-8333-333333333333"
FOLLOW_UP = "How many days do they have?"
STANDALONE = "How many days does a landlord have to return a deposit?"


class FakeDatabase:
    @asynccontextmanager
    async def acquire(self):
        yield None


class FakeLLM:
    model = "fake"

    def __init__(self, rewrite_error: Exception | None = None) -> None:
        self._rewrite_error = rewrite_error
        self.answered: str | None = None

    async def rewrite_question(self, question: str, history: list[dict]) -> str:
        if self._rewrite_error:
            raise self._rewrite_error
        return STANDALONE

    async def generate_answer(self, question, laws, history=None) -> Answer:
        self.answered = question
        return Answer(answer="ok", citations=[], retrieved_laws=[], confidence="low")


@pytest.fixture
def ask(monkeypatch):
    """Runs the endpoint and returns the text that was searched for."""
    searched: list[str] = []

    async def fake_fetch_messages(connection, conversation_id, session_id):
        return HISTORY

    async def fake_save(*args, **kwargs):
        return CONVERSATION

    async def fake_retrieve(self, question, jurisdiction_code="WA", limit=5):
        searched.append(question)
        return []

    monkeypatch.setattr(chat, "fetch_messages_for_session", fake_fetch_messages)
    monkeypatch.setattr(chat.LawRetriever, "retrieve", fake_retrieve)
    monkeypatch.setattr(chat, "create_conversation", fake_save)
    monkeypatch.setattr(chat, "save_message", fake_save)
    monkeypatch.setattr(chat.limiter, "enabled", False)

    def run(llm: FakeLLM, conversation_id: str | None) -> str:
        request = Request({"type": "http", "method": "POST", "path": "/api/query", "headers": []})
        body = QueryRequest(question=FOLLOW_UP, session_id=SESSION, conversation_id=conversation_id)
        asyncio.run(chat.query(request, body, FakeDatabase(), None, llm))
        return searched[-1]

    return run


def test_follow_up_is_searched_as_a_standalone_question(ask) -> None:
    assert ask(FakeLLM(), conversation_id=CONVERSATION) == STANDALONE


def test_first_question_is_searched_as_written(ask) -> None:
    assert ask(FakeLLM(), conversation_id=None) == FOLLOW_UP


def test_answer_still_addresses_the_users_own_words(ask) -> None:
    llm = FakeLLM()

    ask(llm, conversation_id=CONVERSATION)

    assert llm.answered == FOLLOW_UP


def test_falls_back_to_original_question_when_rewrite_fails(ask) -> None:
    llm = FakeLLM(rewrite_error=RuntimeError("model unavailable"))

    assert ask(llm, conversation_id=CONVERSATION) == FOLLOW_UP
