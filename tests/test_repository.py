import pytest
import pandas as pd
import json
import yaml
from pathlib import Path
from datetime import datetime, timezone

from tourism_ssdss.data.repository import SnapshotRepository, SnapshotAlreadyExistsError
from tourism_ssdss.data.contracts import LoadResult, QualityReport, QualityIssue

@pytest.fixture
def mock_policy_path(tmp_path):
    policy = {
        "version": "1.0.0",
        "directory_structure": {
            "dataset_filename": "dataset.parquet",
            "report_filename": "report.json",
            "manifest_filename": "manifest.json"
        },
        "parquet_engine": "pyarrow",
        "snapshot_id_prefix": "test_"
    }
    path = tmp_path / "snapshot_policy.yaml"
    with open(path, "w") as f:
        yaml.dump(policy, f)
    return path

def test_snapshot_lifecycle(tmp_path, mock_policy_path):
    repo = SnapshotRepository(tmp_path)
    
    df = pd.DataFrame({
        "pipeline_run_id": ["run1", "run2"],
        "gn_id": ["gn1", "gn2"]
    })
    
    load_res = LoadResult(df=df, source_file_path="source.csv", schema_version="1.0")
    
    report = QualityReport(
        pipeline_run_id="test_run",
        generated_at=datetime.now(timezone.utc),
        total_rows_checked=2,
        critical_issue_count=0,
        warning_issue_count=0,
        issues=[],
        overall_status="PASS",
        rule_set_version="1.0"
    )
    
    # Create snapshot
    manifest = repo.create_snapshot(load_res, report, snapshot_policy_path=mock_policy_path)
    sid = manifest.snapshot_id
    
    assert sid.startswith("test_test_run__")
    
    # Load snapshot
    loaded_df, loaded_manifest, loaded_report = repo.load_snapshot(sid, snapshot_policy_path=mock_policy_path)
    
    assert len(loaded_df) == 2
    assert loaded_manifest.pipeline_run_id == "test_run"
    assert loaded_report.overall_status == "PASS"
    
    # List snapshots
    snapshots = repo.list_snapshots(snapshot_policy_path=mock_policy_path)
    assert len(snapshots) == 1
    assert snapshots[0].snapshot_id == sid
    
    assert repo.get_latest_snapshot_id("test_run") == sid

def test_parquet_roundtrip_types(tmp_path, mock_policy_path):
    repo = SnapshotRepository(tmp_path)
    
    import numpy as np
    df = pd.DataFrame({
        "pipeline_run_id": pd.Series(["run1", "run2"], dtype="string"),
        "business_count_Accommodation": pd.Series([5, pd.NA], dtype="Int64"),
        "distance_to_nearest_Coastal_Asset_m": pd.Series([50.0, np.nan], dtype="float64"),
        "industrial_presence_flag": pd.Series([True, False], dtype="bool"),
        "data_collection_date": pd.Series([datetime(2026, 1, 1), datetime(2026, 1, 2)], dtype="datetime64[ns]")
    })
    
    load_res = LoadResult(df=df, source_file_path="source.csv", schema_version="1.0")
    report = QualityReport(
        pipeline_run_id="run1",
        generated_at=datetime.now(timezone.utc),
        total_rows_checked=2,
        critical_issue_count=0,
        warning_issue_count=0,
        issues=[],
        overall_status="PASS",
        rule_set_version="1.0"
    )
    
    manifest = repo.create_snapshot(load_res, report, snapshot_policy_path=mock_policy_path)
    loaded_df, _, _ = repo.load_snapshot(manifest.snapshot_id, snapshot_policy_path=mock_policy_path)
    
    pd.testing.assert_frame_equal(df, loaded_df)
