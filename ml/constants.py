"""Shared constants for the Plant Disease Detector ML pipeline."""

from __future__ import annotations

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".jpg", ".jpeg", ".png"})
DEFAULT_IMAGE_SIZE: int = 224
IMAGENET_MEAN: tuple[float, float, float] = (0.485, 0.456, 0.406)
IMAGENET_STD: tuple[float, float, float] = (0.229, 0.224, 0.225)
ARCHITECTURE_NAME: str = "mobilenet_v3_small"
WEIGHTS_FILENAME: str = "model.pt"
METADATA_FILENAME: str = "model_meta.json"
EVALUATION_FILENAME: str = "evaluation.json"
CONFUSION_MATRIX_CSV: str = "confusion_matrix.csv"
DEFAULT_SEED: int = 42
DEFAULT_MIN_DIMENSION: int = 32


def extract_plant_name(raw_name: str) -> str:
    """Extract the readable plant name prefix from 'Tomato___Early_blight'."""
    plant_part = raw_name.split("___", 1)[0] if "___" in raw_name else raw_name.split("_", 1)[0]
    cleaned = plant_part.replace("__", " ").replace("_", " ").strip()
    if not cleaned:
        return raw_name
    return cleaned[:1].upper() + cleaned[1:]


def format_class_label(raw_name: str) -> str:
    """Convert a folder/class identifier like 'Tomato___Early_blight' to readable text."""
    cleaned = raw_name.replace("___", " — ").replace("__", " ").replace("_", " ").strip()
    if not cleaned:
        return raw_name
    parts = [segment.strip() for segment in cleaned.split(" — ")]
    formatted_parts = [part[:1].upper() + part[1:] if part else "" for part in parts]
    return " — ".join(part for part in formatted_parts if part)
