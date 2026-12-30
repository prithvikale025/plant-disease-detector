"""Shared inference helpers used by both the CLI script and FastAPI backend."""

from __future__ import annotations

from typing import Any

import torch
from PIL import Image

from ml.constants import (
    DEFAULT_IMAGE_SIZE,
    IMAGENET_MEAN,
    IMAGENET_STD,
    extract_plant_name,
    format_class_label,
)
from ml.model import build_eval_transforms


def predict_pil_image(
    model: torch.nn.Module,
    metadata: dict[str, Any],
    image: Image.Image,
    device: torch.device,
    top_k: int = 3,
    plant_filter: str | None = None,
) -> dict[str, Any]:
    """Run deterministic inference on an in-memory RGB PIL image.

    When `plant_filter` is provided (e.g. "Tomato"), probabilities are computed
    conditionally over only classes belonging to that plant.
    """
    class_names: list[str] = list(metadata["class_names"])
    image_size = int(metadata.get("input_size", DEFAULT_IMAGE_SIZE))
    normalization = metadata.get("normalization", {})
    mean = tuple(float(v) for v in normalization.get("mean", IMAGENET_MEAN))
    std = tuple(float(v) for v in normalization.get("std", IMAGENET_STD))

    if len(mean) != 3 or len(std) != 3:
        raise ValueError("Normalization mean and std must each contain 3 values.")

    selected_indices: list[int] | None = None
    matched_plant: str | None = None
    if plant_filter and plant_filter.strip():
        target = plant_filter.strip().lower()
        selected_indices = [
            idx
            for idx, name in enumerate(class_names)
            if extract_plant_name(name).lower() == target
        ]
        if not selected_indices:
            raise ValueError(f"Unknown plant filter '{plant_filter}'.")
        matched_plant = extract_plant_name(class_names[selected_indices[0]])

    transform = build_eval_transforms(
        image_size=image_size,
        mean=(mean[0], mean[1], mean[2]),
        std=(std[0], std[1], std[2]),
    )
    rgb_image = image.convert("RGB")
    tensor = transform(rgb_image).unsqueeze(0).to(device)

    with torch.inference_mode():
        logits = model(tensor)[0]
        if selected_indices is not None:
            idx_tensor = torch.tensor(selected_indices, dtype=torch.long, device=logits.device)
            scoped_logits = logits.index_select(0, idx_tensor)
            scoped_probs = torch.softmax(scoped_logits, dim=0)
            k = max(1, min(top_k, len(selected_indices)))
            top_probs, rel_indices = torch.topk(scoped_probs, k=k)
            top_indices = [selected_indices[int(r)] for r in rel_indices.tolist()]
        else:
            probabilities = torch.softmax(logits, dim=0)
            k = max(1, min(top_k, len(class_names)))
            top_probs, raw_indices = torch.topk(probabilities, k=k)
            top_indices = [int(i) for i in raw_indices.tolist()]

    top_predictions = [
        {
            "class_name": class_names[idx],
            "label": format_class_label(class_names[idx]),
            "confidence": round(float(prob), 6),
        }
        for prob, idx in zip(top_probs.tolist(), top_indices, strict=True)
    ]

    best = top_predictions[0]
    return {
        "predicted_class": best["class_name"],
        "predicted_label": best["label"],
        "confidence": best["confidence"],
        "top_predictions": top_predictions,
        "plant_filter": matched_plant,
    }
