"""Shared parsing of indicator definitions and normalisation specifications.

The file is read once per operation, so edits remain visible between runs.
Normalisation-only configurations remain supported.
"""
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from tourism_ssdss.exceptions import ConfigurationError
from tourism_ssdss.features.contracts import NormalisationSpec
from tourism_ssdss.knowledge.contracts import FeatureDefinition, RULE_SOURCE_SELECTORS


@dataclass
class FeatureConfiguration:
    source_path: Path
    document: dict[str, Any]

    @property
    def version(self) -> str:
        return self.document.get("version", "1.0.0")

    @property
    def required_context_fields(self) -> list[str]:
        fields = self.document.get("required_context_fields", [])
        if not isinstance(fields, list) or any(not isinstance(f, str) for f in fields):
            raise ConfigurationError(f"{self.source_path}: required_context_fields must be a list of strings")
        if len(fields) != len(set(fields)) or {"gn_id", "ds_id"}.intersection(fields):
            raise ConfigurationError(f"{self.source_path}: required_context_fields contains duplicate or identity fields")
        return list(fields)

    def feature_definitions(self) -> list[FeatureDefinition]:
        definitions = []
        output_columns = set()
        for feature in self.document.get("features", []):
            try:
                selector = feature["source_selector_type"]
                if selector not in RULE_SOURCE_SELECTORS:
                    raise ConfigurationError(
                        f"{self.source_path}: feature '{feature['feature_id']}' has unknown source selector '{selector}'"
                    )
                output = feature["output_column_name"]
                if output in output_columns or output in {"gn_id", "ds_id", *self.required_context_fields}:
                    raise ConfigurationError(f"{self.source_path}: duplicate or reserved output column '{output}'")
                output_columns.add(output)
                definitions.append(FeatureDefinition(
                    feature_id=feature["feature_id"],
                    output_column_name=output,
                    feature_family=feature["feature_family"],
                    enabled=feature.get("enabled", True),
                    source_selector_type=selector,
                    aggregation_method=feature["aggregation_method"],
                    expected_source_metric=feature["expected_source_metric"],
                    description=feature.get("description", ""),
                    version=self.version,
                    direction_metadata=feature.get("direction_metadata"),
                ))
            except KeyError as exc:
                raise ConfigurationError(f"{self.source_path}: feature definition missing '{exc.args[0]}'") from exc
        return definitions

    def normalisation_specs(self) -> tuple[list[NormalisationSpec], str]:
        default_policy = self.document.get("normalisation_defaults", {}).get(
            "constant_feature_policy",
            self.document.get("missing_data_policy", {}).get(
                "constant_feature_policy_default", "exclude_from_aggregation"
            ),
        )
        specs = []
        for feature in self.document.get("features", []):
            # Missing specifications are diagnosed against actual derived features
            # by the engine, preserving support for partial configuration files.
            if "direction" in feature and "method" in feature:
                params = dict(feature.get("method_params", {}))
                params.setdefault("constant_feature_policy", default_policy)
                specs.append(NormalisationSpec(
                    feature_id=feature["feature_id"], direction=feature["direction"],
                    method=feature["method"], version=self.document.get("version", "unknown"),
                    method_params=params,
                ))
        return specs, self.document.get("version", "unknown")


def load_feature_configuration(path: str | Path) -> FeatureConfiguration:
    source = Path(path)
    try:
        with source.open(encoding="utf-8") as stream:
            document = yaml.safe_load(stream)
    except yaml.YAMLError as exc:
        raise ConfigurationError(f"{source}: invalid YAML: {exc}") from exc
    if not isinstance(document, dict):
        raise ConfigurationError(f"{source}: configuration root must be a mapping")
    features = document.get("features", [])
    if not isinstance(features, list):
        raise ConfigurationError(f"{source}: features must be a list")
    seen = set()
    for feature in features:
        if not isinstance(feature, dict) or not isinstance(feature.get("feature_id"), str):
            raise ConfigurationError(f"{source}: every feature must have a string feature_id")
        feature_id = feature["feature_id"]
        if feature_id in seen:
            raise ConfigurationError(f"{source}: duplicate feature_id '{feature_id}'")
        seen.add(feature_id)
    return FeatureConfiguration(source, document)
