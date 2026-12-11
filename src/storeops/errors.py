"""Domain errors. Messages are written to be shown to the model and the human, so keep them safe."""


class StoreOpsError(Exception):
    """Base class; str(error) never contains internals."""


class NotFound(StoreOpsError):
    """The requested customer, order or product does not exist."""


class PolicyViolation(StoreOpsError):
    """The request breaks a store rule (return window, quantities, order status)."""


class PermissionDenied(StoreOpsError):
    """The caller's scope does not allow this tool."""


class ConfirmationInvalid(StoreOpsError):
    """The confirmation token is unknown, expired, used, or does not match the request."""


class ConflictError(StoreOpsError):
    """The request clashes with current state, such as a reused idempotency key."""
