# 0005. Two database roles and an append-only audit log
- Status: Accepted
- Date: 2026-12-11

## Context
Read tools must not be able to change data even if one has a bug, and the audit log is only worth trusting if the application cannot rewrite it.

## Decision
Migrations (run as the owner role, in a separate step) create two group roles:
- `storeops_read`: SELECT on business tables and `api_keys`; INSERT on `audit_log`.
- `storeops_write`: the same, plus INSERT on returns, cancellations, notes and pending actions, and column-level UPDATE only on `products.stock_qty`, `orders.status`, `order_items.returned_qty` and `pending_actions.consumed_at, result`.

Neither role can UPDATE or DELETE `audit_log`. The login users the server uses (`storeops_app_read`, `storeops_app_write`) are members of these roles and are created by `storeops bootstrap`. Read tools use the read engine, write tools the write engine. The admin URL is used for migrations and seeding only. The grants are covered by integration tests against a real database.

## Alternatives considered
- One application role: simpler, but a read tool bug could write, and the audit log could be edited.
- Row-level security: more moving parts than this schema needs.

## Consequences
- Authorisation is enforced twice: at the tool edge (scopes) and by the database.
- Changing a write path means a migration that also changes the grants.
- A failed or denied call is audited on the read engine in its own transaction, since the tool's transaction has rolled back.
