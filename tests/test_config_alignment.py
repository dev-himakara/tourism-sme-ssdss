import pytest
import yaml
import os
import sys
import subprocess
from pathlib import Path
from tourism_ssdss.data.config_alignment import (
    verify_pipeline_config_alignment,
    assert_no_spatial_drift,
    ConfigurationDriftError
)

def create_mock_config(path: Path, min_lat, max_lat, min_lon, max_lon):
    data = {
        "sri_lanka_operational_bbox": {
            "min_lat": min_lat,
            "max_lat": max_lat,
            "min_lon": min_lon,
            "max_lon": max_lon
        }
    }
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(data, f)

def run_alignment_cli(dss_path: Path, pipe_path: Path) -> subprocess.CompletedProcess:
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "verify_pipeline_config_alignment.py"
    cmd = [
        sys.executable,
        str(script_path),
        "--dss-config", str(dss_path),
        "--pipeline-config", str(pipe_path)
    ]
    return subprocess.run(cmd, capture_output=True, text=True)

# ----------------------------------------------------------------------
# Core Equivalence Tests
# ----------------------------------------------------------------------

def test_matching_configs(tmp_path):
    dss_path = tmp_path / "dss_config.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)
    create_mock_config(pipe_path, 5.91, 9.83, 79.52, 81.88)
    
    dss_mtime_before = os.path.getmtime(dss_path)
    pipe_mtime_before = os.path.getmtime(pipe_path)
    
    res = verify_pipeline_config_alignment(dss_path, pipe_path)
    assert res.is_matched
    assert "Configurations match" in res.message
    
    # Confirm neither file is modified
    assert os.path.getmtime(dss_path) == dss_mtime_before
    assert os.path.getmtime(pipe_path) == pipe_mtime_before

def test_mismatch_in_one_coordinate(tmp_path):
    dss_path = tmp_path / "dss_config.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)
    create_mock_config(pipe_path, 5.91, 9.83, 79.52, 81.89) # Mismatch in max_lon
    
    res = verify_pipeline_config_alignment(dss_path, pipe_path)
    assert not res.is_matched
    assert "Configurations differ" in res.message
    assert "max_lon" in res.message

def test_missing_bbox(tmp_path):
    dss_path = tmp_path / "dss_config.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)
    
    # Pipeline missing bbox
    with open(pipe_path, "w", encoding="utf-8") as f:
        yaml.dump({"other_key": "value"}, f)
        
    with pytest.raises(KeyError, match="Missing 'sri_lanka_operational_bbox'"):
        verify_pipeline_config_alignment(dss_path, pipe_path)

def test_pipeline_config_not_exist(tmp_path):
    dss_path = tmp_path / "dss_config.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)
    
    with pytest.raises(FileNotFoundError, match="Pipeline configuration file not found"):
        verify_pipeline_config_alignment(dss_path, pipe_path)

def test_dss_config_not_exist(tmp_path):
    dss_path = tmp_path / "non_existent_dss.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    
    create_mock_config(pipe_path, 5.91, 9.83, 79.52, 81.88)
    
    with pytest.raises(FileNotFoundError, match="DSS configuration file not found"):
        verify_pipeline_config_alignment(dss_path, pipe_path)

def test_malformed_non_numeric_bbox(tmp_path):
    dss_path = tmp_path / "dss_config.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)
    
    # Non-numeric string value in bbox
    with open(pipe_path, "w", encoding="utf-8") as f:
        yaml.dump({
            "sri_lanka_operational_bbox": {
                "min_lat": "invalid_number",
                "max_lat": 9.83,
                "min_lon": 79.52,
                "max_lon": 81.88
            }
        }, f)
        
    with pytest.raises(ValueError, match="Malformed or non-numeric value"):
        verify_pipeline_config_alignment(dss_path, pipe_path)

# ----------------------------------------------------------------------
# CLI Exit Code Verifications
# ----------------------------------------------------------------------

def test_cli_exit_zero_exclusively_on_valid_match(tmp_path):
    dss_path = tmp_path / "dss_config.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)
    create_mock_config(pipe_path, 5.91, 9.83, 79.52, 81.88)

    res = run_alignment_cli(dss_path, pipe_path)
    assert res.returncode == 0
    assert "SUCCESS: Configurations match." in res.stdout

def test_cli_exit_nonzero_on_mismatch(tmp_path):
    dss_path = tmp_path / "dss_config.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)
    create_mock_config(pipe_path, 5.91, 9.83, 79.52, 82.00)

    res = run_alignment_cli(dss_path, pipe_path)
    assert res.returncode != 0
    assert "FAILURE: Configuration mismatch found." in res.stderr

def test_cli_exit_nonzero_on_missing_files(tmp_path):
    dss_path = tmp_path / "missing_dss.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    create_mock_config(pipe_path, 5.91, 9.83, 79.52, 81.88)

    # Missing DSS file
    res = run_alignment_cli(dss_path, pipe_path)
    assert res.returncode != 0
    assert "ERROR:" in res.stderr

    # Missing pipeline file
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)
    missing_pipe = tmp_path / "missing_pipe.yaml"
    res2 = run_alignment_cli(dss_path, missing_pipe)
    assert res2.returncode != 0
    assert "ERROR:" in res2.stderr

def test_cli_exit_nonzero_on_invalid_yaml(tmp_path):
    dss_path = tmp_path / "dss_config.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)

    # Malformed YAML syntax
    with open(pipe_path, "w", encoding="utf-8") as f:
        f.write("sri_lanka_operational_bbox: [unclosed list")

    res = run_alignment_cli(dss_path, pipe_path)
    assert res.returncode != 0
    assert "ERROR:" in res.stderr

def test_cli_exit_nonzero_on_missing_bbox(tmp_path):
    dss_path = tmp_path / "dss_config.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)

    with open(pipe_path, "w", encoding="utf-8") as f:
        yaml.dump({"version": "1.0"}, f)

    res = run_alignment_cli(dss_path, pipe_path)
    assert res.returncode != 0
    assert "ERROR:" in res.stderr
    assert "sri_lanka_operational_bbox" in res.stderr

def test_cli_exit_nonzero_on_malformed_or_non_numeric_bbox(tmp_path):
    dss_path = tmp_path / "dss_config.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)

    # Non-numeric string value
    with open(pipe_path, "w", encoding="utf-8") as f:
        yaml.dump({
            "sri_lanka_operational_bbox": {
                "min_lat": "not_a_number",
                "max_lat": 9.83,
                "min_lon": 79.52,
                "max_lon": 81.88
            }
        }, f)

    res = run_alignment_cli(dss_path, pipe_path)
    assert res.returncode != 0
    assert "ERROR:" in res.stderr

    # Non-dict / scalar bbox
    with open(pipe_path, "w", encoding="utf-8") as f:
        yaml.dump({
            "sri_lanka_operational_bbox": "invalid_scalar"
        }, f)

    res2 = run_alignment_cli(dss_path, pipe_path)
    assert res2.returncode != 0
    assert "ERROR:" in res2.stderr

# ----------------------------------------------------------------------
# Drift Check Enforce Tests (assert_no_spatial_drift)
# ----------------------------------------------------------------------

def test_assert_no_spatial_drift_matches(tmp_path):
    dss_path = tmp_path / "dss_config.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)
    create_mock_config(pipe_path, 5.91, 9.83, 79.52, 81.88)

    # Should not raise
    assert_no_spatial_drift(pipeline_config_path=pipe_path, dss_config_path=dss_path)

def test_assert_no_spatial_drift_deliberate_desync_raises(tmp_path):
    dss_path = tmp_path / "dss_config.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    # DSS has 81.88 max_lon, Pipeline has 82.05 max_lon (deliberate desync)
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)
    create_mock_config(pipe_path, 5.91, 9.83, 79.52, 82.05)

    with pytest.raises(ConfigurationDriftError) as exc_info:
        assert_no_spatial_drift(pipeline_config_path=pipe_path, dss_config_path=dss_path)

    assert "Spatial bounding box drift detected" in str(exc_info.value)
    assert "max_lon: DSS=81.88 vs Pipeline=82.05" in str(exc_info.value)

def test_run_assessment_fails_on_desync_cli(tmp_path):
    dss_path = tmp_path / "dss_config.yaml"
    pipe_path = tmp_path / "pipe_config.yaml"
    create_mock_config(dss_path, 5.91, 9.83, 79.52, 81.88)
    create_mock_config(pipe_path, 5.91, 9.83, 79.52, 82.50) # Desync

    run_assessment_script = Path(__file__).resolve().parent.parent / "scripts" / "run_assessment.py"
    cmd = [
        sys.executable,
        str(run_assessment_script),
        "--dss-config", str(dss_path),
        "--pipeline-config", str(pipe_path)
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 2
    assert "DRIFT ERROR: Spatial bounding box drift detected!" in res.stderr
    assert "max_lon: DSS=81.88 vs Pipeline=82.5" in res.stderr
