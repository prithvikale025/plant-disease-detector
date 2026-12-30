"""Firebase Admin Auth adapter and Bearer ID token verification.

Verifies Firebase ID tokens strictly server-side using firebase-admin (`check_revoked=True`).
Never trusts client-supplied user IDs and includes no production bypass or fixed OTP.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Protocol

from starlette.concurrency import run_in_threadpool

from app.config import Settings
from app.security import AppError

logger = logging.getLogger("app.auth")


@dataclass(frozen=True)
class AuthenticatedIdentity:
    user_id: str
    email: str


class AuthProvider(Protocol):
    """Interface for Firebase Auth operations (real Admin SDK in runtime, mocks in tests)."""

    @property
    def is_configured(self) -> bool: ...

    async def user_exists(self, email: str) -> bool: ...

    async def get_or_create_user(
        self, email: str, *, allow_create: bool
    ) -> AuthenticatedIdentity: ...

    async def create_custom_token(self, user_id: str) -> str: ...

    async def verify_id_token(self, id_token: str) -> AuthenticatedIdentity: ...

    async def revoke_sessions(self, user_id: str) -> None: ...


class FirebaseAuthProvider:
    """Server-side Firebase Admin Auth provider backed by a service account JSON key."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._firebase_app = None
        self._initialized = False

    @property
    def is_configured(self) -> bool:
        return self._settings.auth_configured

    def _ensure_admin_app(self):
        if self._initialized and self._firebase_app is not None:
            return self._firebase_app

        sa_json = self._settings.firebase_service_account_json.strip()
        sa_path = self._settings.resolved_firebase_service_account
        has_json = sa_json.startswith("{") and sa_json.endswith("}")
        has_file = sa_path is not None and sa_path.is_file()

        if not has_json and not has_file:
            raise AppError(
                status_code=503,
                error_code="auth_not_configured",
                message=(
                    "Firebase Admin credentials are not configured yet. Set "
                    "FIREBASE_SERVICE_ACCOUNT_PATH or FIREBASE_SERVICE_ACCOUNT_JSON "
                    "and restart the backend."
                ),
            )

        try:
            import firebase_admin
            from firebase_admin import credentials
        except ImportError as exc:
            raise AppError(
                status_code=503,
                error_code="auth_not_configured",
                message=(
                    "firebase-admin is not installed. Run pip install -r backend/requirements.txt "
                    "and restart the backend."
                ),
            ) from exc

        app_name = "plant-disease-detector"
        try:
            self._firebase_app = firebase_admin.get_app(app_name)
        except ValueError:
            if has_json:
                try:
                    cred_info = json.loads(sa_json)
                except ValueError as exc:
                    raise AppError(
                        status_code=503,
                        error_code="auth_not_configured",
                        message="FIREBASE_SERVICE_ACCOUNT_JSON is not valid JSON.",
                    ) from exc
                cred = credentials.Certificate(cred_info)
            else:
                cred = credentials.Certificate(str(sa_path))
            self._firebase_app = firebase_admin.initialize_app(cred, name=app_name)

        self._initialized = True
        return self._firebase_app

    def _user_exists_sync(self, email: str) -> bool:
        from firebase_admin import auth

        fb_app = self._ensure_admin_app()
        try:
            auth.get_user_by_email(email, app=fb_app)
            return True
        except auth.UserNotFoundError:
            return False

    def _get_or_create_user_sync(
        self, email: str, *, allow_create: bool
    ) -> AuthenticatedIdentity:
        from firebase_admin import auth

        fb_app = self._ensure_admin_app()
        try:
            record = auth.get_user_by_email(email, app=fb_app)
            if not record.email_verified:
                record = auth.update_user(record.uid, email_verified=True, app=fb_app)
            return AuthenticatedIdentity(
                user_id=record.uid,
                email=(record.email or email).strip().lower(),
            )
        except auth.UserNotFoundError:
            if not allow_create:
                raise AppError(
                    status_code=400,
                    error_code="otp_invalid",
                    message=(
                        "That code is invalid or has already been used. "
                        "Request a new code and try again."
                    ),
                ) from None
            record = auth.create_user(email=email, email_verified=True, app=fb_app)
            return AuthenticatedIdentity(
                user_id=record.uid,
                email=(record.email or email).strip().lower(),
            )

    def _create_custom_token_sync(self, user_id: str) -> str:
        from firebase_admin import auth

        fb_app = self._ensure_admin_app()
        raw = auth.create_custom_token(user_id, app=fb_app)
        return raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)

    def _verify_id_token_sync(self, id_token: str) -> AuthenticatedIdentity:
        from firebase_admin import auth

        fb_app = self._ensure_admin_app()
        try:
            decoded = auth.verify_id_token(id_token, app=fb_app, check_revoked=True)
        except auth.RevokedIdTokenError as exc:
            raise AppError(
                status_code=401,
                error_code="invalid_token",
                message="Your session has been revoked. Please sign in again.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
        except auth.ExpiredIdTokenError as exc:
            raise AppError(
                status_code=401,
                error_code="token_expired",
                message="Your session has expired. Please sign in again.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
        except (auth.InvalidIdTokenError, ValueError) as exc:
            raise AppError(
                status_code=401,
                error_code="invalid_token",
                message="Your session is invalid. Please sign in again.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

        uid = str(decoded.get("uid") or decoded.get("sub") or "").strip()
        email = str(decoded.get("email") or "").strip().lower()
        if not uid:
            raise AppError(
                status_code=401,
                error_code="invalid_token",
                message="Invalid authentication token.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not email:
            record = auth.get_user(uid, app=fb_app)
            email = (record.email or "").strip().lower()
        if not email:
            raise AppError(
                status_code=401,
                error_code="invalid_token",
                message="Account is missing a verified email address.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return AuthenticatedIdentity(user_id=uid, email=email)

    def _revoke_sessions_sync(self, user_id: str) -> None:
        from firebase_admin import auth

        fb_app = self._ensure_admin_app()
        auth.revoke_refresh_tokens(user_id, app=fb_app)

    async def user_exists(self, email: str) -> bool:
        try:
            return await run_in_threadpool(self._user_exists_sync, email)
        except AppError:
            raise
        except Exception as exc:
            logger.warning("Firebase user lookup failed (%s)", type(exc).__name__)
            raise AppError(
                status_code=502,
                error_code="auth_provider_error",
                message="Could not reach the authentication service. Please try again shortly.",
            ) from exc

    async def get_or_create_user(
        self, email: str, *, allow_create: bool
    ) -> AuthenticatedIdentity:
        try:
            return await run_in_threadpool(
                self._get_or_create_user_sync, email, allow_create=allow_create
            )
        except AppError:
            raise
        except Exception as exc:
            logger.warning("Firebase user provisioning failed (%s)", type(exc).__name__)
            raise AppError(
                status_code=502,
                error_code="auth_provider_error",
                message="Could not complete sign-in right now. Please try again shortly.",
            ) from exc

    async def create_custom_token(self, user_id: str) -> str:
        try:
            return await run_in_threadpool(self._create_custom_token_sync, user_id)
        except AppError:
            raise
        except Exception as exc:
            logger.warning("Firebase custom token creation failed (%s)", type(exc).__name__)
            raise AppError(
                status_code=502,
                error_code="auth_provider_error",
                message="Could not create a session token. Please try again shortly.",
            ) from exc

    async def verify_id_token(self, id_token: str) -> AuthenticatedIdentity:
        try:
            return await run_in_threadpool(self._verify_id_token_sync, id_token)
        except AppError:
            raise
        except Exception as exc:
            logger.warning("Firebase ID token verification failed (%s)", type(exc).__name__)
            raise AppError(
                status_code=502,
                error_code="auth_provider_error",
                message="Could not verify your session right now. Please try again.",
            ) from exc

    async def revoke_sessions(self, user_id: str) -> None:
        try:
            await run_in_threadpool(self._revoke_sessions_sync, user_id)
        except Exception as exc:
            logger.warning("Firebase refresh token revocation failed (%s)", type(exc).__name__)


def extract_bearer_token(authorization_header: str | None) -> str:
    """Strictly parse `Authorization: Bearer <token>` header."""
    if not authorization_header:
        raise AppError(
            status_code=401,
            error_code="authentication_required",
            message="Please sign in to continue.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AppError(
            status_code=401,
            error_code="invalid_authorization_header",
            message="Invalid authorization credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return parts[1].strip()
