"""6-digit email OTP issuance (Resend), verification, Firebase custom tokens, and logout.

Security properties:
- Plaintext OTP values are NEVER logged, returned in HTTP responses, or saved to the DB.
- Only salted HMAC-SHA256 digests are persisted, compared via `hmac.compare_digest`.
- Prior unused challenges are invalidated when a new code is issued.
- Single-use is enforced atomically via conditional SQL UPDATE (`consumed_at IS NULL`).
- Attempt limit prevents brute-forcing a 6-digit code.
- No production bypass or fixed OTP exists.
"""

from __future__ import annotations

import hashlib
import hmac
import math
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth import AuthProvider, extract_bearer_token
from app.config import Settings
from app.deps import (
    build_user_summary,
    get_auth_provider,
    get_db,
    get_email_sender,
    get_rate_limiter,
    get_settings_dep,
    record_legal_acceptance,
    upsert_user,
)
from app.email_service import EmailSender
from app.models import EmailOtpChallenge
from app.rate_limit import SlidingWindowRateLimiter
from app.schemas import (
    OtpRequestPayload,
    OtpRequestResponse,
    OtpVerifyPayload,
    OtpVerifyResponse,
)
from app.security import AppError, get_client_ip, hash_identifier, verify_request_origin

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _as_utc(value: datetime) -> datetime:
    """Normalize SQLite naive datetimes and Postgres aware datetimes to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _hash_otp_code(*, challenge_id: str, email_hash: str, code: str, secret: str) -> str:
    msg = f"{challenge_id}:{email_hash}:{code}".encode()
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def _enforce_rate_limit(
    limiter: SlidingWindowRateLimiter,
    key: str,
    *,
    limit: int,
    window_seconds: int,
    message: str,
) -> None:
    allowed, retry_after = limiter.check_and_record(
        key,
        limit=limit,
        window_seconds=window_seconds,
    )
    if not allowed:
        raise AppError(
            status_code=429,
            error_code="rate_limited",
            message=message,
            headers={"Retry-After": str(retry_after)},
        )


def _require_configured(auth_provider: AuthProvider, email_sender: EmailSender) -> None:
    if not (auth_provider.is_configured and email_sender.is_configured):
        raise AppError(
            status_code=503,
            error_code="auth_not_configured",
            message=(
                "Firebase Auth and Resend email delivery are not configured yet. "
                "Update your .env file with Firebase and Resend settings and restart the backend."
            ),
        )


@router.post("/otp/request", response_model=OtpRequestResponse)
async def request_otp(
    payload: OtpRequestPayload,
    request: Request,
    settings: Settings = Depends(get_settings_dep),
    auth_provider: AuthProvider = Depends(get_auth_provider),
    email_sender: EmailSender = Depends(get_email_sender),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    db: Session = Depends(get_db),
) -> OtpRequestResponse:
    """Generate a hashed 6-digit OTP challenge and send it via Resend."""
    _require_configured(auth_provider, email_sender)

    if payload.mode == "signup":
        if not (payload.terms_accepted and payload.privacy_accepted):
            raise AppError(
                status_code=400,
                error_code="consent_required",
                message=(
                    "Please accept both the Terms and Conditions and Privacy Notice "
                    "to create an account."
                ),
            )
        if (
            payload.terms_version != settings.terms_version
            or payload.privacy_version != settings.privacy_version
        ):
            raise AppError(
                status_code=400,
                error_code="consent_version_mismatch",
                message="Legal document versions are outdated. Reload the page and review them.",
            )

    client_ip = get_client_ip(request, trust_proxy_headers=settings.trust_proxy_headers)
    ip_key = f"otp_req:ip:{hash_identifier(client_ip, settings.rate_limit_secret)}"
    email_hash = hash_identifier(payload.email, settings.otp_secret)
    email_limit_key = f"otp_req:em:{hash_identifier(payload.email, settings.rate_limit_secret)}"

    _enforce_rate_limit(
        limiter,
        ip_key,
        limit=settings.rate_limit_otp_request_per_ip,
        window_seconds=settings.rate_limit_otp_request_window_seconds,
        message="Too many verification code requests from this network. Please wait and try again.",
    )
    _enforce_rate_limit(
        limiter,
        email_limit_key,
        limit=settings.rate_limit_otp_request_per_email,
        window_seconds=settings.rate_limit_otp_request_window_seconds,
        message="Too many verification codes requested for this email. Please wait and try again.",
    )

    if payload.mode == "signin":
        exists = await auth_provider.user_exists(payload.email)
        if not exists:
            # Uniform message prevents leaking whether an email is registered.
            return OtpRequestResponse(
                status="sent",
                message=(
                    "If an account exists for that email, we sent a verification code. "
                    "New here? Switch to Create account to accept the Terms and Privacy Notice."
                ),
                expires_in=settings.auth_otp_expiry_seconds,
                resend_after=settings.auth_otp_resend_seconds,
            )

    now = datetime.now(UTC)
    # Invalidate any previously issued unused challenges for this email.
    db.execute(
        update(EmailOtpChallenge)
        .where(
            EmailOtpChallenge.email_hash == email_hash,
            EmailOtpChallenge.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )

    challenge_id = uuid.uuid4().hex
    otp_code = f"{secrets.randbelow(1_000_000):06d}"
    code_hash = _hash_otp_code(
        challenge_id=challenge_id,
        email_hash=email_hash,
        code=otp_code,
        secret=settings.otp_secret,
    )
    challenge = EmailOtpChallenge(
        id=challenge_id,
        email_hash=email_hash,
        code_hash=code_hash,
        purpose=payload.mode,
        terms_version=payload.terms_version if payload.mode == "signup" else None,
        privacy_version=payload.privacy_version if payload.mode == "signup" else None,
        attempts=0,
        max_attempts=settings.otp_max_attempts,
        created_at=now,
        expires_at=now + timedelta(seconds=settings.auth_otp_expiry_seconds),
        consumed_at=None,
    )
    db.add(challenge)
    db.commit()

    expires_minutes = max(1, int(math.ceil(settings.auth_otp_expiry_seconds / 60)))
    try:
        await email_sender.send_otp_email(
            to_email=payload.email,
            code=otp_code,
            expires_minutes=expires_minutes,
        )
    except AppError:
        # Remove unusable challenge if email delivery failed.
        db.delete(challenge)
        db.commit()
        raise
    finally:
        del otp_code

    return OtpRequestResponse(
        status="sent",
        message=(
            "We sent a 6-digit verification code to your email address. "
            "Check your inbox and spam folder."
        ),
        expires_in=settings.auth_otp_expiry_seconds,
        resend_after=settings.auth_otp_resend_seconds,
    )


@router.post("/otp/verify", response_model=OtpVerifyResponse)
async def verify_otp(
    payload: OtpVerifyPayload,
    request: Request,
    settings: Settings = Depends(get_settings_dep),
    auth_provider: AuthProvider = Depends(get_auth_provider),
    email_sender: EmailSender = Depends(get_email_sender),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    db: Session = Depends(get_db),
) -> OtpVerifyResponse:
    """Verify a 6-digit OTP atomically and return a Firebase custom token."""
    _require_configured(auth_provider, email_sender)

    client_ip = get_client_ip(request, trust_proxy_headers=settings.trust_proxy_headers)
    ip_key = f"otp_ver:ip:{hash_identifier(client_ip, settings.rate_limit_secret)}"
    email_hash = hash_identifier(payload.email, settings.otp_secret)
    email_limit_key = f"otp_ver:em:{hash_identifier(payload.email, settings.rate_limit_secret)}"

    _enforce_rate_limit(
        limiter,
        ip_key,
        limit=settings.rate_limit_otp_verify_per_ip,
        window_seconds=settings.rate_limit_otp_verify_window_seconds,
        message="Too many verification attempts from this network. Please wait and try again.",
    )
    _enforce_rate_limit(
        limiter,
        email_limit_key,
        limit=settings.rate_limit_otp_verify_per_email,
        window_seconds=settings.rate_limit_otp_verify_window_seconds,
        message=(
            "Too many verification attempts for this email. "
            "Please wait and request a new code."
        ),
    )

    challenge = db.scalar(
        select(EmailOtpChallenge)
        .where(
            EmailOtpChallenge.email_hash == email_hash,
            EmailOtpChallenge.consumed_at.is_(None),
        )
        .order_by(EmailOtpChallenge.created_at.desc())
        .limit(1)
    )
    if challenge is None:
        raise AppError(
            status_code=400,
            error_code="otp_invalid",
            message=(
                "That code is invalid or has already been used. "
                "Request a new code and try again."
            ),
        )

    now = datetime.now(UTC)
    if now > _as_utc(challenge.expires_at):
        challenge.consumed_at = now
        db.commit()
        raise AppError(
            status_code=400,
            error_code="otp_expired",
            message="That verification code has expired. Request a new code.",
        )

    if challenge.attempts >= challenge.max_attempts:
        challenge.consumed_at = now
        db.commit()
        raise AppError(
            status_code=429,
            error_code="otp_attempts_exceeded",
            message="Too many incorrect attempts for this code. Please request a new one.",
        )

    expected_hash = _hash_otp_code(
        challenge_id=challenge.id,
        email_hash=email_hash,
        code=payload.code,
        secret=settings.otp_secret,
    )
    if not hmac.compare_digest(challenge.code_hash, expected_hash):
        challenge.attempts += 1
        if challenge.attempts >= challenge.max_attempts:
            challenge.consumed_at = now
            db.commit()
            raise AppError(
                status_code=429,
                error_code="otp_attempts_exceeded",
                message="Too many incorrect attempts for this code. Please request a new one.",
            )
        db.commit()
        raise AppError(
            status_code=400,
            error_code="otp_invalid",
            message=(
                "That code is invalid or has already been used. "
                "Request a new code and try again."
            ),
        )

    # Atomically consume the challenge so concurrent replay requests cannot both succeed.
    consumed = db.execute(
        update(EmailOtpChallenge)
        .where(
            EmailOtpChallenge.id == challenge.id,
            EmailOtpChallenge.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    db.commit()
    if consumed.rowcount != 1:
        raise AppError(
            status_code=400,
            error_code="otp_invalid",
            message=(
                "That code is invalid or has already been used. "
                "Request a new code and try again."
            ),
        )

    allow_create = challenge.purpose == "signup"
    identity = await auth_provider.get_or_create_user(payload.email, allow_create=allow_create)
    custom_token = await auth_provider.create_custom_token(identity.user_id)
    user = upsert_user(db, identity)

    if challenge.purpose == "signup" and challenge.terms_version and challenge.privacy_version:
        record_legal_acceptance(
            db,
            user,
            settings,
            terms_accepted=True,
            privacy_accepted=True,
            terms_version=challenge.terms_version,
            privacy_version=challenge.privacy_version,
            source="signup_otp",
        )
    elif payload.terms_accepted or payload.privacy_accepted:
        record_legal_acceptance(
            db,
            user,
            settings,
            terms_accepted=payload.terms_accepted,
            privacy_accepted=payload.privacy_accepted,
            terms_version=payload.terms_version,
            privacy_version=payload.privacy_version,
            source="signup_otp",
        )

    return OtpVerifyResponse(
        custom_token=custom_token,
        user=build_user_summary(db, user, settings),
    )


@router.post("/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    authorization: str | None = Header(default=None, alias="Authorization"),
    settings: Settings = Depends(get_settings_dep),
    auth_provider: AuthProvider = Depends(get_auth_provider),
) -> Response:
    """Revoke Firebase refresh tokens for the authenticated user on logout."""
    verify_request_origin(request, settings.allowed_origins)
    if authorization and auth_provider.is_configured:
        try:
            token = extract_bearer_token(authorization)
            identity = await auth_provider.verify_id_token(token)
            await auth_provider.revoke_sessions(identity.user_id)
        except AppError:
            pass
    response.status_code = 204
    return response
