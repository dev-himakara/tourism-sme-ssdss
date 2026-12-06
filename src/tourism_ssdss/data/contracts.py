"""
Explicit data contracts for the DSS Data Layer.
These dataclasses decouple components, passing typed structures instead of raw objects.
"""
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Any
import pandas as pd

@dataclass(frozen=True)
class DatabaseCapture:
    """Provenance and supporting rows fetched with the GN master."""
    source_table: str
    ds_id: str
    pipeline_run_id: str
    extracted_at_utc: str
    supporting_tables: dict[str, pd.DataFrame]


@dataclass
class LoadResult:
    """Contract emitted by the loader and consumed by the validator and repository."""
    df: pd.DataFrame
    source_file_path: str
    schema_version: str
    database_capture: DatabaseCapture | None = None

@dataclass
class QualityIssue:
    rule_name: str
    severity: str  # "CRITICAL" or "WARNING"
    gn_id: Optional[str]
    column: Optional[str]
    message: str
    affected_row_count: int

@dataclass
class QualityReport:
    """Contract emitted by the validator and consumed by the repository."""
    pipeline_run_id: str
    generated_at: datetime
    total_rows_checked: int
    critical_issue_count: int
    warning_issue_count: int
    issues: List[QualityIssue]
    overall_status: str  # "PASS", "PASS_WITH_WARNINGS", "FAIL"
    rule_set_version: str

@dataclass
class SnapshotManifest:
    """Contract emitted by the repository."""
    snapshot_id: str
    created_at_utc: str
    pipeline_run_id: str
    source_file_path: str
    source_file_checksum_sha256: str
    row_count: int
    column_count: int
    schema_config_path: str
    schema_config_checksum_sha256: str
    schema_version: str
    rule_set_version: str
    
    # Provenance fields
    dss_config_path: Optional[str] = None
    dss_config_file_hash: Optional[str] = None
    pipeline_config_path: Optional[str] = None
    pipeline_config_file_hash: Optional[str] = None
    pipeline_config_alignment_status: str = "not_checked"
    
    spatial_bounds_source: Optional[str] = None
    spatial_bounds_version: Optional[str] = None
    coordinate_reference_system: Optional[str] = None
    spatial_validation_boundary_type: Optional[str] = None
    spatial_validation_result: Optional[str] = None
    coordinate_validation_timestamp: Optional[str] = None
    dataset_extraction_timestamp: Optional[str] = None
    
    pipeline_repository_commit: Optional[str] = None
    dss_repository_commit: Optional[str] = None
    
    overall_quality_status: str = "UNKNOWN"
    critical_issue_count: int = 0
    warning_issue_count: int = 0
    created_by: str = "unknown"
    notes: Optional[str] = None
    source_table: Optional[str] = None
    source_ds_id: Optional[str] = None
    artifact_checksums_sha256: dict[str, str] = field(default_factory=dict)
    artifact_row_counts: dict[str, int] = field(default_factory=dict)
