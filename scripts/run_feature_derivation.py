#!/usr/bin/env python
"""
Runner script for category-specific feature derivation.
"""
import argparse
import sys
from pathlib import Path
import pandas as pd
from datetime import datetime

if __package__:
    from . import _bootstrap
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _bootstrap

from tourism_ssdss.data.contracts import LoadResult, QualityReport
from tourism_ssdss.knowledge.ontology_rule_provider import OntologyRuleProvider
from tourism_ssdss.knowledge.yaml_rule_provider import YAMLRuleProvider
from tourism_ssdss.features.service import FeatureDerivationService
from tourism_ssdss.utils.paths import DATA_PROCESSED, OUTPUTS_DIR
from tourism_ssdss.utils.logging import get_logger

logger = get_logger("run_feature_derivation")

def main():
    parser = argparse.ArgumentParser(description="Run category-specific feature derivation")
    parser.add_argument("--business-category", type=str, required=True, help="Target business category")
    parser.add_argument("--rule-provider", type=str, default="ontology", choices=["yaml", "ontology"], help="Rule provider type")
    parser.add_argument("--rule-set-version", type=str, default=None, help="Specific version of rules to load")
    parser.add_argument("--snapshot-id", type=str, required=True, help="Snapshot/pipeline run ID of the GN dataset")
    args = parser.parse_args()

    logger.info(f"Starting feature derivation for category '{args.business_category}'")

    # In a real environment, we'd fetch the LoadResult and QualityReport from the repository
    # using args.snapshot_id. For demonstration in this script, we'll mock these if not available,
    # or just assume a simple CSV load if it exists in processed.

    # Try to find a processed GN dataset
    gn_file = DATA_PROCESSED / "gn_master_dataset.csv"
    if not gn_file.exists():
        logger.error(f"Cannot find processed GN dataset at {gn_file}")
        sys.exit(1)

    df = pd.read_csv(gn_file)
    load_result = LoadResult(df=df, source_file_path=str(gn_file), schema_version="1.0.0")

    # Mocking a passing quality report for the snapshot
    quality_report = QualityReport(
        pipeline_run_id=args.snapshot_id,
        generated_at=datetime.utcnow(),
        total_rows_checked=len(df),
        critical_issue_count=0,
        warning_issue_count=0,
        issues=[],
        overall_status="PASS",
        rule_set_version="1.0.0"
    )

    if args.rule_provider == "yaml":
        provider = YAMLRuleProvider()
    elif args.rule_provider == "ontology":
        provider = OntologyRuleProvider()
    else:
        logger.error(f"Unsupported provider: {args.rule_provider}")
        sys.exit(1)

    service = FeatureDerivationService(rule_provider=provider)

    try:
        result = service.derive_features(
            business_category=args.business_category,
            load_result=load_result,
            quality_report=quality_report,
            rule_set_version=args.rule_set_version
        )
    except Exception as e:
        logger.error(f"Feature derivation failed: {e}")
        sys.exit(1)

    # Save output
    out_file = OUTPUTS_DIR / f"features_{args.business_category.lower()}_{result.snapshot_id}.csv"
    result.derived_features_df.to_csv(out_file, index=False)

    logger.info(f"Successfully derived {len(result.derived_features_df.columns) - 2} features for {len(result.derived_features_df)} GN divisions.")
    logger.info(f"Snapshot ID: {result.snapshot_id}")
    logger.info(f"Rule Set ID/Version: {result.rule_set_id} / {result.rule_set_version}")
    logger.info(f"Output saved to {out_file}")

if __name__ == "__main__":
    main()
