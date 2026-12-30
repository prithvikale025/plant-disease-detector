"""Security utilities: error helpers, HMAC key hashing, headers, and CSRF Origin checks."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Iterable
from urllib.parse import urlparse

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint


class AppError(Exception):
    """Domain error translated safely to a JSON response without leaking internals."""

    def __init__(
        self,
        status_code: int,
        error_code: str,
        message: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message
        self.headers = headers or {}


def error_response(
    status_code: int,
    error_code: str,
    message: str,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error_code": error_code, "message": message},
        headers=headers,
    )


def hash_identifier(value: str, secret: str) -> str:
    """Return a keyed HMAC-SHA256 digest so raw emails/IPs are never logged or keyed in RAM."""
    digest = hmac.new(
        key=secret.encode("utf-8"),
        msg=value.strip().lower().encode("utf-8"),
        digestmod=hashlib.sha256,
    )
    return digest.hexdigest()


def get_client_ip(request: Request, *, trust_proxy_headers: bool) -> str:
    """Extract client IP safely without trusting spoofable X-Forwarded-For by default."""
    if trust_proxy_headers:
        forwarded_for = request.headers.get("x-forwarded-for", "")
        if forwarded_for:
            first_hop = forwarded_for.split(",")[0].strip()
            if first_hop:
                return first_hop
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def verify_request_origin(request: Request, allowed_origins: Iterable[str]) -> None:
    """Reject cross-origin requests on cookie-authenticated endpoints (CSRF defense)."""
    allowed = {origin.rstrip("/").lower() for origin in allowed_origins}
    origin = request.headers.get("origin")
    if origin:
        if origin.rstrip("/").lower() not in allowed:
            raise AppError(
                status_code=403,
                error_code="invalid_origin",
                message="Request origin is not permitted.",
            )
        return

    referer = request.headers.get("referer")
    if referer:
        parsed = urlparse(referer)
        referer_origin = f"{parsed.scheme}://{parsed.netloc}".lower()
        if referer_origin not in allowed:
            raise AppError(
                status_code=403,
                error_code="invalid_origin",
                message="Request origin is not permitted.",
            )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach hardened security response headers to every API response."""

    def __init__(self, app: object, *, is_production: bool, docs_enabled: bool) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._is_production = is_production
        self._docs_enabled = docs_enabled

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")

        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault(
                "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
            )
        elif not self._docs_enabled:
            response.headers.setdefault(
                "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
            )

        if self._is_production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response
