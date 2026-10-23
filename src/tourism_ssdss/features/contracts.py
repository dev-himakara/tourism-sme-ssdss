"""
Domain contracts for Eligibility Gate and Normalisation stages.
"""
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any
from datetime import datetime
import pandas as pd

@dataclass(frozen=True)
class GateRule:
    rule_id: str
    field: str
    operator: str
    threshold: Any
    severity: str
    message: str
    config_version: str

@dataclass(frozen=True)
class GateResult:
    gn_id: str
    ds_id: str
    passed: bool
    failed_rules: List[Dict[str, Any]]  # {rule_id, field, actual_value, threshold, operator, message}
    gate_config_version: str
    evaluated_at: datetime

@dataclass
class GateReport:
    total_gns: int
    count_passed: int
    count_failed: int
    results: List[GateResult]
    gate_config_id: str
    gate_config_version: str
    snapshot_id: str
    rule_set_id: str
    rule_set_version: str
    feature_definition_version: str
    generation_timestamp: datetime

@dataclass(frozen=True)
class NormalisationSpec:
    feature_id: str
    direction: str  # 'benefit' or 'cost'
    method: str     # 'min_max', 'z_score', 'rank'
    version: str
    method_params: Optional[Dict[str, Any]] = None

@dataclass(frozen=True)
class NormalisationBenchmark:
    feature_id: str
    column_name: str
    method: str
    benchmark_values: Dict[str, float]  # e.g., {'min': x, 'max': y} or {'mean': x, 'std': y}
    eligible_gn_count: int
    computed_at: datetime
    constant_feature: bool = False
    constant_feature_policy: Optional[str] = None
    active_for_aggregation: bool = True
    neutral_value: Optional[float] = None
    warning_message: Optional[str] = None

@dataclass
class NormalisedFeatureSet:
    normalised_df: pd.DataFrame
    benchmarks: List[NormalisationBenchmark]
    gate_report_ref: str
    normalisation_artifact_id: str
    normalisation_config_version: str
    snapshot_id: str
    business_category: str
    rule_set_id: str
    rule_set_version: str
    feature_definition_version: str
    generation_timestamp: datetime
