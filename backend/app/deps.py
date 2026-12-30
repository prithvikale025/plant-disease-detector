"""Shared FastAPI dependencies for DB sessions, auth verification, and consent checks."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import AuthenticatedIdentity, AuthProvider, extract_bearer_token
from app.config import Settings
from app.db import session_dependency
from app.email_service import EmailSender
from app.ml_service import ModelService
from app.models import LegalAcceptance, User
from app.rate_limit import SlidingWindowRateLimiter
from app.schemas import LegalAcceptanceInfo, UserSummary
from app.security import AppError


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_auth_provider(request: Request) -> AuthProvider:
    return request.app.state.auth_provider


def get_email_sender(request: Request) -> EmailSender:
    return request.app.state.email_sender


def get_model_service(request: Request) -> ModelService:
    return request.app.state.model_service


def get_rate_limiter(request: Request) -> SlidingWindowRateLimiter:
    return request.app.state.rate_limiter


def get_db(request: Request) -> Generator[Session, None, None]:
    yield from session_dependency(request.app.state.session_factory)


def upsert_user(db: Session, identity: AuthenticatedIdentity) -> User:
    """Create or update a local user mirror keyed strictly by verified Firebase UID."""
    now = datetime.now(UTC)
    user = db.get(User, identity.user_id)
    if user is None:
        existing_email_user = db.scalar(select(User).where(User.email == identity.email))
        if existing_email_user is not None and existing_email_user.id != identity.user_id:
            existing_email_user.email = f"replaced-{existing_email_user.id[:12]}@invalid.local"
            db.flush()
        user = User(
            id=identity.user_id,
            email=identity.email,
            created_at=now,
            last_sign_in_at=now,
        )
        db.add(user)
    else:
        user.email = identity.email
        user.last_sign_in_at = now
    db.commit()
    db.refresh(user)
    return user


def record_legal_acceptance(
    db: Session,
    user: User,
    settings: Settings,
    *,
    terms_accepted: bool,
    privacy_accepted: bool,
    terms_version: str | None,
    privacy_version: str | None,
    source: str,
) -> LegalAcceptance:
    """Validate versions and persist an immutable server-timestamped acceptance record."""
    if not (terms_accepted and privacy_accepted):
        raise AppError(
            status_code=400,
            error_code="consent_required",
            message="You must accept both the Terms and Conditions and Privacy Notice.",
        )
    if terms_version != settings.terms_version or privacy_version != settings.privacy_version:
        raise AppError(
            status_code=400,
            error_code="consent_version_mismatch",
            message=(
                "The legal document version is outdated. "
                "Please review and accept the latest versions."
            ),
        )

    existing = db.scalar(
        select(LegalAcceptance).where(
            LegalAcceptance.user_id == user.id,
            LegalAcceptance.terms_version == settings.terms_version,
            LegalAcceptance.privacy_version == settings.privacy_version,
        )
    )
    if existing is not None:
        return existing

    acceptance = LegalAcceptance(
        user_id=user.id,
        terms_version=settings.terms_version,
        privacy_version=settings.privacy_version,
        acceptance_source=source,
        accepted_at=datetime.now(UTC),
    )
    db.add(acceptance)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(LegalAcceptance).where(
                LegalAcceptance.user_id == user.id,
                LegalAcceptance.terms_version == settings.terms_version,
                LegalAcceptance.privacy_version == settings.privacy_version,
            )
        )
        if existing is not None:
            return existing
        raise
    db.refresh(acceptance)
    return acceptance


def build_user_summary(db: Session, user: User, settings: Settings) -> UserSummary:
    """Summarize verified user account and legal consent status."""
    acceptances = list(
        db.scalars(
            select(LegalAcceptance)
            .where(LegalAcceptance.user_id == user.id)
            .order_by(LegalAcceptance.accepted_at.desc(), LegalAcceptance.id.desc())
        )
    )
    latest = acceptances[0] if acceptances else None
    consent_current = any(
        item.terms_version == settings.terms_version
        and item.privacy_version == settings.privacy_version
        for item in acceptances
    )
    latest_info = (
        LegalAcceptanceInfo(
            terms_version=latest.terms_version,
            privacy_version=latest.privacy_version,
            accepted_at=latest.accepted_at,
            acceptance_source=latest.acceptance_source,
        )
        if latest is not None
        else None
    )
    return UserSummary(
        id=user.id,
        email=user.email,
        consent_current=consent_current,
        required_terms_version=settings.terms_version,
        required_privacy_version=settings.privacy_version,
        latest_acceptance=latest_info,
    )


async def get_current_user(
    authorization: str | None = Header(default=None, alias="Authorization"),
    auth_provider: AuthProvider = Depends(get_auth_provider),
    db: Session = Depends(get_db),
) -> User:
    """Verify Firebase Bearer ID token via Admin SDK and load local user record."""
    token = extract_bearer_token(authorization)
    identity = await auth_provider.verify_id_token(token)
    return upsert_user(db, identity)


def require_current_consent(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> User:
    """Ensure the authenticated user has accepted the active Terms and Privacy versions."""
    summary = build_user_summary(db, user, settings)
    if not summary.consent_current:
        raise AppError(
            status_code=403,
            error_code="consent_required",
            message=(
                "Please review and accept the current Terms and Conditions and Privacy Notice "
                "before scanning a plant."
            ),
        )
    return user
