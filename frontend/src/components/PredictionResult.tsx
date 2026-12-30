import type { PredictResponse } from "../types";

function formatPercent(confidence: number): string {
  return `${(confidence * 100).toFixed(1)}%`;
}

export function PredictionResult({ result }: { result: PredictResponse }) {
  const isLowConfidence = result.confidence < 0.6;
  const topPercent = Math.round(result.confidence * 100);

  return (
    <section
      className="card stack"
      aria-live="polite"
      aria-labelledby="prediction-heading"
    >
      <div>
        <span className="eyebrow" style={{ marginBottom: 10 }}>
          Top estimate
        </span>
        <div className="prediction-top">
          <h2 id="prediction-heading" className="prediction-class">
            {result.predicted_label}
          </h2>
          <span className="prediction-score">{formatPercent(result.confidence)}</span>
        </div>
        <div
          className="bar-track"
          role="progressbar"
          aria-label={`Confidence for ${result.predicted_label}`}
          aria-valuenow={topPercent}
          aria-valuemin={0}
          aria-valuemax={100}
        >
          <div
            className="bar-fill"
            style={{ width: `${Math.max(2, Math.min(100, result.confidence * 100))}%` }}
          />
        </div>
        <p className="small muted mono" style={{ margin: "8px 0 0" }}>
          Class ID: {result.predicted_class}
        </p>
        {result.plant_filter && (
          <p className="small muted" style={{ margin: "6px 0 0" }}>
            Filtered to <strong>{result.plant_filter}</strong> classes only (probabilities are
            normalized across {result.plant_filter} classes in the training data).
          </p>
        )}
      </div>

      {isLowConfidence && (
        <div className="alert alert-warning" role="note">
          <strong>Low confidence estimate.</strong> Try taking a sharper, well-lit photo
          centered on a single leaf, or consider that this plant or condition may not be
          represented in the model&apos;s training data.
        </div>
      )}

      <div>
        <h3 className="section-title" style={{ marginBottom: 12 }}>
          Top {result.top_predictions.length} predictions
        </h3>
        <ol className="prediction-list">
          {result.top_predictions.map((item, index) => {
            const pct = Math.max(1, Math.min(100, item.confidence * 100));
            return (
              <li key={item.class_name}>
                <div className="prediction-top">
                  <span style={{ fontWeight: index === 0 ? 700 : 500 }}>
                    {index + 1}. {item.label}
                  </span>
                  <span className="mono">{formatPercent(item.confidence)}</span>
                </div>
                <div className="bar-track" aria-hidden="true">
                  <div
                    className={`bar-fill ${index === 0 ? "" : "bar-fill-secondary"}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </li>
            );
          })}
        </ol>
      </div>

      <div className="alert alert-info" role="note">
        <strong>Important limitation:</strong> {result.disclaimer}
      </div>

      <p className="small muted" style={{ margin: 0 }}>
        Processed in memory ({result.image_metadata.format},{" "}
        {result.image_metadata.width}×{result.image_metadata.height}px) — photo was not
        saved on the server.
        {result.model_version ? ` Model: ${result.model_version}.` : ""}
      </p>
    </section>
  );
}
