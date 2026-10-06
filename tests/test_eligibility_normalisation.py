import pytest
import pandas as pd
from datetime import datetime
import json
from pathlib import Path

from tourism_ssdss.features.contracts import (
    GateRule, GateResult, GateReport, NormalisationSpec, NormalisationBenchmark, NormalisedFeatureSet
)
from tourism_ssdss.knowledge.contracts import DerivationResult
from tourism_ssdss.features.eligibility_gate_engine import EligibilityGateEngine
from tourism_ssdss.features.normalisation_engine import NormalisationEngine
from tourism_ssdss.knowledge.gate_rule_provider import GateConfigProvider, GateConfigError
from tourism_ssdss.features.eligibility_normalisation_service import EligibilityAndNormalisationService

# --- Tests for GateConfigProvider ---

def test_gate_config_provider_valid(tmp_path):
    # Setup mock schema and gate config
    schema_path = tmp_path / "schema.yaml"
    schema_path.write_text("columns:\n  industrial_presence_flag:\n    dtype: bool\n")
    
    gate_dir = tmp_path / "gates"
    gate_dir.mkdir()
    gate_file = gate_dir / "valid_gates.yaml"
    gate_file.write_text("""
version: '1.0'
proposed_business_category: 'test'
rules:
  - rule_id: r1
    field: industrial_presence_flag
    operator: equals
    threshold: false
""")
    
    provider = GateConfigProvider(gates_dir=gate_dir, schema_path=schema_path)
    rules = provider.load_gate_rules("valid_gates.yaml")
    
    assert len(rules) == 1
    assert rules[0].rule_id == "r1"
    assert rules[0].operator == "equals"
    assert rules[0].threshold == False

def test_gate_config_provider_unknown_operator(tmp_path):
    schema_path = tmp_path / "schema.yaml"
    schema_path.write_text("columns:\n  field1:\n    dtype: int\n")
    
    gate_dir = tmp_path / "gates"
    gate_dir.mkdir()
    gate_file = gate_dir / "bad_op.yaml"
    gate_file.write_text("""
rules:
  - rule_id: r1
    field: field1
    operator: magic_equals
    threshold: 10
""")
    provider = GateConfigProvider(gates_dir=gate_dir, schema_path=schema_path)
    with pytest.raises(GateConfigError, match="Invalid operator"):
        provider.load_gate_rules("bad_op.yaml")

def test_gate_config_provider_absent_field(tmp_path):
    schema_path = tmp_path / "schema.yaml"
    schema_path.write_text("columns:\n  field1:\n    dtype: int\n")
    
    gate_dir = tmp_path / "gates"
    gate_dir.mkdir()
    gate_file = gate_dir / "bad_field.yaml"
    gate_file.write_text("""
rules:
  - rule_id: r1
    field: unknown_field
    operator: equals
    threshold: 10
""")
    provider = GateConfigProvider(gates_dir=gate_dir, schema_path=schema_path)
    with pytest.raises(GateConfigError, match="is not present in schema"):
        provider.load_gate_rules("bad_field.yaml")

def test_gate_config_provider_duplicate_rule(tmp_path):
    schema_path = tmp_path / "schema.yaml"
    schema_path.write_text("columns:\n  field1:\n    dtype: int\n")
    
    gate_dir = tmp_path / "gates"
    gate_dir.mkdir()
    gate_file = gate_dir / "dup.yaml"
    gate_file.write_text("""
rules:
  - rule_id: r1
    field: field1
    operator: equals
    threshold: 10
  - rule_id: r1
    field: field1
    operator: equals
    threshold: 11
""")
    provider = GateConfigProvider(gates_dir=gate_dir, schema_path=schema_path)
    with pytest.raises(GateConfigError, match="Duplicate rule_id"):
        provider.load_gate_rules("dup.yaml")


# --- Tests for EligibilityGateEngine ---

@pytest.fixture
def sample_derivation_result():
    df = pd.DataFrame({
        "gn_id": ["GN1", "GN2", "GN3"],
        "ds_id": ["DS1", "DS1", "DS2"],
        "feat_test": [10.0, 20.0, 30.0],
        "industrial_presence_flag": [False, True, False],
        "attraction_dist": [1.5, 5.0, 10.0]
    })
    return DerivationResult(
        derived_features_df=df,
        feature_metadata={"feat_test": {"feature_id": "feat_test"}},
        snapshot_id="snap1", proposed_business_category="Accommodation",
        source_schema_version="1",
        rule_set_id="rule1",
        rule_set_version="1",
        provider_type="mock",
        feature_definition_version="1",
        derivation_timestamp=datetime.utcnow()
    )

def test_eligibility_gate_engine_eval(sample_derivation_result):
    rules = [
        GateRule("r1", "industrial_presence_flag", "equals", False, "hard_exclude", "Industrial", "v1"),
        GateRule("r2", "attraction_dist", "less_than", 3.0, "hard_exclude", "Too far", "v1")
    ]
    engine = EligibilityGateEngine()
    
    # Check input size
    original_size = len(sample_derivation_result.derived_features_df)
    
    report = engine.evaluate(sample_derivation_result, rules, "cfg1", "v1")
    
    assert report.total_gns == 3
    assert report.count_passed == 1 # GN1 passes both
    assert report.count_failed == 2 # GN2 fails r1, r2; GN3 fails r2
    
    # GN1
    assert report.results[0].passed == True
    # GN2
    assert report.results[1].passed == False
    assert len(report.results[1].failed_rules) == 2 # Fails both!
    assert report.results[1].failed_rules[0]["rule_id"] == "r1"
    assert report.results[1].failed_rules[0]["actual_value"] == True
    assert report.results[1].failed_rules[1]["rule_id"] == "r2"
    assert report.results[1].failed_rules[1]["actual_value"] == 5.0
    
    # GN3
    assert report.results[2].passed == False
    assert len(report.results[2].failed_rules) == 1
    assert report.results[2].failed_rules[0]["rule_id"] == "r2"
    
    # Check mutation
    assert len(sample_derivation_result.derived_features_df) == original_size


# --- Tests for NormalisationEngine ---

@pytest.fixture
def simple_derivation_result():
    df = pd.DataFrame({
        "gn_id": ["GN1", "GN2", "GN3", "GN4_OUTLIER"],
        "ds_id": ["DS1", "DS1", "DS2", "DS2"],
        "feat_a": [10.0, 50.0, 90.0, 1000.0], # Benefit
        "feat_b": [20.0, 10.0, 5.0, -500.0]   # Cost
    })
    return DerivationResult(
        derived_features_df=df,
        feature_metadata={
            "feat_a": {"feature_id": "f_a"},
            "feat_b": {"feature_id": "f_b"}
        },
        snapshot_id="snap1", proposed_business_category="Accommodation",
        source_schema_version="1",
        rule_set_id="rule1",
        rule_set_version="1",
        provider_type="mock",
        feature_definition_version="1",
        derivation_timestamp=datetime.utcnow()
    )

@pytest.fixture
def mock_gate_report():
    return GateReport(
        total_gns=4, count_passed=3, count_failed=1,
        results=[
            GateResult("GN1", "DS1", True, [], "v1", datetime.utcnow()),
            GateResult("GN2", "DS1", True, [], "v1", datetime.utcnow()),
            GateResult("GN3", "DS2", True, [], "v1", datetime.utcnow()),
            GateResult("GN4_OUTLIER", "DS2", False, [{"rule_id":"r1"}], "v1", datetime.utcnow()),
        ],
        gate_config_id="c1", gate_config_version="v1", snapshot_id="snap1",
        rule_set_id="r1", rule_set_version="1", feature_definition_version="1",
        generation_timestamp=datetime.utcnow()
    )

def test_normalisation_min_max(simple_derivation_result, mock_gate_report):
    specs = [
        NormalisationSpec("f_a", "benefit", "min_max", "v1"),
        NormalisationSpec("f_b", "cost", "min_max", "v1")
    ]
    engine = NormalisationEngine()
    result = engine.process(simple_derivation_result, mock_gate_report, specs, "v1")
    
    df = result.normalised_df
    
    # GN4 should be excluded completely
    assert "GN4_OUTLIER" not in df["gn_id"].values
    assert len(df) == 3
    
    # feat_a is benefit. min=10, max=90.
    # GN1: (10-10)/(90-10) = 0
    # GN2: (50-10)/80 = 0.5
    # GN3: (90-10)/80 = 1.0
    assert df[df["gn_id"]=="GN1"]["feat_a"].iloc[0] == 0.0
    assert df[df["gn_id"]=="GN2"]["feat_a"].iloc[0] == 0.5
    assert df[df["gn_id"]=="GN3"]["feat_a"].iloc[0] == 1.0
    
    # feat_b is cost. min=5, max=20.
    # GN1: (20-20)/(20-5) = 0
    # GN2: (20-10)/15 = 0.666...
    # GN3: (20-5)/15 = 1.0
    assert df[df["gn_id"]=="GN1"]["feat_b"].iloc[0] == 0.0
    assert abs(df[df["gn_id"]=="GN2"]["feat_b"].iloc[0] - 0.6666) < 0.001
    assert df[df["gn_id"]=="GN3"]["feat_b"].iloc[0] == 1.0
    
    # Benchmark check
    bm_a = next(b for b in result.benchmarks if b.feature_id == "f_a")
    assert bm_a.benchmark_values["max"] == 90.0
    assert bm_a.eligible_gn_count == 3

def test_normalisation_z_score(simple_derivation_result, mock_gate_report):
    specs = [
        NormalisationSpec("f_a", "benefit", "z_score", "v1"),
        NormalisationSpec("f_b", "cost", "z_score", "v1")
    ]
    engine = NormalisationEngine()
    result = engine.process(simple_derivation_result, mock_gate_report, specs, "v1")
    
    df = result.normalised_df
    
    # feat_a: values are 10, 50, 90. Mean = 50. Std = 40.
    # GN1: (10-50)/40 = -1.0
    # GN2: 0.0
    # GN3: 1.0
    assert df[df["gn_id"]=="GN1"]["feat_a"].iloc[0] == -1.0
    assert df[df["gn_id"]=="GN2"]["feat_a"].iloc[0] == 0.0
    assert df[df["gn_id"]=="GN3"]["feat_a"].iloc[0] == 1.0
    
    # feat_b is cost. Inverted Z-score: -(val - mean)/std
    # values: 20, 10, 5. Mean: 11.666, Std: 7.637
    mean_b = df["feat_b"].mean() # No, wait, df here is out_df which is normalised!
    
    # Let's check from the engine
    val_b_gn1 = result.normalised_df[result.normalised_df["gn_id"]=="GN1"]["feat_b"].iloc[0]
    assert val_b_gn1 < 0 # cost of 20 is higher than mean, so it should have negative z-score when inverted
    
def test_normalisation_empty_eligible_raises(simple_derivation_result):
    report = GateReport(0, 0, 0, [], "c", "v", "s", "r", "v", "f", datetime.utcnow())
    engine = NormalisationEngine()
    with pytest.raises(ValueError, match="Eligible GN set is empty"):
        engine.process(simple_derivation_result, report, [], "v1")

def test_normalisation_constant_feature(simple_derivation_result, mock_gate_report):
    # Set feature a to be constant
    simple_derivation_result.derived_features_df["feat_a"] = 100.0
    
    # Test exclude_from_aggregation
    specs = [
        NormalisationSpec("f_a", "benefit", "min_max", "v1", method_params={"constant_feature_policy": "exclude_from_aggregation"}),
        NormalisationSpec("f_b", "cost", "min_max", "v1")
    ]
    engine = NormalisationEngine()
    result = engine.process(simple_derivation_result, mock_gate_report, specs, "v1")
    assert pd.isna(result.normalised_df["feat_a"].iloc[0])
    bm = next(b for b in result.benchmarks if b.feature_id == "f_a")
    assert bm.constant_feature is True
    assert bm.constant_feature_policy == "exclude_from_aggregation"
    assert bm.active_for_aggregation is False
    assert bm.neutral_value is None

    # Test neutral
    specs[0] = NormalisationSpec("f_a", "benefit", "min_max", "v1", method_params={"constant_feature_policy": "neutral"})
    result = engine.process(simple_derivation_result, mock_gate_report, specs, "v1")
    assert result.normalised_df["feat_a"].iloc[0] == 0.5
    bm = next(b for b in result.benchmarks if b.feature_id == "f_a")
    assert bm.active_for_aggregation is False
    assert bm.neutral_value == 0.5

    # Test zero
    specs[0] = NormalisationSpec("f_a", "benefit", "min_max", "v1", method_params={"constant_feature_policy": "zero"})
    result = engine.process(simple_derivation_result, mock_gate_report, specs, "v1")
    assert result.normalised_df["feat_a"].iloc[0] == 0.0
    bm = next(b for b in result.benchmarks if b.feature_id == "f_a")
    assert bm.active_for_aggregation is True

    # Test one
    specs[0] = NormalisationSpec("f_a", "benefit", "min_max", "v1", method_params={"constant_feature_policy": "one"})
    result = engine.process(simple_derivation_result, mock_gate_report, specs, "v1")
    assert result.normalised_df["feat_a"].iloc[0] == 1.0
    bm = next(b for b in result.benchmarks if b.feature_id == "f_a")
    assert bm.active_for_aggregation is True

def test_normalisation_method_change(simple_derivation_result, mock_gate_report):
    specs_minmax = [
        NormalisationSpec("f_a", "benefit", "min_max", "v1"),
        NormalisationSpec("f_b", "cost", "min_max", "v1")
    ]
    specs_z = [
        NormalisationSpec("f_a", "benefit", "z_score", "v1"),
        NormalisationSpec("f_b", "cost", "z_score", "v1")
    ]
    engine = NormalisationEngine()
    res_mm = engine.process(simple_derivation_result, mock_gate_report, specs_minmax, "v1")
    res_z = engine.process(simple_derivation_result, mock_gate_report, specs_z, "v1")
    
    # Changing method changes output without code change
    assert res_mm.normalised_df["feat_a"].iloc[0] != res_z.normalised_df["feat_a"].iloc[0]

def test_context_fields_pass_through_unnormalised(simple_derivation_result, mock_gate_report):
    simple_derivation_result.derived_features_df["industrial_presence_flag"] = [False, True, False, True]
    
    specs = [
        NormalisationSpec("f_a", "benefit", "min_max", "v1"),
        NormalisationSpec("f_b", "cost", "min_max", "v1")
    ]
    engine = NormalisationEngine()
    result = engine.process(simple_derivation_result, mock_gate_report, specs, "v1")
    
    df = result.normalised_df
    assert "industrial_presence_flag" in df.columns
    assert list(df["industrial_presence_flag"]) == [False, True, False] # Only the 3 eligible GNs
    

# --- End-to-End Test ---
def test_end_to_end_pipeline(tmp_path, sample_derivation_result):
    # We will build a service, provide configs, and run.
    schema_path = tmp_path / "schema.yaml"
    schema_path.write_text("columns:\n  industrial_presence_flag:\n    dtype: bool\n  attraction_dist:\n    dtype: float\n")
    
    gate_dir = tmp_path / "gates"
    gate_dir.mkdir()
    gate_file = gate_dir / "test_gates.yaml"
    gate_file.write_text("""
version: '1.0'
proposed_business_category: 'test'
rules:
  - rule_id: r1
    field: industrial_presence_flag
    operator: equals
    threshold: false
""")
    
    feat_def_file = tmp_path / "features.yaml"
    feat_def_file.write_text("""
version: '1.0'
features:
  - feature_id: feat_test
    direction: benefit
    method: min_max
""")
    
    gate_provider = GateConfigProvider(gates_dir=gate_dir, schema_path=schema_path)
    service = EligibilityAndNormalisationService(
        gate_config_provider=gate_provider,
        feature_definitions_path=feat_def_file
    )
    
    # Modify derivation result to match feat_def
    df = sample_derivation_result.derived_features_df.copy()
    
    gate_report, norm_result = service.run_pipeline(sample_derivation_result, "test_gates.yaml")
    
    assert gate_report.count_passed == 2 # GN1, GN3 have false industrial presence
    assert len(norm_result.normalised_df) == 2
    assert "feat_test" in norm_result.normalised_df.columns
    # min is 10 (GN1), max is 30 (GN3).
    # GN1 should be 0.0, GN3 should be 1.0
    val_gn1 = norm_result.normalised_df[norm_result.normalised_df["gn_id"]=="GN1"]["feat_test"].iloc[0]
    val_gn3 = norm_result.normalised_df[norm_result.normalised_df["gn_id"]=="GN3"]["feat_test"].iloc[0]
    assert val_gn1 == 0.0
    assert val_gn3 == 1.0
