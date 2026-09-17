import pytest
import pandas as pd
import yaml
from pathlib import Path
from tourism_ssdss.data.loader import load_gn_master_dataset, SchemaValidationError

@pytest.fixture
def test_config_path(tmp_path):
    config = {
        "business_categories": {"Accommodation": {}},
        "poi_groups": ["Coastal_Asset"],
        "valid_latitude_range": [5.0, 10.0],
        "valid_longitude_range": [79.0, 82.0]
    }
    path = tmp_path / "feature_schema.yaml"
    with open(path, "w") as f:
        yaml.dump(config, f)
    return str(path)

@pytest.fixture
def valid_df():
    return pd.DataFrame({
        "pipeline_run_id": ["run1", "run1"],
        "ds_id": ["ds1", "ds1"],
        "gn_id": ["gn1", "gn2"],
        "gn_name": ["Name1", "Name2"],
        "destination_type": ["Coastal", "Coastal"],
        "gn_area_km2": [10.0, 10.0],
        "gn_point_on_surface_lat": [6.0, 6.0],
        "gn_point_on_surface_lon": [80.0, 80.0],
        "distance_to_bus_station_m": [100.0, 100.0],
        "distance_to_main_road_m": [50.0, 50.0],
        "distance_to_railway_station_m": [1000.0, 1000.0],
        "industrial_presence_flag": [False, False],
        "ds_population_density": [100.0, 100.0],
        "ds_poverty_headcount_index": [0.1, 0.1],
        "source_name": ["test", "test"],
        "data_collection_date": ["2026-01-01", "2026-01-01"],
        "business_count_Accommodation": [5, 2],
        "business_density_Accommodation": [0.5, 0.2],
        "distance_to_nearest_Coastal_Asset_m": [50.0, 50.0],
        "count_Coastal_Asset_within_2km": [1, 1],
        "count_Coastal_Asset_within_5km": [2, 2],
    })

def test_load_gn_master_dataset_valid(tmp_path, test_config_path, valid_df):
    csv_path = tmp_path / "test.csv"
    valid_df.to_csv(csv_path, index=False)
    
    df = load_gn_master_dataset(csv_path, test_config_path)
    assert len(df) == 2
    assert "data_quality_flag" in df.columns

def test_load_gn_master_dataset_missing_col(tmp_path, test_config_path, valid_df):
    csv_path = tmp_path / "test.csv"
    invalid_df = valid_df.drop(columns=["gn_id"])
    invalid_df.to_csv(csv_path, index=False)
    
    with pytest.raises(SchemaValidationError, match="Missing required columns"):
        load_gn_master_dataset(csv_path, test_config_path)

def test_load_gn_master_dataset_duplicate_gn_id(tmp_path, test_config_path, valid_df):
    csv_path = tmp_path / "test.csv"
    valid_df.loc[1, "gn_id"] = "gn1"  # duplicate
    valid_df.to_csv(csv_path, index=False)
    
    with pytest.raises(SchemaValidationError, match="Duplicate gn_id"):
        load_gn_master_dataset(csv_path, test_config_path)
