"""Pydantic request and response schemas for the API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class ErrorResponse(BaseModel):
    error_code: str
    message: str


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class SupportedClassInfo(BaseModel):
    class_name: str
    label: str
    plant: str | None = None


class SupportedPlantInfo(BaseModel):
    name: str
    class_count: int


class ModelPublicInfo(BaseModel):
    architecture: str | None = None
    model_version: str | None = None
    num_classes: int | None = None
    trained_at: str | None = None
    supported_classes: list[SupportedClassInfo] = Field(default_factory=list)
    supported_plants: list[SupportedPlantInfo] = Field(default_factory=list)


class FirebasePublicConfig(BaseModel):
    """Public Firebase Web SDK identifiers (contains no private keys or secrets)."""

    api_key: str
    auth_domain: str
    project_id: str
    app_id: str


class PublicConfigResponse(BaseModel):
    auth_configured: bool
    firebase_config: FirebasePublicConfig | None = None
    model_ready: bool
    model_message: str
    model_info: ModelPublicInfo | None = None
    terms_version: str
    privacy_version: str
    otp_expiry_seconds: int
    otp_resend_seconds: int
    max_upload_bytes: int
    accepted_mime_types: list[str]


class OtpRequestPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    mode: Literal["signup", "signin"]
    terms_accepted: bool = False
    privacy_accepted: bool = False
    terms_version: str | None = None
    privacy_version: str | None = None

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class OtpRequestResponse(BaseModel):
    status: Literal["sent"] = "sent"
    message: str
    expires_in: int
    resend_after: int


class OtpVerifyPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    code: str = Field(min_length=6, max_length=6)
    terms_accepted: bool = False
    privacy_accepted: bool = False
    terms_version: str | None = None
    privacy_version: str | None = None

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()

    @field_validator("code")
    @classmethod
    def _validate_numeric_code(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.isdigit():
            raise ValueError("Verification code must contain digits only.")
        return cleaned


class LegalAcceptanceInfo(BaseModel):
    terms_version: str
    privacy_version: str
    accepted_at: datetime
    acceptance_source: str


class UserSummary(BaseModel):
    id: str
    email: str
    consent_current: bool
    required_terms_version: str
    required_privacy_version: str
    latest_acceptance: LegalAcceptanceInfo | None = None


class OtpVerifyResponse(BaseModel):
    custom_token: str
    user: UserSummary


class ConsentPayload(BaseModel):
    terms_accepted: bool
    privacy_accepted: bool
    terms_version: str = Field(min_length=1, max_length=64)
    privacy_version: str = Field(min_length=1, max_length=64)


class PredictionItem(BaseModel):
    class_name: str
    label: str
    confidence: float = Field(ge=0.0, le=1.0)


class ImageMetadataSummary(BaseModel):
    format: str
    width: int
    height: int


class PredictResponse(BaseModel):
    predicted_class: str
    predicted_label: str
    confidence: float = Field(ge=0.0, le=1.0)
    top_predictions: list[PredictionItem]
    plant_filter: str | None = None
    model_version: str | None = None
    disclaimer: str
    image_metadata: ImageMetadataSummary
