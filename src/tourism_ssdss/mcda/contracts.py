from dataclasses import dataclass, field
from typing import List, Dict, Optional
from datetime import datetime
import pandas as pd

@dataclass(frozen=True)
class CriterionConfig:
    feature_id: str
    weight: float

@dataclass(frozen=True)
class ScenarioSpec:
    scenario_id: str
    version: str
    display_name: str
    description: str
    proposed_business_category: str
    status: str
    aggregation_method: str
    criteria: List[CriterionConfig]
    weight_source: str
    rationale: str
    evidence_references: Optional[List[str]] = None
    config_digest: Optional[str] = None
    normalisation_directions: Dict[str, str] = field(default_factory=dict)

@dataclass(frozen=True)
class ResolvedWeightSet:
    scenario_id: str
    scenario_version: str
    aggregation_method: str
    configured_weights: Dict[str, float]
    selected_criteria: List[str]
    positive_weight_active_criteria: List[str]
    effective_weights: Dict[str, float]
    inactive_exclusions: Dict[str, str]
    zero_weight_criteria: List[str]
    configured_weight_total: float
    active_weight_total: float
    weight_resolution_policy: str
    normalisation_ref: str

@dataclass
class AggregationResult:
    suitability_scores: pd.DataFrame
    contributions: pd.DataFrame
    resolved_weights: ResolvedWeightSet
    scenario_id: str
    scenario_version: str
    scenario_status: str
    scenario_digest: Optional[str]
    normalisation_ref: str
    snapshot_id: str
    generation_timestamp: datetime
