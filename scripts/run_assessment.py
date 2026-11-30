"""
Assessment execution entrypoint for the DSS Data Layer.
Runs pre-assessment spatial drift verification, loads and validates data, and snapshots results.
"""
import argparse
import sys
from pathlib import Path

if __package__:
    from . import _bootstrap
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _bootstrap

from tourism_ssdss.data.config_alignment import ConfigurationDriftError
from tourism_ssdss.workflow import AssessmentService

def run_assessment(
    pipeline_config_path: str | Path | None = None,
    dataset_path: str | Path | None = None,
    schema_config_path: str | Path | None = None,
    validation_rules_path: str | Path | None = None,
    snapshot_policy_path: str | Path | None = None,
    dss_config_path: str | Path | None = None,
    snapshots_dir: str | Path | None = None
):
    """Compatibility wrapper around the reusable assessment service."""
    if pipeline_config_path:
        print(f"[PRE-RUN] Checking spatial drift against upstream: {pipeline_config_path}")
    result = AssessmentService().assess(
        pipeline_config_path=pipeline_config_path,
        dataset_path=dataset_path,
        schema_config_path=schema_config_path,
        validation_rules_path=validation_rules_path,
        snapshot_policy_path=snapshot_policy_path,
        dss_config_path=dss_config_path,
        snapshots_dir=snapshots_dir,
    )
    if pipeline_config_path:
        print("[PRE-RUN] Spatial drift check passed: DSS mirror matches upstream pipeline operational bbox.")
    quality = result.quality_report
    print(f"[ASSESSMENT] Validation status: {quality.overall_status} "
          f"(Critical: {quality.critical_issue_count}, Warnings: {quality.warning_issue_count})")
    print(f"[ASSESSMENT] Snapshot created successfully: {result.manifest.snapshot_id}")
    return result.manifest


def main():
    parser = argparse.ArgumentParser(description="Run DSS Data Layer Assessment with pre-run drift check.")
    parser.add_argument("--pipeline-config", type=str, default=None, help="Path to upstream pipeline config/settings.yaml")
    parser.add_argument("--dss-config", type=str, default=None, help="Path to DSS local config/settings.yaml")
    parser.add_argument("--dataset-path", type=str, default=None, help="Path to GN master dataset")
    parser.add_argument("--schema-config", type=str, default=None, help="Path to schema.yaml")
    parser.add_argument("--validation-rules", type=str, default=None, help="Path to validation_rules.yaml")
    parser.add_argument("--snapshot-policy", type=str, default=None, help="Path to snapshot_policy.yaml")
    parser.add_argument("--snapshots-dir", type=str, default=None, help="Directory to store snapshots")
    args = parser.parse_args()

    try:
        manifest = run_assessment(
            pipeline_config_path=args.pipeline_config,
            dss_config_path=args.dss_config,
            dataset_path=args.dataset_path,
            schema_config_path=args.schema_config,
            validation_rules_path=args.validation_rules,
            snapshot_policy_path=args.snapshot_policy,
            snapshots_dir=args.snapshots_dir
        )
        print(f"Assessment complete. Snapshot ID: {manifest.snapshot_id}")
        sys.exit(0)
    except ConfigurationDriftError as e:
        print(f"DRIFT ERROR: {e}", file=sys.stderr)
        sys.exit(2)
    except Exception as e:
        print(f"ASSESSMENT ERROR: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
