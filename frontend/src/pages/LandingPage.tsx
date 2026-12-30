import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";

export function LandingPage() {
  const { config, configError, loading, user } = useAuth();
  const scanTarget = user ? (user.consent_current ? "/scan" : "/consent") : "/auth?mode=signup";

  return (
    <div className="stack-lg">
      <section className="hero" aria-labelledby="hero-title">
        <div>
          <span className="eyebrow">PyTorch · Mobile-first</span>
          <h1 id="hero-title" className="display-title">
            Check a leaf photo for plant disease estimates.
          </h1>
          <p className="lead">
            Capture a photo with your camera or upload an existing image. Our backend model
            returns its top three class estimates — without saving your photos by default.
          </p>

          <div className="row" style={{ marginTop: 24 }}>
            <Link to={scanTarget} className="btn btn-primary">
              Scan a plant
            </Link>
            {!user && (
              <Link to="/auth?mode=signin" className="btn btn-secondary">
                Sign in with email code
              </Link>
            )}
          </div>
        </div>

        <aside className="hero-visual" aria-label="Service status">
          <h2 className="section-title">Current setup status</h2>
          {loading ? (
            <p className="muted small" style={{ margin: "12px 0 0" }}>
              Checking service readiness…
            </p>
          ) : configError ? (
            <div className="alert alert-error" role="alert" style={{ marginTop: 12 }}>
              {configError}
            </div>
          ) : (
            <ul className="status-list">
              <li className="status-item">
                <span>Email OTP auth</span>
                <span
                  className={`badge ${config?.auth_configured ? "badge-ready" : "badge-pending"}`}
                >
                  {config?.auth_configured ? "Configured" : "Setup needed"}
                </span>
              </li>
              <li className="status-item">
                <span>Disease model</span>
                <span
                  className={`badge ${config?.model_ready ? "badge-ready" : "badge-pending"}`}
                >
                  {config?.model_ready
                    ? `${config.model_info?.num_classes ?? 0} classes`
                    : "Not trained"}
                </span>
              </li>
              <li className="status-item">
                <span>Photo storage</span>
                <span className="badge badge-ready">In-memory only</span>
              </li>
            </ul>
          )}
          {!loading && config && !config.model_ready && (
            <p className="small muted" style={{ margin: "14px 0 0" }}>
              Prediction stays disabled until you train a model from{" "}
              <code className="mono">data/raw/&lt;class_name&gt;/</code>.
            </p>
          )}
        </aside>
      </section>

      <section aria-labelledby="how-title" className="stack">
        <h2 id="how-title" className="section-title">
          How it works
        </h2>
        <div className="steps-grid">
          <article className="card">
            <span className="step-num" aria-hidden="true">
              1
            </span>
            <h3 style={{ fontSize: "1.02rem", marginBottom: 6 }}>Verify your email</h3>
            <p className="muted small" style={{ margin: 0 }}>
              Create an account or sign in using a one-time email passcode. No passwords to
              remember.
            </p>
          </article>
          <article className="card">
            <span className="step-num" aria-hidden="true">
              2
            </span>
            <h3 style={{ fontSize: "1.02rem", marginBottom: 6 }}>Capture or upload</h3>
            <p className="muted small" style={{ margin: 0 }}>
              Use your device camera or choose a JPEG or PNG photo. Uploads stay available if
              camera access is denied.
            </p>
          </article>
          <article className="card">
            <span className="step-num" aria-hidden="true">
              3
            </span>
            <h3 style={{ fontSize: "1.02rem", marginBottom: 6 }}>Review top estimates</h3>
            <p className="muted small" style={{ margin: 0 }}>
              See the top predicted class, confidence score, and top three alternatives from the
              trained model.
            </p>
          </article>
        </div>
      </section>

      <section className="alert alert-info" role="note" aria-labelledby="limit-title">
        <strong id="limit-title">Not a definitive diagnosis.</strong> Predictions are
        statistical estimates limited to the classes included in the model&apos;s training
        data. Always confirm crop health issues and treatment options with a qualified
        specialist.
      </section>
    </div>
  );
}
