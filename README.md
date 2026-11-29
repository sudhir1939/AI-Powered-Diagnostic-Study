# GapFinder AI

Live app: https://ai-powered-diagnostic-study-f1af.vercel.app/

GapFinder turns a student's uploaded course material into a diagnosis, cited
practice questions, an adaptive revision plan, and a progress history. The
Next.js interface and FastAPI API are deployed as two Vercel projects; Supabase
Postgres with pgvector keeps student data available across serverless restarts.

## Features

- Upload a syllabus, study notes, or past papers as PDF/TXT.
- Extract topics and exam frequency from the uploaded syllabus and past papers.
- Generate diagnostic questions from retrieved notes, with source citations.
- Rank weak topics by learning gap and past-paper importance.
- Build and automatically refresh a time-bounded revision plan after quizzes.
- Explain topics using retrieved uploaded notes only, with citations.
- Save accounts, quiz attempts, plans, extracted study text, and embeddings in
  Supabase Postgres.
- Keep each student's data private with signed login tokens and per-user access
  checks.

Uploaded file bytes are processed temporarily and removed after extraction.
The extracted text, source filename/page, and embedding are persisted for RAG
and citations; the original PDF/TXT is not retained.

## Run locally

1. Install the Python API dependencies and test dependencies:
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements-dev.txt
   ```
2. Copy `.env.example` to `.env`. Add a Gemini API key and a long random
   `TOKEN_SECRET`. The default text model is `gemini-3.5-flash-lite`.
3. Start the API from the repository root:
   ```powershell
   uvicorn backend.main:app --reload
   ```
   Without `DATABASE_URL`, local development uses SQLite under `storage/`.
4. In a second terminal:
   ```powershell
   cd web
   Copy-Item .env.example .env.local
   npm install
   npm run dev
   ```
5. Open `http://localhost:3000`. Demo login: **`student@demo.com` /
   `demo123`**. You can also create a separate student account.

## Tests

From the repository root:

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

For the frontend:

```powershell
cd web
npm run lint
npm run build
```

## RAG pipeline

`backend/rag_engine.py` embeds extracted chunks with Gemini and stores vectors
in Supabase pgvector. Retrieval is filtered by both student and document type,
then ranks the best matching chunks before generation. Quiz generation and
topic explanations receive only those retrieved chunks and cite their source
filename and page.
