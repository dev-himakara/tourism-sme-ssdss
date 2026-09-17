"""
Snapshot policy for the DSS Data Layer.
"""
from datetime import datetime, timezone
import getpass
import hashlib
import json
from pathlib import Path
from typing import Tuple, Dict, Any, List
import pandas as pd

from tourism_ssdss.data.validator import QualityReport, QualityIssue, save_quality_report
from tourism_ssdss.utils.paths import DATA_SNAPSHOTS

class SnapshotAlreadyExistsError(Exception):
    pass

def generate_snapshot_id(pipeline_run_id: str) -> str:
    """
    Generate a snapshot ID.
    Example: run_2026_09_16__20260916T173045Z
    """
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_run_id = "".join(c if c.isalnum() else "_" for c in pipeline_run_id)
    return f"{safe_run_id}__{ts}"

def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(4096), b""):
            h.update(chunk)
    return h.hexdigest()

class SnapshotRepository:
    """
    Note: Every downstream DSS component (feature engineering, scoring, etc. — built later) must 
    be designed to accept a snapshot_id as input, never a raw file path directly.
    """
    def __init__(self, snapshots_root: str | Path = DATA_SNAPSHOTS):
        self.snapshots_root = Path(snapshots_root)
        
    def create_snapshot(
        self,
        df: pd.DataFrame,
        quality_report: QualityReport,
        source_file_path: str | Path,
        schema_config_path: str | Path,
        pipeline_config_path: str | Path | None = None,
        pipeline_config_alignment_status: str = "not_checked",
        pipeline_repository_commit: str | None = None,
        dss_repository_commit: str | None = None,
    ) -> str:
        snapshot_id = generate_snapshot_id(quality_report.pipeline_run_id)
        target_dir = self.snapshots_root / snapshot_id
        
        if target_dir.exists():
            raise SnapshotAlreadyExistsError(f"Snapshot {snapshot_id} already exists.")
            
        target_dir.mkdir(parents=True, exist_ok=True)
        
        # 1. gn_master_dataset.parquet
        parquet_path = target_dir / "gn_master_dataset.parquet"
        try:
            import pyarrow
        except ImportError:
            raise ImportError("pyarrow is required to read/write DSS Parquet snapshots. Install the project dependencies before running the snapshot repository.")
        df.to_parquet(parquet_path, index=False, engine="pyarrow")
        
        # 2. quality_report.json
        report_path = target_dir / "quality_report.json"
        save_quality_report(quality_report, report_path)
        
        # 3. manifest.json
        source_path = Path(source_file_path)
        schema_path = Path(schema_config_path)
        
        try:
            username = getpass.getuser()
        except Exception:
            username = "unknown"
            
        dss_config_path = "config/settings.yaml"
        dss_config_p = Path(dss_config_path)
        
        pipe_conf_p = Path(pipeline_config_path) if pipeline_config_path else None
            
        manifest = {
            "snapshot_id": snapshot_id,
            "pipeline_run_id": quality_report.pipeline_run_id,
            "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "source_file_path": str(source_path),
            "source_file_checksum_sha256": _file_sha256(source_path) if source_path.exists() else "unknown",
            "row_count": len(df),
            "column_count": len(df.columns),
            "schema_config_path": str(schema_path),
            "schema_config_checksum_sha256": _file_sha256(schema_path) if schema_path.exists() else "unknown",
            
            # Configuration Provenance Fields
            "dss_config_path": dss_config_path,
            "dss_config_file_hash": _file_sha256(dss_config_p) if dss_config_p.exists() else None,
            "pipeline_config_path": str(pipe_conf_p) if pipe_conf_p else None,
            "pipeline_config_file_hash": _file_sha256(pipe_conf_p) if pipe_conf_p and pipe_conf_p.exists() else None,
            "pipeline_config_alignment_status": pipeline_config_alignment_status,
            
            # DSS Data-Layer spatial bounds provenance
            "spatial_bounds_source": "config/settings.yaml:sri_lanka_operational_bbox",
            "spatial_bounds_version": "1.0.0",
            "coordinate_reference_system": "EPSG:4326",
            "spatial_validation_boundary_type": "operational_query_and_validation_bbox",
            "spatial_validation_result": quality_report.overall_status,
            "coordinate_validation_timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "dataset_extraction_timestamp": None, # Nullable field
            
            "pipeline_repository_commit": pipeline_repository_commit,
            "dss_repository_commit": dss_repository_commit,
            
            "overall_quality_status": quality_report.overall_status,
            "critical_issue_count": quality_report.critical_issue_count,
            "warning_issue_count": quality_report.warning_issue_count,
            "created_by": username,
            "notes": None
        }
        
        with open(target_dir / "manifest.json", "w") as f:
            json.dump(manifest, f, indent=2)
            
        return snapshot_id
        
    def load_snapshot(self, snapshot_id: str) -> Tuple[pd.DataFrame, Dict[str, Any], QualityReport]:
        target_dir = self.snapshots_root / snapshot_id
        if not target_dir.exists():
            raise FileNotFoundError(f"Snapshot directory not found: {target_dir}")
            
        # load df
        try:
            import pyarrow
        except ImportError:
            raise ImportError("pyarrow is required to read/write DSS Parquet snapshots. Install the project dependencies before running the snapshot repository.")
        df = pd.read_parquet(target_dir / "gn_master_dataset.parquet", engine="pyarrow")
        
        # load manifest
        with open(target_dir / "manifest.json", "r") as f:
            manifest = json.load(f)
            
        # load report
        with open(target_dir / "quality_report.json", "r") as f:
            r_dict = json.load(f)
            
        issues = [
            QualityIssue(
                rule_name=i["rule_name"],
                severity=i["severity"],
                gn_id=i["gn_id"],
                column=i["column"],
                message=i["message"],
                affected_row_count=i["affected_row_count"]
            )
            for i in r_dict.get("issues", [])
        ]
        
        report = QualityReport(
            pipeline_run_id=r_dict["pipeline_run_id"],
            generated_at=datetime.fromisoformat(r_dict["generated_at"].replace("Z", "+00:00")),
            total_rows_checked=r_dict["total_rows_checked"],
            critical_issue_count=r_dict["critical_issue_count"],
            warning_issue_count=r_dict["warning_issue_count"],
            issues=issues,
            overall_status=r_dict["overall_status"]
        )
        
        return df, manifest, report

    def list_snapshots(self) -> List[Dict[str, Any]]:
        manifests = []
        if self.snapshots_root.exists():
            for d in self.snapshots_root.iterdir():
                if d.is_dir() and (d / "manifest.json").exists():
                    with open(d / "manifest.json", "r") as f:
                        manifests.append(json.load(f))
                        
        manifests.sort(key=lambda x: x.get("created_at_utc", ""), reverse=True)
        return manifests

    def get_latest_snapshot_id(self, pipeline_run_id: str | None = None) -> str | None:
        manifests = self.list_snapshots()
        if pipeline_run_id:
            manifests = [m for m in manifests if m.get("pipeline_run_id") == pipeline_run_id]
        if not manifests:
            return None
        return manifests[0]["snapshot_id"]
