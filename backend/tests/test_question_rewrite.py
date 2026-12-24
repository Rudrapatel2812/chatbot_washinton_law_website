import asyncio
from types import SimpleNamespace

from app.core.providers.fallback_llm import ExtractiveLLMProvider
from app.core.providers.openai_llm import OpenAILLMProvider

HISTORY = [{"role": "user", "content": "Can a landlord keep my deposit?"}]


def _provider_replying(reply: str | None) -> OpenAILLMProvider:
    async def create(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply))])

    provider = OpenAILLMProvider(api_key="test")
    provider._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return provider


def test_returns_rewritten_question_without_surrounding_whitespace() -> None:
    provider = _provider_replying("  How long to return a deposit?\n")

    assert asyncio.run(provider.rewrite_question("How long?", HISTORY)) == "How long to return a deposit?"


def test_keeps_original_question_when_model_returns_nothing() -> None:
    assert asyncio.run(_provider_replying(None).rewrite_question("How long?", HISTORY)) == "How long?"


def test_fallback_provider_keeps_original_question() -> None:
    assert asyncio.run(ExtractiveLLMProvider().rewrite_question("How long?", HISTORY)) == "How long?"
