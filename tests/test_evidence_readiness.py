"""Tests for the configurable evidence-readiness gate and DSS integration."""
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

import pandas as pd
import pytest
import yaml

from tourism_ssdss.data.contracts import LoadResult, QualityReport
from tourism_ssdss.data.loader import load_gn_master_dataset
from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.features.contracts import ReadinessStatus
from tourism_ssdss.features.eligibility_gate_engine import EvidenceReadinessEvaluator
from tourism_ssdss.features.eligibility_normalisation_service import EligibilityAndNormalisationService
from tourism_ssdss.features.evidence_adapter import EvidenceAdapter
from tourism_ssdss.features.service import FeatureDerivationService
from tourism_ssdss.knowledge.gate_rule_provider import GateConfigError, GateConfigProvider
from tourism_ssdss.knowledge.yaml_rule_provider import YAMLRuleProvider
from tourism_ssdss.mcda.aggregation_engine import WeightedSumAggregationEngine
from tourism_ssdss.mcda.service import MCDAService
from tourism_ssdss.mcda.weight_resolver import WeightResolver
from tourism_ssdss.mcda.yaml_provider import YamlScenarioProvider
from tourism_ssdss.utils.paths import CONFIGS_DIR, DATA_SNAPSHOTS
from tourism_ssdss.workflow import SuitabilityWorkflow


def _accommodation_row(gn_id="GN1", ds_id="DS1", **overrides):
    row = {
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
    row.update(overrides)
    return row


def _make_workflow(gates_dir=None, schema_path=None):
    gate_provider = GateConfigProvider(gates_dir=gates_dir, schema_path=schema_path)
    return SuitabilityWorkflow(
        FeatureDerivationService(YAMLRuleProvider()),
        EligibilityAndNormalisationService(gate_config_provider=gate_provider),
        MCDAService(
            YamlScenarioProvider(CONFIGS_DIR / "scenarios"),
            WeightResolver(),
            WeightedSumAggregationEngine(),
        ),
    )


def _make_quality(run_id="run_test", total=2):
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


def test_a_b_c_d_readiness_outcomes_and_precedence():
    provider = GateConfigProvider()
    policy = provider.resolve_readiness_policy("Accommodation")
    df = pd.DataFrame([
        _accommodation_row("GN_READY"),
        _accommodation_row("GN_MISSING_REQ", distance_to_bus_station_m=None),
        _accommodation_row("GN_MISSING_OPT", distance_to_railway_station_m=None),
        _accommodation_row("GN_NEG_DIST", distance_to_main_road_m=-10.0),
        _accommodation_row("GN_FRAC_COUNT", business_count_Food_Beverage=1.5),
        _accommodation_row("GN_BOTH", distance_to_bus_station_m=None, distance_to_main_road_m=-5.0),
    ])
    load_res = LoadResult(df=df, source_file_path="mem.csv", schema_version="1.0.0")
    records = EvidenceAdapter().extract_pre_derivation_evidence(load_res, policy)
    results = {r.gn_id: r for r in EvidenceReadinessEvaluator().evaluate(policy, records, stage="pre_derivation")}

    assert results["GN_READY"].status == ReadinessStatus.READY_FOR_SCORING
    assert results["GN_READY"].reason_codes == ()

    assert results["GN_MISSING_REQ"].status == ReadinessStatus.INSUFFICIENT_EVIDENCE
    assert "MISSING_REQUIRED_INPUT" in results["GN_MISSING_REQ"].reason_codes
    assert "distance_to_bus_station_m" in results["GN_MISSING_REQ"].affected_inputs

    assert results["GN_MISSING_OPT"].status == ReadinessStatus.READY_FOR_SCORING

    assert results["GN_NEG_DIST"].status == ReadinessStatus.INVALID_INPUT
    assert "NEGATIVE_VALUE" in results["GN_NEG_DIST"].reason_codes
    assert "distance_to_main_road_m" in results["GN_NEG_DIST"].affected_inputs

    assert results["GN_FRAC_COUNT"].status == ReadinessStatus.INVALID_INPUT
    assert "NON_WHOLE_NUMBER" in results["GN_FRAC_COUNT"].reason_codes
    assert "business_count_Food_Beverage" in results["GN_FRAC_COUNT"].affected_inputs

    # Deterministic precedence: INVALID_INPUT wins over INSUFFICIENT_EVIDENCE while retaining all reasons
    assert results["GN_BOTH"].status == ReadinessStatus.INVALID_INPUT
    assert set(results["GN_BOTH"].reason_codes) == {"MISSING_REQUIRED_INPUT", "NEGATIVE_VALUE"}
    assert set(results["GN_BOTH"].affected_inputs) == {"distance_to_bus_station_m", "distance_to_main_road_m"}


def test_e_zero_count_valid_vs_limited_coverage():
    provider = GateConfigProvider()
    policy = provider.resolve_readiness_policy("Accommodation")
    df = pd.DataFrame([
        _accommodation_row("GN_VALID_ZERO", business_count_Food_Beverage=0, data_quality_flag="PASSED_VALIDATION"),
        _accommodation_row("GN_LIMITED_ZERO", business_count_Food_Beverage=0, data_quality_flag="LIMITED_BUSINESS_COVERAGE"),
    ])
    load_res = LoadResult(df=df, source_file_path="mem.csv", schema_version="1.0.0")
    records = EvidenceAdapter().extract_pre_derivation_evidence(load_res, policy)
    results = {r.gn_id: r for r in EvidenceReadinessEvaluator().evaluate(policy, records, stage="pre_derivation")}

    assert results["GN_VALID_ZERO"].status == ReadinessStatus.READY_FOR_SCORING
    assert results["GN_LIMITED_ZERO"].status == ReadinessStatus.INSUFFICIENT_EVIDENCE
    assert "LIMITED_SOURCE_COVERAGE" in results["GN_LIMITED_ZERO"].reason_codes
    assert "business_density_Accommodation" in results["GN_LIMITED_ZERO"].affected_inputs
    assert "business_count_Food_Beverage" in results["GN_LIMITED_ZERO"].affected_inputs


def test_f_coverage_warning_does_not_block_independent_inputs(tmp_path):
    doc = yaml.safe_load((CONFIGS_DIR / "gates" / "accommodation_readiness_v1_0.yaml").read_text(encoding="utf-8"))
    for check in doc["checks"]:
        check["requires_coverage"] = False
    policy_path = tmp_path / "no_cov_policy.yaml"
    policy_path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")

    policy = GateConfigProvider(gates_dir=tmp_path).resolve_readiness_policy("Accommodation", "no_cov_policy.yaml")
    df = pd.DataFrame([_accommodation_row("GN1", data_quality_flag="LIMITED_BUSINESS_COVERAGE")])
    load_res = LoadResult(df=df, source_file_path="mem.csv", schema_version="1.0.0")
    records = EvidenceAdapter().extract_pre_derivation_evidence(load_res, policy)
    res = EvidenceReadinessEvaluator().evaluate(policy, records, stage="pre_derivation")[0]

    assert res.status == ReadinessStatus.READY_FOR_SCORING
    assert any("LIMITED_BUSINESS_COVERAGE" in w for w in res.warnings)


def test_g_missing_and_unrecognized_coverage_follow_policy():
    provider = GateConfigProvider()
    policy = provider.resolve_readiness_policy("Accommodation")
    df = pd.DataFrame([
        _accommodation_row("GN_MISSING_COV", data_quality_flag=None),
        _accommodation_row("GN_UNKNOWN_COV", data_quality_flag="UNVERIFIED_SOURCE"),
    ])
    load_res = LoadResult(df=df, source_file_path="mem.csv", schema_version="1.0.0")
    records = EvidenceAdapter().extract_pre_derivation_evidence(load_res, policy)
    results = {r.gn_id: r for r in EvidenceReadinessEvaluator().evaluate(policy, records, stage="pre_derivation")}

    assert results["GN_MISSING_COV"].status == ReadinessStatus.INSUFFICIENT_EVIDENCE
    assert "MISSING_COVERAGE_METADATA" in results["GN_MISSING_COV"].reason_codes

    assert results["GN_UNKNOWN_COV"].status == ReadinessStatus.INSUFFICIENT_EVIDENCE
    assert "UNRECOGNIZED_COVERAGE_METADATA" in results["GN_UNKNOWN_COV"].reason_codes


@pytest.mark.parametrize("mutator,err_match", [
    (lambda d: d["checks"][0].__setitem__("check_type", "eval_python"), "Unsupported check_type"),
    (lambda d: d["checks"][0].__setitem__("min_value", 10) or d["checks"][0].__setitem__("max_value", 5), "min_value"),
    (lambda d: d["checks"][1].__setitem__("rule_id", d["checks"][0]["rule_id"]), "Duplicate rule_id"),
    (lambda d: d["checks"][0].__setitem__("input_key", "nonexistent_col"), "not present in schema"),
])
def test_h_malformed_policy_fails_before_scoring(tmp_path, mutator, err_match):
    doc = yaml.safe_load((CONFIGS_DIR / "gates" / "accommodation_readiness_v1_0.yaml").read_text(encoding="utf-8"))
    mutator(doc)
    (tmp_path / "bad_policy.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")

    provider = GateConfigProvider(gates_dir=tmp_path)
    with pytest.raises(GateConfigError, match=err_match):
        provider.resolve_readiness_policy("Accommodation", "bad_policy.yaml")


def test_h_unsupported_category_rejected():
    provider = GateConfigProvider()
    with pytest.raises(GateConfigError, match="No evidence-readiness policy configured"):
        provider.resolve_readiness_policy("Food_Beverage")


def test_i_absent_or_toggled_industrial_flag_produces_identical_results():
    workflow = _make_workflow()
    base_rows = [
        _accommodation_row("GN1", business_density_Accommodation=2.0),
        _accommodation_row("GN2", business_density_Accommodation=8.0),
    ]
    df_absent = pd.DataFrame(base_rows)
    df_false = df_absent.assign(industrial_presence_flag=[False, False])
    df_true = df_absent.assign(industrial_presence_flag=[True, True])

    scores = []
    for df in (df_absent, df_false, df_true):
        load_res = LoadResult(df=df, source_file_path="mem.csv", schema_version="1.0.0")
        res = workflow.evaluate(load_res, _make_quality(total=2), "Accommodation", scenario_id="baseline_equal_weight_v2")
        scores.append(res.assessment_output["suitability_score"].tolist())

    assert scores[0] == pytest.approx(scores[1])
    assert scores[0] == pytest.approx(scores[2])


def test_j_withheld_cases_visible_without_score_and_scorer_not_called_when_none_ready():
    workflow = _make_workflow()
    df = pd.DataFrame([
        _accommodation_row("GN_READY_1", business_density_Accommodation=1.0),
        _accommodation_row("GN_READY_2", business_density_Accommodation=5.0),
        _accommodation_row("GN_WITHHELD", data_quality_flag="LIMITED_BUSINESS_COVERAGE"),
    ])
    load_res = LoadResult(df=df, source_file_path="mem.csv", schema_version="1.0.0")
    res = workflow.evaluate(load_res, _make_quality(total=3), "Accommodation", scenario_id="baseline_equal_weight_v2")

    out = res.assessment_output.set_index("gn_id")
    assert res.readiness_report.count_ready == 2
    assert res.readiness_report.count_insufficient_evidence == 1
    assert out.loc["GN_WITHHELD", "readiness_status"] == ReadinessStatus.INSUFFICIENT_EVIDENCE
    assert pd.isna(out.loc["GN_WITHHELD", "suitability_score"])
    assert pd.isna(out.loc["GN_WITHHELD", "rank"])
    assert "GN_WITHHELD" not in res.aggregation_result.suitability_scores["gn_id"].values
    assert set(out.loc[["GN_READY_1", "GN_READY_2"], "rank"].tolist()) == {1, 2}

    # When zero cases are ready, scorer is never invoked
    mock_mcda = Mock()
    all_withheld_wf = SuitabilityWorkflow(
        FeatureDerivationService(YAMLRuleProvider()),
        EligibilityAndNormalisationService(),
        mock_mcda,
    )
    df_none = pd.DataFrame([_accommodation_row("GN_BAD", distance_to_bus_station_m=-1.0)])
    res_none = all_withheld_wf.evaluate(
        LoadResult(df=df_none, source_file_path="mem.csv", schema_version="1.0.0"),
        _make_quality(total=1),
        "Accommodation",
        scenario_id="baseline_equal_weight_v2",
    )
    mock_mcda.evaluate_scenario.assert_not_called()
    assert res_none.aggregation_result is None
    assert res_none.assessment_output.iloc[0]["readiness_status"] == ReadinessStatus.INVALID_INPUT
    assert pd.isna(res_none.assessment_output.iloc[0]["suitability_score"])


def test_k_config_only_change_updates_readiness_behavior(tmp_path):
    doc = yaml.safe_load((CONFIGS_DIR / "gates" / "accommodation_readiness_v1_0.yaml").read_text(encoding="utf-8"))
    for check in doc["checks"]:
        check["requires_coverage"] = False
    (tmp_path / "relaxed_policy.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")

    df = pd.DataFrame([
        _accommodation_row("GN0", business_density_Accommodation=0.5),
        _accommodation_row("GN1", business_density_Accommodation=1.0),
        _accommodation_row("GN2", business_density_Accommodation=5.0, data_quality_flag="LIMITED_BUSINESS_COVERAGE"),
    ])
    load_res = LoadResult(df=df, source_file_path="mem.csv", schema_version="1.0.0")

    strict_res = _make_workflow().evaluate(load_res, _make_quality(total=3), "Accommodation", scenario_id="baseline_equal_weight_v2")
    relaxed_res = _make_workflow(gates_dir=tmp_path).evaluate(
        load_res, _make_quality(total=3), "Accommodation", "relaxed_policy.yaml", scenario_id="baseline_equal_weight_v2"
    )

    assert strict_res.readiness_report.count_ready == 2
    assert relaxed_res.readiness_report.count_ready == 3


def test_l_same_cohort_scoring_matches_legacy_gate(tmp_path):
    feat_doc = yaml.safe_load((CONFIGS_DIR / "features" / "category_indicator_definitions.yaml").read_text(encoding="utf-8"))
    feat_doc["required_context_fields"] = ["industrial_presence_flag"]
    legacy_feat_path = tmp_path / "legacy_features.yaml"
    legacy_feat_path.write_text(yaml.safe_dump(feat_doc, sort_keys=False), encoding="utf-8")

    df = pd.DataFrame([
        _accommodation_row("GN1", business_density_Accommodation=1.0, industrial_presence_flag=False),
        _accommodation_row("GN2", business_density_Accommodation=4.0, industrial_presence_flag=False),
        _accommodation_row("GN3", business_density_Accommodation=9.0, industrial_presence_flag=False),
    ])
    load_res = LoadResult(df=df, source_file_path="mem.csv", schema_version="1.0.0")
    quality = _make_quality(total=3)

    legacy_wf = SuitabilityWorkflow(
        FeatureDerivationService(YAMLRuleProvider(), feature_definitions_path=legacy_feat_path),
        EligibilityAndNormalisationService(feature_definitions_path=legacy_feat_path),
        MCDAService(YamlScenarioProvider(CONFIGS_DIR / "scenarios"), WeightResolver(), WeightedSumAggregationEngine()),
    )
    legacy_res = legacy_wf.evaluate(load_res, quality, "Accommodation", "accommodation_gates_v0_1.yaml", "baseline_equal_weight_v2")
    readiness_res = _make_workflow().evaluate(load_res, quality, "Accommodation", None, "baseline_equal_weight_v2")

    pd.testing.assert_frame_equal(
        legacy_res.aggregation_result.suitability_scores,
        readiness_res.aggregation_result.suitability_scores,
    )


def test_real_gn_snapshot_accommodation_smoke():
    csv_path = Path("data/processed/gn_master_dataset/gn_master_dataset.csv")
    if not csv_path.exists():
        pytest.skip("Real GN master CSV not present.")
    load_res = load_gn_master_dataset(csv_path)
    quality = _make_quality(run_id=str(load_res.df["pipeline_run_id"].iloc[0]), total=len(load_res.df))
    res = _make_workflow().evaluate(load_res, quality, "Accommodation", scenario_id="baseline_equal_weight_v2")

    assert res.readiness_report.total_gns == 48
    assert res.readiness_report.count_ready == 47
    assert res.readiness_report.count_insufficient_evidence == 1
    assert res.readiness_report.count_invalid_input == 0

    out = res.assessment_output.set_index("gn_id")
    assert out.loc["LK3239220", "readiness_status"] == ReadinessStatus.INSUFFICIENT_EVIDENCE
    assert "LIMITED_SOURCE_COVERAGE" in out.loc["LK3239220", "reason_codes"]
    assert pd.isna(out.loc["LK3239220", "suitability_score"])
    assert pd.isna(out.loc["LK3239220", "rank"])
