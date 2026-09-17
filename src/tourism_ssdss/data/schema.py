"""
Data schema definitions for the DSS Data Layer.
"""
from typing import Dict, Any
import yaml

from tourism_ssdss.utils.paths import CONFIGS_DIR

def load_feature_schema(schema_config_path: str = None) -> Dict[str, Any]:
    """Load the feature schema configuration from YAML."""
    if schema_config_path:
        config_path = schema_config_path
    else:
        config_path = CONFIGS_DIR / "data" / "feature_schema.yaml"
        
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

def get_gn_master_schema(schema_config_path: str = None) -> Dict[str, str]:
    """
    Returns a column-name -> dtype dictionary representing the expected
    schema for the GN master dataset.
    Dtypes are mapped to pandas dtypes.
    """
    config = load_feature_schema(schema_config_path)
    
    # Base fields
    schema = {
        "pipeline_run_id": "string",
        "ds_id": "string",
        "gn_id": "string",
        "gn_name": "string",
        "destination_type": "string",
        
        "gn_area_km2": "float64",
        "gn_point_on_surface_lat": "float64",
        "gn_point_on_surface_lon": "float64",
        
        "distance_to_bus_station_m": "float64",
        "distance_to_main_road_m": "float64",
        "distance_to_railway_station_m": "float64",
        
        "industrial_presence_flag": "bool",
        
        "ds_population_density": "float64",
        "ds_poverty_headcount_index": "float64",
        
        "source_name": "string",
        "data_collection_date": "datetime64[ns]",
    }
    
    # Dynamically add business categories
    business_cats = config.get("business_categories", {})
    for cat in business_cats:
        schema[f"business_count_{cat}"] = "Int64"
        schema[f"business_density_{cat}"] = "float64"
        
    # Dynamically add POI groups
    poi_groups = config.get("poi_groups", [])
    for poi in poi_groups:
        schema[f"distance_to_nearest_{poi}_m"] = "float64"
        schema[f"count_{poi}_within_2km"] = "Int64"
        schema[f"count_{poi}_within_5km"] = "Int64"
        
    return schema
