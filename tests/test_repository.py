import pytest
import pandas as pd
from datetime import datetime, timezone
from tourism_ssdss.data.repository import SnapshotRepository, SnapshotAlreadyExistsError, generate_snapshot_id
from tourism_ssdss.data.validator import QualityReport

def test_snapshot_lifecycle(tmp_path):
    repo = SnapshotRepository(tmp_path)
    
    df = pd.DataFrame({"test": [1, 2]})
    report = QualityReport(
        pipeline_run_id="test_run",
        generated_at=datetime.now(timezone.utc),
        total_rows_checked=2,
        critical_issue_count=0,
        warning_issue_count=0,
        issues=[],
        overall_status="PASS"
    )
    
    src_file = tmp_path / "src.csv"
    src_file.write_text("dummy")
    schema_file = tmp_path / "schema.yaml"
    schema_file.write_text("dummy")
    
    sid = repo.create_snapshot(df, report, src_file, schema_file)
    
    import tourism_ssdss.data.repository as repo_mod
    original_gen = repo_mod.generate_snapshot_id
    repo_mod.generate_snapshot_id = lambda x: sid
    try:
        with pytest.raises(SnapshotAlreadyExistsError):
            repo.create_snapshot(df, report, src_file, schema_file)
    finally:
        repo_mod.generate_snapshot_id = original_gen
        
    loaded_df, manifest, loaded_report = repo.load_snapshot(sid)
    assert len(loaded_df) == 2
    assert manifest["pipeline_run_id"] == "test_run"
    assert loaded_report.overall_status == "PASS"
    
    snapshots = repo.list_snapshots()
    assert len(snapshots) == 1
    assert snapshots[0]["snapshot_id"] == sid
    
    assert repo.get_latest_snapshot_id("test_run") == sid

def test_parquet_roundtrip_types(tmp_path):
    repo = SnapshotRepository(tmp_path)
    
    import numpy as np
    df = pd.DataFrame({
        "pipeline_run_id": pd.Series(["run1", "run2"], dtype="string"),
        "business_count_Accommodation": pd.Series([5, pd.NA], dtype="Int64"),
        "distance_to_nearest_Coastal_Asset_m": pd.Series([50.0, np.nan], dtype="float64"),
        "industrial_presence_flag": pd.Series([True, False], dtype="bool"),
        "data_collection_date": pd.Series([datetime(2026, 1, 1), datetime(2026, 1, 2)], dtype="datetime64[ns]")
    })
    
    report = QualityReport(
        pipeline_run_id="run1",
        generated_at=datetime.now(timezone.utc),
        total_rows_checked=2,
        critical_issue_count=0,
        warning_issue_count=0,
        issues=[],
        overall_status="PASS"
    )
    
    src_file = tmp_path / "src.csv"
    src_file.write_text("dummy")
    schema_file = tmp_path / "schema.yaml"
    schema_file.write_text("dummy")
    
    sid = repo.create_snapshot(df, report, src_file, schema_file)
    loaded_df, _, _ = repo.load_snapshot(sid)
    
    pd.testing.assert_frame_equal(df, loaded_df)
