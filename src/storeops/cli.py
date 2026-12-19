"""Command line: serve the MCP server, bootstrap the database, create API keys."""

import argparse
import json
import logging
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime

import uvicorn
from sqlalchemy.orm import Session

from storeops.auth import create_api_key
from storeops.bootstrap import run_bootstrap
from storeops.config import load_settings
from storeops.db import make_admin_engine, make_engines
from storeops.http import build_app
from storeops.models import Scope
from storeops.server import build_server

_REDACTED = "[REDACTED]"
_SENSITIVE_FIELD_KEYS = {
    "api_key",
    "authorization",
    "body",
    "email",
    "password",
    "phone",
    "secret",
    "token",
}
_QUERY_PATTERN = re.compile(r"(/[^\s\"'?#]*)\?[^\s\"'#]+")
_AUTH_SCHEME_PATTERN = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+")
_SENSITIVE_KV_PATTERN = re.compile(
    r"(?i)\b(authorization|api[_-]?key|password|secret)(\s*[:=]\s*)"
    r"(?!bearer\b|basic\b)[^\s,;\"']+"
)
_KEY_PATTERN = re.compile(r"\bsok_[A-Za-z0-9_-]+")
_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_PATTERN = re.compile(
    r"(?<![\d.])"
    r"(?:(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)[\s.-]?|\d{3}[\s.-])\d{3}[\s.-]\d{4}"
    r"|\+\d{1,3}(?:[\s-]\d{2,4}){2,4}"
    r"|\b\d{3}-\d{4}\b)"
    r"(?![\d.])"
)


def redact_text(text: str) -> str:
    """Strip URL query strings and mask secrets, emails, and phone numbers."""
    text = _QUERY_PATTERN.sub(r"\1", text)
    text = _AUTH_SCHEME_PATTERN.sub(rf"\1 {_REDACTED}", text)
    text = _SENSITIVE_KV_PATTERN.sub(rf"\1\2{_REDACTED}", text)
    text = _KEY_PATTERN.sub("[REDACTED_KEY]", text)
    text = _EMAIL_PATTERN.sub("[REDACTED_EMAIL]", text)
    return _PHONE_PATTERN.sub("[REDACTED_PHONE]", text)


def _redact_value(value: object) -> object:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return redact_fields(value)
    if isinstance(value, list | tuple):
        return [_redact_value(item) for item in value]
    return value


def redact_fields(fields: Mapping[object, object]) -> dict[str, object]:
    """Recursively mask sensitive keys and PII/secret patterns in structured log fields."""
    return {
        str(key): (_REDACTED if str(key).lower() in _SENSITIVE_FIELD_KEYS else _redact_value(value))
        for key, value in fields.items()
    }


class RedactingFilter(logging.Filter):
    """Scrubs log messages and structured fields before handlers emit them."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_text(record.getMessage())
        record.args = None
        fields = record.__dict__.get("fields")
        if isinstance(fields, Mapping):
            record.__dict__["fields"] = redact_fields(fields)
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }
        fields = record.__dict__.get("fields")
        if isinstance(fields, Mapping):
            line.update(redact_fields(fields))
        if record.exc_info:
            line["exception"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(line, default=str)


def configure_logging(level: str) -> None:
    """JSON lines on stderr; stdout is reserved for the MCP protocol in stdio mode."""
    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(RedactingFilter())
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level.upper(), handlers=[handler], force=True)
    for name in ("uvicorn.access", "uvicorn.error"):
        uv_logger = logging.getLogger(name)
        if not any(isinstance(f, RedactingFilter) for f in uv_logger.filters):
            uv_logger.addFilter(RedactingFilter())


def _parse_scopes(value: str) -> frozenset[Scope]:
    try:
        return frozenset(Scope(part.strip()) for part in value.split(",") if part.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError("scopes must be read, write or read,write") from exc


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="storeops")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the MCP server")
    serve.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    commands.add_parser("bootstrap", help="migrate, create roles and seed the database")
    create_key = commands.add_parser("create-key", help="create an API key (shown once)")
    create_key.add_argument("--name", required=True)
    create_key.add_argument("--scopes", type=_parse_scopes, default="read")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = _build_parser().parse_args(argv)
    settings = load_settings()
    configure_logging(settings.log_level)
    now = datetime.now(UTC)
    if args.command == "bootstrap":
        run_bootstrap(settings, now)
    elif args.command == "create-key":
        admin = make_admin_engine(settings)
        with Session(admin) as session, session.begin():
            key = create_api_key(session, args.name, args.scopes, now)
        admin.dispose()
        print(key)
    elif args.transport == "http":
        # log_config=None: uvicorn must not install its own handlers over our JSON logging.
        uvicorn.run(
            build_app(settings, make_engines(settings)),
            host=settings.host,
            port=settings.port,
            log_config=None,
        )
    else:
        build_server(settings, make_engines(settings)).run("stdio")


if __name__ == "__main__":  # pragma: no cover
    main()
