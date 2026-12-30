"""CLI inference script using the same model checkpoint and preprocessing as the backend."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ml.inference import predict_pil_image
from ml.model import load_checkpoint, select_device

Image.MAX_IMAGE_PIXELS = 25_000_000


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run disease classification on one image file.")
    parser.add_argument("image_path", type=Path, help="Path to a JPEG or PNG leaf photo.")
    parser.add_argument("--model-dir", type=Path, default=Path("models/current"))
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--device", type=str, default="auto")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.image_path.is_file():
        print(f"Image not found: {args.image_path}", file=sys.stderr)
        return 1

    try:
        device = select_device(args.device)
        model, metadata = load_checkpoint(args.model_dir, device=device)
        with Image.open(args.image_path) as raw:
            if raw.format not in {"JPEG", "PNG"}:
                raise ValueError(f"Unsupported image format: {raw.format}. Use JPEG or PNG.")
            oriented = ImageOps.exif_transpose(raw).convert("RGB")
            result = predict_pil_image(model, metadata, oriented, device=device, top_k=args.top_k)
    except (FileNotFoundError, ValueError, UnidentifiedImageError, OSError) as exc:
        print(f"Inference stopped: {exc}", file=sys.stderr)
        return 1

    result["model_version"] = metadata.get("model_version")
    result["disclaimer"] = (
        "Estimate only for classes present in the model's training data; "
        "not a definitive diagnosis or treatment recommendation."
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
