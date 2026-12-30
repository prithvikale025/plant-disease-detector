"""Authenticated account profile and legal consent endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import Settings
from app.deps import (
    build_user_summary,
    get_current_user,
    get_db,
    get_settings_dep,
    record_legal_acceptance,
)
from app.models import User
from app.schemas import ConsentPayload, UserSummary

router = APIRouter(prefix="/api/v1/account", tags=["account"])


@router.get("/me", response_model=UserSummary)
async def get_me(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> UserSummary:
    """Return authenticated user's profile and recorded legal acceptance versions."""
    return build_user_summary(db, user, settings)


@router.post("/consent", response_model=UserSummary)
async def accept_legal_documents(
    payload: ConsentPayload,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> UserSummary:
    """Record acceptance of current Terms and Privacy Notice with server UTC timestamp."""
    record_legal_acceptance(
        db,
        user,
        settings,
        terms_accepted=payload.terms_accepted,
        privacy_accepted=payload.privacy_accepted,
        terms_version=payload.terms_version,
        privacy_version=payload.privacy_version,
        source="consent_gate",
    )
    return build_user_summary(db, user, settings)
