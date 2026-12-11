import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from testcontainers.community.postgres import PostgresContainer

from storeops.bootstrap import ensure_login_roles, migrate
from storeops.config import Settings
from storeops.db import Base, Engines, make_engines

# Ryuk's reaper container is unreliable on Docker Desktop for Windows; the session
# fixture below stops the container itself.
os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")

READ_PASSWORD = "read-test-pw"
WRITE_PASSWORD = "write-test-pw"


@pytest.fixture(scope="session")
def pg() -> Iterator[PostgresContainer]:
    with PostgresContainer("postgres:16-alpine", driver="psycopg") as container:
        yield container


@pytest.fixture(scope="session")
def settings(pg: PostgresContainer) -> Settings:
    admin = make_url(pg.get_connection_url())
    read = admin.set(username="storeops_app_read", password=READ_PASSWORD)
    write = admin.set(username="storeops_app_write", password=WRITE_PASSWORD)
    return Settings.model_validate(
        {
            "database_url_admin": admin.render_as_string(hide_password=False),
            "database_url_read": read.render_as_string(hide_password=False),
            "database_url_write": write.render_as_string(hide_password=False),
        }
    )


@pytest.fixture(scope="session")
def admin_engine(settings: Settings) -> Iterator[Engine]:
    assert settings.database_url_admin is not None
    engine = create_engine(settings.database_url_admin.get_secret_value())
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def engines(settings: Settings, admin_engine: Engine) -> Iterator[Engines]:
    migrate(settings)
    ensure_login_roles(admin_engine, settings)
    built = make_engines(settings)
    yield built
    built.read.dispose()
    built.write.dispose()


@pytest.fixture
def clean_db(engines: Engines, admin_engine: Engine) -> None:
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with admin_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
