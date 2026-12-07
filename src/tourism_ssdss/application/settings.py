"""Configuration for the API and the collection worker."""

import os
from pathlib import Path

from tourism_ssdss.utils.paths import DATA_PROCESSED, DATA_SNAPSHOTS, PROJECT_ROOT


def pipeline_root() -> Path:
    return Path(os.environ.get("DSS_PIPELINE_ROOT", PROJECT_ROOT.parent / "Map-API-data-pipeline")).resolve()


def boundary_path(level: int) -> Path:
    default = pipeline_root() / "input" / "admin_boundaries" / f"lka_admin{level}.geojson"
    return Path(os.environ.get(f"DSS_ADM{level}_BOUNDARY", default)).resolve()


def snapshots_root() -> Path:
    return Path(os.environ.get("DSS_SNAPSHOTS_DIR", DATA_SNAPSHOTS)).resolve()


def results_root() -> Path:
    return Path(os.environ.get("DSS_RESULTS_DIR", DATA_PROCESSED / "mcda_results")).resolve()


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Set {name} before starting this service.")
    return value
