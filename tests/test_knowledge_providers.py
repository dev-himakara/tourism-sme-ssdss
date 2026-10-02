import pytest
import tempfile
import yaml
from pathlib import Path

from tourism_ssdss.knowledge.yaml_rule_provider import YAMLRuleProvider
from tourism_ssdss.knowledge.contracts import RuleNotFoundError, RuleValidationError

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
