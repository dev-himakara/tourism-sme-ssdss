from typing import List, Any
from datetime import datetime

from tourism_ssdss.features.contracts import GateRule, GateResult, GateReport
from tourism_ssdss.knowledge.contracts import DerivationResult
from tourism_ssdss.exceptions import EligibilityError

class EligibilityGateEngine:
    def evaluate(self, derivation_result: DerivationResult, rules: List[GateRule], gate_config_id: str, gate_config_version: str) -> GateReport:
        df = derivation_result.derived_features_df

        # Gate context must be supplied by derivation; the engine never loads raw data.
        for rule in rules:
            if rule.field not in df.columns:
                raise EligibilityError(f"Gate config '{gate_config_id}' references field '{rule.field}' which is missing from the input DerivationResult.")

        results = []
        count_passed = 0
        count_failed = 0

        for _, row in df.iterrows():
            gn_id = row['gn_id']
            ds_id = row['ds_id']

            failed_rules = []

            for rule in rules:
                actual_value = row[rule.field]
                passed = self._evaluate_rule(actual_value, rule.operator, rule.threshold)

                if not passed:
                    failed_rules.append({
                        "rule_id": rule.rule_id,
                        "field": rule.field,
                        "actual_value": actual_value,
                        "threshold": rule.threshold,
                        "operator": rule.operator,
                        "message": rule.message
                    })

            is_passed = len(failed_rules) == 0
            if is_passed:
                count_passed += 1
            else:
                count_failed += 1

            results.append(GateResult(
                gn_id=gn_id,
                ds_id=ds_id,
                passed=is_passed,
                failed_rules=failed_rules,
                gate_config_version=gate_config_version,
                evaluated_at=datetime.utcnow()
            ))

        return GateReport(
            total_gns=len(df),
            count_passed=count_passed,
            count_failed=count_failed,
            results=results,
            gate_config_id=gate_config_id,
            gate_config_version=gate_config_version,
            snapshot_id=derivation_result.snapshot_id,
            rule_set_id=derivation_result.rule_set_id,
            rule_set_version=derivation_result.rule_set_version,
            feature_definition_version=derivation_result.feature_definition_version,
            generation_timestamp=datetime.utcnow()
        )

    def _evaluate_rule(self, actual_value: Any, operator: str, threshold: Any) -> bool:
        if operator == "equals":
            return actual_value == threshold
        elif operator == "not_equals":
            return actual_value != threshold
        elif operator == "greater_than":
            return actual_value > threshold
        elif operator == "less_than":
            return actual_value < threshold
        elif operator == "greater_or_equal":
            return actual_value >= threshold
        elif operator == "less_or_equal":
            return actual_value <= threshold
        else:
            raise EligibilityError(f"Unknown operator: {operator}")
