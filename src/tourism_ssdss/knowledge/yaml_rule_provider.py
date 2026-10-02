"""
YAML-based provider for business-category rules.
"""
from pathlib import Path
from typing import Optional, Dict, Any
import yaml

from tourism_ssdss.knowledge.contracts import RuleSet, RuleProvider, RuleNotFoundError, RuleValidationError
from tourism_ssdss.utils.paths import CONFIGS_DIR

class YAMLRuleProvider(RuleProvider):
    def __init__(self, rules_dir: Path = None):
        if rules_dir is None:
            rules_dir = CONFIGS_DIR / "rules"
        self.rules_dir = rules_dir

    def resolve_rules(
        self,
        proposed_business_category: str,
        *,
        destination_type: Optional[str] = None,
        rule_set_version: Optional[str] = None
    ) -> RuleSet:
        
        # In a real app we might scan files. For now we look for `<category>_v<version>.yaml` 
        # or just fallback to scanning. Since we use `accommodation_v0_1.yaml`, let's just 
        # find the first matching file for the proposed_business_category (case insensitive matching of file name).
        
        target_name = proposed_business_category.lower()
        if rule_set_version:
            target_name += f"_v{rule_set_version.replace('.', '_')}"
            
        matched_file = None
        for p in self.rules_dir.glob("*.yaml"):
            if p.stem.lower().startswith(target_name.lower()):
                matched_file = p
                break
                
        if not matched_file:
            raise RuleNotFoundError(f"Could not find YAML rule artifact for category '{proposed_business_category}'")

        try:
            with open(matched_file, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
        except Exception as e:
            raise RuleValidationError(f"Failed to parse YAML file {matched_file}: {e}")

        # Basic Validation
        required_fields = [
            "rule_set_id", "version", "status", "proposed_business_category",
            "direct_competitor_categories", "complementary_business_categories",
            "relevant_attraction_groups", "applicable_accessibility_indicators",
            "applicable_constraint_indicators"
        ]
        
        for rf in required_fields:
            if rf not in data:
                raise RuleValidationError(f"Missing required field '{rf}' in rule {matched_file.name}")
                
        # Validate lists for duplicates
        list_fields = [
            "direct_competitor_categories", "complementary_business_categories",
            "relevant_attraction_groups", "applicable_accessibility_indicators",
            "applicable_constraint_indicators"
        ]
        
        for lf in list_fields:
            items = data.get(lf, [])
            if not isinstance(items, list):
                raise RuleValidationError(f"Field '{lf}' must be a list")
            if len(items) != len(set(items)):
                raise RuleValidationError(f"Duplicate entries found in '{lf}'")

        if data["proposed_business_category"] != proposed_business_category:
            raise RuleValidationError(
                f"Requested category '{proposed_business_category}' does not match file category '{data['proposed_business_category']}'"
            )

        return RuleSet(
            rule_set_id=data["rule_set_id"],
            version=str(data["version"]),
            status=data["status"],
            proposed_business_category=data["proposed_business_category"],
            direct_competitor_categories=data.get("direct_competitor_categories", []),
            complementary_business_categories=data.get("complementary_business_categories", []),
            relevant_attraction_groups=data.get("relevant_attraction_groups", []),
            applicable_accessibility_indicators=data.get("applicable_accessibility_indicators", []),
            applicable_constraint_indicators=data.get("applicable_constraint_indicators", []),
            explanation_labels=data.get("explanation_labels", {}),
            source_basis=data.get("source_basis", []),
            provider_type="yaml",
            effective_from=data.get("effective_from"),
            effective_to=data.get("effective_to")
        )
