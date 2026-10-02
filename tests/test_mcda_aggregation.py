import pytest
import pandas as pd
import numpy as np
from datetime import datetime

from tourism_ssdss.features.contracts import NormalisedFeatureSet, NormalisationBenchmark
from tourism_ssdss.mcda.contracts import ResolvedWeightSet
from tourism_ssdss.mcda.aggregation_engine import WeightedSumAggregationEngine

@pytest.fixture
def valid_norm_set():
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
        gate_report_ref="v1",
        normalisation_config_version="v1",
        snapshot_id="snap1",
        rule_set_id="r1",
        rule_set_version="v1",
        feature_definition_version="v1",
        generation_timestamp=datetime.utcnow()
    )

@pytest.fixture
def valid_resolved_weights():
    return ResolvedWeightSet(
        scenario_id="s1",
        scenario_version="1.0",
        aggregation_method="weighted_sum",
        configured_weights={"feat_A": 0.6, "feat_B": 0.4},
        selected_criteria=["feat_A", "feat_B"],
        positive_weight_active_criteria=["feat_A", "feat_B"],
        effective_weights={"feat_A": 0.6, "feat_B": 0.4},
        inactive_exclusions={},
        zero_weight_criteria=[],
        configured_weight_total=1.0,
        active_weight_total=1.0,
        weight_resolution_policy="renormalise_active",
        normalisation_ref="v1"
    )

def test_aggregate_exact_expected_scores(valid_norm_set, valid_resolved_weights):
    engine = WeightedSumAggregationEngine()
    result = engine.aggregate(valid_norm_set, valid_resolved_weights, "draft", "digest")
    
    scores = result.suitability_scores.set_index("gn_id")['suitability_score']
    # GN1: 1.0 * 0.6 + 0.0 * 0.4 = 0.6
    # GN2: 0.5 * 0.6 + 0.2 * 0.4 = 0.3 + 0.08 = 0.38
    
    assert np.isclose(scores["GN1"], 0.6)
    assert np.isclose(scores["GN2"], 0.38)
    
    # Contributions check
    contribs = result.contributions
    assert len(contribs) == 4
    gn1_featA = contribs[(contribs["gn_id"] == "GN1") & (contribs["feature_id"] == "feat_A")].iloc[0]
    assert np.isclose(gn1_featA["weighted_contribution"], 0.6)

def test_aggregate_duplicate_gns_rejected(valid_norm_set, valid_resolved_weights):
    valid_norm_set.normalised_df = pd.concat([valid_norm_set.normalised_df, valid_norm_set.normalised_df])
    engine = WeightedSumAggregationEngine()
    with pytest.raises(ValueError, match="Duplicate GN identities"):
        engine.aggregate(valid_norm_set, valid_resolved_weights, "draft")
        
def test_aggregate_missing_values_rejected(valid_norm_set, valid_resolved_weights):
    valid_norm_set.normalised_df.loc[0, "col_A"] = pd.NA
    engine = WeightedSumAggregationEngine()
    with pytest.raises(ValueError, match="Missing or non-finite value"):
        engine.aggregate(valid_norm_set, valid_resolved_weights, "draft")
        
def test_aggregate_z_score_rejected(valid_norm_set, valid_resolved_weights):
    valid_norm_set.benchmarks[0] = NormalisationBenchmark("feat_A", "col_A", "z_score", {"mean":0, "std":1}, 2, datetime.utcnow())
    engine = WeightedSumAggregationEngine()
    with pytest.raises(ValueError, match="uses 'z_score' normalisation"):
        engine.aggregate(valid_norm_set, valid_resolved_weights, "draft")

def test_aggregate_out_of_bounds_value_rejected(valid_norm_set, valid_resolved_weights):
    valid_norm_set.normalised_df.loc[0, "col_A"] = 1.01 # exceeding tolerance
    engine = WeightedSumAggregationEngine()
    with pytest.raises(ValueError, match="falls outside"):
        engine.aggregate(valid_norm_set, valid_resolved_weights, "draft")
        
def test_aggregate_pd_na_inactive_ignored(valid_norm_set, valid_resolved_weights):
    valid_norm_set.normalised_df["col_C"] = pd.NA
    valid_norm_set.benchmarks.append(
        NormalisationBenchmark("feat_C", "col_C", "min_max", {"min":0, "max":1}, 2, datetime.utcnow(), active_for_aggregation=False)
    )
    # inactive col_C is ignored because it's not in positive_weight_active_criteria
    engine = WeightedSumAggregationEngine()
    result = engine.aggregate(valid_norm_set, valid_resolved_weights, "draft")
    assert len(result.suitability_scores) == 2
