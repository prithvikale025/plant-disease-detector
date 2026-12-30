import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";

export function PrivacyPage() {
  const { config } = useAuth();
  const version = config?.privacy_version ?? "2026-12-29-draft-v1";

  return (
    <article className="card prose" style={{ maxWidth: 740, margin: "0 auto" }}>
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
        <span className="badge badge-draft">Draft for legal review</span>
        <span className="small muted mono">Version: {version}</span>
      </div>

      <h1 className="page-title">Privacy Notice (Draft)</h1>
      <div className="alert alert-warning" role="note" style={{ marginTop: 14 }}>
        <strong>Draft notice:</strong> This Privacy Notice is a starter draft for legal and
        data-protection review. Customize controller identity, jurisdiction-specific rights,
        and retention schedules before public launch.
      </div>

      <h2>1. Data controller</h2>
      <p>
        Plant Disease Detector is operated by <strong>[Operator Legal Name]</strong>. Privacy
        inquiries: <strong>[privacy@your-domain.example]</strong>.
      </p>

      <h2>2. Information we collect</h2>
      <ul>
        <li>
          <strong>Account identifier and email address:</strong> Managed via Firebase
          Authentication after email OTP verification.
        </li>
        <li>
          <strong>Legal acceptance records:</strong> The Terms and Conditions version, Privacy
          Notice version, acceptance source, and server-generated UTC timestamp.
        </li>
        <li>
          <strong>Temporary hashed OTP challenges:</strong> Short-lived HMAC-SHA256 hashes of
          the verification code and email identifier, plus expiry, attempt count, and
          single-use status.
        </li>
        <li>
          <strong>Session tokens:</strong> A Firebase ID token held in browser memory (with
          session-scoped Firebase Auth state cleared when the browser tab closes).
        </li>
        <li>
          <strong>Keyed rate-limit hashes:</strong> In-memory HMAC-SHA256 hashes derived from
          IP addresses and email/user identifiers to prevent abuse without storing raw values
          in rate-limit buckets.
        </li>
      </ul>

      <h2>3. Information we do NOT store by default</h2>
      <ul>
        <li>
          <strong>Plaintext one-time passcodes (OTPs):</strong> Never logged, displayed, or
          stored in plaintext by our backend or frontend.
        </li>
        <li>
          <strong>Plant photos:</strong> Validated and decoded strictly in memory during
          inference and discarded immediately after the prediction response is generated. No
          photos are saved to disk or object storage by default.
        </li>
        <li>
          <strong>Image contents and EXIF metadata:</strong> EXIF metadata is stripped during
          in-memory decoding, and image bytes or original filenames are not written to server
          logs.
        </li>
      </ul>

      <h2>4. Service providers</h2>
      <p>
        User identities and session tokens are managed by <strong>Firebase Authentication</strong>{" "}
        (Google Cloud). One-time passcode emails are delivered through <strong>Resend</strong>.
      </p>

      <h2>5. Security measures</h2>
      <p>
        We apply narrow CORS rules, HTTPS enforcement in production, security response
        headers, upload MIME/magic-byte/dimension validation, rate limits on OTP and inference
        endpoints, hashed OTP verification with attempt limits and atomic single-use
        consumption, and server-side Firebase ID token verification. No internet service can
        guarantee absolute security.
      </p>

      <h2>6. Retention and your rights</h2>
      <p>
        Account identifiers and legal acceptance records are retained while your account
        remains active or as required by applicable law. Depending on your jurisdiction, you
        may request access to or deletion of your account data by contacting{" "}
        <strong>[privacy@your-domain.example]</strong>.
      </p>

      <div style={{ marginTop: 24 }}>
        <Link to="/" className="btn btn-secondary">
          Back to home
        </Link>
      </div>
    </article>
  );
}
