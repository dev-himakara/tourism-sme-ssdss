import pytest
import pandas as pd
import yaml
from datetime import datetime
from tourism_ssdss.data.validator import validate_gn_dataset

@pytest.fixture
def test_config_path(tmp_path):
    config = {
        "business_categories": {"Accommodation": {}},
        "poi_groups": ["Coastal_Asset"],
        "valid_latitude_range": [5.0, 10.0],
        "valid_longitude_range": [79.0, 82.0],
        "density_consistency_tolerance": 0.01
    }
    path = tmp_path / "feature_schema.yaml"
    with open(path, "w") as f:
        yaml.dump(config, f)
    return str(path)

@pytest.fixture
def base_valid_df():
    return pd.DataFrame({
        "pipeline_run_id": ["run1"],
        "ds_id": ["ds1"],
        "gn_id": ["gn1"],
        "gn_name": ["Name1"],
        "destination_type": ["Coastal"],
        "gn_area_km2": [10.0],
        "gn_point_on_surface_lat": [6.0],
        "gn_point_on_surface_lon": [80.0],
        "distance_to_bus_station_m": [100.0],
        "distance_to_main_road_m": [50.0],
        "distance_to_railway_station_m": [1000.0],
        "industrial_presence_flag": [False],
        "ds_population_density": [100.0],
        "ds_poverty_headcount_index": [0.1],
        "source_name": ["test"],
        "data_collection_date": [pd.Timestamp("2020-01-01")],
        "business_count_Accommodation": [5],
        "business_density_Accommodation": [0.5],
        "distance_to_nearest_Coastal_Asset_m": [50.0],
        "count_Coastal_Asset_within_2km": [1],
        "count_Coastal_Asset_within_5km": [2],
    })

def test_validator_pass(base_valid_df, test_config_path):
    df, report = validate_gn_dataset(base_valid_df, test_config_path)
    assert report.overall_status == "PASS"
    assert report.critical_issue_count == 0
    assert report.warning_issue_count == 0

def test_validator_uniqueness(base_valid_df, test_config_path):
    df = pd.concat([base_valid_df, base_valid_df], ignore_index=True)
    out_df, report = validate_gn_dataset(df, test_config_path)
    assert report.overall_status == "FAIL"
    assert any(i.rule_name == "Uniqueness" for i in report.issues)

def test_validator_referential(base_valid_df, test_config_path):
    df = base_valid_df.copy()
    df.loc[0, "ds_id"] = None
    out_df, report = validate_gn_dataset(df, test_config_path)
    assert report.overall_status == "FAIL"
    assert any(i.rule_name == "Referential" for i in report.issues)

def test_validator_ranges(base_valid_df, test_config_path):
    df = base_valid_df.copy()
    df.loc[0, "gn_area_km2"] = -1.0
    out_df, report = validate_gn_dataset(df, test_config_path)
    assert report.overall_status == "FAIL"
    assert any(i.rule_name == "Range" and i.column == "gn_area_km2" for i in report.issues)
    
    df = base_valid_df.copy()
    df.loc[0, "gn_point_on_surface_lat"] = 0.0 # Outside authoritative Sri Lanka bbox
    out_df, report = validate_gn_dataset(df, test_config_path)
    assert report.overall_status == "FAIL"
    assert any(i.rule_name == "Range" and "gn_point_on_surface_lat/lon" in i.column for i in report.issues)

def test_validator_consistency(base_valid_df, test_config_path):
    df = base_valid_df.copy()
    df.loc[0, "business_density_Accommodation"] = 999.0
    out_df, report = validate_gn_dataset(df, test_config_path)
    assert report.overall_status == "PASS_WITH_WARNINGS"
    assert any(i.rule_name == "Consistency" for i in report.issues)

def test_validator_missing_data(base_valid_df, test_config_path):
    df = base_valid_df.copy()
    df.loc[0, "distance_to_railway_station_m"] = pd.NA
    out_df, report = validate_gn_dataset(df, test_config_path)
    assert report.overall_status == "PASS_WITH_WARNINGS"
    assert any(i.rule_name == "MissingData" for i in report.issues)

def test_validator_category_completeness(base_valid_df, test_config_path):
    df = base_valid_df.drop(columns=["count_Coastal_Asset_within_5km"])
    out_df, report = validate_gn_dataset(df, test_config_path)
    assert report.overall_status == "PASS_WITH_WARNINGS"
    assert any(i.rule_name == "CategoryCompleteness" for i in report.issues)
