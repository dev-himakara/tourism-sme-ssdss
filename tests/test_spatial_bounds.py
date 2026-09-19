import pytest
import pandas as pd
import yaml
from tourism_ssdss.data.spatial_bounds import load_operational_bbox, is_within_operational_bbox, OperationalBBox
from tourism_ssdss.data.validator import validate_gn_dataset
from tourism_ssdss.data.contracts import LoadResult

def test_adapter_returns_authoritative_config():
    bbox = load_operational_bbox()
    assert bbox.min_lat == 5.91
    assert bbox.max_lat == 9.83
    assert bbox.min_lon == 79.52
    assert bbox.max_lon == 81.88

def test_inclusive_limits_accepted():
    bbox = load_operational_bbox()
    # Test edges
    assert is_within_operational_bbox(5.91, 79.52, bbox)
    assert is_within_operational_bbox(9.83, 81.88, bbox)
    assert is_within_operational_bbox(5.91, 81.88, bbox)
    assert is_within_operational_bbox(9.83, 79.52, bbox)

def test_outside_limits_rejected():
    bbox = load_operational_bbox()
    assert not is_within_operational_bbox(5.90, 80.0, bbox)
    assert not is_within_operational_bbox(10.0, 80.0, bbox)
    assert not is_within_operational_bbox(7.0, 79.50, bbox)
    assert not is_within_operational_bbox(7.0, 82.0, bbox)

def test_validator_produces_structured_issue_for_invalid_coords(tmp_path):
    schema = {
        "version": "1.0",
        "columns": {}
    }
    schema_path = tmp_path / "schema.yaml"
    with open(schema_path, "w") as f:
        yaml.dump(schema, f)
        
    rules = {
        "version": "1.0",
        "spatial": {"severity": "CRITICAL"}
    }
    rules_path = tmp_path / "rules.yaml"
    with open(rules_path, "w") as f:
        yaml.dump(rules, f)
        
    df = pd.DataFrame({
        "pipeline_run_id": ["run1"],
        "ds_id": ["ds1"],
        "gn_id": ["gn1"],
        "gn_name": ["Name1"],
        "destination_type": ["Coastal"],
        "gn_area_km2": [10.0],
        "gn_point_on_surface_lat": [1.0], # completely out of range
        "gn_point_on_surface_lon": [1.0], # completely out of range
        "industrial_presence_flag": [False],
        "source_name": ["test"],
        "data_collection_date": [pd.Timestamp("2026-01-01")]
    })
    
    load_res = LoadResult(df=df, source_file_path="dummy.csv", schema_version="1.0")
    out_df, report = validate_gn_dataset(load_res, rules_path, schema_path)
    
    # Original coordinates remain unaltered
    assert out_df.loc[0, "gn_point_on_surface_lat"] == 1.0
    assert out_df.loc[0, "gn_point_on_surface_lon"] == 1.0
    
    # Issue generated
    assert any(i.rule_name == "Range" and "gn_point_on_surface_lat/lon" in i.column for i in report.issues)
