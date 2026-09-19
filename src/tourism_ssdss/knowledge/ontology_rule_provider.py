"""
Placeholder for Ontology-based business rule provider.
"""
from typing import Optional

from tourism_ssdss.knowledge.contracts import RuleSet, RuleProvider

class OntologyRuleProvider(RuleProvider):
    def resolve_rules(
        self,
        proposed_business_category: str,
        *,
        destination_type: Optional[str] = None,
        rule_set_version: Optional[str] = None
    ) -> RuleSet:
        raise NotImplementedError(
            "Ontology runtime integration will be introduced only after ontology terms, "
            "endpoint or RDF-export method, and mappings are finalized."
        )
