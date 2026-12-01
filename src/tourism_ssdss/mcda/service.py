from tourism_ssdss.exceptions import AggregationError
from tourism_ssdss.mcda.contracts import AggregationResult, ScenarioSpec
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
        return self.evaluate_spec(self.scenario_provider.load_scenario(scenario_id), norm_set)

    def evaluate_spec(self, scenario_spec: ScenarioSpec, norm_set: NormalisedFeatureSet) -> AggregationResult:
        # Validate category compatibility
        norm_cat = getattr(norm_set, "business_category", None)
        if norm_cat is None:
            # Fallback for old artifacts that didn't have business_category
            norm_cat = "Accommodation" if "accommodation" in norm_set.rule_set_id.lower() else norm_set.rule_set_id

        if scenario_spec.proposed_business_category.lower() != norm_cat.lower():
            raise AggregationError(f"Category mismatch: Scenario proposes '{scenario_spec.proposed_business_category}' but norm artifact is for '{norm_cat}'.")
        artifact_directions = getattr(norm_set, "direction_overrides", {})
        if artifact_directions != scenario_spec.normalisation_directions:
            raise AggregationError(
                f"Normalisation directions do not match scenario '{scenario_spec.scenario_id}'. "
                "Re-run normalisation for this scenario."
            )
        benchmarks = {benchmark.feature_id: benchmark for benchmark in norm_set.benchmarks}
        for feature_id, direction in scenario_spec.normalisation_directions.items():
            if getattr(benchmarks.get(feature_id), "direction", None) != direction:
                raise AggregationError(
                    f"Scenario '{scenario_spec.scenario_id}' requires '{feature_id}' to be "
                    f"normalised as '{direction}'. Re-run normalisation for this scenario."
                )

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
