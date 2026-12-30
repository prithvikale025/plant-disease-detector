"""Public non-secret runtime configuration endpoint for the frontend."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.auth import AuthProvider
from app.config import Settings
from app.deps import get_auth_provider, get_email_sender, get_model_service, get_settings_dep
from app.email_service import EmailSender
from app.image_validation import ALLOWED_MIME_TYPES
from app.ml_service import ModelService
from app.schemas import (
    FirebasePublicConfig,
    ModelPublicInfo,
    PublicConfigResponse,
    SupportedClassInfo,
    SupportedPlantInfo,
)

router = APIRouter(tags=["config"])


@router.get("/api/v1/config", response_model=PublicConfigResponse)
async def public_config(
    settings: Settings = Depends(get_settings_dep),
    auth_provider: AuthProvider = Depends(get_auth_provider),
    email_sender: EmailSender = Depends(get_email_sender),
    model_service: ModelService = Depends(get_model_service),
) -> PublicConfigResponse:
    """Return safe public metadata (no secrets, no service account paths, no API keys)."""
    model_status = model_service.status
    model_info = (
        ModelPublicInfo(
            architecture=model_status.architecture,
            model_version=model_status.model_version,
            num_classes=model_status.num_classes,
            trained_at=model_status.trained_at,
            supported_classes=[
                SupportedClassInfo(
                    class_name=item["class_name"],
                    label=item["label"],
                    plant=item.get("plant"),
                )
                for item in model_status.supported_classes
            ],
            supported_plants=[
                SupportedPlantInfo(
                    name=item["name"],
                    class_count=int(item["class_count"]),
                )
                for item in model_status.supported_plants
            ],
        )
        if model_status.ready
        else None
    )
    raw_fb = settings.firebase_web_config
    fb_config = FirebasePublicConfig(**raw_fb) if raw_fb is not None else None
    fully_configured = auth_provider.is_configured and email_sender.is_configured

    return PublicConfigResponse(
        auth_configured=fully_configured,
        firebase_config=fb_config if fully_configured else None,
        model_ready=model_status.ready,
        model_message=model_status.message,
        model_info=model_info,
        terms_version=settings.terms_version,
        privacy_version=settings.privacy_version,
        otp_expiry_seconds=settings.auth_otp_expiry_seconds,
        otp_resend_seconds=settings.auth_otp_resend_seconds,
        max_upload_bytes=settings.max_upload_bytes,
        accepted_mime_types=sorted(ALLOWED_MIME_TYPES),
    )
