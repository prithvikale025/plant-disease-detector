"""Model architecture, preprocessing transforms, and safe checkpoint I/O."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import torch
from torch import nn
from torchvision import models, transforms

from ml.constants import (
    ARCHITECTURE_NAME,
    DEFAULT_IMAGE_SIZE,
    IMAGENET_MEAN,
    IMAGENET_STD,
    METADATA_FILENAME,
    WEIGHTS_FILENAME,
)


def select_device(preferred: str = "auto") -> torch.device:
    """Choose compute device based on explicit preference and hardware availability."""
    choice = preferred.strip().lower()
    if choice == "auto":
        if torch.cuda.is_available():
            return torch.device("cuda")
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            return torch.device("mps")
        return torch.device("cpu")
    if choice == "cuda":
        if not torch.cuda.is_available():
            raise ValueError("CUDA requested but not available on this machine.")
        return torch.device("cuda")
    if choice == "mps":
        if not (hasattr(torch.backends, "mps") and torch.backends.mps.is_available()):
            raise ValueError("MPS requested but not available on this machine.")
        return torch.device("mps")
    if choice == "cpu":
        return torch.device("cpu")
    raise ValueError(f"Unsupported device '{preferred}'. Use auto, cpu, mps, or cuda.")


def build_model(
    num_classes: int,
    *,
    pretrained: bool = False,
    freeze_backbone: bool = False,
    dropout: float = 0.2,
) -> nn.Module:
    """Build a MobileNetV3-Small classifier for plant disease images."""
    if num_classes < 2:
        raise ValueError("Model requires at least 2 classes.")

    weights = models.MobileNet_V3_Small_Weights.DEFAULT if pretrained else None
    model = models.mobilenet_v3_small(weights=weights)

    if freeze_backbone:
        for param in model.features.parameters():
            param.requires_grad = False

    in_features = model.classifier[0].in_features
    hidden_features = model.classifier[0].out_features
    model.classifier = nn.Sequential(
        nn.Linear(in_features, hidden_features),
        nn.Hardswish(inplace=True),
        nn.Dropout(p=dropout, inplace=True),
        nn.Linear(hidden_features, num_classes),
    )
    return model


def build_train_transforms(image_size: int = DEFAULT_IMAGE_SIZE) -> transforms.Compose:
    """Return data augmentation transforms used strictly on the training split."""
    return transforms.Compose(
        [
            transforms.RandomResizedCrop(image_size, scale=(0.75, 1.0), ratio=(0.85, 1.15)),
            transforms.RandomHorizontalFlip(p=0.5),
            transforms.RandomRotation(degrees=15),
            transforms.ColorJitter(brightness=0.2, contrast=0.2, saturation=0.15, hue=0.03),
            transforms.ToTensor(),
            transforms.Normalize(mean=IMAGENET_MEAN, std=IMAGENET_STD),
        ]
    )


def build_eval_transforms(
    image_size: int = DEFAULT_IMAGE_SIZE,
    mean: tuple[float, float, float] = IMAGENET_MEAN,
    std: tuple[float, float, float] = IMAGENET_STD,
) -> transforms.Compose:
    """Return deterministic transforms used for validation, test, and inference."""
    resize_size = max(image_size, round(image_size * 256 / 224))
    return transforms.Compose(
        [
            transforms.Resize(resize_size),
            transforms.CenterCrop(image_size),
            transforms.ToTensor(),
            transforms.Normalize(mean=mean, std=std),
        ]
    )


def save_checkpoint(
    model_dir: Path,
    model: nn.Module,
    metadata: dict[str, Any],
) -> tuple[Path, Path]:
    """Save model state dict only (no pickled objects) alongside JSON metadata."""
    model_dir.mkdir(parents=True, exist_ok=True)
    weights_path = model_dir / WEIGHTS_FILENAME
    metadata_path = model_dir / METADATA_FILENAME

    # Move state dict tensors to CPU so checkpoints load cleanly on any host.
    cpu_state = {key: value.detach().cpu() for key, value in model.state_dict().items()}
    torch.save(cpu_state, weights_path)

    with metadata_path.open("w", encoding="utf-8") as handle:
        json.dump(metadata, handle, indent=2, sort_keys=False)
        handle.write("\n")

    return weights_path, metadata_path


def load_metadata(model_dir: Path) -> dict[str, Any]:
    """Read and validate model metadata JSON."""
    metadata_path = model_dir / METADATA_FILENAME
    if not metadata_path.is_file():
        raise FileNotFoundError(f"Model metadata not found at {metadata_path}")

    with metadata_path.open("r", encoding="utf-8") as handle:
        metadata = json.load(handle)

    required_keys = {"architecture", "class_names", "input_size", "normalization"}
    missing = required_keys - set(metadata.keys())
    if missing:
        raise ValueError(f"Model metadata missing required keys: {sorted(missing)}")

    if metadata["architecture"] != ARCHITECTURE_NAME:
        raise ValueError(
            f"Unsupported architecture '{metadata['architecture']}'. Expected '{ARCHITECTURE_NAME}'."
        )

    class_names = metadata["class_names"]
    if not isinstance(class_names, list) or len(class_names) < 2:
        raise ValueError("Model metadata 'class_names' must be a list of at least 2 class names.")
    if not all(isinstance(name, str) and name.strip() for name in class_names):
        raise ValueError("Model metadata 'class_names' must contain non-empty strings.")

    return metadata


def load_checkpoint(
    model_dir: Path,
    device: torch.device | str = "cpu",
) -> tuple[nn.Module, dict[str, Any]]:
    """Safely load model state dict (`weights_only=True`) and JSON metadata."""
    resolved_device = torch.device(device) if isinstance(device, str) else device
    metadata = load_metadata(model_dir)
    weights_path = model_dir / WEIGHTS_FILENAME
    if not weights_path.is_file():
        raise FileNotFoundError(f"Model weights not found at {weights_path}")

    dropout = float(metadata.get("training_config", {}).get("dropout", 0.2))
    model = build_model(
        num_classes=len(metadata["class_names"]),
        pretrained=False,
        freeze_backbone=False,
        dropout=dropout,
    )
    state_dict = torch.load(weights_path, map_location="cpu", weights_only=True)
    if not isinstance(state_dict, dict):
        raise TypeError("Invalid checkpoint format: expected a state_dict mapping.")
    model.load_state_dict(state_dict, strict=True)
    model.to(resolved_device)
    model.eval()
    return model, metadata
