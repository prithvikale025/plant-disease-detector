"""Tests for strict upload validation, malformed images, and real PyTorch inference."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from pathlib import Path

import pytest
from app.main import create_app
from app.ml_service import ModelService
from fastapi.testclient import TestClient
from ml.constants import ARCHITECTURE_NAME, IMAGENET_MEAN, IMAGENET_STD
from ml.model import build_model, save_checkpoint
from PIL import Image
from tests.conftest import (
    MockEmailSender,
    MockFirebaseAuthProvider,
    make_image_bytes,
    make_test_settings,
)


def _create_temp_checkpoint(model_dir: Path) -> None:
    """Create a real MobileNetV3-Small state_dict checkpoint for test-only inference."""
    class_names = ["Tomato___Healthy", "Tomato___Early_blight", "Potato___Late_blight"]
    model = build_model(num_classes=len(class_names), pretrained=False)
    metadata = {
        "model_version": "test-mv3s-v1",
        "architecture": ARCHITECTURE_NAME,
        "class_names": class_names,
        "input_size": 64,
        "normalization": {"mean": list(IMAGENET_MEAN), "std": list(IMAGENET_STD)},
        "trained_at": datetime.now(UTC).isoformat(),
        "training_config": {"dropout": 0.2},
    }
    save_checkpoint(model_dir, model, metadata)


def _authed_consented_client(
    tmp_path: Path, *, with_model: bool, max_upload_bytes: int = 1024 * 1024
) -> tuple[TestClient, str]:
    model_dir = tmp_path / "model"
    if with_model:
        _create_temp_checkpoint(model_dir)
    settings = make_test_settings(
        tmp_path,
        model_dir=str(model_dir),
        max_upload_bytes=max_upload_bytes,
    )
    mock_auth = MockFirebaseAuthProvider(configured=True)
    mock_email = MockEmailSender(configured=True)
    ml_service = ModelService(model_dir, device_name="cpu")
    ml_service.load()
    app = create_app(
        settings,
        auth_provider=mock_auth,
        email_sender=mock_email,
        model_service=ml_service,
    )
    tc = TestClient(app)
    tc.__enter__()
    _, token = mock_auth.seed_user("scanner@plant.org")
    tc.post(
        "/api/v1/account/consent",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "terms_accepted": True,
            "privacy_accepted": True,
            "terms_version": settings.terms_version,
            "privacy_version": settings.privacy_version,
        },
    )
    return tc, token


def test_predict_disabled_when_model_missing(tmp_path: Path) -> None:
    tc, token = _authed_consented_client(tmp_path, with_model=False)
    try:
        cfg = tc.get("/api/v1/config").json()
        assert cfg["model_ready"] is False

        resp = tc.post(
            "/api/v1/predict",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("leaf.jpg", make_image_bytes(fmt="JPEG"), "image/jpeg")},
        )
        assert resp.status_code == 503
        assert resp.json()["error_code"] == "model_unavailable"
    finally:
        tc.__exit__(None, None, None)


def test_predict_rejects_invalid_and_malformed_uploads(tmp_path: Path) -> None:
    tc, token = _authed_consented_client(tmp_path, with_model=True, max_upload_bytes=50_000)
    headers = {"Authorization": f"Bearer {token}"}
    try:
        svg = tc.post(
            "/api/v1/predict",
            headers=headers,
            files={"file": ("x.svg", b"<svg></svg>", "image/svg+xml")},
        )
        assert svg.status_code == 415

        empty = tc.post(
            "/api/v1/predict",
            headers=headers,
            files={"file": ("empty.jpg", b"", "image/jpeg")},
        )
        assert empty.status_code == 400
        assert empty.json()["error_code"] == "empty_file"

        too_big = tc.post(
            "/api/v1/predict",
            headers=headers,
            files={"file": ("big.png", b"\x89PNG\r\n\x1a\n" + b"0" * 60_000, "image/png")},
        )
        assert too_big.status_code == 413
        assert too_big.json()["error_code"] == "file_too_large"

        forged = tc.post(
            "/api/v1/predict",
            headers=headers,
            files={"file": ("fake.jpg", make_image_bytes(fmt="PNG"), "image/jpeg")},
        )
        assert forged.status_code == 400
        assert forged.json()["error_code"] == "invalid_image_signature"

        corrupt = tc.post(
            "/api/v1/predict",
            headers=headers,
            files={"file": ("corrupt.jpg", b"\xff\xd8\xff\xe0" + b"not-valid-jpeg", "image/jpeg")},
        )
        assert corrupt.status_code == 400
        assert corrupt.json()["error_code"] == "malformed_image"

        tiny = tc.post(
            "/api/v1/predict",
            headers=headers,
            files={"file": ("tiny.png", make_image_bytes(fmt="PNG", size=(16, 16)), "image/png")},
        )
        assert tiny.status_code == 400
        assert tiny.json()["error_code"] == "image_too_small"
    finally:
        tc.__exit__(None, None, None)


def test_predict_runs_inference_and_does_not_persist_uploaded_image(tmp_path: Path) -> None:
    tc, token = _authed_consented_client(tmp_path, with_model=True)
    headers = {"Authorization": f"Bearer {token}"}
    files_before = set(tmp_path.rglob("*"))
    try:
        jpg_resp = tc.post(
            "/api/v1/predict",
            headers=headers,
            files={"file": ("unique-leaf-upload.jpg", make_image_bytes(fmt="JPEG"), "image/jpeg")},
        )
        assert jpg_resp.status_code == 200
        body = jpg_resp.json()
        assert body["predicted_class"] in {
            "Tomato___Healthy",
            "Tomato___Early_blight",
            "Potato___Late_blight",
        }
        assert 0.0 <= body["confidence"] <= 1.0
        assert len(body["top_predictions"]) == 3
        confs = [item["confidence"] for item in body["top_predictions"]]
        assert confs == sorted(confs, reverse=True)
        assert sum(confs) == pytest.approx(1.0, abs=1e-3)
        assert "not a definitive diagnosis" in body["disclaimer"].lower()
        assert body["image_metadata"]["format"] == "JPEG"

        rgba_buf = io.BytesIO()
        Image.new("RGBA", (96, 96), color=(20, 140, 50, 180)).save(rgba_buf, format="PNG")
        png_resp = tc.post(
            "/api/v1/predict",
            headers=headers,
            files={"file": ("leaf.png", rgba_buf.getvalue(), "image/png")},
        )
        assert png_resp.status_code == 200
        assert png_resp.json()["image_metadata"]["format"] == "PNG"

        # Plant filter scopes predictions exclusively to the selected plant.
        filtered = tc.post(
            "/api/v1/predict",
            headers=headers,
            files={"file": ("tomato.jpg", make_image_bytes(fmt="JPEG"), "image/jpeg")},
            data={"plant_filter": "Tomato"},
        )
        assert filtered.status_code == 200
        fbody = filtered.json()
        assert fbody["plant_filter"] == "Tomato"
        assert len(fbody["top_predictions"]) == 2
        assert all(item["class_name"].startswith("Tomato___") for item in fbody["top_predictions"])

        # Unknown plant filter is rejected cleanly.
        bad_filter = tc.post(
            "/api/v1/predict",
            headers=headers,
            files={"file": ("leaf.jpg", make_image_bytes(fmt="JPEG"), "image/jpeg")},
            data={"plant_filter": "Mango"},
        )
        assert bad_filter.status_code == 400
        assert bad_filter.json()["error_code"] == "invalid_plant_filter"

        files_after = set(tmp_path.rglob("*"))
        new_files = {p.name for p in files_after - files_before}
        assert "unique-leaf-upload.jpg" not in new_files
        assert "leaf.png" not in new_files
    finally:
        tc.__exit__(None, None, None)
