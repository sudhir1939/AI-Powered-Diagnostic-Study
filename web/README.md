# GapFinder Web UI

Live app: https://ai-powered-diagnostic-study-f1af.vercel.app/

This Next.js app is deployed separately from the FastAPI API. Set
`NEXT_PUBLIC_API_BASE_URL` to the public API URL in Vercel project settings.

For local development, copy `.env.example` to `.env.local`, start the API from
the repository root, and run:

```powershell
npm install
npm run dev
```

Open `http://localhost:3000`.
