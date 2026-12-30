"""FastAPI application factory with security headers, CORS, and safe error handling."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.auth import AuthProvider, FirebaseAuthProvider
from app.config import Settings, get_settings
from app.db import create_db_engine, create_session_factory, init_db
from app.email_service import EmailSender, build_email_sender
from app.ml_service import ModelService
from app.rate_limit import SlidingWindowRateLimiter
from app.routes import account, auth, config, health, predict
from app.security import AppError, SecurityHeadersMiddleware, error_response

logger = logging.getLogger("app")


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # Prevent HTTP client libraries from logging request headers or tokens.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def create_app(
    settings: Settings | None = None,
    *,
    auth_provider: AuthProvider | None = None,
    email_sender: EmailSender | None = None,
    model_service: ModelService | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    _configure_logging(resolved_settings.log_level)

    engine = create_db_engine(resolved_settings.resolved_database_url)
    session_factory = create_session_factory(engine)
    resolved_auth = auth_provider or FirebaseAuthProvider(resolved_settings)
    resolved_email = email_sender or build_email_sender(resolved_settings)
    resolved_ml = model_service or ModelService(
        resolved_settings.resolved_model_dir,
        device_name=resolved_settings.model_device,
    )
    limiter = SlidingWindowRateLimiter()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        init_db(engine)
        if model_service is None:
            resolved_ml.load()
        logger.info(
            "Startup readiness: auth_configured=%s firebase_admin=%s firebase_web=%s "
            "email=%s (brevo=%s, resend=%s)",
            resolved_settings.auth_configured,
            resolved_settings.has_firebase_admin_credentials,
            resolved_settings.firebase_web_config is not None,
            resolved_settings.email_configured,
            resolved_settings.brevo_configured,
            resolved_settings.resend_configured,
        )
        yield
        engine.dispose()

    docs_enabled = resolved_settings.enable_docs and resolved_settings.app_env != "production"
    app = FastAPI(
        title="Plant Disease Detector API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )

    app.state.settings = resolved_settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.auth_provider = resolved_auth
    app.state.email_sender = resolved_email
    app.state.model_service = resolved_ml
    app.state.rate_limiter = limiter

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.add_middleware(
        SecurityHeadersMiddleware,
        is_production=(resolved_settings.app_env == "production"),
        docs_enabled=docs_enabled,
    )

    @app.exception_handler(AppError)
    async def _handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return error_response(
            status_code=exc.status_code,
            error_code=exc.error_code,
            message=exc.message,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Return concise field message without echoing sensitive input values (e.g. OTPs).
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(part) for part in first.get("loc", []) if part != "body")
        msg = str(first.get("msg") or "Invalid request payload.")
        safe_message = f"{loc}: {msg}" if loc else msg
        return error_response(
            status_code=422,
            error_code="validation_error",
            message=safe_message,
        )

    @app.exception_handler(HTTPException)
    async def _handle_http_exception(_request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return error_response(
            status_code=exc.status_code,
            error_code="http_error",
            message=detail,
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("Unhandled server error (%s).", type(exc).__name__)
        return error_response(
            status_code=500,
            error_code="internal_error",
            message="An unexpected server error occurred. Please try again later.",
        )

    app.include_router(health.router)
    app.include_router(config.router)
    app.include_router(auth.router)
    app.include_router(account.router)
    app.include_router(predict.router)

    return app


app = create_app()
