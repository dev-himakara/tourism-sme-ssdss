"""Adapter converting completed DSS workflow outputs into a typed TSVO export payload."""
from dataclasses import dataclass
from datetime import datetime
import math
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from tourism_ssdss.features.contracts import ReadinessStatus
from tourism_ssdss.export.assessment_evidence import ComponentAssessmentEvidence


class ExportError(ValueError):
    """Raised when evaluation outputs cannot be exported to a valid TSVO results graph."""


@dataclass(frozen=True)
class SpatialObservationInput:
    """Raw numeric input observation traced as used by an active scoring criterion."""
    gn_id: str
    input_key: str
    numeric_value: float
    criterion_id: Optional[str] = None


@dataclass(frozen=True)
class CompetitionRelationshipInput:
    """Category-level competition or complementarity link from the resolved RuleSet."""
    relationship_kind: str  # "direct_competition" or "complementary"
    focal_category: str
    related_category: str
    relationship_iri: Optional[str] = None


@dataclass(frozen=True)
class EvaluationExportContext:
    run_id: str
    run_timestamp: datetime
    dataset_version_id: str
    business_category: str
    rule_set_iri: Optional[str]
    scenario_id: str
    scenario_version: str
    rule_set_id: Optional[str] = None
    rule_set_version: Optional[str] = None
    spatial_observations: Tuple[SpatialObservationInput, ...] = ()
    competition_relationships: Tuple[CompetitionRelationshipInput, ...] = ()
    component_evidence: Optional[ComponentAssessmentEvidence] = None


@dataclass(frozen=True)
class ScoredGNRecord:
    gn_id: str
    suitability_score: float
    rank: Optional[int]


@dataclass(frozen=True)
class ReadinessIssueRecord:
    reason_code: str
    affected_input_key: Optional[str]


@dataclass(frozen=True)
class ReadinessOutcomeRecord:
    gn_id: str
    status_code: str
    issues: Tuple[ReadinessIssueRecord, ...]


@dataclass(frozen=True)
class TSVOResultsPayload:
    run_id: str
    run_timestamp: datetime
    dataset_version_id: str
    business_category: str
    rule_set_iri: str
    scenario_id: str
    scenario_version: str
    readiness_policy_id: str
    readiness_policy_version: str
    scored_records: Tuple[ScoredGNRecord, ...]
    readiness_outcomes: Tuple[ReadinessOutcomeRecord, ...]
    rule_set_id: Optional[str] = None
    rule_set_version: Optional[str] = None
    spatial_observations: Tuple[SpatialObservationInput, ...] = ()
    competition_relationships: Tuple[CompetitionRelationshipInput, ...] = ()
    component_evidence: Optional[ComponentAssessmentEvidence] = None


def _require_non_empty(value: Optional[str], field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ExportError(f"Missing required export identifier '{field_name}'.")
    return value.strip()


def build_export_payload(
    processing_result: Any,
    context: Optional[EvaluationExportContext] = None,
) -> TSVOResultsPayload:
    """Adapt completed ProcessingResult and execution context into TSVOResultsPayload."""
    readiness_report = getattr(processing_result, "readiness_report", None)
    if readiness_report is None:
        raise ExportError("Cannot export TSVO results: ReadinessReport is missing from ProcessingResult.")

    ctx = context or getattr(processing_result, "export_context", None)
    if ctx is None:
        raise ExportError("Cannot export TSVO results: EvaluationExportContext is missing.")

    run_id = _require_non_empty(ctx.run_id, "run_id")
    dataset_version_id = _require_non_empty(ctx.dataset_version_id, "dataset_version_id")
    business_category = _require_non_empty(ctx.business_category, "business_category")
    rule_set_iri = _require_non_empty(ctx.rule_set_iri, "rule_set_iri")
    scenario_id = _require_non_empty(ctx.scenario_id, "scenario_id")
    scenario_version = _require_non_empty(ctx.scenario_version, "scenario_version")
    policy_id = _require_non_empty(readiness_report.policy_id, "readiness_policy_id")
    policy_version = _require_non_empty(readiness_report.policy_version, "readiness_policy_version")

    seen_readiness_gns = set()
    ready_gn_ids = set()
    withheld_gn_ids = set()
    readiness_outcomes: List[ReadinessOutcomeRecord] = []

    for res in readiness_report.results:
        gn_id = _require_non_empty(res.gn_id, "gn_id")
        if gn_id in seen_readiness_gns:
            raise ExportError(f"Duplicate GN '{gn_id}' found in ReadinessReport.")
        seen_readiness_gns.add(gn_id)

        if res.status == ReadinessStatus.READY_FOR_SCORING:
            ready_gn_ids.add(gn_id)
        else:
            withheld_gn_ids.add(gn_id)

        issues = tuple(
            ReadinessIssueRecord(
                reason_code=_require_non_empty(reason.reason_code, "reason_code"),
                affected_input_key=reason.input_key.strip() if isinstance(reason.input_key, str) and reason.input_key.strip() else None,
            )
            for reason in res.reasons
        )
        readiness_outcomes.append(
            ReadinessOutcomeRecord(
                gn_id=gn_id,
                status_code=_require_non_empty(res.status, "readiness_status"),
                issues=issues,
            )
        )

    rank_map: Dict[str, Optional[int]] = {}
    assessment_output = getattr(processing_result, "assessment_output", None)
    if assessment_output is not None and not assessment_output.empty and "rank" in assessment_output.columns:
        for _, row in assessment_output.iterrows():
            r_val = row["rank"]
            rank_map[str(row["gn_id"])] = None if pd.isna(r_val) else int(r_val)

    aggregation = getattr(processing_result, "aggregation_result", None)
    scored_records: List[ScoredGNRecord] = []

    if aggregation is None:
        if ready_gn_ids:
            raise ExportError("AggregationResult is missing despite READY_FOR_SCORING GN cases.")
    else:
        scores_df = aggregation.suitability_scores
        seen_scored_gns = set()
        for _, row in scores_df.iterrows():
            gn_id = _require_non_empty(str(row["gn_id"]), "scored.gn_id")
            if gn_id in seen_scored_gns:
                raise ExportError(f"Duplicate scored GN '{gn_id}' in AggregationResult.")
            seen_scored_gns.add(gn_id)
            if gn_id in withheld_gn_ids:
                raise ExportError(f"GN '{gn_id}' appears as both withheld and scored.")
            if gn_id not in ready_gn_ids:
                raise ExportError(f"Scored GN '{gn_id}' is absent from READY_FOR_SCORING readiness results.")

            raw_score = row["suitability_score"]
            if pd.isna(raw_score):
                raise ExportError(f"Missing suitability score for scored GN '{gn_id}'.")
            score_val = float(raw_score)
            if not math.isfinite(score_val):
                raise ExportError(f"Non-finite suitability score '{score_val}' for GN '{gn_id}'.")

            scored_records.append(
                ScoredGNRecord(
                    gn_id=gn_id,
                    suitability_score=score_val,
                    rank=rank_map.get(gn_id),
                )
            )

        missing_ready = ready_gn_ids - seen_scored_gns
        if missing_ready:
            raise ExportError(
                f"READY_FOR_SCORING GNs missing from AggregationResult: {sorted(missing_ready)}"
            )

    # Validate traced spatial observations (only for READY_FOR_SCORING GNs; no NaN/Inf/conflicts)
    validated_observations: List[SpatialObservationInput] = []
    seen_obs: Dict[Tuple[str, str], float] = {}
    for obs in getattr(ctx, "spatial_observations", ()) or ():
        obs_gn = _require_non_empty(obs.gn_id, "spatial_observation.gn_id")
        obs_key = _require_non_empty(obs.input_key, "spatial_observation.input_key")
        if obs_gn in withheld_gn_ids or obs_gn not in ready_gn_ids:
            raise ExportError(
                f"Cannot link spatial observation '{obs_key}' for non-ready/withheld GN '{obs_gn}' as scoring evidence."
            )
        if obs.numeric_value is None or pd.isna(obs.numeric_value):
            raise ExportError(f"Missing numeric value for spatial observation '{obs_key}' on GN '{obs_gn}'.")
        num_val = float(obs.numeric_value)
        if not math.isfinite(num_val):
            raise ExportError(
                f"Non-finite numeric value '{num_val}' for spatial observation '{obs_key}' on GN '{obs_gn}'."
            )
        obs_identity = (obs_gn, obs_key)
        if obs_identity in seen_obs:
            if seen_obs[obs_identity] != num_val:
                raise ExportError(
                    f"Conflicting values for spatial observation '{obs_key}' on GN '{obs_gn}': "
                    f"{seen_obs[obs_identity]} vs {num_val}."
                )
            continue
        seen_obs[obs_identity] = num_val
        validated_observations.append(
            SpatialObservationInput(
                gn_id=obs_gn,
                input_key=obs_key,
                numeric_value=num_val,
                criterion_id=obs.criterion_id.strip() if isinstance(obs.criterion_id, str) and obs.criterion_id.strip() else None,
            )
        )

    # Validate and deduplicate competition relationships
    raw_rels = getattr(ctx, "competition_relationships", ()) or ()
    rule_set_id = ctx.rule_set_id.strip() if isinstance(ctx.rule_set_id, str) and ctx.rule_set_id.strip() else None
    rule_set_version = ctx.rule_set_version.strip() if isinstance(ctx.rule_set_version, str) and ctx.rule_set_version.strip() else None
    validated_rels: List[CompetitionRelationshipInput] = []
    seen_rels = set()
    for rel in raw_rels:
        kind = _require_non_empty(rel.relationship_kind, "competition_relationship.relationship_kind")
        if kind not in ("direct_competition", "complementary"):
            raise ExportError(f"Unsupported competition relationship kind '{kind}'.")
        focal = _require_non_empty(rel.focal_category, "competition_relationship.focal_category")
        related = _require_non_empty(rel.related_category, "competition_relationship.related_category")
        rel_iri = rel.relationship_iri.strip() if isinstance(rel.relationship_iri, str) and rel.relationship_iri.strip() else None
        if rel_iri is None and (rule_set_id is None or rule_set_version is None):
            raise ExportError(
                "Projected CompetitionRelationship records require non-empty rule_set_id and rule_set_version."
            )
        rel_key = (kind, focal, related, rel_iri)
        if rel_key in seen_rels:
            continue
        seen_rels.add(rel_key)
        validated_rels.append(
            CompetitionRelationshipInput(
                relationship_kind=kind,
                focal_category=focal,
                related_category=related,
                relationship_iri=rel_iri,
            )
        )

    component_evidence = getattr(ctx, "component_evidence", None)
    if component_evidence is not None:
        assessment_ids = [case.gn_id for case in component_evidence.assessments]
        if len(assessment_ids) != len(ready_gn_ids) or set(assessment_ids) != ready_gn_ids:
            raise ExportError("Component assessments must match the scored GN cohort.")

    return TSVOResultsPayload(
        run_id=run_id,
        run_timestamp=ctx.run_timestamp,
        dataset_version_id=dataset_version_id,
        business_category=business_category,
        rule_set_iri=rule_set_iri,
        scenario_id=scenario_id,
        scenario_version=scenario_version,
        readiness_policy_id=policy_id,
        readiness_policy_version=policy_version,
        scored_records=tuple(scored_records),
        readiness_outcomes=tuple(readiness_outcomes),
        rule_set_id=rule_set_id,
        rule_set_version=rule_set_version,
        spatial_observations=tuple(validated_observations),
        competition_relationships=tuple(validated_rels),
        component_evidence=component_evidence,
    )
