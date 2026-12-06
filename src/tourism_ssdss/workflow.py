"""Reusable coordination of existing assessment and model stages.

No calculations live here. Legacy snapshot contents and downstream IDs are
preserved; behaviour corrections can be introduced independently.
"""
from dataclasses import dataclass
from collections.abc import Callable
from datetime import datetime, timezone
import math
from pathlib import Path
from typing import Optional
import uuid

import pandas as pd
import yaml

from tourism_ssdss.data.config import load_yaml_config
from tourism_ssdss.data.config_alignment import assert_no_spatial_drift, ConfigurationDriftError
from tourism_ssdss.data.contracts import LoadResult, QualityReport, SnapshotManifest
from tourism_ssdss.data.loader import load_gn_master_dataset
from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.data.validator import validate_gn_dataset
from tourism_ssdss.export.adapter import (
    CompetitionRelationshipInput,
    EvaluationExportContext,
    SpatialObservationInput,
)
from tourism_ssdss.export.turtle_writer import export_tsvo_results
from tourism_ssdss.export.assessment_evidence import collect_component_evidence
from tourism_ssdss.features.category_feature_deriver import FeatureDerivationError
from tourism_ssdss.features.contracts import (
    GateReport, NormalisedFeatureSet, ReadinessReport, ReadinessStatus,
)
from tourism_ssdss.features.eligibility_normalisation_service import EligibilityAndNormalisationService
from tourism_ssdss.features.service import FeatureDerivationService
from tourism_ssdss.knowledge.contracts import DerivationResult, RuleProvider, RuleSet
from tourism_ssdss.knowledge.ontology_rule_provider import OntologyRuleProvider
from tourism_ssdss.knowledge.yaml_rule_provider import YAMLRuleProvider
from tourism_ssdss.mcda.aggregation_engine import WeightedSumAggregationEngine
from tourism_ssdss.mcda.contracts import AggregationResult
from tourism_ssdss.mcda.service import MCDAService
from tourism_ssdss.mcda.weight_resolver import WeightResolver
from tourism_ssdss.mcda.yaml_provider import YamlScenarioProvider
from tourism_ssdss.utils.paths import CONFIGS_DIR, DATA_PROCESSED, DATA_SNAPSHOTS, PROJECT_ROOT


@dataclass
class AssessmentResult:
    load_result: LoadResult
    validated_df: pd.DataFrame
    quality_report: QualityReport
    manifest: SnapshotManifest


@dataclass
class ProcessingResult:
    derivation_result: Optional[DerivationResult]
    gate_report: Optional[GateReport]
    normalised_features: Optional[NormalisedFeatureSet]
    aggregation_result: Optional[AggregationResult]
    readiness_report: Optional[ReadinessReport] = None
    assessment_output: Optional[pd.DataFrame] = None
    export_context: Optional[EvaluationExportContext] = None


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
        *,
        dataset_loader: Callable[[Path], LoadResult] | None = None,
    ) -> AssessmentResult:
        if dataset_path is not None and dataset_loader is not None:
            raise ValueError("Supply either dataset_path or dataset_loader, not both.")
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
        load_result = load_gn_master_dataset(dataset, schema) if dataset_loader is None else dataset_loader(schema)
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

    @classmethod
    def create_default(
        cls,
        rule_provider: str | RuleProvider = "ontology",
        *,
        scenarios_dir: Optional[Path] = None,
        feature_definitions_path: Optional[Path] = None,
    ) -> "SuitabilityWorkflow":
        """Build a standard workflow wired with the ontology (default) or YAML rule provider."""
        if isinstance(rule_provider, str):
            key = rule_provider.strip().lower()
            if key == "ontology":
                provider: RuleProvider = OntologyRuleProvider()
            elif key == "yaml":
                provider = YAMLRuleProvider()
            else:
                raise ValueError(f"Unsupported rule_provider '{rule_provider}'. Expected 'ontology' or 'yaml'.")
        else:
            provider = rule_provider

        return cls(
            FeatureDerivationService(provider, feature_definitions_path=feature_definitions_path),
            EligibilityAndNormalisationService(feature_definitions_path=feature_definitions_path),
            MCDAService(
                YamlScenarioProvider(scenarios_dir or (CONFIGS_DIR / "scenarios")),
                WeightResolver(),
                WeightedSumAggregationEngine(),
            ),
        )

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
        business_category: str, gate_config_file_name: Optional[str] = None,
        scenario_id: str = "baseline_equal_weight_v2",
        rule_set_version: str | None = None,
        *,
        run_id: Optional[str] = None,
        dataset_version_id: Optional[str] = None,
        export_ttl_path: Optional[str | Path] = None,
        overwrite_export: bool = False,
    ) -> ProcessingResult:
        if gate_config_file_name is not None and self._is_legacy_gate_file(gate_config_file_name):
            derivation = self.feature_service.derive_features(
                business_category=business_category, load_result=load_result,
                quality_report=quality_report, rule_set_version=rule_set_version,
            )
            scenario = self.mcda_service.scenario_provider.load_scenario(scenario_id)
            gates, normalised = self.eligibility_service.run_pipeline(
                derivation, gate_config_file_name, directions=scenario.normalisation_directions,
            )
            aggregation = self.mcda_service.evaluate_spec(scenario, normalised)
            return ProcessingResult(derivation, gates, normalised, aggregation)

        if quality_report.overall_status == "FAIL" and not self.feature_service.deriver.allow_failed_quality:
            raise FeatureDerivationError(
                "Cannot derive features: QualityReport has overall_status='FAIL'. "
                "Explicitly set allow_failed_quality=True to override."
            )

        run_timestamp = datetime.now(timezone.utc)
        resolved_run_id = run_id or f"run_{run_timestamp.strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:8]}"
        resolved_dataset_id = dataset_version_id or quality_report.pipeline_run_id

        rule_set = self.feature_service.rule_provider.resolve_rules(
            business_category, rule_set_version=rule_set_version,
        )
        policy = self.eligibility_service.gate_config_provider.resolve_readiness_policy(
            business_category,
            gate_config_file_name,
            feature_definitions_path=self.feature_service.feature_definitions_path,
            rule_set=rule_set,
        )

        pre_results = self.eligibility_service.evaluate_pre_derivation_readiness(load_result, policy)
        pre_ready_ids = [r.gn_id for r in pre_results if r.status == ReadinessStatus.READY_FOR_SCORING]

        if not pre_ready_ids:
            readiness_report = self.eligibility_service.readiness_evaluator.build_report(
                policy, pre_results, snapshot_id=resolved_dataset_id,
            )
            output_df = self._build_assessment_output(readiness_report, None)
            export_ctx = self._build_export_context(
                resolved_run_id, run_timestamp, resolved_dataset_id,
                rule_set, scenario_id, None,
                load_result=load_result, derivation=None,
                readiness_report=readiness_report, aggregation=None,
            )
            result = ProcessingResult(
                derivation_result=None,
                gate_report=None,
                normalised_features=None,
                aggregation_result=None,
                readiness_report=readiness_report,
                assessment_output=output_df,
                export_context=export_ctx,
            )
            if export_ttl_path is not None:
                export_tsvo_results(result, export_ttl_path, overwrite=overwrite_export)
            return result

        ready_df = load_result.df[load_result.df["gn_id"].isin(pre_ready_ids)].copy()
        ready_load = LoadResult(
            df=ready_df,
            source_file_path=load_result.source_file_path,
            schema_version=load_result.schema_version,
        )
        derivation = self.feature_service.derive_for_rules(ready_load, quality_report, rule_set)

        readiness_report = self.eligibility_service.evaluate_post_derivation_readiness(
            derivation, policy, pre_results,
        )
        if readiness_report.count_ready == 0:
            output_df = self._build_assessment_output(readiness_report, None)
            export_ctx = self._build_export_context(
                resolved_run_id, run_timestamp, resolved_dataset_id,
                rule_set, scenario_id, None,
                load_result=load_result, derivation=None,
                readiness_report=readiness_report, aggregation=None,
            )
            result = ProcessingResult(
                derivation_result=derivation,
                gate_report=None,
                normalised_features=None,
                aggregation_result=None,
                readiness_report=readiness_report,
                assessment_output=output_df,
                export_context=export_ctx,
            )
            if export_ttl_path is not None:
                export_tsvo_results(result, export_ttl_path, overwrite=overwrite_export)
            return result

        scenario = self.mcda_service.scenario_provider.load_scenario(scenario_id)
        normalised = self.eligibility_service.normalise_ready(
            derivation, readiness_report, directions=scenario.normalisation_directions,
        )
        aggregation = self.mcda_service.evaluate_spec(scenario, normalised)
        output_df = self._build_assessment_output(readiness_report, aggregation)
        export_ctx = self._build_export_context(
            resolved_run_id, run_timestamp, resolved_dataset_id,
            rule_set, scenario_id, aggregation.scenario_version,
            load_result=load_result, derivation=derivation,
            readiness_report=readiness_report, aggregation=aggregation,
        )
        result = ProcessingResult(
            derivation_result=derivation,
            gate_report=None,
            normalised_features=normalised,
            aggregation_result=aggregation,
            readiness_report=readiness_report,
            assessment_output=output_df,
            export_context=export_ctx,
        )
        if export_ttl_path is not None:
            export_tsvo_results(result, export_ttl_path, overwrite=overwrite_export)
        return result

    def evaluate_snapshot(
        self, repository: SnapshotRepository, snapshot_id: str,
        business_category: str, gate_config_file_name: Optional[str] = None,
        scenario_id: str = "baseline_equal_weight_v2",
        rule_set_version: str | None = None,
        snapshot_policy_path: str | Path | None = None,
        *,
        run_id: Optional[str] = None,
        export_ttl_path: Optional[str | Path] = None,
        overwrite_export: bool = False,
    ) -> ProcessingResult:
        df, manifest, quality = repository.load_snapshot(snapshot_id, snapshot_policy_path)
        load_result = LoadResult(df, manifest.source_file_path, manifest.schema_version)
        return self.evaluate(
            load_result, quality, business_category, gate_config_file_name, scenario_id, rule_set_version,
            run_id=run_id, dataset_version_id=snapshot_id,
            export_ttl_path=export_ttl_path, overwrite_export=overwrite_export,
        )

    def run(
        self, business_category: str, gate_config_file_name: Optional[str] = None,
        scenario_id: str = "baseline_equal_weight_v2",
        *, rule_set_version: str | None = None, **assessment_options,
    ) -> tuple[AssessmentResult, ProcessingResult]:
        assessment = self.assessment_service.assess(**assessment_options)
        processing = self.evaluate(
            assessment.load_result, assessment.quality_report, business_category,
            gate_config_file_name, scenario_id, rule_set_version,
            dataset_version_id=assessment.manifest.snapshot_id,
        )
        return assessment, processing

    EXPORTED_OBSERVATION_CRITERIA = ("accessibility_aggregate",)

    def _build_export_context(
        self,
        run_id: str,
        run_timestamp: datetime,
        dataset_version_id: str,
        rule_set: RuleSet,
        scenario_id: str,
        scenario_version: Optional[str],
        *,
        load_result: Optional[LoadResult] = None,
        derivation: Optional[DerivationResult] = None,
        readiness_report: Optional[ReadinessReport] = None,
        aggregation: Optional[AggregationResult] = None,
    ) -> EvaluationExportContext:
        resolved_version = scenario_version
        if resolved_version is None:
            provider = getattr(self.mcda_service, "scenario_provider", None)
            if provider is not None:
                try:
                    spec = provider.load_scenario(scenario_id)
                    if isinstance(getattr(spec, "version", None), str):
                        resolved_version = spec.version
                except Exception:
                    pass
        comp_rels = self._extract_competition_relationships(rule_set)
        spatial_obs = self._extract_traced_observations(
            load_result=load_result,
            derivation=derivation,
            readiness_report=readiness_report,
            aggregation=aggregation,
        )
        component_evidence = None
        if rule_set.component_rules and load_result is not None and readiness_report is not None:
            component_evidence = collect_component_evidence(
                rule_set, load_result.df,
                tuple((row.gn_id, row.ds_id) for row in readiness_report.results),
                derivation, aggregation,
            )
        return EvaluationExportContext(
            run_id=run_id,
            run_timestamp=run_timestamp,
            dataset_version_id=dataset_version_id,
            business_category=rule_set.proposed_business_category,
            rule_set_iri=rule_set.rule_set_iri,
            scenario_id=scenario_id,
            scenario_version=resolved_version or "",
            rule_set_id=rule_set.rule_set_id,
            rule_set_version=rule_set.version,
            spatial_observations=spatial_obs,
            competition_relationships=comp_rels,
            component_evidence=component_evidence,
        )

    @staticmethod
    def _extract_competition_relationships(
        rule_set: RuleSet,
    ) -> tuple[CompetitionRelationshipInput, ...]:
        rels = [
            CompetitionRelationshipInput(
                relationship_kind="direct_competition",
                focal_category=rule_set.proposed_business_category,
                related_category=cat,
            )
            for cat in rule_set.direct_competitor_categories
        ]
        rels.extend(
            CompetitionRelationshipInput(
                relationship_kind="complementary",
                focal_category=rule_set.proposed_business_category,
                related_category=cat,
            )
            for cat in rule_set.complementary_business_categories
        )
        return tuple(rels)

    @classmethod
    def _extract_traced_observations(
        cls,
        *,
        load_result: Optional[LoadResult],
        derivation: Optional[DerivationResult],
        readiness_report: Optional[ReadinessReport],
        aggregation: Optional[AggregationResult],
    ) -> tuple[SpatialObservationInput, ...]:
        if load_result is None or derivation is None or readiness_report is None or aggregation is None:
            return ()
        active_criteria = set(aggregation.resolved_weights.positive_weight_active_criteria)
        ready_gn_ids = readiness_report.ready_gn_ids
        if not ready_gn_ids or not active_criteria:
            return ()

        ready_set = set(ready_gn_ids)
        rows_by_gn = {
            str(row["gn_id"]): row
            for _, row in load_result.df[load_result.df["gn_id"].isin(ready_set)].iterrows()
        }

        observations: list[SpatialObservationInput] = []
        for meta in derivation.feature_metadata.values():
            criterion_id = meta.get("feature_id")
            if criterion_id not in cls.EXPORTED_OBSERVATION_CRITERIA or criterion_id not in active_criteria:
                continue
            for col in meta.get("resolved_source_columns", []):
                if col not in load_result.df.columns:
                    continue
                for gn_id in ready_gn_ids:
                    row = rows_by_gn.get(gn_id)
                    if row is None:
                        continue
                    raw_val = row[col]
                    if raw_val is None or pd.isna(raw_val):
                        continue
                    fval = float(raw_val)
                    if not math.isfinite(fval):
                        continue
                    observations.append(
                        SpatialObservationInput(
                            gn_id=gn_id,
                            input_key=col,
                            numeric_value=fval,
                            criterion_id=criterion_id,
                        )
                    )
        return tuple(observations)

    def _is_legacy_gate_file(self, config_file_name: str) -> bool:
        path = self.eligibility_service.gate_config_provider.gates_dir / config_file_name
        if not path.exists():
            return False
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return isinstance(data, dict) and "rules" in data and data.get("policy_type") != "evidence_readiness"

    @staticmethod
    def _build_assessment_output(
        readiness_report: ReadinessReport,
        aggregation: Optional[AggregationResult],
    ) -> pd.DataFrame:
        score_map: dict[str, float] = {}
        rank_map: dict[str, int] = {}
        if aggregation is not None and not aggregation.suitability_scores.empty:
            scores_df = aggregation.suitability_scores.copy()
            scores_df["rank"] = scores_df["suitability_score"].rank(ascending=False, method="min").astype("Int64")
            for _, row in scores_df.iterrows():
                gn_id = str(row["gn_id"])
                score_map[gn_id] = float(row["suitability_score"])
                rank_map[gn_id] = int(row["rank"])

        rows = []
        for res in readiness_report.results:
            is_ready = res.status == ReadinessStatus.READY_FOR_SCORING
            rows.append({
                "gn_id": res.gn_id,
                "ds_id": res.ds_id,
                "readiness_status": res.status,
                "reason_codes": res.reason_codes,
                "affected_inputs": res.affected_inputs,
                "warnings": res.warnings,
                "policy_id": res.policy_id,
                "policy_version": res.policy_version,
                "suitability_score": score_map.get(res.gn_id) if is_ready else pd.NA,
                "rank": rank_map.get(res.gn_id) if is_ready else pd.NA,
            })
        out = pd.DataFrame(rows)
        if not out.empty:
            out["suitability_score"] = out["suitability_score"].astype("Float64")
            out["rank"] = out["rank"].astype("Int64")
        return out
