# Twiggy

Twiggy is a restaurant discovery and ordering application with a Next.js frontend, a FastAPI backend, PostgreSQL persistence, the Genie assistant, and an MCP interface for external AI clients.

This repository keeps the existing project layout. The frontend is at the repository root and the backend is in `twiggy-backend/`.

## Project layout

| Path | Purpose |
| --- | --- |
| `src/`, `public/` | Next.js application source and public assets |
| `package.json`, `package-lock.json` | Frontend scripts and locked npm dependency graph |
| `next.config.ts` | Next.js configuration and `/api/*` backend rewrite |
| `twiggy-backend/app/` | FastAPI routes, services, models, Genie and MCP implementation |
| `twiggy-backend/migrations/` | Alembic schema migrations |
| `twiggy-backend/tests/` | Backend automated tests |
| `twiggy-backend/scripts/` | Local database, staging, identity and dataset utilities |
| `twiggy-backend/data/twiggy_genie_v1/` | Local sample dataset; intentionally excluded from Git pending redistribution review |

Do not commit local environment files, generated builds, database directories, evaluation output, logs, or personal files. The root and backend `.gitignore` files define those exclusions. The `.env.example` files are safe configuration-name templates and should remain included.

## Architecture

```text
Browser
  └─ Next.js web service
       └─ /api/* rewrite through API_PROXY_TARGET
            └─ FastAPI web service
                 ├─ PostgreSQL (Neon in hosted deployment)
                 ├─ Genie assistant and shared business services
                 └─ MCP Streamable HTTP at /mcp
                      └─ Logto OAuth access-token validation
```

The frontend uses the same backend REST services as the web application. Genie and MCP use the existing backend business services and database; the MCP interface is not a separate data store.

### Frontend and backend responsibilities

- The browser sends application API requests to same-origin `/api/...` paths. Next.js rewrites them to the backend using `API_PROXY_TARGET`.
- FastAPI serves REST endpoints, the account-connection callback, `/health`, protected-resource metadata, and the MCP Streamable HTTP endpoint.
- In production, configure `MCP_AUTH_MODE` for Logto. Twiggy’s normal REST and Genie sign-in continue to use Twiggy account authentication; linking a Logto identity enables MCP customer resolution.
- The backend maps external identities by exact Logto issuer and subject. Linking must be completed through the authenticated account-connection flow; email matching is not the identity-linking mechanism.

## Local development

Install dependencies using the lockfile and the backend requirements file, then configure local values from the example files without committing real credentials.

Frontend scripts:

```bash
npm ci
npm run dev
npm run typecheck
npm run build
```

Local development backend commands, from `twiggy-backend/` (direct Alembic is not for production):

```bash
python -m pip install -r requirements-dev.txt
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The backend has additional local PostgreSQL helpers and test instructions in [`twiggy-backend/README.md`](twiggy-backend/README.md). Check the selected `DATABASE_URL` before running migrations or data import. The normal dataset importer can update existing rows; do not run it against a database unless that is the intended target.

## Environment variable names

This section lists names only. Put real values in the deployment provider’s secret/environment settings or a local ignored env file. Never put credentials in `NEXT_PUBLIC_*` variables or commit them.

### Frontend

| Name | Purpose |
| --- | --- |
| `API_PROXY_TARGET` | Server-side destination for the Next.js `/api/*` rewrite. Set this for separate frontend/backend deployment. |
| `NEXT_PUBLIC_API_URL` | Optional direct browser API base. Leave unset to use same-origin requests through the Next.js rewrite. |
| `NEXT_PUBLIC_USE_MOCK` | Development mock switch. Keep mocks disabled for production. |
| `NODE_ENV` | Standard Node/Next runtime environment. |
| `PORT` | Platform-provided web-service port used by `next start`. |

### Backend

The production settings validator requires these application settings to be configured consistently:

| Name | Purpose |
| --- | --- |
| `APP_ENV` | Selects production validation behavior. |
| `DATABASE_URL` | PostgreSQL connection used by the running application. |
| `JWT_SECRET` | Secret for Twiggy’s local account tokens; use a strong private value. |
| `FRONTEND_URL` | HTTPS frontend origin used by browser redirects and origin checks. |
| `PUBLIC_BASE_URL` | HTTPS public API base URL. |
| `MCP_AUTH_MODE` | Production MCP authentication mode; production startup requires Logto. |
| `MCP_OAUTH_RESOURCE` | Canonical HTTPS MCP resource/audience ending in `/mcp`. |
| `MCP_ALLOWED_HOSTS` | MCP host allowlist; include the deployed API hostname. |
| `MCP_ALLOWED_ORIGINS` | HTTPS origin allowlist for MCP browser clients. |
| `LOGTO_ISSUER` | Logto OIDC issuer used for access-token validation. |
| `LOGTO_JWKS_URI` | Trusted Logto signing-key endpoint. |
| `LOGTO_CLIENT_ID` | Twiggy account-linking OAuth client identifier. |
| `LOGTO_CLIENT_SECRET` | Twiggy account-linking confidential-client secret. |
| `LOGTO_REDIRECT_URI` | Exact HTTPS FastAPI account-link callback URL. |
| `LOGTO_LINK_SCOPES` | Account-linking OIDC scopes; must include `openid`. |

Other source-defined settings include:

- Database migrations: `ALEMBIC_DATABASE_URL` (optional override; Alembic uses it before `DATABASE_URL`).
- AI provider: `AI_PROVIDER`, `AI_MODEL`, `GEMINI_API_KEY`, `GROQ_API_KEY` (provide the key for the selected provider).
- Optional CORS additions: `CORS_ORIGINS`.
- Optional Supabase integration settings: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`. PostgreSQL access in the current backend uses `DATABASE_URL`.
- Optional rate, simulator, token lifetime and evaluation settings are listed in `twiggy-backend/.env.example`.

Render also supports runtime version settings such as `NODE_VERSION` and `PYTHON_VERSION`; these are platform settings, not application secrets. Pin a supported Node version and a maintained Python 3.11 patch compatible with the backend’s Dockerfile/runtime target.

## Deployment architecture

Use two Render Web Services connected to one private GitHub repository. Keep the repository private; the backend web service itself must have a public HTTPS route for the browser and external MCP clients. OAuth protects the MCP resource. A private-only backend service cannot receive ChatGPT MCP requests without an additional public ingress design.

### Frontend Render service

| Setting | Value |
| --- | --- |
| Runtime | Node |
| Root directory | Repository root |
| Build command | `npm ci && npm run build` |
| Start command | `npm start` |
| Health check | `/` |
| Required deployment configuration | `API_PROXY_TARGET` points to the backend HTTPS origin; `NEXT_PUBLIC_USE_MOCK` disables mocks |

Do not set `NEXT_PUBLIC_API_URL` when the intent is to use the Next.js proxy. The Next configuration falls back to a local backend address if `API_PROXY_TARGET` is missing, so configure it on the hosted frontend service.

### Backend Render service

| Setting | Value |
| --- | --- |
| Runtime | Python |
| Root directory | `twiggy-backend` |
| Build command | `pip install -r requirements.txt` |
| Pre-deploy command | None; do not configure automatic schema migrations |
| Start command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Liveness check | `/health` |
| Readiness check | `/ready` |

Use a managed PostgreSQL database such as Neon for `DATABASE_URL`. The connection must use the SQLAlchemy psycopg driver form expected by the project and TLS. If `ALEMBIC_DATABASE_URL` is provided, point it to the same database/schema that the application uses. A direct migration connection may be selected separately from a pooled runtime connection only when both target the intended same database.

FastAPI and the Docker image only start Uvicorn; neither applies migrations. Do not configure a Render pre-deploy migration command. The only approved production migration mechanism is `twiggy-backend/scripts/run_production_migrations.py`, and each migration execution requires explicit owner authorization. The script validates both database URLs, the expected Neon target, `sslmode=verify-full`, the pinned CA bundle, current migration state, and final schema. Never substitute a direct `alembic upgrade` command for this runner in production.

The production runtime requires `DATABASE_URL`, `PGSSLROOTCERT`, `TWIGGY_PGSSLROOTCERT_SHA256`, and `ORDER_SIMULATOR_ENABLED=false` in addition to the other application settings. Runtime startup validates the CA file and whole-bundle SHA-256 pin, creates a private protected snapshot, and directs new SQLAlchemy connections to that snapshot with `sslmode=verify-full` unchanged. The snapshot is removed at application shutdown. Keep the CA file and pin in the deployment environment’s protected configuration; do not place their values in source control.

When an owner has explicitly authorized a production migration, provision `DATABASE_URL`, `ALEMBIC_DATABASE_URL`, `PGSSLROOTCERT`, and `TWIGGY_PGSSLROOTCERT_SHA256` through the approved secret/configuration channel, then run the manual preflight:

```powershell
python scripts/run_production_migrations.py `
  --expected-host ep-morning-bread-bilsl59e-pooler.c-5.ap-southeast-1.aws.neon.tech `
  --expected-database neondb --expected-port 5432 --preflight-only
```

Only after reviewing a passing preflight and receiving explicit owner authorization for that execution, run the same command without `--preflight-only`. Do not place the migration command in the service start or pre-deploy command.

### Public URL alignment

The backend currently defaults to the MCP resource `https://api.twiggy.app/mcp`. The production validator requires the host in `MCP_OAUTH_RESOURCE` to match `PUBLIC_BASE_URL`; it also requires the `LOGTO_REDIRECT_URI` host to match `PUBLIC_BASE_URL`.

If `api.twiggy.app` is assigned to the backend service, use these corresponding non-secret settings:

- `PUBLIC_BASE_URL`: `https://api.twiggy.app`
- `MCP_OAUTH_RESOURCE`: `https://api.twiggy.app/mcp`
- `LOGTO_REDIRECT_URI`: `https://api.twiggy.app/api/auth/connections/chatgpt/callback`
- `MCP_ALLOWED_HOSTS`: include `api.twiggy.app`
- `FRONTEND_URL`: the chosen frontend HTTPS origin
- `MCP_ALLOWED_ORIGINS`: the exact approved HTTPS browser origins

The callback is handled by FastAPI in `app/api/account_connections.py`, not by a Next.js callback route. Register the exact deployed callback in Logto. If using a different API hostname, align the public base, resource identifier, allowlists, and Logto API-resource configuration rather than leaving mismatched defaults.

## Neon migrations and dataset seeding

1. Create/select the intended Neon project, branch, database, and role before configuring Render.
2. Set `DATABASE_URL` to the application database connection. Set `ALEMBIC_DATABASE_URL` only when an explicit migration connection is needed, and verify both target the intended database/schema.
3. Production migrations require explicit owner authorization and must use `twiggy-backend/scripts/run_production_migrations.py` with its target arguments and strict preflight. Direct Alembic commands are for local development or isolated testing only.
4. The restaurant dataset is not required for the FastAPI process to start, but an empty database will not have the sample restaurants and dishes. The local dataset is intentionally Git-ignored until redistribution rights are checked.
5. Dataset import is a separate, deliberate data operation. The staging-only importer is hardcoded to a local `twiggy_staging` database and is not a Neon seed command. Do not use the general upsert importer against a hosted database without verifying its target and intended overwrite behavior.

## Logto and ChatGPT MCP OAuth

The backend MCP endpoint uses Streamable HTTP at `/mcp`. Protected-resource metadata is exposed at `/.well-known/oauth-protected-resource/mcp`; the metadata identifies the configured Logto issuer and the supported Twiggy scopes.

The MCP API permissions used by tools are:

- `restaurants:read`
- `cart:read`
- `cart:write`
- `orders:preview`
- `orders:approve`
- `orders:place`
- `orders:track`
- `orders:cancel`

In production, the backend validates Logto access-token signature using trusted JWKS, issuer, audience/resource, expiry, and required tool scopes. Customer resolution uses the verified issuer and subject mapping. The MCP access-token validator has an explicit RS256/ES384 allowlist; it must not accept arbitrary JWT algorithms.

ChatGPT’s MCP OAuth client registration is separate from Twiggy’s account-linking confidential client. Dynamic client metadata/CIMD policy is configured at the authorization provider. `LOGTO_CLIENT_ID`, `LOGTO_CLIENT_SECRET`, and `LOGTO_REDIRECT_URI` are used for Twiggy’s signed-in customer account-linking flow; they are not ChatGPT’s client secret. The account-link callback validates state, nonce and the verified identity before linking the current Twiggy account.

Before enabling a hosted connection, verify the live Logto tenant’s API resource, exact scope permissions, dynamic-client policy, redirect URI and discovery metadata. Source configuration alone does not prove tenant settings or an external OAuth handshake are working.

## Verification

Frontend checks:

```bash
npm run typecheck
npm run build
```

Backend tests (use an isolated test database and test environment settings):

```bash
python -m pytest -q
```

Do not run orders or data-mutating smoke checks against production customer data. Verify hosted health, metadata, authentication challenges and read-only MCP operations before enabling any write-capable client actions.
