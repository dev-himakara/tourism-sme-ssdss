"""
Centralized Path constants for the DSS Data Layer.
"""
from pathlib import Path

def get_project_root() -> Path:
    """Detect project root via marker file like pyproject.toml."""
    current_dir = Path(__file__).resolve().parent
    for parent in [current_dir] + list(current_dir.parents):
        if (parent / "pyproject.toml").exists():
            return parent
    # Fallback if pyproject.toml is not found
    return Path(__file__).resolve().parent.parent.parent.parent

PROJECT_ROOT = get_project_root()

DATA_DIR = PROJECT_ROOT / "data"
DATA_RAW = DATA_DIR / "raw"
DATA_PROCESSED = DATA_DIR / "processed"
DATA_SNAPSHOTS = DATA_DIR / "snapshots"
CONFIGS_DIR = PROJECT_ROOT / "configs"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"
