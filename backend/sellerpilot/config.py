from enum import StrEnum
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field, HttpUrl, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

ROOT = Path(__file__).resolve().parents[2]
IST = ZoneInfo("Asia/Kolkata")
MARKETPLACE = "IN"
CURRENCY = "INR"


class Mode(StrEnum):
    DEMO = "demo"
    MANUAL = "manual"
    SANDBOX = "sandbox"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SELLERPILOT_", env_file=ROOT / ".env", extra="ignore"
    )

    mode: Mode = Mode.DEMO
    database_url: str = "postgresql+psycopg://sellerpilot@127.0.0.1:5432/sellerpilot"
    ads_client_id: str = Field(default="", max_length=256, pattern=r"^[a-zA-Z0-9._:-]*$")
    sp_client_id: str = Field(default="", max_length=256, pattern=r"^[a-zA-Z0-9._:-]*$")
    enable_production_adapters: bool = False
    attribution_days: int = Field(default=7, ge=1, le=30)
    enable_jobs: bool = False
    enable_dayparting_jobs: bool = False
    enable_report_jobs: bool = True
    enable_amc: bool = True
    security_web_origin: str = "http://127.0.0.1:3000"
    security_password_min: int = Field(default=12, ge=12, le=64)
    security_require_mixed_case: bool = True
    security_require_digit: bool = True
    security_password_max_days: int = Field(default=365, ge=1, le=365)
    security_vault_key_file: Path | None = None
    security_report_retention_days: int = Field(default=90, ge=1, le=730)
    report_email_host: str = ""
    report_email_port: int = Field(default=465, ge=1, le=65535)
    report_email_user: str = ""
    report_email_password: SecretStr = SecretStr("")
    report_email_from: str = ""
    report_email_to: str = ""
    report_telegram_token: SecretStr = SecretStr("")
    report_telegram_chat: str = ""
    requests_per_minute: int = Field(default=120, ge=1, le=10_000)
    ollama_url: HttpUrl = HttpUrl("http://127.0.0.1:11434")
    ollama_model: str = Field(default="qwen2.5:7b", min_length=1, max_length=100)
    ollama_keep_alive_seconds: int = Field(default=60, ge=0, le=600)
    enable_listing_ai: bool = False
    enable_assistant_ai: bool = False
    assistant_ai_timeout: int = Field(default=30, ge=2, le=75)
    listing_ai_timeout: int = Field(default=35, ge=2, le=90)
    embedding_model: str = Field(default="", max_length=100, pattern=r"^[a-zA-Z0-9._:/-]*$")

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        try:
            parsed = make_url(value)
            backend = parsed.get_backend_name()
        except (ValueError, ArgumentError) as exc:
            raise ValueError("Invalid database URL") from exc
        if backend not in {"postgresql", "sqlite"}:
            raise ValueError("Use PostgreSQL or SQLite")
        if backend == "postgresql" and parsed.host not in {None, "localhost", "127.0.0.1", "::1"}:
            if parsed.query.get("sslmode") != "verify-full":
                raise ValueError("Non-loopback PostgreSQL requires sslmode=verify-full")
        return value

    @field_validator("security_web_origin")
    @classmethod
    def validate_security_origin(cls, value: str) -> str:
        from urllib.parse import urlsplit

        url = urlsplit(value)
        if (not url.hostname or url.username or url.password or url.path or url.query or url.fragment
                or url.scheme not in {"http", "https"} or
                (url.scheme == "http" and url.hostname not in {"localhost", "127.0.0.1", "::1"})):
            raise ValueError("Use an HTTPS origin or a loopback HTTP origin without a path")
        return value

    @field_validator("ollama_url")
    @classmethod
    def validate_ollama_url(cls, value: HttpUrl) -> HttpUrl:
        if value.host not in {"localhost", "127.0.0.1", "[::1]"} or value.username or value.password:
            raise ValueError("Ollama must use a loopback URL without credentials")
        return value
