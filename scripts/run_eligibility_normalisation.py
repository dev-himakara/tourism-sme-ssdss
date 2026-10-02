import argparse
import sys
import pickle
from pathlib import Path
from datetime import datetime

from tourism_ssdss.features.eligibility_normalisation_service import EligibilityAndNormalisationService
from tourism_ssdss.utils.paths import CONFIGS_DIR, DATA_DIR
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def main():
    parser = argparse.ArgumentParser(description="Run Eligibility Gate and Normalisation stages")
    parser.add_argument("--derivation-result", required=True, help="Path to input DerivationResult pickle file")
    parser.add_argument("--gate-config", required=True, help="Filename of the gate config in configs/gates (e.g. accommodation_gates_v0_1.yaml)")
    parser.add_argument("--normalisation-config", default=str(CONFIGS_DIR / "features" / "category_indicator_definitions.yaml"), help="Path to normalisation config (defaults to category_indicator_definitions.yaml)")
    
    args = parser.parse_args()
    
    derivation_result_path = Path(args.derivation_result)
    if not derivation_result_path.exists():
        logger.error(f"DerivationResult file not found: {derivation_result_path}")
        sys.exit(1)
        
    logger.info(f"Loading DerivationResult from {derivation_result_path}")
    with open(derivation_result_path, "rb") as f:
        derivation_result = pickle.load(f)
        
    service = EligibilityAndNormalisationService(
        feature_definitions_path=Path(args.normalisation_config)
    )
    
    logger.info(f"Running Eligibility and Normalisation Pipeline using gate config: {args.gate_config}")
    
    try:
        gate_report, norm_result = service.run_pipeline(derivation_result, args.gate_config)
    except Exception as e:
        logger.error(f"Pipeline failed: {str(e)}")
        sys.exit(1)
        
    logger.info(f"Eligibility Evaluation completed.")
    logger.info(f"Gate config version: {gate_report.gate_config_version}")
    logger.info(f"Total GNs: {gate_report.total_gns}")
    logger.info(f"Passed: {gate_report.count_passed}")
    logger.info(f"Failed: {gate_report.count_failed}")
    
    # Save outputs
    output_dir = DATA_DIR / "processed" / "normalised_features" / gate_report.snapshot_id
    output_dir.mkdir(parents=True, exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    gate_report_path = output_dir / f"gate_report_{timestamp}.pkl"
    norm_result_path = output_dir / f"normalised_features_{timestamp}.pkl"
    norm_csv_path = output_dir / f"normalised_features_{timestamp}.csv"
    
    with open(gate_report_path, "wb") as f:
        pickle.dump(gate_report, f)
        
    with open(norm_result_path, "wb") as f:
        pickle.dump(norm_result, f)
        
    norm_result.normalised_df.to_csv(norm_csv_path, index=False)
    
    logger.info(f"Outputs saved to {output_dir}")
    logger.info(f"GateReport saved to {gate_report_path.name}")
    logger.info(f"NormalisedFeatureSet saved to {norm_result_path.name}")
    
if __name__ == "__main__":
    main()
