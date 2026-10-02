from typing import List, Optional
import yaml
from pathlib import Path

from tourism_ssdss.knowledge.contracts import DerivationResult
from tourism_ssdss.features.contracts import GateReport, NormalisedFeatureSet, NormalisationSpec
from tourism_ssdss.knowledge.gate_rule_provider import GateConfigProvider
from tourism_ssdss.features.eligibility_gate_engine import EligibilityGateEngine
from tourism_ssdss.features.normalisation_engine import NormalisationEngine
from tourism_ssdss.utils.paths import CONFIGS_DIR

class EligibilityAndNormalisationService:
    def __init__(
        self,
        gate_config_provider: Optional[GateConfigProvider] = None,
        feature_definitions_path: Optional[Path] = None
    ):
        self.gate_config_provider = gate_config_provider or GateConfigProvider()
        self.feature_definitions_path = feature_definitions_path or (CONFIGS_DIR / "features" / "category_indicator_definitions.yaml")
        self.gate_engine = EligibilityGateEngine()
        self.normalisation_engine = NormalisationEngine()
        
    def load_normalisation_specs(self) -> tuple[List[NormalisationSpec], str]:
        with open(self.feature_definitions_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
            
        version = data.get("version", "unknown")
        
        # Determine top-level default policy from normalisation_defaults
        default_policy = "exclude_from_aggregation"
        if "normalisation_defaults" in data and "constant_feature_policy" in data["normalisation_defaults"]:
            default_policy = data["normalisation_defaults"]["constant_feature_policy"]
        elif "missing_data_policy" in data and "constant_feature_policy_default" in data["missing_data_policy"]:
            default_policy = data["missing_data_policy"]["constant_feature_policy_default"]
            
        specs = []
        for fd in data.get("features", []):
            if "direction" in fd and "method" in fd:
                method_params = fd.get("method_params", {})
                if "constant_feature_policy" not in method_params:
                    method_params["constant_feature_policy"] = default_policy
                    
                specs.append(NormalisationSpec(
                    feature_id=fd["feature_id"],
                    direction=fd["direction"],
                    method=fd["method"],
                    version=version,
                    method_params=method_params
                ))
        return specs, version

    def run_pipeline(
        self,
        derivation_result: DerivationResult,
        gate_config_file_name: str
    ) -> tuple[GateReport, NormalisedFeatureSet]:
        
        # 1. Load Gate Rules
        gate_rules = self.gate_config_provider.load_gate_rules(gate_config_file_name)
        
        # Assuming gate_rules are for a specific config file, we can extract version from it.
        # But we don't have access to the raw yaml dict here. Let's get it from the rules.
        if not gate_rules:
            raise ValueError("No gate rules found.")
        gate_config_version = gate_rules[0].config_version
        gate_config_id = gate_config_file_name.replace(".yaml", "")
        
        # 2. Run Eligibility Gate
        gate_report = self.gate_engine.evaluate(
            derivation_result=derivation_result,
            rules=gate_rules,
            gate_config_id=gate_config_id,
            gate_config_version=gate_config_version
        )
        
        # 3. Load Normalisation Specs
        specs, norm_version = self.load_normalisation_specs()
        
        # 4. Run Normalisation
        normalised_features = self.normalisation_engine.process(
            derivation_result=derivation_result,
            gate_report=gate_report,
            specs=specs,
            normalisation_config_version=norm_version
        )
        
        return gate_report, normalised_features
