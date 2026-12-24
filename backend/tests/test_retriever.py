"""Retrieval behaviour, using distances measured against the production database."""
import asyncio
from contextlib import asynccontextmanager

import pytest

from app.core import retrieval
from app.core.retrieval import LawRetriever
from app.models.law import Law, RetrievedLaw

DUI = "What is the DUI blood alcohol limit in Washington?"
DUI_PENALTY = "What is the penalty for a first offense DUI in Washington State?"
PIZZA = "What is the best pizza recipe?"

# search text -> [(citation, cosine distance)], nearest first
DISTANCES = {
    DUI: [("46.61.502", 0.433), ("46.61.5054", 0.447), ("46.61.503", 0.450)],
    DUI_PENALTY: [("46.61.5054", 0.369), ("9A.50.030", 0.407), ("46.73.030", 0.413)],
    PIZZA: [("51.04.170", 0.821), ("19.94.430", 0.831)],
}


def _law(citation: str) -> Law:
    title, chapter, section = citation.split(".")
    return Law(
        citation=citation,
        title_number=title,
        chapter_number=chapter,
        section_number=section,
        text="text",
        source_url="https://example.test",
    )


class FakeDatabase:
    @asynccontextmanager
    async def acquire(self):
        yield None


class FakeEmbeddingProvider:
    """Encodes each text as its index in DISTANCES so the fake search can look it up."""

    model = "fake"
    dimensions = 1

    async def embed(self, text: str) -> list[float]:
        return (await self.embed_batch([text]))[0]

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [[float(list(DISTANCES).index(text))] for text in texts]


@pytest.fixture
def retrieve(monkeypatch):
    async def fake_search(connection, jurisdiction_code, embedding_model, query_embedding, limit=5):
        matches = list(DISTANCES.values())[int(query_embedding[0])]
        return [
            RetrievedLaw(law=_law(citation), score=score, retrieval_method="semantic")
            for citation, score in matches[:limit]
        ]

    monkeypatch.setattr(retrieval, "semantic_search_laws", fake_search)
    retriever = LawRetriever(FakeDatabase(), FakeEmbeddingProvider())

    def run(question: str, **kwargs) -> list[str]:
        return [item.law.citation for item in asyncio.run(retriever.retrieve(question, **kwargs))]

    return run


def test_keeps_dui_law_that_is_the_nearest_match(retrieve) -> None:
    assert retrieve(DUI)[0] == "46.61.502"


def test_discards_matches_for_off_topic_question(retrieve) -> None:
    assert retrieve(PIZZA) == []


def test_drops_weaker_matches_when_a_strong_match_exists(retrieve) -> None:
    # 9A.50.030 is about health care facilities; kept, it was quoted as the DUI penalty
    assert retrieve(DUI_PENALTY) == ["46.61.5054"]
