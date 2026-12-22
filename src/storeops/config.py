import sys
from typing import Annotated, Literal

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from storeops.models import Scope

# Values published in .env.example; production refuses to start with any of them.
LOCAL_BOOTSTRAP_API_KEY = "sok_local_development_key_not_secret"
LOCAL_DB_PASSWORDS = ("local-read-pw", "local-write-pw", "storeops:storeops@")


class Settings(BaseSettings):
    """All configuration, read from environment variables (see .env.example)."""

    model_config = SettingsConfigDict(extra="ignore")

    app_env: Literal["local", "production"] = "local"
    transport: Literal["stdio", "http"] = "stdio"
    host: str = "127.0.0.1"
    port: int = 8000

    database_url_read: SecretStr
    database_url_write: SecretStr
    # Only needed for migrations and seeding, never by the running server.
    database_url_admin: SecretStr | None = None

    stdio_actor: str = "local-agent"
    # NoDecode keeps pydantic-settings from JSON-parsing the comma list.
    stdio_scopes: Annotated[frozenset[Scope], NoDecode] = frozenset({Scope.READ, Scope.WRITE})

    return_window_days: int = Field(default=30, gt=0)
    confirm_token_ttl_seconds: int = Field(default=300, gt=0)
    rate_limit_per_minute: int = Field(default=60, gt=0)
    # Kill switch: true makes every write tool refuse (reads keep working), without a redeploy.
    automation_paused: bool = False
    max_page_size: int = Field(default=10, gt=0)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    bootstrap_api_key: SecretStr | None = None
    bootstrap_api_key_name: str = "support-agent"
    db_wait_timeout_seconds: int = Field(default=60, gt=0)
    # Bounds connecting and waiting for a pooled connection, so /health answers 503 quickly.
    db_connect_timeout_seconds: int = Field(default=5, gt=0)

    @field_validator("stdio_scopes", mode="before")
    @classmethod
    def _split_scopes(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @model_validator(mode="after")
    def _no_public_defaults_in_production(self) -> "Settings":
        if self.app_env != "production":
            return self
        problems: list[str] = []
        key = self.bootstrap_api_key.get_secret_value() if self.bootstrap_api_key else ""
        if key == LOCAL_BOOTSTRAP_API_KEY:
            problems.append("BOOTSTRAP_API_KEY still holds the value from .env.example")
        for name, url in (
            ("DATABASE_URL_READ", self.database_url_read),
            ("DATABASE_URL_WRITE", self.database_url_write),
            ("DATABASE_URL_ADMIN", self.database_url_admin),
        ):
            if url is not None and any(pw in url.get_secret_value() for pw in LOCAL_DB_PASSWORDS):
                problems.append(f"{name} still uses a password from .env.example")
        if problems:
            raise ValueError("APP_ENV=production: " + "; ".join(problems))
        return self


def load_settings() -> Settings:
    """Load settings, or exit with code 2 naming every missing or invalid variable."""
    try:
        return Settings()
    except ValidationError as exc:
        problems = [
            f"  {'.'.join(str(p) for p in err['loc']).upper()}: {err['msg']}"
            for err in exc.errors()
        ]
        print("Invalid configuration:\n" + "\n".join(problems), file=sys.stderr)
        raise SystemExit(2) from exc
