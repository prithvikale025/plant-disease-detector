interface ModelSetupNoticeProps {
  message: string;
}

export function ModelSetupNotice({ message }: ModelSetupNoticeProps) {
  return (
    <section className="alert alert-warning" role="status" aria-labelledby="model-setup-heading">
      <h2 id="model-setup-heading" className="section-title">
        Prediction disabled until a model is trained
      </h2>
      <p style={{ margin: "6px 0 8px" }}>{message}</p>
      <p className="small" style={{ margin: 0 }}>
        No dataset is downloaded automatically and predictions are never simulated. Once you
        provide labeled images in <code className="mono">data/raw/&lt;class_name&gt;/</code>:
      </p>
      <pre className="code-block">
        <code>
          {`python ml/prepare_data.py
python ml/train.py
python ml/evaluate.py --split test`}
        </code>
      </pre>
      <p className="small" style={{ margin: "8px 0 0" }}>
        Restart the backend after training completes so it loads{" "}
        <code className="mono">models/current/model.pt</code> and{" "}
        <code className="mono">models/current/model_meta.json</code>.
      </p>
    </section>
  );
}
