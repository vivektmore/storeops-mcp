import pytest

from storeops.config import load_settings
from storeops.models import Scope

READ_URL = "postgresql+psycopg://r:secret-pw@localhost/db"
WRITE_URL = "postgresql+psycopg://w:secret-pw@localhost/db"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("STDIO_SCOPES", "TRANSPORT", "DATABASE_URL_READ", "DATABASE_URL_WRITE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def minimal_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL_READ", READ_URL)
    monkeypatch.setenv("DATABASE_URL_WRITE", WRITE_URL)


@pytest.mark.usefixtures("minimal_env")
def test_settings_defaults_from_minimal_env() -> None:
    settings = load_settings()
    assert settings.db_connect_timeout_seconds == 5
    assert settings.return_window_days == 30
    assert settings.confirm_token_ttl_seconds == 300
    assert settings.stdio_scopes == frozenset({Scope.READ, Scope.WRITE})
    assert settings.transport == "stdio"


@pytest.mark.usefixtures("minimal_env")
def test_stdio_scopes_parsed_from_comma_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STDIO_SCOPES", "read")
    assert load_settings().stdio_scopes == frozenset({Scope.READ})


def test_missing_database_url_exits_with_variable_name(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL_WRITE", WRITE_URL)
    with pytest.raises(SystemExit) as exc:
        load_settings()
    assert exc.value.code == 2
    assert "DATABASE_URL_READ" in capsys.readouterr().err


@pytest.mark.usefixtures("minimal_env")
def test_secrets_not_in_repr() -> None:
    assert "secret-pw" not in repr(load_settings())


@pytest.mark.usefixtures("minimal_env")
def test_invalid_log_level_is_rejected(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LOG_LEVEL", "LOUD")
    with pytest.raises(SystemExit) as exc:
        load_settings()
    assert exc.value.code == 2
    assert "LOG_LEVEL" in capsys.readouterr().err
