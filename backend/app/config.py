"""Environment-driven application configuration with safe validation."""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_PLACEHOLDER_MARKERS = (
    "replace-with",
    "your-project-id",
    "your_name",
    "example.com",
    "changeme",
)


def _is_placeholder(value: str | None) -> bool:
    if not value:
        return True
    lowered = value.strip().lower()
    if not lowered:
        return True
    return any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


class Settings(BaseSettings):
    """Application settings loaded from environment variables or root `.env`."""

    model_config = SettingsConfigDict(
        env_file=(str(_REPO_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "staging", "production", "test"] = "development"
    log_level: str = "INFO"
    enable_docs: bool = True

    database_url: str = "sqlite:///./data/app.db"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    cookie_secure: bool = False
    trust_proxy_headers: bool = False

    rate_limit_secret: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    otp_secret: str = Field(default_factory=lambda: secrets.token_urlsafe(32))

    # Firebase Admin SDK (backend secret — file path OR raw JSON env var for Docker hosts)
    firebase_service_account_path: str = ""
    firebase_service_account_json: str = ""

    # Firebase Web App public config (served to frontend via GET /api/v1/config)
    firebase_web_api_key: str = ""
    firebase_web_auth_domain: str = ""
    firebase_web_project_id: str = ""
    firebase_web_app_id: str = ""

    # Email API for 6-digit OTP delivery (backend secrets — HTTPS port 443)
    # Supports Brevo (free single-sender Gmail, no domain needed) OR Resend.
    brevo_api_key: str = ""
    brevo_sender_email: str = ""
    brevo_sender_name: str = "Plant Disease Detector"
    resend_api_key: str = ""
    resend_from_email: str = "Plant Disease Detector <onboarding@resend.dev>"
    email_timeout_seconds: float = Field(default=10.0, ge=1.0, le=30.0)

    # OTP controls
    auth_otp_expiry_seconds: int = Field(default=600, ge=60, le=3600)
    auth_otp_resend_seconds: int = Field(default=60, ge=15, le=3600)
    otp_max_attempts: int = Field(default=5, ge=3, le=10)

    # Legal document versions stored with acceptance records
    terms_version: str = "2026-12-29-draft-v1"
    privacy_version: str = "2026-12-29-draft-v1"

    # Upload validation limits
    max_upload_bytes: int = Field(default=5 * 1024 * 1024, ge=1024, le=20 * 1024 * 1024)
    max_image_pixels: int = Field(default=25_000_000, ge=10_000, le=60_000_000)
    max_image_dimension: int = Field(default=6000, ge=64, le=12000)
    min_image_dimension: int = Field(default=32, ge=16, le=512)

    # Rate limits
    rate_limit_otp_request_per_ip: int = Field(default=10, ge=1, le=1000)
    rate_limit_otp_request_per_email: int = Field(default=4, ge=1, le=100)
    rate_limit_otp_request_window_seconds: int = Field(default=900, ge=10, le=86400)
    rate_limit_otp_verify_per_ip: int = Field(default=20, ge=1, le=1000)
    rate_limit_otp_verify_per_email: int = Field(default=8, ge=1, le=100)
    rate_limit_otp_verify_window_seconds: int = Field(default=900, ge=10, le=86400)
    rate_limit_predict_per_user: int = Field(default=20, ge=1, le=1000)
    rate_limit_predict_window_seconds: int = Field(default=60, ge=5, le=3600)

    # ML model settings
    model_dir: str = "./models/current"
    model_device: str = "auto"

    @field_validator("rate_limit_secret", "otp_secret")
    @classmethod
    def _ensure_non_placeholder_secret(cls, value: str) -> str:
        if _is_placeholder(value):
            return secrets.token_urlsafe(32)
        return value

    @field_validator("cors_origins")
    @classmethod
    def _validate_cors_origins(cls, value: str) -> str:
        origins = [item.strip().rstrip("/") for item in value.split(",") if item.strip()]
        if not origins:
            raise ValueError("CORS_ORIGINS must specify at least one origin.")
        for origin in origins:
            if origin == "*":
                raise ValueError("Wildcard '*' CORS origin is not allowed with credentials.")
            parsed = urlparse(origin)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError(f"Invalid CORS origin: {origin}")
        return ",".join(origins)

    @model_validator(mode="after")
    def _validate_production_safety(self) -> Settings:
        if self.app_env == "production":
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true when APP_ENV=production.")
            for origin in self.allowed_origins:
                if urlparse(origin).scheme != "https":
                    raise ValueError(
                        f"Production CORS_ORIGINS must use https:// (got {origin})."
                    )
        return self

    @property
    def allowed_origins(self) -> list[str]:
        return [item.strip().rstrip("/") for item in self.cors_origins.split(",") if item.strip()]

    @property
    def resolved_model_dir(self) -> Path:
        raw = Path(self.model_dir)
        return raw if raw.is_absolute() else (_REPO_ROOT / raw).resolve()

    @property
    def resolved_database_url(self) -> str:
        if self.database_url.startswith("sqlite:///./"):
            relative = self.database_url.removeprefix("sqlite:///./")
            db_path = (_REPO_ROOT / relative).resolve()
            db_path.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{db_path}"
        return self.database_url

    @property
    def resolved_firebase_service_account(self) -> Path | None:
        raw_value = self.firebase_service_account_path.strip()
        if _is_placeholder(raw_value):
            return None
        path = Path(raw_value).expanduser()
        return path if path.is_absolute() else (_REPO_ROOT / path).resolve()

    @property
    def firebase_web_config(self) -> dict[str, str] | None:
        values = {
            "api_key": self.firebase_web_api_key.strip(),
            "auth_domain": self.firebase_web_auth_domain.strip(),
            "project_id": self.firebase_web_project_id.strip(),
            "app_id": self.firebase_web_app_id.strip(),
        }
        if any(_is_placeholder(v) for v in values.values()):
            return None
        return values

    @property
    def brevo_configured(self) -> bool:
        return not _is_placeholder(self.brevo_api_key) and not _is_placeholder(
            self.brevo_sender_email
        )

    @property
    def resend_configured(self) -> bool:
        return not _is_placeholder(self.resend_api_key) and bool(self.resend_from_email.strip())

    @property
    def email_configured(self) -> bool:
        return self.brevo_configured or self.resend_configured

    @property
    def has_firebase_admin_credentials(self) -> bool:
        if not _is_placeholder(self.firebase_service_account_json):
            raw = self.firebase_service_account_json.strip()
            if raw.startswith("{") and raw.endswith("}"):
                return True
        sa_path = self.resolved_firebase_service_account
        return sa_path is not None and sa_path.is_file()

    @property
    def auth_configured(self) -> bool:
        return (
            self.has_firebase_admin_credentials
            and self.firebase_web_config is not None
            and self.email_configured
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings instance."""
    return Settings()
