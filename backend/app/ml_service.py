"""Backend PyTorch inference service wrapping the shared ML helpers."""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from app.security import AppError

logger = logging.getLogger("app.ml")
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _ensure_repo_root_on_path() -> None:
    """Allow importing the shared `ml` package when uvicorn starts from `backend/`."""
    repo_root_str = str(_REPO_ROOT)
    if _REPO_ROOT.joinpath("ml").is_dir() and repo_root_str not in sys.path:
        sys.path.insert(0, repo_root_str)

DISCLAIMER_TEXT = (
    "Results are statistical estimates for classes present in the model's training data. "
    "They are not a definitive diagnosis or treatment recommendation. Consult a qualified "
    "agronomist or plant pathologist for confirmation and care decisions."
)


@dataclass(frozen=True)
class ModelStatusInfo:
    ready: bool
    message: str
    architecture: str | None = None
    model_version: str | None = None
    num_classes: int | None = None
    trained_at: str | None = None
    supported_classes: tuple[dict[str, str], ...] = ()
    supported_plants: tuple[dict[str, Any], ...] = ()


class ModelService:
    """Loads a trained MobileNetV3-Small checkpoint if available and performs inference."""

    def __init__(self, model_dir: Path, device_name: str = "auto") -> None:
        self._model_dir = model_dir
        self._device_name = device_name
        self._model: Any = None
        self._metadata: dict[str, Any] | None = None
        self._device: Any = None
        self._status = ModelStatusInfo(
            ready=False,
            message="No trained model is loaded yet.",
        )

    @property
    def status(self) -> ModelStatusInfo:
        return self._status

    def load(self) -> None:
        """Attempt to load model weights and metadata safely; never fabricate predictions."""
        weights_path = self._model_dir / "model.pt"
        metadata_path = self._model_dir / "model_meta.json"

        if not weights_path.is_file() or not metadata_path.is_file():
            self._model = None
            self._metadata = None
            self._status = ModelStatusInfo(
                ready=False,
                message=(
                    "No trained model is installed yet. Place labeled photos in "
                    "data/raw/<class_name>/, run ml/prepare_data.py and ml/train.py, "
                    "then restart the backend."
                ),
            )
            logger.info("ML model unavailable: checkpoint files not present.")
            return

        try:
            _ensure_repo_root_on_path()
            from ml.model import load_checkpoint, select_device

            device = select_device(self._device_name)
            model, metadata = load_checkpoint(self._model_dir, device=device)
        except ModuleNotFoundError as exc:
            self._model = None
            self._metadata = None
            if exc.name == "ml" or (exc.name or "").startswith("ml."):
                self._status = ModelStatusInfo(
                    ready=False,
                    message="The shared ML pipeline package could not be imported by the backend.",
                )
                logger.warning("ML model unavailable: shared `ml` package not importable.")
            else:
                self._status = ModelStatusInfo(
                    ready=False,
                    message=(
                        "PyTorch runtime dependencies are not installed in this environment. "
                        "Install backend/requirements.txt and restart the backend."
                    ),
                )
                logger.warning("ML model unavailable: missing dependency (%s).", exc.name)
            return
        except (FileNotFoundError, ValueError, RuntimeError, OSError) as exc:
            self._model = None
            self._metadata = None
            self._status = ModelStatusInfo(
                ready=False,
                message=(
                    "The model checkpoint could not be loaded. Re-run ml/train.py to "
                    "generate a valid model.pt and model_meta.json pair."
                ),
            )
            logger.warning("ML model failed to load (%s).", type(exc).__name__)
            return

        self._model = model
        self._metadata = metadata
        self._device = device
        from collections import Counter

        from ml.constants import extract_plant_name, format_class_label

        class_names = metadata.get("class_names", [])
        supported_classes = tuple(
            {
                "class_name": name,
                "label": format_class_label(name),
                "plant": extract_plant_name(name),
            }
            for name in class_names
        )
        plant_counts = Counter(item["plant"] for item in supported_classes)
        supported_plants = tuple(
            {"name": plant, "class_count": count}
            for plant, count in sorted(plant_counts.items())
        )
        self._status = ModelStatusInfo(
            ready=True,
            message="Model loaded and ready for inference.",
            architecture=str(metadata.get("architecture") or ""),
            model_version=str(metadata.get("model_version") or "") or None,
            num_classes=len(class_names),
            trained_at=str(metadata.get("trained_at") or "") or None,
            supported_classes=supported_classes,
            supported_plants=supported_plants,
        )
        logger.info("ML model loaded (%d classes, device=%s).", len(class_names), device)

    def predict(
        self,
        image: Image.Image,
        top_k: int = 3,
        plant_filter: str | None = None,
    ) -> dict[str, Any]:
        """Run synchronous inference on a validated in-memory RGB PIL image."""
        if not self._status.ready or self._model is None or self._metadata is None:
            raise AppError(
                status_code=503,
                error_code="model_unavailable",
                message=self._status.message,
            )

        _ensure_repo_root_on_path()
        from ml.inference import predict_pil_image

        try:
            result = predict_pil_image(
                model=self._model,
                metadata=self._metadata,
                image=image,
                device=self._device,
                top_k=top_k,
                plant_filter=plant_filter,
            )
        except ValueError as exc:
            raise AppError(
                status_code=400,
                error_code="invalid_plant_filter",
                message=str(exc),
            ) from exc
        result["model_version"] = self._status.model_version
        result["disclaimer"] = DISCLAIMER_TEXT
        return result
