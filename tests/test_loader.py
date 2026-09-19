import pytest
import pandas as pd
from pathlib import Path
import yaml
from datetime import datetime

from tourism_ssdss.data.loader import load_gn_master_dataset, SchemaValidationError

@pytest.fixture
def mock_schema_path(tmp_path):
    schema = {
        "version": "1.0.0",
        "columns": {
            "pipeline_run_id": {"dtype": "string", "required": True},
            "gn_id": {"dtype": "string", "required": True},
            "gn_area_km2": {"dtype": "float64", "required": True},
            "data_collection_date": {"dtype": "datetime64[ns]", "required": True},
            "optional_col": {"dtype": "string", "required": False}
        }
    }
    path = tmp_path / "schema.yaml"
    with open(path, "w") as f:
        yaml.dump(schema, f)
    return path

def test_loader_valid(tmp_path, mock_schema_path):
    df = pd.DataFrame({
        "pipeline_run_id": ["run1"],
        "gn_id": ["gn1"],
        "gn_area_km2": [10.5],
        "data_collection_date": ["2026-01-01T00:00:00"]
    })
    csv_path = tmp_path / "test.csv"
    df.to_csv(csv_path, index=False)
    
    res = load_gn_master_dataset(csv_path, mock_schema_path)
    assert res.schema_version == "1.0.0"
    assert res.source_file_path == str(csv_path)
    
    # Check types
    assert pd.api.types.is_string_dtype(res.df["gn_id"])
    assert pd.api.types.is_float_dtype(res.df["gn_area_km2"])
    assert pd.api.types.is_datetime64_any_dtype(res.df["data_collection_date"])
    
    # Check optional col was added
    assert "optional_col" in res.df.columns
    assert res.df["optional_col"].isna().all()

def test_loader_missing_required(tmp_path, mock_schema_path):
    df = pd.DataFrame({
        "pipeline_run_id": ["run1"],
        # Missing gn_id
        "gn_area_km2": [10.5],
        "data_collection_date": ["2026-01-01T00:00:00"]
    })
    csv_path = tmp_path / "test.csv"
    df.to_csv(csv_path, index=False)
    
    with pytest.raises(SchemaValidationError, match="Missing required columns"):
        load_gn_master_dataset(csv_path, mock_schema_path)
