"""
Configuration alignment utilities for DSS data layer.
Provides read-only validation that DSS-local bounding boxes match upstream pipelines.
"""
import math
import yaml
from pathlib import Path
from dataclasses import dataclass

@dataclass
class AlignmentResult:
    is_matched: bool
    message: str

class ConfigurationDriftError(RuntimeError):
    """Raised when DSS-local configuration drifts from the upstream pipeline configuration."""
    pass

def assert_no_spatial_drift(
    pipeline_config_path: str | Path,
    dss_config_path: str | Path | None = None
) -> None:
    """
    Asserts that the DSS-local configuration matches the upstream pipeline configuration.
    
    1. Loads both config files.
    2. Compares the four bbox values (min_lat, max_lat, min_lon, max_lon).
    3. Raises ConfigurationDriftError with detailed mismatch info if they differ.
    """
    if dss_config_path is None:
        from tourism_ssdss.utils.paths import PROJECT_ROOT
        dss_config_path = PROJECT_ROOT / "config" / "settings.yaml"

    result = verify_pipeline_config_alignment(
        dss_config_path=dss_config_path,
        pipeline_config_path=pipeline_config_path
    )
    if not result.is_matched:
        raise ConfigurationDriftError(f"Spatial bounding box drift detected!\n{result.message}")

def verify_pipeline_config_alignment(
    dss_config_path: str | Path,
    pipeline_config_path: str | Path
) -> AlignmentResult:
    """
    Reads only sri_lanka_operational_bbox from both configurations, compares strictly,
    and returns an AlignmentResult. Never alters files.
    """
    d_path = Path(dss_config_path)
    p_path = Path(pipeline_config_path)

    if not d_path.exists():
        raise FileNotFoundError(f"DSS configuration file not found: {d_path}")
    if not p_path.exists():
        raise FileNotFoundError(f"Pipeline configuration file not found: {p_path}")

    with open(d_path, "r", encoding="utf-8") as f:
        dss_conf = yaml.safe_load(f)
    with open(p_path, "r", encoding="utf-8") as f:
        pipe_conf = yaml.safe_load(f)

    if not isinstance(dss_conf, dict):
        raise ValueError(f"Invalid YAML structure: root of DSS config must be a mapping: {d_path}")
    if not isinstance(pipe_conf, dict):
        raise ValueError(f"Invalid YAML structure: root of pipeline config must be a mapping: {p_path}")

    if "sri_lanka_operational_bbox" not in dss_conf:
        raise KeyError(f"Missing 'sri_lanka_operational_bbox' in DSS config: {d_path}")
    if "sri_lanka_operational_bbox" not in pipe_conf:
        raise KeyError(f"Missing 'sri_lanka_operational_bbox' in pipeline config: {p_path}")

    d_bbox = dss_conf["sri_lanka_operational_bbox"]
    p_bbox = pipe_conf["sri_lanka_operational_bbox"]

    if not isinstance(d_bbox, dict):
        raise ValueError(f"Malformed 'sri_lanka_operational_bbox' in DSS config (must be a mapping): {d_path}")
    if not isinstance(p_bbox, dict):
        raise ValueError(f"Malformed 'sri_lanka_operational_bbox' in pipeline config (must be a mapping): {p_path}")

    mismatches = []
    for k in ["min_lat", "max_lat", "min_lon", "max_lon"]:
        if k not in d_bbox:
            raise KeyError(f"Missing '{k}' in DSS config bbox")
        if k not in p_bbox:
            raise KeyError(f"Missing '{k}' in pipeline config bbox")

        try:
            v_d = float(d_bbox[k])
            if not math.isfinite(v_d):
                raise ValueError(f"Non-finite numeric value for '{k}' in DSS config")
        except (ValueError, TypeError) as e:
            raise ValueError(f"Malformed or non-numeric value for '{k}' in DSS config: {d_bbox[k]}") from e

        try:
            v_p = float(p_bbox[k])
            if not math.isfinite(v_p):
                raise ValueError(f"Non-finite numeric value for '{k}' in pipeline config")
        except (ValueError, TypeError) as e:
            raise ValueError(f"Malformed or non-numeric value for '{k}' in pipeline config: {p_bbox[k]}") from e

        if v_d != v_p:
            mismatches.append(f"{k}: DSS={v_d} vs Pipeline={v_p}")

    if mismatches:
        msg = f"Configurations differ between {d_path} and {p_path}:\n  " + "\n  ".join(mismatches)
        return AlignmentResult(False, msg)

    return AlignmentResult(True, "Configurations match.")
