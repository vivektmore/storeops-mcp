# Swanvik Store Ops MCP

**Let AI assistants look up customers, track orders, process returns and cancel orders for an online store, safely.**

[![CI](https://github.com/vivektmore/storeops-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/vivektmore/storeops-mcp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/)

An MCP (Model Context Protocol) server that connects Claude, or any MCP client, to a store's database. Reads and writes are separate scopes, destructive actions need a preview and a confirmation, and every tool call that reaches the tool layer is audited.

> Swanvik Home & Kitchen is a fictional store used as the reference business; all data is synthetic.

[![Claude Code prepares a refund preview for order SHK-1042 and applies it only after the agent approves, then declines a return on SHK-1043 because the 30-day window has closed, while the audit log, confirmation token and returns table update live](docs/media/support-tickets.gif)](https://youtu.be/snALk-nr5Ag)

▶ **[Watch the 2.5-minute walkthrough](https://youtu.be/snALk-nr5Ag)**: two support tickets handled end to end, then how it works, runs and deploys. The hosted server is private, so the recording stands in for a live link.

**Jump to:** [Architecture](#architecture) · [Quick start](#quick-start) · [Production readiness](#production-readiness) · [Deploy](#deploy-to-azure) · [Hire me](#hire-me)

## What it does

- **Eight tools for support work:** find and read customers, read orders with tracking and return eligibility, check stock, add order notes, and return or cancel an order.
- **Scoped access:** four read tools and four write tools. Each API key carries `read`, `write` or both; a read-only key that calls a write tool is refused and the attempt is audited.
- **Safe destructive actions:** `create_return` and `cancel_order` only return a preview and a single-use confirmation token. Nothing changes until the human agrees and `confirm_action` runs. Retries never double-apply.
- **Store rules enforced in code:** a return window (30 days from delivery), quantities already returned, per-reason restocking, and cancellation only while an order is still `placed`.
- **Audit trail:** every tool call that reaches the server's tool layer is written to an append-only `audit_log` (allowed, previewed, denied or failed) with the actor, tool and masked arguments.

Example ticket: *"Order SHK-1042 arrived with a cracked kettle, I want my money back."* The assistant finds the order, checks it is returnable, shows the refund preview, and applies it only after the agent confirms.

## Architecture

```mermaid
flowchart LR
    client["MCP client<br/>(Claude Code, Claude Desktop, ...)"]
    client -->|stdio| edge
    client -->|"HTTP /mcp"| http["HTTP layer<br/>API key check, rate limit"]
    http --> edge["Tool edge<br/>scope check, one transaction, audit"]
    edge --> mods["Business modules<br/>customers, orders, returns, notes, confirm"]
    mods --> policy["Policy<br/>pure rules"]
    mods --> db[("Postgres<br/>read and write roles")]
    edge --> db
```

stdio has one local user, so identity and scopes come from configuration. HTTP requests must carry a bearer API key that maps to a name and scopes. The tool edge is the only place that checks scope, opens the transaction and writes the audit row; business functions take a session and never commit.

## Tools

| Scope | Tool | What it does |
|---|---|---|
| read | `find_customer` | Search by email, name or order number (masked emails, paginated, at most 10 rows) |
| read | `get_customer` | Profile and the five most recent orders |
| read | `get_order` | Items, status, dates, tracking, notes, past returns, and whether each item is returnable |
| read | `check_stock` | Product price and stock by SKU or text query |
| write | `add_order_note` | Add a note; the same `idempotency_key` returns the same note |
| write | `create_return` | Preview a return: refund, items, restock yes or no, confirmation token |
| write | `cancel_order` | Preview a cancellation of a `placed` order |
| write | `confirm_action` | Execute a previewed return or cancellation |

## Tech stack

Python 3.12, uv, the official MCP Python SDK, Starlette and uvicorn for HTTP, Postgres 16, SQLAlchemy 2 and Alembic, pydantic-settings, pytest with Testcontainers, ruff and mypy (strict), Docker Compose, GitHub Actions, Terraform and Azure Container Apps.

## Design decisions

- [0001 stdio and HTTP with API keys](docs/adr/0001-transports-and-api-keys.md): local use needs no auth, hosted use needs a key; OAuth 2.1 is the next step.
- [0002 Two-step confirmation](docs/adr/0002-two-step-confirmation-tokens.md): server-stored, single-use tokens so a model cannot change or repeat a destructive action.
- [0003 Postgres for everything](docs/adr/0003-postgres-for-everything.md): data, tokens, audit log and keys in one database, one transaction per call.
- [0004 Postgres sidecar on Azure](docs/adr/0004-azure-postgres-sidecar.md): near-zero idle cost, in exchange for data that resets and one replica.
- [0005 Least-privilege database roles](docs/adr/0005-least-privilege-db-roles.md): read and write roles, and an audit log the application cannot rewrite.

## Project structure

```
src/storeops/   server.py (tools and tool edge), http.py (auth, rate limit, /health), cli.py,
                policy.py (pure rules), customers.py, orders.py, returns.py, notes.py,
                confirm.py, audit.py, auth.py, bootstrap.py, seed.py, db.py, models.py, config.py
migrations/     Alembic schema and role grants
tests/          unit, integration, e2e
infra/          Terraform for Azure Container Apps
docs/adr/       decision records
.github/        CI and deploy workflows
```

## Quick start

```bash
cp .env.example .env    # then edit .env for your setup; the defaults work locally
docker compose up --build
curl http://localhost:8000/health
```

The stack is Postgres, a one-shot migrate and seed step, and the HTTP server on port 8000. The seed is fictional store data, and `SHK-1042` is the kettle order delivered five days ago. Compose publishes only port 8000, on loopback, and not Postgres port 5432, so running `uv run storeops serve` on the host needs its own reachable Postgres.

**Claude Code over HTTP** (the key is the local default from `.env.example`):

```bash
claude mcp add --transport http storeops http://localhost:8000/mcp --header "Authorization: Bearer sok_local_development_key_not_secret"
```

**Claude Desktop over stdio** runs the server in a throwaway container against the same Postgres. Start the stack once first so the database is seeded, then add this to `claude_desktop_config.json` (use the absolute path to `compose.yaml`):

```json
{
  "mcpServers": {
    "storeops": {
      "command": "docker",
      "args": ["compose", "-f", "C:/path/to/storeops-mcp/compose.yaml",
               "run", "--rm", "-i", "-T", "app", "storeops", "serve", "--transport", "stdio"]
    }
  }
}
```

The container reads `.env`. `STDIO_ACTOR` and `STDIO_SCOPES` (default `read,write`) set who the audit log names and what the session may do; set `STDIO_SCOPES=read` for a read-only session. Create further HTTP keys with `docker compose run --rm migrate storeops create-key --name reviewer --scopes read` (the key is printed once).

A key's name is its identity: it is the actor in the audit log, and confirmation tokens and the rate-limit window are shared by every key with the same name, so give each key a distinct name. Names are not enforced as unique. Changing `BOOTSTRAP_API_KEY` with a persistent volume adds a key and leaves the old one valid. Revoke a key in the database:

```sql
UPDATE api_keys SET revoked_at = now() WHERE name = 'reviewer';
```

## What breaks and how it's handled

| Failure | What happens |
|---|---|
| The client retries `confirm_action` after a timeout | The consumed token returns the stored result for the same actor; nothing is applied twice |
| Confirmation token expired (default 5 minutes), unknown, or used by another actor | Clear error, no change; the agent runs the preview again |
| A read-only key calls a write tool | Refused with a permission error; the attempt is audited as `denied` |
| Return requested outside the 30-day window, for more than was bought, or on an undelivered order | Rejected at preview with the rule that failed |
| Stock or order status changed between preview and confirm | Rules are re-checked inside the confirm transaction; the action is refused, not forced |
| Malformed input (for example a bad order number) | Rejected by schema validation before the tool runs; this is not written to the audit log |
| Rate limit exceeded on HTTP | `429` with a `Retry-After` header; the limit is per key name and counts every authenticated request |
| Missing, invalid or revoked API key | `401`; the request never reaches a tool |
| Database unreachable | `/health` answers `503` within a few seconds (connect timeout, no connection details in the body); tool calls return a generic error with a request id |
| Database slow to start | `storeops bootstrap` waits up to 60 seconds (`DB_WAIT_TIMEOUT_SECONDS`), then exits with a clear message |
| Personal data in audit arguments | Values shaped like an email address or phone number are masked before they are written; free-text fields (note body, cancel reason) are stored as written, so keep personal data out of them |
| Unexpected exception inside a tool | The client sees a generic message and a request id; the stack trace stays in the logs and the failure is audited |

## Numbers

Measured on 2026-12-11; tests, coverage and the failure alert on 2026-12-22.

| Metric | Value | How |
|---|---|---|
| Tests | 121 passing in the default run (unit, integration with Testcontainers, tool contract, stdio, HTTP); 2 end-to-end tests run in CI against the compose stack | `uv run pytest` |
| Coverage | 95.2%, branches included; CI fails under 80% | `uv run pytest` |
| Tool latency | median 68 ms, p95 85 ms (30 sequential `get_order` calls over HTTP) | local Docker Desktop, single replica |
| Image size | 337 MB | `docker image ls storeops-mcp:local` |
| Failure alert | Fired about 5 minutes after a deliberate failure, and the email arrived | One tool call made to fail on the live Azure service ([how the alert works](docs/operations.md#alerts)) |

## Production readiness

| Quality | What's in place | Where to look |
|---|---|---|
| **Security** | Separate read and write keys; refunds and cancellations take a second, confirming call, enforced in code; an audit log the app cannot rewrite; CI scans for secrets, known vulnerabilities and code issues (CodeQL) and lists every dependency (SBOM); a [security policy](SECURITY.md) explains how to report a problem | [`confirm.py`](src/storeops/confirm.py), [`auth.py`](src/storeops/auth.py), [`ci.yml`](.github/workflows/ci.yml) |
| **Resilience** | A repeated confirmation applies once; rules are checked again at confirmation; rate limiting; quick, clear failure when the database is down | [What breaks](#what-breaks-and-how-its-handled) |
| **Observability** | JSON logs with latency and outcome of every tool call; an audit row that shares its request ID | [`audit.py`](src/storeops/audit.py), [`server.py`](src/storeops/server.py) |
| **Scalability** | Scales to zero when idle and up to **one replica**, by design: the database runs beside the app and is temporary. Growing past it needs a managed Postgres and a shared rate limit | [ADR 0004](docs/adr/0004-azure-postgres-sidecar.md), [Next steps](#possible-next-steps) |
| **Maintainability** | Strict types, about 95% test coverage, end-to-end tests on every pull request, and a record of each major decision | [Numbers](#numbers), [Design decisions](#design-decisions) |
| **Operational ownership** | A kill switch pauses the automation without a redeploy; a guide for health checks, logs, common faults, rollback and key changes; releases wait for CI; failure and budget alerts | [Operating the service](docs/operations.md), [Kill switch](docs/operations.md#pause-automation-kill-switch), [`deploy.yml`](.github/workflows/deploy.yml) |

Also in place:

- **Log redaction:** query strings, auth headers, API keys, emails and phone numbers are removed before a log line is written, and the audit log masks emails and phone numbers ([`test_logging.py`](tests/unit/test_logging.py), [`audit.py`](src/storeops/audit.py)).
- **Rules in code:** confirmation tokens are stored on the server and work once, store policy is plain code ([`policy.py`](src/storeops/policy.py)), and each database role has only the rights it needs ([`migrations/`](migrations/)).
- **CI on every pull request:** ruff, `mypy --strict`, pytest with an 80% branch coverage floor on real Postgres, end-to-end tests on Docker Compose ([`tests/e2e/`](tests/e2e/)), gitleaks, pip-audit, a banned-word check, a Trivy image scan and Terraform checks ([`ci.yml`](.github/workflows/ci.yml)).
- **Keyless Azure delivery:** local ports bind to `127.0.0.1`; deploys sign in with Azure OIDC, ship images tagged by commit and run a smoke test ([`infra/`](infra/), [`deploy.yml`](.github/workflows/deploy.yml), [`smoke.py`](scripts/smoke.py)).

## Deploy to Azure

Needs an Azure subscription, `az` and Terraform, and `terraform destroy` removes everything. The first deploy has manual steps because the image has to exist before the infrastructure does:

1. Run the **Deploy** workflow manually on `main` to push `ghcr.io/vivektmore/storeops-mcp:sha-<sha>`. Its deploy job fails until step 4, which is expected. Make the GHCR package public.
2. `az login`, then in `infra/`: `terraform init` and `terraform apply -var subscription_id=<id> -var bootstrap_api_key=<key> -var image=ghcr.io/vivektmore/storeops-mcp:sha-<sha>` (first put `budget_contact_emails = ["you@example.com"]` and `monthly_budget_amount`, in your subscription's billing currency, in a git-ignored `terraform.tfvars`; alerts go out at 50% and 100% of it). The app runs with `APP_ENV=production` and refuses to start with the sample values from `.env.example`.
3. Create the GitHub environment `production` and restrict it to `v*` tags (and `main`). Add the secrets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` (from the Terraform outputs) and `STOREOPS_API_KEY` (the bootstrap key) and `STOREOPS_APP_URL` (output `app_url`). The URL is a secret too, so it is masked in public run logs.
4. Push a `v*` tag. The workflow runs every CI check first, then builds and pushes the image, updates the Container App through OIDC and runs `scripts/smoke.py` (`/health`, then `tools/list` and a `get_order` call).

The Container App scales to zero with at most one replica and runs Postgres as a sidecar on ephemeral storage, so data resets whenever the app restarts or scales to zero, and the first request after idle waits for startup ([ADR 0004](docs/adr/0004-azure-postgres-sidecar.md)). Terraform state is local and holds the bootstrap key and database passwords; keep it private.

## Possible next steps

- OAuth 2.1 so claude.ai and ChatGPT web connectors can connect (see ADR 0001)
- A payment gateway; refunds are recorded, not paid
- Stock tools such as restock and price changes; stock now changes only as a side effect of returns and cancellations
- Hide write tools from read-only keys in `tools/list`; today they are refused at call time
- Rate limit unauthenticated requests too, and share limiter state across replicas
- Managed Postgres, so data survives restarts and more than one replica is possible
- Clean up expired pending actions
- A `revoke-key` command and unique key names
- **Data retention:** customer names, emails and phone numbers, orders, order notes and cancellation reasons stay in Postgres until deleted, and the audit log keeps every tool call (emails and phone numbers masked). Before real use, agree a retention period with the store (for example 90 days after an order closes, in line with GDPR or India's DPDP Act), add a scheduled purge, and decide how long the audit log is kept.

## Adapting this for your team

This MCP server is structured for rapid customization: wire your e-commerce, ERP, or order-management database behind the business modules, customize refund/cancellation rules in `policy.py`, swap API keys for OAuth 2.1 / Entra ID if exposing to web MCP clients, and deploy directly into your Azure subscription via `infra/`.

## Hire me

Looking for an engineer to build or harden MCP servers and AI integrations?

- Upwork: [Hire me on Upwork](https://www.upwork.com/freelancers/~01415381fb8bfbf8bb)
- LinkedIn: https://www.linkedin.com/in/vivektmore/
- Email: vivektmore@gmail.com

---
Swanvik Home & Kitchen is a fictional store used as the reference business; all data is synthetic.
