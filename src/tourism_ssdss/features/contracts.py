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
    direction: Optional[str] = None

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
    direction_overrides: Dict[str, str] = field(default_factory=dict)


class ReadinessStatus:
    """Canonical evidence-readiness outcomes (distinct from site eligibility)."""
    READY_FOR_SCORING = "READY_FOR_SCORING"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    INVALID_INPUT = "INVALID_INPUT"


@dataclass(frozen=True)
class CoveragePolicy:
    coverage_field: str
    adequate_values: tuple[str, ...]
    insufficient_values: tuple[str, ...]
    missing_coverage_behavior: str = "insufficient_evidence"
    unrecognized_coverage_behavior: str = "insufficient_evidence"


@dataclass(frozen=True)
class ReadinessCheckRule:
    rule_id: str
    input_key: str
    stage: str  # "pre_derivation" or "post_derivation"
    required: bool
    check_type: str
    expected_unit: Optional[str] = None
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    requires_coverage: bool = False
    coverage_field: Optional[str] = None


@dataclass(frozen=True)
class ReadinessPolicy:
    policy_id: str
    version: str
    proposed_business_category: str
    status: str
    coverage_policy: Optional[CoveragePolicy]
    checks: tuple[ReadinessCheckRule, ...]
    source_path: Optional[str] = None


@dataclass(frozen=True)
class ReadinessReason:
    reason_code: str
    status: str  # ReadinessStatus.INVALID_INPUT or ReadinessStatus.INSUFFICIENT_EVIDENCE
    input_key: str
    stage: str
    message: str


@dataclass(frozen=True)
class GNReadinessResult:
    gn_id: str
    ds_id: str
    status: str
    reason_codes: tuple[str, ...]
    affected_inputs: tuple[str, ...]
    reasons: tuple[ReadinessReason, ...]
    warnings: tuple[str, ...]
    policy_id: str
    policy_version: str
    evaluated_at: datetime


@dataclass
class ReadinessReport:
    total_gns: int
    count_ready: int
    count_insufficient_evidence: int
    count_invalid_input: int
    results: List[GNReadinessResult]
    policy_id: str
    policy_version: str
    proposed_business_category: str
    snapshot_id: str
    generation_timestamp: datetime

    @property
    def ready_gn_ids(self) -> List[str]:
        return [r.gn_id for r in self.results if r.status == ReadinessStatus.READY_FOR_SCORING]

    @property
    def withheld_results(self) -> List[GNReadinessResult]:
        return [r for r in self.results if r.status != ReadinessStatus.READY_FOR_SCORING]
