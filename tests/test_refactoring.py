"""Compatibility and extension-boundary checks for the incremental refactoring."""
from dataclasses import replace
import hashlib
import subprocess
import sys
from unittest.mock import Mock

import pandas as pd
import pytest
import yaml

from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.exceptions import ConfigurationError
from tourism_ssdss.features.config import load_feature_configuration
from tourism_ssdss.features.contracts import NormalisationSpec
from tourism_ssdss.features.eligibility_normalisation_service import EligibilityAndNormalisationService
from tourism_ssdss.features.normalisation_engine import NormalisationEngine
from tourism_ssdss.features.service import FeatureDerivationService
from tourism_ssdss.knowledge.yaml_rule_provider import YAMLRuleProvider
from tourism_ssdss.mcda.aggregation_engine import WeightedSumAggregationEngine
from tourism_ssdss.mcda.service import MCDAService
from tourism_ssdss.mcda.weight_resolver import WeightResolver
from tourism_ssdss.mcda.yaml_provider import YamlScenarioProvider
from tourism_ssdss.utils.artifacts import load_pickle, save_pickle
from tourism_ssdss.utils.paths import CONFIGS_DIR, PROJECT_ROOT
from tourism_ssdss.workflow import SuitabilityWorkflow


def write_yaml(path, document):
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return path


@pytest.mark.parametrize("document, message", [
    ([], "root must be a mapping"),
    ({"features": {}}, "features must be a list"),
    ({"features": [{}]}, "string feature_id"),
    ({"features": [{"feature_id": "a"}, {"feature_id": "a"}]}, "duplicate feature_id"),
])
def test_configuration_rejects_ambiguous_documents(tmp_path, document, message):
    path = write_yaml(tmp_path / "features.yaml", document)
    with pytest.raises(ConfigurationError, match=message):
        load_feature_configuration(path)


def test_configuration_rejects_unknown_selector_with_source(tmp_path):
    document = yaml.safe_load((CONFIGS_DIR / "features/category_indicator_definitions.yaml").read_text())
    document["features"][0]["source_selector_type"] = "misspelled_competitors"
    path = write_yaml(tmp_path / "features.yaml", document)
    with pytest.raises(ConfigurationError, match="misspelled_competitors") as error:
        load_feature_configuration(path).feature_definitions()
    assert str(path) in str(error.value)


def test_normalisation_only_configuration_and_reload(tmp_path):
    path = write_yaml(tmp_path / "features.yaml", {
        "version": "custom", "missing_data_policy": {"constant_feature_policy_default": "neutral"},
        "features": [{"feature_id": "a", "direction": "cost", "method": "min_max"}],
    })
    service = EligibilityAndNormalisationService(feature_definitions_path=path)
    specs, version = service.load_normalisation_specs()
    assert version == "custom"
    assert specs[0].method_params == {"constant_feature_policy": "neutral"}
    document = yaml.safe_load(path.read_text())
    document["features"][0]["direction"] = "benefit"
    write_yaml(path, document)
    assert service.load_normalisation_specs()[0][0].direction == "benefit"


def test_injected_engines_are_used_without_replacement():
    provider, deriver, gates, normaliser = Mock(), Mock(), Mock(), Mock()
    feature_service = FeatureDerivationService(provider, deriver=deriver)
    feature_service.derive_features("Accommodation", Mock(), Mock())
    deriver.derive_features.assert_called_once()
    assert deriver.derive_features.call_args.kwargs["rule_set"] is provider.resolve_rules.return_value
    eligibility = EligibilityAndNormalisationService(gate_engine=gates, normalisation_engine=normaliser)
    derivation = Mock(feature_metadata={})
    report, result = eligibility.run_pipeline(derivation, "accommodation_gates_v0_1.yaml")
    assert report is gates.evaluate.return_value
    assert result is normaliser.process.return_value
    assert normaliser.process.call_args.kwargs["gate_report"] is report


@pytest.mark.parametrize("method", ["min_max", "z_score"])
@pytest.mark.parametrize("policy,value,active,neutral", [
    ("exclude_from_aggregation", None, False, None),
    ("neutral", 0.5, False, 0.5),
    ("zero", 0.0, True, None),
    ("one", 1.0, True, None),
])
def test_constant_policies_preserve_both_methods(method, policy, value, active, neutral):
    engine = NormalisationEngine()
    spec = NormalisationSpec("a", "cost", method, "v1", {"constant_feature_policy": policy})
    output, benchmark = engine._normalise_feature(pd.Series([7.0, 7.0]), "col_a", spec, 2)
    assert pd.isna(output) if value is None else output == value
    assert benchmark.constant_feature is True
    assert benchmark.active_for_aggregation is active
    assert benchmark.neutral_value == neutral


def test_min_max_preserves_large_integer_precision():
    values = pd.Series([2 ** 53, 2 ** 53 + 1, 2 ** 53 + 2], dtype="Int64")
    spec = NormalisationSpec("a", "benefit", "min_max", "v1")
    output, _ = NormalisationEngine()._normalise_feature(values, "col_a", spec, 3)
    assert output.tolist() == [0.0, 0.5, 1.0]


@pytest.fixture
def workflow_inputs(tmp_path):
    schema = write_yaml(tmp_path / "schema.yaml", {"version": "test-schema", "columns": {
        "pipeline_run_id": {"dtype": "string", "required": True},
        "gn_id": {"dtype": "string", "required": True},
        "ds_id": {"dtype": "string", "required": True},
        "industrial_presence_flag": {"dtype": "bool", "required": True},
        "business_density_Accommodation": {"dtype": "float64", "required": True},
        "data_quality_flag": {"dtype": "string", "required": True},
    }})
    features = write_yaml(tmp_path / "features.yaml", {
        "version": "1.0.0", "required_context_fields": ["industrial_presence_flag"],
        "features": [{
            "feature_id": "direct_competitor_density", "output_column_name": "feat_competitor_density",
            "feature_family": "competition", "source_selector_type": "direct_competitor_categories",
            "aggregation_method": "sum", "expected_source_metric": "density",
            "direction": "cost", "method": "min_max",
        }],
    })
    dss = write_yaml(tmp_path / "settings.yaml", {
        "version": "test-config", "drift_check_required_before_assessment_run": False,
        "sri_lanka_operational_bbox": {"min_lat": 5.91, "max_lat": 9.83, "min_lon": 79.52, "max_lon": 81.88},
    })
    rules = write_yaml(tmp_path / "validation.yaml", {"version": "test-validation"})
    df = pd.DataFrame({
        "pipeline_run_id": ["run1"] * 3, "gn_id": ["GN1", "GN2", "GN3"], "ds_id": ["DS1"] * 3,
        "industrial_presence_flag": [False, False, True], "business_density_Accommodation": [10.0, 20.0, 100.0],
        "data_quality_flag": ["upstream"] * 3,
    })
    dataset = tmp_path / "dataset.csv"
    df.to_csv(dataset, index=False)
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir()
    write_yaml(scenarios / "test.yaml", {
        "version": "v1", "display_name": "Test", "description": "Single competition criterion",
        "status": "draft", "weight_source": "test", "rationale": "Test",
        "criteria": [{"feature_id": "direct_competitor_density", "weight": 1.0}],
    })
    workflow = SuitabilityWorkflow(
        FeatureDerivationService(YAMLRuleProvider(), feature_definitions_path=features),
        EligibilityAndNormalisationService(feature_definitions_path=features),
        MCDAService(YamlScenarioProvider(scenarios), WeightResolver(), WeightedSumAggregationEngine()),
    )
    return workflow, dict(
        dataset_path=dataset, schema_config_path=schema, validation_rules_path=rules,
        dss_config_path=dss, snapshots_dir=tmp_path / "snapshots",
    )


def test_workflow_matches_manual_stages_and_preserves_snapshot_contents(workflow_inputs):
    workflow, options = workflow_inputs
    assessment, processing = workflow.run("Accommodation", "accommodation_gates_v0_1.yaml", "test", **options)
    assert processing.gate_report.count_passed == 2
    assert processing.gate_report.count_failed == 1
    assert processing.aggregation_result.suitability_scores.to_dict("list") == {
        "gn_id": ["GN1", "GN2"], "suitability_score": [1.0, 0.0],
    }
    manual = workflow.evaluate(assessment.load_result, assessment.quality_report, "Accommodation", "accommodation_gates_v0_1.yaml", "test")
    pd.testing.assert_frame_equal(manual.aggregation_result.contributions, processing.aggregation_result.contributions)
    repository = SnapshotRepository(options["snapshots_dir"])
    df, manifest, report = repository.load_snapshot(assessment.manifest.snapshot_id)
    assert df.data_quality_flag.tolist() == ["upstream"] * 3
    assert assessment.validated_df.data_quality_flag.tolist() == ["High"] * 3
    assert processing.derivation_result.snapshot_id == "run1"
    assert manifest.schema_config_path == str(options["schema_config_path"])
    assert manifest.dss_config_file_hash == hashlib.sha256(options["dss_config_path"].read_bytes()).hexdigest()
    assert manifest.schema_config_checksum_sha256 == hashlib.sha256(options["schema_config_path"].read_bytes()).hexdigest()
    reloaded = workflow.evaluate_snapshot(repository, manifest.snapshot_id, "Accommodation", "accommodation_gates_v0_1.yaml", "test")
    pd.testing.assert_frame_equal(reloaded.aggregation_result.suitability_scores, processing.aggregation_result.suitability_scores)


def test_failed_snapshot_remains_blocked_before_processing(workflow_inputs):
    workflow, options = workflow_inputs
    assessment = workflow.assessment_service.assess(**options)
    from tourism_ssdss.features.category_feature_deriver import FeatureDerivationError
    quality = replace(assessment.quality_report, overall_status="FAIL")
    with pytest.raises(FeatureDerivationError, match="overall_status='FAIL'"):
        workflow.evaluate(assessment.load_result, quality, "Accommodation", "accommodation_gates_v0_1.yaml", "test")


def test_existing_artifact_classes_roundtrip(workflow_inputs, tmp_path):
    workflow, options = workflow_inputs
    _, processing = workflow.run("Accommodation", "accommodation_gates_v0_1.yaml", "test", **options)
    for field, frame in [("derivation_result", "derived_features_df"), ("normalised_features", "normalised_df"), ("aggregation_result", "contributions")]:
        value = getattr(processing, field)
        reloaded = load_pickle(save_pickle(value, tmp_path / f"{field}.pkl"))
        assert type(reloaded) is type(value)
        pd.testing.assert_frame_equal(getattr(reloaded, frame), getattr(value, frame))


@pytest.mark.parametrize("runner", [
    "run_assessment.py", "run_feature_derivation.py", "run_eligibility_normalisation.py",
    "run_mcda_aggregation.py", "run_suitability_workflow.py", "verify_pipeline_config_alignment.py",
])
def test_runners_work_outside_repository_without_pythonpath(tmp_path, runner):
    import os
    environment = dict(os.environ)
    environment.pop("PYTHONPATH", None)
    result = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "scripts" / runner), "--help"],
        cwd=tmp_path, env=environment, text=True, capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout


def test_assessment_wrapper_can_be_loaded_by_file_path():
    import runpy
    namespace = runpy.run_path(str(PROJECT_ROOT / "scripts/run_assessment.py"))
    assert callable(namespace["run_assessment"])
