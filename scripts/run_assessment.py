"""
Assessment execution entrypoint for the DSS Data Layer.
Runs pre-assessment spatial drift verification, loads and validates data, and snapshots results.
"""
import argparse
import sys
from pathlib import Path
import yaml

# Add src to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tourism_ssdss.data.config_alignment import assert_no_spatial_drift, ConfigurationDriftError
from tourism_ssdss.data.loader import load_gn_master_dataset
from tourism_ssdss.data.validator import validate_gn_dataset
from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.utils.paths import DATA_PROCESSED, CONFIGS_DIR, DATA_SNAPSHOTS, PROJECT_ROOT

def run_assessment(
    pipeline_config_path: str | Path | None = None,
    dataset_path: str | Path | None = None,
    schema_config_path: str | Path | None = None,
    validation_rules_path: str | Path | None = None,
    snapshot_policy_path: str | Path | None = None,
    dss_config_path: str | Path | None = None,
    snapshots_dir: str | Path | None = None
):
    """
    Executes the assessment workflow with automatic pre-run spatial drift verification.
    """
    dss_config = Path(dss_config_path) if dss_config_path else (PROJECT_ROOT / "config" / "settings.yaml")
    
    # 1. Automatic Pre-Run Spatial Drift Check
    if pipeline_config_path:
        print(f"[PRE-RUN] Checking spatial drift against upstream: {pipeline_config_path}")
        assert_no_spatial_drift(pipeline_config_path=pipeline_config_path, dss_config_path=dss_config)
        print("[PRE-RUN] Spatial drift check passed: DSS mirror matches upstream pipeline operational bbox.")
    else:
        # Check if settings.yaml enforces mandatory drift check
        if dss_config.exists():
            with open(dss_config, "r", encoding="utf-8") as f:
                dss_conf = yaml.safe_load(f) or {}
            if dss_conf.get("drift_check_required_before_assessment_run", False):
                raise ConfigurationDriftError(
                    f"Drift check is mandatory per {dss_config.name} (drift_check_required_before_assessment_run: true), "
                    "but no upstream pipeline configuration path was provided via --pipeline-config."
                )

    # 2. Paths
    dataset_p = Path(dataset_path) if dataset_path else (DATA_PROCESSED / "gn_master_dataset" / "gn_master_dataset.csv")
    schema_p = Path(schema_config_path) if schema_config_path else (CONFIGS_DIR / "data" / "schema.yaml")
    rules_p = Path(validation_rules_path) if validation_rules_path else (CONFIGS_DIR / "data" / "validation_rules.yaml")
    policy_p = Path(snapshot_policy_path) if snapshot_policy_path else (CONFIGS_DIR / "data" / "snapshot_policy.yaml")
    snapshots_root = Path(snapshots_dir) if snapshots_dir else DATA_SNAPSHOTS

    # 3. Load Dataset
    print(f"[ASSESSMENT] Loading dataset from {dataset_p}...")
    load_result = load_gn_master_dataset(dataset_p, schema_p)

    # 4. Validate Dataset
    print("[ASSESSMENT] Validating dataset...")
    validated_df, quality_report = validate_gn_dataset(load_result, rules_p, schema_p)
    print(f"[ASSESSMENT] Validation status: {quality_report.overall_status} "
          f"(Critical: {quality_report.critical_issue_count}, Warnings: {quality_report.warning_issue_count})")

    # 5. Snapshot Repository
    print(f"[ASSESSMENT] Creating snapshot under {snapshots_root}...")
    repo = SnapshotRepository(snapshots_root)
    manifest = repo.create_snapshot(
        load_result=load_result,
        quality_report=quality_report,
        snapshot_policy_path=policy_p,
        pipeline_config_path=pipeline_config_path,
        pipeline_config_alignment_status="matched" if pipeline_config_path else "not_checked"
    )
    print(f"[ASSESSMENT] Snapshot created successfully: {manifest.snapshot_id}")
    return manifest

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
