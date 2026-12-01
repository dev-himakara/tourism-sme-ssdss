from dataclasses import replace
from typing import List, Mapping, Optional
from pathlib import Path

from tourism_ssdss.data.contracts import LoadResult
from tourism_ssdss.knowledge.contracts import DerivationResult
from tourism_ssdss.features.contracts import (
    GateReport, GNReadinessResult, NormalisedFeatureSet, NormalisationSpec,
    ReadinessPolicy, ReadinessReport,
)
from tourism_ssdss.knowledge.gate_rule_provider import GateConfigProvider
from tourism_ssdss.features.eligibility_gate_engine import EligibilityGateEngine, EvidenceReadinessEvaluator
from tourism_ssdss.features.evidence_adapter import EvidenceAdapter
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
        evidence_adapter: Optional[EvidenceAdapter] = None,
        readiness_evaluator: Optional[EvidenceReadinessEvaluator] = None,
    ):
        self.gate_config_provider = gate_config_provider or GateConfigProvider()
        self.feature_definitions_path = feature_definitions_path or (CONFIGS_DIR / "features" / "category_indicator_definitions.yaml")
        self.gate_engine = gate_engine if gate_engine is not None else EligibilityGateEngine()
        self.normalisation_engine = normalisation_engine if normalisation_engine is not None else NormalisationEngine()
        self.evidence_adapter = evidence_adapter if evidence_adapter is not None else EvidenceAdapter()
        self.readiness_evaluator = readiness_evaluator if readiness_evaluator is not None else EvidenceReadinessEvaluator()

    def load_normalisation_specs(
        self, directions: Mapping[str, str] | None = None,
    ) -> tuple[List[NormalisationSpec], str]:
        specs, version = load_feature_configuration(self.feature_definitions_path).normalisation_specs()
        if not directions:
            return specs, version
        unknown = directions.keys() - {spec.feature_id for spec in specs}
        if unknown or any(value not in ("cost", "benefit") for value in directions.values()):
            raise NormalisationError(f"Invalid normalisation direction overrides: {directions}.")
        return [replace(spec, direction=directions.get(spec.feature_id, spec.direction)) for spec in specs], version

    def run_pipeline(
        self,
        derivation_result: DerivationResult,
        gate_config_file_name: str,
        *,
        directions: Mapping[str, str] | None = None,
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
        specs, norm_version = self.load_normalisation_specs(directions)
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
        if directions:
            normalised_features.direction_overrides = dict(directions)

        return gate_report, normalised_features

    def evaluate_pre_derivation_readiness(
        self,
        load_result: LoadResult,
        policy: ReadinessPolicy,
    ) -> List[GNReadinessResult]:
        records = self.evidence_adapter.extract_pre_derivation_evidence(load_result, policy)
        return self.readiness_evaluator.evaluate(policy, records, stage="pre_derivation")

    def evaluate_post_derivation_readiness(
        self,
        derivation_result: DerivationResult,
        policy: ReadinessPolicy,
        pre_results: List[GNReadinessResult],
    ) -> ReadinessReport:
        post_records = self.evidence_adapter.extract_post_derivation_evidence(derivation_result, policy)
        post_results = self.readiness_evaluator.evaluate(policy, post_records, stage="post_derivation")
        merged = self.readiness_evaluator.merge_stage_results(policy, pre_results, post_results)
        return self.readiness_evaluator.build_report(policy, merged, snapshot_id=derivation_result.snapshot_id)

    def normalise_ready(
        self,
        derivation_result: DerivationResult,
        readiness_report: ReadinessReport,
        *,
        directions: Mapping[str, str] | None = None,
    ) -> NormalisedFeatureSet:
        specs, norm_version = self.load_normalisation_specs(directions)
        configured_ids = {spec.feature_id for spec in specs}
        for column, metadata in derivation_result.feature_metadata.items():
            feature_id = metadata.get("feature_id")
            if feature_id not in configured_ids:
                raise NormalisationError(
                    f"Feature '{feature_id}' is missing from the normalisation config "
                    f"'{self.feature_definitions_path}', cannot determine direction/method (column '{column}')."
                )
        normalised = self.normalisation_engine.process(
            derivation_result=derivation_result,
            gate_report=readiness_report,
            specs=specs,
            normalisation_config_version=norm_version,
        )
        if directions:
            normalised.direction_overrides = dict(directions)
        return normalised
