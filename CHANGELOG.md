# Changelog

All notable changes to this project are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Documentation

- Add a data retention note

## [1.1.0] - 2026-12-22

### Added

- Email the owner when the app fails (#35)
- Add kill switch, CodeQL, SBOM, Terraform updates and security policy (#34)
- Annotate all tools with MCP behaviour hints (#19)

### Changed

- Remove M8ven Score badge from README

### Fixed

- Refuse .env.example values in production; add budget alerts (#25)
- Use GitHub's immutable OIDC subject for the deploy identity (#9)

### Documentation

- Add jump links under the README video (#45)
- Order README sections by build lifecycle (#44)
- Merge the two production sections into one (#43)
- Show code scanning, SBOM, security policy and kill switch in the readiness table (#38)
- Add production readiness table and operations guide (#32)
- Add Upwork link to the hire section (#33)
- Say that a release waits for CI (#31)
- Compress the README GIF so the page loads faster (#30)
- Name the product Swanvik Store Ops MCP (#29)
- Add Production & Engineering Standards and team customization sections (#24)
- Add M8ven Score badge to README
- Extend the README GIF with the return-window refusal (#18)
- Add walkthrough video and refund GIF to the README (#17)

### Build and CI

- Pin actions to SHAs, gate deploys on CI, add pip-audit, Trivy, Terraform and banned-word checks (#26)
- Add PII log redaction and prepare workflow hardening parity (#23)
- Bump astral-sh/uv from 0.13.15 to 0.14.0 (#22)
- Bump uvicorn from 0.56.0 to 0.57.0 (#21)
- Bump astral-sh/uv from 0.13.14 to 0.13.15 (#16)
- Bump docker/build-push-action from 6 to 7 (#15)
- Bump astral-sh/setup-uv from 6 to 7 (#14)
- Bump docker/login-action from 3 to 4 (#3)
- Bump docker/setup-buildx-action from 3 to 4 (#5)
- Bump azure/login from 2 to 3 (#4)
- Bump gitleaks/gitleaks-action from 2 to 3 (#2)
- Bump actions/checkout from 4 to 7 (#1)

### Maintenance

- Set the monthly budget in the billing currency (#28)
- Standardize copyright holder name to Vivek More (#27)
- Keep Dependabot on Python 3.12 patch releases (#13)
- Keep media-src out of the Docker build context (#12)
- Ignore media-src working files (#11)

## [1.0.0] - 2026-12-11

### Added

- Streamable HTTP transport with API keys, rate limit and health
- MCP tools with scoped, audited tool edge and CLI
- Deterministic synthetic seed and bootstrap
- Returns and cancellations with two-step confirm
- Idempotent order notes
- Customer, order and stock lookups
- Audit log with masking and hashed API keys
- Schema, migration and least-privilege database roles
- Return and cancel business rules

### Fixed

- Match Terraform to Azure's Consumption workload profile and tag format (#8)
- Input limits, log level validation and audit guard
- Tighten local exposure and pin images
- Safer first apply and deploy guard
- Compose role passwords from env and rerunnable e2e
- Health connect timeout and fail-safe HTTP auth
- Harden confirm replay and lock ordering

### Documentation

- Key naming, masking scope and deploy notes
- Drop unmeasured cold-start figure from ADR 0004
- Drop unmeasured cold-start figure and tighten audit wording
- README, ADRs and CLAUDE.md
- Design and implementation plan

### Build and CI

- Keep deploy run logs free of resource details (#7)
- Allowlist the published local development key in gitleaks
- Azure Container Apps infrastructure and deploy workflow
- Lint, types, tests, gitleaks, image build and e2e
- Dockerfile, compose and end-to-end ticket test

### Maintenance

- Project skeleton and settings

