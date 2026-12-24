from app.core.citations import extract_rcw_citation
from app.core.embeddings import EmbeddingProvider
from app.db.queries import fetch_law_by_citation, semantic_search_laws
from app.db.supabase_client import Database
from app.models.law import RetrievedLaw


# Maximum cosine distances for a match to count as relevant, measured with
# text-embedding-3-small. Correct laws usually score under 0.4 but can reach ~0.45;
# off-topic questions score 0.56+. The relaxed limit applies only when nothing passes
# the strict one, so weak matches never sit alongside strong ones.
STRICT_THRESHOLD = 0.4
RELAXED_THRESHOLD = 0.5


class LawRetriever:
    def __init__(self, database: Database, embedding_provider: EmbeddingProvider) -> None:
        self._database = database
        self._embedding_provider = embedding_provider

    async def retrieve(self, question: str, jurisdiction_code: str = "WA", limit: int = 5) -> list[RetrievedLaw]:
        async with self._database.acquire() as connection:
            citation = extract_rcw_citation(question)
            if citation:
                law = await fetch_law_by_citation(connection, jurisdiction_code, citation)
                if law:
                    return [RetrievedLaw(law=law, score=0.0, retrieval_method="direct_citation")]

            embedding = await self._embedding_provider.embed(question)
            results = await semantic_search_laws(
                connection=connection,
                jurisdiction_code=jurisdiction_code,
                embedding_model=self._embedding_provider.model,
                query_embedding=embedding,
                limit=limit,
            )
        return _relevant(results)


def _relevant(results: list[RetrievedLaw]) -> list[RetrievedLaw]:
    """Discard laws too dissimilar to the question, so answers never rest on irrelevant excerpts."""
    strong = [r for r in results if r.score <= STRICT_THRESHOLD]
    return strong or [r for r in results if r.score <= RELAXED_THRESHOLD]
