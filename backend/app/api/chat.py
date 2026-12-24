import structlog
from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.embeddings import EmbeddingProvider
from app.core.llm import LLMProvider
from app.core.retrieval import LawRetriever
from app.db.queries import create_conversation, fetch_messages_for_session, save_message
from app.db.supabase_client import Database
from app.dependencies import get_database, get_embedding_provider, get_llm_provider
from app.limiter import all_visitors, limiter
from app.models.chat import Answer, QueryRequest

router = APIRouter(tags=["chat"])
logger = structlog.get_logger(__name__)

# Number of prior messages passed to the LLM for conversation memory (3 turns)
_HISTORY_WINDOW = 6


async def _standalone_question(question: str, history: list[dict], llm_provider: LLMProvider) -> str:
    """Resolve a follow-up ("how many days do they have?") into something searchable."""
    if not history:
        return question
    try:
        return await llm_provider.rewrite_question(question, history)
    except Exception as exc:
        # Searching the original wording is better than failing the whole request
        logger.warning("question_rewrite_failed", error=str(exc))
        return question


@router.post("/query", response_model=Answer, response_model_exclude={"retrieved_laws"})
@limiter.limit("15/minute")
@limiter.limit("60/minute;1000/day", key_func=all_visitors)
async def query(
    request: Request,
    body: QueryRequest,
    database: Database = Depends(get_database),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider),
    llm_provider: LLMProvider = Depends(get_llm_provider),
) -> Answer:
    # Fetch recent conversation turns so the LLM has memory of this session
    history: list[dict] = []
    if body.conversation_id:
        async with database.acquire() as conn:
            rows = await fetch_messages_for_session(conn, body.conversation_id, body.session_id)
        if not rows:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        history = [
            {"role": row["role"], "content": row["content"]}
            for row in rows[-_HISTORY_WINDOW:]
        ]

    search_question = await _standalone_question(body.question, history, llm_provider)
    retriever = LawRetriever(database, embedding_provider)
    retrieved_laws = await retriever.retrieve(search_question, body.jurisdiction_code)

    try:
        answer = await llm_provider.generate_answer(body.question, retrieved_laws, history)
    except Exception as exc:
        logger.error("answer_generation_failed", error=str(exc))
        raise HTTPException(status_code=503, detail="The assistant is unavailable. Please try again.") from exc

    if body.session_id:
        async with database.acquire() as conn:
            conversation_id = body.conversation_id
            if not conversation_id:
                title = body.question[:60]
                conversation_id = await create_conversation(conn, body.session_id, title)
            await save_message(conn, conversation_id, "user", body.question)
            await save_message(
                conn,
                conversation_id,
                "assistant",
                answer.answer,
                [c.model_dump() for c in answer.citations],
            )
            answer.conversation_id = conversation_id

    return answer
