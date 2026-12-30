"""Transactional email delivery via Brevo or Resend HTTPS APIs (port 443).

Never logs recipient emails, OTP values, or API keys.
"""

from __future__ import annotations

import logging
from typing import Protocol

import httpx

from app.config import Settings
from app.security import AppError

logger = logging.getLogger("app.email")

RESEND_EMAILS_URL = "https://api.resend.com/emails"
BREVO_EMAILS_URL = "https://api.brevo.com/v3/smtp/email"


def _build_otp_bodies(code: str, expires_minutes: int) -> tuple[str, str, str]:
    subject = "Your Plant Disease Detector verification code"
    text_body = (
        f"Your one-time verification code is: {code}\n\n"
        f"This code expires in {expires_minutes} minutes and can only be used once.\n"
        "If you did not request this code, you can safely ignore this email."
    )
    html_body = (
        "<div style=\"font-family:system-ui,-apple-system,sans-serif;color:#17201b;\">"
        "<h2 style=\"margin:0 0 12px;\">Your verification code</h2>"
        "<p style=\"margin:0 0 16px;\">Enter this code in Plant Disease Detector:</p>"
        "<p style=\"font-size:28px;font-weight:700;letter-spacing:0.22em;"
        f"margin:0 0 16px;color:#1b4d39;\">{code}</p>"
        f"<p style=\"font-size:14px;color:#4a574f;margin:0;\">"
        f"This code expires in {expires_minutes} minutes and can only be used once. "
        "If you did not request it, ignore this email.</p>"
        "</div>"
    )
    return subject, text_body, html_body


class EmailSender(Protocol):
    """Interface for OTP email delivery (Brevo/Resend in runtime, fakes in tests)."""

    @property
    def is_configured(self) -> bool: ...

    async def send_otp_email(self, *, to_email: str, code: str, expires_minutes: int) -> None: ...


class ResendEmailSender:
    """Async Resend client using a sending-access API key over HTTPS."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._settings = settings
        self._api_key = settings.resend_api_key.strip()
        self._from_email = settings.resend_from_email.strip()
        self._client = client

    @property
    def is_configured(self) -> bool:
        return self._settings.resend_configured

    async def send_otp_email(self, *, to_email: str, code: str, expires_minutes: int) -> None:
        if not self.is_configured:
            raise AppError(
                status_code=503,
                error_code="auth_not_configured",
                message=(
                    "Email delivery is not configured yet. Set RESEND_API_KEY and "
                    "RESEND_FROM_EMAIL (or Brevo settings) and restart the backend."
                ),
            )

        subject, text_body, html_body = _build_otp_bodies(code, expires_minutes)
        payload = {
            "from": self._from_email,
            "to": [to_email],
            "subject": subject,
            "text": text_body,
            "html": html_body,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        try:
            if self._client is not None:
                response = await self._client.post(
                    RESEND_EMAILS_URL, headers=headers, json=payload
                )
            else:
                async with httpx.AsyncClient(
                    timeout=self._settings.email_timeout_seconds,
                    follow_redirects=False,
                ) as client:
                    response = await client.post(
                        RESEND_EMAILS_URL, headers=headers, json=payload
                    )
        except httpx.RequestError as exc:
            logger.warning("Email delivery network error (%s)", type(exc).__name__)
            raise AppError(
                status_code=502,
                error_code="email_delivery_failed",
                message="Could not reach the email delivery service. Please try again shortly.",
            ) from exc

        if 200 <= response.status_code < 300:
            return

        if response.status_code == 429:
            raise AppError(
                status_code=429,
                error_code="rate_limited",
                message="Too many verification emails were sent. Please wait before trying again.",
            )

        logger.warning("Resend rejected request with HTTP %s", response.status_code)
        raise AppError(
            status_code=502,
            error_code="email_delivery_failed",
            message=(
                "Could not send the verification email. Check your Resend API key and "
                "sender domain settings."
            ),
        )


class BrevoEmailSender:
    """Async Brevo transactional API client over HTTPS (port 443)."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._settings = settings
        self._api_key = settings.brevo_api_key.strip()
        self._sender_email = settings.brevo_sender_email.strip()
        self._sender_name = settings.brevo_sender_name.strip() or "Plant Disease Detector"
        self._client = client

    @property
    def is_configured(self) -> bool:
        return self._settings.brevo_configured

    async def send_otp_email(self, *, to_email: str, code: str, expires_minutes: int) -> None:
        if not self.is_configured:
            raise AppError(
                status_code=503,
                error_code="auth_not_configured",
                message=(
                    "Email delivery is not configured yet. Set BREVO_API_KEY and "
                    "BREVO_SENDER_EMAIL and restart the backend."
                ),
            )

        subject, text_body, html_body = _build_otp_bodies(code, expires_minutes)
        payload = {
            "sender": {"name": self._sender_name, "email": self._sender_email},
            "to": [{"email": to_email}],
            "subject": subject,
            "textContent": text_body,
            "htmlContent": html_body,
        }
        headers = {
            "api-key": self._api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        try:
            if self._client is not None:
                response = await self._client.post(
                    BREVO_EMAILS_URL, headers=headers, json=payload
                )
            else:
                async with httpx.AsyncClient(
                    timeout=self._settings.email_timeout_seconds,
                    follow_redirects=False,
                ) as client:
                    response = await client.post(
                        BREVO_EMAILS_URL, headers=headers, json=payload
                    )
        except httpx.RequestError as exc:
            logger.warning("Brevo email network error (%s)", type(exc).__name__)
            raise AppError(
                status_code=502,
                error_code="email_delivery_failed",
                message="Could not reach the email delivery service. Please try again shortly.",
            ) from exc

        if 200 <= response.status_code < 300:
            return

        if response.status_code == 429:
            raise AppError(
                status_code=429,
                error_code="rate_limited",
                message="Too many verification emails were sent. Please wait before trying again.",
            )

        logger.warning("Brevo rejected request with HTTP %s", response.status_code)
        raise AppError(
            status_code=502,
            error_code="email_delivery_failed",
            message=(
                "Could not send the verification email. Check your Brevo API key and "
                "verified sender email."
            ),
        )


def build_email_sender(settings: Settings) -> EmailSender:
    """Prefer Brevo HTTPS API when configured; otherwise use Resend."""
    if settings.brevo_configured:
        return BrevoEmailSender(settings)
    return ResendEmailSender(settings)
