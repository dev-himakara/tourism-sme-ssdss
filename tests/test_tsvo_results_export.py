"""Independent RDF/SPARQL and regression tests for the post-MCDA TSVO results exporter."""
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import math
from pathlib import Path
import subprocess
import sys

import pandas as pd
import pytest
import rdflib
from rdflib.namespace import RDF, XSD
import yaml

from tourism_ssdss.data.contracts import LoadResult, QualityReport
from tourism_ssdss.data.loader import load_gn_master_dataset
from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.data.validator import validate_gn_dataset
from tourism_ssdss.export.adapter import EvaluationExportContext, ExportError, build_export_payload
from tourism_ssdss.export.tsvo_graph import (
    DATA_NS,
    DEC_NS,
    RES_NS,
    TSVO_NS,
    canonical_gn_iri,
)
from tourism_ssdss.export.turtle_writer import export_tsvo_results, write_turtle_file
from tourism_ssdss.features.contracts import ReadinessStatus
from tourism_ssdss.features.eligibility_normalisation_service import EligibilityAndNormalisationService
from tourism_ssdss.features.service import FeatureDerivationService
from tourism_ssdss.knowledge.yaml_rule_provider import YAMLRuleProvider
from tourism_ssdss.mcda.aggregation_engine import WeightedSumAggregationEngine
from tourism_ssdss.mcda.service import MCDAService
from tourism_ssdss.mcda.weight_resolver import WeightResolver
from tourism_ssdss.mcda.yaml_provider import YamlScenarioProvider
from tourism_ssdss.utils.paths import CONFIGS_DIR, PROJECT_ROOT
from tourism_ssdss.workflow import SuitabilityWorkflow

QUERY_A_TEMPLATE = """
PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX tsvo: <https://www.ruh.ac.lk/ontology/tsvo#>
PREFIX res:  <https://www.ruh.ac.lk/ontology/tsvo-results#>

SELECT ?category ?score ?rank ?runId ?scenarioVersion ?datasetVersion ?ruleSet
WHERE {
  ?assess a res:MCDAAssessment ;
          tsvo:assessesGNDivision tsvo:GN_%s ;
          tsvo:forBusinessCategory tsvo:Accommodation ;
          tsvo:forBusinessCategory ?category ;
          res:hasMCDAScore ?score ;
          res:generatedByMCDARun ?run .
  OPTIONAL { ?assess res:hasMCDARank ?rank . }
  ?run tsvo:hasRunIdentifier ?runId ;
       res:hasScenarioVersion ?scenarioVersion ;
       res:usedDecisionRuleSet ?ruleSet ;
       res:usedDatasetVersion ?ds .
  ?ds tsvo:hasDatasetVersionIdentifier ?datasetVersion .
}
"""

QUERY_B_TEMPLATE = """
PREFIX tsvo: <https://www.ruh.ac.lk/ontology/tsvo#>
PREFIX res:  <https://www.ruh.ac.lk/ontology/tsvo-results#>

SELECT ?runId ?statusCode ?reasonCode ?affectedInput
WHERE {
  ?outcome a res:EvidenceReadinessOutcome ;
           tsvo:assessesGNDivision tsvo:GN_%s ;
           tsvo:forBusinessCategory tsvo:Accommodation ;
           res:readinessOutcomeOfRun ?run ;
           res:hasReadinessStatusCode ?statusCode .
  ?run tsvo:hasRunIdentifier ?runId .
  FILTER(STR(?statusCode) IN ("INSUFFICIENT_EVIDENCE", "INVALID_INPUT"))
  OPTIONAL {
    ?outcome res:hasReadinessIssue ?issue .
    ?issue res:hasReadinessReasonCode ?reasonCode .
    OPTIONAL { ?issue res:hasAffectedInputKey ?affectedInput . }
  }
}
"""


def _row(gn_id="GN1", ds_id="DS1", **overrides):
    r = {
        "pipeline_run_id": "run_test",
        "gn_id": gn_id,
        "ds_id": ds_id,
        "gn_name": f"Name_{gn_id}",
        "destination_type": "Coastal",
        "gn_area_km2": 1.0,
        "gn_point_on_surface_lat": 6.0,
        "gn_point_on_surface_lon": 80.4,
        "distance_to_bus_station_m": 500.0,
        "distance_to_main_road_m": 200.0,
        "distance_to_railway_station_m": 1200.0,
        "source_name": "Test",
        "data_collection_date": pd.Timestamp("2026-09-30"),
        "data_quality_flag": "PASSED_VALIDATION",
        "business_count_Accommodation": 2,
        "business_density_Accommodation": 2.0,
        "business_count_Food_Beverage": 3,
        "business_density_Food_Beverage": 3.0,
        "business_count_Wellness": 1,
        "business_density_Wellness": 1.0,
        "business_count_Retail_Handicrafts": 2,
        "business_density_Retail_Handicrafts": 2.0,
        "business_count_Activity_Tour": 1,
        "business_density_Activity_Tour": 1.0,
        "distance_to_nearest_Coastal_Asset_m": 300.0,
        "count_Coastal_Asset_within_2km": 2,
        "count_Coastal_Asset_within_5km": 5,
        "distance_to_nearest_Nature_Asset_m": 600.0,
        "count_Nature_Asset_within_2km": 1,
        "count_Nature_Asset_within_5km": 3,
        "distance_to_nearest_Cultural_Attraction_m": 800.0,
        "count_Cultural_Attraction_within_2km": 1,
        "count_Cultural_Attraction_within_5km": 4,
        "distance_to_nearest_Tourism_Activity_m": 900.0,
        "count_Tourism_Activity_within_2km": 1,
        "count_Tourism_Activity_within_5km": 2,
        "distance_to_nearest_Transport_Access_m": 400.0,
        "count_Transport_Access_within_2km": 1,
        "count_Transport_Access_within_5km": 2,
    }
    r.update(overrides)
    return r


def _quality(total=3, run_id="snap_test_001"):
    return QualityReport(
        pipeline_run_id=run_id,
        generated_at=datetime.now(timezone.utc),
        total_rows_checked=total,
        critical_issue_count=0,
        warning_issue_count=0,
        issues=[],
        overall_status="PASS_WITH_WARNINGS",
        rule_set_version="1.0.0",
    )


def _parse_ttl(ttl_path: Path) -> rdflib.Graph:
    g = rdflib.Graph()
    g.parse(str(ttl_path), format="turtle")
    return g


def test_component_graph_traces_ontology_rules_and_scoring(tmp_path):
    df = pd.DataFrame([
        _row("GN1", business_density_Accommodation=1.0),
        _row("GN2", business_density_Accommodation=4.0, distance_to_main_road_m=300.0),
        _row("GN3", data_quality_flag="LIMITED_BUSINESS_COVERAGE"),
    ])
    load = LoadResult(df, "mem.csv", "1.0.0")
    workflow = SuitabilityWorkflow.create_default()
    legacy = workflow.evaluate(load, _quality(), "Accommodation")
    path = tmp_path / "component_assessments.ttl"
    result = workflow.evaluate(
        load, _quality(), "Accommodation", rule_set_version="0.2.0", export_ttl_path=path,
    )
    pd.testing.assert_frame_equal(legacy.assessment_output, result.assessment_output)
    pd.testing.assert_frame_equal(
        legacy.derivation_result.derived_features_df, result.derivation_result.derived_features_df,
    )
    graph = _parse_ttl(path)
    tsvo, res, dec = map(rdflib.Namespace, (TSVO_NS, RES_NS, DEC_NS))
    for cls in (
        tsvo.MarketStructureAssessment, tsvo.TourismLocationAssessment,
        tsvo.AccessibilityAssessment, tsvo.ViabilityAssessment, res.MCDAAssessment, tsvo.Explanation,
    ):
        assert len(set(graph.subjects(RDF.type, cls))) == 2
    viability = set(graph.subjects(RDF.type, tsvo.ViabilityAssessment))
    for assessment in viability:
        mcda = graph.value(predicate=res.hasViabilityAssessment, object=assessment, any=False)
        assert graph.value(mcda, res.hasMCDAScore) == graph.value(assessment, tsvo.hasSuitabilityScore)
        for link, rule_prop, expected_rule in (
            (tsvo.usesMarketStructureAssessment, tsvo.appliesMarketStructureRule, dec.AccommodationMarketRule_v1),
            (tsvo.usesTourismLocationAssessment, tsvo.appliesTourismLocationRule, dec.AccommodationTourismRule_v1),
            (tsvo.usesAccessibilityAssessment, dec.appliesAccessibilityRule, dec.AccommodationAccessibilityRule_v1),
        ):
            component = graph.value(assessment, link, any=False)
            assert graph.value(component, rule_prop, any=False) == expected_rule
            assert list(graph.objects(component, tsvo.usesMeasure))
    assert len(set(graph.subjects(RDF.type, tsvo.ViabilityFactor))) == 4
    assert len(set(graph.subjects(RDF.type, dec.DSSIndicator))) == 5
    assert len(set(graph.subjects(RDF.type, tsvo.SpatialMeasureObservation))) == 34
    assert not list(graph.subjects(tsvo.observedFor, tsvo.GN_GN3))
    assert set(graph.subjects(tsvo.assessesGNDivision, tsvo.GN_GN3)) == set(
        graph.subjects(res.hasReadinessStatusCode, rdflib.Literal("INSUFFICIENT_EVIDENCE", datatype=XSD.string))
    )
    for prop in (tsvo.hasViabilityTier, tsvo.hasEligibilityStatus, tsvo.hasAccessibilityStatus):
        assert not list(graph.triples((None, prop, None)))


def test_accessibility_cost_scenario_has_isolated_normalisation():
    df = pd.DataFrame([
        _row("GN1", distance_to_main_road_m=100.0),
        _row("GN2", distance_to_main_road_m=300.0),
    ])
    load = LoadResult(df, "mem.csv", "1.0.0")
    workflow = SuitabilityWorkflow.create_default()
    outputs = [
        workflow.evaluate(load, _quality(total=2), "Accommodation", scenario_id=scenario, rule_set_version="0.2.0")
        for scenario in ("baseline_equal_weight_v2", "baseline_equal_weight_v3")
    ]
    for result, expected in zip(outputs, ([0.0, 1.0], [1.0, 0.0])):
        assert result.aggregation_result.suitability_scores["suitability_score"].tolist() == expected
    with pytest.raises(ValueError, match="Normalisation directions"):
        workflow.mcda_service.evaluate_scenario("baseline_equal_weight_v2", outputs[1].normalised_features)


def test_component_derivation_uses_ontology_operation(tmp_path):
    config = yaml.safe_load((CONFIGS_DIR / "features" / "category_indicator_definitions.yaml").read_text())
    for feature in config["features"]:
        if feature["feature_id"] == "accessibility_aggregate":
            feature["aggregation_method"] = "mean"
    path = tmp_path / "indicator_settings.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    workflow = SuitabilityWorkflow.create_default(feature_definitions_path=path)
    df = pd.DataFrame([
        _row("GN1", distance_to_main_road_m=100.0),
        _row("GN2", distance_to_main_road_m=300.0),
    ])
    load = LoadResult(df, "mem.csv", "1.0.0")
    legacy, ontology = [
        workflow.evaluate(load, _quality(total=2), "Accommodation", rule_set_version=version)
        for version in ("0.1.0", "0.2.0")
    ]
    assert legacy.derivation_result.derived_features_df["feat_accessibility_sum"].tolist() == [300.0, 400.0]
    assert ontology.derivation_result.derived_features_df["feat_accessibility_sum"].tolist() == [600.0, 800.0]


def test_a_b_d_scored_and_withheld_independent_sparql(tmp_path):
    df = pd.DataFrame([
        _row("GN_SCORED_1", business_density_Accommodation=1.0),
        _row("GN_SCORED_2", business_density_Accommodation=5.0),
        _row("GN_WITHHELD", data_quality_flag="LIMITED_BUSINESS_COVERAGE"),
    ])
    load_res = LoadResult(df, "mem.csv", "1.0.0")
    wf = SuitabilityWorkflow.create_default("ontology")
    ttl_path = tmp_path / "results.ttl"
    res = wf.evaluate(
        load_res,
        _quality(total=3),
        "Accommodation",
        scenario_id="baseline_equal_weight_v2",
        run_id="run_abd",
        export_ttl_path=ttl_path,
    )

    g = _parse_ttl(ttl_path)

    # Reconciliation counts
    mcda_type = rdflib.URIRef(f"{RES_NS}MCDAAssessment")
    outcome_type = rdflib.URIRIRef = rdflib.URIRef(f"{RES_NS}EvidenceReadinessOutcome")
    assert len(list(g.subjects(RDF.type, mcda_type))) == 2
    assert len(list(g.subjects(RDF.type, outcome_type))) == 3

    # Query A on scored GN
    rows_a = list(g.query(QUERY_A_TEMPLATE % "GN_SCORED_1"))
    assert len(rows_a) == 1
    row_a = rows_a[0]
    assert str(row_a.category) == f"{TSVO_NS}Accommodation"
    assert row_a.score.datatype == XSD.decimal
    assert row_a.rank.datatype == XSD.integer
    assert str(row_a.runId) == "run_abd"
    assert str(row_a.scenarioVersion) == "2.0.0"
    assert str(row_a.datasetVersion) == "snap_test_001"
    assert str(row_a.ruleSet) == f"{DEC_NS}AccommodationRuleSet_v0_1"

    # Ready GN also has READY_FOR_SCORING outcome, and Query B returns ZERO rows for it
    ready_status = list(g.objects(
        next(s for s in g.subjects(rdflib.URIRef(f"{TSVO_NS}assessesGNDivision"), rdflib.URIRef(canonical_gn_iri("GN_SCORED_1"))) if (s, RDF.type, outcome_type) in g),
        rdflib.URIRef(f"{RES_NS}hasReadinessStatusCode"),
    ))
    assert [str(x) for x in ready_status] == ["READY_FOR_SCORING"]
    assert list(g.query(QUERY_B_TEMPLATE % "GN_SCORED_1")) == []

    # Query B on withheld GN
    rows_b = list(g.query(QUERY_B_TEMPLATE % "GN_WITHHELD"))
    assert len(rows_b) == 4
    assert all(str(r.statusCode) == "INSUFFICIENT_EVIDENCE" for r in rows_b)
    assert all(str(r.reasonCode) == "LIMITED_SOURCE_COVERAGE" for r in rows_b)
    expected_inputs = {r.input_key for r in next(x for x in res.readiness_report.results if x.gn_id == "GN_WITHHELD").reasons}
    assert {str(r.affectedInput) for r in rows_b} == expected_inputs

    # Withheld GN has NO MCDAAssessment
    assert list(g.query(QUERY_A_TEMPLATE % "GN_WITHHELD")) == []


@pytest.mark.parametrize("stage", ["pre_derivation", "post_derivation"])
def test_c_zero_ready_execution_exports_without_aggregation_result(tmp_path, stage):
    wf = SuitabilityWorkflow.create_default("ontology")
    if stage == "pre_derivation":
        row = _row("GN_BAD", distance_to_bus_station_m=-5.0)
        expected_reason, expected_input = "NEGATIVE_VALUE", "distance_to_bus_station_m"
    else:
        row = _row("GN_BAD")
        policy_path = CONFIGS_DIR / "gates" / "accommodation_readiness_v1_0.yaml"
        policy = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
        for check in policy["checks"]:
            if check["stage"] == stage and check["input_key"] == "accessibility_aggregate":
                check["min_value"] = 1000
        (tmp_path / policy_path.name).write_text(yaml.safe_dump(policy), encoding="utf-8")
        wf.eligibility_service.gate_config_provider.gates_dir = tmp_path
        expected_reason, expected_input = "OUT_OF_RANGE", "accessibility_aggregate"

    ttl_path = tmp_path / "zero_ready.ttl"
    res = wf.evaluate(
        LoadResult(pd.DataFrame([row]), "mem.csv", "1.0.0"),
        _quality(total=1),
        "Accommodation",
        scenario_id="baseline_equal_weight_v2",
        run_id="run_zero",
        export_ttl_path=ttl_path,
    )
    assert (res.derivation_result is None) == (stage == "pre_derivation")
    assert res.normalised_features is None
    assert res.aggregation_result is None
    g = _parse_ttl(ttl_path)
    assert len(list(g.subjects(RDF.type, rdflib.URIRef(f"{RES_NS}MCDAAssessment")))) == 0
    assert len(list(g.subjects(RDF.type, rdflib.URIRef(f"{RES_NS}EvidenceReadinessOutcome")))) == 1
    rows_b = list(g.query(QUERY_B_TEMPLATE % "GN_BAD"))
    assert len(rows_b) == 1
    assert str(rows_b[0].statusCode) == "INVALID_INPUT"
    assert str(rows_b[0].reasonCode) == expected_reason
    assert str(rows_b[0].affectedInput) == expected_input


def test_e_same_run_id_different_scenarios_no_iri_collision(tmp_path):
    scenarios_dir = tmp_path / "scenarios"
    scenarios_dir.mkdir()
    s1 = yaml.safe_load((CONFIGS_DIR / "scenarios" / "baseline_equal_weight_v2.yaml").read_text(encoding="utf-8"))
    s2 = dict(s1)
    s2["version"] = "2.1.0"
    s2["criteria"] = [
        {"feature_id": "direct_competitor_density", "weight": 0.40},
        {"feature_id": "complementary_business_count", "weight": 0.15},
        {"feature_id": "relevant_attraction_distance_min", "weight": 0.15},
        {"feature_id": "relevant_attraction_count_2km", "weight": 0.15},
        {"feature_id": "accessibility_aggregate", "weight": 0.15},
    ]
    (scenarios_dir / "s1.yaml").write_text(yaml.safe_dump(s1, sort_keys=False), encoding="utf-8")
    (scenarios_dir / "s2.yaml").write_text(yaml.safe_dump(s2, sort_keys=False), encoding="utf-8")

    wf = SuitabilityWorkflow.create_default("ontology", scenarios_dir=scenarios_dir)
    df = pd.DataFrame([
        _row("GN1", business_density_Accommodation=1.0),
        _row("GN2", business_density_Accommodation=4.0),
    ])
    load_res = LoadResult(df, "mem.csv", "1.0.0")

    ttl1 = tmp_path / "s1.ttl"
    ttl2 = tmp_path / "s2.ttl"
    res1 = wf.evaluate(load_res, _quality(total=2), "Accommodation", scenario_id="s1", run_id="shared_run", export_ttl_path=ttl1)
    wf.evaluate(load_res, _quality(total=2), "Accommodation", scenario_id="s2", run_id="shared_run", export_ttl_path=ttl2)

    combined = _parse_ttl(ttl1) + _parse_ttl(ttl2)
    runs = list(combined.subjects(RDF.type, rdflib.URIRef(f"{TSVO_NS}ModelRun")))
    assert len(runs) == 2
    for r in runs:
        assert len(list(combined.objects(r, rdflib.URIRef(f"{RES_NS}hasScenarioId")))) == 1
        assert len(list(combined.objects(r, rdflib.URIRef(f"{RES_NS}hasScenarioVersion")))) == 1

    assessments = list(combined.subjects(RDF.type, rdflib.URIRef(f"{RES_NS}MCDAAssessment")))
    assert len(assessments) == 4
    for a in assessments:
        assert len(list(combined.objects(a, rdflib.URIRef(f"{RES_NS}hasMCDAScore")))) == 1

    # Collision refused by default; overwrite preserves exact identity
    with pytest.raises(FileExistsError):
        export_tsvo_results(res1, ttl1, overwrite=False)
    before_text = ttl1.read_text(encoding="utf-8")
    export_tsvo_results(res1, ttl1, overwrite=True)
    assert ttl1.read_text(encoding="utf-8") == before_text


def test_f_invalid_identifiers_nan_score_and_write_failure(tmp_path):
    df = pd.DataFrame([
        _row("GN1", business_density_Accommodation=1.0),
        _row("GN2", business_density_Accommodation=4.0),
    ])
    wf = SuitabilityWorkflow.create_default("ontology")
    res = wf.evaluate(LoadResult(df, "mem.csv", "1.0.0"), _quality(total=2), "Accommodation", scenario_id="baseline_equal_weight_v2", run_id="run_f")

    bad_ctx = EvaluationExportContext("run_f", datetime.now(timezone.utc), "snap_1", "Accommodation", None, "baseline_equal_weight_v2", "2.0.0")
    with pytest.raises(ExportError, match="rule_set_iri"):
        build_export_payload(res, context=bad_ctx)

    # YAML-backed workflow without explicit rule_set_iri fails explicitly on export
    wf_yaml = SuitabilityWorkflow.create_default("yaml")
    with pytest.raises(ExportError, match="rule_set_iri"):
        wf_yaml.evaluate(
            LoadResult(df, "mem.csv", "1.0.0"),
            _quality(total=2),
            "Accommodation",
            scenario_id="baseline_equal_weight_v2",
            export_ttl_path=tmp_path / "yaml_fail.ttl",
        )
    assert not (tmp_path / "yaml_fail.ttl").exists()

    # NaN score rejected
    res.aggregation_result.suitability_scores.loc[0, "suitability_score"] = math.nan
    with pytest.raises(ExportError, match="Non-finite|Missing suitability score"):
        build_export_payload(res)

    # Write failure leaves no partial file
    target = tmp_path / "as_dir"
    target.mkdir()
    with pytest.raises(ExportError):
        write_turtle_file("@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n", target, overwrite=True)
    assert not any(p.suffix == ".tmp" for p in tmp_path.iterdir())


def test_g_export_on_vs_off_full_parity_and_ontologies_untouched(tmp_path):
    onto_files = [
        CONFIGS_DIR / "ontology" / "tourism_sme_viability_ontology",
        CONFIGS_DIR / "ontology" / "tsvo-decision-knowledge",
        CONFIGS_DIR / "ontology" / "tsvo-results",
    ]
    before_hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in onto_files}

    df = pd.DataFrame([
        _row("GN1", business_density_Accommodation=1.0),
        _row("GN2", business_density_Accommodation=4.0),
        _row("GN3", data_quality_flag="LIMITED_BUSINESS_COVERAGE"),
    ])
    load_res = LoadResult(df, "mem.csv", "1.0.0")
    wf = SuitabilityWorkflow.create_default("ontology")

    res_off = wf.evaluate(load_res, _quality(total=3), "Accommodation", scenario_id="baseline_equal_weight_v2")
    res_on = wf.evaluate(
        load_res,
        _quality(total=3),
        "Accommodation",
        scenario_id="baseline_equal_weight_v2",
        export_ttl_path=tmp_path / "out.ttl",
    )

    assert [(r.gn_id, r.status, r.reason_codes) for r in res_off.readiness_report.results] == [
        (r.gn_id, r.status, r.reason_codes) for r in res_on.readiness_report.results
    ]
    assert res_off.normalised_features.normalised_df["gn_id"].tolist() == res_on.normalised_features.normalised_df["gn_id"].tolist()
    assert res_off.aggregation_result.resolved_weights.effective_weights == res_on.aggregation_result.resolved_weights.effective_weights
    pd.testing.assert_frame_equal(res_off.aggregation_result.suitability_scores, res_on.aggregation_result.suitability_scores)
    pd.testing.assert_frame_equal(res_off.assessment_output, res_on.assessment_output)

    after_hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in onto_files}
    assert before_hashes == after_hashes


def test_h_no_viability_assessment_type_or_trigger_properties(tmp_path):
    df = pd.DataFrame([
        _row("GN1", business_density_Accommodation=1.0),
        _row("GN2", business_density_Accommodation=4.0),
    ])
    wf = SuitabilityWorkflow.create_default("ontology")
    ttl_path = tmp_path / "no_viab.ttl"
    wf.evaluate(LoadResult(df, "mem.csv", "1.0.0"), _quality(total=2), "Accommodation", scenario_id="baseline_equal_weight_v2", export_ttl_path=ttl_path)
    g = _parse_ttl(ttl_path)

    forbidden = {
        rdflib.URIRef(f"{TSVO_NS}ViabilityAssessment"),
        rdflib.URIRef(f"{TSVO_NS}hasSuitabilityScore"),
        rdflib.URIRef(f"{TSVO_NS}hasRank"),
        rdflib.URIRef(f"{TSVO_NS}generatedByModelRun"),
        rdflib.URIRef(f"{TSVO_NS}generatedAssessment"),
        rdflib.URIRef(f"{TSVO_NS}hasEligibilityStatus"),
        rdflib.URIRef(f"{TSVO_NS}hasViabilityTier"),
    }
    for s, p, o in g:
        assert p not in forbidden
        assert o not in forbidden


def test_real_weligama_snapshot_export_and_cli(tmp_path, monkeypatch):
    from scripts import run_suitability_workflow as runner

    dataset_path = PROJECT_ROOT / "data" / "processed" / "gn_master_dataset" / "gn_master_dataset.csv"
    if not dataset_path.exists():
        pytest.skip("Real Weligama master dataset not available.")
    load_result = load_gn_master_dataset(dataset_path)
    _, quality = validate_gn_dataset(load_result)
    repo = SnapshotRepository(tmp_path / "snapshots")
    snap_id = repo.create_snapshot(load_result, quality).snapshot_id

    ttl_path = tmp_path / "weligama_cli.ttl"
    monkeypatch.setattr(runner, "SnapshotRepository", lambda: repo)
    monkeypatch.setattr(runner, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(sys, "argv", [
        "run_suitability_workflow.py",
        "--business-category", "Accommodation",
        "--scenario-id", "baseline_equal_weight_v2",
        "--snapshot-id", snap_id,
        "--run-id", "run_cli_verify",
        "--export-path", str(ttl_path),
    ])
    runner.main()
    assert ttl_path.exists()

    g = _parse_ttl(ttl_path)
    mcda_subjects = list(g.subjects(RDF.type, rdflib.URIRef(f"{RES_NS}MCDAAssessment")))
    outcome_subjects = list(g.subjects(RDF.type, rdflib.URIRef(f"{RES_NS}EvidenceReadinessOutcome")))
    assert len(mcda_subjects) == 47
    assert len(outcome_subjects) == 48

    # Query A on real scored GN LK3239005
    rows_a = list(g.query(QUERY_A_TEMPLATE % "LK3239005"))
    assert len(rows_a) == 1
    assert str(rows_a[0].ruleSet) == f"{DEC_NS}AccommodationRuleSet_v0_1"
    assert str(rows_a[0].datasetVersion) == snap_id
    assert str(rows_a[0].runId) == "run_cli_verify"

    # Query B on real withheld GN LK3239220 (Thudella)
    rows_b = list(g.query(QUERY_B_TEMPLATE % "LK3239220"))
    assert len(rows_b) == 4
    assert all(str(r.statusCode) == "INSUFFICIENT_EVIDENCE" for r in rows_b)
    assert all(str(r.reasonCode) == "LIMITED_SOURCE_COVERAGE" for r in rows_b)

    # Query B on ready GN LK3239005 returns zero rows
    assert list(g.query(QUERY_B_TEMPLATE % "LK3239005")) == []


QUERY_OBS_TEMPLATE = """
PREFIX tsvo: <https://www.ruh.ac.lk/ontology/tsvo#>
PREFIX res:  <https://www.ruh.ac.lk/ontology/tsvo-results#>

SELECT ?obs ?measureType ?value ?unit ?gn ?dsId
WHERE {
  ?assess a res:MCDAAssessment ;
          tsvo:assessesGNDivision tsvo:GN_%s ;
          tsvo:usesMeasure ?obs .
  ?obs a tsvo:SpatialMeasureObservation ;
       tsvo:observedFor ?gn ;
       tsvo:hasMeasureType ?measureType ;
       tsvo:hasNumericValue ?value ;
       tsvo:hasUnit ?unit ;
       tsvo:computedFromDataset ?ds .
  ?ds tsvo:hasDatasetVersionIdentifier ?dsId .
}
"""

QUERY_COMP_TEMPLATE = """
PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX tsvo: <https://www.ruh.ac.lk/ontology/tsvo#>
PREFIX res:  <https://www.ruh.ac.lk/ontology/tsvo-results#>

SELECT ?rel ?relType ?focal ?related ?relId ?ruleSet
WHERE {
  ?run a tsvo:ModelRun ;
       res:resolvedCompetitionRelationship ?rel .
  ?rel a ?relType ;
       tsvo:hasFocalCategory ?focal ;
       tsvo:hasRelatedBusinessCategory ?related ;
       tsvo:hasRelationshipIdentifier ?relId ;
       res:derivedFromRuleSet ?ruleSet .
}
"""


def test_i_spatial_observations_and_zero_preserved_sparql(tmp_path):
    df = pd.DataFrame([
        _row("GN1", distance_to_main_road_m=0.0, distance_to_bus_station_m=500.0, business_density_Accommodation=1.0),
        _row("GN2", distance_to_main_road_m=200.0, distance_to_bus_station_m=1000.0, business_density_Accommodation=4.0),
        _row("GN3", data_quality_flag="LIMITED_BUSINESS_COVERAGE", distance_to_main_road_m=150.0),
    ])
    wf = SuitabilityWorkflow.create_default("ontology")
    ttl_path = tmp_path / "obs.ttl"
    res = wf.evaluate(
        LoadResult(df, "mem.csv", "1.0.0"),
        _quality(total=3, run_id="snap_obs_1"),
        "Accommodation",
        scenario_id="baseline_equal_weight_v2",
        run_id="run_obs_1",
        export_ttl_path=ttl_path,
    )
    assert res.readiness_report.count_ready == 2
    assert res.readiness_report.count_insufficient_evidence == 1

    g = _parse_ttl(ttl_path)
    obs_subjects = list(g.subjects(RDF.type, rdflib.URIRef(f"{TSVO_NS}SpatialMeasureObservation")))
    assert len(obs_subjects) == 4  # 2 ready GNs * 2 accessibility inputs

    rows_gn1 = list(g.query(QUERY_OBS_TEMPLATE % "GN1"))
    assert len(rows_gn1) == 2
    by_type = {str(r.measureType): (Decimal(str(r.value)), str(r.unit), str(r.gn), str(r.dsId)) for r in rows_gn1}
    assert by_type[f"{TSVO_NS}NearestMainRoadDistance"] == (Decimal("0.0"), "m", f"{TSVO_NS}GN_GN1", "snap_obs_1")
    assert by_type[f"{TSVO_NS}NearestBusStationDistance"] == (Decimal("500.0"), "m", f"{TSVO_NS}GN_GN1", "snap_obs_1")

    # Withheld GN3 has no MCDAAssessment and no SpatialMeasureObservation
    assert list(g.query(QUERY_OBS_TEMPLATE % "GN3")) == []
    assert list(g.subjects(rdflib.URIRef(f"{TSVO_NS}observedFor"), rdflib.URIRef(f"{TSVO_NS}GN_GN3"))) == []


def test_j_competition_relationships_from_resolved_ruleset(tmp_path):
    from tourism_ssdss.knowledge.ontology_rule_provider import OntologyRuleProvider

    rule_set = OntologyRuleProvider().resolve_rules("Accommodation")
    df = pd.DataFrame([
        _row("GN1", business_density_Accommodation=1.0),
        _row("GN2", business_density_Accommodation=4.0),
    ])
    wf = SuitabilityWorkflow.create_default("ontology")
    ttl_path = tmp_path / "comp.ttl"
    wf.evaluate(
        LoadResult(df, "mem.csv", "1.0.0"),
        _quality(total=2, run_id="snap_comp_1"),
        "Accommodation",
        scenario_id="baseline_equal_weight_v2",
        run_id="run_comp_1",
        export_ttl_path=ttl_path,
    )
    g = _parse_ttl(ttl_path)
    rows = list(g.query(QUERY_COMP_TEMPLATE))

    expected_pairs = {
        (f"{TSVO_NS}DirectCompetitionRelationship", f"{TSVO_NS}Accommodation", f"{TSVO_NS}Accommodation"),
        (f"{TSVO_NS}ComplementaryRelationship", f"{TSVO_NS}Accommodation", f"{TSVO_NS}ActivityTour"),
        (f"{TSVO_NS}ComplementaryRelationship", f"{TSVO_NS}Accommodation", f"{TSVO_NS}FoodBeverage"),
        (f"{TSVO_NS}ComplementaryRelationship", f"{TSVO_NS}Accommodation", f"{TSVO_NS}RetailHandicrafts"),
    }
    assert len(rows) == len(rule_set.direct_competitor_categories) + len(rule_set.complementary_business_categories)
    actual_pairs = {(str(r.relType), str(r.focal), str(r.related)) for r in rows}
    assert actual_pairs == expected_pairs
    assert all(str(r.ruleSet) == rule_set.rule_set_iri for r in rows)

    # Ensure MarketStructureAssessment / usesCompetitionRelationship / confidence / justification are absent
    forbidden_comp_terms = {
        rdflib.URIRef(f"{TSVO_NS}MarketStructureAssessment"),
        rdflib.URIRef(f"{TSVO_NS}usesCompetitionRelationship"),
        rdflib.URIRef(f"{TSVO_NS}IndirectCompetitionRelationship"),
        rdflib.URIRef(f"{TSVO_NS}hasConfidenceLevel"),
        rdflib.URIRef(f"{TSVO_NS}hasJustification"),
    }
    for _, p, o in g:
        assert p not in forbidden_comp_terms
        assert o not in forbidden_comp_terms


def test_k_cross_scenario_reuse_and_snapshot_isolation(tmp_path):
    df = pd.DataFrame([
        _row("GN1", distance_to_main_road_m=120.0, business_density_Accommodation=1.0),
        _row("GN2", distance_to_main_road_m=340.0, business_density_Accommodation=4.0),
    ])
    wf = SuitabilityWorkflow.create_default("ontology")
    p1 = tmp_path / "s1.ttl"
    p2 = tmp_path / "s2.ttl"
    p3 = tmp_path / "snap2.ttl"

    wf.evaluate(
        LoadResult(df, "mem.csv", "1.0.0"),
        _quality(total=2, run_id="snap_shared"),
        "Accommodation",
        scenario_id="baseline_equal_weight_v2",
        run_id="run_s1",
        export_ttl_path=p1,
    )
    wf.evaluate(
        LoadResult(df, "mem.csv", "1.0.0"),
        _quality(total=2, run_id="snap_shared"),
        "Accommodation",
        scenario_id="accessibility_focused_v2" if (CONFIGS_DIR / "scenarios" / "accessibility_focused_v2.yaml").exists() else "baseline_equal_weight_v2",
        run_id="run_s2",
        export_ttl_path=p2,
    )
    wf.evaluate(
        LoadResult(df, "mem.csv", "1.0.0"),
        _quality(total=2, run_id="snap_other"),
        "Accommodation",
        scenario_id="baseline_equal_weight_v2",
        run_id="run_s1",
        export_ttl_path=p3,
    )

    g1 = _parse_ttl(p1)
    g2 = _parse_ttl(p2)
    g3 = _parse_ttl(p3)

    obs_1 = set(g1.subjects(RDF.type, rdflib.URIRef(f"{TSVO_NS}SpatialMeasureObservation")))
    obs_2 = set(g2.subjects(RDF.type, rdflib.URIRef(f"{TSVO_NS}SpatialMeasureObservation")))
    obs_3 = set(g3.subjects(RDF.type, rdflib.URIRef(f"{TSVO_NS}SpatialMeasureObservation")))
    assert obs_1 == obs_2
    assert obs_1.isdisjoint(obs_3)

    comp_1 = set(g1.subjects(RDF.type, rdflib.URIRef(f"{TSVO_NS}ComplementaryRelationship")))
    comp_2 = set(g2.subjects(RDF.type, rdflib.URIRef(f"{TSVO_NS}ComplementaryRelationship")))
    assert comp_1 == comp_2

    mcda_1 = set(g1.subjects(RDF.type, rdflib.URIRef(f"{RES_NS}MCDAAssessment")))
    mcda_2 = set(g2.subjects(RDF.type, rdflib.URIRef(f"{RES_NS}MCDAAssessment")))
    assert mcda_1.isdisjoint(mcda_2)


def test_l_unsupported_input_and_withheld_observation_rejected():
    from tourism_ssdss.export.adapter import SpatialObservationInput, TSVOResultsPayload
    from tourism_ssdss.export.tsvo_graph import TSVOGraphBuilder

    df = pd.DataFrame([
        _row("GN1", business_density_Accommodation=1.0),
        _row("GN2", business_density_Accommodation=4.0),
        _row("GN3", data_quality_flag="LIMITED_BUSINESS_COVERAGE"),
    ])
    wf = SuitabilityWorkflow.create_default("ontology")
    res = wf.evaluate(
        LoadResult(df, "mem.csv", "1.0.0"),
        _quality(total=3, run_id="snap_err"),
        "Accommodation",
        scenario_id="baseline_equal_weight_v2",
    )

    # 1. Withheld GN observation rejected
    bad_ctx_withheld = EvaluationExportContext(
        run_id="r1",
        run_timestamp=res.export_context.run_timestamp,
        dataset_version_id="snap_err",
        business_category="Accommodation",
        rule_set_iri=res.export_context.rule_set_iri,
        scenario_id="baseline_equal_weight_v2",
        scenario_version="2.0.0",
        spatial_observations=(SpatialObservationInput("GN3", "distance_to_main_road_m", 100.0),),
    )
    with pytest.raises(ExportError, match="withheld"):
        build_export_payload(res, context=bad_ctx_withheld)

    # 2. NaN observation rejected
    bad_ctx_nan = EvaluationExportContext(
        run_id="r1",
        run_timestamp=res.export_context.run_timestamp,
        dataset_version_id="snap_err",
        business_category="Accommodation",
        rule_set_iri=res.export_context.rule_set_iri,
        scenario_id="baseline_equal_weight_v2",
        scenario_version="2.0.0",
        spatial_observations=(SpatialObservationInput("GN1", "distance_to_main_road_m", float("nan")),),
    )
    with pytest.raises(ExportError, match="Missing numeric value"):
        build_export_payload(res, context=bad_ctx_nan)

    # 3. Conflicting observation values rejected
    bad_ctx_conflict = EvaluationExportContext(
        run_id="r1",
        run_timestamp=res.export_context.run_timestamp,
        dataset_version_id="snap_err",
        business_category="Accommodation",
        rule_set_iri=res.export_context.rule_set_iri,
        scenario_id="baseline_equal_weight_v2",
        scenario_version="2.0.0",
        spatial_observations=(
            SpatialObservationInput("GN1", "distance_to_main_road_m", 100.0),
            SpatialObservationInput("GN1", "distance_to_main_road_m", 200.0),
        ),
    )
    with pytest.raises(ExportError, match="Conflicting values"):
        build_export_payload(res, context=bad_ctx_conflict)

    # 4. Unsupported input_key rejected by graph builder
    bad_payload = TSVOResultsPayload(
        run_id="r1",
        run_timestamp=datetime.now(timezone.utc),
        dataset_version_id="snap_err",
        business_category="Accommodation",
        rule_set_iri=f"{DEC_NS}AccommodationRuleSet_v0_1",
        scenario_id="baseline_equal_weight_v2",
        scenario_version="2.0.0",
        readiness_policy_id="accommodation_readiness",
        readiness_policy_version="1.0.0",
        scored_records=(),
        readiness_outcomes=(),
        spatial_observations=(SpatialObservationInput("GN1", "unmapped_col", 12.0),),
    )
    with pytest.raises(ExportError, match="Unsupported spatial observation input_key"):
        TSVOGraphBuilder().build(bad_payload)


def test_m_real_weligama_dataset_observations_and_competition_sparql(tmp_path):
    dataset_path = PROJECT_ROOT / "data" / "processed" / "gn_master_dataset" / "gn_master_dataset.csv"
    if not dataset_path.exists():
        pytest.skip("Real Weligama master dataset not available.")

    ttl_path = tmp_path / "weligama_ext.ttl"
    proc = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "run_suitability_workflow.py"),
            "--business-category", "Accommodation",
            "--scenario-id", "baseline_equal_weight_v2",
            "--dataset-path", str(dataset_path),
            "--run-id", "run_weligama_ext_test",
            "--export-ttl",
            "--export-path", str(ttl_path),
        ],
        cwd=PROJECT_ROOT,
        text=True,
        capture_output=True,
    )
    assert proc.returncode == 0, proc.stderr
    g = _parse_ttl(ttl_path)

    obs_subjects = list(g.subjects(RDF.type, rdflib.URIRef(f"{TSVO_NS}SpatialMeasureObservation")))
    assert len(obs_subjects) == 94  # 47 ready GNs * 2 accessibility inputs

    comp_rows = list(g.query(QUERY_COMP_TEMPLATE))
    assert len(comp_rows) == 4

    # Verify LK3239005 values match the CSV
    raw_df = pd.read_csv(dataset_path)
    lk_row = raw_df[raw_df["gn_id"] == "LK3239005"].iloc[0]
    obs_rows = list(g.query(QUERY_OBS_TEMPLATE % "LK3239005"))
    assert len(obs_rows) == 2
    by_type = {str(r.measureType): Decimal(str(r.value)) for r in obs_rows}
    assert by_type[f"{TSVO_NS}NearestMainRoadDistance"] == Decimal(str(lk_row["distance_to_main_road_m"]))
    assert by_type[f"{TSVO_NS}NearestBusStationDistance"] == Decimal(str(lk_row["distance_to_bus_station_m"]))

    # Withheld Thudella (LK3239220) has 0 observations linked as scoring evidence
    assert list(g.query(QUERY_OBS_TEMPLATE % "LK3239220")) == []

