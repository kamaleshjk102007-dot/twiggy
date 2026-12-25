# Twiggy customer Logto account linking

Twiggy uses a dedicated confidential Logto Web application for its customer
account-linking ceremony. The ChatGPT Dynamic App remains a separate OAuth
client and continues to request the existing Twiggy MCP API resource/scopes.

## Backend environment

Set these values in the backend's deployment environment or local environment
file. Do not commit the client secret.

| Variable | Purpose |
| --- | --- |
| `LOGTO_CLIENT_ID` | Client ID of the dedicated Twiggy account-linking Web app. |
| `LOGTO_CLIENT_SECRET` | Secret for that confidential Web app. |
| `LOGTO_REDIRECT_URI` | The exact callback URL registered in Logto. Its path is `/api/auth/connections/chatgpt/callback`; use the actual API origin for each environment. |
| `LOGTO_ISSUER` | Existing Logto issuer, `https://c9neye.logto.app/oidc`. |
| `LOGTO_JWKS_URI` | Existing Logto JWKS URI, `https://c9neye.logto.app/oidc/jwks`. |
| `LOGTO_LINK_SCOPES` | Space-separated OIDC scopes. Keep this at `openid` unless the linking flow has a documented need for another scope. Do not add `email` for account matching. |
| `JWT_SECRET` | Existing Twiggy signing secret; in production it must be strong and is used with domain separation to encrypt the short-lived PKCE verifier at rest. |
| `FRONTEND_URL` | Existing Twiggy frontend origin used for the post-callback return. |

`LOGTO_REDIRECT_URI` must be the same exact URI in the environment and in the
Logto console. Do not use a wildcard. This code does not supply a guessed host.
In local Next.js development, `/api/*` is proxied by Next, so the browser-visible
frontend origin with this callback path can be registered. For production, the
frontend API client calls the configured API origin directly, so register the
callback on that API origin. Keep the callback host aligned with the browser
origin that receives the start cookie. Keep the frontend and API on the same
site so the `SameSite=Lax` temporary cookie is sent during the browser flow.
Cookies use `Secure` whenever the configured callback URI is HTTPS.

## Logto console

1. Create or select a **confidential Web application** for Twiggy account linking.
   Keep it separate from the ChatGPT Dynamic App.
2. Enable the Authorization Code grant and PKCE with the `S256` challenge
   method. The backend also checks Logto discovery for `S256` before starting.
3. Register the exact value configured as `LOGTO_REDIRECT_URI` as an allowed
   redirect URI. The callback path is
   `/api/auth/connections/chatgpt/callback`; use the browser-visible callback
   origin for that environment.
4. Configure `client_secret_basic` for token endpoint authentication and put
   the issued client ID and secret in the backend environment variables above.
5. Permit the `openid` scope. The linking flow does not use email to associate
   accounts and does not need the `email` scope.

## Customer flow

The customer starts while authenticated to Twiggy. The backend records a
single-use, ten-minute transaction bound to that Twiggy user, sets an HttpOnly
SameSite=Lax cookie, and redirects the browser to Logto using state, nonce, and
PKCE S256. The callback validates the code exchange and ID token, then returns
to the profile page with a short-lived HttpOnly completion cookie. A final
bearer-authenticated, origin-checked request must come from the same Twiggy user
who started the flow before the identity link is written.

Disconnect requires the customer's current Twiggy password. No identity is
linked by email, and disconnect does not delete the customer's Twiggy account.

## Migration

The new revision is `b19c0f82d4a6`, after `e12f4a8c9d71`. It creates the
short-lived OAuth transaction table. It is not applied automatically by the
application. Point **both** Alembic and application URLs at the isolated
staging database before running it; never use the existing `twiggy` database
for this migration.
