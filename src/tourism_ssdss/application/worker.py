"""Run collection and assessment asynchronously using the durable queue."""

from functools import partial
import logging
import time
from typing import TYPE_CHECKING

from tourism_ssdss.application.collection import CollectionBudgetExceeded, collect_and_publish
from tourism_ssdss.application.dashboard import prepare_dashboard
from tourism_ssdss.application.published import PublishedResults
from tourism_ssdss.application.settings import pipeline_root, required_env, results_root, snapshots_root
from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.data.supabase import get_published_run_id, load_supabase_dataset
from tourism_ssdss.export.snapshot_evidence import export_tsvo_snapshot_evidence
from tourism_ssdss.features.category_feature_deriver import FeatureDerivationError
from tourism_ssdss.workflow import AssessmentService, SuitabilityWorkflow

if TYPE_CHECKING:
    from tourism_ssdss.application.jobs import JobStore

logger = logging.getLogger(__name__)


def process_job(
    store: "JobStore",
    connection,
    job: dict,
    workflow: SuitabilityWorkflow,
    repository: SnapshotRepository,
    reader_dsn: str,
) -> None:
    evaluation_id = job["id"]
    published = PublishedResults(results_root())
    progress_path = published.collection_progress_path(evaluation_id)
    stage = "collecting"
    failure_code = "capture_failed"
    try:
        pipeline_run_id = get_published_run_id(job["ds_id"], dsn=reader_dsn)
        if pipeline_run_id is None:
            failure_code = "collection_failed"
            pipeline_run_id = collect_and_publish(job["ds_id"], progress_path=progress_path)
            failure_code = "capture_failed"
        else:
            logger.info("Evaluation %s reusing published run %s for %s", evaluation_id, pipeline_run_id, job["ds_id"])
        store.advance(connection, evaluation_id, stage, "capturing", pipeline_run_id=pipeline_run_id)
        stage = "capturing"

        assessment = workflow.assessment_service.assess(
            pipeline_config_path=pipeline_root() / "config" / "settings.yaml",
            dataset_loader=partial(load_supabase_dataset, job["ds_id"], pipeline_run_id, dsn=reader_dsn),
        )
        manifest = assessment.manifest
        store.advance(connection, evaluation_id, stage, "scoring", snapshot_id=manifest.snapshot_id)
        stage = "scoring"
        failure_code = "assessment_failed"

        result = workflow.evaluate_snapshot(
            repository, manifest.snapshot_id, job["business_category"],
            rule_set_version=job["rule_set_version"], scenario_id=job["scenario_id"],
            run_id=str(evaluation_id),
        )
        gn_rows = assessment.load_result.df
        gn_names = dict(zip(gn_rows["gn_id"].astype(str), gn_rows["gn_name"].fillna("").astype(str)))
        gn_warnings = {row.gn_id: list(row.warnings) for row in result.readiness_report.results if row.warnings}
        export_path = results_root() / manifest.snapshot_id / result.export_context.scenario_id
        export_path /= f"tsvo_evidence_{evaluation_id}.trig"
        export_tsvo_snapshot_evidence(result, repository, export_path)
        payload = prepare_dashboard(export_path, evaluation_id=evaluation_id, gn_names=gn_names, gn_warnings=gn_warnings)
        if (payload["snapshot_id"], payload["ds_id"], payload["scenario_id"]) != (
            manifest.snapshot_id, job["ds_id"], job["scenario_id"],
        ):
            raise ValueError("The published export does not match the captured evaluation.")
        payload.update(ds_name=job.get("ds_name"), district=job.get("district"))
        summary = published.publish(payload)
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}" if isinstance(exc, FeatureDerivationError) else type(exc).__name__
        logger.error("Evaluation %s failed during %s (%s)", evaluation_id, stage, detail)
        if isinstance(exc, CollectionBudgetExceeded):
            failure_code = "collection_budget_exceeded"
        store.advance(connection, evaluation_id, stage, "failed", error_code=failure_code)
        return
    finally:
        try:
            progress_path.unlink(missing_ok=True)
            progress_path.with_suffix(".tmp").unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not clear temporary progress for evaluation %s", evaluation_id)
    store.advance(connection, evaluation_id, stage, "completed", result=summary)


def main() -> None:
    import psycopg

    from tourism_ssdss.application.jobs import JobStore

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    store = JobStore(required_env("DSS_JOBS_DSN"))
    reader_dsn = required_env("DSS_SUPABASE_DSN")
    required_env("SUPABASE_DB_URL")
    repository = SnapshotRepository(snapshots_root())
    workflow = SuitabilityWorkflow.create_default(assessment_service=AssessmentService(repository))
    while True:
        try:
            with store.worker_session() as connection:
                if connection is not None:
                    store.close_interrupted_jobs(connection, PublishedResults(results_root()).summary)
                    logger.info("Evaluation worker ready.")
                    while True:
                        job = store.claim(connection)
                        if job is None:
                            time.sleep(2)
                        else:
                            process_job(store, connection, job, workflow, repository, reader_dsn)
        except psycopg.Error as exc:
            logger.warning("Worker database connection unavailable (%s). Retrying.", type(exc).__name__)
        time.sleep(5)


if __name__ == "__main__":
    main()
