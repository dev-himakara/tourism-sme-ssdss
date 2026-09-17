"""
Data validator for the DSS Data Layer.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import List, Tuple, Dict, Any
import pandas as pd
import numpy as np

from tourism_ssdss.data.schema import load_feature_schema, get_gn_master_schema
from tourism_ssdss.data.spatial_bounds import load_operational_bbox, is_within_operational_bbox

@dataclass
class QualityIssue:
    rule_name: str
    severity: str  # "CRITICAL" or "WARNING"
    gn_id: str | None  # None if dataset-level issue
    column: str | None
    message: str
    affected_row_count: int

@dataclass
class QualityReport:
    pipeline_run_id: str
    generated_at: datetime
    total_rows_checked: int
    critical_issue_count: int
    warning_issue_count: int
    issues: List[QualityIssue]
    overall_status: str  # "PASS", "PASS_WITH_WARNINGS", "FAIL"

def check_uniqueness(df: pd.DataFrame) -> List[QualityIssue]:
    issues = []
    dups = df[df.duplicated(subset=["pipeline_run_id", "gn_id"], keep=False)]
    if not dups.empty:
        for gn_id in dups["gn_id"].unique():
            issues.append(QualityIssue(
                rule_name="Uniqueness",
                severity="CRITICAL",
                gn_id=gn_id,
                column="gn_id",
                message="Duplicate gn_id within pipeline_run_id",
                affected_row_count=len(dups[dups["gn_id"] == gn_id])
            ))
    return issues

def check_referential(df: pd.DataFrame) -> List[QualityIssue]:
    issues = []
    missing_ds = df[df["ds_id"].isna() | (df["ds_id"] == "")]
    for _, row in missing_ds.iterrows():
        issues.append(QualityIssue("Referential", "CRITICAL", row["gn_id"], "ds_id", "Missing parent ds_id", 1))
    return issues

def check_ranges(df: pd.DataFrame, config: Dict[str, Any]) -> List[QualityIssue]:
    issues = []
    
    # gn_area_km2 > 0
    invalid_area = df[~(df["gn_area_km2"] > 0) & df["gn_area_km2"].notna()]
    for _, row in invalid_area.iterrows():
        issues.append(QualityIssue("Range", "CRITICAL", row["gn_id"], "gn_area_km2", "Area must be > 0", 1))
        
    for col in df.columns:
        if col.startswith("distance_to_") or col.startswith("count_") or col.startswith("business_count_") or col.startswith("business_density_"):
            if pd.api.types.is_numeric_dtype(df[col]):
                invalid = df[(df[col] < 0) & df[col].notna()]
                for _, row in invalid.iterrows():
                    issues.append(QualityIssue("Range", "CRITICAL", row["gn_id"], col, "Must be >= 0", 1))
                    
    # lat / lon range using authoritative operational bbox
    bbox = load_operational_bbox()
    
    invalid_lat_lon = df[
        df["gn_point_on_surface_lat"].notna() & df["gn_point_on_surface_lon"].notna() &
        ~df.apply(lambda row: is_within_operational_bbox(row["gn_point_on_surface_lat"], row["gn_point_on_surface_lon"], bbox), axis=1)
    ]
    
    for _, row in invalid_lat_lon.iterrows():
        lat = row["gn_point_on_surface_lat"]
        lon = row["gn_point_on_surface_lon"]
        # Generate a structured data-quality issue preserving original coordinates
        msg = f"Coordinate ({lat}, {lon}) outside operational bbox [{bbox.min_lat}, {bbox.min_lon}] to [{bbox.max_lat}, {bbox.max_lon}]"
        # We flag the row generically under the lat/lon columns
        issues.append(QualityIssue("Range", "CRITICAL", row["gn_id"], "gn_point_on_surface_lat/lon", msg, 1))
        
    today = pd.Timestamp(datetime.now().date())
    invalid_date = df[df["data_collection_date"] > today]
    for _, row in invalid_date.iterrows():
        issues.append(QualityIssue("Range", "CRITICAL", row["gn_id"], "data_collection_date", "Date in future", 1))
        
    return issues

def check_consistency(df: pd.DataFrame, config: Dict[str, Any]) -> List[QualityIssue]:
    issues = []
    tol = config.get("density_consistency_tolerance", 0.01)
    
    for cat in config.get("business_categories", []):
        density_col = f"business_density_{cat}"
        count_col = f"business_count_{cat}"
        if density_col in df.columns and count_col in df.columns and "gn_area_km2" in df.columns:
            valid_rows = df[df[density_col].notna() & df[count_col].notna() & (df["gn_area_km2"] > 0)]
            expected = valid_rows[count_col] / valid_rows["gn_area_km2"]
            diff = np.abs(valid_rows[density_col] - expected) / np.maximum(expected, 1e-9)
            violators = valid_rows[diff > tol]
            for _, row in violators.iterrows():
                issues.append(QualityIssue("Consistency", "WARNING", row["gn_id"], density_col, "Density deviates from count/area", 1))
                
    for poi in config.get("poi_groups", []):
        c2 = f"count_{poi}_within_2km"
        c5 = f"count_{poi}_within_5km"
        if c2 in df.columns and c5 in df.columns:
            violators = df[(df[c2].notna()) & (df[c5].notna()) & (df[c2] > df[c5])]
            for _, row in violators.iterrows():
                issues.append(QualityIssue("Consistency", "WARNING", row["gn_id"], c2, "2km count > 5km count", 1))
                
    return issues

def check_missing_data(df: pd.DataFrame, schema_config_path: str) -> List[QualityIssue]:
    issues = []
    expected_schema = get_gn_master_schema(schema_config_path)
    optional_cols = {"distance_to_railway_station_m", "ds_population_density", "ds_poverty_headcount_index", "data_quality_flag"}
    
    for col in df.columns:
        if col in expected_schema or col in optional_cols:
            nulls = df[df[col].isna()]
            if not nulls.empty:
                severity = "WARNING" if col in optional_cols or col.startswith("distance_to_nearest_") else "CRITICAL"
                pct = len(nulls) / len(df) * 100
                issues.append(QualityIssue("MissingData", severity, None, col, f"{pct:.1f}% missing values", len(nulls)))
                for _, row in nulls.iterrows():
                    issues.append(QualityIssue("MissingData", severity, row["gn_id"], col, "Null value", 1))
                    
    return issues

def check_geometry_sanity(df: pd.DataFrame) -> List[QualityIssue]:
    """
    # TODO noting this check is deferred to the geometry-processing module 
    # and is out of scope here.
    """
    return []

def check_category_completeness(df: pd.DataFrame, config: Dict[str, Any]) -> List[QualityIssue]:
    issues = []
    expected_cols = set()
    for cat in config.get("business_categories", []):
        expected_cols.add(f"business_count_{cat}")
        expected_cols.add(f"business_density_{cat}")
    for poi in config.get("poi_groups", []):
        expected_cols.add(f"distance_to_nearest_{poi}_m")
        expected_cols.add(f"count_{poi}_within_2km")
        expected_cols.add(f"count_{poi}_within_5km")
        
    actual_cols = set(df.columns)
    missing = expected_cols - actual_cols
    for col in missing:
        issues.append(QualityIssue("CategoryCompleteness", "WARNING", None, col, "Expected column missing", len(df)))
        
    return issues

def validate_gn_dataset(df: pd.DataFrame, schema_config_path: str | Path) -> Tuple[pd.DataFrame, QualityReport]:
    """Run all validation rules above."""
    df = df.copy()
    config = load_feature_schema(str(schema_config_path))
    
    issues = []
    issues.extend(check_uniqueness(df))
    issues.extend(check_referential(df))
    issues.extend(check_ranges(df, config))
    issues.extend(check_consistency(df, config))
    issues.extend(check_missing_data(df, str(schema_config_path)))
    issues.extend(check_geometry_sanity(df))
    issues.extend(check_category_completeness(df, config))
    
    df["data_quality_flag"] = "High"
    critical_gn_ids = {i.gn_id for i in issues if i.severity == "CRITICAL" and i.gn_id is not None}
    warning_gn_ids = {i.gn_id for i in issues if i.severity == "WARNING" and i.gn_id is not None}
    
    df.loc[df["gn_id"].isin(warning_gn_ids), "data_quality_flag"] = "Moderate"
    df.loc[df["gn_id"].isin(critical_gn_ids), "data_quality_flag"] = "Low"
    
    critical_count = sum(1 for i in issues if i.severity == "CRITICAL")
    warning_count = sum(1 for i in issues if i.severity == "WARNING")
    
    if critical_count > 0:
        overall_status = "FAIL"
    elif warning_count > 0:
        overall_status = "PASS_WITH_WARNINGS"
    else:
        overall_status = "PASS"
        
    run_id = df["pipeline_run_id"].iloc[0] if not df.empty else "UNKNOWN"
    
    report = QualityReport(
        pipeline_run_id=str(run_id),
        generated_at=datetime.now(timezone.utc),
        total_rows_checked=len(df),
        critical_issue_count=critical_count,
        warning_issue_count=warning_count,
        issues=issues,
        overall_status=overall_status
    )
    
    return df, report

def save_quality_report(report: QualityReport, output_path: str | Path) -> None:
    """Serialize the QualityReport to JSON."""
    out_dict = {
        "pipeline_run_id": report.pipeline_run_id,
        "generated_at": report.generated_at.isoformat().replace("+00:00", "Z"),
        "total_rows_checked": report.total_rows_checked,
        "critical_issue_count": report.critical_issue_count,
        "warning_issue_count": report.warning_issue_count,
        "overall_status": report.overall_status,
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
