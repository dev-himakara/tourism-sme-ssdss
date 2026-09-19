"""
Spatial bounds configuration loader for the DSS Data Layer.
Loads the authoritative sri_lanka_operational_bbox from the shared config/settings.yaml.
"""
from dataclasses import dataclass
import yaml
from pathlib import Path
from typing import Dict, Any, Optional

from tourism_ssdss.utils.paths import PROJECT_ROOT

@dataclass
class OperationalBBox:
    min_lat: float
    max_lat: float
    min_lon: float
    max_lon: float
    
    def __post_init__(self):
        # Validate that bounds are logical
        if self.min_lat > self.max_lat:
            raise ValueError("min_lat must be <= max_lat")
        if self.min_lon > self.max_lon:
            raise ValueError("min_lon must be <= max_lon")

def load_operational_bbox(config_path: Optional[str | Path] = None) -> OperationalBBox:
    """
    Load the operational bounding box from the pipeline's authoritative configuration.
    """
    if config_path is None:
        config_path = PROJECT_ROOT / "config" / "settings.yaml"
    else:
        config_path = Path(config_path)
        if not config_path.is_absolute():
            config_path = PROJECT_ROOT / config_path
        
    if not config_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")
        
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
        
    if "sri_lanka_operational_bbox" not in config:
        raise KeyError("Missing 'sri_lanka_operational_bbox' in configuration")
        
    bbox_dict = config["sri_lanka_operational_bbox"]
    
    # Strict schema validation
    for key in ["min_lat", "max_lat", "min_lon", "max_lon"]:
        if key not in bbox_dict:
            raise KeyError(f"Missing '{key}' in sri_lanka_operational_bbox")
            
    return OperationalBBox(
        min_lat=float(bbox_dict["min_lat"]),
        max_lat=float(bbox_dict["max_lat"]),
        min_lon=float(bbox_dict["min_lon"]),
        max_lon=float(bbox_dict["max_lon"])
    )

def is_within_operational_bbox(lat: float, lon: float, bbox: OperationalBBox) -> bool:
    """
    Check if a point is within the inclusive operational bounding box.
    """
    return (bbox.min_lat <= lat <= bbox.max_lat) and (bbox.min_lon <= lon <= bbox.max_lon)

def validate_coordinates(lat: float, lon: float, bbox: OperationalBBox) -> bool:
    """
    Alias for is_within_operational_bbox for API compatibility.
    """
    return is_within_operational_bbox(lat, lon, bbox)
