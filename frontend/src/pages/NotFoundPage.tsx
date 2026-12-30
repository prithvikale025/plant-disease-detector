import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <div className="main-narrow">
      <div className="card stack">
        <h1 className="page-title">Page not found</h1>
        <p className="muted" style={{ margin: 0 }}>
          That route does not exist. Return to the home page to scan a plant leaf.
        </p>
        <div>
          <Link to="/" className="btn btn-primary">
            Back to home
          </Link>
        </div>
      </div>
    </div>
  );
}
