"""Tests for rate limits, security headers, production config guards, and safe error handling."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.config import Settings
from app.main import create_app
from app.ml_service import ModelService
from fastapi.testclient import TestClient
from tests.conftest import (
    MockEmailSender,
    MockFirebaseAuthProvider,
    make_image_bytes,
    make_test_settings,
)


def test_security_headers_are_set_on_api_responses(client: TestClient) -> None:
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert resp.headers["cache-control"] == "no-store"
    assert "default-src 'none'" in resp.headers["content-security-policy"]


def test_production_config_rejects_insecure_defaults() -> None:
    with pytest.raises(ValueError, match="COOKIE_SECURE"):
        Settings(
            app_env="production",
            cookie_secure=False,
            cors_origins="https://app.plant.org",
        )

    with pytest.raises(ValueError, match="https://"):
        Settings(
            app_env="production",
            cookie_secure=True,
            cors_origins="http://app.plant.org",
        )

    with pytest.raises(ValueError, match="Wildcard"):
        Settings(
            app_env="development",
            cors_origins="*",
        )


def test_otp_request_and_verify_rate_limits(tmp_path: Path) -> None:
    settings = make_test_settings(
        tmp_path,
        rate_limit_otp_request_per_email=2,
        rate_limit_otp_request_per_ip=5,
        rate_limit_otp_verify_per_email=2,
        rate_limit_otp_verify_per_ip=5,
    )
    mock_auth = MockFirebaseAuthProvider(configured=True)
    mock_email = MockEmailSender(configured=True)
    app = create_app(settings, auth_provider=mock_auth, email_sender=mock_email)

    with TestClient(app) as tc:
        payload = {"email": "limited@plant.org", "mode": "signin"}
        assert tc.post("/api/v1/auth/otp/request", json=payload).status_code == 200
        assert tc.post("/api/v1/auth/otp/request", json=payload).status_code == 200
        blocked = tc.post("/api/v1/auth/otp/request", json=payload)
        assert blocked.status_code == 429
        assert blocked.json()["error_code"] == "rate_limited"
        assert int(blocked.headers["retry-after"]) >= 1

        assert (
            tc.post(
                "/api/v1/auth/otp/verify",
                json={"email": "limited@plant.org", "code": "000000"},
            ).status_code
            == 400
        )
        assert (
            tc.post(
                "/api/v1/auth/otp/verify",
                json={"email": "limited@plant.org", "code": "000001"},
            ).status_code
            == 400
        )
        ver_blocked = tc.post(
            "/api/v1/auth/otp/verify",
            json={"email": "limited@plant.org", "code": "111111"},
        )
        assert ver_blocked.status_code == 429


def test_predict_rate_limit_per_user(tmp_path: Path) -> None:
    settings = make_test_settings(tmp_path, rate_limit_predict_per_user=1)
    mock_auth = MockFirebaseAuthProvider(configured=True)
    mock_email = MockEmailSender(configured=True)
    ml_service = ModelService(tmp_path / "missing_model", device_name="cpu")
    ml_service.load()
    app = create_app(
        settings,
        auth_provider=mock_auth,
        email_sender=mock_email,
        model_service=ml_service,
    )

    with TestClient(app) as tc:
        _, token = mock_auth.seed_user("fast@plant.org")
        headers = {"Authorization": f"Bearer {token}"}
        tc.post(
            "/api/v1/account/consent",
            headers=headers,
            json={
                "terms_accepted": True,
                "privacy_accepted": True,
                "terms_version": settings.terms_version,
                "privacy_version": settings.privacy_version,
            },
        )
        first = tc.post(
            "/api/v1/predict",
            headers=headers,
            files={"file": ("leaf.jpg", make_image_bytes(fmt="JPEG"), "image/jpeg")},
        )
        assert first.status_code == 503

        second = tc.post(
            "/api/v1/predict",
            headers=headers,
            files={"file": ("leaf.jpg", make_image_bytes(fmt="JPEG"), "image/jpeg")},
        )
        assert second.status_code == 429
        assert "retry-after" in second.headers


def test_validation_error_does_not_echo_sensitive_otp(client: TestClient) -> None:
    bad_code = "abc999"
    resp = client.post(
        "/api/v1/auth/otp/verify",
        json={"email": "safe@plant.org", "code": bad_code},
    )
    assert resp.status_code == 422
    assert bad_code not in resp.text


def test_unhandled_error_returns_safe_500_without_traceback(tmp_path: Path) -> None:
    settings = make_test_settings(tmp_path)
    app = create_app(
        settings,
        auth_provider=MockFirebaseAuthProvider(configured=True),
        email_sender=MockEmailSender(configured=True),
    )

    @app.get("/api/v1/_boom_test")
    async def _boom() -> None:
        raise RuntimeError("sensitive internal detail")

    with TestClient(app, raise_server_exceptions=False) as tc:
        resp = tc.get("/api/v1/_boom_test")
        assert resp.status_code == 500
        assert resp.json()["error_code"] == "internal_error"
        assert "sensitive internal detail" not in resp.text
        assert "Traceback" not in resp.text
