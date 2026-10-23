"""Reusable coordination of existing assessment and model stages.

No calculations live here. Legacy snapshot contents and downstream IDs are
preserved; behaviour corrections can be introduced independently.
"""
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from tourism_ssdss.data.config import load_yaml_config
from tourism_ssdss.data.config_alignment import assert_no_spatial_drift, ConfigurationDriftError
from tourism_ssdss.data.contracts import LoadResult, QualityReport, SnapshotManifest
from tourism_ssdss.data.loader import load_gn_master_dataset
from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.data.validator import validate_gn_dataset
from tourism_ssdss.features.contracts import GateReport, NormalisedFeatureSet
from tourism_ssdss.features.eligibility_normalisation_service import EligibilityAndNormalisationService
from tourism_ssdss.features.service import FeatureDerivationService
from tourism_ssdss.knowledge.contracts import DerivationResult
from tourism_ssdss.mcda.contracts import AggregationResult
from tourism_ssdss.mcda.service import MCDAService
from tourism_ssdss.utils.paths import CONFIGS_DIR, DATA_PROCESSED, DATA_SNAPSHOTS, PROJECT_ROOT


@dataclass
class AssessmentResult:
    load_result: LoadResult
    validated_df: pd.DataFrame
    quality_report: QualityReport
    manifest: SnapshotManifest


@dataclass
class ProcessingResult:
    derivation_result: DerivationResult
    gate_report: GateReport
    normalised_features: NormalisedFeatureSet
    aggregation_result: AggregationResult


class AssessmentService:
    def __init__(self, repository: SnapshotRepository | None = None):
        self.repository = repository

    def assess(
        self,
        pipeline_config_path: str | Path | None = None,
        dataset_path: str | Path | None = None,
        schema_config_path: str | Path | None = None,
        validation_rules_path: str | Path | None = None,
        snapshot_policy_path: str | Path | None = None,
        dss_config_path: str | Path | None = None,
        snapshots_dir: str | Path | None = None,
    ) -> AssessmentResult:
        dss_config = Path(dss_config_path) if dss_config_path else PROJECT_ROOT / "config" / "settings.yaml"
        if pipeline_config_path:
            assert_no_spatial_drift(pipeline_config_path=pipeline_config_path, dss_config_path=dss_config)
        elif dss_config.exists():
            if (load_yaml_config(dss_config) or {}).get("drift_check_required_before_assessment_run", False):
                raise ConfigurationDriftError(
                    f"Drift check is mandatory per {dss_config.name} (drift_check_required_before_assessment_run: true), "
                    "but no upstream pipeline configuration path was provided via --pipeline-config."
                )

        dataset = Path(dataset_path) if dataset_path else DATA_PROCESSED / "gn_master_dataset" / "gn_master_dataset.csv"
        schema = Path(schema_config_path) if schema_config_path else CONFIGS_DIR / "data" / "schema.yaml"
        rules = Path(validation_rules_path) if validation_rules_path else CONFIGS_DIR / "data" / "validation_rules.yaml"
        policy = Path(snapshot_policy_path) if snapshot_policy_path else CONFIGS_DIR / "data" / "snapshot_policy.yaml"
        if self.repository is not None and snapshots_dir is not None:
            raise ValueError("Supply either an assessment repository or snapshots_dir, not both.")
        repository = self.repository if self.repository is not None else SnapshotRepository(
            Path(snapshots_dir) if snapshots_dir else DATA_SNAPSHOTS
        )
        load_result = load_gn_master_dataset(dataset, schema)
        validated_df, quality = validate_gn_dataset(load_result, rules, schema)
        # Preserve existing snapshot data; expose validated_df separately for callers.
        manifest = repository.create_snapshot(
            load_result=load_result,
            quality_report=quality,
            snapshot_policy_path=policy,
            pipeline_config_path=pipeline_config_path,
            pipeline_config_alignment_status="matched" if pipeline_config_path else "not_checked",
            schema_config_path=schema,
            dss_config_path=dss_config,
        )
        return AssessmentResult(load_result, validated_df, quality, manifest)


class SuitabilityWorkflow:
    """Compose injectable services for scripts, notebooks, and future interfaces."""

    def __init__(
        self,
        feature_service: FeatureDerivationService,
        eligibility_service: EligibilityAndNormalisationService,
        mcda_service: MCDAService,
        *,
        assessment_service: AssessmentService | None = None,
    ):
        self.feature_service = feature_service
        self.eligibility_service = eligibility_service
        self.mcda_service = mcda_service
        self.assessment_service = assessment_service if assessment_service is not None else AssessmentService()

    def evaluate(
        self, load_result: LoadResult, quality_report: QualityReport,
        business_category: str, gate_config_file_name: str, scenario_id: str,
        rule_set_version: str | None = None,
    ) -> ProcessingResult:
        derivation = self.feature_service.derive_features(
            business_category=business_category, load_result=load_result,
            quality_report=quality_report, rule_set_version=rule_set_version,
        )
        gates, normalised = self.eligibility_service.run_pipeline(derivation, gate_config_file_name)
        aggregation = self.mcda_service.evaluate_scenario(scenario_id, normalised)
        return ProcessingResult(derivation, gates, normalised, aggregation)

    def evaluate_snapshot(
        self, repository: SnapshotRepository, snapshot_id: str,
        business_category: str, gate_config_file_name: str, scenario_id: str,
        rule_set_version: str | None = None,
        snapshot_policy_path: str | Path | None = None,
    ) -> ProcessingResult:
        df, manifest, quality = repository.load_snapshot(snapshot_id, snapshot_policy_path)
        load_result = LoadResult(df, manifest.source_file_path, manifest.schema_version)
        return self.evaluate(
            load_result, quality, business_category, gate_config_file_name, scenario_id, rule_set_version
        )

    def run(
        self, business_category: str, gate_config_file_name: str, scenario_id: str,
        *, rule_set_version: str | None = None, **assessment_options,
    ) -> tuple[AssessmentResult, ProcessingResult]:
        assessment = self.assessment_service.assess(**assessment_options)
        processing = self.evaluate(
            assessment.load_result, assessment.quality_report, business_category,
            gate_config_file_name, scenario_id, rule_set_version,
        )
        return assessment, processing
