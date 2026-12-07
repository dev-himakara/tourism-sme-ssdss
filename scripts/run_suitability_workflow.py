"""End-to-end CLI runner for the DSS SuitabilityWorkflow (ontology rules + evidence-readiness + MCDA)."""
import argparse
from functools import partial
import json
import logging
import os
import sys
from pathlib import Path

if __package__:
    from . import _bootstrap
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _bootstrap

from tourism_ssdss.data.config import load_supabase_settings
from tourism_ssdss.data.loader import load_gn_master_dataset
from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.data.supabase import load_supabase_dataset
from tourism_ssdss.data.validator import validate_gn_dataset
from tourism_ssdss.export.snapshot_evidence import export_tsvo_snapshot_evidence
from tourism_ssdss.export.turtle_writer import export_tsvo_results
from tourism_ssdss.utils.artifacts import output_timestamp, save_pickle
from tourism_ssdss.utils.logging import configure_cli_logging
from tourism_ssdss.utils.paths import DATA_DIR, PROJECT_ROOT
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
        help="MCDA scenario ID (default: baseline_equal_weight_v2)",
    )
    parser.add_argument("--snapshot-id", default=None, help="Existing snapshot ID to evaluate")
    parser.add_argument("--dataset-path", default=None, help="Raw CSV/Parquet path (used if --snapshot-id omitted)")
    parser.add_argument("--supabase", action="store_true", help="Capture a published Supabase batch before scoring")
    parser.add_argument("--supabase-config", type=Path, help="Override config/supabase.local.yaml")
    parser.add_argument("--ds-id", help="DS division ID for a Supabase capture")
    parser.add_argument("--pipeline-run-id", help="Published upstream run ID, or 'latest' for the current batch")
    parser.add_argument("--pipeline-config", help="Upstream settings YAML for the Supabase spatial bounds check")
    parser.add_argument(
        "--rule-set-version", default=None,
        help="Ontology rule version (Accommodation defaults to 0.1.0; select 0.2.0 for component assessments)",
    )
    parser.add_argument("--run-id", default=None, help="Optional explicit evaluation run ID")
    parser.add_argument("--export-ttl", action="store_true", help="Opt-in export of TSVO results graph to Turtle (.ttl)")
    parser.add_argument(
        "--export-evidence", action="store_true",
        help="Export results and captured Supabase evidence as named graphs (.trig)",
    )
    parser.add_argument("--export-path", default=None, help="Optional explicit output path for Turtle (.ttl) export")
    parser.add_argument("--overwrite-export", action="store_true", help="Allow replacing an existing RDF export")
    args = parser.parse_args()
    if args.export_evidence and (args.dataset_path or not (args.supabase or args.snapshot_id)):
        parser.error("--export-evidence requires --supabase or --snapshot-id for a saved Supabase snapshot.")
    dsn = None
    if args.supabase:
        if args.dataset_path or args.snapshot_id:
            parser.error("--supabase cannot be combined with --dataset-path or --snapshot-id.")
        config_path = args.supabase_config or PROJECT_ROOT / "config" / "supabase.local.yaml"
        try:
            settings = load_supabase_settings(config_path) if args.supabase_config or config_path.exists() else {}
        except ValueError as exc:
            parser.error(str(exc))
        dsn = os.environ.get("DSS_SUPABASE_DSN") or settings.get("dsn")
        args.ds_id = args.ds_id or settings.get("ds_id")
        args.pipeline_run_id = args.pipeline_run_id or settings.get("pipeline_run_id")
        if not args.pipeline_config and settings.get("pipeline_config"):
            args.pipeline_config = config_path.parent / settings["pipeline_config"]
        args.rule_set_version = args.rule_set_version or settings.get("rule_set_version")
        args.scenario_id = args.scenario_id or settings.get("scenario_id")
        if not all((args.ds_id, args.pipeline_run_id, args.pipeline_config)):
            parser.error("Set ds_id, pipeline_run_id, and pipeline_config in the Supabase YAML or via CLI flags.")
    elif any((args.supabase_config, args.ds_id, args.pipeline_run_id, args.pipeline_config)):
        parser.error("--supabase-config, --ds-id, --pipeline-run-id, and --pipeline-config require --supabase.")

    args.scenario_id = args.scenario_id or "baseline_equal_weight_v2"
    workflow = SuitabilityWorkflow.create_default(rule_provider=args.rule_provider)
    repo = SnapshotRepository()
    evaluation_options = {
        "business_category": args.business_category,
        "gate_config_file_name": args.gate_config,
        "scenario_id": args.scenario_id,
        "rule_set_version": args.rule_set_version,
        "run_id": args.run_id,
    }

    try:
        snap_id = args.snapshot_id
        if args.supabase:
            selected_run = None if args.pipeline_run_id == "latest" else args.pipeline_run_id
            assessment = workflow.assessment_service.assess(
                pipeline_config_path=args.pipeline_config,
                dataset_loader=partial(load_supabase_dataset, args.ds_id, selected_run, dsn=dsn),
            )
            snap_id = assessment.manifest.snapshot_id
            logger.info("Saved Supabase snapshot %s", snap_id)
        elif snap_id is None and args.dataset_path is None:
            snap_id = repo.get_latest_snapshot_id()

        if snap_id is not None:
            result = workflow.evaluate_snapshot(repo, snap_id, **evaluation_options)
        else:
            dataset = args.dataset_path
            if dataset is None:
                default_dataset = DATA_DIR / "processed" / "gn_master_dataset" / "gn_master_dataset.csv"
                if not default_dataset.exists():
                    raise FileNotFoundError(
                        "No snapshots or default GN master dataset found. "
                        "Use --dataset-path, --snapshot-id, or --supabase."
                    )
                logger.info("No snapshot found. Loading %s", default_dataset)
                dataset = default_dataset
            load_result = load_gn_master_dataset(dataset)
            _, quality = validate_gn_dataset(load_result)
            result = workflow.evaluate(load_result, quality, **evaluation_options)
            snap_id = quality.pipeline_run_id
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
    if args.supabase:
        context = result.export_context
        aggregation = result.aggregation_result
        run_manifest = {
            "snapshot_id": snap_id,
            "pipeline_run_id": assessment.manifest.pipeline_run_id,
            "ds_id": args.ds_id,
            "evaluation_run_id": context.run_id,
            "evaluated_at": context.run_timestamp.isoformat(),
            "business_category": context.business_category,
            "rule_provider": args.rule_provider,
            "rule_set_id": context.rule_set_id,
            "rule_set_version": context.rule_set_version,
            "readiness_policy_id": rr.policy_id,
            "readiness_policy_version": rr.policy_version,
            "gate_config": args.gate_config,
            "scenario_id": context.scenario_id,
            "scenario_version": context.scenario_version,
            "scenario_digest": aggregation.scenario_digest if aggregation is not None else None,
        }
        (out_dir / f"evaluation_{ts}.json").write_text(json.dumps(run_manifest, indent=2) + "\n", encoding="utf-8")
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

    if args.export_evidence:
        evidence_path = out_dir / f"tsvo_evidence_{ts}.trig"
        try:
            written = export_tsvo_snapshot_evidence(result, repo, evidence_path, overwrite=args.overwrite_export)
            logger.info("TSVO results and snapshot evidence exported to %s", written)
        except Exception as exc:
            logger.error("TSVO snapshot evidence export failed: %s", exc)
            sys.exit(1)


if __name__ == "__main__":
    main()
