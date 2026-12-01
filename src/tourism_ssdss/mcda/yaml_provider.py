import yaml
import hashlib
from pathlib import Path
from typing import List
from tourism_ssdss.mcda.contracts import ScenarioSpec, CriterionConfig
from tourism_ssdss.mcda.scenario_provider import ScenarioProvider

class YamlScenarioProvider(ScenarioProvider):
    def __init__(self, scenarios_dir: Path):
        self.scenarios_dir = Path(scenarios_dir)
        
    def list_scenarios(self) -> List[str]:
        if not self.scenarios_dir.exists():
            return []
        return [p.stem for p in self.scenarios_dir.glob("*.yaml")]
        
    def load_scenario(self, scenario_id: str) -> ScenarioSpec:
        if "disabled" in scenario_id.lower() or scenario_id.endswith(".template"):
            raise ValueError(f"Direct loading of disabled/template scenario '{scenario_id}' is rejected.")
            
        file_path = self.scenarios_dir / f"{scenario_id}.yaml"
        if not file_path.exists():
            # Check if they tried to load a disabled file that exists without .yaml
            disabled_path = self.scenarios_dir / f"{scenario_id}.yaml.disabled"
            if disabled_path.exists():
                 raise ValueError(f"Scenario '{scenario_id}' is explicitly disabled.")
            raise FileNotFoundError(f"Scenario file not found: {file_path}")
            
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
            
        config_digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:8]
        data = yaml.safe_load(content)
        
        # Check for duplicate criteria
        criteria_list = data.get("criteria", [])
        seen_features = set()
        criteria_configs = []
        for c in criteria_list:
            fid = c["feature_id"]
            if fid in seen_features:
                raise ValueError(f"Duplicate feature_id '{fid}' in scenario '{scenario_id}'.")
            seen_features.add(fid)
            criteria_configs.append(CriterionConfig(
                feature_id=fid,
                weight=float(c["weight"])
            ))
            
        directions = data.get("normalisation_directions", {})
        if not isinstance(directions, dict) or any(
            key not in seen_features or value not in ("cost", "benefit")
            for key, value in directions.items()
        ):
            raise ValueError(f"Invalid normalisation_directions for scenario '{scenario_id}'.")
        return ScenarioSpec(
            scenario_id=scenario_id,
            version=data["version"],
            display_name=data["display_name"],
            description=data["description"],
            proposed_business_category=data.get("proposed_business_category", "Accommodation"),
            status=data["status"],
            aggregation_method=data.get("aggregation_method", "weighted_sum"),
            criteria=criteria_configs,
            weight_source=data["weight_source"],
            rationale=data["rationale"],
            evidence_references=data.get("evidence_references", []),
            config_digest=config_digest,
            normalisation_directions=directions,
        )
