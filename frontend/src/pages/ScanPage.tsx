import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
} from "react";
import { Navigate } from "react-router-dom";
import { ApiError, predictPlantPhoto } from "../api";
import { useAuth } from "../auth/AuthContext";
import { CameraCapture } from "../components/CameraCapture";
import { ModelSetupNotice } from "../components/ModelSetupNotice";
import { PredictionResult } from "../components/PredictionResult";
import type { PredictResponse } from "../types";

const ACCEPTED_TYPES = new Set(["image/jpeg", "image/png"]);

export function ScanPage() {
  const { loading, config, user, accessToken } = useAuth();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [cameraOpen, setCameraOpen] = useState(false);
  const [selectedBlob, setSelectedBlob] = useState<Blob | null>(null);
  const [selectedFilename, setSelectedFilename] = useState("plant-photo.jpg");
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [plantFilter, setPlantFilter] = useState("");

  const [analyzing, setAnalyzing] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [result, setResult] = useState<PredictResponse | null>(null);

  useEffect(() => {
    return () => {
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  if (loading) {
    return (
      <div className="main-narrow">
        <p className="muted">Loading scanner…</p>
      </div>
    );
  }
  if (!user || !accessToken) {
    return <Navigate to="/auth?mode=signin" replace />;
  }
  if (!user.consent_current) {
    return <Navigate to="/consent" replace />;
  }

  const maxUploadBytes = config?.max_upload_bytes ?? 5 * 1024 * 1024;
  const maxMb = (maxUploadBytes / (1024 * 1024)).toFixed(1);
  const modelReady = Boolean(config?.model_ready);
  const supportedPlants = config?.model_info?.supported_plants ?? [];

  function setPhoto(blob: Blob, filename: string) {
    setErrorMessage(null);
    setResult(null);

    if (!ACCEPTED_TYPES.has(blob.type)) {
      setErrorMessage("Unsupported file type. Please choose a JPEG or PNG photo.");
      return;
    }
    if (blob.size === 0) {
      setErrorMessage("That file is empty. Please choose another photo.");
      return;
    }
    if (blob.size > maxUploadBytes) {
      setErrorMessage(`Photo is larger than the ${maxMb} MB limit. Choose a smaller image.`);
      return;
    }

    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
    }
    const nextUrl = URL.createObjectURL(blob);
    setSelectedBlob(blob);
    setSelectedFilename(filename);
    setPreviewUrl(nextUrl);
    setCameraOpen(false);
  }

  function clearPhoto() {
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
    }
    setPreviewUrl(null);
    setSelectedBlob(null);
    setResult(null);
    setErrorMessage(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (file) {
      setPhoto(file, file.name);
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDragging(false);
    const file = event.dataTransfer.files?.[0];
    if (file) {
      setPhoto(file, file.name);
    }
  }

  async function handleAnalyze() {
    if (!selectedBlob || !accessToken || !modelReady) return;
    setErrorMessage(null);
    setAnalyzing(true);
    try {
      const prediction = await predictPlantPhoto(
        accessToken,
        selectedBlob,
        selectedFilename,
        plantFilter || undefined
      );
      setResult(prediction);
    } catch (error) {
      if (error instanceof ApiError) {
        setErrorMessage(error.message);
      } else {
        setErrorMessage("Could not analyze this photo. Please try again.");
      }
    } finally {
      setAnalyzing(false);
    }
  }

  return (
    <div className="main-narrow stack-lg">
      <div className="stack-sm">
        <h1 className="page-title">Scan a plant leaf</h1>
        <p className="muted small" style={{ margin: 0 }}>
          Take a clear, well-lit photo of a single leaf or upload a JPEG/PNG (up to {maxMb}{" "}
          MB). Photos are processed in memory and not saved by default.
        </p>
      </div>

      {!modelReady && (
        <ModelSetupNotice
          message={
            config?.model_message ??
            "No trained model is installed yet. Train a model before running predictions."
          }
        />
      )}

      <section className="card stack" aria-label="Image capture and upload">
        <input
          ref={fileInputRef}
          id="plant-file-input"
          type="file"
          accept="image/jpeg,image/png"
          className="sr-only"
          onChange={handleFileChange}
        />

        {cameraOpen ? (
          <CameraCapture
            onCapture={(blob, filename) => setPhoto(blob, filename)}
            onCancel={() => setCameraOpen(false)}
          />
        ) : previewUrl ? (
          <div className="stack">
            <div className="preview-frame">
              <img
                src={previewUrl}
                alt="Selected plant leaf ready for analysis"
                className="preview-image"
              />
            </div>

            {selectedBlob && (
              <p className="small muted" style={{ margin: 0 }}>
                {selectedFilename} · {(selectedBlob.size / 1024).toFixed(0)} KB · Not stored
                on server
              </p>
            )}

            {supportedPlants.length > 0 && (
              <div className="field">
                <label htmlFor="plant-filter-select">Plant type (optional)</label>
                <select
                  id="plant-filter-select"
                  className="input"
                  value={plantFilter}
                  onChange={(event) => {
                    setPlantFilter(event.target.value);
                    setResult(null);
                  }}
                  disabled={analyzing}
                >
                  <option value="">Auto-detect (all plants)</option>
                  {supportedPlants.map((plant) => (
                    <option key={plant.name} value={plant.name}>
                      {plant.name} ({plant.class_count}{" "}
                      {plant.class_count === 1 ? "class" : "classes"})
                    </option>
                  ))}
                </select>
                <span className="small muted">
                  Select a plant (for example Tomato) to show only that plant&apos;s diseases in
                  the results.
                </span>
              </div>
            )}

            <div className="row">
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => void handleAnalyze()}
                disabled={!modelReady || analyzing}
              >
                {analyzing && <span className="spinner" aria-hidden="true" />}
                {analyzing ? "Analyzing…" : "Analyze photo"}
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => {
                  clearPhoto();
                  setCameraOpen(true);
                }}
                disabled={analyzing}
              >
                Retake with camera
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => fileInputRef.current?.click()}
                disabled={analyzing}
              >
                Choose another
              </button>
            </div>
          </div>
        ) : (
          <div
            className={`capture-zone stack ${isDragging ? "is-dragging" : ""}`}
            onDragOver={(event) => {
              event.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
          >
            <div className="stack-sm">
              <p style={{ fontWeight: 600, margin: 0 }}>
                Capture a leaf photo or upload an image
              </p>
              <p className="small muted" style={{ margin: 0 }}>
                JPEG or PNG up to {maxMb} MB. Upload remains available even if camera access
                is denied or unsupported.
              </p>
            </div>

            <div className="row" style={{ justifyContent: "center" }}>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => {
                  setErrorMessage(null);
                  setCameraOpen(true);
                }}
              >
                Open camera
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => fileInputRef.current?.click()}
              >
                Upload photo
              </button>
            </div>
          </div>
        )}

        {cameraOpen && (
          <div className="row" style={{ paddingTop: 4 }}>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => {
                setCameraOpen(false);
                fileInputRef.current?.click();
              }}
            >
              Upload an existing photo instead
            </button>
          </div>
        )}

        {errorMessage && (
          <div className="alert alert-error" role="alert">
            {errorMessage}
          </div>
        )}
      </section>

      {result && (
        <div className="stack">
          <PredictionResult result={result} />
          <div className="row">
            <button type="button" className="btn btn-secondary" onClick={clearPhoto}>
              Scan another photo
            </button>
          </div>
        </div>
      )}

      <p className="small muted" style={{ margin: 0 }}>
        Results are statistical estimates for classes in the model&apos;s training data, not
        a definitive diagnosis or treatment recommendation.
      </p>

      {modelReady && (config?.model_info?.supported_classes?.length ?? 0) > 0 && (
        <details className="card-subtle supported-classes">
          <summary>
            Supported classes ({config?.model_info?.supported_classes?.length ?? 0})
          </summary>
          <p className="small muted" style={{ margin: "10px 0 12px" }}>
            The model can only choose from these classes. Plants or diseases not listed below
            will be mapped to the closest match and may produce inaccurate estimates.
          </p>
          <ul className="supported-classes-list">
            {config?.model_info?.supported_classes?.map((item) => (
              <li key={item.class_name} className="small">
                {item.label}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
