import os
import json
import math
import requests
from dotenv import load_dotenv
from google import genai
from google.genai import types
from sqlalchemy import text
from sqlalchemy.orm import Session
from backend.database import MaterialChunk, SessionLocal, VECTOR_DIMENSIONS

load_dotenv()
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
EMBEDDING_MODEL = "gemini-embedding-001"
FALLBACK_MODELS = list(dict.fromkeys([
    MODEL_NAME,
    "gemini-3.1-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.5-flash",
]))
client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY"),
    http_options=types.HttpOptions(timeout=30000),
)


class GeminiGenerationError(RuntimeError):
    pass


def _embed_texts(texts: list[str], task_type: str) -> list[list[float]]:
    vectors = []
    for start in range(0, len(texts), 100):
        response = client.models.embed_content(
            model=EMBEDDING_MODEL,
            contents=texts[start : start + 100],
            config=types.EmbedContentConfig(
                task_type=task_type,
                output_dimensionality=VECTOR_DIMENSIONS,
            ),
        )
        vectors.extend([embedding.values for embedding in response.embeddings or []])

    if len(vectors) != len(texts):
        raise GeminiGenerationError("Gemini returned an incomplete set of embeddings.")
    return vectors


def index_chunks(user_id: int, chunks: list[dict], db: Session | None = None):
    if not chunks:
        return 0

    owns_session = db is None
    db = db or SessionLocal()
    try:
        embeddings = _embed_texts(
            [chunk["text"] for chunk in chunks],
            task_type="RETRIEVAL_DOCUMENT",
        )
        db.add_all([
            MaterialChunk(
                user_id=user_id,
                content=chunk["text"],
                doc_type=chunk["metadata"]["doc_type"],
                source_filename=chunk["metadata"]["filename"],
                page_number=chunk["metadata"]["page"],
                embedding=embedding,
            )
            for chunk, embedding in zip(chunks, embeddings)
        ])
        if owns_session:
            db.commit()
    except Exception:
        if owns_session:
            db.rollback()
        raise
    finally:
        if owns_session:
            db.close()
    return len(chunks)


def retrieve_context(
    user_id: int,
    query: str,
    doc_type: str = "notes",
    top_k: int = 4,
    db: Session | None = None,
) -> list[dict]:
    owns_session = db is None
    if db is None:
        db = SessionLocal()
    try:
        has_chunks = (
            db.query(MaterialChunk.id)
            .filter(
                MaterialChunk.user_id == user_id,
                MaterialChunk.doc_type == doc_type,
            )
            .first()
        )
        if not has_chunks:
            return []

        query_embedding = _embed_texts([query], task_type="RETRIEVAL_QUERY")[0]
        if db.bind.dialect.name == "postgresql":
            rows = db.execute(
                text(
                    "SELECT content, source_filename, page_number "
                    "FROM material_chunks "
                    "WHERE user_id = :user_id AND doc_type = :doc_type "
                    "ORDER BY embedding OPERATOR(extensions.<=>) "
                    "CAST(:embedding AS extensions.vector) "
                    "LIMIT :top_k"
                ),
                {
                    "user_id": user_id,
                    "doc_type": doc_type,
                    "embedding": json.dumps(query_embedding),
                    "top_k": top_k,
                },
            ).mappings()
            return [
                {
                    "content": row["content"],
                    "citation": f"{row['source_filename']}, Page {row['page_number']}",
                }
                for row in rows
            ]

        chunks = (
            db.query(MaterialChunk)
            .filter(
                MaterialChunk.user_id == user_id,
                MaterialChunk.doc_type == doc_type,
            )
            .all()
        )
        chunks.sort(
            key=lambda chunk: _cosine_similarity(chunk.embedding, query_embedding),
            reverse=True,
        )
        return [
            {
                "content": chunk.content,
                "citation": f"{chunk.source_filename}, Page {chunk.page_number}",
            }
            for chunk in chunks[:top_k]
        ]
    finally:
        if owns_session:
            db.close()


def get_all_chunks_by_type(
    user_id: int,
    doc_type: str,
    db: Session | None = None,
) -> list[str]:
    owns_session = db is None
    if db is None:
        db = SessionLocal()
    try:
        return [
            content
            for (content,) in (
                db.query(MaterialChunk.content)
                .filter(
                    MaterialChunk.user_id == user_id,
                    MaterialChunk.doc_type == doc_type,
                )
                .order_by(MaterialChunk.id)
                .all()
            )
        ]
    finally:
        if owns_session:
            db.close()


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    dot_product = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot_product / (left_norm * right_norm)


# ==========================================
# STAGE B: CONSTRAINED GENERATION (LLM ONLY)
# ==========================================
def _generate_with_fallback(contents: str, config=None):
    last_err = None
    for model_name in FALLBACK_MODELS:
        try:
            return client.models.generate_content(
                model=model_name,
                contents=contents,
                config=config,
            )
        except Exception as error:
            error_text = str(error)
            is_retryable = (
                isinstance(error, requests.exceptions.RequestException)
                or any(code in error_text for code in ("404", "429", "503"))
            )
            if not is_retryable:
                raise
            last_err = error

    if last_err is not None:
        raise GeminiGenerationError(
            "Gemini is temporarily unavailable. Please try again; if the issue "
            "continues, verify GEMINI_API_KEY and GEMINI_MODEL."
        ) from last_err
    raise GeminiGenerationError("No Gemini models are configured.")


def generate_json(prompt: str):
    resp = _generate_with_fallback(
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.2,
        ),
    )
    return json.loads(resp.text)


def generate_grounded_chat(
    user_id: int,
    topic_name: str,
    question: str,
    db: Session | None = None,
) -> dict:
    # Stage A: Retrieve strictly from user's study notes
    blocks = retrieve_context(
        user_id,
        f"{topic_name} {question}",
        doc_type="notes",
        top_k=4,
        db=db,
    )
    if not blocks:
        return {
            "answer": "Your uploaded study material does not cover this topic yet.",
            "citations": [],
        }

    context_str = "\n\n".join([f"[Source: {b['citation']}]\n{b['content']}" for b in blocks])

    # Stage B: Generate strictly from retrieved context
    prompt = f"""
    You are a strict, grounded study tutor explaining "{topic_name}".
    RULES:
    1. Answer ONLY using the Context below. Do NOT use outside knowledge.
    2. If the answer is not in the Context, say: "The uploaded material does not cover this."
    3. Cite each factual claim inline using the exact [Source: filename, Page X] label from the Context.
    4. Do not invent or alter citation details.

    Context:
    {context_str}

    Student Question: {question}
    """
    resp = _generate_with_fallback(contents=prompt)
    return {
        "answer": resp.text,
        "citations": list({b["citation"] for b in blocks}),
    }