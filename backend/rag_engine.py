import os
import uuid
import json
import chromadb
import requests
from dotenv import load_dotenv
from google import genai
from google.genai import types
from backend.database import CHROMA_DIR

load_dotenv()
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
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

chroma_client = chromadb.PersistentClient(path=str(CHROMA_DIR))


class GeminiGenerationError(RuntimeError):
    pass


def get_user_collection(user_id: int):
    return chroma_client.get_or_create_collection(name=f"user_{user_id}_materials")


def index_chunks(user_id: int, chunks: list[dict]):
    col = get_user_collection(user_id)
    if not chunks:
        return 0
    ids = [str(uuid.uuid4()) for _ in chunks]
    docs = [c["text"] for c in chunks]
    metas = [c["metadata"] for c in chunks]
    col.add(ids=ids, documents=docs, metadatas=metas)
    return len(chunks)


# ==========================================
# STAGE A: DETERMINISTIC RETRIEVAL (NO LLM)
# ==========================================
def retrieve_context(user_id: int, query: str, doc_type: str = "notes", top_k: int = 4) -> list[dict]:
    col = get_user_collection(user_id)
    if col.count() == 0:
        return []
    results = col.query(
        query_texts=[query],
        n_results=top_k,
        where={"doc_type": doc_type},
    )
    blocks = []
    if results["documents"] and results["documents"][0]:
        for doc, meta in zip(results["documents"][0], results["metadatas"][0]):
            blocks.append({
                "content": doc,
                "citation": f"{meta['filename']}, Page {meta['page']}",
            })
    return blocks


def get_all_chunks_by_type(user_id: int, doc_type: str) -> list[str]:
    col = get_user_collection(user_id)
    if col.count() == 0:
        return []
    results = col.get(where={"doc_type": doc_type})
    return results.get("documents", [])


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


def generate_grounded_chat(user_id: int, topic_name: str, question: str) -> dict:
    # Stage A: Retrieve strictly from user's study notes
    blocks = retrieve_context(user_id, f"{topic_name} {question}", doc_type="notes", top_k=4)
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