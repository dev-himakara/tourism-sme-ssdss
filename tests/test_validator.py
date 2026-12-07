import pytest
import pandas as pd
import yaml
from datetime import datetime, timezone
from tourism_ssdss.data import validator
from tourism_ssdss.data.validator import validate_gn_dataset
from tourism_ssdss.data.contracts import LoadResult

@pytest.fixture
def test_config_paths(tmp_path):
    schema = {
        "version": "1.0.0",
        "columns": {
            "pipeline_run_id": {"required": True},
            "gn_id": {"required": True},
            "gn_area_km2": {"required": True},
            "ds_id": {"required": True},
            "distance_to_railway_station_m": {"required": False},
            "count_Coastal_Asset_within_5km": {"required": True}
        }
    }
    schema_path = tmp_path / "schema.yaml"
    with open(schema_path, "w") as f:
        yaml.dump(schema, f)
        
    rules = {
        "version": "1.0.0",
        "uniqueness": [{"columns": ["pipeline_run_id", "gn_id"], "severity": "CRITICAL"}],
        "referential": [{"columns": ["ds_id"], "severity": "CRITICAL"}],
        "range_checks": {
            "positive_exclusive": {"columns": ["gn_area_km2"], "severity": "CRITICAL"},
            "date_not_in_future": {"columns": ["data_collection_date"], "severity": "CRITICAL"},
            "non_negative_prefixes": {"prefixes": ["business_density_"], "severity": "CRITICAL"}
        },
        "consistency": {
            "density_tolerance": 0.01,
            "business_categories": ["Accommodation"],
            "poi_groups": ["Coastal_Asset"]
        },
        "missing_data": {
            "severities": {
                "optional_columns": "WARNING",
                "default_severity": "CRITICAL"
            }
        },
        "spatial": {
            "severity": "CRITICAL"
        }
    }
    rules_path = tmp_path / "rules.yaml"
    with open(rules_path, "w") as f:
        yaml.dump(rules, f)
        
    return str(rules_path), str(schema_path)

@pytest.fixture
def base_load_result():
    df = pd.DataFrame({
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
    return LoadResult(df=df, source_file_path="dummy.csv", schema_version="1.0.0")

def test_validator_pass(base_load_result, test_config_paths):
    rules_path, schema_path = test_config_paths
    df, report = validate_gn_dataset(base_load_result, rules_path, schema_path)
    assert report.overall_status == "PASS"
    assert report.critical_issue_count == 0
    assert report.warning_issue_count == 0

def test_validator_uniqueness(base_load_result, test_config_paths):
    rules_path, schema_path = test_config_paths
    df = pd.concat([base_load_result.df, base_load_result.df], ignore_index=True)
    base_load_result.df = df
    out_df, report = validate_gn_dataset(base_load_result, rules_path, schema_path)
    assert report.overall_status == "FAIL"
    assert any(i.rule_name == "Uniqueness" for i in report.issues)

def test_validator_referential(base_load_result, test_config_paths):
    rules_path, schema_path = test_config_paths
    base_load_result.df.loc[0, "ds_id"] = None
    out_df, report = validate_gn_dataset(base_load_result, rules_path, schema_path)
    assert report.overall_status == "FAIL"
    assert any(i.rule_name == "Referential" for i in report.issues)

def test_validator_ranges(base_load_result, test_config_paths):
    rules_path, schema_path = test_config_paths
    base_load_result.df.loc[0, "gn_area_km2"] = -1.0
    out_df, report = validate_gn_dataset(base_load_result, rules_path, schema_path)
    assert report.overall_status == "FAIL"
    assert any(i.rule_name == "Range" and i.column == "gn_area_km2" for i in report.issues)
    
    # Reset and test spatial
    base_load_result.df.loc[0, "gn_area_km2"] = 10.0
    base_load_result.df.loc[0, "gn_point_on_surface_lat"] = 0.0 # Outside bounding box
    out_df, report = validate_gn_dataset(base_load_result, rules_path, schema_path)
    assert report.overall_status == "FAIL"
    assert any(i.rule_name == "Range" and "gn_point_on_surface_lat/lon" in i.column for i in report.issues)

def test_validator_compares_naive_utc_dates_to_the_utc_clock(base_load_result, test_config_paths, monkeypatch):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            assert tz is timezone.utc
            return datetime(2026, 12, 7, 15, 6, tzinfo=tz)

    monkeypatch.setattr(validator, "datetime", FixedClock)
    rules_path, schema_path = test_config_paths
    base_load_result.df.loc[0, "data_collection_date"] = pd.Timestamp("2026-12-07T16:14:45")
    _, report = validate_gn_dataset(base_load_result, rules_path, schema_path)
    assert report.overall_status == "FAIL"
    assert any(issue.column == "data_collection_date" for issue in report.issues)

def test_validator_consistency(base_load_result, test_config_paths):
    rules_path, schema_path = test_config_paths
    base_load_result.df.loc[0, "business_density_Accommodation"] = 999.0
    out_df, report = validate_gn_dataset(base_load_result, rules_path, schema_path)
    assert report.overall_status == "PASS_WITH_WARNINGS"
    assert any(i.rule_name == "Consistency" for i in report.issues)

def test_validator_missing_data(base_load_result, test_config_paths):
    rules_path, schema_path = test_config_paths
    base_load_result.df.loc[0, "distance_to_railway_station_m"] = pd.NA
    out_df, report = validate_gn_dataset(base_load_result, rules_path, schema_path)
    assert report.overall_status == "PASS_WITH_WARNINGS"
    assert any(i.rule_name == "MissingData" for i in report.issues)

def test_validator_category_completeness(base_load_result, test_config_paths):
    rules_path, schema_path = test_config_paths
    base_load_result.df = base_load_result.df.drop(columns=["count_Coastal_Asset_within_5km"])
    out_df, report = validate_gn_dataset(base_load_result, rules_path, schema_path)
    assert report.overall_status == "PASS_WITH_WARNINGS"
    assert any(i.rule_name == "CategoryCompleteness" for i in report.issues)
