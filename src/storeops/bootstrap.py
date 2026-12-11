"""Database setup run before the server starts: migrations and login roles."""

import logging
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from tenacity import Retrying, stop_after_delay, wait_exponential

from storeops.auth import create_api_key
from storeops.config import Settings
from storeops.db import make_admin_engine
from storeops.models import Scope
from storeops.seed import is_seeded, seed

logger = logging.getLogger(__name__)


def _root() -> Path:
    """Directory holding alembic.ini: the repo root, or the app root in the image."""
    for candidate in (Path(__file__).resolve().parents[2], Path.cwd()):
        if (candidate / "alembic.ini").is_file():
            return candidate
    raise FileNotFoundError("alembic.ini not found next to src/ or in the working directory")


def migrate(settings: Settings) -> None:
    """Apply all migrations as the admin user."""
    if settings.database_url_admin is None:
        raise SystemExit("DATABASE_URL_ADMIN is required to run migrations.")
    root = _root()
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    # Passed via attributes so passwords with '%' survive ConfigParser interpolation.
    config.attributes["url"] = settings.database_url_admin.get_secret_value()
    command.upgrade(config, "head")


def ensure_login_roles(admin: Engine, settings: Settings) -> None:
    """Create or update the read/write login users and put them in their group roles."""
    pairs = [
        (settings.database_url_read.get_secret_value(), "storeops_read"),
        (settings.database_url_write.get_secret_value(), "storeops_write"),
    ]
    raw = admin.raw_connection()
    conn = raw.driver_connection
    assert conn is not None  # noqa: S101
    try:
        with conn.cursor() as cur:
            for url_text, group in pairs:
                url = make_url(url_text)
                user, password = url.username, url.password
                if not user or not password:
                    raise SystemExit("Database URLs for the app roles need a user and password.")
                cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (user,))
                verb = "ALTER" if cur.fetchone() else "CREATE"
                cur.execute(
                    sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
                        sql.SQL(verb), sql.Identifier(user), sql.Literal(password)
                    )
                )
                cur.execute(
                    sql.SQL("GRANT {} TO {}").format(sql.Identifier(group), sql.Identifier(user))
                )
        conn.commit()
    finally:
        raw.close()


def wait_for_db(url: str, timeout_s: int) -> None:
    """Block until the database answers, so a cold start survives a slow Postgres sidecar."""
    engine = create_engine(url)
    try:
        for attempt in Retrying(
            stop=stop_after_delay(timeout_s),
            wait=wait_exponential(multiplier=0.25, max=2),
        ):
            with attempt, engine.connect() as conn:
                conn.execute(text("SELECT 1"))
    except Exception:
        # The URL holds a password, so it is deliberately left out of the message.
        raise SystemExit(f"database not reachable after {timeout_s} s") from None
    finally:
        engine.dispose()


def run_bootstrap(settings: Settings, now: datetime) -> None:
    """Idempotent cold-start sequence: wait, migrate, create roles, seed once, register the key."""
    if settings.database_url_admin is None:
        raise SystemExit("DATABASE_URL_ADMIN is required to run bootstrap.")
    wait_for_db(settings.database_url_admin.get_secret_value(), settings.db_wait_timeout_seconds)
    logger.info("database reachable")
    migrate(settings)
    logger.info("migrations applied")
    admin = make_admin_engine(settings)
    try:
        ensure_login_roles(admin, settings)
        logger.info("login roles ready")
        with Session(admin) as session, session.begin():
            if is_seeded(session):
                logger.info("seed data already present, skipping")
            else:
                seed(session, now)
                logger.info("seed data inserted")
            if settings.bootstrap_api_key is not None:
                create_api_key(
                    session,
                    settings.bootstrap_api_key_name,
                    frozenset({Scope.READ, Scope.WRITE}),
                    now,
                    key=settings.bootstrap_api_key.get_secret_value(),
                )
                logger.info("bootstrap API key registered as %s", settings.bootstrap_api_key_name)
    finally:
        admin.dispose()
