"""Database setup run before the server starts: migrations and login roles."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import Engine
from sqlalchemy.engine import make_url

from storeops.config import Settings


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
