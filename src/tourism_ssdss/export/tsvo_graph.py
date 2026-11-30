"""Deterministic RDF graph builder mapping TSVOResultsPayload to TSVO/tsvo-results IRIs."""
from datetime import timezone
from decimal import Decimal
import hashlib
import re
from typing import List, Tuple

from tourism_ssdss.export.adapter import ExportError, TSVOResultsPayload

RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
RDFS_NS = "http://www.w3.org/2000/01/rdf-schema#"
XSD_NS = "http://www.w3.org/2001/XMLSchema#"
TSVO_NS = "https://www.ruh.ac.lk/ontology/tsvo#"
DEC_NS = "https://www.ruh.ac.lk/ontology/tsvo-decision-knowledge#"
RES_NS = "https://www.ruh.ac.lk/ontology/tsvo-results#"
DATA_NS = "https://www.ruh.ac.lk/ontology/tsvo-results-data#"

CANONICAL_CATEGORY_IRIS = {
    "accommodation": f"{TSVO_NS}Accommodation",
}


def _safe_id(raw: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", raw.strip())


def _eval_discriminator(payload: TSVOResultsPayload) -> str:
    """Stable short digest separating distinct evaluations that share a run_id."""
    key = "|".join([
        payload.dataset_version_id,
        payload.scenario_id,
        payload.scenario_version,
        payload.business_category,
        payload.rule_set_iri,
        payload.readiness_policy_id,
        payload.readiness_policy_version,
    ])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]


def canonical_gn_iri(gn_id: str) -> str:
    """Single canonical GNDivision IRI mapping shared across runs."""
    clean = _safe_id(gn_id)
    if not clean:
        raise ExportError("Cannot build canonical GN IRI from empty gn_id.")
    return f"{TSVO_NS}GN_{clean}"


def canonical_category_iri(category: str) -> str:
    key = category.strip().lower()
    if key not in CANONICAL_CATEGORY_IRIS:
        raise ExportError(
            f"No canonical TSVO BusinessCategory IRI mapped for '{category}'. "
            f"Mapped categories: {sorted(CANONICAL_CATEGORY_IRIS.keys())}"
        )
    return CANONICAL_CATEGORY_IRIS[key]


def _iri(uri: str) -> str:
    if any(ch in uri for ch in ("<", ">", " ", "\n", "\r", "\t")):
        raise ExportError(f"Invalid IRI characters in '{uri}'.")
    return f"<{uri}>"


def _escape_literal(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )


def _lit_str(value: str) -> str:
    return f'"{_escape_literal(value)}"^^<{XSD_NS}string>'


def _lit_decimal(value: float) -> str:
    dec = format(Decimal(str(value)), "f")
    return f'"{dec}"^^<{XSD_NS}decimal>'


def _lit_integer(value: int) -> str:
    return f'"{int(value)}"^^<{XSD_NS}integer>'


def _lit_datetime(dt) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    iso = dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return f'"{iso}"^^<{XSD_NS}dateTime>'


class TSVOGraphBuilder:
    """Pure, deterministic builder of RDF triples using tsvo and tsvo-results terms."""

    def build(self, payload: TSVOResultsPayload) -> List[Tuple[str, str, str]]:
        triples: List[Tuple[str, str, str]] = []
        rdf_type = _iri(f"{RDF_NS}type")

        safe_run = _safe_id(payload.run_id)
        safe_eval = f"{safe_run}_{_eval_discriminator(payload)}"
        safe_ds = _safe_id(payload.dataset_version_id)
        safe_cat = _safe_id(payload.business_category)

        run_iri = _iri(f"{DATA_NS}Run_{safe_eval}")
        dataset_iri = _iri(f"{DATA_NS}Dataset_{safe_ds}")
        category_iri = _iri(canonical_category_iri(payload.business_category))
        ruleset_iri = _iri(payload.rule_set_iri)

        # ModelRun & DatasetVersion provenance
        triples.extend([
            (run_iri, rdf_type, _iri(f"{TSVO_NS}ModelRun")),
            (run_iri, _iri(f"{TSVO_NS}hasRunIdentifier"), _lit_str(payload.run_id)),
            (run_iri, _iri(f"{TSVO_NS}hasRunTime"), _lit_datetime(payload.run_timestamp)),
            (run_iri, _iri(f"{RES_NS}usedDatasetVersion"), dataset_iri),
            (run_iri, _iri(f"{RES_NS}usedDecisionRuleSet"), ruleset_iri),
            (run_iri, _iri(f"{RES_NS}hasReadinessPolicyId"), _lit_str(payload.readiness_policy_id)),
            (run_iri, _iri(f"{RES_NS}hasReadinessPolicyVersion"), _lit_str(payload.readiness_policy_version)),
            (run_iri, _iri(f"{RES_NS}hasScenarioId"), _lit_str(payload.scenario_id)),
            (run_iri, _iri(f"{RES_NS}hasScenarioVersion"), _lit_str(payload.scenario_version)),
            (dataset_iri, rdf_type, _iri(f"{TSVO_NS}DatasetVersion")),
            (dataset_iri, _iri(f"{TSVO_NS}hasDatasetVersionIdentifier"), _lit_str(payload.dataset_version_id)),
        ])

        seen_gns = set()

        def ensure_gn(gn_id: str) -> str:
            gn_uri = _iri(canonical_gn_iri(gn_id))
            if gn_id not in seen_gns:
                seen_gns.add(gn_id)
                triples.append((gn_uri, rdf_type, _iri(f"{TSVO_NS}GNDivision")))
                triples.append((gn_uri, _iri(f"{TSVO_NS}hasIdentifier"), _lit_str(gn_id)))
            return gn_uri

        # EvidenceReadinessOutcome records (for every evaluated GN)
        for outcome in payload.readiness_outcomes:
            gn_uri = ensure_gn(outcome.gn_id)
            safe_gn = _safe_id(outcome.gn_id)
            outcome_iri = _iri(f"{DATA_NS}ReadinessOutcome_{safe_eval}_{safe_cat}_{safe_gn}")
            triples.extend([
                (outcome_iri, rdf_type, _iri(f"{RES_NS}EvidenceReadinessOutcome")),
                (outcome_iri, _iri(f"{RES_NS}readinessOutcomeOfRun"), run_iri),
                (outcome_iri, _iri(f"{TSVO_NS}assessesGNDivision"), gn_uri),
                (outcome_iri, _iri(f"{TSVO_NS}forBusinessCategory"), category_iri),
                (outcome_iri, _iri(f"{RES_NS}hasReadinessStatusCode"), _lit_str(outcome.status_code)),
            ])
            for idx, issue in enumerate(outcome.issues, start=1):
                issue_iri = _iri(f"{DATA_NS}ReadinessIssue_{safe_eval}_{safe_cat}_{safe_gn}_{idx}")
                triples.extend([
                    (outcome_iri, _iri(f"{RES_NS}hasReadinessIssue"), issue_iri),
                    (issue_iri, rdf_type, _iri(f"{RES_NS}ReadinessIssue")),
                    (issue_iri, _iri(f"{RES_NS}hasReadinessReasonCode"), _lit_str(issue.reason_code)),
                ])
                if issue.affected_input_key is not None:
                    triples.append((issue_iri, _iri(f"{RES_NS}hasAffectedInputKey"), _lit_str(issue.affected_input_key)))

        # MCDAAssessment records (scored GNs only; never using ViabilityAssessment properties)
        for scored in payload.scored_records:
            gn_uri = ensure_gn(scored.gn_id)
            safe_gn = _safe_id(scored.gn_id)
            assess_iri = _iri(f"{DATA_NS}MCDAAssessment_{safe_eval}_{safe_cat}_{safe_gn}")
            triples.extend([
                (assess_iri, rdf_type, _iri(f"{RES_NS}MCDAAssessment")),
                (assess_iri, _iri(f"{RES_NS}generatedByMCDARun"), run_iri),
                (assess_iri, _iri(f"{TSVO_NS}assessesGNDivision"), gn_uri),
                (assess_iri, _iri(f"{TSVO_NS}forBusinessCategory"), category_iri),
                (assess_iri, _iri(f"{RES_NS}hasMCDAScore"), _lit_decimal(scored.suitability_score)),
            ])
            if scored.rank is not None:
                triples.append((assess_iri, _iri(f"{RES_NS}hasMCDARank"), _lit_integer(scored.rank)))

        return triples
