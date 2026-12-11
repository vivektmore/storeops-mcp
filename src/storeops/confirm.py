"""Two-step confirmation: write tools stage a preview here and only `confirm_action` executes."""

import secrets
from datetime import datetime, timedelta
from typing import assert_never

from sqlalchemy import select
from sqlalchemy.orm import Session

from storeops.auth import Principal
from storeops.config import Settings
from storeops.db import PendingAction
from storeops.errors import ConfirmationInvalid
from storeops.models import (
    ActionKind,
    ActionPreview,
    ActionResult,
    CancelRequest,
    PreviewLine,
    ReturnRequest,
)
from storeops.orders import execute_cancel, preview_cancel
from storeops.policy import CancelDecision, ReturnDecision
from storeops.returns import execute_return, preview_return

PREVIEW_MESSAGE = (
    "Preview only. Show this to the human; call confirm_action with the confirmation_token "
    "only after they explicitly agree. Nothing has changed yet."
)


def _stage(
    session: Session,
    kind: ActionKind,
    req: ReturnRequest | CancelRequest,
    decision: ReturnDecision | CancelDecision,
    principal: Principal,
    now: datetime,
    settings: Settings,
) -> ActionPreview:
    token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(seconds=settings.confirm_token_ttl_seconds)
    session.add(
        PendingAction(
            token=token,
            action=kind,
            args=req.model_dump(mode="json"),
            actor=principal.actor,
            expires_at=expires_at,
        )
    )
    session.flush()
    return ActionPreview(
        action=kind,
        order_number=req.order_number,
        refund_cents=decision.refund_cents,
        items=[
            PreviewLine(
                sku=line.sku, name=line.name, quantity=qty, unit_price_cents=line.unit_price_cents
            )
            for line, qty in decision.lines
        ],
        restock=True if isinstance(decision, CancelDecision) else decision.restock,
        confirmation_token=token,
        expires_at=expires_at,
        message=PREVIEW_MESSAGE,
    )


def stage_return(
    session: Session, req: ReturnRequest, principal: Principal, now: datetime, settings: Settings
) -> ActionPreview:
    decision = preview_return(session, req, now, settings.return_window_days)
    return _stage(session, ActionKind.RETURN, req, decision, principal, now, settings)


def stage_cancel(
    session: Session, req: CancelRequest, principal: Principal, now: datetime, settings: Settings
) -> ActionPreview:
    decision = preview_cancel(session, req)
    return _stage(session, ActionKind.CANCEL, req, decision, principal, now, settings)


def confirm_action(
    session: Session, token: str, principal: Principal, now: datetime, settings: Settings
) -> ActionResult:
    """Execute a staged action once; a repeat confirm returns the stored result."""
    # The row lock serialises concurrent confirms of one token: the loser waits, then replays.
    pending = session.scalars(
        select(PendingAction).where(PendingAction.token == token).with_for_update()
    ).one_or_none()
    if pending is None or pending.actor != principal.actor:
        # Same message for both so another actor cannot probe which tokens exist.
        raise ConfirmationInvalid("unknown confirmation token")
    if pending.consumed_at is not None:
        if pending.result is None:
            # A consumed token must never execute again, even if its stored result is missing.
            raise ConfirmationInvalid("confirmation token already used")
        return ActionResult.model_validate(pending.result).model_copy(update={"replayed": True})
    if now > pending.expires_at:
        raise ConfirmationInvalid("confirmation token expired; create a new preview")

    result: ActionResult
    if pending.action is ActionKind.RETURN:
        result = execute_return(
            session,
            ReturnRequest.model_validate(pending.args),
            principal.actor,
            now,
            settings.return_window_days,
        )
    elif pending.action is ActionKind.CANCEL:
        result = execute_cancel(
            session, CancelRequest.model_validate(pending.args), principal.actor, now
        )
    else:
        assert_never(pending.action)
    pending.consumed_at = now
    pending.result = result.model_dump(mode="json")
    return result
