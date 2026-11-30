from typing import List, Any, Optional, Sequence
from datetime import datetime, timezone
import math

from tourism_ssdss.features.contracts import (
    GateRule, GateResult, GateReport,
    GNReadinessResult, ReadinessCheckRule, ReadinessPolicy,
    ReadinessReason, ReadinessReport, ReadinessStatus,
)
from tourism_ssdss.features.evidence_adapter import EvidenceRecord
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


class EvidenceReadinessEvaluator:
    """Pure, deterministic evaluator of canonical evidence against a ReadinessPolicy."""

    def evaluate(
        self,
        policy: ReadinessPolicy,
        records: Sequence[EvidenceRecord],
        *,
        stage: Optional[str] = None,
    ) -> List[GNReadinessResult]:
        checks = [c for c in policy.checks if stage is None or c.stage == stage]
        now = datetime.now(timezone.utc)
        return [self._evaluate_record(policy, checks, record, now) for record in records]

    def build_report(
        self,
        policy: ReadinessPolicy,
        results: List[GNReadinessResult],
        *,
        snapshot_id: str,
    ) -> ReadinessReport:
        count_ready = sum(1 for r in results if r.status == ReadinessStatus.READY_FOR_SCORING)
        count_insuff = sum(1 for r in results if r.status == ReadinessStatus.INSUFFICIENT_EVIDENCE)
        count_invalid = sum(1 for r in results if r.status == ReadinessStatus.INVALID_INPUT)
        return ReadinessReport(
            total_gns=len(results),
            count_ready=count_ready,
            count_insufficient_evidence=count_insuff,
            count_invalid_input=count_invalid,
            results=results,
            policy_id=policy.policy_id,
            policy_version=policy.version,
            proposed_business_category=policy.proposed_business_category,
            snapshot_id=snapshot_id,
            generation_timestamp=datetime.now(timezone.utc),
        )

    def merge_stage_results(
        self,
        policy: ReadinessPolicy,
        pre_results: Sequence[GNReadinessResult],
        post_results: Sequence[GNReadinessResult],
    ) -> List[GNReadinessResult]:
        post_by_gn = {r.gn_id: r for r in post_results}
        merged: List[GNReadinessResult] = []
        for pre in pre_results:
            post = post_by_gn.get(pre.gn_id)
            if post is None:
                merged.append(pre)
                continue
            reasons = list(pre.reasons) + list(post.reasons)
            warnings = list(dict.fromkeys(list(pre.warnings) + list(post.warnings)))
            status = self._resolve_precedence(reasons)
            reason_codes = tuple(dict.fromkeys(r.reason_code for r in reasons))
            affected_inputs = tuple(dict.fromkeys(r.input_key for r in reasons))
            merged.append(GNReadinessResult(
                gn_id=pre.gn_id,
                ds_id=pre.ds_id,
                status=status,
                reason_codes=reason_codes,
                affected_inputs=affected_inputs,
                reasons=tuple(reasons),
                warnings=tuple(warnings),
                policy_id=policy.policy_id,
                policy_version=policy.version,
                evaluated_at=post.evaluated_at,
            ))
        return merged

    def _evaluate_record(
        self,
        policy: ReadinessPolicy,
        checks: Sequence[ReadinessCheckRule],
        record: EvidenceRecord,
        evaluated_at: datetime,
    ) -> GNReadinessResult:
        reasons: List[ReadinessReason] = []
        warnings: List[str] = []
        coverage_checked_for_insufficient = False

        for check in checks:
            val = record.inputs.get(check.input_key)
            if val is None:
                if check.required:
                    reasons.append(ReadinessReason(
                        reason_code="MISSING_REQUIRED_INPUT",
                        status=ReadinessStatus.INSUFFICIENT_EVIDENCE,
                        input_key=check.input_key,
                        stage=check.stage,
                        message=f"Required input '{check.input_key}' is missing.",
                    ))
                continue

            type_reason = self._validate_value(check, val)
            if type_reason is not None:
                reasons.append(type_reason)

            if check.requires_coverage and check.required:
                cov_reason, cov_warning = self._evaluate_coverage(policy, check, record)
                if cov_reason is not None:
                    reasons.append(cov_reason)
                    if cov_reason.reason_code == "LIMITED_SOURCE_COVERAGE":
                        coverage_checked_for_insufficient = True
                if cov_warning is not None:
                    warnings.append(cov_warning)

        if policy.coverage_policy is not None and not coverage_checked_for_insufficient:
            cov_field = policy.coverage_policy.coverage_field
            cov_val = record.coverage_metadata.get(cov_field)
            if cov_val in policy.coverage_policy.insufficient_values:
                warnings.append(
                    f"Source coverage flag '{cov_val}' on '{cov_field}' does not affect required inputs."
                )

        status = self._resolve_precedence(reasons)
        reason_codes = tuple(dict.fromkeys(r.reason_code for r in reasons))
        affected_inputs = tuple(dict.fromkeys(r.input_key for r in reasons))
        warnings = list(dict.fromkeys(warnings))

        return GNReadinessResult(
            gn_id=record.gn_id,
            ds_id=record.ds_id,
            status=status,
            reason_codes=reason_codes,
            affected_inputs=affected_inputs,
            reasons=tuple(reasons),
            warnings=tuple(warnings),
            policy_id=policy.policy_id,
            policy_version=policy.version,
            evaluated_at=evaluated_at,
        )

    @staticmethod
    def _resolve_precedence(reasons: Sequence[ReadinessReason]) -> str:
        if any(r.status == ReadinessStatus.INVALID_INPUT for r in reasons):
            return ReadinessStatus.INVALID_INPUT
        if any(r.status == ReadinessStatus.INSUFFICIENT_EVIDENCE for r in reasons):
            return ReadinessStatus.INSUFFICIENT_EVIDENCE
        return ReadinessStatus.READY_FOR_SCORING

    @staticmethod
    def _validate_value(check: ReadinessCheckRule, val: Any) -> Optional[ReadinessReason]:
        ctype = check.check_type
        if ctype == "finite_non_negative_float":
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                return ReadinessReason(
                    "WRONG_TYPE", ReadinessStatus.INVALID_INPUT, check.input_key, check.stage,
                    f"Input '{check.input_key}' expected numeric value, got {type(val).__name__}.",
                )
            num = float(val)
            if not math.isfinite(num):
                return ReadinessReason(
                    "NON_FINITE_VALUE", ReadinessStatus.INVALID_INPUT, check.input_key, check.stage,
                    f"Input '{check.input_key}' must be finite.",
                )
            if num < 0:
                return ReadinessReason(
                    "NEGATIVE_VALUE", ReadinessStatus.INVALID_INPUT, check.input_key, check.stage,
                    f"Input '{check.input_key}' must be non-negative (got {num}).",
                )
            if (check.min_value is not None and num < check.min_value) or (
                check.max_value is not None and num > check.max_value
            ):
                return ReadinessReason(
                    "OUT_OF_RANGE", ReadinessStatus.INVALID_INPUT, check.input_key, check.stage,
                    f"Input '{check.input_key}' value {num} is outside configured range.",
                )
            return None

        if ctype == "non_negative_whole_number":
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                return ReadinessReason(
                    "WRONG_TYPE", ReadinessStatus.INVALID_INPUT, check.input_key, check.stage,
                    f"Input '{check.input_key}' expected whole number, got {type(val).__name__}.",
                )
            num = float(val)
            if not math.isfinite(num):
                return ReadinessReason(
                    "NON_FINITE_VALUE", ReadinessStatus.INVALID_INPUT, check.input_key, check.stage,
                    f"Input '{check.input_key}' must be finite.",
                )
            if num < 0:
                return ReadinessReason(
                    "NEGATIVE_VALUE", ReadinessStatus.INVALID_INPUT, check.input_key, check.stage,
                    f"Input '{check.input_key}' must be non-negative (got {num}).",
                )
            if not num.is_integer():
                return ReadinessReason(
                    "NON_WHOLE_NUMBER", ReadinessStatus.INVALID_INPUT, check.input_key, check.stage,
                    f"Input '{check.input_key}' must be a whole number (got {val}).",
                )
            if (check.min_value is not None and num < check.min_value) or (
                check.max_value is not None and num > check.max_value
            ):
                return ReadinessReason(
                    "OUT_OF_RANGE", ReadinessStatus.INVALID_INPUT, check.input_key, check.stage,
                    f"Input '{check.input_key}' value {num} is outside configured range.",
                )
            return None

        if ctype == "boolean_flag":
            if not isinstance(val, bool):
                return ReadinessReason(
                    "WRONG_TYPE", ReadinessStatus.INVALID_INPUT, check.input_key, check.stage,
                    f"Input '{check.input_key}' expected boolean, got {type(val).__name__}.",
                )
            return None

        if ctype == "non_empty_string":
            if not isinstance(val, str) or not val.strip():
                return ReadinessReason(
                    "WRONG_TYPE", ReadinessStatus.INVALID_INPUT, check.input_key, check.stage,
                    f"Input '{check.input_key}' expected non-empty string.",
                )
            return None

        raise EligibilityError(f"Unsupported check_type: {ctype}")

    @staticmethod
    def _evaluate_coverage(
        policy: ReadinessPolicy,
        check: ReadinessCheckRule,
        record: EvidenceRecord,
    ) -> tuple[Optional[ReadinessReason], Optional[str]]:
        cov_policy = policy.coverage_policy
        cov_field = check.coverage_field or (cov_policy.coverage_field if cov_policy else None)
        if cov_policy is None or cov_field is None:
            return None, None

        cov_val = record.coverage_metadata.get(cov_field)
        if cov_val is None:
            if cov_policy.missing_coverage_behavior == "insufficient_evidence":
                return (
                    ReadinessReason(
                        "MISSING_COVERAGE_METADATA",
                        ReadinessStatus.INSUFFICIENT_EVIDENCE,
                        check.input_key,
                        check.stage,
                        f"Coverage metadata '{cov_field}' is missing for '{check.input_key}'.",
                    ),
                    None,
                )
            return None, f"Coverage metadata '{cov_field}' is missing for '{check.input_key}'."

        if cov_val in cov_policy.insufficient_values:
            return (
                ReadinessReason(
                    "LIMITED_SOURCE_COVERAGE",
                    ReadinessStatus.INSUFFICIENT_EVIDENCE,
                    check.input_key,
                    check.stage,
                    f"Source coverage '{cov_val}' on '{cov_field}' is insufficient for '{check.input_key}'.",
                ),
                None,
            )

        if cov_val in cov_policy.adequate_values:
            return None, None

        if cov_policy.unrecognized_coverage_behavior == "insufficient_evidence":
            return (
                ReadinessReason(
                    "UNRECOGNIZED_COVERAGE_METADATA",
                    ReadinessStatus.INSUFFICIENT_EVIDENCE,
                    check.input_key,
                    check.stage,
                    f"Unrecognized coverage flag '{cov_val}' on '{cov_field}' for '{check.input_key}'.",
                ),
                None,
            )
        return None, f"Unrecognized coverage flag '{cov_val}' on '{cov_field}' for '{check.input_key}'."
