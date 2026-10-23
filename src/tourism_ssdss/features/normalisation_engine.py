import pandas as pd
from typing import List
from datetime import datetime

from tourism_ssdss.features.contracts import (
    GateReport,
    NormalisationSpec,
    NormalisationBenchmark,
    NormalisedFeatureSet
)
from tourism_ssdss.knowledge.contracts import DerivationResult
import uuid

class NormalisationEngine:
    def process(
        self,
        derivation_result: DerivationResult,
        gate_report: GateReport,
        specs: List[NormalisationSpec],
        normalisation_config_version: str
    ) -> NormalisedFeatureSet:
        
        # Create map of specs
        spec_map = {s.feature_id: s for s in specs}
        
        # Check if all specs refer to features present in DerivationResult
        # Wait, the requirement says: "If a normalisation config references a feature without a configured direction/method, raise a clear, specific exception identifying the missing feature and the config source."
        
        # Identify eligible GNs
        eligible_gn_ids = [res.gn_id for res in gate_report.results if res.passed]
        
        if not eligible_gn_ids:
            raise ValueError("Eligible GN set is empty. Cannot compute normalisation benchmarks on zero rows.")
            
        df = derivation_result.derived_features_df
        
        # Find feature columns to normalise. These are typically columns that start with 'feat_' or we just use spec_map keys
        # Wait, the spec references feature_id (e.g. 'direct_competitor_density'). The column name in DataFrame is `feat_competitor_density`.
        # How do we map feature_id to column_name?
        # DerivationResult.feature_metadata has the mapping: output_column_name -> { "feature_id": ... }
        
        feature_id_to_col = {}
        for col_name, meta in derivation_result.feature_metadata.items():
            feature_id_to_col[meta["feature_id"]] = col_name
            
        # Check if any feature in DerivationResult lacks a spec
        for f_id in feature_id_to_col.keys():
            if f_id not in spec_map:
                raise ValueError(f"Feature '{f_id}' is missing from the normalisation config, cannot determine direction/method.")
                
        # Exclude ineligible GN divisions before benchmark computation
        eligible_df = df[df['gn_id'].isin(eligible_gn_ids)].copy()
        
        benchmarks = []
        # output df contains only eligible GNs
        out_df = eligible_df.copy()
        
        for f_id, col_name in feature_id_to_col.items():
            spec = spec_map[f_id]
            
            # Policy for constant features
            constant_policy = "exclude_from_aggregation"
            if spec.method_params and "constant_feature_policy" in spec.method_params:
                constant_policy = spec.method_params["constant_feature_policy"]
                
            is_constant = False
            active_for_aggregation = True
            neutral_value = None
            warning_message = None
                
            if spec.method == "min_max":
                c_min = eligible_df[col_name].min()
                c_max = eligible_df[col_name].max()
                
                if c_max == c_min:
                    is_constant = True
                    warning_message = f"Feature '{f_id}' is constant (value={c_min}). Applying policy '{constant_policy}'."
                    import logging
                    logging.getLogger(__name__).warning(warning_message)
                    
                    if constant_policy == "exclude_from_aggregation":
                        out_df[col_name] = pd.NA
                        active_for_aggregation = False
                    elif constant_policy == "neutral":
                        out_df[col_name] = 0.5
                        neutral_value = 0.5
                        active_for_aggregation = False
                    elif constant_policy == "zero":
                        out_df[col_name] = 0.0
                    elif constant_policy == "one":
                        out_df[col_name] = 1.0
                    else:
                        raise ValueError(f"Unknown constant_feature_policy '{constant_policy}'")
                else:
                    if spec.direction == "cost":
                        out_df[col_name] = (c_max - eligible_df[col_name]) / (c_max - c_min)
                    elif spec.direction == "benefit":
                        out_df[col_name] = (eligible_df[col_name] - c_min) / (c_max - c_min)
                    else:
                        raise ValueError(f"Unknown direction '{spec.direction}' for feature '{f_id}'")
                        
                benchmarks.append(NormalisationBenchmark(
                    feature_id=f_id,
                    column_name=col_name,
                    method="min_max",
                    benchmark_values={"min": float(c_min), "max": float(c_max)},
                    eligible_gn_count=len(eligible_gn_ids),
                    computed_at=datetime.utcnow(),
                    constant_feature=is_constant,
                    constant_feature_policy=constant_policy if is_constant else None,
                    active_for_aggregation=active_for_aggregation,
                    neutral_value=neutral_value,
                    warning_message=warning_message
                ))
                
            elif spec.method == "z_score":
                c_mean = eligible_df[col_name].mean()
                c_std = eligible_df[col_name].std()
                
                if c_std == 0 or pd.isna(c_std):
                    is_constant = True
                    warning_message = f"Feature '{f_id}' is constant (std=0). Applying policy '{constant_policy}'."
                    import logging
                    logging.getLogger(__name__).warning(warning_message)
                    
                    if constant_policy == "exclude_from_aggregation":
                        out_df[col_name] = pd.NA
                        active_for_aggregation = False
                    elif constant_policy == "neutral":
                        out_df[col_name] = 0.5
                        neutral_value = 0.5
                        active_for_aggregation = False
                    elif constant_policy == "zero":
                        out_df[col_name] = 0.0
                    elif constant_policy == "one":
                        out_df[col_name] = 1.0
                    else:
                        raise ValueError(f"Unknown constant_feature_policy '{constant_policy}'")
                else:
                    z_scores = (eligible_df[col_name] - c_mean) / c_std
                    if spec.direction == "cost":
                        out_df[col_name] = -z_scores
                    elif spec.direction == "benefit":
                        out_df[col_name] = z_scores
                    else:
                        raise ValueError(f"Unknown direction '{spec.direction}' for feature '{f_id}'")
                        
                benchmarks.append(NormalisationBenchmark(
                    feature_id=f_id,
                    column_name=col_name,
                    method="z_score",
                    benchmark_values={"mean": float(c_mean), "std": float(c_std) if not pd.isna(c_std) else 0.0},
                    eligible_gn_count=len(eligible_gn_ids),
                    computed_at=datetime.utcnow(),
                    constant_feature=is_constant,
                    constant_feature_policy=constant_policy if is_constant else None,
                    active_for_aggregation=active_for_aggregation,
                    neutral_value=neutral_value,
                    warning_message=warning_message
                ))
            elif spec.method == "rank":
                raise NotImplementedError("Rank-based normalisation is recognized but not yet implemented.")
            else:
                raise ValueError(f"Unknown normalisation method '{spec.method}' for feature '{f_id}'")
                
        return NormalisedFeatureSet(
            normalised_df=out_df,
            benchmarks=benchmarks,
            gate_report_ref=gate_report.gate_config_version,
            normalisation_artifact_id=str(uuid.uuid4()),
            normalisation_config_version=normalisation_config_version,
            snapshot_id=derivation_result.snapshot_id,
            business_category=getattr(derivation_result, "proposed_business_category", "Accommodation"), # Fallback for old tests
            rule_set_id=derivation_result.rule_set_id,
            rule_set_version=derivation_result.rule_set_version,
            feature_definition_version=derivation_result.feature_definition_version,
            generation_timestamp=datetime.utcnow()
        )
