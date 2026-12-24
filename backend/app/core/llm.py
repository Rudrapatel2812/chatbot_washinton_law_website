from typing import Protocol

from app.models.chat import Answer
from app.models.law import RetrievedLaw


class LLMProvider(Protocol):
    @property
    def model(self) -> str:
        ...

    async def rewrite_question(self, question: str, history: list[dict]) -> str:
        """Turn a follow-up into a question that makes sense without the history."""
        ...

    async def generate_answer(
        self,
        question: str,
        laws: list[RetrievedLaw],
        history: list[dict] | None = None,
    ) -> Answer:
        ...
