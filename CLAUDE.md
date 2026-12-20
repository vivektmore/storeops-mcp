# Swanvik Store Ops MCP: notes for AI coding agents

An MCP server that gives AI assistants scoped, audited access to a store's customers, orders, returns and stock (8 tools, stdio and Streamable HTTP).
Swanvik Home & Kitchen is a fictional store used as the reference business; all data is synthetic.

## Commands (Windows: no `make`; use these)
- Setup: `uv sync`
- Run the stack (Postgres, migrate/seed, HTTP on :8000): `cp .env.example .env && docker compose up --build`
- Run the server directly: `uv run storeops serve --transport stdio|http` (needs `DATABASE_URL_READ/WRITE` pointing at a reachable Postgres; compose does not publish port 5432)
- Migrate, create roles and seed: `uv run storeops bootstrap` (needs `DATABASE_URL_ADMIN`)
- Create an API key: `uv run storeops create-key --name <name> --scopes read[,write]`
- Tests (needs Docker, Testcontainers starts Postgres): `uv run pytest` (coverage gate 80%)
- One test file: `uv run pytest tests/unit/test_policy.py --no-cov`
- End-to-end (needs the compose stack up): `STOREOPS_URL=http://localhost:8000 STOREOPS_API_KEY=<key> uv run pytest -m e2e tests/e2e --no-cov`
- Lint and format: `uv run ruff check .` and `uv run ruff format --check .`
- Types: `uv run mypy` (strict, `src/` only)
- Post-deploy check: `uv run python scripts/smoke.py --url <url> --key <key>`

## Layout
- `src/storeops/`: flat modules, one per feature
  - `server.py` tool definitions and the shared tool edge; `http.py` ASGI app (auth, rate limit, `/health`); `cli.py` entry point
  - `policy.py` pure business rules; `customers.py`, `orders.py`, `returns.py`, `notes.py` feature functions
  - `confirm.py` pending actions (preview and confirm); `audit.py`, `auth.py`; `db.py`, `models.py`, `config.py`, `errors.py`
  - `bootstrap.py` wait, migrate, roles, seed; `seed.py` synthetic data
- `migrations/` Alembic; `tests/{unit,integration,e2e}/`; `infra/` Terraform; `docs/adr/` decisions; `docs/specs/`, `docs/plans/` design and build plan
- `.github/workflows/`: `ci.yml` (checks, image build, e2e), `deploy.yml` (GHCR image, Azure Container Apps)

## Conventions
- Write tools go through `confirm.py`: destructive tools only stage a preview; `confirm_action` executes.
- Feature functions take a `Session` and never commit; the tool edge in `server.py` owns the transaction.
- Time is passed in as `now` (UTC); only the edges call `datetime.now(UTC)`.
- Money is integer cents; order numbers match `^SHK-\d{4,}$`.
- stdout is reserved for the MCP protocol in stdio mode; logs are JSON on stderr.
- Domain errors are typed exceptions from `errors.py`, mapped once at the tool edge to safe messages.
- Tool descriptions are written for the model; review them like prompts.
- No LLM calls anywhere; the MCP client brings the model.
- TODOs only as `# TODO(#<issue>): ...`; no FIXME.

## Don'ts
- No secrets in code, compose, logs or fixtures; `.env` is git-ignored.
- Seed and test data stay fictional: Faker people (fixed seed), `example.com` emails, `555-01xx` phones. No real names or data.
- No new dependencies without a stated reason.
- Never edit an applied migration; add a new one (and update the grants if a write path changes).
- Don't add layers, interfaces or services without a second implementation or a real failure they prevent.

## Definition of done
- `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest` all pass.
- README, the relevant ADR and this file are updated when behaviour or a decision changes.
- A bug fix comes with a regression test.
