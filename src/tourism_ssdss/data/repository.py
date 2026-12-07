"""
Snapshot policy for the DSS Data Layer.
"""
from dataclasses import asdict
from datetime import datetime, timezone
import getpass
import hashlib
import json
from pathlib import Path
from typing import Tuple, List
from uuid import uuid4
import pandas as pd

from tourism_ssdss.data.contracts import DatabaseCapture, LoadResult, QualityReport, SnapshotManifest, QualityIssue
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


def _artifact_paths(directory: Path, names: list[str]) -> list[Path]:
    if any(not name or name in {".", ".."} or Path(name).name != name for name in names):
        raise ValueError("Snapshot artifact names must be filenames within the snapshot directory.")
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("Snapshot artifact filenames must be distinct.")
    return [directory / name for name in names]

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
        *,
        schema_config_path: str | Path = "configs/data/schema.yaml",
        dss_config_path: str | Path = "config/settings.yaml",
    ) -> SnapshotManifest:
        policy = load_snapshot_policy(snapshot_policy_path)
        dir_struct = policy.get("directory_structure", {})
        dataset_name = dir_struct.get("dataset_filename", "gn_master_dataset.parquet")
        report_name = dir_struct.get("report_filename", "quality_report.json")
        manifest_name = dir_struct.get("manifest_filename", "manifest.json")
        prefix = policy.get("snapshot_id_prefix", "")
        engine = policy.get("parquet_engine", "pyarrow")
        spatial_policy = policy.get("spatial_bounds", {})

        capture = load_result.database_capture
        snapshot_id = generate_snapshot_id(quality_report.pipeline_run_id, prefix)
        if capture is not None:
            if capture.pipeline_run_id != quality_report.pipeline_run_id:
                raise ValueError("Database capture and quality report have different pipeline runs.")
            snapshot_id = f"{snapshot_id}_{uuid4().hex}"
        target_dir, = _artifact_paths(self.snapshots_root, [snapshot_id])

        if target_dir.exists():
            raise SnapshotAlreadyExistsError(f"Snapshot {snapshot_id} already exists.")

        try:
            import pyarrow
        except ImportError:
            raise ImportError(f"{engine} is required to read/write DSS Parquet snapshots.")

        try:
            username = getpass.getuser()
        except Exception:
            username = "unknown"

        dss_config_p = Path(dss_config_path)
        schema_config_p = Path(schema_config_path)
        pipe_conf_p = Path(pipeline_config_path) if pipeline_config_path else None

        manifest = SnapshotManifest(
            snapshot_id=snapshot_id,
            created_at_utc=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            pipeline_run_id=quality_report.pipeline_run_id,
            source_file_path=load_result.source_file_path,
            source_file_checksum_sha256=(
                _file_sha256(Path(load_result.source_file_path)) if capture is None else "unknown"
            ),
            row_count=len(load_result.df),
            column_count=len(load_result.df.columns),
            schema_config_path=str(schema_config_path),
            schema_config_checksum_sha256=_file_sha256(schema_config_p),
            schema_version=load_result.schema_version,
            rule_set_version=quality_report.rule_set_version,
            dss_config_path=str(dss_config_path),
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
            dataset_extraction_timestamp=capture.extracted_at_utc if capture is not None else None,
            pipeline_repository_commit=pipeline_repository_commit,
            dss_repository_commit=dss_repository_commit,
            overall_quality_status=quality_report.overall_status,
            critical_issue_count=quality_report.critical_issue_count,
            warning_issue_count=quality_report.warning_issue_count,
            created_by=username,
            source_table=capture.source_table if capture is not None else None,
            source_ds_id=capture.ds_id if capture is not None else None,
        )

        frames = {dataset_name: load_result.df}
        if capture is not None:
            for table, frame in capture.supporting_tables.items():
                filename = f"{table}.parquet"
                if filename in frames:
                    raise ValueError(f"Duplicate snapshot artifact filename '{filename}'.")
                frames[filename] = frame
        staging = self.snapshots_root / f".snapshot-{uuid4().hex}"
        files = _artifact_paths(staging, [*frames, report_name, manifest_name])
        staging.mkdir(parents=True)
        try:
            for filename, frame in frames.items():
                frame.to_parquet(staging / filename, index=False, engine=engine)
            save_quality_report(quality_report, staging / report_name)
            manifest.artifact_row_counts = {name: len(frame) for name, frame in frames.items()}
            manifest.artifact_checksums_sha256 = {p.name: _file_sha256(p) for p in files[:-1]}
            with (staging / manifest_name).open("w", encoding="utf-8") as stream:
                json.dump(asdict(manifest), stream, indent=2)
            try:
                staging.rename(target_dir)
            except OSError as exc:
                if target_dir.exists():
                    raise SnapshotAlreadyExistsError(f"Snapshot {snapshot_id} already exists.") from exc
                raise
        finally:
            if staging.exists():
                for file in files:
                    file.unlink(missing_ok=True)
                staging.rmdir()

        return manifest

    def _read_verified_manifest(self, snapshot_id: str, manifest_name: str) -> tuple[Path, SnapshotManifest]:
        target_dir, = _artifact_paths(self.snapshots_root, [snapshot_id])
        if snapshot_id.startswith(".snapshot-"):
            raise FileNotFoundError(f"Snapshot '{snapshot_id}' has not been published.")
        if not target_dir.exists():
            raise FileNotFoundError(f"Snapshot directory not found: {target_dir}")
        with (target_dir / manifest_name).open(encoding="utf-8") as stream:
            manifest = SnapshotManifest(**json.load(stream))
        for artifact in _artifact_paths(target_dir, list(manifest.artifact_checksums_sha256)):
            if _file_sha256(artifact) != manifest.artifact_checksums_sha256[artifact.name]:
                raise ValueError(f"Snapshot '{snapshot_id}' failed checksum verification for '{artifact.name}'.")
        return target_dir, manifest

    def load_snapshot_evidence(self, snapshot_id: str) -> DatabaseCapture:
        """Read supporting Parquet records from a verified database snapshot."""
        policy = load_snapshot_policy()
        directory = policy.get("directory_structure", {})
        target_dir, manifest = self._read_verified_manifest(snapshot_id, directory.get("manifest_filename", "manifest.json"))
        if manifest.snapshot_id != snapshot_id:
            raise ValueError(f"Snapshot directory '{snapshot_id}' does not match its manifest.")
        if not (manifest.source_table and manifest.source_ds_id and manifest.dataset_extraction_timestamp):
            raise ValueError(f"Snapshot '{snapshot_id}' has no captured database evidence.")

        dataset_name = directory.get("dataset_filename", "gn_master_dataset.parquet")
        engine = policy.get("parquet_engine", "pyarrow")
        tables = {
            Path(name).stem: pd.read_parquet(target_dir / name, engine=engine)
            for name in manifest.artifact_checksums_sha256
            if name != dataset_name and name.endswith(".parquet")
        }
        return DatabaseCapture(
            manifest.source_table, manifest.source_ds_id, manifest.pipeline_run_id,
            manifest.dataset_extraction_timestamp, tables,
        )

    def load_snapshot(self, snapshot_id: str, snapshot_policy_path: str | Path = None) -> Tuple[pd.DataFrame, SnapshotManifest, QualityReport]:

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
        target_dir, manifest = self._read_verified_manifest(snapshot_id, manifest_name)

        df = pd.read_parquet(target_dir / dataset_name, engine=engine)
        with open(target_dir / report_name, "r", encoding="utf-8") as f:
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
                if d.is_dir() and not d.name.startswith(".snapshot-") and (d / manifest_name).exists():
                    with open(d / manifest_name, "r", encoding="utf-8") as f:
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
