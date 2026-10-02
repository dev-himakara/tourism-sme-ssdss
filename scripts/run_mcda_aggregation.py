import argparse
import sys
import pickle
from pathlib import Path
from datetime import datetime
import pandas as pd

from tourism_ssdss.mcda.service import MCDAService
from tourism_ssdss.mcda.yaml_provider import YamlScenarioProvider
from tourism_ssdss.mcda.weight_resolver import WeightResolver
from tourism_ssdss.mcda.aggregation_engine import WeightedSumAggregationEngine
from tourism_ssdss.utils.paths import CONFIGS_DIR, DATA_DIR
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def main():
    parser = argparse.ArgumentParser(description="Run MCDA Weighting and Aggregation")
    parser.add_argument("--normalisation-result", required=True, help="Path to input NormalisedFeatureSet pickle file")
    parser.add_argument("--scenario-id", required=True, help="ID of the scenario to load (e.g. baseline_equal_weight_v1)")
    
    args = parser.parse_args()
    
    norm_result_path = Path(args.normalisation_result)
    if not norm_result_path.exists():
        logger.error(f"NormalisedFeatureSet file not found: {norm_result_path}")
        sys.exit(1)
        
    logger.info(f"Loading NormalisedFeatureSet from {norm_result_path}")
    with open(norm_result_path, "rb") as f:
        norm_set = pickle.load(f)
        
    scenario_provider = YamlScenarioProvider(CONFIGS_DIR / "scenarios")
    weight_resolver = WeightResolver()
    aggregation_engine = WeightedSumAggregationEngine()
    
    service = MCDAService(
        scenario_provider=scenario_provider,
        weight_resolver=weight_resolver,
        aggregation_engine=aggregation_engine
    )
    
    logger.info(f"Running MCDA Aggregation for scenario: {args.scenario_id}")
    
    try:
        result = service.evaluate_scenario(args.scenario_id, norm_set)
    except Exception as e:
        logger.error(f"MCDA Aggregation failed: {str(e)}")
        sys.exit(1)
        
    logger.info("Aggregation completed successfully.")
    
    # Save outputs
    output_dir = DATA_DIR / "processed" / "mcda_results" / result.snapshot_id / args.scenario_id
    output_dir.mkdir(parents=True, exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    result_path = output_dir / f"aggregation_result_{timestamp}.pkl"
    scores_csv_path = output_dir / f"suitability_scores_{timestamp}.csv"
    contrib_csv_path = output_dir / f"contributions_{timestamp}.csv"
    
    with open(result_path, "wb") as f:
        pickle.dump(result, f)
        
    result.suitability_scores.to_csv(scores_csv_path, index=False)
    result.contributions.to_csv(contrib_csv_path, index=False)
    
    logger.info(f"Outputs saved to {output_dir}")
    logger.info(f"AggregationResult saved to {result_path.name}")
    
if __name__ == "__main__":
    main()
