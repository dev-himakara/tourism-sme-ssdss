"""Adapter that extracts canonical evidence inputs and coverage metadata from datasets."""
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import pandas as pd

from tourism_ssdss.data.contracts import LoadResult
from tourism_ssdss.features.contracts import ReadinessPolicy
from tourism_ssdss.knowledge.contracts import DerivationResult


@dataclass(frozen=True)
class EvidenceRecord:
    """Pure-Python canonical evidence and coverage metadata for one GN division."""
    gn_id: str
    ds_id: str
    inputs: Dict[str, Any]
    coverage_metadata: Dict[str, Any]


def _normalize_scalar(value: Any) -> Any:
    """Normalize pandas/numpy missing values to None without coercing malformed strings."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, str) and value.strip() == "":
        return None
    return value


class EvidenceAdapter:
    """Translates DataFrames (LoadResult / DerivationResult) into canonical EvidenceRecords."""

    def extract_pre_derivation_evidence(
        self,
        load_result: LoadResult,
        policy: ReadinessPolicy,
    ) -> List[EvidenceRecord]:
        df = load_result.df
        return self._extract_from_df(df, policy, stage="pre_derivation", col_map={})

    def extract_post_derivation_evidence(
        self,
        derivation_result: DerivationResult,
        policy: ReadinessPolicy,
    ) -> List[EvidenceRecord]:
        col_map = {
            meta["feature_id"]: col
            for col, meta in derivation_result.feature_metadata.items()
            if isinstance(meta.get("feature_id"), str)
        }
        return self._extract_from_df(
            derivation_result.derived_features_df,
            policy,
            stage="post_derivation",
            col_map=col_map,
        )

    def _extract_from_df(
        self,
        df: pd.DataFrame,
        policy: ReadinessPolicy,
        *,
        stage: str,
        col_map: Dict[str, str],
    ) -> List[EvidenceRecord]:
        stage_checks = [c for c in policy.checks if c.stage == stage]
        coverage_fields = set()
        if policy.coverage_policy is not None:
            coverage_fields.add(policy.coverage_policy.coverage_field)
        for check in stage_checks:
            if check.coverage_field:
                coverage_fields.add(check.coverage_field)

        records: List[EvidenceRecord] = []
        for _, row in df.iterrows():
            gn_id = str(row["gn_id"])
            ds_id = str(row["ds_id"])
            inputs: Dict[str, Any] = {}
            for check in stage_checks:
                source_col = col_map.get(check.input_key, check.input_key)
                raw_val = row[source_col] if source_col in df.columns else None
                inputs[check.input_key] = _normalize_scalar(raw_val)

            cov_meta: Dict[str, Any] = {}
            for cov_field in coverage_fields:
                raw_cov = row[cov_field] if cov_field in df.columns else None
                cov_meta[cov_field] = _normalize_scalar(raw_cov)

            records.append(EvidenceRecord(
                gn_id=gn_id,
                ds_id=ds_id,
                inputs=inputs,
                coverage_metadata=cov_meta,
            ))
        return records
