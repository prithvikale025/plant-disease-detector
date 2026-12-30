"""Authenticated plant image inference endpoint (in-memory only, no image retention)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile
from starlette.concurrency import run_in_threadpool

from app.config import Settings
from app.deps import (
    get_model_service,
    get_rate_limiter,
    get_settings_dep,
    require_current_consent,
)
from app.image_validation import read_and_validate_upload
from app.ml_service import ModelService
from app.models import User
from app.rate_limit import SlidingWindowRateLimiter
from app.schemas import ImageMetadataSummary, PredictResponse
from app.security import AppError, hash_identifier

router = APIRouter(tags=["predict"])


@router.post("/api/v1/predict", response_model=PredictResponse)
async def predict_plant_image(
    file: UploadFile = File(...),
    plant_filter: str | None = Form(default=None),
    user: User = Depends(require_current_consent),
    settings: Settings = Depends(get_settings_dep),
    model_service: ModelService = Depends(get_model_service),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
) -> PredictResponse:
    """Validate an uploaded leaf image in memory and return top-3 model estimates."""
    user_key = f"predict:u:{hash_identifier(user.id, settings.rate_limit_secret)}"
    allowed, retry_after = limiter.check_and_record(
        user_key,
        limit=settings.rate_limit_predict_per_user,
        window_seconds=settings.rate_limit_predict_window_seconds,
    )
    if not allowed:
        raise AppError(
            status_code=429,
            error_code="rate_limited",
            message="Too many scans submitted. Please wait a moment before trying again.",
            headers={"Retry-After": str(retry_after)},
        )

    if not model_service.status.ready:
        raise AppError(
            status_code=503,
            error_code="model_unavailable",
            message=model_service.status.message,
        )

    validated = await read_and_validate_upload(file, settings)
    try:
        result = await run_in_threadpool(
            model_service.predict, validated.image, 3, plant_filter
        )
        return PredictResponse(
            predicted_class=result["predicted_class"],
            predicted_label=result["predicted_label"],
            confidence=result["confidence"],
            top_predictions=result["top_predictions"],
            plant_filter=result.get("plant_filter"),
            model_version=result.get("model_version"),
            disclaimer=result["disclaimer"],
            image_metadata=ImageMetadataSummary(
                format=validated.format_name,
                width=validated.width,
                height=validated.height,
            ),
        )
    finally:
        validated.image.close()
        await file.close()
