"""
Domain contracts for the Model/Processing Layer: Knowledge representation and feature definition.
"""
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Protocol, TypedDict
from datetime import datetime
import pandas as pd

RULE_SOURCE_SELECTORS = frozenset({
    "direct_competitor_categories", "complementary_business_categories",
    "relevant_attraction_groups", "applicable_accessibility_indicators",
    "applicable_constraint_indicators",
})


class FeatureMetadata(TypedDict, total=False):
    """Dictionary layout retained for compatibility with existing artifacts."""
    feature_id: str
    formula: str
    resolved_source_columns: List[str]
    rule_list_selector: str
    source_metric: str
    missing_data_policy: str
    rule_set_id: str
    rule_set_version: str
    feature_definition_version: str


@dataclass(frozen=True)
class ComponentRule:
    family: str
    iri: str
    identifier: str
    version: str
    status: str
    description: str
    indicators: tuple["FeatureDefinition", ...]

@dataclass(frozen=True)
class RuleSet:
    """
    An immutable typed structure representing fully resolved business-category
    knowledge for one proposed tourism SME category.
    """
    rule_set_id: str
    version: str
    status: str
    proposed_business_category: str
    direct_competitor_categories: List[str]
    complementary_business_categories: List[str]
    relevant_attraction_groups: List[str]
    applicable_accessibility_indicators: List[str]
    applicable_constraint_indicators: List[str]
    explanation_labels: Dict[str, str] = field(default_factory=dict)
    source_basis: List[str] = field(default_factory=list)
    provider_type: str = "unknown"
    effective_from: Optional[str] = None
    effective_to: Optional[str] = None
    rule_set_iri: Optional[str] = None
    component_rules: tuple[ComponentRule, ...] = ()

class RuleNotFoundError(Exception):
    pass

class RuleValidationError(Exception):
    pass

class RuleProvider(Protocol):
    """
    Protocol for resolving RuleSets from external knowledge sources.
    """
    def resolve_rules(
        self,
        proposed_business_category: str,
        *,
        destination_type: Optional[str] = None,
        rule_set_version: Optional[str] = None
    ) -> RuleSet:
        ...

@dataclass(frozen=True)
class FeatureDefinition:
    """
    Immutable representation of one generic derived indicator formula/mapping.
    """
    feature_id: str
    output_column_name: str
    feature_family: str
    enabled: bool
    source_selector_type: str  # e.g., 'direct_competitor_categories'
    aggregation_method: str    # e.g., 'sum', 'mean', 'minimum', 'passthrough'
    expected_source_metric: str # e.g., 'count', 'density', 'distance'
    description: str
    version: str
    direction_metadata: Optional[str] = None
    ontology_iri: Optional[str] = None

@dataclass
class DerivationResult:
    """
    Typed result object containing the derived GN-level DataFrame and provenance.
    """
    derived_features_df: pd.DataFrame
    feature_metadata: Dict[str, FeatureMetadata]
    snapshot_id: str
    source_schema_version: str
    proposed_business_category: str
    rule_set_id: str
    rule_set_version: str
    provider_type: str
    feature_definition_version: str
    derivation_timestamp: datetime
    warnings: List[str] = field(default_factory=list)
    required_context_fields: tuple[str, ...] = field(default_factory=tuple)
