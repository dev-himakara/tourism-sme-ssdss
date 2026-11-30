"""Adapter converting completed DSS workflow outputs into a typed TSVO export payload."""
from dataclasses import dataclass
from datetime import datetime
import math
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from tourism_ssdss.features.contracts import ReadinessStatus


class ExportError(ValueError):
    """Raised when evaluation outputs cannot be exported to a valid TSVO results graph."""


@dataclass(frozen=True)
class EvaluationExportContext:
    run_id: str
    run_timestamp: datetime
    dataset_version_id: str
    business_category: str
    rule_set_iri: Optional[str]
    scenario_id: str
    scenario_version: str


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
    )
