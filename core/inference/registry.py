import re
from pathlib import Path

from core.inference.models import FraudModel
from core.pack_loader import PackLoader, PackRegistry

MODEL_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


class ModelRegistryError(Exception):
    pass


class ModelRegistry:
    def __init__(self, loader: PackLoader, model_dir: Path) -> None:
        self._loader = loader
        self._model_dir = model_dir
        self._packs: PackRegistry | None = None
        self._models: dict[tuple[str, str], FraudModel] = {}

    def packs(self) -> PackRegistry:
        if self._packs is None:
            self._packs = self._loader.load_all()
        return self._packs

    def get(self, pack: str, model: str) -> FraudModel:
        if MODEL_NAME.match(model) is None:
            raise ModelRegistryError(f"unknown model '{model}'")
        if pack not in self.packs():
            raise ModelRegistryError(f"unknown pack '{pack}'")

        key = (pack, model)
        if key not in self._models:
            self._models[key] = FraudModel.load(self._model_dir / pack / model)
        return self._models[key]
