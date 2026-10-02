import yaml
from pathlib import Path
from typing import List, Dict, Any, Optional

from tourism_ssdss.features.contracts import GateRule
from tourism_ssdss.utils.paths import CONFIGS_DIR

class GateConfigError(Exception):
    pass

class GateConfigProvider:
    ALLOWED_OPERATORS = {"equals", "not_equals", "greater_than", "less_than", "greater_or_equal", "less_or_equal"}
    
    def __init__(self, gates_dir: Optional[Path] = None, schema_path: Optional[Path] = None):
        self.gates_dir = gates_dir or (CONFIGS_DIR / "gates")
        self.schema_path = schema_path or (CONFIGS_DIR / "data" / "schema.yaml")
        self._schema_fields = self._load_schema_fields()
        
    def _load_schema_fields(self) -> set:
        if not self.schema_path.exists():
            return set()
        with open(self.schema_path, "r", encoding="utf-8") as f:
            schema_data = yaml.safe_load(f)
        
        return set(schema_data.get("columns", {}).keys())

    def load_gate_rules(self, config_file_name: str) -> List[GateRule]:
        config_path = self.gates_dir / config_file_name
        if not config_path.exists():
            raise GateConfigError(f"Gate config file not found: {config_path}")
            
        with open(config_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
            
        config_version = data.get("version", "unknown")
        category = data.get("proposed_business_category", "unknown")
        
        rules = []
        seen_rule_ids = set()
        
        for r in data.get("rules", []):
            rule_id = r["rule_id"]
            field = r["field"]
            operator = r["operator"]
            
            if rule_id in seen_rule_ids:
                raise GateConfigError(f"Duplicate rule_id found: {rule_id}")
            seen_rule_ids.add(rule_id)
            
            if operator not in self.ALLOWED_OPERATORS:
                raise GateConfigError(f"Invalid operator '{operator}' for rule '{rule_id}'")
                
            if field not in self._schema_fields:
                raise GateConfigError(f"Field '{field}' referenced in rule '{rule_id}' is not present in schema.")
                
            message_template = r.get("message", "Rule failed")
            message = message_template.replace("{category}", category)
            
            rules.append(GateRule(
                rule_id=rule_id,
                field=field,
                operator=operator,
                threshold=r["threshold"],
                severity=r.get("severity", "hard_exclude"),
                message=message,
                config_version=config_version
            ))
            
        return rules
