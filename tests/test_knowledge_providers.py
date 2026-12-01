import pytest
import tempfile
import shutil
import pandas as pd
import yaml
from pathlib import Path

from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.knowledge.yaml_rule_provider import YAMLRuleProvider
from tourism_ssdss.knowledge.ontology_rule_provider import OntologyRuleProvider
from tourism_ssdss.knowledge.contracts import RuleNotFoundError, RuleValidationError
from tourism_ssdss.utils.paths import CONFIGS_DIR
from tourism_ssdss.workflow import SuitabilityWorkflow

@pytest.fixture
def temp_rules_dir():
    with tempfile.TemporaryDirectory() as d:
        yield Path(d)

def test_yaml_rule_provider_valid(temp_rules_dir):
    rule_data = {
        "rule_set_id": "test_rules",
        "version": "1.0.0",
        "status": "draft",
        "proposed_business_category": "TestCat",
        "direct_competitor_categories": ["CompA"],
        "complementary_business_categories": [],
        "relevant_attraction_groups": [],
        "applicable_accessibility_indicators": [],
        "applicable_constraint_indicators": []
    }
    with open(temp_rules_dir / "testcat_v1_0_0.yaml", "w") as f:
        yaml.dump(rule_data, f)
        
    provider = YAMLRuleProvider(rules_dir=temp_rules_dir)
    rule_set = provider.resolve_rules("TestCat")
    
    assert rule_set.rule_set_id == "test_rules"
    assert rule_set.proposed_business_category == "TestCat"
    assert rule_set.direct_competitor_categories == ["CompA"]

def test_yaml_rule_provider_not_found(temp_rules_dir):
    provider = YAMLRuleProvider(rules_dir=temp_rules_dir)
    with pytest.raises(RuleNotFoundError):
        provider.resolve_rules("UnknownCat")

def test_yaml_rule_provider_missing_fields(temp_rules_dir):
    rule_data = {
        "rule_set_id": "test_rules",
        # missing version, status, etc.
    }
    with open(temp_rules_dir / "badcat.yaml", "w") as f:
        yaml.dump(rule_data, f)
        
    provider = YAMLRuleProvider(rules_dir=temp_rules_dir)
    with pytest.raises(RuleValidationError):
        provider.resolve_rules("badcat")

def test_yaml_rule_provider_duplicate_list(temp_rules_dir):
    rule_data = {
        "rule_set_id": "test_rules",
        "version": "1.0.0",
        "status": "draft",
        "proposed_business_category": "DupCat",
        "direct_competitor_categories": ["CompA", "CompA"], # duplicate
        "complementary_business_categories": [],
        "relevant_attraction_groups": [],
        "applicable_accessibility_indicators": [],
        "applicable_constraint_indicators": []
    }
    with open(temp_rules_dir / "dupcat.yaml", "w") as f:
        yaml.dump(rule_data, f)
        
    provider = YAMLRuleProvider(rules_dir=temp_rules_dir)
    with pytest.raises(RuleValidationError):
        provider.resolve_rules("DupCat")


# --- OntologyRuleProvider tests ---

def test_ontology_rule_provider_matches_yaml_accommodation():
    yaml_rules = YAMLRuleProvider().resolve_rules("Accommodation")
    onto_rules = OntologyRuleProvider().resolve_rules("Accommodation")

    assert onto_rules.provider_type == "ontology"
    assert onto_rules.rule_set_id == yaml_rules.rule_set_id
    assert onto_rules.version == yaml_rules.version
    assert onto_rules.status == yaml_rules.status
    assert onto_rules.proposed_business_category == yaml_rules.proposed_business_category
    assert set(onto_rules.direct_competitor_categories) == set(yaml_rules.direct_competitor_categories)
    assert set(onto_rules.complementary_business_categories) == set(yaml_rules.complementary_business_categories)
    assert set(onto_rules.relevant_attraction_groups) == set(yaml_rules.relevant_attraction_groups)
    assert set(onto_rules.applicable_accessibility_indicators) == set(yaml_rules.applicable_accessibility_indicators)
    assert set(onto_rules.applicable_constraint_indicators) == set(yaml_rules.applicable_constraint_indicators)
    assert onto_rules.explanation_labels == yaml_rules.explanation_labels


def test_ontology_rule_provider_not_found_and_version_filter():
    provider = OntologyRuleProvider()
    assert provider.resolve_rules("accommodation", rule_set_version="0.1.0").rule_set_id == "accommodation_base_rules"
    with pytest.raises(RuleNotFoundError):
        provider.resolve_rules("Food_Beverage")
    with pytest.raises(RuleNotFoundError):
        provider.resolve_rules("Accommodation", rule_set_version="9.9.9")


def test_ontology_rule_provider_missing_import_raises(tmp_path):
    shutil.copy(
        CONFIGS_DIR / "ontology" / "tsvo-decision-knowledge",
        tmp_path / "tsvo-decision-knowledge",
    )
    provider = OntologyRuleProvider(ontology_dir=tmp_path)
    with pytest.raises(RuleValidationError, match="Imported ontology"):
        provider.resolve_rules("Accommodation")


def test_ontology_rule_provider_missing_dss_key_raises(tmp_path):
    shutil.copy(CONFIGS_DIR / "ontology" / "tourism_sme_viability_ontology", tmp_path / "tourism_sme_viability_ontology")
    text = (CONFIGS_DIR / "ontology" / "tsvo-decision-knowledge").read_text(encoding="utf-8")
    broken = text.replace("<Literal>Retail_Handicrafts</Literal>", "<Literal>   </Literal>")
    (tmp_path / "tsvo-decision-knowledge").write_text(broken, encoding="utf-8")

    provider = OntologyRuleProvider(ontology_dir=tmp_path)
    with pytest.raises(RuleValidationError, match="hasDSSKey"):
        provider.resolve_rules("Accommodation", rule_set_version="0.1.0")


def test_ontology_workflow_parity_on_real_snapshot():
    repo = SnapshotRepository()
    snapshot_id = repo.get_latest_snapshot_id()
    if snapshot_id is None:
        pytest.skip("No snapshot available for ontology parity check.")

    wf_onto = SuitabilityWorkflow.create_default("ontology")
    wf_yaml = SuitabilityWorkflow.create_default("yaml")

    res_onto = wf_onto.evaluate_snapshot(repo, snapshot_id, "Accommodation", scenario_id="baseline_equal_weight_v2")
    res_yaml = wf_yaml.evaluate_snapshot(repo, snapshot_id, "Accommodation", scenario_id="baseline_equal_weight_v2")

    assert res_onto.derivation_result.provider_type == "ontology"
    assert res_yaml.derivation_result.provider_type == "yaml"
    pd.testing.assert_frame_equal(res_onto.derivation_result.derived_features_df, res_yaml.derivation_result.derived_features_df)
    pd.testing.assert_frame_equal(res_onto.aggregation_result.suitability_scores, res_yaml.aggregation_result.suitability_scores)
    pd.testing.assert_frame_equal(res_onto.assessment_output, res_yaml.assessment_output)


def test_feature_derivation_service_defaults_to_ontology():
    from tourism_ssdss.features.service import FeatureDerivationService
    service = FeatureDerivationService()
    assert isinstance(service.rule_provider, OntologyRuleProvider)
