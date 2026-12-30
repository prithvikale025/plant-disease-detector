"""Tests for Firebase custom-token Auth, hashed Resend OTP lifecycle, consent, and authz."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from app.email_service import BrevoEmailSender, ResendEmailSender, build_email_sender
from app.main import create_app
from app.ml_service import ModelService
from app.models import EmailOtpChallenge, LegalAcceptance, User
from app.security import AppError
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from tests.conftest import MockEmailSender, MockFirebaseAuthProvider, make_test_settings


def test_unconfigured_auth_returns_503_without_bypass(tmp_path: Path) -> None:
    settings = make_test_settings(
        tmp_path,
        firebase_service_account_path="",
        resend_api_key="",
    )
    unconfigured_auth = MockFirebaseAuthProvider(configured=False)
    unconfigured_email = MockEmailSender(configured=False)
    app = create_app(
        settings,
        auth_provider=unconfigured_auth,
        email_sender=unconfigured_email,
    )
    with TestClient(app) as tc:
        cfg = tc.get("/api/v1/config")
        assert cfg.status_code == 200
        assert cfg.json()["auth_configured"] is False
        assert cfg.json()["firebase_config"] is None

        resp = tc.post(
            "/api/v1/auth/otp/request",
            json={
                "email": "user@plant.org",
                "mode": "signup",
                "terms_accepted": True,
                "privacy_accepted": True,
                "terms_version": settings.terms_version,
                "privacy_version": settings.privacy_version,
            },
        )
        assert resp.status_code == 503
        assert resp.json()["error_code"] == "auth_not_configured"


def test_signup_requires_terms_and_privacy_acceptance(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/auth/otp/request",
        json={
            "email": "grower@plant.org",
            "mode": "signup",
            "terms_accepted": False,
            "privacy_accepted": True,
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error_code"] == "consent_required"


def test_signup_rejects_outdated_legal_version(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/auth/otp/request",
        json={
            "email": "grower@plant.org",
            "mode": "signup",
            "terms_accepted": True,
            "privacy_accepted": True,
            "terms_version": "old-version-0",
            "privacy_version": "old-version-0",
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error_code"] == "consent_version_mismatch"


def test_signup_otp_flow_hashes_code_persists_consent_and_blocks_reuse(
    client: TestClient,
    mock_email: MockEmailSender,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    cfg = client.get("/api/v1/config").json()
    assert cfg["firebase_config"]["project_id"] == "plant-test"
    email = "newgrower@plant.org"

    req = client.post(
        "/api/v1/auth/otp/request",
        json={
            "email": email,
            "mode": "signup",
            "terms_accepted": True,
            "privacy_accepted": True,
            "terms_version": cfg["terms_version"],
            "privacy_version": cfg["privacy_version"],
        },
    )
    assert req.status_code == 200
    assert req.json()["status"] == "sent"
    sent_code = mock_email.last_code
    assert len(sent_code) == 6 and sent_code.isdigit()

    # Plaintext OTP must never appear in the DB challenge table or logs.
    session_factory = client.app.state.session_factory  # type: ignore[attr-defined]
    with session_factory() as db:
        challenge = db.scalar(select(EmailOtpChallenge))
        assert challenge is not None
        assert sent_code not in challenge.code_hash
        assert email not in challenge.email_hash
        assert sent_code not in caplog.text

    verify = client.post(
        "/api/v1/auth/otp/verify",
        json={"email": email, "code": sent_code},
    )
    assert verify.status_code == 200
    data = verify.json()
    assert data["custom_token"].startswith("fb-custom-")
    assert data["user"]["email"] == email
    assert data["user"]["consent_current"] is True
    assert data["user"]["latest_acceptance"]["terms_version"] == cfg["terms_version"]
    assert data["user"]["latest_acceptance"]["privacy_version"] == cfg["privacy_version"]
    assert data["user"]["latest_acceptance"]["accepted_at"]
    assert sent_code not in verify.text
    assert sent_code not in caplog.text

    # Reusing the same OTP code must fail immediately.
    reused = client.post(
        "/api/v1/auth/otp/verify",
        json={"email": email, "code": sent_code},
    )
    assert reused.status_code == 400
    assert reused.json()["error_code"] == "otp_invalid"

    with session_factory() as db:
        db_user = db.scalar(select(User).where(User.email == email))
        assert db_user is not None
        acceptances = list(
            db.scalars(select(LegalAcceptance).where(LegalAcceptance.user_id == db_user.id))
        )
        assert len(acceptances) == 1
        assert acceptances[0].acceptance_source == "signup_otp"


def test_expired_otp_returns_helpful_error(
    client: TestClient,
    mock_auth: MockFirebaseAuthProvider,
    mock_email: MockEmailSender,
) -> None:
    email = "expired@plant.org"
    mock_auth.seed_user(email)
    req = client.post("/api/v1/auth/otp/request", json={"email": email, "mode": "signin"})
    assert req.status_code == 200
    code = mock_email.last_code

    # Force expiry timestamp into the past in the test DB.
    session_factory = client.app.state.session_factory  # type: ignore[attr-defined]
    with session_factory() as db:
        db.execute(
            update(EmailOtpChallenge).values(
                expires_at=datetime.now(UTC) - timedelta(seconds=10)
            )
        )
        db.commit()

    resp = client.post("/api/v1/auth/otp/verify", json={"email": email, "code": code})
    assert resp.status_code == 400
    assert resp.json()["error_code"] == "otp_expired"
    assert "expired" in resp.json()["message"].lower()


def test_wrong_otp_attempts_invalidate_challenge(
    client: TestClient,
    mock_auth: MockFirebaseAuthProvider,
    mock_email: MockEmailSender,
) -> None:
    email = "attempts@plant.org"
    mock_auth.seed_user(email)
    client.post("/api/v1/auth/otp/request", json={"email": email, "mode": "signin"})
    valid_code = mock_email.last_code
    wrong_code = "000000" if valid_code != "000000" else "999999"

    for _ in range(4):
        bad = client.post("/api/v1/auth/otp/verify", json={"email": email, "code": wrong_code})
        assert bad.status_code == 400
        assert bad.json()["error_code"] == "otp_invalid"

    # 5th wrong guess locks/consumes the challenge.
    fifth = client.post("/api/v1/auth/otp/verify", json={"email": email, "code": wrong_code})
    assert fifth.status_code == 429
    assert fifth.json()["error_code"] == "otp_attempts_exceeded"

    # Even the real code no longer works afterward.
    after = client.post("/api/v1/auth/otp/verify", json={"email": email, "code": valid_code})
    assert after.status_code == 400
    assert after.json()["error_code"] == "otp_invalid"


def test_failed_email_delivery_cleans_up_challenge(
    tmp_path: Path,
) -> None:
    settings = make_test_settings(tmp_path)
    mock_auth = MockFirebaseAuthProvider(configured=True)
    failing_email = MockEmailSender(configured=True, fail=True)
    app = create_app(settings, auth_provider=mock_auth, email_sender=failing_email)
    with TestClient(app) as tc:
        resp = tc.post(
            "/api/v1/auth/otp/request",
            json={
                "email": "fail@plant.org",
                "mode": "signup",
                "terms_accepted": True,
                "privacy_accepted": True,
                "terms_version": settings.terms_version,
                "privacy_version": settings.privacy_version,
            },
        )
        assert resp.status_code == 502
        assert resp.json()["error_code"] == "email_delivery_failed"

        session_factory = tc.app.state.session_factory  # type: ignore[attr-defined]
        with session_factory() as db:
            assert db.scalar(select(EmailOtpChallenge)) is None


def test_signin_unknown_email_uses_uniform_response_and_sends_no_email(
    client: TestClient,
    mock_email: MockEmailSender,
) -> None:
    resp = client.post(
        "/api/v1/auth/otp/request",
        json={"email": "nobody@plant.org", "mode": "signin"},
    )
    assert resp.status_code == 200
    assert "if an account exists" in resp.json()["message"].lower()
    assert mock_email.sent == []


def test_authorization_rejects_missing_spoofed_and_revoked_tokens(
    client: TestClient,
    mock_auth: MockFirebaseAuthProvider,
) -> None:
    assert client.get("/api/v1/account/me").status_code == 401
    assert (
        client.get("/api/v1/account/me", headers={"Authorization": "Bearer bad-token"}).status_code
        == 401
    )
    assert (
        client.get("/api/v1/account/me", headers={"Authorization": "Basic abc"}).status_code == 401
    )

    real_identity, real_token = mock_auth.seed_user("real@plant.org", user_id="fb-uid-1")
    me = client.get(
        "/api/v1/account/me?user_id=attacker-id",
        headers={
            "Authorization": f"Bearer {real_token}",
            "X-User-Id": "attacker-id",
        },
    )
    assert me.status_code == 200
    assert me.json()["id"] == real_identity.user_id

    # Cross-origin logout is rejected.
    bad_out = client.post(
        "/api/v1/auth/logout",
        headers={
            "Origin": "https://evil.attacker.example",
            "Authorization": f"Bearer {real_token}",
        },
    )
    assert bad_out.status_code == 403

    # Valid logout revokes Firebase session.
    out = client.post(
        "/api/v1/auth/logout",
        headers={
            "Origin": "http://localhost:5173",
            "Authorization": f"Bearer {real_token}",
        },
    )
    assert out.status_code == 204
    assert (
        client.get(
            "/api/v1/account/me",
            headers={"Authorization": f"Bearer {real_token}"},
        ).status_code
        == 401
    )


def test_consent_gate_blocks_predict_until_accepted(
    tmp_path: Path,
    mock_auth: MockFirebaseAuthProvider,
    mock_email: MockEmailSender,
) -> None:
    settings = make_test_settings(tmp_path)
    model_service = ModelService(tmp_path / "missing_model", device_name="cpu")
    model_service.load()
    app = create_app(
        settings,
        auth_provider=mock_auth,
        email_sender=mock_email,
        model_service=model_service,
    )

    with TestClient(app) as tc:
        _, token = mock_auth.seed_user("noconsent@plant.org")
        blocked = tc.post(
            "/api/v1/predict",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("leaf.jpg", b"\xff\xd8\xfftest", "image/jpeg")},
        )
        assert blocked.status_code == 403
        assert blocked.json()["error_code"] == "consent_required"

        consent = tc.post(
            "/api/v1/account/consent",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "terms_accepted": True,
                "privacy_accepted": True,
                "terms_version": settings.terms_version,
                "privacy_version": settings.privacy_version,
            },
        )
        assert consent.status_code == 200
        assert consent.json()["consent_current"] is True


@pytest.mark.asyncio
async def test_resend_email_sender_contract(tmp_path: Path) -> None:
    settings = make_test_settings(tmp_path)
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"id": "email-123"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        sender = ResendEmailSender(settings, client=http_client)
        await sender.send_otp_email(to_email="alice@plant.org", code="654321", expires_minutes=10)

    assert captured["url"] == "https://api.resend.com/emails"
    assert captured["auth"] == f"Bearer {settings.resend_api_key}"

    def rate_limit_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"message": "rate limit"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(rate_limit_handler)) as http_client:
        sender = ResendEmailSender(settings, client=http_client)
        with pytest.raises(AppError) as exc_info:
            await sender.send_otp_email(
                to_email="alice@plant.org", code="654321", expires_minutes=10
            )
        assert exc_info.value.status_code == 429


@pytest.mark.asyncio
async def test_brevo_email_sender_contract_and_preference(tmp_path: Path) -> None:
    settings = make_test_settings(
        tmp_path,
        brevo_api_key="xkeysib-test-key",
        brevo_sender_email="verified@plant.org",
    )
    assert isinstance(build_email_sender(settings), BrevoEmailSender)

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["api_key"] = request.headers.get("api-key")
        return httpx.Response(201, json={"messageId": "<msg-123>"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        sender = BrevoEmailSender(settings, client=http_client)
        await sender.send_otp_email(to_email="anyone@other.org", code="123456", expires_minutes=10)

    assert captured["url"] == "https://api.brevo.com/v3/smtp/email"
    assert captured["api_key"] == "xkeysib-test-key"
