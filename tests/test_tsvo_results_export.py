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
from tourism_ssdss.data.repository import SnapshotRepository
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


def test_c_zero_ready_execution_exports_without_aggregation_result(tmp_path):
    df = pd.DataFrame([_row("GN_BAD", distance_to_bus_station_m=-5.0)])
    wf = SuitabilityWorkflow.create_default("ontology")
    ttl_path = tmp_path / "zero_ready.ttl"
    res = wf.evaluate(
        LoadResult(df, "mem.csv", "1.0.0"),
        _quality(total=1),
        "Accommodation",
        scenario_id="baseline_equal_weight_v2",
        run_id="run_zero",
        export_ttl_path=ttl_path,
    )
    assert res.aggregation_result is None
    g = _parse_ttl(ttl_path)
    assert len(list(g.subjects(RDF.type, rdflib.URIRef(f"{RES_NS}MCDAAssessment")))) == 0
    assert len(list(g.subjects(RDF.type, rdflib.URIRef(f"{RES_NS}EvidenceReadinessOutcome")))) == 1
    rows_b = list(g.query(QUERY_B_TEMPLATE % "GN_BAD"))
    assert len(rows_b) == 1
    assert str(rows_b[0].statusCode) == "INVALID_INPUT"
    assert str(rows_b[0].reasonCode) == "NEGATIVE_VALUE"
    assert str(rows_b[0].affectedInput) == "distance_to_bus_station_m"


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


def test_real_weligama_snapshot_export_and_cli(tmp_path):
    repo = SnapshotRepository()
    snap_id = repo.get_latest_snapshot_id()
    if snap_id is None:
        pytest.skip("No real snapshot available.")

    ttl_path = tmp_path / "weligama_cli.ttl"
    proc = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "run_suitability_workflow.py"),
            "--business-category", "Accommodation",
            "--scenario-id", "baseline_equal_weight_v2",
            "--run-id", "run_cli_verify",
            "--export-ttl",
            "--export-path", str(ttl_path),
        ],
        cwd=PROJECT_ROOT,
        text=True,
        capture_output=True,
    )
    assert proc.returncode == 0, proc.stderr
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
