"""Normalise derived indicators using benchmarks from eligible GNs only."""
from datetime import datetime
import logging
from typing import List
import uuid

import pandas as pd

from tourism_ssdss.exceptions import NormalisationError
from tourism_ssdss.features.contracts import (
    GateReport, NormalisationSpec, NormalisationBenchmark, NormalisedFeatureSet,
    ReadinessReport,
)
from tourism_ssdss.knowledge.contracts import DerivationResult

logger = logging.getLogger(__name__)


class NormalisationEngine:
    def process(
        self,
        derivation_result: DerivationResult,
        gate_report: GateReport | ReadinessReport,
        specs: List[NormalisationSpec],
        normalisation_config_version: str,
    ) -> NormalisedFeatureSet:
        spec_map = {}
        for spec in specs:
            if spec.feature_id in spec_map:
                raise NormalisationError(f"Duplicate normalisation spec for feature '{spec.feature_id}'.")
            spec_map[spec.feature_id] = spec

        if isinstance(gate_report, ReadinessReport):
            eligible_gn_ids = gate_report.ready_gn_ids
            report_ref = f"{gate_report.policy_id}:{gate_report.policy_version}"
        else:
            eligible_gn_ids = [result.gn_id for result in gate_report.results if result.passed]
            report_ref = gate_report.gate_config_version

        if not eligible_gn_ids:
            raise NormalisationError("Eligible GN set is empty. Cannot compute normalisation benchmarks on zero rows.")

        df = derivation_result.derived_features_df
        feature_id_to_col = {}
        for column, metadata in derivation_result.feature_metadata.items():
            feature_id = metadata.get("feature_id")
            if not isinstance(feature_id, str):
                raise NormalisationError(f"Column '{column}' has no valid feature_id in derivation metadata.")
            if feature_id in feature_id_to_col:
                raise NormalisationError(f"Duplicate feature_id '{feature_id}' in derivation metadata.")
            if column not in df.columns:
                raise NormalisationError(f"Derived feature column '{column}' is missing from the input DataFrame.")
            if feature_id not in spec_map:
                raise NormalisationError(
                    f"Feature '{feature_id}' is missing from the normalisation config, cannot determine direction/method."
                )
            feature_id_to_col[feature_id] = column

        eligible_df = df[df["gn_id"].isin(eligible_gn_ids)].copy()
        out_df = eligible_df.copy()
        benchmarks = []
        for feature_id, column in feature_id_to_col.items():
            values, benchmark = self._normalise_feature(
                eligible_df[column], column, spec_map[feature_id], len(eligible_gn_ids)
            )
            out_df[column] = values
            benchmarks.append(benchmark)

        return NormalisedFeatureSet(
            normalised_df=out_df,
            benchmarks=benchmarks,
            gate_report_ref=report_ref,
            normalisation_artifact_id=str(uuid.uuid4()),
            normalisation_config_version=normalisation_config_version,
            snapshot_id=derivation_result.snapshot_id,
            business_category=getattr(derivation_result, "proposed_business_category", "Accommodation"),
            rule_set_id=derivation_result.rule_set_id,
            rule_set_version=derivation_result.rule_set_version,
            feature_definition_version=derivation_result.feature_definition_version,
            generation_timestamp=datetime.utcnow(),
        )

    def _normalise_feature(
        self, values: pd.Series, column: str, spec: NormalisationSpec, eligible_count: int,
    ):
        policy = (spec.method_params or {}).get("constant_feature_policy", "exclude_from_aggregation")
        if spec.method == "min_max":
            minimum, maximum = values.min(), values.max()
            constant = bool(maximum == minimum)
            calculation_values = {"min": minimum, "max": maximum}
            benchmark_values = {"min": float(minimum), "max": float(maximum)}
            constant_description = f"value={minimum}"
        elif spec.method == "z_score":
            mean, std = values.mean(), values.std()
            constant = bool(std == 0 or pd.isna(std))
            calculation_values = {"mean": mean, "std": std}
            benchmark_values = {"mean": float(mean), "std": float(std) if not pd.isna(std) else 0.0}
            constant_description = "std=0"
        elif spec.method == "rank":
            raise NotImplementedError("Rank-based normalisation is recognized but not yet implemented.")
        else:
            raise NormalisationError(f"Unknown normalisation method '{spec.method}' for feature '{spec.feature_id}'")

        active, neutral, warning = True, None, None
        if constant:
            warning = (
                f"Feature '{spec.feature_id}' is constant ({constant_description}). Applying policy '{policy}'."
            )
            logger.warning(warning)
            normalised, active, neutral = self._constant_value(policy)
        else:
            # Preserve source numeric precision; serialized benchmarks use floats.
            normalised = self._apply_direction(values, spec, calculation_values)

        benchmark = NormalisationBenchmark(
            feature_id=spec.feature_id,
            column_name=column,
            method=spec.method,
            benchmark_values=benchmark_values,
            eligible_gn_count=eligible_count,
            computed_at=datetime.utcnow(),
            constant_feature=constant,
            constant_feature_policy=policy if constant else None,
            active_for_aggregation=active,
            neutral_value=neutral,
            warning_message=warning,
            direction=spec.direction,
        )
        return normalised, benchmark

    @staticmethod
    def _constant_value(policy: str):
        """Return output value, aggregation activity, and recorded neutral value."""
        if policy == "exclude_from_aggregation":
            return pd.NA, False, None
        if policy == "neutral":
            return 0.5, False, 0.5
        if policy == "zero":
            return 0.0, True, None
        if policy == "one":
            return 1.0, True, None
        raise NormalisationError(f"Unknown constant_feature_policy '{policy}'")

    @staticmethod
    def _apply_direction(values: pd.Series, spec: NormalisationSpec, benchmarks: dict[str, float]) -> pd.Series:
        if spec.direction not in {"cost", "benefit"}:
            raise NormalisationError(f"Unknown direction '{spec.direction}' for feature '{spec.feature_id}'")
        if spec.method == "min_max":
            minimum, maximum = benchmarks["min"], benchmarks["max"]
            if spec.direction == "cost":
                return (maximum - values) / (maximum - minimum)
            return (values - minimum) / (maximum - minimum)
        z_scores = (values - benchmarks["mean"]) / benchmarks["std"]
        return -z_scores if spec.direction == "cost" else z_scores
