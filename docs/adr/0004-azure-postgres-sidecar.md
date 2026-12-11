# 0004. Azure Container Apps with a Postgres sidecar
- Status: Accepted
- Date: 2026-12-11

## Context
The hosted instance should cost close to nothing when idle and be recreated in minutes. A managed Postgres server would be the largest line in the bill for a small, fully seeded data set.

## Decision
One Container App with two containers: the app and a `postgres:16-alpine` sidecar reached on `localhost`. Postgres data sits on an ephemeral volume. Replicas: minimum 0, maximum 1. On each start the app container runs `storeops bootstrap` (wait for the database, migrate, create roles, seed, register the API key) and then `storeops serve`, explicitly and not at import time. Infrastructure is Terraform (`infra/`) with local state; images come from GHCR; the deploy workflow authenticates to Azure with OIDC.

## Alternatives considered
- Managed Postgres Flexible Server: durable data, but a standing monthly cost for no benefit with synthetic data.
- Persistent file share for Postgres: slow and fragile for a database.

## Consequences
- **Data resets** whenever the replica restarts or scales to zero, and the seed is applied again.
- **Cold start takes roughly 10 to 20 seconds** (database start, migrate, seed); the startup probe allows about 105 seconds. This is an estimate, not yet a measurement.
- **At most one replica**, which is what makes the in-memory rate limiter correct.
- **Secrets are in Terraform state**: the bootstrap API key and database passwords. State is local and git-ignored; do not commit or share it.
- Revisit with a managed database if the data has to survive restarts or traffic needs several replicas.
