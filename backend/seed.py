import shutil
from pathlib import Path

from src import config


def prepare() -> None:
    if not config.FREE_PROFILE:
        return
    target = Path(config.TEMP_DIR)
    source = Path(config.FREE_SEED_DIR)
    model_source = Path(config.FREE_MODEL_SOURCE_DIR)
    marker = target / ".seed-ready"
    if marker.is_file():
        return
    target.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        for child in source.iterdir():
            destination = target / child.name
            if child.is_dir():
                shutil.copytree(child, destination, dirs_exist_ok=True)
            elif child.is_file() and child.name != ".seed-ready":
                shutil.copy2(child, destination)
    if model_source.is_dir():
        shutil.copytree(model_source, target / "model-cache", dirs_exist_ok=True)
    marker.write_text("ready", encoding="utf-8")
