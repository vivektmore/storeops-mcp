"""Command line: serve the MCP server, bootstrap the database, create API keys."""

import argparse
import json
import logging
import sys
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


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            line.update(fields)
        if record.exc_info:
            line["exception"] = self.formatException(record.exc_info)
        return json.dumps(line, default=str)


def configure_logging(level: str) -> None:
    """JSON lines on stderr; stdout is reserved for the MCP protocol in stdio mode."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level.upper(), handlers=[handler], force=True)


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
