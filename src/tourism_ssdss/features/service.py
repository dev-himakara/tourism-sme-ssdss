"""
Service for orchestrating category-specific feature derivation.
"""
from typing import List, Optional
import yaml
from pathlib import Path

from tourism_ssdss.data.contracts import LoadResult, QualityReport
from tourism_ssdss.knowledge.contracts import RuleProvider, FeatureDefinition, DerivationResult
from tourism_ssdss.knowledge.taxonomy_mapper import TaxonomyMapper
from tourism_ssdss.features.category_feature_deriver import CategoryFeatureDeriver
from tourism_ssdss.utils.paths import CONFIGS_DIR

class FeatureDerivationService:
    def __init__(
        self,
        rule_provider: RuleProvider,
        taxonomy_mapper: Optional[TaxonomyMapper] = None,
        feature_definitions_path: Optional[Path] = None
    ):
        self.rule_provider = rule_provider
        self.taxonomy_mapper = taxonomy_mapper or TaxonomyMapper()
        self.feature_definitions_path = feature_definitions_path or (CONFIGS_DIR / "features" / "category_indicator_definitions.yaml")
        self.deriver = CategoryFeatureDeriver(taxonomy_mapper=self.taxonomy_mapper, allow_failed_quality=False)

    def load_feature_definitions(self) -> List[FeatureDefinition]:
        with open(self.feature_definitions_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
            
        defs = []
        for fd in data.get("features", []):
            defs.append(FeatureDefinition(
                feature_id=fd["feature_id"],
                output_column_name=fd["output_column_name"],
                feature_family=fd["feature_family"],
                enabled=fd.get("enabled", True),
                source_selector_type=fd["source_selector_type"],
                aggregation_method=fd["aggregation_method"],
                expected_source_metric=fd["expected_source_metric"],
                description=fd.get("description", ""),
                version=data.get("version", "1.0.0"),
                direction_metadata=fd.get("direction_metadata")
            ))
        return defs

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
        
        # 2. Load Feature Definitions
        feature_definitions = self.load_feature_definitions()
        
        with open(self.feature_definitions_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        required_context_fields = data.get("required_context_fields", [])
        
        # 3. Derive Features
        derivation_result = self.deriver.derive_features(
            load_result=load_result,
            quality_report=quality_report,
            rule_set=rule_set,
            feature_definitions=feature_definitions,
            required_context_fields=required_context_fields
        )
        
        return derivation_result
