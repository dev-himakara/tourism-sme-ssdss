"""
Service for orchestrating category-specific feature derivation.
"""
from typing import List, Optional
from pathlib import Path

from tourism_ssdss.data.contracts import LoadResult, QualityReport
from tourism_ssdss.knowledge.contracts import RuleProvider, FeatureDefinition, DerivationResult, RuleSet
from tourism_ssdss.knowledge.contracts import RuleValidationError
from tourism_ssdss.knowledge.ontology_rule_provider import OntologyRuleProvider
from tourism_ssdss.knowledge.taxonomy_mapper import TaxonomyMapper
from tourism_ssdss.features.category_feature_deriver import CategoryFeatureDeriver
from tourism_ssdss.features.config import load_feature_configuration
from tourism_ssdss.utils.paths import CONFIGS_DIR

class FeatureDerivationService:
    def __init__(
        self,
        rule_provider: Optional[RuleProvider] = None,
        taxonomy_mapper: Optional[TaxonomyMapper] = None,
        feature_definitions_path: Optional[Path] = None,
        *,
        deriver: Optional[CategoryFeatureDeriver] = None,
    ):
        self.rule_provider = rule_provider if rule_provider is not None else OntologyRuleProvider()
        self.taxonomy_mapper = taxonomy_mapper or TaxonomyMapper()
        self.feature_definitions_path = feature_definitions_path or (CONFIGS_DIR / "features" / "category_indicator_definitions.yaml")
        self.deriver = deriver if deriver is not None else CategoryFeatureDeriver(
            taxonomy_mapper=self.taxonomy_mapper, allow_failed_quality=False
        )

    def load_feature_definitions(self) -> List[FeatureDefinition]:
        return load_feature_configuration(self.feature_definitions_path).feature_definitions()

    def derive_features(
        self,
        business_category: str,
        load_result: LoadResult,
        quality_report: QualityReport,
        rule_set_version: Optional[str] = None
    ) -> DerivationResult:
        """
        Orchestrates the resolution of rules and derivation of features.
        """
        # 1. Resolve Rules
        rule_set = self.rule_provider.resolve_rules(
            business_category,
            rule_set_version=rule_set_version
        )

        return self.derive_for_rules(load_result, quality_report, rule_set)

    def derive_for_rules(
        self, load_result: LoadResult, quality_report: QualityReport, rule_set: RuleSet,
    ) -> DerivationResult:
        config = load_feature_configuration(self.feature_definitions_path)
        required_context_fields = config.required_context_fields
        component_rules = getattr(rule_set, "component_rules", ())
        if isinstance(component_rules, tuple) and component_rules:
            by_id = {fd.feature_id: fd for rule in component_rules for fd in rule.indicators}
            specs, _ = config.normalisation_specs()
            missing = by_id.keys() - {spec.feature_id for spec in specs}
            if missing:
                raise RuleValidationError(f"Ontology indicators lack normalisation settings: {sorted(missing)}")
            feature_definitions = [by_id[spec.feature_id] for spec in specs if spec.feature_id in by_id]
        else:
            feature_definitions = config.feature_definitions()

        derivation_result = self.deriver.derive_features(
            load_result=load_result,
            quality_report=quality_report,
            rule_set=rule_set,
            feature_definitions=feature_definitions,
            required_context_fields=required_context_fields
        )

        return derivation_result
