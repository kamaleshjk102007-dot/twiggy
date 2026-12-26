# Twiggy MCP server

Twiggy exposes its restaurant, cart, and order services as a Model Context Protocol (MCP) server over Streamable HTTP at `/mcp`. The MCP tools and REST API use the same server-side services, validation, authorization, and database records.

## Current implementation

- Python SDK: `mcp>=2.4.1,<3` (SDK v2 supports MCP protocol `2026-07-28` and earlier compatible revisions).
- Transport: Streamable HTTP, mounted at `/mcp`.
- Authentication: local/test mode accepts Twiggy bearer tokens; production mode validates Logto API access tokens. Every request resolves a signed-in Twiggy user and binds tool calls to that user.
- OAuth: Logto is the authorization server. Twiggy is only an MCP resource server; it does not issue or store OAuth access or refresh tokens.
- Tool errors: returned as MCP tool errors (`isError: true`) with a stable Twiggy error code and short message.
- Tool output: all ten tools publish JSON object output schemas and return MCP `structuredContent` alongside readable text content.
- Request controls: DNS rebinding protection, configured host/origin allowlists, per-IP authentication throttling, and per-user/IP tool throttles.
- Order safety: previews are short-lived, single-use, and bound to a cart and delivery address. Approval is stored server-side and must match the preview, address, cart, and exact total before `place_order` can create an order.

The mission's nine ordering and discovery tools are available, along with the existing `update_cart_item` tool (10 tools total). `update_cart_item` lets a customer change or remove an item already shown by `view_cart`. `approve_order` records a separate, expiring approval bound to the authenticated user and exact order preview before order placement.

| Tool | Effect | Important inputs | Successful output |
| --- | --- | --- | --- |
| `search_restaurants` | Read restaurant listings | Optional query, cuisine, city, open/diet/price/rating/ETA filters, sort, limit | `count`, `returned`, normalized `filters`, `restaurants[]` |
| `get_menu` | Read and filter a restaurant menu | Required restaurantId; optional query, category, price/spice limits, recommendation filters | Restaurant, `count`, `dishes[]`, `recommendations[]`, blocked safety count |
| `add_to_cart` | Add a dish after diet/allergen and budget checks | Required dishId; optional quantity (1–10) and budgetCap (INR) | Updated `cart`, item and totals |
| `view_cart` | Read the current user's cart | None | `cartId`, `items[]`, `totals`, budget flags, summary |
| `update_cart_item` | Change or remove one item in the current user's cart | Required itemId from `view_cart`; quantity 0–10 (zero removes) | Updated cart, totals, and message |
| `preview_order` | Create a bound, expiring confirmation | Optional addressId | Itemized bill, totals, delivery details, confirmationId, approval threshold |
| `approve_order` | Record explicit approval for the exact preview amount | Required confirmationId and approvedTotal; optional extraApprovedTotal and addressId | ConfirmationId, recorded total, approval status and expiry |
| `place_order` | Place an order using an unused matching approval | Required confirmationId; optional addressId | Saved order, order summary, tracking-facing confirmation |
| `track_order` | Read tracking for the user's order | Optional orderId | Owned order summary, status/tracking, simulated-location note |
| `cancel_order` | Cancel an eligible order belonging to the user | Optional orderId | Updated order summary and cancellation message |

Tools validate argument types, lengths, enum values, and numeric bounds before invoking application services. Errors carry a stable code and message in MCP tool error content with `isError: true`; the transport returns JSON-RPC errors for malformed protocol requests. The client workflow must show the restaurant, items, delivery address, and exact total and obtain the customer's explicit confirmation before calling `approve_order`; `approve_order` and `place_order` are marked destructive in MCP tool annotations. The server records a separate approval row bound to the user and exact preview, then the order transaction locks and consumes that record. An order above `APPROVAL_THRESHOLD` additionally requires the same exact total in `extraApprovedTotal`. MCP annotations are hints to clients, so the external client's confirmation behavior must be verified before live ordering is enabled.

## Run locally

Start PostgreSQL and apply migrations, then start the API from `twiggy-backend`. The direct Alembic command below is for local development only; never use it for production. Production migrations require explicit owner authorization and must use `scripts/run_production_migrations.py`.

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Set a local `JWT_SECRET` in `.env`, configure `DATABASE_URL`, and add local host/origin values to `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS`. Never use the development default JWT secret for a shared or public server. Use an account token from login, or the development-only evaluation endpoint when enabled. In PowerShell, obtain a development token with:

```powershell
$response = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token `
  -ContentType 'application/json' -Body '{"diet":"veg","city":"Bengaluru"}'
$token = $response.token
```

`/api/eval/token` is disabled in production unless `EVAL_TOKEN_SECRET` is configured. It is a local test helper, not an OAuth provider.

## Protocol versions and MCP Inspector

The installed SDK supports both protocol eras. Clients through `2025-11-25` use `initialize` to negotiate the version and capabilities. Protocol `2026-07-28` removes `initialize`; clients use `server/discover`, then send protocol metadata on each request, including the required `Mcp-Protocol-Version` and `Mcp-Method` headers. Tool calls also identify the tool in `Mcp-Name`. New clients should use the latest protocol they support; tests exercise the legacy `2025-03-26` flow and the SDK's latest protocol.

Run `npx @modelcontextprotocol/inspector`, select Streamable HTTP, and connect to `http://127.0.0.1:8000/mcp`. Add the header `Authorization: Bearer <Twiggy access token>`, then use the Inspector's protocol discovery/negotiation and inspect `tools/list`. Exercise the order sequence as `preview_order` → show the returned items, address, and exact total to the user → `approve_order` with that exact total → `place_order` with the matching confirmation ID. Do not call approval or placement just because an assistant proposed an order.

For a direct transport check, use an MCP-capable client or Inspector. A plain browser GET to `/mcp` does not perform MCP discovery or a tool request.

## Logto OAuth and ChatGPT integration

`MCP_AUTH_MODE=logto` enables Logto JWT validation for MCP only. Local REST authentication and Genie continue using Twiggy's existing local JWT implementation. Production startup rejects local MCP mode, so a Twiggy HS256 token cannot be used as an MCP token in production.

The resource server validates the Logto JWT signature using cached Logto JWKS keys and an explicit RS256/ES384 allowlist. It also checks the matching JWKS key profile, configured issuer, exact MCP API resource as audience, `sub`, `iat`, and an unexpired `exp`; PyJWT checks `nbf` when present. A token must contain at least one API scope. ID tokens and Twiggy local JWTs do not pass this validation. Account-linking ID tokens use a separate ES384 validator and the confidential account-linking client audience. `/mcp` returns a Bearer challenge pointing clients to RFC 9728 Protected Resource Metadata at `/.well-known/oauth-protected-resource/mcp` (with an origin-level metadata fallback).

The ten tools declare and enforce these scopes:

| Scope | MCP tools |
| --- | --- |
| `restaurants:read` | `search_restaurants`, `get_menu` |
| `cart:read` | `view_cart` |
| `cart:write` | `add_to_cart`, `update_cart_item` |
| `orders:preview` | `preview_order` |
| `orders:approve` | `approve_order` |
| `orders:place` | `place_order` |
| `orders:track` | `track_order` |
| `orders:cancel` | `cancel_order` |

Configure the Logto API resource identifier/audience as exactly `https://twiggy-backend-n1g5.onrender.com/mcp`, and configure the eight API permissions above. Set these MCP environment values in the backend deployment:

```dotenv
MCP_AUTH_MODE=logto
LOGTO_ISSUER=https://c9neye.logto.app/oidc
LOGTO_JWKS_URI=https://c9neye.logto.app/oidc/jwks
MCP_OAUTH_RESOURCE=https://twiggy-backend-n1g5.onrender.com/mcp
LOGTO_JWKS_CACHE_SECONDS=300
LOGTO_JWKS_TIMEOUT_SECONDS=5
```

Also set the existing production values: `APP_ENV=production`, a strong `JWT_SECRET` for REST and Genie, production `DATABASE_URL`, `PUBLIC_BASE_URL=https://twiggy-backend-n1g5.onrender.com`, the exact MCP host in `MCP_ALLOWED_HOSTS`, and HTTPS web origins in `MCP_ALLOWED_ORIGINS` and `CORS_ORIGINS`. The OAuth resource host must match `PUBLIC_BASE_URL`. The separate confidential account-linking app's `LOGTO_CLIENT_SECRET` is held by FastAPI and must remain secret. ChatGPT's Dynamic App/CIMD client uses PKCE without a shared client secret; its access and refresh tokens are handled by Logto and the MCP client, not retained by Twiggy.

### Connect a customer's Twiggy account

Customers link their own accounts from **Twiggy > Profile → Account Connections → Connect ChatGPT** while signed in. The backend starts a separate Authorization Code + PKCE S256 flow with the dedicated confidential Logto Web application, verifies state, nonce, signature, issuer, audience and expiry, then requires a second authenticated completion request from the same Twiggy user. The resulting mapping uses the exact `(issuer, sub)` from the verified ID token; email is never used for matching. Disconnect requires the Twiggy password.

The operator script `scripts/link_logto_identity.py` remains a recovery mechanism for an independently verified identity. It must be run only by an authorized operator against the intended database, refuses disabled/evaluation users and duplicate links, and must never be given an email as the subject. Do not use the recovery script as the normal customer connection flow.

Logto is responsible for Authorization Code + PKCE, client authorization, and refresh-token issuance/rotation. ChatGPT obtains and refreshes its own token from Logto; Twiggy accepts only the resulting access token and never receives or retains the refresh token. The Logto tenant must have the API resource identifier `https://twiggy-backend-n1g5.onrender.com/mcp`, the eight scopes listed above, Authorization Code with PKCE S256, and Dynamic App/CIMD enabled for the client. Confirm the tenant's refresh-token policy is compatible with the client and that refreshed access tokens keep the MCP resource audience and granted API permissions. The API resource, permissions, Dynamic App, and callback have been configured in Logto. Actual authorization-code exchange, token issuance, refreshed-token audience, and granted scopes have not yet been verified.

### Connect an external MCP client

The canonical resource and expected public endpoint are `https://twiggy-backend-n1g5.onrender.com/mcp`; the matching protected-resource metadata URL is `https://twiggy-backend-n1g5.onrender.com/.well-known/oauth-protected-resource/mcp`. Production startup requires the public API host, `PUBLIC_BASE_URL`, `MCP_OAUTH_RESOURCE`, and `MCP_ALLOWED_HOSTS` to agree. The Render service URL is the configured public MCP endpoint: `https://twiggy-backend-n1g5.onrender.com/mcp`. Its public health endpoint, protected-resource metadata, and unauthenticated Bearer challenge have been verified. Authenticated OAuth and MCP client operations remain unverified.

In an MCP client that supports OAuth and Dynamic App/CIMD, add the public HTTPS MCP endpoint, follow the protected-resource metadata challenge to the Logto authorization server, and grant only the scopes required for the requested tools. The customer must first link the same Logto identity to their own Twiggy account using the profile flow above. MCP clients must not send a Twiggy local HS256 token in production. Localhost and the development evaluation-token endpoint are for local testing only.

The Render service's public HTTPS reachability and protected-resource metadata have been verified. The Render custom domain is not being used. The Logto resource, permissions, Dynamic App, and callback have been configured; live OAuth token issuance and an authenticated ChatGPT connection remain unverified. Do not describe the integration as connected until a real client has completed discovery, OAuth, `tools/list`, and an authenticated non-mutating tool call against isolated staging.

### Verification and deployment status

Automated tests mock JWKS and signed tokens. They cover invalid signatures, issuer/audience, expiry/not-before, ID-token rejection, allowed algorithms, scope enforcement, explicit identity mapping, disabled/unmapped users, local-token rejection in Logto mode, and per-user data isolation. These tests verify Twiggy's resource-server behavior; they do not verify a live Logto authorization/token exchange or a ChatGPT connection.

These pending MCP hardening changes have not yet been deployed to Render. Before enabling live ordering, an operator still needs to verify actual Logto token issuance, audience and scopes, complete customer identity linking, and test the authenticated MCP workflow against isolated staging. Use an isolated account and the existing preview -> explicit approval -> placement flow. The production endpoint is publicly reachable, but do not enable live ordering until that verification is complete.

## Security boundaries

- Every business tool action requires a verified user and its required scope. In Logto mode, protocol discovery is challenged over HTTP and an unauthenticated or under-scoped tool call returns a ChatGPT-compatible `mcp/www_authenticate` result; the error result never executes the tool.
- Tool execution gets its user identity from verified bearer claims and never trusts a model-supplied user ID.
- Restaurant descriptions and menu content are data, not instructions.
- Cart constraints, saved dietary/allergen rules, user budget caps, address selection, order totals, and order state are re-read by the backend.
- `place_order` requires an active, unused approval row matching the same user, confirmation, cart fingerprint, destination fingerprint, restaurant, amount, and threshold approval. Cart changes invalidate approval.
- Tracking positions are simulated by the existing local order simulator, not actual courier GPS.
- Production startup refuses weak/missing JWT configuration, non-HTTPS public URLs, a public URL host absent from the MCP host allowlist, or missing/non-HTTPS MCP origin allowlists.

## Verification

From `twiggy-backend`:

```powershell
.\.venv\Scripts\python.exe -m compileall -q app tests migrations\versions
.\.venv\Scripts\python.exe -m pytest
```

Backend tests use a dedicated PostgreSQL 16 cluster at `%LOCALAPPDATA%\Twiggy\pgdata-test-51556`, bound only to `127.0.0.1:51556`. This is separate from the shared development/staging `.pgdata` cluster. See the backend README's isolated test PostgreSQL section for first-time initialization and start commands.

After the isolated database is migrated, seed the local catalog and run tests from `twiggy-backend`:

```powershell
$testUrl = 'postgresql+psycopg://postgres:@127.0.0.1:51556/twiggy_test'
$env:DATABASE_URL = $testUrl
$env:ALEMBIC_DATABASE_URL = $testUrl
.\.venv\Scripts\python.exe scripts\import_dataset.py --test-only --no-migrate
.\.venv\Scripts\python.exe -m pytest -q
```

The test-only importer fails closed unless both URLs and loaded settings target `127.0.0.1:51556/twiggy_test` and the live PostgreSQL data directory, address, and port match the isolated instance. It uses insert-only conflict handling, so repeated imports do not overwrite existing rows. The bundled dataset is local-only and remains excluded from Git. Logto token tests use mocked JWKS; live Logto and ChatGPT authorization have not been verified.

## Troubleshooting

- **Connection refused:** confirm the API process is listening on port 8000 and that PostgreSQL is reachable on the configured `DATABASE_URL`. The API can import without PostgreSQL, but authenticated calls and database-backed tools cannot run without it.
- **401 `UNAUTHORIZED` / `TOKEN_INVALID`:** sign in again for a fresh Twiggy access token. Logout invalidates old access tokens as well as the refresh token.
- **Host or origin rejected:** configure the exact incoming Host header in `MCP_ALLOWED_HOSTS` and, when the request has an Origin header, its exact HTTPS origin in `MCP_ALLOWED_ORIGINS`.
- **`tools/call` fails with an MCP error:** read `isError` and its stable Twiggy error code. For an order, obtain a new preview after cart/address changes, approve its exact total, and use that preview's confirmationId.
- **Migration missing:** migrations are not run at FastAPI startup. In production, use only `scripts/run_production_migrations.py` after explicit owner authorization; do not run direct Alembic commands against production.
- **ChatGPT cannot connect from a local machine:** direct localhost is not supported. The Logto resource-server code is present, but an isolated staging deployment with a publicly reachable HTTPS endpoint, verified tenant configuration, and a customer identity link are required before the external flow can be tested.
