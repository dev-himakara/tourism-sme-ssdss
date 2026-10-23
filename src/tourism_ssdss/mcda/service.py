from tourism_ssdss.exceptions import AggregationError
from tourism_ssdss.mcda.contracts import AggregationResult
from tourism_ssdss.features.contracts import NormalisedFeatureSet
from tourism_ssdss.mcda.scenario_provider import ScenarioProvider
from tourism_ssdss.mcda.weight_resolver import WeightResolver
from tourism_ssdss.mcda.aggregation_engine import WeightedSumAggregationEngine

class MCDAService:
    def __init__(
        self,
        scenario_provider: ScenarioProvider,
        weight_resolver: WeightResolver,
        aggregation_engine: WeightedSumAggregationEngine
    ):
        self.scenario_provider = scenario_provider
        self.weight_resolver = weight_resolver
        self.aggregation_engine = aggregation_engine

    def evaluate_scenario(self, scenario_id: str, norm_set: NormalisedFeatureSet) -> AggregationResult:
        # 1. Load scenario config
        scenario_spec = self.scenario_provider.load_scenario(scenario_id)

        # Validate category compatibility
        norm_cat = getattr(norm_set, "business_category", None)
        if norm_cat is None:
            # Fallback for old artifacts that didn't have business_category
            norm_cat = "Accommodation" if "accommodation" in norm_set.rule_set_id.lower() else norm_set.rule_set_id

        if scenario_spec.proposed_business_category.lower() != norm_cat.lower():
            raise AggregationError(f"Category mismatch: Scenario proposes '{scenario_spec.proposed_business_category}' but norm artifact is for '{norm_cat}'.")

        # 2. Resolve weights
        resolved_weights = self.weight_resolver.resolve(scenario_spec, norm_set)

        # 3. Aggregate
        result = self.aggregation_engine.aggregate(
            norm_set=norm_set,
            resolved_weights=resolved_weights,
            scenario_status=scenario_spec.status,
            scenario_digest=scenario_spec.config_digest
        )

        return result
