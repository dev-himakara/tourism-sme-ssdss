from typing import List, Optional
from pathlib import Path

from tourism_ssdss.knowledge.contracts import DerivationResult
from tourism_ssdss.features.contracts import GateReport, NormalisedFeatureSet, NormalisationSpec
from tourism_ssdss.knowledge.gate_rule_provider import GateConfigProvider
from tourism_ssdss.features.eligibility_gate_engine import EligibilityGateEngine
from tourism_ssdss.features.normalisation_engine import NormalisationEngine
from tourism_ssdss.features.config import load_feature_configuration
from tourism_ssdss.exceptions import EligibilityError, NormalisationError
from tourism_ssdss.utils.paths import CONFIGS_DIR

class EligibilityAndNormalisationService:
    def __init__(
        self,
        gate_config_provider: Optional[GateConfigProvider] = None,
        feature_definitions_path: Optional[Path] = None,
        *,
        gate_engine: Optional[EligibilityGateEngine] = None,
        normalisation_engine: Optional[NormalisationEngine] = None,
    ):
        self.gate_config_provider = gate_config_provider or GateConfigProvider()
        self.feature_definitions_path = feature_definitions_path or (CONFIGS_DIR / "features" / "category_indicator_definitions.yaml")
        self.gate_engine = gate_engine if gate_engine is not None else EligibilityGateEngine()
        self.normalisation_engine = normalisation_engine if normalisation_engine is not None else NormalisationEngine()

    def load_normalisation_specs(self) -> tuple[List[NormalisationSpec], str]:
        return load_feature_configuration(self.feature_definitions_path).normalisation_specs()

    def run_pipeline(
        self,
        derivation_result: DerivationResult,
        gate_config_file_name: str
    ) -> tuple[GateReport, NormalisedFeatureSet]:

        # 1. Load Gate Rules
        gate_rules = self.gate_config_provider.load_gate_rules(gate_config_file_name)

        if not gate_rules:
            raise EligibilityError("No gate rules found.")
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
        configured_ids = {spec.feature_id for spec in specs}
        for column, metadata in derivation_result.feature_metadata.items():
            feature_id = metadata.get("feature_id")
            if feature_id not in configured_ids:
                raise NormalisationError(
                    f"Feature '{feature_id}' is missing from the normalisation config "
                    f"'{self.feature_definitions_path}', cannot determine direction/method (column '{column}')."
                )

        # 4. Run Normalisation
        normalised_features = self.normalisation_engine.process(
            derivation_result=derivation_result,
            gate_report=gate_report,
            specs=specs,
            normalisation_config_version=norm_version
        )

        return gate_report, normalised_features
