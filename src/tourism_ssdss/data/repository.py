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

from tourism_ssdss.data.contracts import LoadResult, QualityReport, SnapshotManifest, QualityIssue
from tourism_ssdss.data.config import load_snapshot_policy
from tourism_ssdss.utils.paths import DATA_SNAPSHOTS

class SnapshotAlreadyExistsError(Exception):
    pass

def generate_snapshot_id(pipeline_run_id: str, prefix: str = "") -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_run_id = "".join(c if c.isalnum() else "_" for c in pipeline_run_id)
    base = f"{safe_run_id}__{ts}"
    return f"{prefix}{base}" if prefix else base

def _file_sha256(path: Path) -> str:
    if not path.exists():
        return "unknown"
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(4096), b""):
            h.update(chunk)
    return h.hexdigest()

def save_quality_report(report: QualityReport, output_path: str | Path) -> None:
    """Serialize the QualityReport to JSON."""
    out_dict = {
        "pipeline_run_id": report.pipeline_run_id,
        "generated_at": report.generated_at.isoformat().replace("+00:00", "Z"),
        "total_rows_checked": report.total_rows_checked,
        "critical_issue_count": report.critical_issue_count,
        "warning_issue_count": report.warning_issue_count,
        "overall_status": report.overall_status,
        "rule_set_version": report.rule_set_version,
        "issues": [
            {
                "rule_name": i.rule_name,
                "severity": i.severity,
                "gn_id": i.gn_id,
                "column": i.column,
                "message": i.message,
                "affected_row_count": i.affected_row_count
            } for i in report.issues
        ]
    }
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out_dict, f, indent=2)

class SnapshotRepository:
    def __init__(self, snapshots_root: str | Path = DATA_SNAPSHOTS):
        self.snapshots_root = Path(snapshots_root)
        
    def create_snapshot(
        self,
        load_result: LoadResult,
        quality_report: QualityReport,
        snapshot_policy_path: str | Path = None,
        pipeline_config_path: str | Path | None = None,
        pipeline_config_alignment_status: str = "not_checked",
        pipeline_repository_commit: str | None = None,
        dss_repository_commit: str | None = None,
    ) -> SnapshotManifest:
        policy = load_snapshot_policy(snapshot_policy_path)
        dir_struct = policy.get("directory_structure", {})
        dataset_name = dir_struct.get("dataset_filename", "gn_master_dataset.parquet")
        report_name = dir_struct.get("report_filename", "quality_report.json")
        manifest_name = dir_struct.get("manifest_filename", "manifest.json")
        prefix = policy.get("snapshot_id_prefix", "")
        engine = policy.get("parquet_engine", "pyarrow")
        spatial_policy = policy.get("spatial_bounds", {})
        
        snapshot_id = generate_snapshot_id(quality_report.pipeline_run_id, prefix)
        target_dir = self.snapshots_root / snapshot_id
        
        if target_dir.exists():
            raise SnapshotAlreadyExistsError(f"Snapshot {snapshot_id} already exists.")
            
        target_dir.mkdir(parents=True, exist_ok=True)
        
        parquet_path = target_dir / dataset_name
        try:
            import pyarrow
        except ImportError:
            raise ImportError(f"{engine} is required to read/write DSS Parquet snapshots.")
        load_result.df.to_parquet(parquet_path, index=False, engine=engine)
        
        report_path = target_dir / report_name
        save_quality_report(quality_report, report_path)
        
        source_path = Path(load_result.source_file_path)
        
        try:
            username = getpass.getuser()
        except Exception:
            username = "unknown"
            
        dss_config_path = "config/settings.yaml"
        dss_config_p = Path(dss_config_path)
        pipe_conf_p = Path(pipeline_config_path) if pipeline_config_path else None
        
        # We don't have schema config path explicitly passed anymore, but we can compute checksums if needed.
        # Since schema path is no longer passed explicitly, we could look it up or remove it.
        # The prompt says: "SnapshotManifest: snapshot_id, creation timestamp, source file checksum, schema version, rule-set version, quality status, file paths."
        
        manifest = SnapshotManifest(
            snapshot_id=snapshot_id,
            created_at_utc=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            pipeline_run_id=quality_report.pipeline_run_id,
            source_file_path=str(source_path),
            source_file_checksum_sha256=_file_sha256(source_path),
            row_count=len(load_result.df),
            column_count=len(load_result.df.columns),
            schema_config_path="configs/data/schema.yaml",
            schema_config_checksum_sha256=_file_sha256(Path("configs/data/schema.yaml")),
            schema_version=load_result.schema_version,
            rule_set_version=quality_report.rule_set_version,
            dss_config_path=dss_config_path,
            dss_config_file_hash=_file_sha256(dss_config_p) if dss_config_p.exists() else None,
            pipeline_config_path=str(pipe_conf_p) if pipe_conf_p else None,
            pipeline_config_file_hash=_file_sha256(pipe_conf_p) if pipe_conf_p and pipe_conf_p.exists() else None,
            pipeline_config_alignment_status=pipeline_config_alignment_status,
            spatial_bounds_source=spatial_policy.get("source"),
            spatial_bounds_version=spatial_policy.get("version"),
            coordinate_reference_system=spatial_policy.get("coordinate_reference_system"),
            spatial_validation_boundary_type=spatial_policy.get("boundary_type"),
            spatial_validation_result=quality_report.overall_status,
            coordinate_validation_timestamp=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            dataset_extraction_timestamp=None,
            pipeline_repository_commit=pipeline_repository_commit,
            dss_repository_commit=dss_repository_commit,
            overall_quality_status=quality_report.overall_status,
            critical_issue_count=quality_report.critical_issue_count,
            warning_issue_count=quality_report.warning_issue_count,
            created_by=username,
            notes=None
        )
        
        import dataclasses
        with open(target_dir / manifest_name, "w") as f:
            json.dump(dataclasses.asdict(manifest), f, indent=2)
            
        return manifest
        
    def load_snapshot(self, snapshot_id: str, snapshot_policy_path: str | Path = None) -> Tuple[pd.DataFrame, SnapshotManifest, QualityReport]:
        target_dir = self.snapshots_root / snapshot_id
        if not target_dir.exists():
            raise FileNotFoundError(f"Snapshot directory not found: {target_dir}")
            
        policy = load_snapshot_policy(snapshot_policy_path)
        dir_struct = policy.get("directory_structure", {})
        dataset_name = dir_struct.get("dataset_filename", "gn_master_dataset.parquet")
        report_name = dir_struct.get("report_filename", "quality_report.json")
        manifest_name = dir_struct.get("manifest_filename", "manifest.json")
        engine = policy.get("parquet_engine", "pyarrow")

        try:
            import pyarrow
        except ImportError:
            raise ImportError(f"{engine} is required to read/write DSS Parquet snapshots.")
        df = pd.read_parquet(target_dir / dataset_name, engine=engine)
        
        with open(target_dir / manifest_name, "r") as f:
            m_dict = json.load(f)
            manifest = SnapshotManifest(**m_dict)
            
        with open(target_dir / report_name, "r") as f:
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
            overall_status=r_dict["overall_status"],
            rule_set_version=r_dict.get("rule_set_version", "unknown")
        )
        
        return df, manifest, report

    def list_snapshots(self, snapshot_policy_path: str | Path = None) -> List[SnapshotManifest]:
        manifests = []
        policy = load_snapshot_policy(snapshot_policy_path)
        manifest_name = policy.get("directory_structure", {}).get("manifest_filename", "manifest.json")
        
        if self.snapshots_root.exists():
            for d in self.snapshots_root.iterdir():
                if d.is_dir() and (d / manifest_name).exists():
                    with open(d / manifest_name, "r") as f:
                        m_dict = json.load(f)
                        manifests.append(SnapshotManifest(**m_dict))
                        
        manifests.sort(key=lambda x: x.created_at_utc, reverse=True)
        return manifests

    def get_latest_snapshot_id(self, pipeline_run_id: str | None = None) -> str | None:
        manifests = self.list_snapshots()
        if pipeline_run_id:
            manifests = [m for m in manifests if m.pipeline_run_id == pipeline_run_id]
        if not manifests:
            return None
        return manifests[0].snapshot_id
