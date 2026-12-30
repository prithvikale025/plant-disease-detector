"""End-to-end tests for ML dataset preparation, training, evaluation, and inference."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import torch
from ml.evaluate import evaluate_model
from ml.inference import predict_pil_image
from ml.model import load_checkpoint
from ml.prepare_data import prepare_dataset
from ml.train import train_model
from PIL import Image


def _build_synthetic_raw_dataset(raw_dir: Path) -> None:
    """Create tiny valid PNG/JPEG images in tmp_path only (never in repo data/raw)."""
    palette = {
        "class_healthy": (30, 150, 50),
        "class_blight": (150, 90, 30),
        "class_rust": (170, 50, 40),
    }
    for class_name, base_color in palette.items():
        class_dir = raw_dir / class_name
        class_dir.mkdir(parents=True, exist_ok=True)
        for idx in range(5):
            r = (base_color[0] + idx * 7) % 256
            g = (base_color[1] + idx * 5) % 256
            b = (base_color[2] + idx * 3) % 256
            img = Image.new("RGB", (64, 64), color=(r, g, b))
            ext = "jpg" if idx % 2 == 0 else "png"
            img.save(class_dir / f"sample_{idx}.{ext}")

    # Add an exact duplicate, a corrupt file, and an unsupported file.
    first_png = raw_dir / "class_healthy" / "sample_1.png"
    (raw_dir / "class_healthy" / "sample_dup.png").write_bytes(first_png.read_bytes())
    (raw_dir / "class_blight" / "corrupt.jpg").write_bytes(b"\xff\xd8\xffbroken")
    (raw_dir / "class_rust" / "notes.txt").write_text("ignore me", encoding="utf-8")


def test_prepare_data_rejects_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="data/raw"):
        prepare_dataset(tmp_path / "does_not_exist", tmp_path / "processed")


def test_ml_pipeline_end_to_end_reproducible(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    processed_a = tmp_path / "processed_a"
    processed_b = tmp_path / "processed_b"
    model_dir = tmp_path / "models" / "current"
    _build_synthetic_raw_dataset(raw_dir)

    summary_a = prepare_dataset(raw_dir, processed_a, seed=123)
    prepare_dataset(raw_dir, processed_b, seed=123)

    assert summary_a["num_classes"] == 3
    assert summary_a["total_images"] == 15
    assert summary_a["skipped"]["duplicate"] == 1
    assert summary_a["skipped"]["invalid_or_corrupt"] == 1
    assert summary_a["skipped"]["unsupported_extension"] == 1

    # Reproducibility check across identical seeds.
    assert (processed_a / "train.csv").read_text() == (processed_b / "train.csv").read_text()
    assert (processed_a / "val.csv").read_text() == (processed_b / "val.csv").read_text()
    assert (processed_a / "test.csv").read_text() == (processed_b / "test.csv").read_text()

    metadata = train_model(
        data_dir=processed_a,
        model_dir=model_dir,
        epochs=1,
        batch_size=4,
        image_size=64,
        pretrained=False,
        device_name="cpu",
        seed=123,
    )
    assert (model_dir / "model.pt").is_file()
    assert (model_dir / "model_meta.json").is_file()
    assert metadata["class_names"] == ["class_blight", "class_healthy", "class_rust"]

    report = evaluate_model(
        data_dir=processed_a,
        model_dir=model_dir,
        split="test",
        batch_size=4,
        device_name="cpu",
    )
    assert 0.0 <= report["accuracy"] <= 1.0
    assert 0.0 <= report["macro_f1"] <= 1.0
    assert len(report["per_class"]) == 3
    cm = report["confusion_matrix"]
    assert len(cm) == 3 and all(len(row) == 3 for row in cm)
    assert sum(sum(row) for row in cm) == report["num_samples"]
    assert json.loads((model_dir / "evaluation.json").read_text())["split"] == "test"

    model, loaded_meta = load_checkpoint(model_dir, device="cpu")
    result = predict_pil_image(
        model,
        loaded_meta,
        Image.new("RGB", (80, 80), color=(35, 145, 55)),
        device=torch.device("cpu"),
        top_k=3,
    )
    assert len(result["top_predictions"]) == 3
    assert result["top_predictions"][0]["class_name"] == result["predicted_class"]
