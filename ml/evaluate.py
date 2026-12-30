"""Evaluate a trained model on a held-out split and report real metrics."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import torch
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
)
from torch.utils.data import DataLoader

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ml.constants import CONFUSION_MATRIX_CSV, DEFAULT_IMAGE_SIZE, EVALUATION_FILENAME
from ml.model import build_eval_transforms, load_checkpoint, select_device
from ml.train import ManifestImageDataset


def evaluate_model(
    data_dir: Path,
    model_dir: Path,
    *,
    split: str = "test",
    batch_size: int = 32,
    device_name: str = "auto",
) -> dict[str, Any]:
    """Compute accuracy, macro F1, per-class precision/recall/F1, and confusion matrix."""
    if split not in {"train", "val", "test"}:
        raise ValueError("split must be one of: train, val, test.")

    device = select_device(device_name)
    model, metadata = load_checkpoint(model_dir=model_dir, device=device)
    class_names: list[str] = list(metadata["class_names"])
    image_size = int(metadata.get("input_size", DEFAULT_IMAGE_SIZE))

    dataset = ManifestImageDataset(
        data_dir / f"{split}.csv",
        transform=build_eval_transforms(image_size=image_size),
    )
    loader = DataLoader(dataset, batch_size=min(batch_size, len(dataset)), shuffle=False)

    targets: list[int] = []
    predictions: list[int] = []
    with torch.inference_mode():
        for images, labels in loader:
            images = images.to(device)
            logits = model(images)
            preds = logits.argmax(dim=1).cpu().tolist()
            predictions.extend(preds)
            targets.extend(labels.tolist())

    labels_idx = list(range(len(class_names)))
    acc = float(accuracy_score(targets, predictions))
    macro_f1 = float(f1_score(targets, predictions, labels=labels_idx, average="macro", zero_division=0))
    precision, recall, f1_vals, support = precision_recall_fscore_support(
        targets,
        predictions,
        labels=labels_idx,
        zero_division=0,
    )
    cm = confusion_matrix(targets, predictions, labels=labels_idx).tolist()

    per_class: dict[str, dict[str, float | int]] = {}
    for idx, name in enumerate(class_names):
        per_class[name] = {
            "precision": round(float(precision[idx]), 6),
            "recall": round(float(recall[idx]), 6),
            "f1": round(float(f1_vals[idx]), 6),
            "support": int(support[idx]),
        }

    report: dict[str, Any] = {
        "evaluated_at": datetime.now(UTC).isoformat(),
        "model_version": metadata.get("model_version"),
        "split": split,
        "num_samples": len(dataset),
        "class_names": class_names,
        "accuracy": round(acc, 6),
        "macro_f1": round(macro_f1, 6),
        "per_class": per_class,
        "confusion_matrix": cm,
    }

    report_path = model_dir / EVALUATION_FILENAME
    with report_path.open("w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")

    cm_path = model_dir / CONFUSION_MATRIX_CSV
    with cm_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["true\\pred", *class_names])
        for name, row in zip(class_names, cm, strict=True):
            writer.writerow([name, *row])

    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate a trained model on a dataset split.")
    parser.add_argument("--data-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--model-dir", type=Path, default=Path("models/current"))
    parser.add_argument("--split", choices=["train", "val", "test"], default="test")
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--device", type=str, default="auto")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        report = evaluate_model(
            data_dir=args.data_dir,
            model_dir=args.model_dir,
            split=args.split,
            batch_size=args.batch_size,
            device_name=args.device,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"Evaluation stopped: {exc}", file=sys.stderr)
        return 1

    print(
        f"Split: {report['split']} ({report['num_samples']} images) | "
        f"Accuracy: {report['accuracy']:.4f} | Macro F1: {report['macro_f1']:.4f}"
    )
    print("\nPer-class metrics:")
    for class_name, metrics in report["per_class"].items():
        print(
            f"  {class_name}: "
            f"precision={metrics['precision']:.4f} "
            f"recall={metrics['recall']:.4f} "
            f"f1={metrics['f1']:.4f} "
            f"support={metrics['support']}"
        )
    print("\nConfusion matrix (rows=true, cols=predicted):")
    print(f"  Classes: {report['class_names']}")
    for name, row in zip(report["class_names"], report["confusion_matrix"], strict=True):
        print(f"  {name}: {row}")
    print(f"\nSaved full evaluation report to: {args.model_dir / EVALUATION_FILENAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
