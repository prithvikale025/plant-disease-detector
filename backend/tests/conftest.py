"""Shared test fixtures (in-memory mock Firebase auth provider, email capture, temp DB/model)."""

from __future__ import annotations

import io
import uuid
from pathlib import Path

import pytest
from app.auth import AuthenticatedIdentity
from app.config import Settings
from app.main import create_app
from app.ml_service import ModelService
from app.security import AppError
from fastapi.testclient import TestClient
from PIL import Image


class MockFirebaseAuthProvider:
    """Test-only mock simulating Firebase Admin SDK user management and ID token checks."""

    def __init__(self, *, configured: bool = True) -> None:
        self.configured = configured
        self.users_by_email: dict[str, AuthenticatedIdentity] = {}
        self.id_tokens: dict[str, AuthenticatedIdentity] = {}
        self.revoked_user_ids: set[str] = set()

    @property
    def is_configured(self) -> bool:
        return self.configured

    def seed_user(
        self, email: str, user_id: str | None = None
    ) -> tuple[AuthenticatedIdentity, str]:
        normalized = email.lower()
        identity = AuthenticatedIdentity(user_id=user_id or str(uuid.uuid4()), email=normalized)
        self.users_by_email[normalized] = identity
        token = f"fb-id-{uuid.uuid4().hex}"
        self.id_tokens[token] = identity
        return identity, token

    async def user_exists(self, email: str) -> bool:
        return email.lower() in self.users_by_email

    async def get_or_create_user(
        self, email: str, *, allow_create: bool
    ) -> AuthenticatedIdentity:
        normalized = email.lower()
        existing = self.users_by_email.get(normalized)
        if existing is not None:
            return existing
        if not allow_create:
            raise AppError(400, "otp_invalid", "Account not found.")
        identity = AuthenticatedIdentity(user_id=str(uuid.uuid4()), email=normalized)
        self.users_by_email[normalized] = identity
        return identity

    async def create_custom_token(self, user_id: str) -> str:
        identity = next(
            (u for u in self.users_by_email.values() if u.user_id == user_id), None
        )
        token = f"fb-custom-{uuid.uuid4().hex}"
        if identity is not None:
            # Test helper: allow exchanging custom token name directly if needed.
            self.id_tokens[f"id-for-{token}"] = identity
        return token

    async def verify_id_token(self, id_token: str) -> AuthenticatedIdentity:
        identity = self.id_tokens.get(id_token)
        if identity is None or identity.user_id in self.revoked_user_ids:
            raise AppError(401, "invalid_token", "Invalid or revoked Firebase ID token.")
        return identity

    async def revoke_sessions(self, user_id: str) -> None:
        self.revoked_user_ids.add(user_id)


class MockEmailSender:
    """Test-only email capture helper (never used in runtime)."""

    def __init__(self, *, configured: bool = True, fail: bool = False) -> None:
        self.configured = configured
        self.fail = fail
        self.sent: list[tuple[str, str]] = []

    @property
    def is_configured(self) -> bool:
        return self.configured

    async def send_otp_email(self, *, to_email: str, code: str, expires_minutes: int) -> None:
        if not self.configured:
            raise AppError(503, "auth_not_configured", "Email not configured.")
        if self.fail:
            raise AppError(502, "email_delivery_failed", "Failed to send email.")
        _ = expires_minutes
        self.sent.append((to_email, code))

    @property
    def last_code(self) -> str:
        assert self.sent, "No OTP email was sent."
        return self.sent[-1][1]


def make_image_bytes(
    *,
    fmt: str = "JPEG",
    size: tuple[int, int] = (128, 128),
    mode: str = "RGB",
    color: tuple[int, ...] = (42, 118, 65),
) -> bytes:
    buf = io.BytesIO()
    img = Image.new(mode, size, color=color)
    img.save(buf, format=fmt)
    return buf.getvalue()


def make_test_settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "app_env": "test",
        "database_url": f"sqlite:///{tmp_path / 'test.db'}",
        "cors_origins": "http://localhost:5173",
        "cookie_secure": False,
        "rate_limit_secret": "test-rate-limit-secret-only",
        "otp_secret": "test-otp-hmac-secret-only",
        "firebase_web_api_key": "test-web-api-key",
        "firebase_web_auth_domain": "plant-test.firebaseapp.com",
        "firebase_web_project_id": "plant-test",
        "firebase_web_app_id": "1:12345:web:abcde",
        "resend_api_key": "re_test_key_value",
        "resend_from_email": "Plant Disease Detector <onboarding@resend.dev>",
        "auth_otp_expiry_seconds": 600,
        "otp_max_attempts": 5,
        "model_dir": str(tmp_path / "missing_model"),
        "max_upload_bytes": 1024 * 1024,
        "rate_limit_otp_request_per_ip": 10,
        "rate_limit_otp_request_per_email": 4,
        "rate_limit_otp_verify_per_ip": 20,
        "rate_limit_otp_verify_per_email": 8,
        "rate_limit_predict_per_user": 20,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


@pytest.fixture
def mock_auth() -> MockFirebaseAuthProvider:
    return MockFirebaseAuthProvider(configured=True)


@pytest.fixture
def mock_email() -> MockEmailSender:
    return MockEmailSender(configured=True)


@pytest.fixture
def client(
    tmp_path: Path,
    mock_auth: MockFirebaseAuthProvider,
    mock_email: MockEmailSender,
) -> TestClient:
    settings = make_test_settings(tmp_path)
    model_service = ModelService(tmp_path / "missing_model", device_name="cpu")
    model_service.load()
    app = create_app(
        settings,
        auth_provider=mock_auth,
        email_sender=mock_email,
        model_service=model_service,
    )
    with TestClient(app) as test_client:
        yield test_client
