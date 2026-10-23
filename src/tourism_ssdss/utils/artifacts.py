"""Existing pickle/CSV interchange and output naming shared by CLI runners.

Pickle files must come from trusted application runs. This module deliberately
retains their existing representation rather than changing artifact schemas.
"""
from datetime import datetime
from pathlib import Path
import pickle
from typing import Any


def load_pickle(path: str | Path) -> Any:
    with Path(path).open("rb") as stream:
        return pickle.load(stream)


def save_pickle(value: Any, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb") as stream:
        pickle.dump(value, stream)
    return target


def output_timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")
