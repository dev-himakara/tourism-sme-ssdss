import pytest
from datetime import datetime
import pandas as pd

from tourism_ssdss.mcda.contracts import ScenarioSpec, CriterionConfig
from tourism_ssdss.features.contracts import NormalisedFeatureSet, NormalisationBenchmark
from tourism_ssdss.mcda.weight_resolver import WeightResolver

@pytest.fixture
def dummy_scenario():
    return ScenarioSpec(
        scenario_id="test",
        version="1.0",
        display_name="Test",
        description="Test",
        proposed_business_category="Accommodation",
        status="draft",
        aggregation_method="weighted_sum",
        weight_source="test",
        rationale="test",
        criteria=[
            CriterionConfig("feat_A", 0.5),
            CriterionConfig("feat_B", 0.3),
            CriterionConfig("feat_C", 0.2)
        ]
    )

@pytest.fixture
def dummy_norm_set():
    return NormalisedFeatureSet(
        normalised_df=pd.DataFrame(),
        benchmarks=[
            NormalisationBenchmark("feat_A", "col_A", "min_max", {"min":0, "max":1}, 10, datetime.utcnow(), active_for_aggregation=True),
            NormalisationBenchmark("feat_B", "col_B", "min_max", {"min":0, "max":1}, 10, datetime.utcnow(), active_for_aggregation=True),
            NormalisationBenchmark("feat_C", "col_C", "min_max", {"min":0, "max":1}, 10, datetime.utcnow(), active_for_aggregation=True),
        ],
        gate_report_ref="v1", normalisation_artifact_id="art1",
        normalisation_config_version="v1",
        snapshot_id="snap1", business_category="Accommodation",
        rule_set_id="r1",
        rule_set_version="v1",
        feature_definition_version="v1",
        generation_timestamp=datetime.utcnow()
    )

def test_resolve_unchanged_weights(dummy_scenario, dummy_norm_set):
    resolver = WeightResolver()
    result = resolver.resolve(dummy_scenario, dummy_norm_set)
    
    assert result.configured_weight_total == 1.0
    assert result.active_weight_total == 1.0
    assert len(result.positive_weight_active_criteria) == 3
    assert result.effective_weights["feat_A"] == 0.5

def test_resolve_inactive_constant_feature(dummy_scenario, dummy_norm_set):
    dummy_norm_set.benchmarks[1] = NormalisationBenchmark(
        "feat_B", "col_B", "min_max", {"min":0, "max":0}, 10, datetime.utcnow(), 
        constant_feature=True, constant_feature_policy="exclude_from_aggregation", active_for_aggregation=False
    )
    
    resolver = WeightResolver()
    result = resolver.resolve(dummy_scenario, dummy_norm_set)
    
    assert "feat_B" in result.inactive_exclusions
    assert len(result.positive_weight_active_criteria) == 2
    assert result.active_weight_total == 0.7
    # Renormalised
    assert result.effective_weights["feat_A"] == 0.5 / 0.7
    assert result.effective_weights["feat_C"] == 0.2 / 0.7

def test_resolve_neutral_policy_inactive(dummy_scenario, dummy_norm_set):
    dummy_norm_set.benchmarks[2] = NormalisationBenchmark(
        "feat_C", "col_C", "min_max", {"min":0, "max":0}, 10, datetime.utcnow(), 
        constant_feature=True, constant_feature_policy="neutral", active_for_aggregation=False, neutral_value=0.5
    )
    
    resolver = WeightResolver()
    result = resolver.resolve(dummy_scenario, dummy_norm_set)
    
    assert "feat_C" in result.inactive_exclusions
    assert "feat_C" not in result.effective_weights

@pytest.mark.parametrize("constant_policy", ["zero", "one"])
def test_resolve_explicit_constant_policies_remain_active(dummy_scenario, dummy_norm_set, constant_policy):
    dummy_norm_set.benchmarks[1] = NormalisationBenchmark(
        "feat_B", "col_B", "min_max", {"min":0, "max":0}, 10, datetime.utcnow(), 
        constant_feature=True, constant_feature_policy=constant_policy, active_for_aggregation=True
    )
    
    resolver = WeightResolver()
    result = resolver.resolve(dummy_scenario, dummy_norm_set)
    
    assert "feat_B" not in result.inactive_exclusions
    assert "feat_B" in result.effective_weights

def test_resolve_zero_weight_criterion():
    scenario = ScenarioSpec(
        scenario_id="test", version="1.0", display_name="Test", description="Test",
        proposed_business_category="Accommodation", status="draft", aggregation_method="weighted_sum",
        weight_source="test", rationale="test",
        criteria=[
            CriterionConfig("feat_A", 1.0),
            CriterionConfig("feat_B", 0.0)
        ]
    )
    norm_set = NormalisedFeatureSet(
        normalised_df=pd.DataFrame(),
        benchmarks=[
            NormalisationBenchmark("feat_A", "col_A", "min_max", {"min":0, "max":1}, 10, datetime.utcnow(), active_for_aggregation=True),
            NormalisationBenchmark("feat_B", "col_B", "min_max", {"min":0, "max":1}, 10, datetime.utcnow(), active_for_aggregation=True),
        ],
        gate_report_ref="v1", normalisation_artifact_id="art1", normalisation_config_version="v1", snapshot_id="snap1", business_category="Accommodation",
        rule_set_id="r1", rule_set_version="v1", feature_definition_version="v1", generation_timestamp=datetime.utcnow()
    )
    
    resolver = WeightResolver()
    result = resolver.resolve(scenario, norm_set)
    
    assert "feat_B" in result.zero_weight_criteria
    assert "feat_B" not in result.effective_weights
    assert result.effective_weights["feat_A"] == 1.0

def test_resolve_all_active_inactive_raises_error(dummy_scenario, dummy_norm_set):
    dummy_norm_set.benchmarks[:] = [
        NormalisationBenchmark(bm.feature_id, bm.column_name, bm.method, bm.benchmark_values, bm.eligible_gn_count, bm.computed_at, bm.constant_feature, bm.constant_feature_policy, False, bm.neutral_value, bm.warning_message)
        for bm in dummy_norm_set.benchmarks
    ]
        
    resolver = WeightResolver()
    with pytest.raises(ValueError, match="No positive-weight active criteria remaining"):
        resolver.resolve(dummy_scenario, dummy_norm_set)

def test_resolve_missing_benchmark_raises_error(dummy_scenario, dummy_norm_set):
    dummy_norm_set.benchmarks.pop(0) # Remove feat_A
    
    resolver = WeightResolver()
    with pytest.raises(ValueError, match="is missing from normalisation metadata"):
        resolver.resolve(dummy_scenario, dummy_norm_set)

def test_invalid_weights_rejected(dummy_scenario, dummy_norm_set):
    dummy_scenario.criteria[0] = CriterionConfig("feat_A", -0.1)
    
    resolver = WeightResolver()
    with pytest.raises(ValueError, match="must be finite and non-negative"):
        resolver.resolve(dummy_scenario, dummy_norm_set)
