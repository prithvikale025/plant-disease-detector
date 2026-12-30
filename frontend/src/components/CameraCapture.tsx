import { useCallback, useEffect, useRef, useState } from "react";

interface CameraCaptureProps {
  onCapture: (blob: Blob, filename: string) => void;
  onCancel: () => void;
}

const MAX_CAPTURE_DIMENSION = 1600;

export function CameraCapture({ onCapture, onCancel }: CameraCaptureProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [facingMode, setFacingMode] = useState<"environment" | "user">("environment");
  const [canSwitchCamera, setCanSwitchCamera] = useState(false);
  const [cameraReady, setCameraReady] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const stopStream = useCallback(() => {
    const active = streamRef.current;
    if (active) {
      active.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    setCameraReady(false);
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function startCamera() {
      stopStream();
      setErrorMessage(null);

      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        setErrorMessage(
          "Live camera preview is not supported in this browser. Use Upload photo instead."
        );
        return;
      }

      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: {
            facingMode: { ideal: facingMode },
            width: { ideal: 1280 },
            height: { ideal: 960 },
          },
          audio: false,
        });

        if (cancelled) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }

        streamRef.current = stream;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play();
        }
        setCameraReady(true);

        try {
          const devices = await navigator.mediaDevices.enumerateDevices();
          const videoInputs = devices.filter((device) => device.kind === "videoinput");
          setCanSwitchCamera(videoInputs.length > 1);
        } catch {
          setCanSwitchCamera(false);
        }
      } catch (err) {
        if (cancelled) return;
        const name = err instanceof DOMException ? err.name : "";
        if (name === "NotAllowedError" || name === "PermissionDeniedError") {
          setErrorMessage(
            "Camera access was denied. Enable camera permissions in your browser settings, or upload an existing photo below."
          );
        } else if (name === "NotFoundError" || name === "DevicesNotFoundError") {
          setErrorMessage(
            "No camera was detected on this device. You can still upload an existing photo below."
          );
        } else if (name === "NotReadableError" || name === "TrackStartError") {
          setErrorMessage(
            "Your camera is currently in use by another app. Close it and try again, or upload a photo."
          );
        } else {
          setErrorMessage(
            "Could not start the camera preview. You can upload an existing photo instead."
          );
        }
      }
    }

    void startCamera();

    const handleVisibility = () => {
      if (document.hidden) {
        stopStream();
      }
    };
    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      cancelled = true;
      document.removeEventListener("visibilitychange", handleVisibility);
      stopStream();
    };
  }, [facingMode, stopStream]);

  function handleCapture() {
    const video = videoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) {
      setErrorMessage("Camera frame is not ready yet. Please try again.");
      return;
    }

    const scale = Math.min(
      1,
      MAX_CAPTURE_DIMENSION / Math.max(video.videoWidth, video.videoHeight)
    );
    const targetWidth = Math.max(1, Math.round(video.videoWidth * scale));
    const targetHeight = Math.max(1, Math.round(video.videoHeight * scale));

    const canvas = document.createElement("canvas");
    canvas.width = targetWidth;
    canvas.height = targetHeight;
    const context = canvas.getContext("2d");
    if (!context) {
      setErrorMessage("Could not capture a photo frame in this browser.");
      return;
    }

    context.drawImage(video, 0, 0, targetWidth, targetHeight);
    canvas.toBlob(
      (blob) => {
        if (!blob) {
          setErrorMessage("Could not encode the captured photo. Please try again.");
          return;
        }
        stopStream();
        onCapture(blob, "plant-capture.jpg");
      },
      "image/jpeg",
      0.9
    );
  }

  return (
    <div className="stack">
      {errorMessage ? (
        <div className="alert alert-warning" role="alert">
          {errorMessage}
        </div>
      ) : (
        <div className="camera-frame">
          <video
            ref={videoRef}
            className="camera-video"
            playsInline
            muted
            autoPlay
            aria-label="Live camera preview"
          />
        </div>
      )}

      <div className="row">
        {!errorMessage && (
          <button
            type="button"
            className="btn btn-primary"
            onClick={handleCapture}
            disabled={!cameraReady}
          >
            Capture photo
          </button>
        )}
        {!errorMessage && canSwitchCamera && (
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() =>
              setFacingMode((prev) => (prev === "environment" ? "user" : "environment"))
            }
          >
            Switch camera
          </button>
        )}
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => {
            stopStream();
            onCancel();
          }}
        >
          {errorMessage ? "Close camera message" : "Cancel"}
        </button>
      </div>
    </div>
  );
}
