import pytest
import pandas as pd
from datetime import datetime
from unittest.mock import MagicMock

from tourism_ssdss.data.contracts import LoadResult, QualityReport
from tourism_ssdss.knowledge.contracts import RuleSet, FeatureDefinition
from tourism_ssdss.features.category_feature_deriver import CategoryFeatureDeriver, FeatureDerivationError

@pytest.fixture
def dummy_load_result():
    df = pd.DataFrame({
        "gn_id": ["GN1", "GN2"],
        "ds_id": ["DS1", "DS1"],
        "business_count_Accommodation": [10, 20],
        "business_count_Food": [5, 15],
        "distance_to_bus_station_m": [100.0, 200.0]
    })
    return LoadResult(df=df, source_file_path="dummy.csv", schema_version="1.0")

@pytest.fixture
def dummy_quality_report():
    return QualityReport(
        pipeline_run_id="run_123",
        generated_at=datetime.utcnow(),
        total_rows_checked=2,
        critical_issue_count=0,
        warning_issue_count=0,
        issues=[],
        overall_status="PASS",
        rule_set_version="1.0"
    )

@pytest.fixture
def dummy_rule_set():
    return RuleSet(
        rule_set_id="test_rules",
        version="1.0",
        status="active",
        proposed_business_category="Accommodation",
        direct_competitor_categories=["Accommodation", "Food"],
        complementary_business_categories=[],
        relevant_attraction_groups=[],
        applicable_accessibility_indicators=["distance_to_bus_station_m"],
        applicable_constraint_indicators=[]
    )

def test_derive_features_success(dummy_load_result, dummy_quality_report, dummy_rule_set):
    from tourism_ssdss.knowledge.taxonomy_mapper import UnresolvedTaxonomyMappingError
    mock_mapper = MagicMock()
    # Mock behavior
    def side_effect_resolve(label, metric, rule_id):
        if label == "Accommodation": return "business_count_Accommodation"
        if label == "Food": return "business_count_Food"
        raise UnresolvedTaxonomyMappingError("Unknown")
    mock_mapper.resolve_column.side_effect = side_effect_resolve
    mock_mapper.resolve_passthrough.return_value = "distance_to_bus_station_m"
    
    deriver = CategoryFeatureDeriver(taxonomy_mapper=mock_mapper)
    
    feature_defs = [
        FeatureDefinition(
            feature_id="comp_sum",
            output_column_name="feat_comp_sum",
            feature_family="competition",
            enabled=True,
            source_selector_type="direct_competitor_categories",
            aggregation_method="sum",
            expected_source_metric="count",
            description="",
            version="1.0"
        ),
        FeatureDefinition(
            feature_id="access",
            output_column_name="feat_access",
            feature_family="access",
            enabled=True,
            source_selector_type="applicable_accessibility_indicators",
            aggregation_method="passthrough",
            expected_source_metric="passthrough",
            description="",
            version="1.0"
        )
    ]
    
    res = deriver.derive_features(dummy_load_result, dummy_quality_report, dummy_rule_set, feature_defs)
    df_out = res.derived_features_df
    
    assert "gn_id" in df_out.columns
    assert "feat_comp_sum" in df_out.columns
    assert "feat_access" in df_out.columns
    
    # Check aggregation (GN1: 10 + 5 = 15, GN2: 20 + 15 = 35)
    assert df_out.loc[df_out["gn_id"] == "GN1", "feat_comp_sum"].iloc[0] == 15
    assert df_out.loc[df_out["gn_id"] == "GN2", "feat_comp_sum"].iloc[0] == 35
    
    # Check passthrough (GN1: 100.0)
    assert df_out.loc[df_out["gn_id"] == "GN1", "feat_access"].iloc[0] == 100.0
    
    # Check provenance
    assert res.snapshot_id == "run_123"
    assert res.rule_set_id == "test_rules"

def test_derive_fails_on_bad_quality(dummy_load_result, dummy_quality_report, dummy_rule_set):
    dummy_quality_report.overall_status = "FAIL"
    mock_mapper = MagicMock()
    deriver = CategoryFeatureDeriver(taxonomy_mapper=mock_mapper, allow_failed_quality=False)
    
    with pytest.raises(FeatureDerivationError):
        deriver.derive_features(dummy_load_result, dummy_quality_report, dummy_rule_set, [])

def test_missing_identity_column(dummy_load_result, dummy_quality_report, dummy_rule_set):
    dummy_load_result.df = dummy_load_result.df.drop(columns=["gn_id"])
    mock_mapper = MagicMock()
    deriver = CategoryFeatureDeriver(taxonomy_mapper=mock_mapper)
    
    with pytest.raises(FeatureDerivationError, match="Required identity column 'gn_id' missing"):
        deriver.derive_features(dummy_load_result, dummy_quality_report, dummy_rule_set, [])

def test_derive_features_context_fields(dummy_load_result, dummy_quality_report, dummy_rule_set):
    # Add a mock context field to the load result
    dummy_load_result.df["industrial_presence_flag"] = [False, True]
    
    mock_mapper = MagicMock()
    deriver = CategoryFeatureDeriver(taxonomy_mapper=mock_mapper)
    
    res = deriver.derive_features(
        dummy_load_result, dummy_quality_report, dummy_rule_set, [],
        required_context_fields=["industrial_presence_flag"]
    )
    
    df_out = res.derived_features_df
    assert "industrial_presence_flag" in df_out.columns
    assert list(df_out["industrial_presence_flag"]) == [False, True]
    assert tuple(res.required_context_fields) == ("industrial_presence_flag",)

def test_missing_context_field_raises(dummy_load_result, dummy_quality_report, dummy_rule_set):
    mock_mapper = MagicMock()
    deriver = CategoryFeatureDeriver(taxonomy_mapper=mock_mapper)
    
    with pytest.raises(FeatureDerivationError, match="Required context field 'missing_flag' missing from Data Layer LoadResult"):
        deriver.derive_features(
            dummy_load_result, dummy_quality_report, dummy_rule_set, [],
            required_context_fields=["missing_flag"]
        )
