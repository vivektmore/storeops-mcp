# Swanvik Store Ops MCP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An MCP server that gives a support agent's AI assistant scoped, previewed, confirmed and audited access to an online store's customers, orders, returns and cancellations.

**Architecture:** One FastMCP server (official MCP Python SDK) with 8 thin tools over flat business modules and Postgres. Pure business rules live in `policy.py`; I/O sits at the edges. Two transports share the same tools: stdio (local, no auth) and Streamable HTTP (bearer API keys, rate limit, `/health`), deployed as one Azure Container App with a Postgres sidecar.

**Tech Stack:** Python 3.12, uv, `mcp` (FastMCP), SQLAlchemy 2.0 (sync, psycopg 3), Alembic, pydantic-settings, Faker, tenacity, uvicorn, pytest + pytest-cov + Testcontainers, ruff, mypy, Docker Compose, Terraform (azurerm, azuread, random), GitHub Actions.

**Spec:** `docs/specs/2026-12-11-storeops-mcp-design.md`

## Global Constraints

- Python 3.12; dependencies managed with uv; `uv.lock` committed; no Makefile (commands are `uv run …` / `docker compose …`)
- Package `storeops` in `src/storeops/`; distribution name `storeops-mcp`; console script `storeops = "storeops.cli:main"`
- ruff lint rule sets `E,F,I,B,UP,SIM,S,RUF,TD,FIX` + `ruff format`; `mypy --strict` on `src/`
- pytest with branch coverage, `fail_under = 80`; target 90%+ on `policy.py`; `# pragma: no cover` only for `if __name__ == "__main__"`
- Money is integer cents; order numbers match `^SHK-\d{4,}$`
- Defaults: `RETURN_WINDOW_DAYS=30`, `CONFIRM_TOKEN_TTL_SECONDS=300`, `RATE_LIMIT_PER_MINUTE=60`, `MAX_PAGE_SIZE=10`, note body ≤ 1000 chars
- Fictional data only: Faker with fixed seed `42`, `example.com` emails, phones `555-0100`–`555-0199`
- Committed text reads as product documentation. Notice line: *"Swanvik Home & Kitchen is a fictional store used as the reference business; all data is synthetic."*
- Contact line in README only: LinkedIn https://www.linkedin.com/in/vivektmore/ and vivektmore@gmail.com
- TODOs only as `# TODO(#<issue>): …`; no FIXME
- Conventional commits; one commit per task minimum
- Containers: pinned base image versions, non-root user; never `latest`
- No LLM calls anywhere in the repo
- Every function that needs the time takes `now: datetime` (UTC); only edges call `datetime.now(UTC)`
- Feature functions take a `Session` and never commit; the tool edge owns the transaction (`with Session(engine) as s, s.begin():`)
- In stdio mode nothing but MCP protocol goes to stdout; logs go to stderr

## Review Focus

1. **State changes between preview and confirm** (another return used up the quantity, order got cancelled): `confirm_action` re-checks the rules, fails with a clear `PolicyViolation`, and leaves the token unconsumed. Test: Task 7 `test_confirm_rechecks_policy_after_state_change`.
2. **Malformed return items** (duplicate SKU lines, SKU not on the order, quantity 0 or above what's left): rejected with a message naming the SKU, and nothing staged. Tests: Task 2 `test_duplicate_sku_lines_rejected`, `test_sku_not_on_order_rejected`, `test_quantity_above_remaining_rejected`.
3. **Search input with SQL wildcards or extreme length** (`%`, `_`, 500 chars): wildcards are matched literally, and the length is capped at 100 by validation. Test: Task 5 `test_find_customer_treats_wildcards_literally`.
4. **Malformed `Authorization` header** (no scheme, `bearer` in lowercase, extra spaces, empty token): 401, never 500. Test: Task 10 `test_malformed_auth_headers_return_401` (parametrized).
5. **stdout pollution in stdio mode** (a log line or print on stdout breaks the client): the server spawned over stdio lists 8 tools. Test: Task 9 `test_stdio_server_lists_tools`.

---

## File Structure

```
pyproject.toml  uv.lock  .python-version  alembic.ini
.env.example  .gitignore  .dockerignore  .pre-commit-config.yaml  .gitleaks.toml (only if needed)
LICENSE  README.md  CLAUDE.md
Dockerfile  compose.yaml
src/storeops/
  __init__.py
  config.py      # Settings (pydantic-settings), load_settings()
  models.py      # Enums + Pydantic tool inputs/outputs
  errors.py      # Domain exceptions
  policy.py      # Pure business rules (no I/O)
  db.py          # ORM tables, Engines, make_engines()
  audit.py       # masking + audit rows
  auth.py        # Principal, API keys, scope checks, bearer parsing
  customers.py   # find_customers, get_customer
  orders.py      # get_order, check_stock, order loading, cancel logic
  returns.py     # return logic
  notes.py       # add_order_note
  confirm.py     # two-step confirm: stage_return, stage_cancel, confirm_action
  seed.py        # synthetic data (fixed seed + fixed reference orders)
  bootstrap.py   # wait for DB, migrate, login roles, seed, bootstrap key
  server.py      # FastMCP tools (thin) + tool edge
  http.py        # ASGI app: auth middleware, rate limit, /health
  cli.py         # serve | bootstrap | create-key; logging setup
migrations/env.py  migrations/versions/0001_initial.py
scripts/smoke.py
tests/conftest.py  tests/factories.py
tests/unit/  tests/integration/  tests/e2e/
infra/main.tf  infra/variables.tf  infra/outputs.tf
docs/adr/0001…0005  docs/specs/  docs/plans/  docs/media/
.github/workflows/ci.yml  .github/workflows/deploy.yml  .github/dependabot.yml
```

`seed.py` lives in the package (not `scripts/`) because the container runs it at start.

---

### Task 1: Project skeleton and settings

**Files:**
- Create: `pyproject.toml`, `.python-version`, `.gitignore`, `.dockerignore`, `.pre-commit-config.yaml`, `LICENSE` (MIT, copyright holder "vivektmore"), `.env.example`, `src/storeops/__init__.py`, `src/storeops/config.py`, `src/storeops/models.py` (enums only for now)
- Test: `tests/unit/test_config.py`

**Interfaces:**
- Produces:
  - `models.Scope(StrEnum)`: `READ="read"`, `WRITE="write"`
  - `models.OrderStatus(StrEnum)`: `placed, shipped, delivered, cancelled`
  - `models.Category(StrEnum)`: `cookware, appliances, cutlery, tableware, storage, textiles`
  - `models.ReturnReason(StrEnum)`: `damaged, wrong_item, not_as_described, changed_mind`
  - `models.ActionKind(StrEnum)`: `return, cancel` (member names `RETURN`, `CANCEL`)
  - `models.AuditOutcome(StrEnum)`: `ok, preview, denied, error`
  - `config.Settings` fields (env names upper-case): `transport: Literal["stdio","http"]="stdio"`, `host="127.0.0.1"`, `port=8000`, `database_url_read: SecretStr`, `database_url_write: SecretStr`, `database_url_admin: SecretStr | None = None`, `stdio_actor="local-agent"`, `stdio_scopes: frozenset[Scope] = {read, write}` (parsed from `"read,write"`), `return_window_days=30`, `confirm_token_ttl_seconds=300`, `rate_limit_per_minute=60`, `max_page_size=10`, `log_level="INFO"`, `bootstrap_api_key: SecretStr | None = None`, `bootstrap_api_key_name="support-agent"`, `db_wait_timeout_seconds=60`
  - `config.load_settings() -> Settings`: raises `SystemExit(2)` with a message naming each missing/invalid variable

- [ ] **Step 1: Init.** `git init -b main`; `uv init --package --name storeops-mcp --python 3.12`; set `[tool.uv.build-backend] module-name = "storeops"`; `uv add mcp sqlalchemy "psycopg[binary]" alembic pydantic-settings faker tenacity uvicorn`; `uv add --dev pytest pytest-cov "testcontainers[postgres]" ruff mypy pre-commit`. Configure ruff, mypy (strict, `files=["src"]`, pydantic plugin), pytest (`addopts = "-m 'not e2e' --cov=storeops --cov-branch --cov-report=term-missing"`, marker `e2e`), coverage `fail_under = 80`. `.gitignore` includes `.env`, `infra/.terraform/`, `infra/*.tfstate*`, `infra/*.tfvars`. `.dockerignore` excludes `.env`, `.git`, `tests`, `infra`, `docs`.
- [ ] **Step 2: Write failing tests** in `tests/unit/test_config.py`:
  - `test_settings_defaults_from_minimal_env`: with only the two DB URLs set → `return_window_days == 30`, `confirm_token_ttl_seconds == 300`, `stdio_scopes == frozenset({Scope.READ, Scope.WRITE})`, `transport == "stdio"`
  - `test_stdio_scopes_parsed_from_comma_list`: `STDIO_SCOPES="read"` → `frozenset({Scope.READ})`
  - `test_missing_database_url_exits_with_variable_name`: no `DATABASE_URL_READ` → `SystemExit` with code 2, and captured stderr contains `DATABASE_URL_READ`
  - `test_secrets_not_in_repr`: `"secret-pw" not in repr(settings)`
- [ ] **Step 3: Run** `uv run pytest tests/unit/test_config.py -v` → FAIL (import error).
- [ ] **Step 4: Implement** `config.py` and the enums in `models.py`. Use `NoDecode` + a `field_validator(mode="before")` to split `STDIO_SCOPES`.
- [ ] **Step 5: Run** the tests → PASS; `uv run ruff check . && uv run ruff format --check . && uv run mypy` → clean.
- [ ] **Step 6: Write `.env.example`** with every Settings variable grouped and commented. Local values: `DATABASE_URL_ADMIN=postgresql+psycopg://storeops:storeops@localhost:5432/storeops`, `DATABASE_URL_READ=postgresql+psycopg://storeops_app_read:local-read-pw@localhost:5432/storeops`, `DATABASE_URL_WRITE=postgresql+psycopg://storeops_app_write:local-write-pw@localhost:5432/storeops`, `BOOTSTRAP_API_KEY=sok_local_development_key_not_secret`. The pre-commit config has ruff, ruff-format, mypy, gitleaks, end-of-file-fixer and trailing-whitespace.
- [ ] **Step 7: Commit** the skeleton plus the existing `README.md`, `docs/specs/` and `docs/plans/`: `git commit -m "chore: project skeleton, settings and design docs"`.

---

### Task 2: Business rules (`policy.py`)

**Files:**
- Create: `src/storeops/errors.py`, `src/storeops/policy.py`
- Test: `tests/unit/test_policy.py`

**Interfaces:**
- Consumes: enums from Task 1
- Produces:
  - `errors.StoreOpsError(Exception)`, plus subclasses `NotFound`, `PolicyViolation`, `PermissionDenied`, `ConfirmationInvalid`, `ConflictError`. `str(e)` is always safe to show to the model.
  - `policy.OrderLine` (frozen dataclass): `order_item_id: int, sku: str, name: str, category: Category, quantity: int, returned_qty: int, unit_price_cents: int`
  - `policy.OrderFacts` (frozen): `number: str, status: OrderStatus, delivered_at: datetime | None, total_cents: int, lines: tuple[OrderLine, ...]`
  - `policy.RequestedLine` (frozen): `sku: str, quantity: int`
  - `policy.LineReturnStatus` (frozen): `returnable_qty: int, blocked_reason: str | None, changed_mind_allowed: bool`
  - `policy.ReturnDecision` (frozen): `refund_cents: int, restock: bool, lines: tuple[tuple[OrderLine, int], ...]`
  - `policy.CancelDecision` (frozen): `refund_cents: int, lines: tuple[tuple[OrderLine, int], ...]`
  - `policy.line_return_status(order: OrderFacts, line: OrderLine, now: datetime, window_days: int) -> LineReturnStatus`
  - `policy.evaluate_return(order: OrderFacts, requested: Sequence[RequestedLine], reason: ReturnReason, now: datetime, window_days: int) -> ReturnDecision` (raises `PolicyViolation`)
  - `policy.evaluate_cancel(order: OrderFacts) -> CancelDecision` (raises `PolicyViolation`)
  - `policy.restocks(reason: ReturnReason) -> bool`

Rules (from spec §6): returns need status `delivered` and `now - delivered_at <= timedelta(days=window_days)`; the quantity must be ≤ `quantity - returned_qty`; `cutlery` can't be returned for `changed_mind` but can for the other reasons; refund = Σ unit price × qty; restock is true for `changed_mind`/`wrong_item` and false for `damaged`/`not_as_described`; cancel needs status `placed`, refunds `total_cents` and restocks every line's full quantity.

- [ ] **Step 1: Write failing tests** (build `OrderFacts` with a small local helper):
  - `test_return_allowed_on_day_30` (delivered exactly 30 days before `now`) and `test_return_rejected_on_day_31`
  - `test_return_rejected_when_not_delivered` (status `shipped`)
  - `test_cutlery_rejected_for_changed_mind` / `test_cutlery_accepted_when_damaged`
  - `test_partial_return_respects_already_returned_qty` (qty 3, returned 2 → 1 allowed, 2 rejected)
  - `test_refund_is_unit_price_times_quantity` (2 × 2499 → 4998)
  - `test_restock_by_reason` (parametrized: changed_mind→True, wrong_item→True, damaged→False, not_as_described→False)
  - `test_duplicate_sku_lines_rejected`, `test_sku_not_on_order_rejected` (message contains the SKU), `test_quantity_above_remaining_rejected`
  - `test_cancel_only_when_placed` (shipped → `PolicyViolation`; placed → refund == total, all lines with full qty)
  - `test_line_return_status_reports_reason` (outside the window → `returnable_qty == 0` and `blocked_reason` mentions "30 days"; cutlery → `changed_mind_allowed is False`)
- [ ] **Step 2: Run** `uv run pytest tests/unit/test_policy.py -v` → FAIL.
- [ ] **Step 3: Implement** `errors.py` and `policy.py` (pure, no imports from db or sqlalchemy).
- [ ] **Step 4: Run** → PASS, and `policy.py` branch coverage ≥ 90%.
- [ ] **Step 5: Commit** `feat: return and cancel business rules`.

---

### Task 3: Schema, migration, DB roles and test database

**Files:**
- Create: `src/storeops/db.py`, `alembic.ini`, `migrations/env.py`, `migrations/script.py.mako`, `migrations/versions/0001_initial.py`, `src/storeops/bootstrap.py` (roles + migrate part only), `tests/conftest.py`, `tests/factories.py`
- Test: `tests/integration/test_schema_and_grants.py`

**Interfaces:**
- Consumes: Settings, enums
- Produces:
  - ORM classes in `db.py` (SQLAlchemy 2.0 `Mapped`), with columns exactly as spec §7: `Customer, Product, Order, OrderItem, Return, ReturnItem, Cancellation, OrderNote, PendingAction, ApiKey, AuditLog`. Enums are native Postgres enums. Constraints: `products.stock_qty >= 0`; `order_notes` unique `(actor, idempotency_key)`; `api_keys.key_hash` unique; `pending_actions.token` primary key.
  - `db.Engines` (frozen dataclass): `read: Engine, write: Engine`
  - `db.make_engines(settings: Settings) -> Engines` (`pool_pre_ping=True`)
  - `db.make_admin_engine(settings: Settings) -> Engine` (raises `SystemExit(2)` if `DATABASE_URL_ADMIN` is unset)
  - `bootstrap.migrate(settings: Settings) -> None`: Alembic `upgrade head` via `alembic.command`, with the script location resolved relative to the repo or image root
  - `bootstrap.ensure_login_roles(admin: Engine, settings: Settings) -> None`: creates or updates the login roles named in the read/write URLs (user + password via `make_url`), using `psycopg.sql.Identifier`/`Literal` for DDL, then `GRANT storeops_read TO <read user>` and `GRANT storeops_write TO <write user>`
  - `tests/conftest.py` fixtures: `pg` (session-scoped `PostgresContainer("postgres:16-alpine")`), `settings` (Settings pointing at it), `admin_engine`, `engines` (after migrate + ensure_login_roles), `clean_db` (function-scoped: TRUNCATE all tables RESTART IDENTITY CASCADE as admin)
  - `tests/factories.py`: `make_customer(s, **kw) -> Customer`, `make_product(s, **kw) -> Product`, `make_order(s, customer, lines: list[tuple[Product, int]], status, delivered_days_ago: int | None, now) -> Order`

Grants in `0001_initial` (group roles `storeops_read` and `storeops_write` are NOLOGIN, created idempotently in a `DO` block):
- `storeops_read`: SELECT on customers, products, orders, order_items, returns, return_items, cancellations, order_notes, api_keys; INSERT on audit_log; USAGE on audit_log's sequence
- `storeops_write`: everything `storeops_read` has; INSERT on returns, return_items, cancellations, order_notes, pending_actions; SELECT on pending_actions; UPDATE (stock_qty) on products, UPDATE (status) on orders, UPDATE (returned_qty) on order_items, UPDATE (consumed_at, result) on pending_actions; USAGE on the sequences it inserts into
- No role gets UPDATE or DELETE on audit_log

- [ ] **Step 1: Write failing tests:**
  - `test_migrations_apply_to_empty_database`: all 11 tables exist
  - `test_read_role_cannot_write_business_tables`: inserting into `order_notes` with `engines.read` raises `ProgrammingError` (permission denied)
  - `test_no_app_role_can_change_audit_log`: UPDATE and DELETE on `audit_log` fail for both `engines.read` and `engines.write`; INSERT works for both
  - `test_write_role_cannot_change_product_price`: UPDATE of `price_cents` fails; UPDATE of `stock_qty` works
  - `test_stock_cannot_go_negative`: setting `stock_qty = -1` raises `IntegrityError`
  - `test_ensure_login_roles_is_idempotent`: calling it twice doesn't raise
- [ ] **Step 2: Run** `uv run pytest tests/integration/test_schema_and_grants.py -v` → FAIL.
- [ ] **Step 3: Implement** `db.py`, the Alembic setup, `0001_initial.py` (tables via `op.create_table` + grants via `op.execute`), and `bootstrap.migrate`/`ensure_login_roles`. The `migrations/env.py` URL comes from `load_settings().database_url_admin`.
- [ ] **Step 4: Run** → PASS. Run `uv run mypy` → clean.
- [ ] **Step 5: Commit** `feat: schema, migration and least-privilege database roles`.

---

### Task 4: Audit log, masking and API keys

**Files:**
- Create: `src/storeops/audit.py`, `src/storeops/auth.py`
- Test: `tests/unit/test_masking_and_auth.py`, `tests/integration/test_audit_and_keys.py`

**Interfaces:**
- Consumes: ORM `AuditLog`, `ApiKey`; enums; errors
- Produces:
  - `audit.mask_email(email: str) -> str`: `"jane.doe@example.com"` → `"j***@example.com"`
  - `audit.mask_phone(phone: str) -> str`: `"555-0123"` → `"***-0123"`
  - `audit.mask_args(args: Mapping[str, object]) -> dict[str, object]`: masks any string value that looks like an email or phone number, recursively
  - `audit.record(session: Session, *, request_id: str, principal: Principal, tool: str, args: Mapping[str, object], outcome: AuditOutcome, detail: str | None, now: datetime) -> None`: stores masked args
  - `auth.Principal` (frozen): `actor: str, scopes: frozenset[Scope], transport: Literal["stdio", "http"]`
  - `auth.generate_key() -> str`: `"sok_" + secrets.token_urlsafe(32)`
  - `auth.hash_key(key: str) -> str`: SHA-256 hex
  - `auth.create_api_key(session: Session, name: str, scopes: frozenset[Scope], now: datetime, key: str | None = None) -> str`: stores only the hash, returns the plain key; an existing name with the same hash is a no-op (bootstrap reuse)
  - `auth.verify_api_key(session: Session, presented: str) -> Principal | None`: returns None when unknown or revoked
  - `auth.parse_bearer(header: str | None) -> str | None`: accepts `Bearer <token>` with a case-insensitive scheme and exactly one token, else None
  - `auth.require_scope(principal: Principal, scope: Scope) -> None`: raises `PermissionDenied("this API key does not have the 'write' scope")`
  - `auth.stdio_principal(settings: Settings) -> Principal`

- [ ] **Step 1: Write failing tests:**
  - unit: `test_mask_email`, `test_mask_phone`, `test_mask_args_masks_nested_values`, `test_parse_bearer` (parametrized: `"Bearer abc"`→`"abc"`, `"bearer abc"`→`"abc"`, `"Bearer"`→None, `"Bearer a b"`→None, `"Basic abc"`→None, `""`→None, `None`→None), `test_require_scope_denies_read_only_principal`
  - integration: `test_created_key_verifies_with_its_scopes`, `test_revoked_key_does_not_verify`, `test_only_hash_is_stored` (the plain key isn't in any column), `test_audit_record_stores_masked_args`
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `audit.py` and `auth.py`. Keys are created with the admin engine (the app roles can't insert into `api_keys`), so `create_api_key` gets its session from the caller.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: audit log with masking and hashed API keys`.

---

### Task 5: Read features (customers, orders, stock) and Pydantic outputs

**Files:**
- Create: `src/storeops/customers.py`, `src/storeops/orders.py` (read part)
- Modify: `src/storeops/models.py` (add output models)
- Test: `tests/integration/test_read_features.py`

**Interfaces:**
- Consumes: ORM, policy (`OrderFacts`, `line_return_status`), audit masking, factories
- Produces (Pydantic v2 models in `models.py`):
  - `CustomerMatch(id: int, full_name: str, email_masked: str, order_count: int)`
  - `CustomerSearchResult(items: list[CustomerMatch], next_offset: int | None)`
  - `OrderSummary(number: str, placed_at: datetime, status: OrderStatus, total_cents: int)`
  - `CustomerDetail(id: int, full_name: str, email: str, phone: str, created_at: datetime, recent_orders: list[OrderSummary])`
  - `OrderLineOut(sku: str, name: str, quantity: int, unit_price_cents: int, returned_qty: int, returnable_qty: int, not_returnable_reason: str | None, changed_mind_allowed: bool)`
  - `NoteOut(created_at: datetime, actor: str, body: str)`, `ReturnOut(id: int, created_at: datetime, reason: ReturnReason, refund_cents: int)`
  - `OrderDetail(number: str, customer_id: int, status: OrderStatus, placed_at, shipped_at, delivered_at: datetime | None, carrier: str | None, tracking_number: str | None, total_cents: int, lines: list[OrderLineOut], notes: list[NoteOut], returns: list[ReturnOut])`
  - `StockItem(sku: str, name: str, category: Category, price_cents: int, stock_qty: int)`, `StockResult(items: list[StockItem])`
- Functions:
  - `customers.find_customers(session: Session, query: str, limit: int, offset: int) -> CustomerSearchResult`: exact order number → that order's customer; otherwise case-insensitive `ILIKE` on email or name with `%`, `_` and `\` escaped; ordered by id; `next_offset` set when more rows exist
  - `customers.get_customer(session: Session, customer_id: int) -> CustomerDetail` (5 most recent orders; `NotFound`)
  - `orders.load_order_facts(session: Session, order_number: str, *, lock: bool = False) -> tuple[Order, OrderFacts]` (`NotFound`; `lock=True` uses `SELECT … FOR UPDATE` on the order and its items)
  - `orders.get_order(session: Session, order_number: str, now: datetime, window_days: int) -> OrderDetail`
  - `orders.check_stock(session: Session, sku: str | None, query: str | None, limit: int) -> StockResult` (exactly one of sku/query is required, else `PolicyViolation`)

- [ ] **Step 1: Write failing tests:**
  - `test_find_customer_by_email_fragment_masks_email`
  - `test_find_customer_by_order_number_returns_owner`
  - `test_find_customer_treats_wildcards_literally` (query `"%"` matches nobody when no name contains `%`)
  - `test_find_customer_paginates` (`limit=2` over 3 matches → `next_offset == 2`; the second page has `next_offset is None`)
  - `test_get_customer_returns_five_most_recent_orders`
  - `test_get_customer_unknown_id_raises_not_found`
  - `test_get_order_shows_returnable_qty_and_reason` (an order delivered 45 days ago → `returnable_qty == 0`, reason mentions "30 days")
  - `test_check_stock_by_sku_and_by_query`, `test_check_stock_requires_exactly_one_filter`
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the read functions.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: customer, order and stock lookups`.

---

### Task 6: Order notes (idempotent write)

**Files:**
- Create: `src/storeops/notes.py`
- Modify: `src/storeops/models.py` (add `NoteResult(note_id: int, created: bool)`)
- Test: `tests/integration/test_notes.py`

**Interfaces:**
- Produces: `notes.add_order_note(session: Session, order_number: str, body: str, idempotency_key: str, actor: str, now: datetime) -> NoteResult`. `INSERT … ON CONFLICT (actor, idempotency_key) DO NOTHING`, then select. The same key with the same body returns `created=False`; the same key with a different body raises `ConflictError`.

- [ ] **Step 1: Write failing tests:** `test_note_added`, `test_same_key_returns_same_note_without_duplicate` (count stays 1), `test_same_key_different_body_conflicts`, `test_note_on_unknown_order_not_found`
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: idempotent order notes`.

---

### Task 7: Returns, cancellations and two-step confirm

**Files:**
- Create: `src/storeops/returns.py`, `src/storeops/confirm.py`
- Modify: `src/storeops/orders.py` (cancel logic), `src/storeops/models.py`
- Test: `tests/integration/test_confirm_flow.py`

**Interfaces:**
- Consumes: `load_order_facts`, `evaluate_return`, `evaluate_cancel`, `Principal`
- Produces (models):
  - `ReturnItemIn(sku: str, quantity: int)` (quantity 1–100), `ReturnRequest(order_number: str, items: list[ReturnItemIn], reason: ReturnReason)` (items 1–20)
  - `CancelRequest(order_number: str, reason: str)` (1–500 chars)
  - `PreviewLine(sku: str, name: str, quantity: int, unit_price_cents: int)`
  - `ActionPreview(action: ActionKind, order_number: str, refund_cents: int, items: list[PreviewLine], restock: bool, confirmation_token: str, expires_at: datetime, message: str)`. The message says to show this to the human and to call `confirm_action` only after they agree.
  - `ActionResult(action: ActionKind, record_id: int, order_number: str, refund_cents: int, restocked: bool, replayed: bool)`
- Functions:
  - `returns.preview_return(session: Session, req: ReturnRequest, now: datetime, window_days: int) -> ReturnDecision`
  - `returns.execute_return(session: Session, req: ReturnRequest, actor: str, now: datetime, window_days: int) -> ActionResult`: locks the order, re-evaluates, inserts return + items, bumps `returned_qty`, restocks if needed
  - `orders.preview_cancel(session: Session, req: CancelRequest) -> CancelDecision`
  - `orders.execute_cancel(session: Session, req: CancelRequest, actor: str, now: datetime) -> ActionResult`: locks, re-evaluates, sets `cancelled`, restocks, inserts a cancellation
  - `confirm.stage_return(session: Session, req: ReturnRequest, principal: Principal, now: datetime, settings: Settings) -> ActionPreview`
  - `confirm.stage_cancel(session: Session, req: CancelRequest, principal: Principal, now: datetime, settings: Settings) -> ActionPreview`
  - `confirm.confirm_action(session: Session, token: str, principal: Principal, now: datetime, settings: Settings) -> ActionResult`: `SELECT … FOR UPDATE` on the pending row; unknown token, other actor or expired → `ConfirmationInvalid`; already consumed by the same actor → stored result with `replayed=True`; otherwise dispatch on `action`, store `result` and `consumed_at`. If execution raises `PolicyViolation`, the transaction rolls back and the token stays unconsumed.

Write tools must go through `confirm.py`; `returns.py`/`orders.py` never create tokens.

- [ ] **Step 1: Write failing tests:**
  - `test_return_preview_changes_nothing` (stock and `returned_qty` unchanged; a token is returned and `expires_at = now + 300s`)
  - `test_confirm_executes_return_and_restocks_for_changed_mind`
  - `test_damaged_return_is_not_restocked`
  - `test_confirm_twice_replays_same_result` (second call `replayed=True`, one return row)
  - `test_confirm_by_other_actor_rejected`, `test_expired_token_rejected` (now + 301 s), `test_unknown_token_rejected`
  - `test_confirm_rechecks_policy_after_state_change` (stage two returns for the last unit; confirm the first; the second → `PolicyViolation`, its token's `consumed_at is None`)
  - `test_cancel_placed_order_restocks_all_items`; `test_cancel_shipped_order_rejected_at_preview`
  - `test_concurrent_confirm_executes_once`: two threads, each with its own `Session(engines.write)`, confirm the same token → exactly one return row, one result has `replayed=True`
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: returns and cancellations with two-step confirm`.

---

### Task 8: Seed data and bootstrap command

**Files:**
- Create: `src/storeops/seed.py`
- Modify: `src/storeops/bootstrap.py`
- Test: `tests/integration/test_seed_and_bootstrap.py`

**Interfaces:**
- Produces:
  - `seed.is_seeded(session: Session) -> bool`
  - `seed.seed(session: Session, now: datetime, rng_seed: int = 42) -> None`: ~50 customers, ~30 products (each `Category` present, `cutlery` included), ~200 random orders numbered from `SHK-1100` across every status, with deliveries spread from 1 to 90 days ago. Emails use `@example.com`, phones `555-01NN`. Fixed reference orders:
    - `SHK-1042`: delivered 5 days ago, 1 × "Electric Kettle 1.7L" (appliances)
    - `SHK-1043`: delivered 45 days ago (outside the window)
    - `SHK-1044`: status `placed` (cancellable)
    - `SHK-1045`: delivered 3 days ago, 1 × "Chef's Knife 20cm" (cutlery)
  - `bootstrap.wait_for_db(url: str, timeout_s: int) -> None`: tenacity exponential backoff until `SELECT 1` succeeds; on timeout raises `SystemExit(1)` with "database not reachable after N s"
  - `bootstrap.run_bootstrap(settings: Settings, now: datetime) -> None`: wait → migrate → ensure_login_roles → seed if empty → `create_api_key(name=settings.bootstrap_api_key_name, scopes={read, write}, key=settings.bootstrap_api_key)` when set

- [ ] **Step 1: Write failing tests:**
  - `test_seed_is_deterministic` (two seeds into clean DBs give the same customer emails)
  - `test_seed_data_is_fictional` (every email ends with `@example.com`; every phone matches `^555-01\d\d$`)
  - `test_reference_orders_exist_with_expected_state` (SHK-1042 returnable, SHK-1043 not, SHK-1044 placed, SHK-1045 cutlery)
  - `test_bootstrap_is_idempotent` (running twice → same row counts, key still verifies)
  - `test_wait_for_db_times_out_with_clear_message` (unreachable port, `timeout_s=2` → `SystemExit` whose message contains "not reachable")
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: deterministic synthetic seed and bootstrap`.

---

### Task 9: MCP server, tool edge, stdio and CLI

**Files:**
- Create: `src/storeops/server.py`, `src/storeops/cli.py`
- Test: `tests/integration/test_tools_contract.py`, `tests/integration/test_stdio.py`

**Interfaces:**
- Consumes: all feature modules, `auth`, `audit`, `confirm`
- Produces:
  - `server.build_server(settings: Settings, engines: Engines) -> FastMCP` registering exactly: `find_customer`, `get_customer`, `get_order`, `check_stock` (read) and `add_order_note`, `create_return`, `cancel_order`, `confirm_action` (write)
  - `server.principal_for(ctx: Context, settings: Settings) -> Principal`: when `ctx.request_context.request` is None → `stdio_principal(settings)`, else `request.state.principal` (missing → `PermissionDenied`)
  - The tool edge (private helper in `server.py`) runs every tool the same way: new `request_id` (uuid4 hex) → resolve the principal → `require_scope` → `anyio.to_thread.run_sync` the feature call inside `with Session(engine) as s, s.begin():` (read engine for read tools, write engine for write tools) → audit row (`ok`/`preview`) in the same transaction → JSON log line (`request_id, actor, tool, latency_ms, outcome`). On `StoreOpsError`: audit `denied` (PermissionDenied) or `error` in a separate transaction on the read engine, then `raise ToolError(str(e))`. On any other exception: log with the trace, audit `error`, `raise ToolError(f"internal error (request {request_id})")`.
  - Tool descriptions (docstrings) are written for the model. `create_return`/`cancel_order` say: "Returns a preview only. Show it to the human and call confirm_action only after they explicitly agree." Note bodies are described as untrusted customer/agent text.
  - `cli.main(argv: list[str] | None = None) -> None` (argparse) with subcommands `serve --transport {stdio,http}`, `bootstrap`, `create-key --name NAME --scopes read[,write]` (prints the key once). Logging setup: stdlib JSON formatter to **stderr**, level from settings.

- [ ] **Step 1: Write failing tests** using `mcp.shared.memory.create_connected_server_and_client_session(server._mcp_server)` over a seeded DB:
  - `test_lists_exactly_eight_tools`
  - `test_find_customer_happy_path`, `test_get_order_not_found_is_tool_error`
  - `test_invalid_input_is_tool_error` (`create_return` with `quantity=0`)
  - `test_write_tool_denied_with_read_only_scope` (`STDIO_SCOPES=read` → `isError`, audit row with outcome `denied`)
  - `test_full_ticket_flow` (find → get_order SHK-1042 → create_return damaged → confirm_action → get_order shows the return; audit has `preview` then `ok`)
  - `test_internal_error_hides_details` (monkeypatch a feature function to raise `RuntimeError("boom")` → message contains "internal error" and not "boom")
  - `test_stdio_server_lists_tools` in `test_stdio.py`: `mcp.client.stdio.stdio_client` spawns `[sys.executable, "-m", "storeops.cli", "serve", "--transport", "stdio"]` with the test DB env → `list_tools()` returns 8 tools
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** `server.py` and `cli.py` (plus `if __name__ == "__main__": main()  # pragma: no cover`). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: MCP tools with scoped, audited tool edge and CLI`.

---

### Task 10: HTTP transport: auth, rate limit, health

**Files:**
- Create: `src/storeops/http.py`
- Modify: `src/storeops/cli.py` (`serve --transport http` runs uvicorn on `settings.host:port`)
- Test: `tests/unit/test_rate_limit.py`, `tests/integration/test_http.py`

**Interfaces:**
- Produces:
  - `http.RateLimiter(limit_per_minute: int)` with `allow(key: str, now: float) -> bool` (fixed 60 s window per key)
  - `http.build_app(settings: Settings, engines: Engines) -> Starlette`: uses `build_server(...).streamable_http_app()` (MCP endpoint at `/mcp`), adds `GET /health` (no auth; `SELECT 1` on the read engine → 200 `{"status":"ok"}`, or 503 `{"status":"unavailable"}`), and pure-ASGI middleware on `/mcp` only: `parse_bearer` → `verify_api_key` (read engine, in a thread) → 401 JSON `{"error":"invalid or missing API key"}` with `WWW-Authenticate: Bearer`; then rate limit per actor → 429 with `Retry-After`; then sets `scope["state"]["principal"]`. The app lifespan runs the MCP session manager.

- [ ] **Step 1: Write failing tests:**
  - unit: `test_rate_limiter_allows_up_to_limit_then_blocks`, `test_rate_limiter_resets_next_window`, `test_rate_limiter_is_per_key`
  - integration (Starlette `TestClient` or `httpx` + the SDK `streamablehttp_client` against uvicorn on a free port in a thread):
    - `test_health_ok_without_auth`, `test_health_503_when_db_down` (engines pointing at a closed port)
    - `test_malformed_auth_headers_return_401` (parametrized: missing, `"Bearer"`, `"Basic x"`, `"Bearer  "`, `"Bearer a b"`, unknown key, revoked key)
    - `test_rate_limit_returns_429` (`RATE_LIMIT_PER_MINUTE=2`, third request → 429)
    - `test_read_only_key_cannot_call_write_tool_over_http` (tool result `isError`; audit actor equals the key name; transport `http`)
    - `test_http_ticket_flow_with_valid_key` (list_tools → 8; get_order SHK-1042)
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: Streamable HTTP transport with API keys, rate limit and health`.

---

### Task 11: Container, Compose and end-to-end test

**Files:**
- Create: `Dockerfile`, `compose.yaml`, `tests/e2e/test_ticket_e2e.py`, `scripts/smoke.py`

**Interfaces:**
- Produces:
  - Image: multi-stage on `python:3.12-slim-bookworm` (pinned minor) + `ghcr.io/astral-sh/uv:<pinned>` for the build; runtime holds `.venv`, `src`, `migrations`, `alembic.ini`; user `app` (uid 10001); `ENV TRANSPORT=http HOST=0.0.0.0`; `EXPOSE 8000`; `HEALTHCHECK` with Python `urllib` on `http://127.0.0.1:8000/health`; `CMD ["storeops", "serve", "--transport", "http"]`
  - `compose.yaml`: `postgres` (`postgres:16-alpine`, healthcheck `pg_isready`, admin creds from `.env`), `migrate` (same image, `command: storeops bootstrap`, `depends_on: postgres healthy`), `app` (`depends_on: migrate completed_successfully`, port `8000:8000`, `env_file: .env` with DB host overridden to `postgres`)
  - `scripts/smoke.py --url URL --key KEY [--timeout 120]`: retries `/health` until 200, then over Streamable HTTP asserts `list_tools` has 8 tools and `get_order("SHK-1042")` succeeds; exit 0/1
  - `tests/e2e/test_ticket_e2e.py` (marker `e2e`, skipped unless `STOREOPS_URL` and `STOREOPS_API_KEY` are set): `test_happy_ticket` (find → order → return preview → confirm) and `test_return_outside_window_rejected` (SHK-1043 → `isError`, message mentions "30 days")

- [ ] **Step 1: Write** the e2e test and `smoke.py`.
- [ ] **Step 2: Build and run:** `cp .env.example .env && docker compose up -d --build --wait` → `app` healthy.
- [ ] **Step 3: Run** `STOREOPS_URL=http://localhost:8000 STOREOPS_API_KEY=sok_local_development_key_not_secret uv run pytest -m e2e tests/e2e -v --no-cov` → PASS; `uv run python scripts/smoke.py --url http://localhost:8000 --key sok_local_development_key_not_secret` → exit 0.
- [ ] **Step 4: Verify non-root:** `docker compose exec app id -u` → `10001`.
- [ ] **Step 5: Commit** `build: Dockerfile, compose and end-to-end ticket test`.

---

### Task 12: CI and dependency updates

**Files:**
- Create: `.github/workflows/ci.yml`, `.github/dependabot.yml`

**Interfaces:**
- `ci.yml` on push + pull_request, ubuntu-latest, `timeout-minutes: 15`: checkout → `astral-sh/setup-uv@v6` (cache on) → `uv sync --locked` → `uv run ruff check .` → `uv run ruff format --check .` → `uv run mypy` → `uv run pytest` (coverage gate) → `gitleaks/gitleaks-action@v2` (full history, `fetch-depth: 0`) → `cp .env.example .env && docker compose up -d --build --wait` → e2e pytest as in Task 11 → `docker compose down -v` (always).
- `dependabot.yml`: weekly for `pip` (uv), `docker`, `github-actions`.

- [ ] **Step 1: Write** both files.
- [ ] **Step 2: Verify locally** that each command in the workflow passes in order (same commands as Tasks 1–11).
- [ ] **Step 3: Commit** `ci: lint, types, tests, gitleaks, image build and e2e`.

CI runs for the first time when the repository is pushed, which is a separate step that needs approval.

---

### Task 13: Azure infrastructure and deploy workflow

**Files:**
- Create: `infra/main.tf`, `infra/variables.tf`, `infra/outputs.tf`, `.github/workflows/deploy.yml`

**Interfaces:**
- Terraform providers `azurerm` (~> 4.0), `azuread` (~> 3.0), `random` (~> 3.0); local state (git-ignored).
- Variables: `subscription_id` (no default), `location` (default `"eastus"`), `github_repo` (default `"vivektmore/storeops-mcp"`), `bootstrap_api_key` (sensitive, no default), `image` (default a public placeholder such as `mcr.microsoft.com/k8se/quickstart:latest`; the only allowed non-pinned image, replaced on the first deploy), `tags` (default `{ project = "storeops-mcp", env = "prod", owner = "vivek" }`).
- Resources: `azurerm_resource_group` `rg-storeops-mcp`; `azurerm_log_analytics_workspace` (PerGB2018, 30-day retention); `azurerm_container_app_environment`; `random_password` × 3 (admin, read, write); `azurerm_container_app` `ca-storeops-mcp`: revision mode Single, `min_replicas = 0`, `max_replicas = 1`, external ingress on 8000, `EmptyDir` volume for Postgres data, containers `postgres` (`postgres:16-alpine`) and `app` (`var.image`, `command = ["sh","-c","storeops bootstrap && storeops serve --transport http"]`), DB URLs and the bootstrap key as Container App secrets pointing at `localhost:5432`, a startup probe on `/health`, and `lifecycle { ignore_changes = [template[0].container[1].image] }` (index of the app container); `azuread_application` + `azuread_service_principal` + `azuread_application_federated_identity_credential` (subject `repo:${var.github_repo}:environment:production`); `azurerm_role_assignment` Contributor on the resource group. All taggable resources get `var.tags`.
- Outputs: `app_url`, `azure_client_id`, `azure_tenant_id`, `azure_subscription_id`.
- `deploy.yml` on `push: tags: ["v*"]` and `workflow_dispatch`:
  - job `image` (`packages: write`): build and push `ghcr.io/vivektmore/storeops-mcp:<version>` and `:sha-<sha>`
  - job `deploy` (`environment: production`, `id-token: write`): `azure/login@v2` with secrets `AZURE_CLIENT_ID`/`AZURE_TENANT_ID`/`AZURE_SUBSCRIPTION_ID` → `az containerapp update -n ca-storeops-mcp -g rg-storeops-mcp --container-name app --image ghcr.io/vivektmore/storeops-mcp:sha-<sha>` → `uv run python scripts/smoke.py --url <app_url> --key ${{ secrets.STOREOPS_API_KEY }} --timeout 180`

- [ ] **Step 1: Write** the Terraform files; run `terraform -chdir=infra fmt -check` and `terraform -chdir=infra init -backend=false && terraform -chdir=infra validate` → "Success!".
- [ ] **Step 2: Write** `deploy.yml`.
- [ ] **Step 3: Commit** `ci: Azure Container Apps infrastructure and deploy workflow`.

`terraform apply`, making the GHCR package public and the first tagged deploy are manual steps that each need approval. They aren't part of this task.

---

### Task 14: Documentation (README, ADRs, CLAUDE.md)

**Files:**
- Create: `docs/adr/0001-transports-and-api-keys.md`, `0002-two-step-confirmation-tokens.md`, `0003-postgres-for-everything.md`, `0004-azure-postgres-sidecar.md`, `0005-least-privilege-db-roles.md`, `CLAUDE.md`
- Modify: `README.md` (full rewrite)

**Interfaces:**
- ADRs: MADR-lite (Status, Date, Context, Decision, Alternatives considered, Consequences), under one page each, with content from spec §4, §7, §8, §12, §15. ADR 0001 names OAuth 2.1 as the revisit trigger. ADR 0004 covers the reset on cold start, the ~10–20 s cold start, the max 1 replica (in-memory rate limit) and the secrets in local Terraform state.
- README, in this order: title + one-line value statement; recording section (added once the recording exists; until then, omit it rather than link a missing file); what it does (3–5 bullets); architecture (Mermaid: MCP client → stdio | HTTP (API key, rate limit) → tool edge (scope check, audit) → business modules → policy → Postgres) + 3 lines; quick start (`cp .env.example .env`, `docker compose up`, the Claude Code MCP config snippet for stdio and for HTTP); what breaks and how it's handled (confirm retry → replay, expired token, read-only key tries a refund, outside return window, state changed since preview, rate limit 429, DB down → `/health` 503, DB slow to start → bootstrap waits up to 60 s); numbers (test count, coverage %, cold start; each with the date measured, taken from real runs); tech stack with CI, license and Python badges; project structure; design decisions (ADR links, one line each); possible next steps (OAuth 2.1, payment gateway, restock tools, read-only key hiding write tools, managed Postgres); the fictional-business notice line; contact line.
- `CLAUDE.md` (< 80 lines): purpose in 2 lines + notice; exact commands (setup `uv sync`, run, test, e2e, lint, type-check, migrate/bootstrap, create-key); a layout map; conventions ("write tools go through `confirm.py`", "feature functions take a Session and never commit", "time is passed in as `now`", "stdout is reserved for MCP in stdio mode", "no LLM calls"); don'ts (secrets, real names or data, new dependencies without a reason, editing applied migrations); definition of done (ruff + mypy + tests pass; ADR/README updated when behaviour or a decision changes).

- [ ] **Step 1: Write** the ADRs and CLAUDE.md.
- [ ] **Step 2: Write** the README, then run every command in it from a clean clone of the local repo (`git clone . ../storeops-check && cd ../storeops-check && cp .env.example .env && docker compose up -d --build --wait`) → healthy. Remove the clone afterwards.
- [ ] **Step 3: Wording check:** every committed file reads as product documentation, with the notice line as the only mention of the fictional business.
- [ ] **Step 4: Full gate:** `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest` → all pass, coverage ≥ 80%. Record the real test count and coverage in the README numbers section.
- [ ] **Step 5: Commit** `docs: README, ADRs and CLAUDE.md`.
