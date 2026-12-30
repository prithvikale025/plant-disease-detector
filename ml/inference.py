"""Shared inference helpers used by both the CLI script and FastAPI backend."""

from __future__ import annotations

from typing import Any

import torch
from PIL import Image

from ml.constants import (
    DEFAULT_IMAGE_SIZE,
    IMAGENET_MEAN,
    IMAGENET_STD,
    format_class_label,
)
from ml.model import build_eval_transforms


def predict_pil_image(
    model: torch.nn.Module,
    metadata: dict[str, Any],
    image: Image.Image,
    device: torch.device,
    top_k: int = 3,
) -> dict[str, Any]:
    """Run deterministic inference on an in-memory RGB PIL image."""
    class_names: list[str] = list(metadata["class_names"])
    image_size = int(metadata.get("input_size", DEFAULT_IMAGE_SIZE))
    normalization = metadata.get("normalization", {})
    mean = tuple(float(v) for v in normalization.get("mean", IMAGENET_MEAN))
    std = tuple(float(v) for v in normalization.get("std", IMAGENET_STD))

    if len(mean) != 3 or len(std) != 3:
        raise ValueError("Normalization mean and std must each contain 3 values.")

    transform = build_eval_transforms(
        image_size=image_size,
        mean=(mean[0], mean[1], mean[2]),
        std=(std[0], std[1], std[2]),
    )
    rgb_image = image.convert("RGB")
    tensor = transform(rgb_image).unsqueeze(0).to(device)

    k = max(1, min(top_k, len(class_names)))
    with torch.inference_mode():
        logits = model(tensor)
        probabilities = torch.softmax(logits, dim=1)[0]
        top_probs, top_indices = torch.topk(probabilities, k=k)

    top_predictions = [
        {
            "class_name": class_names[int(idx)],
            "label": format_class_label(class_names[int(idx)]),
            "confidence": round(float(prob), 6),
        }
        for prob, idx in zip(top_probs.tolist(), top_indices.tolist(), strict=True)
    ]

    best = top_predictions[0]
    return {
        "predicted_class": best["class_name"],
        "predicted_label": best["label"],
        "confidence": best["confidence"],
        "top_predictions": top_predictions,
    }
