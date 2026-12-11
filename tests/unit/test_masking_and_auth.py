import pytest

from storeops.audit import mask_args, mask_email, mask_phone
from storeops.auth import Principal, parse_bearer, require_scope
from storeops.errors import PermissionDenied
from storeops.models import Scope


def test_mask_email() -> None:
    assert mask_email("jane.doe@example.com") == "j***@example.com"


def test_mask_phone() -> None:
    assert mask_phone("555-0123") == "***-0123"


def test_mask_args_masks_nested_values() -> None:
    args = {
        "email": "jane.doe@example.com",
        "order_number": "SHK-1001",
        "contact": {"phone": "+1 (555) 010-0123", "tags": ["a@b.example.com", "plain"]},
        "quantity": 3,
    }
    assert mask_args(args) == {
        "email": "j***@example.com",
        "order_number": "SHK-1001",
        "contact": {"phone": "***-0123", "tags": ["a***@b.example.com", "plain"]},
        "quantity": 3,
    }


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("Bearer abc", "abc"),
        ("bearer abc", "abc"),
        ("Bearer", None),
        ("Bearer a b", None),
        ("Basic abc", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_bearer(header: str | None, expected: str | None) -> None:
    assert parse_bearer(header) == expected


def test_require_scope_denies_read_only_principal() -> None:
    principal = Principal(actor="reader", scopes=frozenset({Scope.READ}), transport="http")
    require_scope(principal, Scope.READ)
    with pytest.raises(PermissionDenied, match="does not have the 'write' scope"):
        require_scope(principal, Scope.WRITE)
