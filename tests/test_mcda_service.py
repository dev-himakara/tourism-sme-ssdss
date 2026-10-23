import pytest
import pandas as pd
from datetime import datetime

from tourism_ssdss.mcda.service import MCDAService
from tourism_ssdss.mcda.contracts import ScenarioSpec, CriterionConfig
from tourism_ssdss.features.contracts import NormalisedFeatureSet, NormalisationBenchmark
from tourism_ssdss.mcda.scenario_provider import ScenarioProvider
from tourism_ssdss.mcda.weight_resolver import WeightResolver
from tourism_ssdss.mcda.aggregation_engine import WeightedSumAggregationEngine

class FakeScenarioProvider(ScenarioProvider):
    def __init__(self, spec: ScenarioSpec):
        self.spec = spec
        
    def load_scenario(self, scenario_id: str) -> ScenarioSpec:
        if scenario_id == self.spec.scenario_id:
            return self.spec
        raise FileNotFoundError()
        
    def list_scenarios(self):
        return [self.spec.scenario_id]

@pytest.fixture
def dummy_norm_set():
    df = pd.DataFrame({
        "gn_id": ["GN1", "GN2"],
        "col_A": [1.0, 0.5],
        "col_B": [0.0, 0.2]
    })
    
    return NormalisedFeatureSet(
        normalised_df=df,
        benchmarks=[
            NormalisationBenchmark("feat_A", "col_A", "min_max", {"min":0, "max":1}, 2, datetime.utcnow()),
            NormalisationBenchmark("feat_B", "col_B", "min_max", {"min":0, "max":1}, 2, datetime.utcnow()),
        ],
        gate_report_ref="v1", normalisation_artifact_id="art1",
        normalisation_config_version="v1",
        snapshot_id="snap1", business_category="Accommodation",
        rule_set_id="accommodation_rules",
        rule_set_version="v1",
        feature_definition_version="v1",
        generation_timestamp=datetime.utcnow()
    )

def test_service_with_fake_provider(dummy_norm_set):
    spec = ScenarioSpec(
        scenario_id="fake_s1",
        version="1.0",
        display_name="Fake",
        description="Fake",
        proposed_business_category="Accommodation",
        status="draft",
        aggregation_method="weighted_sum",
        weight_source="fake",
        rationale="fake",
        criteria=[
            CriterionConfig("feat_A", 0.6),
            CriterionConfig("feat_B", 0.4)
        ]
    )
    
    provider = FakeScenarioProvider(spec)
    service = MCDAService(provider, WeightResolver(), WeightedSumAggregationEngine())
    
    result = service.evaluate_scenario("fake_s1", dummy_norm_set)
    
    assert len(result.suitability_scores) == 2
    assert result.scenario_id == "fake_s1"
    
def test_two_scenarios_sharing_unchanged_norm_artifact(dummy_norm_set):
    spec1 = ScenarioSpec(
        scenario_id="s1", version="1.0", display_name="S1", description="S1", proposed_business_category="Accommodation",
        status="draft", aggregation_method="weighted_sum", weight_source="fake", rationale="fake",
        criteria=[CriterionConfig("feat_A", 1.0)]
    )
    spec2 = ScenarioSpec(
        scenario_id="s2", version="1.0", display_name="S2", description="S2", proposed_business_category="Accommodation",
        status="draft", aggregation_method="weighted_sum", weight_source="fake", rationale="fake",
        criteria=[CriterionConfig("feat_B", 1.0)]
    )
    
    # Store initial state of norm_set
    initial_df_copy = dummy_norm_set.normalised_df.copy()
    
    provider = FakeScenarioProvider(spec1)
    service1 = MCDAService(provider, WeightResolver(), WeightedSumAggregationEngine())
    res1 = service1.evaluate_scenario("s1", dummy_norm_set)
    
    provider.spec = spec2
    service2 = MCDAService(provider, WeightResolver(), WeightedSumAggregationEngine())
    res2 = service2.evaluate_scenario("s2", dummy_norm_set)
    
    # Verify outputs are different based on weights
    gn1_s1 = res1.suitability_scores[res1.suitability_scores["gn_id"] == "GN1"]["suitability_score"].iloc[0] # feat_A is 1.0
    gn1_s2 = res2.suitability_scores[res2.suitability_scores["gn_id"] == "GN1"]["suitability_score"].iloc[0] # feat_B is 0.0
    
    assert gn1_s1 == 1.0
    assert gn1_s2 == 0.0
    
    # Verify norm artifact was not changed
    pd.testing.assert_frame_equal(dummy_norm_set.normalised_df, initial_df_copy)

def test_category_mismatch_rejected(dummy_norm_set):
    dummy_norm_set.business_category = "Accommodation"
    
    # Prove that renaming rule_set_id does NOT break compatibility
    dummy_norm_set.rule_set_id = "some_arbitrary_name"
    
    spec_valid = ScenarioSpec(
        scenario_id="s_valid", version="1.0", display_name="Valid", description="S1", 
        proposed_business_category="Accommodation", # Matching category
        status="draft", aggregation_method="weighted_sum", weight_source="fake", rationale="fake",
        criteria=[CriterionConfig("feat_A", 1.0)]
    )
    provider_valid = FakeScenarioProvider(spec_valid)
    service_valid = MCDAService(provider_valid, WeightResolver(), WeightedSumAggregationEngine())
    # Should not raise
    service_valid.evaluate_scenario("s_valid", dummy_norm_set)
    
    # Prove that different category IS rejected
    spec_invalid = ScenarioSpec(
        scenario_id="s_invalid", version="1.0", display_name="Invalid", description="S1", 
        proposed_business_category="Food_Beverage", # Different category
        status="draft", aggregation_method="weighted_sum", weight_source="fake", rationale="fake",
        criteria=[CriterionConfig("feat_A", 1.0)]
    )
    provider_invalid = FakeScenarioProvider(spec_invalid)
    service_invalid = MCDAService(provider_invalid, WeightResolver(), WeightedSumAggregationEngine())
    
    with pytest.raises(ValueError, match="Category mismatch"):
        service_invalid.evaluate_scenario("s_invalid", dummy_norm_set)
