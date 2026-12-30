import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { ApiError, requestOtp } from "../api";
import { useAuth } from "../auth/AuthContext";

function formatCountdown(totalSeconds: number): string {
  const safe = Math.max(0, totalSeconds);
  const minutes = Math.floor(safe / 60);
  const seconds = safe % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export function AuthPage() {
  const { config, configError, loading, user, completeOtpVerification } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();

  const initialMode = searchParams.get("mode") === "signin" ? "signin" : "signup";
  const [mode, setMode] = useState<"signup" | "signin">(initialMode);
  const [step, setStep] = useState<"email" | "otp">("email");

  const [email, setEmail] = useState("");
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [privacyAccepted, setPrivacyAccepted] = useState(false);
  const [code, setCode] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const [expiryRemaining, setExpiryRemaining] = useState(0);
  const [resendRemaining, setResendRemaining] = useState(0);

  const otpInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const paramMode = searchParams.get("mode");
    if (paramMode === "signin" || paramMode === "signup") {
      setMode(paramMode);
    }
  }, [searchParams]);

  useEffect(() => {
    if (step !== "otp") return;
    otpInputRef.current?.focus();
  }, [step]);

  useEffect(() => {
    if (step !== "otp") return;
    if (expiryRemaining <= 0 && resendRemaining <= 0) return;

    const timer = window.setInterval(() => {
      setExpiryRemaining((prev) => Math.max(0, prev - 1));
      setResendRemaining((prev) => Math.max(0, prev - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [step, expiryRemaining, resendRemaining]);

  if (!loading && user) {
    return <Navigate to={user.consent_current ? "/scan" : "/consent"} replace />;
  }

  const authConfigured = Boolean(config?.auth_configured);
  const termsVersion = config?.terms_version ?? "2026-12-29-draft-v1";
  const privacyVersion = config?.privacy_version ?? "2026-12-29-draft-v1";

  function switchMode(nextMode: "signup" | "signin") {
    setMode(nextMode);
    setErrorMessage(null);
    setStatusMessage(null);
    setSearchParams({ mode: nextMode }, { replace: true });
  }

  async function sendOtp(isResend: boolean) {
    setErrorMessage(null);
    setStatusMessage(null);

    const normalizedEmail = email.trim().toLowerCase();
    if (!normalizedEmail || !normalizedEmail.includes("@")) {
      setErrorMessage("Enter a valid email address.");
      return;
    }

    if (mode === "signup" && (!termsAccepted || !privacyAccepted)) {
      setErrorMessage(
        "Please accept both the draft Terms and Conditions and Privacy Notice to create an account."
      );
      return;
    }

    setSubmitting(true);
    try {
      const response = await requestOtp({
        email: normalizedEmail,
        mode,
        terms_accepted: mode === "signup" ? termsAccepted : false,
        privacy_accepted: mode === "signup" ? privacyAccepted : false,
        terms_version: mode === "signup" ? termsVersion : undefined,
        privacy_version: mode === "signup" ? privacyVersion : undefined,
      });
      setEmail(normalizedEmail);
      setCode("");
      setStep("otp");
      setExpiryRemaining(response.expires_in);
      setResendRemaining(response.resend_after);
      setStatusMessage(
        isResend ? "A new verification code was sent." : response.message
      );
    } catch (error) {
      if (error instanceof ApiError) {
        setErrorMessage(error.message);
        if (error.retryAfterSeconds) {
          setResendRemaining(error.retryAfterSeconds);
        }
      } else {
        setErrorMessage("Could not send the verification code. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleEmailSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await sendOtp(false);
  }

  async function handleOtpSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);

    const cleanedCode = code.trim();
    if (!/^\d{6}$/.test(cleanedCode)) {
      setErrorMessage("Enter the 6-digit code from your email.");
      otpInputRef.current?.focus();
      return;
    }
    if (expiryRemaining <= 0) {
      setErrorMessage("This code has expired. Request a new verification code.");
      return;
    }

    setSubmitting(true);
    try {
      const verifiedUser = await completeOtpVerification({
        email: email.trim().toLowerCase(),
        code: cleanedCode,
        terms_accepted: mode === "signup" ? termsAccepted : false,
        privacy_accepted: mode === "signup" ? privacyAccepted : false,
        terms_version: mode === "signup" ? termsVersion : undefined,
        privacy_version: mode === "signup" ? privacyVersion : undefined,
      });
      setCode("");
      navigate(verifiedUser.consent_current ? "/scan" : "/consent", { replace: true });
    } catch (error) {
      setCode("");
      otpInputRef.current?.focus();
      if (error instanceof ApiError) {
        setErrorMessage(error.message);
        if (error.errorCode === "otp_expired" || error.errorCode === "otp_attempts_exceeded") {
          setExpiryRemaining(0);
        }
      } else {
        setErrorMessage("Verification failed. Please check the code and try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="main-narrow stack">
      <div className="card stack">
        <div>
          <h1 className="page-title">
            {step === "otp"
              ? "Enter verification code"
              : mode === "signup"
                ? "Create your account"
                : "Welcome back"}
          </h1>
          <p className="muted small" style={{ margin: "6px 0 0" }}>
            {step === "otp"
              ? `We sent a 6-digit code to ${email}. Only a secure hash is checked — plaintext codes are never stored.`
              : "Sign in securely using Firebase Auth and an email one-time passcode (OTP)."}
          </p>
        </div>

        {loading ? (
          <p className="muted small">Checking authentication status…</p>
        ) : configError ? (
          <div className="alert alert-error" role="alert">
            {configError}
          </div>
        ) : !authConfigured ? (
          <div className="alert alert-warning" role="status">
            <strong>Authentication setup required.</strong> Firebase Auth and Resend email
            settings are not configured yet. Copy <code className="mono">.env.example</code> to{" "}
            <code className="mono">.env</code>, fill in{" "}
            <code className="mono">FIREBASE_SERVICE_ACCOUNT_PATH</code>,{" "}
            <code className="mono">FIREBASE_WEB_*</code>, and{" "}
            <code className="mono">RESEND_API_KEY</code>, then restart the backend. No bypass
            or fixed OTP is provided.
          </div>
        ) : null}

        {step === "email" ? (
          <>
            <div className="tablist" role="tablist" aria-label="Authentication mode">
              <button
                type="button"
                role="tab"
                id="tab-signup"
                aria-selected={mode === "signup"}
                aria-controls="auth-panel"
                className="tab-btn"
                onClick={() => switchMode("signup")}
              >
                Create account
              </button>
              <button
                type="button"
                role="tab"
                id="tab-signin"
                aria-selected={mode === "signin"}
                aria-controls="auth-panel"
                className="tab-btn"
                onClick={() => switchMode("signin")}
              >
                Sign in
              </button>
            </div>

            <form
              id="auth-panel"
              role="tabpanel"
              aria-labelledby={mode === "signup" ? "tab-signup" : "tab-signin"}
              onSubmit={handleEmailSubmit}
              className="stack"
              noValidate
            >
              <div className="field">
                <label htmlFor="auth-email">Email address</label>
                <input
                  id="auth-email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  inputMode="email"
                  className="input"
                  placeholder="you@example.com"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  disabled={!authConfigured || submitting}
                  required
                />
              </div>

              {mode === "signup" && (
                <div className="card-subtle stack-sm">
                  <label className="checkbox-row">
                    <input
                      type="checkbox"
                      checked={termsAccepted}
                      onChange={(event) => setTermsAccepted(event.target.checked)}
                      disabled={!authConfigured || submitting}
                      required
                    />
                    <span>
                      I have read and agree to the{" "}
                      <Link to="/terms" target="_blank" rel="noopener noreferrer">
                        Terms and Conditions (draft)
                      </Link>{" "}
                      <span className="muted small mono">({termsVersion})</span>.
                    </span>
                  </label>
                  <label className="checkbox-row">
                    <input
                      type="checkbox"
                      checked={privacyAccepted}
                      onChange={(event) => setPrivacyAccepted(event.target.checked)}
                      disabled={!authConfigured || submitting}
                      required
                    />
                    <span>
                      I acknowledge the{" "}
                      <Link to="/privacy" target="_blank" rel="noopener noreferrer">
                        Privacy Notice (draft)
                      </Link>{" "}
                      <span className="muted small mono">({privacyVersion})</span>.
                    </span>
                  </label>
                  <p className="small muted" style={{ margin: "2px 0 0" }}>
                    The accepted versions and UTC timestamp are stored with your account.
                  </p>
                </div>
              )}

              {errorMessage && (
                <div className="alert alert-error" role="alert">
                  {errorMessage}
                </div>
              )}

              <button
                type="submit"
                className="btn btn-primary btn-full"
                disabled={
                  !authConfigured ||
                  submitting ||
                  (mode === "signup" && (!termsAccepted || !privacyAccepted))
                }
              >
                {submitting && <span className="spinner" aria-hidden="true" />}
                {submitting
                  ? "Sending code…"
                  : mode === "signup"
                    ? "Send signup code"
                    : "Send sign-in code"}
              </button>
            </form>
          </>
        ) : (
          <form onSubmit={handleOtpSubmit} className="stack" noValidate>
            {statusMessage && (
              <div className="alert alert-info" role="status">
                {statusMessage}
              </div>
            )}

            <div className="field">
              <label htmlFor="otp-code">One-time passcode</label>
              <input
                ref={otpInputRef}
                id="otp-code"
                name="code"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="[0-9]{6}"
                maxLength={6}
                className="input otp-input"
                placeholder="123456"
                aria-describedby="otp-expiry-hint"
                value={code}
                onChange={(event) =>
                  setCode(event.target.value.replace(/\D/g, "").slice(0, 6))
                }
                disabled={submitting}
                required
              />
              <span id="otp-expiry-hint" className="small muted">
                {expiryRemaining > 0
                  ? `Code expires in ${formatCountdown(expiryRemaining)}.`
                  : "This code has expired or is no longer valid. Request a new code below."}
              </span>
            </div>

            {errorMessage && (
              <div className="alert alert-error" role="alert">
                {errorMessage}
              </div>
            )}

            <button
              type="submit"
              className="btn btn-primary btn-full"
              disabled={submitting || expiryRemaining <= 0}
            >
              {submitting && <span className="spinner" aria-hidden="true" />}
              {submitting ? "Verifying…" : "Verify and continue"}
            </button>

            <div className="row" style={{ justifyContent: "space-between" }}>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={submitting || resendRemaining > 0}
                onClick={() => void sendOtp(true)}
              >
                {resendRemaining > 0
                  ? `Resend in ${resendRemaining}s`
                  : "Resend code"}
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                disabled={submitting}
                onClick={() => {
                  setStep("email");
                  setCode("");
                  setErrorMessage(null);
                  setStatusMessage(null);
                }}
              >
                Change email
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
