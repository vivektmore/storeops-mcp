# 0001. stdio and Streamable HTTP with bearer API keys
- Status: Accepted
- Date: 2026-12-11

## Context
The server has to work as a plain "add to my MCP config" entry on a developer machine and as a hosted endpoint. Hosted use needs authentication that maps to the read and write scopes. A full OAuth 2.1 flow is a large surface to build and test, and only web connectors (claude.ai, ChatGPT) require it.

## Decision
One server, tools defined once, two transports chosen by `storeops serve --transport stdio|http`.
- **stdio:** no authentication, because there is one local user. Actor and scopes come from `STDIO_ACTOR` and `STDIO_SCOPES`.
- **HTTP:** `Authorization: Bearer <key>` on every request except `GET /health`. Only the SHA-256 hash of a key is stored, with its scopes. Missing, invalid or revoked keys get 401. Keys are created with `storeops create-key`.
- **Rate limit:** a fixed window per key (`RATE_LIMIT_PER_MINUTE`), counted in process memory, applied after authentication.
- **Host-header (DNS-rebinding) protection:** the SDK turns it on for localhost binds and it stays on there. In the container the server binds `0.0.0.0` and the check is off, because a browser-based rebinding attack still cannot call `/mcp` without a valid bearer key.

## Alternatives considered
- OAuth 2.1 (for example Entra ID) on HTTP: works as a web connector, but much more auth code to build and verify.
- HTTP only: one code path, but local use would need a proxy instead of a direct stdio entry.

## Consequences
- Claude Code, Claude Desktop (via stdio) and MCP Inspector work; claude.ai and ChatGPT web connectors do not.
- The in-memory limiter is per process, so it is only correct with one replica (see ADR 0004). Unauthenticated requests are rejected with 401 before they reach it and are not rate limited.
- Revisit when a client needs a web connector: that is the trigger for OAuth 2.1.
