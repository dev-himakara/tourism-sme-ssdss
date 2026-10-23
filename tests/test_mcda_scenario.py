import pytest
import math
from pathlib import Path
from tourism_ssdss.mcda.yaml_provider import YamlScenarioProvider

def test_load_valid_scenario(tmp_path):
    scenario_content = """
    version: "1.0.0"
    display_name: "Test Scenario"
    description: "Testing load"
    proposed_business_category: "Accommodation"
    status: "draft"
    aggregation_method: "weighted_sum"
    weight_source: "expert"
    rationale: "Because"
    criteria:
      - feature_id: "feat_A"
        weight: 0.6
      - feature_id: "feat_B"
        weight: 0.4
    """
    file_path = tmp_path / "test_scenario.yaml"
    file_path.write_text(scenario_content)
    
    provider = YamlScenarioProvider(tmp_path)
    spec = provider.load_scenario("test_scenario")
    
    assert spec.scenario_id == "test_scenario"
    assert spec.version == "1.0.0"
    assert spec.aggregation_method == "weighted_sum"
    assert len(spec.criteria) == 2
    assert spec.criteria[0].feature_id == "feat_A"
    assert math.isclose(spec.criteria[0].weight, 0.6)
    
def test_duplicate_feature_id_rejected(tmp_path):
    scenario_content = """
    version: "1.0.0"
    display_name: "Test"
    description: "Test"
    status: "draft"
    weight_source: "expert"
    rationale: "Because"
    criteria:
      - feature_id: "feat_A"
        weight: 0.5
      - feature_id: "feat_A"
        weight: 0.5
    """
    file_path = tmp_path / "dup_scenario.yaml"
    file_path.write_text(scenario_content)
    
    provider = YamlScenarioProvider(tmp_path)
    with pytest.raises(ValueError, match="Duplicate feature_id 'feat_A'"):
        provider.load_scenario("dup_scenario")
        
def test_missing_scenario_raises_error(tmp_path):
    provider = YamlScenarioProvider(tmp_path)
    with pytest.raises(FileNotFoundError):
        provider.load_scenario("non_existent")

def test_direct_load_disabled_rejected(tmp_path):
    # Create a disabled template
    file_path = tmp_path / "attraction_focused_template.yaml.disabled"
    file_path.write_text("status: draft")
    
    provider = YamlScenarioProvider(tmp_path)
    with pytest.raises(ValueError, match="is explicitly disabled|is rejected"):
        provider.load_scenario("attraction_focused_template")
        
    with pytest.raises(ValueError, match="is explicitly disabled|is rejected"):
        provider.load_scenario("attraction_focused_template.yaml.disabled")
