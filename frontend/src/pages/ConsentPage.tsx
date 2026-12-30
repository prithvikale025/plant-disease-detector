import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { ApiError } from "../api";
import { useAuth } from "../auth/AuthContext";

export function ConsentPage() {
  const { loading, user, config, acceptConsent, signOut } = useAuth();
  const navigate = useNavigate();

  const [termsAccepted, setTermsAccepted] = useState(false);
  const [privacyAccepted, setPrivacyAccepted] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  if (loading) {
    return (
      <div className="main-narrow">
        <p className="muted">Loading account…</p>
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/auth?mode=signin" replace />;
  }
  if (user.consent_current) {
    return <Navigate to="/scan" replace />;
  }

  const termsVersion = config?.terms_version ?? user.required_terms_version;
  const privacyVersion = config?.privacy_version ?? user.required_privacy_version;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);
    if (!termsAccepted || !privacyAccepted) {
      setErrorMessage("Please accept both documents to continue.");
      return;
    }

    setSubmitting(true);
    try {
      await acceptConsent({
        terms_accepted: true,
        privacy_accepted: true,
        terms_version: termsVersion,
        privacy_version: privacyVersion,
      });
      navigate("/scan", { replace: true });
    } catch (error) {
      setErrorMessage(
        error instanceof ApiError
          ? error.message
          : "Could not save your acceptance. Please try again."
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="main-narrow">
      <form className="card stack" onSubmit={handleSubmit}>
        <div>
          <h1 className="page-title">Review updated documents</h1>
          <p className="muted small" style={{ margin: "6px 0 0" }}>
            Signed in as <strong>{user.email}</strong>. Before scanning plants, please accept
            the current draft documents so we can record the version and timestamp on your
            account.
          </p>
        </div>

        <div className="card-subtle stack-sm">
          <label className="checkbox-row">
            <input
              type="checkbox"
              checked={termsAccepted}
              onChange={(event) => setTermsAccepted(event.target.checked)}
              disabled={submitting}
              required
            />
            <span>
              I accept the{" "}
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
              disabled={submitting}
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
        </div>

        {errorMessage && (
          <div className="alert alert-error" role="alert">
            {errorMessage}
          </div>
        )}

        <div className="row">
          <button
            type="submit"
            className="btn btn-primary"
            disabled={submitting || !termsAccepted || !privacyAccepted}
          >
            {submitting ? "Saving…" : "Accept and continue"}
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => void signOut()}>
            Sign out
          </button>
        </div>
      </form>
    </div>
  );
}
