# GapFinder AI — Diagnostic Study Assistant

## How to Run Locally
1. Create a virtual environment and install dependencies:
   ```bash
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and add your Gemini API key. The default model is
   `gemini-3.5-flash-lite`; override `GEMINI_MODEL` in `.env` if needed:
   ```env
   GEMINI_API_KEY=your_key_here
   GEMINI_MODEL=gemini-3.5-flash-lite
   ```
3. Start the FastAPI backend:
   ```bash
   uvicorn backend.main:app --reload
   ```
4. In a second terminal, start the Streamlit frontend:
   ```bash
   streamlit run frontend/app.py
   ```
5. Log in with demo credentials: **`student@demo.com` / `demo123`**, then upload the 3 files in `sample_data/`.

The revision plan allocates the requested daily study time across topics in
priority order and is recalculated after each quiz attempt. Progress is shown
as a separate attempt history for each topic.

## Architecture: Strict Separation of Retrieval & Generation
To prevent hallucinations and ensure every quiz question, explanation, and chat response is grounded in the student's uploaded material, `backend/rag_engine.py` enforces a strict two-stage pipeline:
- **Stage A — Deterministic Retrieval (`retrieve_context`)**: Queries ChromaDB filtered strictly by `user_id` and `doc_type="notes"`. Returns only the top-k matching text chunks with `filename` and `page` metadata. No LLM is called here.
- **Stage B — Constrained Generation (`generate_json`, `generate_grounded_chat`)**: Receives only Stage A's retrieved chunks and is instructed to answer strictly from that context with explicit inline citations.
