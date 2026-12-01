import argparse
import logging
import sys
from pathlib import Path

import yaml

if __package__:
    from . import _bootstrap
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _bootstrap

from tourism_ssdss.data.loader import load_gn_master_dataset
from tourism_ssdss.features.eligibility_normalisation_service import EligibilityAndNormalisationService
from tourism_ssdss.mcda.yaml_provider import YamlScenarioProvider
from tourism_ssdss.utils.artifacts import load_pickle, output_timestamp, save_pickle
from tourism_ssdss.utils.logging import configure_cli_logging
from tourism_ssdss.utils.paths import CONFIGS_DIR, DATA_DIR

configure_cli_logging()
logger = logging.getLogger(__name__)


def _is_readiness_policy(gates_dir: Path, config_file_name: str) -> bool:
    path = gates_dir / config_file_name
    if not path.exists():
        return False
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return isinstance(data, dict) and data.get("policy_type") == "evidence_readiness"


def main():
    parser = argparse.ArgumentParser(description="Run Evidence-Readiness Gate (or legacy Eligibility Gate) and Normalisation stages")
    parser.add_argument("--derivation-result", required=True, help="Path to input DerivationResult pickle file")
    parser.add_argument(
        "--gate-config",
        default="accommodation_readiness_v1_0.yaml",
        help="Filename of the readiness/gate config in configs/gates (default: accommodation_readiness_v1_0.yaml)",
    )
    parser.add_argument(
        "--dataset-path",
        default=None,
        help="Optional path to raw GN master CSV/Parquet for pre-derivation readiness checks",
    )
    parser.add_argument(
        "--normalisation-config",
        default=str(CONFIGS_DIR / "features" / "category_indicator_definitions.yaml"),
        help="Path to normalisation config (defaults to category_indicator_definitions.yaml)",
    )

    parser.add_argument("--scenario-id", help="Optional scenario that specifies normalisation direction overrides")
    args = parser.parse_args()

    derivation_result_path = Path(args.derivation_result)
    if not derivation_result_path.exists():
        logger.error(f"DerivationResult file not found: {derivation_result_path}")
        sys.exit(1)

    logger.info(f"Loading DerivationResult from {derivation_result_path}")
    derivation_result = load_pickle(derivation_result_path)
    directions = None
    if args.scenario_id:
        scenario = YamlScenarioProvider(CONFIGS_DIR / "scenarios").load_scenario(args.scenario_id)
        directions = scenario.normalisation_directions

    service = EligibilityAndNormalisationService(
        feature_definitions_path=Path(args.normalisation_config)
    )

    output_dir = DATA_DIR / "processed" / "normalised_features" / derivation_result.snapshot_id
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = output_timestamp()

    if _is_readiness_policy(service.gate_config_provider.gates_dir, args.gate_config):
        logger.info(f"Running Evidence-Readiness and Normalisation Pipeline using policy: {args.gate_config}")
        try:
            category = getattr(derivation_result, "proposed_business_category", "Accommodation")
            policy = service.gate_config_provider.resolve_readiness_policy(
                category,
                args.gate_config,
                feature_definitions_path=service.feature_definitions_path,
            )
            if args.dataset_path:
                load_result = load_gn_master_dataset(args.dataset_path)
                pre_results = service.evaluate_pre_derivation_readiness(load_result, policy)
            else:
                pre_results = service.readiness_evaluator.evaluate(
                    policy,
                    service.evidence_adapter.extract_post_derivation_evidence(derivation_result, policy),
                    stage="post_derivation",
                )
            readiness_report = service.evaluate_post_derivation_readiness(derivation_result, policy, pre_results)
            norm_result = service.normalise_ready(derivation_result, readiness_report, directions=directions)
        except Exception as e:
            logger.error(f"Pipeline failed: {str(e)}")
            sys.exit(1)

        logger.info("Evidence-Readiness Evaluation completed.")
        logger.info(f"Policy: {readiness_report.policy_id} v{readiness_report.policy_version}")
        logger.info(f"Total GNs: {readiness_report.total_gns}")
        logger.info(f"READY_FOR_SCORING: {readiness_report.count_ready}")
        logger.info(f"INSUFFICIENT_EVIDENCE: {readiness_report.count_insufficient_evidence}")
        logger.info(f"INVALID_INPUT: {readiness_report.count_invalid_input}")

        readiness_path = output_dir / f"readiness_report_{timestamp}.pkl"
        save_pickle(readiness_report, readiness_path)
        logger.info(f"ReadinessReport saved to {readiness_path.name}")
    else:
        logger.info(f"Running legacy Eligibility and Normalisation Pipeline using gate config: {args.gate_config}")
        try:
            gate_report, norm_result = service.run_pipeline(
                derivation_result, args.gate_config, directions=directions,
            )
        except Exception as e:
            logger.error(f"Pipeline failed: {str(e)}")
            sys.exit(1)

        logger.info("Eligibility Evaluation completed.")
        logger.info(f"Gate config version: {gate_report.gate_config_version}")
        logger.info(f"Total GNs: {gate_report.total_gns}")
        logger.info(f"Passed: {gate_report.count_passed}")
        logger.info(f"Failed: {gate_report.count_failed}")

        gate_report_path = output_dir / f"gate_report_{timestamp}.pkl"
        save_pickle(gate_report, gate_report_path)
        logger.info(f"GateReport saved to {gate_report_path.name}")

    norm_result_path = output_dir / f"normalised_features_{timestamp}.pkl"
    norm_csv_path = output_dir / f"normalised_features_{timestamp}.csv"
    save_pickle(norm_result, norm_result_path)
    norm_result.normalised_df.to_csv(norm_csv_path, index=False)

    logger.info(f"Outputs saved to {output_dir}")
    logger.info(f"NormalisedFeatureSet saved to {norm_result_path.name}")


if __name__ == "__main__":
    main()
