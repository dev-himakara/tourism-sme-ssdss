import pandas as pd
import numpy as np
from datetime import datetime
from tourism_ssdss.features.contracts import NormalisedFeatureSet
from tourism_ssdss.mcda.contracts import ResolvedWeightSet, AggregationResult

class WeightedSumAggregationEngine:
    TOLERANCE = 1e-4
    
    def aggregate(self, norm_set: NormalisedFeatureSet, resolved_weights: ResolvedWeightSet, scenario_status: str, scenario_digest: str = None) -> AggregationResult:
        if resolved_weights.normalisation_ref != norm_set.normalisation_artifact_id:
            raise ValueError(f"Resolved weights bound to artifact '{resolved_weights.normalisation_ref}' cannot be applied to artifact '{norm_set.normalisation_artifact_id}'")
            
        df = norm_set.normalised_df
        
        # Check uniqueness of GN identity
        if df['gn_id'].duplicated().any():
            raise ValueError("Duplicate GN identities found in input normalisation data.")
            
        benchmark_map = {bm.feature_id: bm for bm in norm_set.benchmarks}
        
        # We need the column mapping to get values from dataframe
        # In our normalisation implementation, NormalisationBenchmark has 'column_name'
        
        contributions_list = []
        scores_map = {gn_id: 0.0 for gn_id in df['gn_id']}
        
        for fid in resolved_weights.positive_weight_active_criteria:
            bm = benchmark_map[fid]
            
            if not hasattr(bm, "column_name"):
                raise ValueError("Normalisation artifact is from an older schema version missing 'column_name'. Please migrate the artifact or re-run normalisation.")
                
            col_name = bm.column_name
            
            if col_name not in df.columns:
                raise ValueError(f"Required active column '{col_name}' for feature '{fid}' not found in normalisation data.")
                
            if bm.method == "z_score":
                raise ValueError(f"Feature '{fid}' uses 'z_score' normalisation which is not bounded. Weighted sum requires bounded [0,1] inputs.")
                
            eff_weight = resolved_weights.effective_weights[fid]
            conf_weight = resolved_weights.configured_weights[fid]
            
            for idx, row in df.iterrows():
                gn_id = row['gn_id']
                val = row[col_name]
                
                if pd.isna(val) or not np.isfinite(val):
                    raise ValueError(f"Missing or non-finite value found for active feature '{fid}' in GN '{gn_id}'.")
                    
                if val < -self.TOLERANCE or val > 1.0 + self.TOLERANCE:
                    raise ValueError(f"Value {val} for active feature '{fid}' in GN '{gn_id}' falls outside [0,1].")
                    
                contribution = val * eff_weight
                scores_map[gn_id] += contribution
                
                contributions_list.append({
                    "gn_id": gn_id,
                    "feature_id": fid,
                    "normalised_value": val,
                    "configured_weight": conf_weight,
                    "effective_weight": eff_weight,
                    "weighted_contribution": contribution
                })
                
        # Preserve input identity order
        scores_df = pd.DataFrame([{"gn_id": gn_id, "suitability_score": scores_map[gn_id]} for gn_id in df['gn_id']])
        contrib_df = pd.DataFrame(contributions_list)
        
        # Ensure scores are within [0,1]
        if not scores_df.empty:
            if scores_df['suitability_score'].min() < -self.TOLERANCE or scores_df['suitability_score'].max() > 1.0 + self.TOLERANCE:
                raise ValueError("Calculated suitability scores fall outside the [0,1] bounds.")
                
        return AggregationResult(
            suitability_scores=scores_df,
            contributions=contrib_df,
            resolved_weights=resolved_weights,
            scenario_id=resolved_weights.scenario_id,
            scenario_version=resolved_weights.scenario_version,
            scenario_status=scenario_status,
            scenario_digest=scenario_digest,
            normalisation_ref=norm_set.normalisation_config_version,
            snapshot_id=norm_set.snapshot_id,
            generation_timestamp=datetime.utcnow()
        )
