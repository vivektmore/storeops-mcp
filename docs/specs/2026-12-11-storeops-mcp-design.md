# Swanvik Store Ops MCP: design

- Date: 2026-12-11
- Status: Accepted
- *Swanvik Home & Kitchen* is a fictional store used as the reference business; all data is synthetic.

## 1. Purpose

An MCP server that lets a support agent's AI assistant (Claude Code, Claude Desktop or any MCP client) look up customers, track orders, process returns and cancel orders for an online home & kitchen store, with write access that is scoped, previewed, confirmed and audited.

**Scenario:** a Swanvik support agent works through customer tickets with an AI assistant connected to this server. Example ticket: *"Order SHK-1042 arrived with a cracked kettle, I want my money back."*

## 2. Goals and non-goals

**Goals**
- 8 MCP tools for support work (§5), split into `read` and `write` scopes
- Safe writes: scopes, input validation, preview → confirm for destructive actions, idempotent writes, append-only audit log, rate limiting on HTTP
- `docker compose up` works from a fresh clone; CI runs lint, types, tests (coverage ≥ 80%) and an image build; deployed on Azure Container Apps

**Non-goals** (listed in the README under "Possible next steps")
- OAuth 2.1 / claude.ai or ChatGPT web connectors (see ADR 0001)
- Real payments: refunds are recorded, not paid
- Stock management tools (restock, price changes): stock changes only as a side effect of returns and cancellations
- A UI, customer-facing chatbot, emails to customers, multi-tenancy

**Design rules**
- No data change without a preview and a separate confirm
- Synthetic data only; nothing that resembles real people or brands
- Keep it small: flat modules, plain functions, no DI framework, no repository interfaces, Postgres as the only datastore
- The README only describes what the code does

## 3. Constraints

- Python 3.12, uv, official MCP Python SDK (FastMCP), Postgres, SQLAlchemy 2.0, Alembic, pytest + Testcontainers, ruff, mypy --strict
- No LLM calls in this repo (the MCP client brings the model)
- Low running cost: Container Apps scale to zero, images on GHCR, no managed database
- Cross-platform commands: `uv run …` and `docker compose …` (no Makefile)
- Fictional data only: Faker people with a fixed seed, `example.com` emails, `555-01xx` phones

## 4. Approaches considered

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| **A** | **stdio locally + Streamable HTTP on Azure with bearer API keys mapped to scopes** | Small and testable; HTTP clients must send a header (Claude Code, MCP Inspector), so claude.ai web connectors (OAuth) are not supported | **Chosen** |
| B | As A, but OAuth 2.1 via Entra ID on HTTP | Spec-compliant, works as a claude.ai/ChatGPT connector; much more auth surface to build and test | Next step, see ADR 0001 |
| C | HTTP only | One code path, but local use needs a proxy instead of a plain "add to MCP config" setup | Rejected |

## 5. Tools

All tools are thin: parse input (Pydantic) → check scope → call business function → write audit row → return a small Pydantic result. Results never include raw DB rows or internal errors.

| Scope | Tool | Input | Returns |
|---|---|---|---|
| read | `find_customer` | `query` (email, name or order number), `limit` ≤ 10, `offset` | Matches: id, name, masked email, order count |
| read | `get_customer` | `customer_id` | Profile (full email and phone, needed to verify identity on a ticket) + 5 most recent orders (number, date, status, total) |
| read | `get_order` | `order_number` | Items (with returnable qty and reason if not returnable), status, dates, carrier + tracking, notes, past returns |
| read | `check_stock` | `sku` or `query` | Product, price, stock qty (≤ 10 results) |
| write | `add_order_note` | `order_number`, `body` (≤ 1000 chars), `idempotency_key` | Note id; same key → same note, no duplicate |
| write | `create_return` | `order_number`, `items: [{sku, quantity}]`, `reason` | **Preview only**: refund amount, items, restock yes/no, `confirmation_token`, expiry |
| write | `cancel_order` | `order_number`, `reason` | **Preview only**: refund amount, items restocked, `confirmation_token`, expiry |
| write | `confirm_action` | `confirmation_token` | Executes the previewed action; returns return/cancellation id |

The arguments of a destructive action are stored server-side at preview time, so the model cannot change them between preview and `confirm_action`.

Tool descriptions are written for the model and reviewed like prompts. They tell the model to show the preview to the human and only call `confirm_action` after the human agrees. Note bodies are returned as data fields, never as instructions (prompt-injection hygiene).

## 6. Business rules (pure functions in `policy.py`)

- Money is integer cents. Order numbers look like `SHK-1001`.
- **Return eligibility:** order status is `delivered`; within `RETURN_WINDOW_DAYS` (default 30) of delivery; quantity ≤ ordered − already returned.
- **Reasons:** `damaged`, `wrong_item`, `not_as_described`, `changed_mind`. Category `cutlery` is non-returnable for `changed_mind` only; the other reasons are accepted for any category within the window.
- **Refund:** unit price × quantity of returned items. Shipping is not modelled.
- **Restock:** `changed_mind` and `wrong_item` → back into stock; `damaged` and `not_as_described` → written off (not restocked).
- **Cancel:** only when status is `placed`; full refund of order total; all items restocked.
- Rules are re-checked at confirm time inside the transaction (state may have changed since the preview).

## 7. Data model (Postgres)

| Table | Key columns |
|---|---|
| `customers` | id, email (unique), full_name, phone, created_at |
| `products` | id, sku (unique), name, category (enum), price_cents, stock_qty (check ≥ 0) |
| `orders` | id, number (unique), customer_id, status (`placed`/`shipped`/`delivered`/`cancelled`), placed_at, shipped_at, delivered_at, carrier, tracking_number, total_cents |
| `order_items` | id, order_id, product_id, quantity, unit_price_cents, returned_qty |
| `returns` / `return_items` | return: id, order_id, reason, refund_cents, restocked, actor, created_at; items: return_id, order_item_id, quantity |
| `cancellations` | id, order_id, reason, refund_cents, actor, created_at |
| `order_notes` | id, order_id, body, actor, idempotency_key (unique per actor), created_at |
| `pending_actions` | token (random, 32 bytes, urlsafe), action, args (jsonb), actor, expires_at, consumed_at, result (jsonb) |
| `api_keys` | id, name, key_hash (sha256), scopes, created_at, revoked_at |
| `audit_log` | id, at, request_id, actor, transport, tool, args (jsonb, emails/phones masked), outcome (`ok`/`preview`/`denied`/`error`), detail |

**Confirmation tokens:** single-use, bound to the actor, expire after `CONFIRM_TOKEN_TTL_SECONDS` (default 300). Confirming an already-consumed token by the same actor returns the stored result (so a retry is safe); another actor or an expired token gets a clear error. The token is the idempotency key for destructive actions; only `add_order_note` takes an explicit `idempotency_key`.

**Least privilege (DB roles, created by migration):**
- `storeops_read`: SELECT on business tables; INSERT on `audit_log`
- `storeops_write`: plus INSERT/UPDATE on the tables write tools touch
- Neither role can UPDATE or DELETE `audit_log` → append-only enforced by Postgres, tested
- Migrations run as the owner role in a separate step

The app holds two engines (`DATABASE_URL_READ`, `DATABASE_URL_WRITE`); read tools use the read engine. One transaction per tool call.

## 8. Transports and auth (ADR 0001)

- One FastMCP server, tools defined once. Entry point: `storeops serve --transport stdio|http`.
- **stdio:** no auth (one local user). Actor = `STDIO_ACTOR`, scopes = `STDIO_SCOPES` (default `read,write`).
- **HTTP (Streamable HTTP):** `Authorization: Bearer <key>`; key hash looked up in `api_keys`; missing/invalid/revoked → 401. Actor = key name. Write tool with a read-only key → permission denied + audit row `denied`.
- Keys created by `storeops create-key --name <agent> --scopes read[,write]`; the plain key is printed once.
- **Rate limiting:** HTTP only, per key, fixed window `RATE_LIMIT_PER_MINUTE` (default 60), in memory → 429. In memory is correct because the deployment runs at most 1 replica (ADR 0004).
- `GET /health` (no auth): checks DB with `SELECT 1`.
- **PII to the model:** `find_customer` masks emails; `get_customer` returns full email and phone because the agent verifies identity with them. Logs and audit args always mask.

## 9. Errors and logging

- Typed domain exceptions (`NotFound`, `PolicyViolation`, `PermissionDenied`, `ConfirmationInvalid`, `ConflictError`) mapped once at the tool edge to MCP tool errors with safe messages. Unexpected exceptions → generic message + request id; full trace only in logs.
- Structured JSON logs with request id, actor, tool, latency_ms, outcome. No secrets, no full emails/phones.

## 10. Configuration

One `Settings` (pydantic-settings), validated at startup. `.env.example` lists all of these with safe local defaults:
`TRANSPORT`, `HOST`, `PORT`, `DATABASE_URL_READ`, `DATABASE_URL_WRITE`, `DATABASE_URL_ADMIN` (migrations/seed only), `STDIO_ACTOR`, `STDIO_SCOPES`, `RETURN_WINDOW_DAYS`, `CONFIRM_TOKEN_TTL_SECONDS`, `RATE_LIMIT_PER_MINUTE`, `MAX_PAGE_SIZE`, `LOG_LEVEL`. DB URLs and keys are `SecretStr`.

## 11. Seed data

`scripts/seed.py`, Faker with a fixed seed: ~50 customers, ~30 products across categories (incl. `cutlery`), ~200 orders in every status, with deliveries spread so some are inside and some outside the 30-day window. A few fixed, documented orders for the reference scenario (e.g. `SHK-1042` delivered 5 days ago with a kettle). Dates are relative to "now" so the scenario never goes stale.

## 12. Local, CI, deploy

- **Compose:** `postgres` (pinned version), `migrate` (one-shot: alembic upgrade + seed if empty), `app` (HTTP on :8000). stdio users run `uv run storeops serve --transport stdio` against the compose Postgres.
- **CI** (`ci.yml`): uv sync --locked → ruff → mypy → pytest with coverage gate → gitleaks → docker build.
- **Deploy** (`deploy.yml`, on `v*` tag): push image to GHCR (version + SHA tags) → `az containerapp update` via OIDC → smoke test `/health` → one authenticated `tools/list` call using a key from a GitHub Actions secret.
- **Azure (ADR 0004):** one Container App, min 0 / max 1 replicas, with the app container plus a Postgres sidecar on ephemeral storage. On each cold start the start command runs migrate → seed → serve explicitly (not at import), so the data resets after idle; cold start takes ~10–20 s. The API key comes from a Container Apps secret and is inserted at seed time.
- **Access:** the deployed server is private. `/health` answers without auth; everything else needs a key, and no key is published.
- **Terraform** (`infra/main.tf`, `variables.tf`): resource group `rg-storeops-mcp`, Log Analytics, Container Apps environment, the app, secrets, and the GitHub OIDC identity (Entra app + federated credential + role assignment on the resource group). The Container App starts with a public placeholder image and `ignore_changes` on the image; `deploy.yml` owns the real image from then on. Tags `project=storeops-mcp`, `env=prod`, `owner` on every resource. Local state, git-ignored; it contains the API key and DB passwords (noted in ADR 0004).

## 13. Testing

| Layer | What |
|---|---|
| Unit | `policy.py`: window edges (day 30 vs 31), cutlery + changed_mind, partial returns, refund and restock per reason, cancel only when `placed` |
| Integration (Testcontainers) | Migrations apply; grants (read role can't write, nobody can UPDATE/DELETE audit_log); stock changes; concurrent confirm of one token executes once |
| Tool contract (in-memory MCP client) | Each tool: happy path, invalid input, permission denied, not found; token expired / reused / wrong actor |
| HTTP | 401 missing/invalid/revoked key, 429 rate limit, `/health` |
| End to end | Scripted MCP session against compose: happy ticket (find → order → return preview → confirm) and a failure (return outside window rejected) |

Branch coverage gate 80% (target 90%+ on `policy.py`).

## 14. Repo layout

```
src/storeops/
  config.py  db.py  models.py  errors.py
  policy.py        # pure business rules
  customers.py  orders.py  returns.py  notes.py
  confirm.py       # pending actions: create, consume
  audit.py  auth.py
  server.py        # FastMCP tools (thin)
  http.py          # Starlette app: auth, rate limit, /health
  cli.py           # serve, create-key
migrations/  scripts/seed.py  tests/{unit,integration}/  infra/  docs/{adr,media,specs}/
```

## 15. Architecture decision records

1. Transports: stdio + Streamable HTTP with API keys; OAuth deferred
2. Destructive actions: server-stored single-use confirmation tokens (vs MCP elicitation, which clients support unevenly, or trusting the model to ask)
3. Postgres for everything: data, tokens, audit, API keys (no Redis)
4. Azure: ephemeral Postgres sidecar, reseeded on start, max 1 replica (vs a managed Flexible Server)
5. Least privilege with two DB roles and an append-only audit log enforced by grants

## 16. Open implementation details

- SQLAlchemy sync vs async (whichever avoids blocking the event loop under HTTP with the least code)
- Whether read-only keys see write tools in `tools/list` or are only denied at call time (denied at call time is acceptable)
- Exact Faker distributions, product names, diagram styling
