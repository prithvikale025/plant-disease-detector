"""Minimal health check route."""

from __future__ import annotations

from fastapi import APIRouter

from app.schemas import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/api/v1/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Liveness check without exposing internal configuration or paths."""
    return HealthResponse(status="ok")
