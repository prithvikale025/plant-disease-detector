import type { ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";

export function Layout({ children }: { children: ReactNode }) {
  const { user, signOut } = useAuth();
  const navigate = useNavigate();

  async function handleSignOut() {
    await signOut();
    navigate("/");
  }

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <header className="site-header">
        <div className="header-inner">
          <Link to="/" className="brand-link">
            <img src="/icon.svg" alt="" className="brand-mark" width={30} height={30} />
            <span>Plant Disease Detector</span>
          </Link>

          <nav aria-label="Primary navigation" className="header-nav">
            {user ? (
              <>
                <span className="user-pill" title={user.email}>
                  {user.email}
                </span>
                <Link to="/scan" className="btn btn-ghost">
                  Scan
                </Link>
                <button type="button" className="btn btn-ghost" onClick={handleSignOut}>
                  Sign out
                </button>
              </>
            ) : (
              <Link to="/auth?mode=signin" className="btn btn-ghost">
                Sign in
              </Link>
            )}
          </nav>
        </div>
      </header>

      <main id="main-content" className="main-content" tabIndex={-1}>
        {children}
      </main>

      <footer className="site-footer">
        <div className="footer-inner">
          <span>
            Model estimates only — not a definitive diagnosis or treatment recommendation.
          </span>
          <div className="footer-links">
            <Link to="/terms">Terms (Draft)</Link>
            <Link to="/privacy">Privacy (Draft)</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
