# Lyor

[Cloud Run configuration and deployment](deploy/README.md)
Fictional hotel opening on 9 February 2027. Start in the repository root using two terminals.

```sh
cd backend
# On a fresh checkout, copy .env.example to .env once
uv sync --frozen
uv run uvicorn main:app --port 8134
```

```sh
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Open http://127.0.0.1:5173 and choose a demo role. Sign out to switch. SQLite seeds once from data/. Use a new SQLite filename to get a clean baseline. For verification run `uv run pytest -q` in backend and `npm run build` in frontend.

## Chat
In backend/.env set AI_PROVIDER=gemini, GEMINI_API_KEY, AI_MODEL (a model enabled for your project) and WEBHOOK_SECRET. Restart FastAPI. For other Chat Completions providers use AI_PROVIDER=openai or custom, AI_API_KEY, AI_MODEL and optionally AI_BASE_URL ending before /chat/completions. JSON object responses are required. Implement the Provider protocol for other wire formats.

Import Lyor.postman_collection.json and set webhook_secret locally. Send the three synthetic requests in order, waiting for processing after each. Check AI actions and approve the final task. Replaying an identical message returns a duplicate. The manager can also paste trusted demo lines in the format `16:01 | Dev (QA) | Message`. Site updates shows failed extractions and retry. The model receives the message, room numbers and issue references. Use fictional data only.

```mermaid
flowchart LR
  Chat --> Extraction --> Authority
  Authority -->|Risk| Hold
  Authority -->|Positive evidence| Review
  Review -->|Approved| Facts
  Checklists --> Facts
  Hold --> Rules
  Facts --> Rules --> Dashboard
```

## Deployment preparation
Use a dedicated demo PostgreSQL database with a private schema outside exposed Data API schemas. Set DATABASE_URL, LOCAL_DEMO=false, FRONTEND_ORIGIN, SUPABASE_URL, SUPABASE_ANON_KEY and the three Supabase Auth user UUIDs before the first seed. Use the public anon key only. Serve FastAPI from backend with the repository data directory included. Build frontend with VITE_API_URL set to the API origin. Local role selection is unauthenticated and restricted to loopback. Never expose local demo mode publicly.

The first build uses SQLAlchemy create_all for fresh databases. Checklist items are illustrative. The demo advances checklist event time from the latest room evidence on the fictional opening day. Bookings and turnover are outside scope. Provider delivery signatures and automated schema upgrades remain follow-up work. See deploy/README.md for the hosted worker and Cloud Run setup.

## Hosted database with local preview

The PostgreSQL demo uses the private lyor_demo schema. LOCAL_DEMO=true now also permits role switching over loopback with the hosted database. Run only on localhost without forwarding or a tunnel. The browser never receives the database URI. SUPABASE_URL must be the HTTPS project origin. SUPABASE_ANON_KEY accepts the current publishable key. Separate *_UUID variables refer to real Auth users only. Set *_SENDER_ID for webhook identities. Demo sender aliases resolve to the registered hotel participants.

In Postman set webhook_secret, qa_sender_id and kit_sender_id from the corresponding backend variables. Keep values local. Send requests individually and wait for Site updates to finish processing. The first three exercise blocking, an unauthorized release, and a QA release requiring approval. Request four can make 304 available after approval. Request five cannot authorize a QA pass. Request six tests QA completion. Duplicates return the same id. Use a fresh issue reference, message ID and timestamp for a new run.
