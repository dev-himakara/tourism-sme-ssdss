"""
Generic feature derivation engine.
"""
from typing import List, Optional
from datetime import datetime
import pandas as pd
import numpy as np

from tourism_ssdss.data.contracts import LoadResult, QualityReport
from tourism_ssdss.knowledge.contracts import RuleSet, FeatureDefinition, DerivationResult, FeatureMetadata, RULE_SOURCE_SELECTORS
from tourism_ssdss.knowledge.taxonomy_mapper import TaxonomyMapper, UnresolvedTaxonomyMappingError

class FeatureDerivationError(Exception):
    pass

class CategoryFeatureDeriver:
    def __init__(self, taxonomy_mapper: TaxonomyMapper, allow_failed_quality: bool = False):
        self.taxonomy_mapper = taxonomy_mapper
        self.allow_failed_quality = allow_failed_quality

    def derive_features(
        self,
        load_result: LoadResult,
        quality_report: QualityReport,
        rule_set: RuleSet,
        feature_definitions: List[FeatureDefinition],
        required_context_fields: Optional[List[str]] = None
    ) -> DerivationResult:

        required_context_fields = required_context_fields or []

        # 1. Quality Gate
        if quality_report.overall_status == "FAIL" and not self.allow_failed_quality:
            raise FeatureDerivationError(
                "Cannot derive features: QualityReport has overall_status='FAIL'. "
                "Explicitly set allow_failed_quality=True to override."
            )

        # 2. Setup output Dataframe with identity columns and required context fields
        df = load_result.df
        identity_cols = ["gn_id", "ds_id"]

        # Verify identity columns exist
        for col in identity_cols:
            if col not in df.columns:
                raise FeatureDerivationError(f"Required identity column '{col}' missing in dataset.")

        # Verify required context fields exist
        for col in required_context_fields:
            if col not in df.columns:
                raise FeatureDerivationError(f"Required context field '{col}' missing from Data Layer LoadResult.")

        # Include both identity columns and required context fields in out_df
        base_cols = identity_cols + required_context_fields
        out_df = df[base_cols].copy()

        feature_metadata: dict[str, FeatureMetadata] = {}
        warnings = []
        seen_features = set()

        # 3. Iterate over feature definitions and apply rules
        for fd in feature_definitions:
            if not fd.enabled:
                continue

            if fd.feature_id in seen_features or fd.output_column_name in out_df.columns:
                raise FeatureDerivationError(f"Duplicate feature or reserved output column: '{fd.feature_id}' / '{fd.output_column_name}'.")
            seen_features.add(fd.feature_id)
            if fd.source_selector_type not in RULE_SOURCE_SELECTORS:
                raise FeatureDerivationError(f"Feature '{fd.feature_id}' has unknown source selector '{fd.source_selector_type}'.")
            source_labels = getattr(rule_set, fd.source_selector_type)

            resolved_cols = []
            # Normal aggregation
            for label in source_labels:
                try:
                    col = self.taxonomy_mapper.resolve_column(label, fd.expected_source_metric, rule_set.rule_set_id)
                except UnresolvedTaxonomyMappingError:
                    if fd.aggregation_method == "passthrough" and fd.ontology_iri is None:
                        col = self.taxonomy_mapper.resolve_passthrough(label, rule_set.rule_set_id)
                    else:
                        raise

                if col not in df.columns:
                    raise FeatureDerivationError(f"Mapped column '{col}' missing from Data Layer LoadResult.")
                resolved_cols.append(col)

            if fd.ontology_iri is not None:
                if not resolved_cols or len(resolved_cols) != len(set(resolved_cols)):
                    raise FeatureDerivationError(f"Invalid source columns for ontology indicator '{fd.feature_id}'.")
                for column in resolved_cols:
                    values = df[column]
                    if (
                        not pd.api.types.is_numeric_dtype(values)
                        or pd.api.types.is_bool_dtype(values)
                        or not np.isfinite(values.to_numpy(dtype=float, na_value=np.nan)).all()
                    ):
                        raise FeatureDerivationError(
                            f"Ontology indicator '{fd.feature_id}' requires finite numeric evidence in '{column}'."
                        )

            # Apply aggregation
            if fd.aggregation_method == "sum":
                if not resolved_cols:
                    out_df[fd.output_column_name] = 0
                else:
                    out_df[fd.output_column_name] = df[resolved_cols].sum(axis=1, skipna=True)
            elif fd.aggregation_method == "mean":
                if not resolved_cols:
                    out_df[fd.output_column_name] = 0
                else:
                    out_df[fd.output_column_name] = df[resolved_cols].mean(axis=1, skipna=True)
            elif fd.aggregation_method == "minimum":
                if not resolved_cols:
                    out_df[fd.output_column_name] = 0
                else:
                    out_df[fd.output_column_name] = df[resolved_cols].min(axis=1, skipna=True)
            elif fd.aggregation_method == "passthrough":
                if not resolved_cols:
                    out_df[fd.output_column_name] = None
                else:
                    # Preserve the existing additive passthrough behaviour.
                    out_df[fd.output_column_name] = df[resolved_cols].sum(axis=1, skipna=True)
            else:
                raise FeatureDerivationError(f"Unsupported aggregation method: {fd.aggregation_method}")

            # Record metadata
            feature_metadata[fd.output_column_name] = {
                "feature_id": fd.feature_id,
                "formula": fd.aggregation_method,
                "resolved_source_columns": resolved_cols,
                "rule_list_selector": fd.source_selector_type,
                "source_metric": fd.expected_source_metric,
                "missing_data_policy": (
                    "Require complete finite source values" if fd.ontology_iri is not None
                    else "skipna=True (pandas default for sum/mean/min)"
                ),
                "rule_set_id": rule_set.rule_set_id,
                "rule_set_version": rule_set.version,
                "feature_definition_version": fd.version
            }

        return DerivationResult(
            derived_features_df=out_df,
            feature_metadata=feature_metadata,
            snapshot_id=quality_report.pipeline_run_id, # using pipeline_run_id as a proxy for snapshot_id based on contracts
            source_schema_version=load_result.schema_version,
            proposed_business_category=rule_set.proposed_business_category,
            rule_set_id=rule_set.rule_set_id,
            rule_set_version=rule_set.version,
            provider_type=rule_set.provider_type,
            feature_definition_version="1.0.0", # we'll extract this properly if passed
            derivation_timestamp=datetime.utcnow(),
            warnings=warnings,
            required_context_fields=tuple(required_context_fields)
        )
