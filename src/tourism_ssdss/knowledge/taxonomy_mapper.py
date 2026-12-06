"""
Resolves domain concepts (business categories, attraction groups) to exact source dataset columns.
"""
from pathlib import Path
from typing import Dict
import yaml
from tourism_ssdss.knowledge.contracts import FeatureDefinition
from tourism_ssdss.utils.paths import CONFIGS_DIR

class UnresolvedTaxonomyMappingError(Exception):
    pass

class TaxonomyMapper:
    def __init__(self, mapping_config_path: Path = None):
        if mapping_config_path is None:
            mapping_config_path = CONFIGS_DIR / "data" / "category_feature_mapping.yaml"
        
        with open(mapping_config_path, "r", encoding="utf-8") as f:
            self._config = yaml.safe_load(f)
        
        self.mappings: Dict[str, Dict[str, str]] = self._config.get("mappings", {})

    def resolve_column(self, entity_label: str, metric_type: str, rule_set_id: str = "unknown") -> str:
        """
        Resolves a business category or attraction group to an exact source column for a specific metric.
        """
        if entity_label not in self.mappings:
            available = list(self.mappings.keys())
            raise UnresolvedTaxonomyMappingError(
                f"Requested label '{entity_label}' not found in taxonomy mapping. "
                f"Rule-set ID: {rule_set_id}. Available values: {available}"
            )
        
        entity_mapping = self.mappings[entity_label]
        if metric_type not in entity_mapping:
            available_metrics = list(entity_mapping.keys())
            raise UnresolvedTaxonomyMappingError(
                f"Requested metric '{metric_type}' not found for entity '{entity_label}'. "
                f"Rule-set ID: {rule_set_id}. Available metrics: {available_metrics}"
            )
        
        return entity_mapping[metric_type]

    def resolve_passthrough(self, field_name: str, rule_set_id: str = "unknown") -> str:
        """
        Resolves a direct passthrough field name.
        """
        return self.resolve_column(field_name, "passthrough", rule_set_id)


def resolve_feature_source_column(
    mapper: TaxonomyMapper, definition: FeatureDefinition, label: str, rule_set_id: str,
) -> str:
    """Map a selected label to a source column, including the legacy passthrough fallback."""
    try:
        return mapper.resolve_column(label, definition.expected_source_metric, rule_set_id)
    except UnresolvedTaxonomyMappingError:
        if definition.aggregation_method == "passthrough" and definition.ontology_iri is None:
            return mapper.resolve_passthrough(label, rule_set_id)
        raise
