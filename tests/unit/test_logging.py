import io
import json
import logging
from collections.abc import Iterator
from pathlib import Path

import pytest

from storeops.cli import (
    JsonFormatter,
    RedactingFilter,
    configure_logging,
    redact_fields,
    redact_text,
)


def _sample_prefixed(tag: str) -> str:
    return "_".join(("sok", "unit", tag))


def _sample_value(tag: str) -> str:
    return "-".join(("unit", "sample", tag))


@pytest.fixture
def restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    root_handlers = list(root.handlers)
    root_level = root.level
    uv_loggers = [logging.getLogger(name) for name in ("uvicorn.access", "uvicorn.error")]
    uv_filters = {logger.name: list(logger.filters) for logger in uv_loggers}
    yield
    root.handlers[:] = root_handlers
    root.setLevel(root_level)
    for logger in uv_loggers:
        logger.filters[:] = uv_filters[logger.name]


def test_redact_text_strips_query_strings_secrets_and_pii() -> None:
    first_cred = _sample_prefixed("one")
    second_cred = _sample_prefixed("two")
    bearer_val = _sample_value("alpha")
    kv_val = _sample_value("beta")
    kv_pair = "=".join(("password", kv_val))
    raw = (
        f'127.0.0.1:5000 - "GET /mcp?k={first_cred}&email=jane@example.com HTTP/1.1" 200 '
        f"Authorization: Bearer {bearer_val} {kv_pair} {second_cred} "
        "jane.doe@example.com 555-0142 +1 (555) 010-0123 order SHK-1042"
    )
    scrubbed = redact_text(raw)
    assert first_cred not in scrubbed
    assert second_cred not in scrubbed
    assert bearer_val not in scrubbed
    assert kv_val not in scrubbed
    assert "jane@example.com" not in scrubbed
    assert "jane.doe@example.com" not in scrubbed
    assert "555-0142" not in scrubbed
    assert "010-0123" not in scrubbed
    assert "GET /mcp HTTP/1.1" in scrubbed
    assert "127.0.0.1:5000" in scrubbed
    assert "SHK-1042" in scrubbed


def test_redact_fields_masks_sensitive_keys_and_nested_values() -> None:
    sample_alpha = _sample_value("alpha")
    bearer_header = f"Bearer {sample_alpha}"
    scrubbed = redact_fields(
        {
            "email": "jane.doe@example.com",
            "phone": "555-0142",
            "authorization": bearer_header,
            "order_number": "SHK-1042",
            "nested": {"note": "Contact bob@example.com", "items": ["555-0199", 2]},
        }
    )
    assert scrubbed == {
        "email": "[REDACTED]",
        "phone": "[REDACTED]",
        "authorization": "[REDACTED]",
        "order_number": "SHK-1042",
        "nested": {"note": "Contact [REDACTED_EMAIL]", "items": ["[REDACTED_PHONE]", 2]},
    }


@pytest.mark.usefixtures("restore_logging")
def test_configure_logging_redacts_json_output_and_uvicorn_access() -> None:
    configure_logging("INFO")
    configure_logging("INFO")

    root_handler = logging.getLogger().handlers[0]
    assert isinstance(root_handler, logging.StreamHandler)
    assert isinstance(root_handler.formatter, JsonFormatter)
    stream = io.StringIO()
    root_handler.setStream(stream)

    query_val = _sample_value("gamma")
    err_cred = _sample_prefixed("three")
    field_cred = _sample_prefixed("four")

    uv_access = logging.getLogger("uvicorn.access")
    assert sum(isinstance(f, RedactingFilter) for f in uv_access.filters) == 1
    uv_access.info(
        '%s - "%s %s HTTP/%s" %d',
        "127.0.0.1:8000",
        "POST",
        f"/mcp?q={query_val}",
        "1.1",
        200,
    )

    app_logger = logging.getLogger("storeops.tools")
    try:
        raise RuntimeError(f"failed for jane.doe@example.com using {err_cred}")
    except RuntimeError:
        app_logger.exception(
            "tool failed",
            extra={"fields": {"request_id": "req-1", "api_key": field_cred}},
        )

    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert len(lines) == 2

    access_line = lines[0]
    assert access_line["message"] == '127.0.0.1:8000 - "POST /mcp HTTP/1.1" 200'
    assert query_val not in access_line["message"]

    error_line = lines[1]
    assert error_line["request_id"] == "req-1"
    assert error_line["api_key"] == "[REDACTED]"
    assert "jane.doe@example.com" not in str(error_line["exception"])
    assert err_cred not in str(error_line["exception"])
    assert field_cred not in json.dumps(error_line)


def test_an_error_line_matches_the_failure_alert() -> None:
    record = logging.LogRecord("app", logging.ERROR, __file__, 1, "broken", None, None)
    text = '"level": "ERROR"'
    assert text in JsonFormatter().format(record)
    assert text in Path("infra/main.tf").read_text(encoding="utf-8")
