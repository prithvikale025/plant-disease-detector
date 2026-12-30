"""Prepare reproducible stratified train/validation/test splits from data/raw/<class_name>/.

This script never downloads datasets automatically. Place labeled JPEG or PNG images
under `data/raw/<class_name>/` before running.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import shutil
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ml.constants import DEFAULT_MIN_DIMENSION, DEFAULT_SEED, SUPPORTED_EXTENSIONS

Image.MAX_IMAGE_PIXELS = 25_000_000


@dataclass(frozen=True)
class ImageSample:
    path: Path
    class_name: str
    sha256: str
    width: int
    height: int


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest for exact duplicate detection."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_image(path: Path, min_dimension: int = DEFAULT_MIN_DIMENSION) -> tuple[int, int]:
    """Validate that a file is a readable JPEG or PNG image of acceptable dimensions."""
    with Image.open(path) as img:
        if img.format not in {"JPEG", "PNG"}:
            raise ValueError(f"unsupported format: {img.format}")
        width, height = img.size
        if width < min_dimension or height < min_dimension:
            raise ValueError(f"image too small: {width}x{height}")
        img.load()
    return width, height


def discover_samples(
    raw_dir: Path,
    min_dimension: int = DEFAULT_MIN_DIMENSION,
    deduplicate: bool = True,
) -> tuple[list[ImageSample], list[str], dict[str, int]]:
    """Scan data/raw/<class_name>/* and return validated, optionally deduplicated samples."""
    if not raw_dir.is_dir():
        raise FileNotFoundError(
            f"Raw dataset directory not found: {raw_dir}\n"
            "Create folders like data/raw/<class_name>/*.jpg (JPG, JPEG, or PNG) and re-run."
        )

    class_dirs = sorted(
        entry for entry in raw_dir.iterdir() if entry.is_dir() and not entry.name.startswith(".")
    )
    if len(class_dirs) < 2:
        raise ValueError(
            f"Found {len(class_dirs)} class folder(s) in {raw_dir}. "
            "At least 2 class folders are required under data/raw/<class_name>/."
        )

    seen_hashes: dict[str, str] = {}
    samples: list[ImageSample] = []
    skipped = Counter()

    for class_dir in class_dirs:
        class_name = class_dir.name.strip()
        if not class_name:
            continue
        files = sorted(
            entry
            for entry in class_dir.rglob("*")
            if entry.is_file() and not entry.name.startswith(".")
        )
        for file_path in files:
            if file_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                skipped["unsupported_extension"] += 1
                continue
            try:
                width, height = inspect_image(file_path, min_dimension=min_dimension)
            except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError):
                skipped["invalid_or_corrupt"] += 1
                continue

            digest = sha256_file(file_path)
            if deduplicate and digest in seen_hashes:
                prev_class = seen_hashes[digest]
                if prev_class != class_name:
                    skipped["cross_class_duplicate"] += 1
                else:
                    skipped["duplicate"] += 1
                continue
            seen_hashes[digest] = class_name
            samples.append(
                ImageSample(
                    path=file_path.resolve(),
                    class_name=class_name,
                    sha256=digest,
                    width=width,
                    height=height,
                )
            )

    class_names = sorted({sample.class_name for sample in samples})
    if len(class_names) < 2:
        raise ValueError(
            f"Found fewer than 2 classes with valid images in {raw_dir}. "
            "Ensure each class folder contains valid JPEG or PNG images."
        )

    return samples, class_names, dict(skipped)


def split_samples_stratified(
    samples: list[ImageSample],
    train_ratio: float,
    val_ratio: float,
    test_ratio: float,
    seed: int,
) -> dict[str, list[ImageSample]]:
    """Create reproducible stratified train/val/test splits preserving at least 1 per class."""
    total = train_ratio + val_ratio + test_ratio
    if not math.isclose(total, 1.0, abs_tol=1e-6):
        raise ValueError(f"Split ratios must sum to 1.0 (got {total:.6f}).")
    if train_ratio <= 0 or val_ratio <= 0 or test_ratio <= 0:
        raise ValueError("train_ratio, val_ratio, and test_ratio must all be > 0.")

    by_class: dict[str, list[ImageSample]] = defaultdict(list)
    for sample in samples:
        by_class[sample.class_name].append(sample)

    for class_name, class_items in sorted(by_class.items()):
        if len(class_items) < 3:
            raise ValueError(
                f"Class '{class_name}' has only {len(class_items)} valid image(s). "
                "Provide at least 3 images per class so train, val, and test splits are non-empty."
            )

    # Deterministic seed for reproducible ML dataset splits (not cryptographic).
    rng = random.Random(seed)  # nosec B311
    splits: dict[str, list[ImageSample]] = {"train": [], "val": [], "test": []}

    for class_name in sorted(by_class):
        items = sorted(by_class[class_name], key=lambda item: (item.sha256, str(item.path)))
        rng.shuffle(items)
        n = len(items)

        n_val = max(1, round(n * val_ratio))
        n_test = max(1, round(n * test_ratio))
        while n - n_val - n_test < 1:
            if n_val >= n_test and n_val > 1:
                n_val -= 1
            elif n_test > 1:
                n_test -= 1
            else:
                break
        n_train = n - n_val - n_test

        splits["train"].extend(items[:n_train])
        splits["val"].extend(items[n_train : n_train + n_val])
        splits["test"].extend(items[n_train + n_val :])

    for split_items in splits.values():
        rng.shuffle(split_items)

    return splits


def write_splits(
    output_dir: Path,
    splits: dict[str, list[ImageSample]],
    class_names: list[str],
    *,
    raw_dir: Path,
    seed: int,
    ratios: dict[str, float],
    skipped: dict[str, int],
    copy_files: bool = False,
) -> dict[str, Any]:
    """Write CSV manifests, class_map.json, and splits.json (optionally copying images)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    class_to_idx = {name: idx for idx, name in enumerate(class_names)}

    if copy_files:
        for split_name, items in splits.items():
            for sample in items:
                dest_dir = output_dir / split_name / sample.class_name
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest_path = dest_dir / sample.path.name
                if dest_path.exists():
                    dest_path = dest_dir / f"{sample.sha256[:12]}_{sample.path.name}"
                shutil.copy2(sample.path, dest_path)

    split_counts: dict[str, dict[str, int]] = {}
    for split_name, items in splits.items():
        csv_path = output_dir / f"{split_name}.csv"
        counts = Counter(sample.class_name for sample in items)
        split_counts[split_name] = {name: counts.get(name, 0) for name in class_names}
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["path", "class_name", "label_index", "sha256", "width", "height"])
            for sample in items:
                writer.writerow(
                    [
                        str(sample.path),
                        sample.class_name,
                        class_to_idx[sample.class_name],
                        sample.sha256,
                        sample.width,
                        sample.height,
                    ]
                )

    class_map_path = output_dir / "class_map.json"
    with class_map_path.open("w", encoding="utf-8") as handle:
        json.dump(
            {
                "class_names": class_names,
                "class_to_idx": class_to_idx,
                "idx_to_class": {str(idx): name for idx, name in enumerate(class_names)},
            },
            handle,
            indent=2,
        )
        handle.write("\n")

    summary: dict[str, Any] = {
        "created_at": datetime.now(UTC).isoformat(),
        "raw_dir": str(raw_dir.resolve()),
        "seed": seed,
        "ratios": ratios,
        "num_classes": len(class_names),
        "class_names": class_names,
        "total_images": sum(len(items) for items in splits.values()),
        "split_sizes": {name: len(items) for name, items in splits.items()},
        "per_class_counts": split_counts,
        "skipped": skipped,
    }
    summary_path = output_dir / "splits.json"
    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2)
        handle.write("\n")

    return summary


def prepare_dataset(
    raw_dir: Path,
    output_dir: Path,
    *,
    train_ratio: float = 0.70,
    val_ratio: float = 0.15,
    test_ratio: float = 0.15,
    seed: int = DEFAULT_SEED,
    min_dimension: int = DEFAULT_MIN_DIMENSION,
    deduplicate: bool = True,
    copy_files: bool = False,
) -> dict[str, Any]:
    """Full end-to-end dataset validation and reproducible split creation."""
    samples, class_names, skipped = discover_samples(
        raw_dir=raw_dir,
        min_dimension=min_dimension,
        deduplicate=deduplicate,
    )
    splits = split_samples_stratified(
        samples=samples,
        train_ratio=train_ratio,
        val_ratio=val_ratio,
        test_ratio=test_ratio,
        seed=seed,
    )
    return write_splits(
        output_dir=output_dir,
        splits=splits,
        class_names=class_names,
        raw_dir=raw_dir,
        seed=seed,
        ratios={"train": train_ratio, "val": val_ratio, "test": test_ratio},
        skipped=skipped,
        copy_files=copy_files,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate data/raw/<class_name>/* and create reproducible dataset splits."
    )
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--train-ratio", type=float, default=0.70)
    parser.add_argument("--val-ratio", type=float, default=0.15)
    parser.add_argument("--test-ratio", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--min-dimension", type=int, default=DEFAULT_MIN_DIMENSION)
    parser.add_argument(
        "--keep-duplicates",
        action="store_true",
        help="Do not deduplicate identical image hashes across the dataset.",
    )
    parser.add_argument(
        "--copy",
        action="store_true",
        help="Copy images into data/processed/<split>/<class_name>/ in addition to CSV manifests.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        summary = prepare_dataset(
            raw_dir=args.raw_dir,
            output_dir=args.output_dir,
            train_ratio=args.train_ratio,
            val_ratio=args.val_ratio,
            test_ratio=args.test_ratio,
            seed=args.seed,
            min_dimension=args.min_dimension,
            deduplicate=not args.keep_duplicates,
            copy_files=args.copy,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"Dataset preparation stopped: {exc}", file=sys.stderr)
        print(
            "\nExpected dataset layout:\n"
            "  data/raw/\n"
            "    <class_a>/image1.jpg\n"
            "    <class_b>/image2.png\n"
            "This script never downloads datasets automatically.",
            file=sys.stderr,
        )
        return 1

    print(
        f"Prepared {summary['total_images']} images across {summary['num_classes']} classes "
        f"(train={summary['split_sizes']['train']}, "
        f"val={summary['split_sizes']['val']}, "
        f"test={summary['split_sizes']['test']})."
    )
    if summary["skipped"]:
        print(f"Skipped files: {summary['skipped']}")
    print(f"Manifests saved to: {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
