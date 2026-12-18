# Deploy Lyor on Cloud Run

This deploys the existing fictional Supabase project. It does not create or reset a database. Keep the existing local setup in backend/.env. Cloud overrides go only in deploy/.env, ignored by Git. Subsequent Cloud Run revisions do not seed data.

## Before deployment

1. Use a Google Cloud project with billing enabled. Choose a region close to Supabase. The default is asia-south1. Sign in with an account allowed to enable services, create service accounts and act as them, administer Cloud Run, manage Secret Manager and Artifact Registry, and submit Cloud Builds. The project must allow public invocation of the web service. The build identity needs permission to read the staged sources, write build logs and push to the lyor repository. If restricted, have the project administrator grant those permissions to the identity returned by `gcloud builds get-default-service-account --project PROJECT_ID`.
2. In Supabase, go to Authentication → Users → Add user. Create three email/password accounts, confirm them and copy their UUIDs. Use separate accounts for operations, QA and kit. Assign these through deploy/.env. The API validates each access token through Supabase then maps the UUID to the existing manager, Dev or Meera account, preserving hotel memberships. Sender IDs in chat are separate. No service-role key is needed.
3. If missing, copy deploy/.env.example to deploy/.env. Set GCP_PROJECT, MANAGER_UUID, QA_UUID and KIT_UUID. Keep the generated WEBHOOK_SECRET or generate one with `openssl rand -hex 32`. Do not share this file. The script inherits DATABASE_URL, GEMINI_API_KEY, AI_MODEL, SUPABASE_URL, SUPABASE_ANON_KEY and the three sender IDs from backend/.env. Shell variables override both files.
4. For reliable IPv4 connectivity, set DATABASE_URL in deploy/.env using Supabase → Connect → Session pooler (port 5432) for the same database. Replace the password placeholder with the URL-encoded password. The direct db.* URL may be IPv6 only. Keep the private lyor_demo schema outside exposed schemas. The default pool permits up to six connections per API instance. Check your Supabase connection allowance before raising the instance limit.
5. This setup shares fictional data with local development, including Practice Hotel. Use a separate seeded database for isolation. Do not use real guest data. Local role switching stays enabled only in the original local development process.

## Run from the repository root

Use Python 3.12 and uv. On a fresh checkout run `(cd backend && uv sync --frozen)`. Install Google Cloud CLI and run `gcloud auth login`. If this machine's Snap launcher fails, use `/snap/google-cloud-cli/current/bin/gcloud auth login`. Set GCLOUD to another binary path if needed.

```sh
# Offline config validation. Does not contact Google.
backend/.venv/bin/python deploy/cloud_run.py

# First deployment. Creates billable resources and copies three secrets.
backend/.venv/bin/python deploy/cloud_run.py --deploy --sync-secrets

# Subsequent code releases, reusing the latest secret versions.
backend/.venv/bin/python deploy/cloud_run.py --deploy
```

Use --sync-secrets again after changing DATABASE_URL, GEMINI_API_KEY or WEBHOOK_SECRET. The script pins each revision to numeric versions. Allow IAM changes time to propagate if a first deploy fails, then rerun without --sync-secrets once all three versions exist. Run from a dedicated project without unrelated services named lyor-api or lyor-web.

## How requests work

- Cloud Build builds the two containers from an explicit source list. No local data, credentials or .env files are staged. Extend that list in cloud_run.py and the ignore rules if adding runtime files.
- The public lyor-web service hosts React. Nginx forwards /api/ requests over verified HTTPS with the frontend service identity in X-Serverless-Authorization. Cloud Run checks run.invoker on private lyor-api. The user's Authorization header remains available to FastAPI. Browser API traffic has one origin, so no hosted CORS allowlist or VITE_API_URL is needed. Supabase password login uses the public project URL and publishable key directly.
- One API instance stays warm with instance-based billing and CPU allocated while idle. Web scales to zero. Both services have a maximum of three instances. Cloud Build, Artifact Registry, Secret Manager, networking, logging and model usage can incur additional costs. A warm instance is not a dedicated physical host.
- Pending messages persist in PostgreSQL. A worker wakes after submission and checks every 30 seconds for interrupted work. A PostgreSQL advisory lock serializes processing across replicas. Failed extractions stay visible for manual retry. Keep the API minimum at one for recovery while idle. Avoid simultaneous test submissions to the same database from local and hosted versions.
- The API uses the existing demo timeline and static hotel roles. The manager's pasted transcript import trusts names in the fictional input. The webhook accepts trusted sender IDs with a shared secret. Configure verified provider signatures before any real messaging integration.

## Verify

The deployment command checks the public React page, proxied auth config, blocked demo credentials, and direct API denial. Then sign in as each role through the printed web URL. Use Practice Hotel for changes. In Postman set base_url to the web URL without a trailing slash and webhook_secret to the value from deploy/.env. The collection defaults to the local API. The backend URL is intentionally private. To stop ongoing warm instance charges, remove the services when done or reduce the API minimum to zero and enable CPU throttling (this interrupts idle background work).

## Offline tests
```sh
(cd backend && .venv/bin/pytest -q)
(cd frontend && npm run build)
docker build -f backend/Dockerfile -t lyor-api:check .
docker build -f frontend/Dockerfile -t lyor-web:check .
docker run --rm -i --network none --entrypoint sh lyor-web:check -s < deploy/check-proxy.sh
```
