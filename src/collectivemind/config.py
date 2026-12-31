"""Typed settings. Safe by default: dry-run, no external host writable."""

from enum import StrEnum
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class LabMode(StrEnum):
    DRY_RUN = "dry_run"
    LAB_WRITE = "lab_write"


class WriteForbidden(Exception):
    pass


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    app_env: str = "lab"
    lab_mode: LabMode = LabMode.DRY_RUN
    write_host_allowlist: str = ""
    public_base_url: str = ""
    twilio_auth_token: SecretStr = SecretStr("")
    # Rendered as ***** in logs and errors because it contains a password.
    database_url: SecretStr = SecretStr("")
    llm_provider: Literal["stub", "anthropic"] = "stub"
    llm_model: str = "claude-haiku-5-5"
    llm_api_key: SecretStr = SecretStr("")
    # Required by lab_write. "pin": the approver types MANAGER_PIN. "number_and_pin": registered phones as well.
    caller_check: Literal["number_and_pin", "pin"] = "number_and_pin"
    manager_pin: SecretStr = SecretStr("")
    caller_hash_key: SecretStr = SecretStr("")
    # Synthetic stock snapshot, until a test ERP is connected.
    stock_fixture: Path = Path("lab/fixtures/demo.json")
    lab_refill_minutes: int = Field(default=0, ge=0)
    max_call_seconds: int = Field(default=180, gt=0, le=600)
    max_calls_per_day: int = Field(default=50, ge=0)
    max_minutes_per_day: int = Field(default=60, ge=0)
    max_tool_retries: int = Field(default=2, ge=0, le=5)
    silence_seconds: float = Field(default=10, gt=0)

    @field_validator("public_base_url")
    @classmethod
    def _https_origin(cls, value: str) -> str:
        if not value:
            return value
        url = urlsplit(value)
        if url.scheme != "https" or not url.netloc or url.path.strip("/") or url.query:
            raise ValueError("PUBLIC_BASE_URL must be an https origin without a path")
        return f"https://{url.netloc}"

    @field_validator("database_url", mode="before")
    @classmethod
    def _psycopg3(cls, value: str | SecretStr) -> str:
        # Hosts hand out postgres:// or postgresql://, which SQLAlchemy maps to psycopg2.
        url = value.get_secret_value() if isinstance(value, SecretStr) else value
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url.removeprefix(prefix)
        return url

    @property
    def voice_configured(self) -> bool:
        return bool(
            self.public_base_url
            and self.twilio_auth_token.get_secret_value()
            and self.database_url.get_secret_value()
        )

    def check_write(self, url: str) -> None:
        """Every business mutation must pass here before any network call."""
        if self.lab_mode is not LabMode.LAB_WRITE:
            raise WriteForbidden("LAB_MODE is dry_run")
        allowed = {h.strip().lower() for h in self.write_host_allowlist.split(",") if h.strip()}
        host = urlsplit(url).hostname
        if host not in allowed:
            raise WriteForbidden(f"host not in WRITE_HOST_ALLOWLIST: {host}")
