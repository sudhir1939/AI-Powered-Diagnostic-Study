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

## Deploy for free

The UI and API need separate Vercel projects because the UI is Next.js and the
API is FastAPI. Both projects can use the same GitHub repository. Supabase Free
provides the durable Postgres database and pgvector extension.

### 1. Prepare Supabase

1. Create a Supabase project on its free tier.
2. In **SQL Editor**, run the contents of [`supabase/setup.sql`](./supabase/setup.sql)
   to enable pgvector in the `extensions` schema.
3. Open **Connect** and copy the **Transaction pooler** connection string.
   The pooler is suitable for serverless functions. Keep the password private.

### 2. Deploy the API to Vercel

1. Import the GitHub repository as a new Vercel project.
2. Set **Root Directory** to the repository root (the folder containing
   `app.py` and `requirements.txt`).
3. Add these environment variables to the API project:
   - `DATABASE_URL`: the Supabase Transaction pooler URL.
   - `GEMINI_API_KEY`: your Gemini key.
   - `TOKEN_SECRET`: a unique, long random secret.
   - `FRONTEND_URL`: set after the frontend has its Vercel URL.
   - `GEMINI_MODEL`: `gemini-3.5-flash-lite` (optional).
4. Deploy and verify `https://<api-project>.vercel.app/health` returns
   `{"status":"ok"}`.

The API creates its tables and demo account on startup. Use a Supabase pooler
URL, not a local SQLite path. The app accepts PDF/TXT uploads up to 4 MB to fit
Vercel's request limits.

### 3. Deploy the UI to Vercel

1. Import the same GitHub repository again as a second Vercel project.
2. Set **Root Directory** to `web`.
3. Add `NEXT_PUBLIC_API_BASE_URL` with the deployed API URL, for example
   `https://<api-project>.vercel.app`.
4. Deploy and open the frontend URL.
5. Add that exact frontend origin as `FRONTEND_URL` in the API project's
   environment variables, then redeploy the API.

Keep `GEMINI_API_KEY`, `DATABASE_URL`, and `TOKEN_SECRET` only in the API
project's environment. `NEXT_PUBLIC_API_BASE_URL` is public and belongs only
in the frontend project. Free-tier quotas and limits are controlled by Vercel,
Supabase, and Gemini and may change.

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
