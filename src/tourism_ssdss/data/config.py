"""
Centralized configuration-loading utility for the DSS Data Layer.
"""
from pathlib import Path
from typing import Dict, Any
import yaml

from tourism_ssdss.utils.paths import CONFIGS_DIR

def load_yaml_config(path: str | Path) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

def load_schema_config(path: str | Path = None) -> Dict[str, Any]:
    if not path:
        path = CONFIGS_DIR / "data" / "schema.yaml"
    return load_yaml_config(path)

def load_validation_rules(path: str | Path = None) -> Dict[str, Any]:
    if not path:
        path = CONFIGS_DIR / "data" / "validation_rules.yaml"
    return load_yaml_config(path)

def load_snapshot_policy(path: str | Path = None) -> Dict[str, Any]:
    if not path:
        path = CONFIGS_DIR / "data" / "snapshot_policy.yaml"
    return load_yaml_config(path)


def load_supabase_settings(path: Path) -> dict[str, str]:
    """Read local CLI defaults without exposing connection details in errors."""
    try:
        settings = load_yaml_config(path)
    except (OSError, yaml.YAMLError):
        raise ValueError(f"Could not read Supabase configuration from '{path}'.") from None
    keys = {"dsn", "ds_id", "pipeline_run_id", "pipeline_config", "rule_set_version", "scenario_id"}
    if not isinstance(settings, dict) or any(
        key not in keys or not isinstance(value, str) for key, value in settings.items()
    ):
        raise ValueError(f"Supabase configuration '{path}' must use the keys and text values in the example.")
    return settings
