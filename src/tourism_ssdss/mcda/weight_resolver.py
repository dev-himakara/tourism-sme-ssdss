import math
from typing import Dict, List, Tuple
from tourism_ssdss.mcda.contracts import ScenarioSpec, ResolvedWeightSet
from tourism_ssdss.features.contracts import NormalisedFeatureSet

class WeightResolver:
    TOLERANCE = 1e-5
    
    def resolve(self, scenario: ScenarioSpec, norm_set: NormalisedFeatureSet) -> ResolvedWeightSet:
        if scenario.aggregation_method != "weighted_sum":
            raise ValueError(f"Unsupported aggregation method: {scenario.aggregation_method}")
            
        # Validate configured weights
        configured_weights = {}
        for c in scenario.criteria:
            if not math.isfinite(c.weight) or c.weight < 0:
                raise ValueError(f"Weight for '{c.feature_id}' must be finite and non-negative. Got {c.weight}")
            configured_weights[c.feature_id] = c.weight
            
        total_configured = sum(configured_weights.values())
        if not math.isfinite(total_configured) or total_configured <= 0:
            raise ValueError("Configured weight total must be > 0.")
            
        if abs(total_configured - 1.0) > self.TOLERANCE:
            raise ValueError(f"Configured weights must sum to 1. Got {total_configured}")
            
        # Build benchmark lookup
        benchmark_map = {bm.feature_id: bm for bm in norm_set.benchmarks}
        
        selected_criteria = list(configured_weights.keys())
        positive_active = []
        zero_weight = []
        inactive_exclusions = {}
        
        for fid in selected_criteria:
            weight = configured_weights[fid]
            if fid not in benchmark_map:
                raise ValueError(f"Selected criterion '{fid}' is missing from normalisation metadata.")
                
            bm = benchmark_map[fid]
            if not bm.active_for_aggregation:
                reason = bm.warning_message or "Marked inactive for aggregation"
                inactive_exclusions[fid] = reason
            elif weight == 0.0:
                zero_weight.append(fid)
            else:
                positive_active.append(fid)
                
        active_weight_total = sum(configured_weights[fid] for fid in positive_active)
        
        if active_weight_total == 0:
            raise ValueError("No positive-weight active criteria remaining after filtering inactive features.")
            
        effective_weights = {}
        for fid in positive_active:
            effective_weights[fid] = configured_weights[fid] / active_weight_total
            
        return ResolvedWeightSet(
            scenario_id=scenario.scenario_id,
            scenario_version=scenario.version,
            aggregation_method=scenario.aggregation_method,
            configured_weights=configured_weights,
            selected_criteria=selected_criteria,
            positive_weight_active_criteria=positive_active,
            effective_weights=effective_weights,
            inactive_exclusions=inactive_exclusions,
            zero_weight_criteria=zero_weight,
            configured_weight_total=total_configured,
            active_weight_total=active_weight_total,
            weight_resolution_policy="renormalise_active",
            normalisation_ref=norm_set.normalisation_config_version
        )
