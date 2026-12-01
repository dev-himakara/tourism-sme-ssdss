"""End-to-end CLI runner for the DSS SuitabilityWorkflow (ontology rules + evidence-readiness + MCDA)."""
import argparse
from datetime import datetime, timezone
import logging
import sys
from pathlib import Path

if __package__:
    from . import _bootstrap
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _bootstrap

from tourism_ssdss.data.contracts import QualityReport
from tourism_ssdss.data.loader import load_gn_master_dataset
from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.data.validator import validate_gn_dataset
from tourism_ssdss.export.turtle_writer import export_tsvo_results
from tourism_ssdss.utils.artifacts import output_timestamp, save_pickle
from tourism_ssdss.utils.logging import configure_cli_logging
from tourism_ssdss.utils.paths import DATA_DIR
from tourism_ssdss.workflow import SuitabilityWorkflow

configure_cli_logging()
logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(
        description="Run full DSS SuitabilityWorkflow with evidence-readiness gating."
    )
    parser.add_argument("--business-category", default="Accommodation", help="Target business category")
    parser.add_argument(
        "--rule-provider",
        default="ontology",
        choices=["ontology", "yaml"],
        help="Rule provider (default: ontology)",
    )
    parser.add_argument(
        "--gate-config",
        default=None,
        help="Optional readiness policy filename in configs/gates (defaults to category policy)",
    )
    parser.add_argument(
        "--scenario-id",
        default="baseline_equal_weight_v2",
        help="MCDA scenario ID (default: baseline_equal_weight_v2)",
    )
    parser.add_argument("--snapshot-id", default=None, help="Existing snapshot ID to evaluate")
    parser.add_argument("--dataset-path", default=None, help="Raw CSV/Parquet path (used if --snapshot-id omitted)")
    parser.add_argument(
        "--rule-set-version", default=None,
        help="Ontology rule version (Accommodation defaults to 0.1.0; select 0.2.0 for component assessments)",
    )
    parser.add_argument("--run-id", default=None, help="Optional explicit evaluation run ID")
    parser.add_argument("--export-ttl", action="store_true", help="Opt-in export of TSVO results graph to Turtle (.ttl)")
    parser.add_argument("--export-path", default=None, help="Optional explicit output path for Turtle (.ttl) export")
    parser.add_argument("--overwrite-export", action="store_true", help="Allow overwriting an existing .ttl export")
    args = parser.parse_args()

    workflow = SuitabilityWorkflow.create_default(rule_provider=args.rule_provider)

    try:
        if args.snapshot_id:
            repo = SnapshotRepository()
            result = workflow.evaluate_snapshot(
                repo,
                args.snapshot_id,
                business_category=args.business_category,
                gate_config_file_name=args.gate_config,
                scenario_id=args.scenario_id,
                rule_set_version=args.rule_set_version,
                run_id=args.run_id,
            )
            snap_id = args.snapshot_id
        elif args.dataset_path:
            load_result = load_gn_master_dataset(args.dataset_path)
            _, quality = validate_gn_dataset(load_result)
            result = workflow.evaluate(
                load_result,
                quality,
                business_category=args.business_category,
                gate_config_file_name=args.gate_config,
                scenario_id=args.scenario_id,
                rule_set_version=args.rule_set_version,
                run_id=args.run_id,
            )
            snap_id = quality.pipeline_run_id
        else:
            repo = SnapshotRepository()
            latest_id = repo.get_latest_snapshot_id()
            if latest_id is not None:
                result = workflow.evaluate_snapshot(
                    repo,
                    latest_id,
                    business_category=args.business_category,
                    gate_config_file_name=args.gate_config,
                    scenario_id=args.scenario_id,
                    rule_set_version=args.rule_set_version,
                    run_id=args.run_id,
                )
                snap_id = latest_id
            else:
                default_dataset = DATA_DIR / "processed" / "gn_master_dataset" / "gn_master_dataset.csv"
                if default_dataset.exists():
                    logger.info(
                        f"No snapshots found in data/snapshots; falling back to default master dataset: {default_dataset}"
                    )
                    load_result = load_gn_master_dataset(default_dataset)
                    _, quality = validate_gn_dataset(load_result)
                    result = workflow.evaluate(
                        load_result,
                        quality,
                        business_category=args.business_category,
                        gate_config_file_name=args.gate_config,
                        scenario_id=args.scenario_id,
                        rule_set_version=args.rule_set_version,
                        run_id=args.run_id,
                    )
                    snap_id = quality.pipeline_run_id
                else:
                    logger.error(
                        f"No snapshots found in data/snapshots and default dataset not found at {default_dataset}. "
                        "Please provide --dataset-path or --snapshot-id."
                    )
                    sys.exit(1)
    except Exception as exc:
        logger.error(f"SuitabilityWorkflow failed: {exc}")
        sys.exit(1)

    rr = result.readiness_report
    logger.info(
        f"Readiness summary ({rr.policy_id} v{rr.policy_version}): "
        f"total={rr.total_gns}, READY={rr.count_ready}, "
        f"INSUFFICIENT_EVIDENCE={rr.count_insufficient_evidence}, INVALID_INPUT={rr.count_invalid_input}"
    )

    out_dir = DATA_DIR / "processed" / "mcda_results" / snap_id / args.scenario_id
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = output_timestamp()
    out_csv = out_dir / f"assessment_output_{ts}.csv"
    result.assessment_output.to_csv(out_csv, index=False)
    save_pickle(rr, out_dir / f"readiness_report_{ts}.pkl")
    if result.aggregation_result is not None:
        save_pickle(result.aggregation_result, out_dir / f"aggregation_result_{ts}.pkl")
    logger.info(f"Assessment output saved to {out_csv}")

    if args.export_ttl or args.export_path:
        ttl_path = Path(args.export_path) if args.export_path else (
            out_dir / f"tsvo_results_{snap_id}_{args.scenario_id}_{result.export_context.run_id}.ttl"
        )
        try:
            written = export_tsvo_results(result, ttl_path, overwrite=args.overwrite_export)
            logger.info(f"TSVO results Turtle exported to {written}")
        except Exception as exc:
            logger.error(f"TSVO results export failed: {exc}")
            sys.exit(1)


if __name__ == "__main__":
    main()
