# 0002. Two-step confirmation with server-stored tokens
- Status: Accepted
- Date: 2026-12-11

## Context
Returns and cancellations move money and stock. An assistant can mis-read a ticket or retry a call, so a single tool call must never apply a destructive change.

## Decision
`create_return` and `cancel_order` only validate and store a preview: the arguments go into `pending_actions` with a random single-use token (32 bytes, URL-safe), the caller's identity and an expiry (`CONFIRM_TOKEN_TTL_SECONDS`, default 300). `confirm_action` executes it.
- The arguments live on the server, so the model cannot change them between preview and confirm.
- A token is bound to the actor that created it.
- Confirming a consumed token again, by the same actor, returns the stored result, so a retry never double-applies. Another actor, an unknown token or an expired token gets a clear error.
- Business rules are re-checked inside the confirm transaction, because stock and order status may have changed since the preview.
- Tool descriptions tell the model to show the preview to the human and call `confirm_action` only after they agree.
- `add_order_note` is the only tool with an explicit `idempotency_key`; for destructive actions the token is the idempotency key.

## Alternatives considered
- MCP elicitation (the client asks the human): clients support it unevenly, and the server could not enforce it.
- Trusting the model to ask first: not enforceable.

## Consequences
- Every destructive action costs two calls, and the preview step is easy to show to a human.
- Previews that are never confirmed stay as rows until they are cleaned up; a cleanup job is not part of this build.
