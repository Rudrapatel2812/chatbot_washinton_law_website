"""Security behaviour, exercised over HTTP through the real app."""
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import chat, history
from app.dependencies import get_database, get_embedding_provider, get_llm_provider
from app.limiter import limiter
from app.main import app
from app.models.chat import Answer

OWNER = "11111111-1111-4111-8111-111111111111"
STRANGER = "22222222-2222-4222-8222-222222222222"
CONVERSATION = "33333333-3333-4333-8333-333333333333"


class FakeDatabase:
    @asynccontextmanager
    async def acquire(self):
        yield None


class FakeLLM:
    model = "fake"
    error: Exception | None = None

    async def rewrite_question(self, question, history):
        return question

    async def generate_answer(self, question, laws, history=None):
        if self.error:
            raise self.error
        return Answer(answer="ok", citations=[], retrieved_laws=[], confidence="low")


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def client(monkeypatch, llm):
    async def messages_for_session(connection, conversation_id, session_id):
        if (conversation_id, session_id) != (CONVERSATION, OWNER):
            return []
        return [{"role": "user", "content": "private question"}]

    async def no_laws(self, question, jurisdiction_code="WA", limit=5):
        return []

    async def save(*args, **kwargs):
        return CONVERSATION

    async def no_conversations(connection, session_id):
        return []

    monkeypatch.setattr(chat, "fetch_messages_for_session", messages_for_session, raising=False)
    monkeypatch.setattr(chat, "fetch_messages", lambda *a: messages_for_session(None, CONVERSATION, OWNER), raising=False)
    monkeypatch.setattr(chat, "save_message", save)
    monkeypatch.setattr(chat, "create_conversation", save)
    monkeypatch.setattr(chat.LawRetriever, "retrieve", no_laws)
    monkeypatch.setattr(history, "fetch_conversations", no_conversations)
    app.dependency_overrides = {
        get_database: FakeDatabase,
        get_embedding_provider: lambda: None,
        get_llm_provider: lambda: llm,
    }
    limiter.reset()
    # Not used as a context manager, so the startup hook never connects to a real database
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides = {}
    limiter.reset()


def _ask(client, headers=None, **body):
    return client.post("/api/query", json={"question": "What is theft?", **body}, headers=headers)


def test_owner_can_continue_their_conversation(client) -> None:
    assert _ask(client, session_id=OWNER, conversation_id=CONVERSATION).status_code == 200


def test_stranger_cannot_continue_someone_elses_conversation(client) -> None:
    assert _ask(client, session_id=STRANGER, conversation_id=CONVERSATION).status_code == 404


def test_conversation_cannot_be_continued_without_a_session(client) -> None:
    assert _ask(client, conversation_id=CONVERSATION).status_code == 404


def test_malformed_conversation_id_is_rejected(client) -> None:
    assert _ask(client, session_id=OWNER, conversation_id="not-a-uuid").status_code == 422


def test_malformed_history_session_is_rejected(client) -> None:
    assert client.get("/api/history/not-a-uuid").status_code == 422


def test_model_errors_do_not_reach_the_user(client, llm) -> None:
    llm.error = RuntimeError("Incorrect API key provided: sk-secret")

    response = _ask(client)

    assert response.status_code == 503
    assert "sk-secret" not in response.text


def test_rate_limit_follows_cloudflare_address_not_the_spoofable_one(client) -> None:
    statuses = [
        _ask(client, headers={"CF-Connecting-IP": "198.51.100.1", "X-Forwarded-For": f"203.0.113.{i}"}).status_code
        for i in range(16)
    ]

    assert statuses == [200] * 15 + [429]


def test_visitors_have_separate_rate_limits(client) -> None:
    for _ in range(15):
        _ask(client, headers={"CF-Connecting-IP": "198.51.100.1"})

    assert _ask(client, headers={"CF-Connecting-IP": "198.51.100.2"}).status_code == 200


def test_total_questions_are_capped_even_when_every_address_differs(client) -> None:
    statuses = [
        _ask(client, headers={"CF-Connecting-IP": f"198.51.100.{i}"}).status_code for i in range(61)
    ]

    assert statuses == [200] * 60 + [429]


def test_history_lookups_are_rate_limited(client) -> None:
    statuses = [client.get(f"/api/history/{OWNER}").status_code for _ in range(61)]

    assert statuses[-1] == 429


def test_history_rate_limit_is_shared_across_session_ids(client) -> None:
    statuses = [client.get(f"/api/history/{uuid4()}").status_code for _ in range(61)]

    assert statuses == [200] * 60 + [429]
