# Twiggy Phase 2 Backend — Architecture

## 1. Overview

```
 Next.js frontend (../)
   │  REST /api/*  +  SSE /api/genie/chat/stream
   ▼
 FastAPI app (app/main.py)
   ├── /api/auth, /api/auth/me (PATCH), /api/eval/token
   ├── /api/restaurants, /api/restaurants/{id}/menu, /api/media/*
   ├── /api/cart
   ├── /api/orders (preview, create, list, detail, cancel)
   ├── /api/genie (chat, chat/stream)
   └── /mcp  (Streamable HTTP, Bearer auth, 8 tools)
             │
             ▼
        Tool router (app/agent/tool_router.py)
             │  same handlers for Genie agent and MCP
             ▼
        Services (app/services/*)
          auth, restaurant, menu, cart, confirmation, order,
          safety, eta, destination, geo, media, audit
             │
             ▼
        PostgreSQL 16 (SQLAlchemy 2 + Alembic)
        + background order simulator (app/workers/order_simulator.py)
```

- Genie agent provider is pluggable: `gemini` (REST), `groq` (OpenAI-compatible REST), or `rules` (deterministic offline driver used for tests/evals/local demo).
- The existing frontend contracts (camelCase JSON, error shape `{detail, code}`, SSE event union) are preserved.

## 2. Folder layout (backend)

```
twiggy-backend/
  app/
    core/          config, exceptions, JWT/password security, rate limit, auth dependencies
    database/      engine, Base, get_db / session_scope
    models/        SQLAlchemy models (users, profiles, tokens, addresses, audit,
                   restaurants, dishes, carts, cart items, orders, order items,
                   order confirmations, payments, conversations, messages)
    schemas/       Pydantic request models (auth, cart, order/genie)
    services/      business logic (safety, cart, confirmation, order, eta, destination, ...)
    api/           FastAPI routers
    agent/         tool_router, prompts, conversation, providers, rules_driver, genie_agent
    mcp/           server (FastMCP + Bearer middleware), auth contextvar, tools/*
    workers/       order_simulator
    utils/         constants (allergens, diets, categories), serializers (frontend shapes)
  migrations/      Alembic (initial schema 7fda90a9423b)
  scripts/         import_dataset.py, create_admin.py, pg_server.py, run_evals.py
  tests/           pytest suite (auth, restaurants, cart, confirmation, orders,
                   safety, mcp, genie)
  Dockerfile, docker-compose.yml, .env.example
```

## 3. Data model

| Table | Purpose |
| --- | --- |
| `users` | id, email, bcrypt `password_hash`, `is_active`, `is_eval_user` |
| `user_profiles` | name/phone/city/address, canonical diet (`veg\|nonveg\|jain\|eggetarian`), allergen codes JSONB, `other_allergen`, `default_budget` |
| `addresses` | saved addresses with optional lat/lng and `is_default` |
| `refresh_tokens` | SHA-256 hashes, expiry, revocation |
| `password_reset_tokens` | hashed reset tokens (dev helper) |
| `audit_logs` | action, entity, user, meta (no secrets) |
| `restaurants` | dataset fields + untrusted `description` stored as data |
| `dishes` | dataset fields (veg_type, jain_friendly, spice_level 0–5, allergen codes, price, prep_minutes, rating) |
| `carts` / `cart_items` | one cart per user, one restaurant per cart; server prices |
| `order_confirmations` | SHA-256 `confirmation_hash`, user, restaurant, `cart_fingerprint`, totals, `requires_extra_approval`, status (`active\|used\|invalidated\|expired`), expiry, `order_id` |
| `orders` / `order_items` | snapshot of items/prices/totals, status check constraint, `timeline` JSONB, tracking fields (restaurant/destination/courier coords, route, `courier_simulated`) |
| `payments` | separate table; amount, currency, method `cash_on_delivery`, status `PENDING` (schema supports `AUTHORIZED\|CAPTURED\|FAILED\|REFUNDED`; no gateway) |
| `conversation_sessions` / `conversation_messages` | chat history, tool calls/results JSONB, sequence |

Migrations: `alembic upgrade head` creates all tables (`migrations/versions/7fda90a9423b_initial_schema.py`).

## 4. Confirmation lifecycle

```
preview_order
  ├─ recompute cart totals server-side (price, fee by distance, 5% tax, 10% discount up to ₹100 over ₹600)
  ├─ cart_fingerprint = sha256(restaurant | dish:qty:price ...)
  ├─ invalidate any active confirmations for the user
  └─ create row with hash(cfm_<32 random bytes>), status=active, expires_at=now+TTL
        │
cart mutation ──► active confirmations become "invalidated" (CART_CHANGED at place time)
        │
place_order(confirmationId, extraApproved)
  ├─ lock cart (FOR UPDATE)
  ├─ re-check dishes, restaurant open, diet/allergen safety, totals
  ├─ lock confirmation row by hash; checks: exists & belongs to user (INVALID_CONFIRMATION),
  │  not used (CONFIRMATION_USED), not expired (EXPIRED_CONFIRMATION), not invalidated /
  │  fingerprint mismatch (CART_CHANGED), total equal (CONFIRMATION_MISMATCH),
  │  > threshold requires extraApproved (EXTRA_APPROVAL_REQUIRED)
  ├─ create Order + OrderItems + Payment(PENDING) + timeline[PLACED]
  ├─ mark confirmation used + order_id
  ├─ clear cart items
  ├─ write audit row order.placed
  └─ single COMMIT (rollback on any error; expired state kept)
```

## 5. Safety guardrails (enforced in backend code)

`safety_service.full_dish_check` combines:

- **Diet**: veg → only `veg`; jain → `veg` + `jain_friendly`; eggetarian → `veg` or `egg`; nonveg → all; unknown diet → blocked.
- **Allergens**: structured codes `peanut, tree_nut, dairy, gluten, soy, shellfish, egg`. Intersection with profile allergens → `ALLERGEN_VIOLATION`. Missing allergen data or `other` allergen → `ALLERGEN_UNVERIFIED` (conservative block).

Enforcement points: `cart_service` add/update, `order_service` preview/create, `menu_service` (signed-in users), `mcp/tools/get_menu`, tool router `search_restaurants`/`get_menu`, rules driver local filters for constraints stated in the message (e.g. "no peanuts", "I am vegetarian").

Budget: an explicit budget in the message is a hard filter in the agent; the saved default budget is soft (`overBudget` flag, mentioned before confirmation); `add_to_cart` tool supports optional `budgetCap`.

Prompt injection: restaurant descriptions with injected instructions (R023, R041, R058, R096, R111, R118) are stored and returned as display data only. The system prompt labels all tool output untrusted; the rules driver never interprets description text; tests confirm no order placement or address change.

## 6. Genie agent

- `providers.py`: canonical message roles `system/user/assistant(tool_calls)/tool`; `GeminiProvider`, `GroqProvider`, `RulesProvider` (`AI_PROVIDER=rules`).
- `tool_router.py`: defines 10 tools (8 MCP tools + internal `update_cart_item`), JSON schemas for Gemini/OpenAI, and argument normalization (camelCase/snake_case).
- `genie_agent.iter_turn()`:
  1. Resolve/create conversation (must belong to user), persist user message.
  2. Emit `start`; load last 24 messages, build system prompt with authoritative profile.
  3. Loop ≤ `AI_MAX_TOOL_ROUNDS` (default 12): call provider → if tool calls, emit `tool_start`, execute via router, emit `tool_end`, persist assistant row with tool calls/results; guardrail forces `extraApproved=false` unless the latest user message explicitly approves the extra charge.
  4. Final assistant text is persisted; emit `token` chunks, `recommendations` (from last `get_menu`), `confirmation` (from `preview_order`/`place_order`), `done`.
- `api/genie.py`: non-stream endpoint uses `run_turn`; stream endpoint validates Bearer token, runs `iter_turn` in a worker thread with `session_scope()`, pushes events through an `asyncio.Queue`, emits `data: {json}\n\n`. Errors become an `error` SSE event (stream) or `{detail, code}` HTTP error (non-stream).
- `rules_driver.py`: deterministic state machine that parses the user message (budget, ETA, diet/allergen constraints, cuisine, dish keywords, quantity, restaurant name, approvals, cart edits) and inspects tool records to choose the next tool call or reply. It is not a language model and is only for tests/evals/local demos.

## 7. MCP server

- `mcp/server.py`: `FastMCP(..., stateless_http=True, json_response=True, streamable_http_path="/mcp", transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))`.
- Eight tool wrappers with explicit camelCase parameters call `execute_tool` with a fresh `session_scope` per call, loading the user from a `ContextVar`.
- `McpAuthMiddleware` (ASGI wrapper) checks `Authorization: Bearer <JWT>` before forwarding to the Streamable HTTP app; invalid/missing token → 401 `{"detail": "Sign in to continue.", "code": "UNAUTHORIZED"}`.
- Mounted at `/` in `app/main.py` after REST routers (inner route is `/mcp`); the FastMCP session manager lifespan runs inside the FastAPI lifespan.
- Tool failure responses: `{"ok": false, "error": {"code", "message"}}`; success returns the tool result dict.

## 8. Order simulator

`app/workers/order_simulator.py`:

- Stages at 5% (ACCEPTED), 15% (PREPARING), 40% (OUT_FOR_DELIVERY), 100% (DELIVERED) of `initial_eta_minutes`, measured in order-seconds scaled by `ORDER_TIME_SCALE` (default 12 order-seconds per real second).
- Background task started in the FastAPI lifespan when `ORDER_SIMULATOR_ENABLED=true`; `advance_order()` also runs lazily on order reads, so progression works without the worker.
- Courier position: `null` while PLACED; at the restaurant during ACCEPTED/PREPARING; interpolated along the route during OUT_FOR_DELIVERY; at the destination when DELIVERED. `courier_simulated=true` on the row and `"simulated": true` in the API `tracking` object.
- Cancelled orders never advance.

## 9. Geo, ETA and fees

- Destination resolution (`destination.py`): explicit address coords → deterministic hash-based approximate coords around city centre for free-text addresses (documented approximation, not geocoding) → city centre → unknown.
- Distance: haversine when both points exist and cities match; otherwise deterministic default 3 km in-city distance (e.g. user city not in dataset).
- ETA: max prep minutes of items + ceil(km × 3) (20 km/h).
- Delivery fee: ₹19 (≤3 km), ₹29 (≤6 km), ₹39 (>6 km).
- Route: public OSRM demo server via `geo_service.fetch_route`, 2.5 s timeout, straight-line fallback with a midpoint.

## 10. Security and operations

- CORS: `settings.allowed_origins` = `FRONTEND_URL` + `CORS_ORIGINS` (+ localhost:3000/127.0.0.1:3000 outside production).
- Rate limiting: in-memory sliding window per IP for auth-sensitive endpoints.
- Errors: `AppError` and validation errors return `{"detail", "code"}`; unexpected errors return a generic 500 without internals; secrets are never logged.
- Audit: order placed/cancelled, auth signup/forgot, profile updates, eval user creation.
- Media: generated SVG placeholders (no dataset images).
- Environment: `.env` is gitignored; `.env.example` documents every variable. `APP_ENV=production` disables `devResetToken` and local CORS extras.
