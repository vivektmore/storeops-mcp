# 0003. Postgres for data, tokens, audit log and API keys
- Status: Accepted
- Date: 2026-12-11

## Context
The server needs business data, pending confirmations, an audit trail and API keys. Each could live in its own system, but the service is small and every extra system must be run, secured, tested and paid for.

## Decision
Postgres holds all of it: business tables, `pending_actions`, `audit_log` and `api_keys`. SQLAlchemy 2.0 is the data layer and Alembic owns the schema. One transaction per tool call covers the change and its audit row, so a change and its record commit or roll back together.

## Alternatives considered
- Redis for tokens and rate limits: a second service for data that is short-lived and small.
- A separate log store for audit: loses the single transaction and adds operations work.

## Consequences
- One container to run locally and in tests (Testcontainers uses the real database and real migrations).
- Rate-limit counters stay in process memory, which limits the deployment to one replica (ADR 0004).
- Revisit if the data outgrows one Postgres or several replicas are needed.
