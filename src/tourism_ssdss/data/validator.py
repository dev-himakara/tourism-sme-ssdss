"""
Data validator for the DSS Data Layer.
"""
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Tuple, Dict, Any
import pandas as pd
import numpy as np

from tourism_ssdss.data.contracts import LoadResult, QualityIssue, QualityReport
from tourism_ssdss.data.config import load_validation_rules, load_schema_config
from tourism_ssdss.data.spatial_bounds import load_operational_bbox, is_within_operational_bbox

def check_uniqueness(df: pd.DataFrame, rules: Dict[str, Any]) -> List[QualityIssue]:
    issues = []
    for rule in rules.get("uniqueness", []):
        cols = rule.get("columns", [])
        if all(c in df.columns for c in cols):
            dups = df[df.duplicated(subset=cols, keep=False)]
            if not dups.empty:
                for gn_id in dups["gn_id"].unique():
                    issues.append(QualityIssue(
                        rule_name="Uniqueness",
                        severity=rule.get("severity", "CRITICAL"),
                        gn_id=gn_id,
                        column=",".join(cols),
                        message=rule.get("message", "Duplicate found"),
                        affected_row_count=len(dups[dups["gn_id"] == gn_id])
                    ))
    return issues

def check_referential(df: pd.DataFrame, rules: Dict[str, Any]) -> List[QualityIssue]:
    issues = []
    for rule in rules.get("referential", []):
        cols = rule.get("columns", [])
        for col in cols:
            if col in df.columns:
                missing = df[df[col].isna() | (df[col] == "")]
                for _, row in missing.iterrows():
                    issues.append(QualityIssue(
                        rule_name="Referential",
                        severity=rule.get("severity", "CRITICAL"),
                        gn_id=row["gn_id"],
                        column=col,
                        message=rule.get("message", f"Missing parent {col}"),
                        affected_row_count=1
                    ))
    return issues

def check_ranges(df: pd.DataFrame, rules: Dict[str, Any]) -> List[QualityIssue]:
    issues = []
    range_config = rules.get("range_checks", {})
    
    pos_ex = range_config.get("positive_exclusive", {})
    for col in pos_ex.get("columns", []):
        if col in df.columns:
            invalid = df[~(df[col] > 0) & df[col].notna()]
            for _, row in invalid.iterrows():
                issues.append(QualityIssue("Range", pos_ex.get("severity", "CRITICAL"), row["gn_id"], col, pos_ex.get("message", "Must be > 0"), 1))
                
    non_neg = range_config.get("non_negative_prefixes", {})
    prefixes = tuple(non_neg.get("prefixes", []))
    for col in df.columns:
        if col.startswith(prefixes) and pd.api.types.is_numeric_dtype(df[col]):
            invalid = df[(df[col] < 0) & df[col].notna()]
            for _, row in invalid.iterrows():
                issues.append(QualityIssue("Range", non_neg.get("severity", "CRITICAL"), row["gn_id"], col, non_neg.get("message", "Must be >= 0"), 1))
                
    # lat / lon range using authoritative operational bbox
    spatial_rules = rules.get("spatial", {})
    bbox_path = spatial_rules.get("operational_bbox_config")
    bbox = load_operational_bbox(bbox_path)
    
    if "gn_point_on_surface_lat" in df.columns and "gn_point_on_surface_lon" in df.columns:
        invalid_lat_lon = df[
            df["gn_point_on_surface_lat"].notna() & df["gn_point_on_surface_lon"].notna() &
            ~df.apply(lambda row: is_within_operational_bbox(row["gn_point_on_surface_lat"], row["gn_point_on_surface_lon"], bbox), axis=1)
        ]
        
        for _, row in invalid_lat_lon.iterrows():
            lat = row["gn_point_on_surface_lat"]
            lon = row["gn_point_on_surface_lon"]
            msg = f"Coordinate ({lat}, {lon}) outside operational bbox [{bbox.min_lat}, {bbox.min_lon}] to [{bbox.max_lat}, {bbox.max_lon}]"
            issues.append(QualityIssue("Range", spatial_rules.get("severity", "CRITICAL"), row["gn_id"], "gn_point_on_surface_lat/lon", msg, 1))
            
    dates = range_config.get("date_not_in_future", {})
    now = pd.Timestamp.now()
    for col in dates.get("columns", []):
        if col in df.columns:
            compare_now = pd.Timestamp.now(tz=df[col].dt.tz) if getattr(df[col].dt, "tz", None) is not None else now
            invalid_date = df[df[col] > compare_now]
            for _, row in invalid_date.iterrows():
                issues.append(QualityIssue("Range", dates.get("severity", "CRITICAL"), row["gn_id"], col, dates.get("message", "Date in future"), 1))
                
    return issues

def check_consistency(df: pd.DataFrame, rules: Dict[str, Any]) -> List[QualityIssue]:
    issues = []
    config = rules.get("consistency", {})
    tol = config.get("density_tolerance", 0.01)
    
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

def check_missing_data(df: pd.DataFrame, rules: Dict[str, Any], schema: Dict[str, Any]) -> List[QualityIssue]:
    issues = []
    missing_rules = rules.get("missing_data", {}).get("severities", {})
    cols_config = schema.get("columns", {})
    
    for col in df.columns:
        if col in cols_config:
            nulls = df[df[col].isna()]
            if not nulls.empty:
                is_optional = not cols_config[col].get("required", True)
                
                if is_optional:
                    severity = missing_rules.get("optional_columns", "WARNING")
                elif col.startswith(missing_rules.get("prefix_match", "NONE")):
                    severity = missing_rules.get("prefix_severity", "WARNING")
                else:
                    severity = missing_rules.get("default_severity", "CRITICAL")
                    
                pct = len(nulls) / len(df) * 100
                issues.append(QualityIssue("MissingData", severity, None, col, f"{pct:.1f}% missing values", len(nulls)))
                for _, row in nulls.iterrows():
                    issues.append(QualityIssue("MissingData", severity, row["gn_id"], col, "Null value", 1))
                    
    return issues

def check_geometry_sanity(df: pd.DataFrame) -> List[QualityIssue]:
    return []

def check_category_completeness(df: pd.DataFrame, rules: Dict[str, Any]) -> List[QualityIssue]:
    issues = []
    config = rules.get("consistency", {})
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

def validate_gn_dataset(load_result: LoadResult, validation_rules_path: str | Path = None, schema_config_path: str | Path = None) -> Tuple[pd.DataFrame, QualityReport]:
    """Run all validation rules using the provided LoadResult and configs."""
    df = load_result.df.copy()
    rules = load_validation_rules(validation_rules_path)
    schema = load_schema_config(schema_config_path)
    rules_version = rules.get("version", "unknown")
    
    issues = []
    issues.extend(check_uniqueness(df, rules))
    issues.extend(check_referential(df, rules))
    issues.extend(check_ranges(df, rules))
    issues.extend(check_consistency(df, rules))
    issues.extend(check_missing_data(df, rules, schema))
    issues.extend(check_geometry_sanity(df))
    issues.extend(check_category_completeness(df, rules))
    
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
        overall_status=overall_status,
        rule_set_version=rules_version
    )
    
    return df, report
