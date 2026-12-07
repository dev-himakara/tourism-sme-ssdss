"""Deterministic RDF graph builder mapping TSVOResultsPayload to TSVO/tsvo-results IRIs."""
from dataclasses import dataclass
from datetime import timezone
from decimal import Decimal
import hashlib
import re
from typing import Dict, List, Tuple

from tourism_ssdss.export.adapter import ExportError, TSVOResultsPayload

RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
RDFS_NS = "http://www.w3.org/2000/01/rdf-schema#"
XSD_NS = "http://www.w3.org/2001/XMLSchema#"
TSVO_NS = "https://www.ruh.ac.lk/ontology/tsvo#"
DEC_NS = "https://www.ruh.ac.lk/ontology/tsvo-decision-knowledge#"
RES_NS = "https://www.ruh.ac.lk/ontology/tsvo-results#"
DATA_NS = "https://www.ruh.ac.lk/ontology/tsvo-results-data#"

CANONICAL_CATEGORY_IRIS: Dict[str, str] = {
    "accommodation": f"{TSVO_NS}Accommodation",
    "activity_tour": f"{TSVO_NS}ActivityTour",
    "food_beverage": f"{TSVO_NS}FoodBeverage",
    "retail_handicrafts": f"{TSVO_NS}RetailHandicrafts",
    "wellness": f"{TSVO_NS}Wellness",
}


@dataclass(frozen=True)
class SpatialInputMapping:
    """Centralized mapping from a canonical DSS input key to TSVO MeasureType and unit."""
    measure_type_iri: str
    unit: str


SPATIAL_INPUT_MAPPINGS: Dict[str, SpatialInputMapping] = {
    "distance_to_main_road_m": SpatialInputMapping(
        measure_type_iri=f"{TSVO_NS}NearestMainRoadDistance",
        unit="m",
    ),
    "distance_to_bus_station_m": SpatialInputMapping(
        measure_type_iri=f"{TSVO_NS}NearestBusStationDistance",
        unit="m",
    ),
    "distance_to_railway_station_m": SpatialInputMapping(
        measure_type_iri=f"{TSVO_NS}NearestRailwayStationDistance",
        unit="m",
    ),
}

POI_IRIS = {
    "Coastal_Asset": "CoastalAsset",
    "Nature_Asset": "NatureAsset",
    "Cultural_Attraction": "CulturalAttraction",
    "Tourism_Activity": "TourismActivity",
}

COMPONENT_GRAPH_TERMS = {
    "market": ("MarketStructureAssessment", "MarketStructureRule", TSVO_NS),
    "tourism": ("TourismLocationAssessment", "TourismLocationRule", TSVO_NS),
    "accessibility": ("AccessibilityAssessment", "AccessibilityRule", DEC_NS),
}

PROV_DERIVED_FROM = "http://www.w3.org/ns/prov#wasDerivedFrom"
DIMENSION_TYPES = {
    "forPOIGroup": "POIGroup",
    "usesDistanceBand": "DistanceBand",
    "forCountedBusinessCategory": "BusinessCategory",
}

COMPETITION_KIND_CLASS_IRIS: Dict[str, str] = {
    "direct_competition": f"{TSVO_NS}DirectCompetitionRelationship",
    "complementary": f"{TSVO_NS}ComplementaryRelationship",
}


def resolve_spatial_input_mapping(input_key: str) -> SpatialInputMapping:
    if input_key not in SPATIAL_INPUT_MAPPINGS:
        raise ExportError(
            f"Unsupported spatial observation input_key '{input_key}'. "
            f"Supported keys: {sorted(SPATIAL_INPUT_MAPPINGS.keys())}"
        )
    return SPATIAL_INPUT_MAPPINGS[input_key]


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


def _evaluation_key(payload: TSVOResultsPayload) -> str:
    return f"{_safe_id(payload.run_id)}_{_eval_discriminator(payload)}"


def canonical_dataset_version_iri(snapshot_id: str) -> str:
    return f"{DATA_NS}Dataset_{_safe_id(snapshot_id)}"


def canonical_ds_iri(ds_id: str) -> str:
    return f"{TSVO_NS}DS_{_safe_id(ds_id)}"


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

        safe_eval = _evaluation_key(payload)
        safe_ds = _safe_id(payload.dataset_version_id)
        safe_cat = _safe_id(payload.business_category)

        run_iri = _iri(f"{DATA_NS}Run_{safe_eval}")
        dataset_iri = _iri(canonical_dataset_version_iri(payload.dataset_version_id))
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

        # SpatialMeasureObservation records (snapshot-scoped, reused across scenarios)
        obs_by_gn: Dict[str, List[str]] = {}
        obs_values_by_iri: Dict[str, float] = {}
        for obs in payload.spatial_observations:
            mapping = resolve_spatial_input_mapping(obs.input_key)
            gn_uri = ensure_gn(obs.gn_id)
            safe_gn = _safe_id(obs.gn_id)
            safe_key = _safe_id(obs.input_key)
            obs_iri = _iri(f"{DATA_NS}Obs_{safe_ds}_{safe_gn}_{safe_key}")
            if obs_iri in obs_values_by_iri:
                if obs_values_by_iri[obs_iri] != obs.numeric_value:
                    raise ExportError(
                        f"Conflicting values under observation IRI {obs_iri}: "
                        f"{obs_values_by_iri[obs_iri]} vs {obs.numeric_value}."
                    )
            else:
                obs_values_by_iri[obs_iri] = obs.numeric_value
                triples.extend([
                    (obs_iri, rdf_type, _iri(f"{TSVO_NS}SpatialMeasureObservation")),
                    (obs_iri, _iri(f"{TSVO_NS}observedFor"), gn_uri),
                    (obs_iri, _iri(f"{TSVO_NS}computedFromDataset"), dataset_iri),
                    (obs_iri, _iri(f"{TSVO_NS}hasMeasureType"), _iri(mapping.measure_type_iri)),
                    (obs_iri, _iri(f"{TSVO_NS}hasNumericValue"), _lit_decimal(obs.numeric_value)),
                    (obs_iri, _iri(f"{TSVO_NS}hasUnit"), _lit_str(mapping.unit)),
                ])
            obs_by_gn.setdefault(obs.gn_id, [])
            if obs_iri not in obs_by_gn[obs.gn_id]:
                obs_by_gn[obs.gn_id].append(obs_iri)

        # CompetitionRelationship records (rule-set-scoped, linked to ModelRun configuration)
        competition_iris = []
        for rel in payload.competition_relationships:
            if rel.relationship_iri:
                rel_iri = _iri(rel.relationship_iri)
                competition_iris.append(rel_iri)
                triples.append((run_iri, _iri(f"{RES_NS}resolvedCompetitionRelationship"), rel_iri))
                continue

            if rel.relationship_kind not in COMPETITION_KIND_CLASS_IRIS:
                raise ExportError(f"Unsupported competition relationship kind '{rel.relationship_kind}'.")
            rel_class_iri = _iri(COMPETITION_KIND_CLASS_IRIS[rel.relationship_kind])
            focal_iri = _iri(canonical_category_iri(rel.focal_category))
            related_iri = _iri(canonical_category_iri(rel.related_category))

            safe_rs_id = _safe_id(payload.rule_set_id or "")
            safe_rs_ver = _safe_id(payload.rule_set_version or "")
            safe_kind = _safe_id(rel.relationship_kind)
            safe_focal = _safe_id(rel.focal_category)
            safe_related = _safe_id(rel.related_category)
            rel_identifier = f"{safe_rs_id}_{safe_rs_ver}_{safe_kind}_{safe_focal}_{safe_related}"
            rel_iri = _iri(f"{DATA_NS}CompRel_{rel_identifier}")
            competition_iris.append(rel_iri)

            triples.extend([
                (rel_iri, rdf_type, rel_class_iri),
                (rel_iri, _iri(f"{TSVO_NS}hasFocalCategory"), focal_iri),
                (rel_iri, _iri(f"{TSVO_NS}hasRelatedBusinessCategory"), related_iri),
                (rel_iri, _iri(f"{TSVO_NS}hasRelationshipIdentifier"), _lit_str(rel_identifier)),
                (rel_iri, _iri(f"{RES_NS}derivedFromRuleSet"), ruleset_iri),
                (run_iri, _iri(f"{RES_NS}resolvedCompetitionRelationship"), rel_iri),
            ])

        assessments_by_gn = {}
        # MCDAAssessment records (scored GNs only).
        for scored in payload.scored_records:
            gn_uri = ensure_gn(scored.gn_id)
            safe_gn = _safe_id(scored.gn_id)
            assess_iri = _iri(f"{DATA_NS}MCDAAssessment_{safe_eval}_{safe_cat}_{safe_gn}")
            assessments_by_gn[scored.gn_id] = assess_iri
            triples.extend([
                (assess_iri, rdf_type, _iri(f"{RES_NS}MCDAAssessment")),
                (assess_iri, _iri(f"{RES_NS}generatedByMCDARun"), run_iri),
                (assess_iri, _iri(f"{TSVO_NS}assessesGNDivision"), gn_uri),
                (assess_iri, _iri(f"{TSVO_NS}forBusinessCategory"), category_iri),
                (assess_iri, _iri(f"{RES_NS}hasMCDAScore"), _lit_decimal(scored.suitability_score)),
            ])
            if scored.rank is not None:
                triples.append((assess_iri, _iri(f"{RES_NS}hasMCDARank"), _lit_integer(scored.rank)))
            for obs_iri in obs_by_gn.get(scored.gn_id, ()):
                triples.append((assess_iri, _iri(f"{TSVO_NS}usesMeasure"), obs_iri))

        if payload.component_evidence is not None:
            triples.extend(self._build_component_triples(
                payload, safe_eval, run_iri, dataset_iri, category_iri,
                assessments_by_gn, competition_iris,
            ))
            return list(dict.fromkeys(triples))
        return triples

    def _build_component_triples(
        self, payload: TSVOResultsPayload, safe_eval: str, run_iri: str,
        dataset_iri: str, category_iri: str, mcda_iris: dict[str, str],
        competition_iris: list[str],
    ) -> List[Tuple[str, str, str]]:
        evidence = payload.component_evidence
        assert evidence is not None
        triples: List[Tuple[str, str, str]] = []

        def add(subject: str, predicate: str, obj: str, namespace: str = TSVO_NS) -> None:
            triples.append((subject, _iri(f"{namespace}{predicate}"), obj))

        def type_as(subject: str, class_name: str, namespace: str = TSVO_NS) -> None:
            add(subject, "type", _iri(f"{namespace}{class_name}"), RDF_NS)

        def add_observation(
            subject: str, gn: str, measure: str, value: float, unit: str,
        ) -> None:
            type_as(subject, "SpatialMeasureObservation")
            type_as(measure, "MeasureType")
            add(subject, "observedFor", gn)
            add(subject, "computedFromDataset", dataset_iri)
            add(subject, "hasMeasureType", measure)
            add(subject, "hasNumericValue", _lit_decimal(value))
            add(subject, "hasUnit", _lit_str(unit))

        type_as(category_iri, "BusinessCategory")
        ruleset = _iri(payload.rule_set_iri)
        type_as(ruleset, "CategoryDecisionRuleSet", DEC_NS)
        add(ruleset, "ruleSetForCategory", category_iri, DEC_NS)
        add(ruleset, "hasRuleSetId", _lit_str(evidence.rule_set.rule_set_id), DEC_NS)
        add(ruleset, "hasRuleSetVersion", _lit_str(evidence.rule_set.version), DEC_NS)
        add(ruleset, "hasRuleSetStatus", _lit_str(evidence.rule_set.status), DEC_NS)
        for source in evidence.rule_set.source_basis:
            add(ruleset, "hasRuleSetSourceBasis", _lit_str(source), DEC_NS)
        for rule in evidence.rule_set.component_rules:
            rule_iri = _iri(rule.iri)
            _, name, namespace = COMPONENT_GRAPH_TERMS[rule.family]
            type_as(rule_iri, name, namespace)
            add(ruleset, f"uses{name}", rule_iri, DEC_NS)
            add(rule_iri, "hasRuleIdentifier", _lit_str(rule.identifier))
            add(rule_iri, "hasRuleDescription", _lit_str(rule.description))
            add(rule_iri, "hasRuleVersion", _lit_str(rule.version), DEC_NS)
            add(rule_iri, "hasRuleStatus", _lit_str(rule.status), DEC_NS)
            for fd in rule.indicators:
                definition = _iri(fd.ontology_iri)
                type_as(definition, "DSSIndicator", DEC_NS)
                add(rule_iri, "hasIndicatorDefinition", definition, DEC_NS)
                for prop, value in (
                    ("hasFeatureId", fd.feature_id),
                    ("hasOutputColumn", fd.output_column_name),
                    ("hasSourceMetricKey", fd.expected_source_metric),
                    ("hasSourceSelectorKey", fd.source_selector_type),
                    ("hasAggregationMethod", fd.aggregation_method),
                ):
                    add(definition, prop, _lit_str(value), DEC_NS)
        for gn_id, ds_id in evidence.divisions:
            if ds_id and ds_id not in {"<NA>", "None", "nan"}:
                gn = _iri(canonical_gn_iri(gn_id))
                ds = _iri(canonical_ds_iri(ds_id))
                type_as(ds, "DSDivision")
                add(ds, "hasIdentifier", _lit_str(ds_id))
                add(gn, "belongsToDSDivision", ds)
                add(ds, "containsGNDivision", gn)

        scores = {record.gn_id: record for record in payload.scored_records}
        dataset_key = _safe_id(payload.dataset_version_id)
        for case in evidence.assessments:
            gn = _iri(canonical_gn_iri(case.gn_id))
            case_key = f"{safe_eval}_{_safe_id(case.gn_id)}"
            viability = _iri(f"{DATA_NS}ViabilityAssessment_{case_key}")
            explanation = _iri(f"{DATA_NS}Explanation_{case_key}")
            scored = scores[case.gn_id]
            type_as(viability, "ViabilityAssessment")
            add(mcda_iris[case.gn_id], "hasViabilityAssessment", viability, RES_NS)
            add(viability, "assessesGNDivision", gn)
            add(viability, "forBusinessCategory", category_iri)
            add(viability, "generatedByModelRun", run_iri)
            add(viability, "hasAssessmentDate", _lit_datetime(payload.run_timestamp))
            add(viability, "hasSuitabilityScore", _lit_decimal(scored.suitability_score))
            add(viability, "hasInterpretationStatus", _lit_str("RELATIVE_SPATIAL_SUITABILITY_ONLY"), RES_NS)
            if scored.rank is not None:
                add(viability, "hasRank", _lit_integer(scored.rank))
            type_as(explanation, "Explanation")
            add(viability, "hasExplanation", explanation)

            indicators = {indicator.feature_id: indicator for indicator in case.indicators}
            explanation_parts = []
            for rule in evidence.rule_set.component_rules:
                class_name, rule_class, namespace = COMPONENT_GRAPH_TERMS[rule.family]
                component = _iri(f"{DATA_NS}{class_name}_{case_key}")
                type_as(component, class_name)
                add(viability, f"uses{class_name}", component)
                add(component, "assessesGNDivision", gn)
                add(component, "forBusinessCategory", category_iri)
                add(component, "generatedByAssessmentRun", run_iri, RES_NS)
                add(component, f"applies{rule_class}", _iri(rule.iri), namespace)
                add(component, "hasInterpretationStatus", _lit_str("DESCRIPTIVE_ONLY"), RES_NS)
                if rule.family == "market":
                    for relationship in competition_iris:
                        add(component, "usesCompetitionRelationship", relationship)

                for fd in rule.indicators:
                    indicator = indicators[fd.feature_id]
                    indicator_key = _safe_id(fd.feature_id)
                    definition_digest = hashlib.sha256(fd.ontology_iri.encode("utf-8")).hexdigest()[:12]
                    measure = _iri(f"{DATA_NS}IndicatorMeasure_{indicator_key}_{definition_digest}")
                    derived = _iri(f"{DATA_NS}Derived_{case_key}_{indicator_key}")
                    add(measure, "label", _lit_str(fd.feature_id), RDFS_NS)
                    add(measure, "seeAlso", _iri(fd.ontology_iri), RDFS_NS)
                    raw_observations = []
                    units = set()
                    for key, value in indicator.sources:
                        raw_iri = _iri(f"{DATA_NS}Obs_{dataset_key}_{_safe_id(case.gn_id)}_{_safe_id(key)}")
                        measure_type, unit, dimensions = _component_input_mapping(key)
                        add_observation(raw_iri, gn, _iri(f"{TSVO_NS}{measure_type}"), value, unit)
                        for prop, obj in dimensions:
                            add(raw_iri, prop, _iri(obj))
                            type_as(_iri(obj), DIMENSION_TYPES[prop])
                        units.add(unit)
                        raw_observations.append(raw_iri)
                        add(component, "usesMeasure", raw_iri)
                    if len(units) != 1:
                        raise ExportError(f"'{fd.feature_id}' combines incompatible evidence units: {sorted(units)}.")
                    add_observation(derived, gn, measure, indicator.value, next(iter(units)))
                    add(derived, "hasCalculationMethod", _lit_str(fd.aggregation_method))
                    add(component, "usesMeasure", derived)
                    for raw_iri in raw_observations:
                        triples.append((derived, _iri(PROV_DERIVED_FROM), raw_iri))

                    if indicator.contribution is not None:
                        factor = _iri(f"{DATA_NS}ViabilityFactor_{case_key}_{indicator_key}")
                        factor_type = _iri(f"{DATA_NS}ViabilityFactorType_{indicator_key}_{definition_digest}")
                        type_as(factor, "ViabilityFactor")
                        type_as(factor_type, "ViabilityFactorType")
                        add(factor_type, "label", _lit_str(fd.feature_id), RDFS_NS)
                        add(viability, "hasViabilityFactor", factor)
                        add(factor, "isViabilityFactorOfAssessment", viability)
                        add(factor, "hasFactorType", factor_type)
                        add(factor, "supportedByMeasure", derived)
                        explanation_parts.append(
                            f"{fd.feature_id}: {indicator.normalised_value:g} × "
                            f"{indicator.effective_weight:g} = {indicator.contribution:g}"
                        )
            add(explanation, "hasExplanationText", _lit_str(
                f"Relative spatial suitability under {payload.scenario_id} "
                f"{payload.scenario_version}. Weighted contributions: "
                + ", ".join(explanation_parts) + "."
            ))
        return triples


def _component_input_mapping(key: str) -> tuple[str, str, tuple[tuple[str, str], ...]]:
    if key in SPATIAL_INPUT_MAPPINGS:
        mapping = SPATIAL_INPUT_MAPPINGS[key]
        return mapping.measure_type_iri.removeprefix(TSVO_NS), mapping.unit, ()
    for prefix, measure, unit in (
        ("business_density_", "BusinessDensity", "businesses/km2"),
        ("business_count_", "BusinessCount", "businesses"),
    ):
        if key.startswith(prefix):
            category = canonical_category_iri(key.removeprefix(prefix))
            return measure, unit, (("forCountedBusinessCategory", category),)
    for group, local in POI_IRIS.items():
        dimensions = (("forPOIGroup", f"{TSVO_NS}{local}"),)
        if key == f"distance_to_nearest_{group}_m":
            return "NearestAttractionDistance", "m", dimensions
        for km in (2, 5):
            if key == f"count_{group}_within_{km}km":
                return "POIGroupSpecificAttractionCount", "POIs", (
                    *dimensions, ("usesDistanceBand", f"{TSVO_NS}DistanceBand_{km}km"),
                )
    raise ExportError(f"No TSVO measure mapping is configured for component evidence '{key}'.")
