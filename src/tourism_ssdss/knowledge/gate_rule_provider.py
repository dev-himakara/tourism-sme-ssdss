import yaml
from pathlib import Path
from typing import List, Optional

from tourism_ssdss.features.config import load_feature_configuration
from tourism_ssdss.features.contracts import (
    CoveragePolicy, GateRule, ReadinessCheckRule, ReadinessPolicy,
)
from tourism_ssdss.knowledge.contracts import RuleSet
from tourism_ssdss.knowledge.taxonomy_mapper import TaxonomyMapper, resolve_feature_source_column
from tourism_ssdss.exceptions import ConfigurationError
from tourism_ssdss.utils.paths import CONFIGS_DIR

class GateConfigError(ConfigurationError):
    pass


def detect_gate_config_type(path: Path) -> str | None:
    """Identify supported gate configurations from their top-level fields."""
    if not path.exists():
        return None
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return None
    if data.get("policy_type") == "evidence_readiness":
        return "evidence_readiness"
    return "legacy" if "rules" in data else None


class GateConfigProvider:
    ALLOWED_OPERATORS = {"equals", "not_equals", "greater_than", "less_than", "greater_or_equal", "less_or_equal"}
    ALLOWED_READINESS_CHECK_TYPES = frozenset({
        "finite_non_negative_float",
        "non_negative_whole_number",
        "boolean_flag",
        "non_empty_string",
    })
    ALLOWED_READINESS_STAGES = frozenset({"pre_derivation", "post_derivation"})
    ALLOWED_COVERAGE_BEHAVIORS = frozenset({"insufficient_evidence", "allow_with_warning"})
    DEFAULT_READINESS_POLICIES = {
        "accommodation": "accommodation_readiness_v1_0.yaml",
    }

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

    def resolve_readiness_policy(
        self,
        business_category: str,
        policy_file_name: Optional[str] = None,
        *,
        feature_definitions_path: Optional[Path] = None,
        mapping_path: Optional[Path] = None,
        rule_set: Optional[RuleSet] = None,
    ) -> ReadinessPolicy:
        """Resolve and validate the evidence-readiness policy for a business category."""
        if policy_file_name is None:
            key = business_category.strip().lower()
            if key not in self.DEFAULT_READINESS_POLICIES:
                raise GateConfigError(
                    f"No evidence-readiness policy configured for business category '{business_category}'. "
                    f"Supported categories: {sorted(self.DEFAULT_READINESS_POLICIES.keys())}."
                )
            policy_file_name = self.DEFAULT_READINESS_POLICIES[key]
        return self.load_readiness_policy(
            policy_file_name,
            business_category=business_category,
            feature_definitions_path=feature_definitions_path,
            mapping_path=mapping_path,
            rule_set=rule_set,
        )

    def load_readiness_policy(
        self,
        config_file_name: str,
        *,
        business_category: Optional[str] = None,
        feature_definitions_path: Optional[Path] = None,
        mapping_path: Optional[Path] = None,
        rule_set: Optional[RuleSet] = None,
    ) -> ReadinessPolicy:
        """Load and strictly validate a versioned evidence-readiness policy."""
        config_path = self.gates_dir / config_file_name
        if not config_path.exists():
            raise GateConfigError(f"Readiness policy file not found: {config_path}")

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
        except yaml.YAMLError as exc:
            raise GateConfigError(f"Invalid YAML in readiness policy '{config_path}': {exc}") from exc

        if not isinstance(data, dict):
            raise GateConfigError(f"Readiness policy '{config_path}' root must be a mapping.")

        if data.get("policy_type") != "evidence_readiness":
            raise GateConfigError(
                f"Policy '{config_file_name}' is not an evidence_readiness policy "
                f"(got policy_type={data.get('policy_type')!r})."
            )

        for required_key in ("policy_id", "version", "proposed_business_category", "checks"):
            if required_key not in data:
                raise GateConfigError(f"Readiness policy '{config_file_name}' missing required field '{required_key}'.")

        policy_category = data["proposed_business_category"]
        if business_category is not None and policy_category.lower() != business_category.lower():
            raise GateConfigError(
                f"Readiness policy category '{policy_category}' does not match requested category '{business_category}'."
            )

        coverage_policy = self._parse_coverage_policy(data.get("coverage_policy"), config_file_name)
        component_rules = getattr(rule_set, "component_rules", ())
        if component_rules:
            active_feature_defs = [fd for rule in component_rules for fd in rule.indicators]
            feature_ids = {fd.feature_id for fd in active_feature_defs}
            output_cols = {fd.output_column_name for fd in active_feature_defs}
        else:
            feature_ids, output_cols, active_feature_defs = self._load_feature_contract(feature_definitions_path)

        raw_checks = data.get("checks")
        if not isinstance(raw_checks, list) or not raw_checks:
            raise GateConfigError(f"Readiness policy '{config_file_name}' must define a non-empty 'checks' list.")

        checks = []
        seen_rule_ids = set()
        seen_key_stages = set()

        for entry in raw_checks:
            if not isinstance(entry, dict):
                raise GateConfigError(f"Each check in '{config_file_name}' must be a mapping.")
            for field_name in ("rule_id", "input_key", "stage", "check_type"):
                if field_name not in entry or not isinstance(entry[field_name], str):
                    raise GateConfigError(f"Check in '{config_file_name}' missing string field '{field_name}'.")

            rule_id = entry["rule_id"]
            input_key = entry["input_key"]
            stage = entry["stage"]
            check_type = entry["check_type"]
            required = bool(entry.get("required", True))
            requires_coverage = bool(entry.get("requires_coverage", False))
            coverage_field = entry.get("coverage_field")

            if rule_id in seen_rule_ids:
                raise GateConfigError(f"Duplicate rule_id '{rule_id}' in readiness policy '{config_file_name}'.")
            seen_rule_ids.add(rule_id)

            if stage not in self.ALLOWED_READINESS_STAGES:
                raise GateConfigError(
                    f"Unsupported stage '{stage}' for rule '{rule_id}'. Allowed: {sorted(self.ALLOWED_READINESS_STAGES)}"
                )

            if (input_key, stage) in seen_key_stages:
                raise GateConfigError(
                    f"Duplicate check for input '{input_key}' at stage '{stage}' in '{config_file_name}'."
                )
            seen_key_stages.add((input_key, stage))

            if check_type not in self.ALLOWED_READINESS_CHECK_TYPES:
                raise GateConfigError(
                    f"Unsupported check_type '{check_type}' for rule '{rule_id}'. "
                    f"Allowed: {sorted(self.ALLOWED_READINESS_CHECK_TYPES)}"
                )

            min_val = entry.get("min_value")
            max_val = entry.get("max_value")
            if min_val is not None:
                min_val = float(min_val)
                if check_type in {"finite_non_negative_float", "non_negative_whole_number"} and min_val < 0:
                    raise GateConfigError(f"Rule '{rule_id}' has negative min_value={min_val} for non-negative check.")
            if max_val is not None:
                max_val = float(max_val)
            if min_val is not None and max_val is not None and min_val > max_val:
                raise GateConfigError(f"Rule '{rule_id}' has min_value ({min_val}) > max_value ({max_val}).")

            if stage == "pre_derivation" and self._schema_fields and input_key not in self._schema_fields:
                raise GateConfigError(
                    f"Pre-derivation input_key '{input_key}' in rule '{rule_id}' is not present in schema."
                )
            if stage == "post_derivation" and (feature_ids or output_cols):
                if input_key not in feature_ids and input_key not in output_cols:
                    raise GateConfigError(
                        f"Post-derivation input_key '{input_key}' in rule '{rule_id}' is not an enabled feature."
                    )

            if requires_coverage and coverage_policy is None and not coverage_field:
                raise GateConfigError(
                    f"Rule '{rule_id}' sets requires_coverage=true, but no coverage_policy or coverage_field is configured."
                )

            checks.append(ReadinessCheckRule(
                rule_id=rule_id,
                input_key=input_key,
                stage=stage,
                required=required,
                check_type=check_type,
                expected_unit=entry.get("expected_unit"),
                min_value=min_val,
                max_value=max_val,
                requires_coverage=requires_coverage,
                coverage_field=coverage_field or (coverage_policy.coverage_field if coverage_policy else None),
            ))

        if rule_set is not None and active_feature_defs:
            self._validate_against_feature_contract(
                checks, rule_set, active_feature_defs, mapping_path, config_file_name
            )
        if component_rules:
            required_post = {c.input_key for c in checks if c.stage == "post_derivation" and c.required}
            missing_post = [
                fd.feature_id for fd in active_feature_defs
                if not {fd.feature_id, fd.output_column_name}.intersection(required_post)
            ]
            if missing_post:
                raise GateConfigError(f"Missing required post_derivation checks for {sorted(missing_post)}.")

        return ReadinessPolicy(
            policy_id=str(data["policy_id"]),
            version=str(data["version"]),
            proposed_business_category=policy_category,
            status=str(data.get("status", "active")),
            coverage_policy=coverage_policy,
            checks=tuple(checks),
            source_path=str(config_path),
        )

    def _parse_coverage_policy(self, raw: Optional[dict], config_file_name: str) -> Optional[CoveragePolicy]:
        if raw is None:
            return None
        if not isinstance(raw, dict):
            raise GateConfigError(f"coverage_policy in '{config_file_name}' must be a mapping.")
        cov_field = raw.get("coverage_field")
        if not isinstance(cov_field, str) or not cov_field:
            raise GateConfigError(f"coverage_policy in '{config_file_name}' must specify a non-empty coverage_field.")
        adequate = tuple(raw.get("adequate_values", []))
        insufficient = tuple(raw.get("insufficient_values", []))
        missing_beh = raw.get("missing_coverage_behavior", "insufficient_evidence")
        unrec_beh = raw.get("unrecognized_coverage_behavior", "insufficient_evidence")
        for beh_name, beh_val in [("missing_coverage_behavior", missing_beh), ("unrecognized_coverage_behavior", unrec_beh)]:
            if beh_val not in self.ALLOWED_COVERAGE_BEHAVIORS:
                raise GateConfigError(
                    f"Unsupported {beh_name} '{beh_val}' in '{config_file_name}'. "
                    f"Allowed: {sorted(self.ALLOWED_COVERAGE_BEHAVIORS)}"
                )
        overlap = set(adequate).intersection(insufficient)
        if overlap:
            raise GateConfigError(f"coverage_policy in '{config_file_name}' has overlapping values: {sorted(overlap)}")
        return CoveragePolicy(
            coverage_field=cov_field,
            adequate_values=adequate,
            insufficient_values=insufficient,
            missing_coverage_behavior=missing_beh,
            unrecognized_coverage_behavior=unrec_beh,
        )

    def _load_feature_contract(self, feature_definitions_path: Optional[Path]):
        path = feature_definitions_path or (CONFIGS_DIR / "features" / "category_indicator_definitions.yaml")
        if not path.exists():
            return set(), set(), []
        defs = [fd for fd in load_feature_configuration(path).feature_definitions() if fd.enabled]
        return {fd.feature_id for fd in defs}, {fd.output_column_name for fd in defs}, defs

    def _validate_against_feature_contract(
        self,
        checks: list[ReadinessCheckRule],
        rule_set: RuleSet,
        feature_defs: list,
        mapping_path: Optional[Path],
        config_file_name: str,
    ) -> None:
        mapper = TaxonomyMapper(mapping_path)
        pre_required = {c.input_key for c in checks if c.stage == "pre_derivation" and c.required}
        expected_raw = set()
        for fd in feature_defs:
            labels = getattr(rule_set, fd.source_selector_type)
            if not labels and rule_set.component_rules:
                raise GateConfigError(f"Ontology indicator '{fd.feature_id}' has no selected evidence inputs.")
            for label in labels:
                expected_raw.add(resolve_feature_source_column(mapper, fd, label, rule_set.rule_set_id))
        missing = expected_raw - pre_required
        if missing:
            raise GateConfigError(
                f"Readiness policy '{config_file_name}' is missing required pre_derivation checks for "
                f"active feature inputs: {sorted(missing)}"
            )
