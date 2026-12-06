"""Run collection and assessment asynchronously using the durable queue."""

from functools import partial
import logging
import time
from typing import TYPE_CHECKING

import pandas as pd

from tourism_ssdss.application.collection import collect_and_publish
from tourism_ssdss.application.settings import pipeline_root, required_env, snapshots_root
from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.data.supabase import load_supabase_dataset
from tourism_ssdss.workflow import AssessmentService, SuitabilityWorkflow

if TYPE_CHECKING:
    from tourism_ssdss.application.jobs import JobStore

logger = logging.getLogger(__name__)
FAILURES = {
    "collecting": "collection_failed",
    "capturing": "capture_failed",
    "scoring": "assessment_failed",
}


def assessment_payload(job: dict, manifest, result, gn_names: dict[str, str]) -> dict:
    report = result.readiness_report
    context = result.export_context
    rows = []
    for row in result.assessment_output.itertuples(index=False):
        gn_id = str(row.gn_id)
        rows.append({
            "gn_id": gn_id,
            "gn_name": gn_names.get(gn_id) or gn_id,
            "readiness_status": row.readiness_status,
            "reason_codes": list(row.reason_codes),
            "affected_inputs": list(row.affected_inputs),
            "warnings": list(row.warnings),
            "score": None if pd.isna(row.suitability_score) else float(row.suitability_score),
            "rank": None if pd.isna(row.rank) else int(row.rank),
        })
    rows.sort(key=lambda row: (row["rank"] is None, row["rank"] or 0, row["gn_name"], row["gn_id"]))
    return {
        "evaluation_id": str(job["id"]),
        "ds_id": job["ds_id"],
        "business_category": context.business_category,
        "pipeline_run_id": manifest.pipeline_run_id,
        "snapshot_id": manifest.snapshot_id,
        "rule_set_version": context.rule_set_version,
        "scenario_id": context.scenario_id,
        "scenario_version": context.scenario_version,
        "readiness_policy_version": report.policy_version,
        "evaluated_at": context.run_timestamp.isoformat(),
        "divisions": rows,
    }


def process_job(
    store: "JobStore",
    connection,
    job: dict,
    workflow: SuitabilityWorkflow,
    repository: SnapshotRepository,
    reader_dsn: str,
) -> None:
    evaluation_id = job["id"]
    stage = "collecting"
    try:
        pipeline_run_id = collect_and_publish(job["ds_id"])
        store.advance(connection, evaluation_id, stage, "capturing", pipeline_run_id=pipeline_run_id)
        stage = "capturing"

        assessment = workflow.assessment_service.assess(
            pipeline_config_path=pipeline_root() / "config" / "settings.yaml",
            dataset_loader=partial(load_supabase_dataset, job["ds_id"], pipeline_run_id, dsn=reader_dsn),
        )
        manifest = assessment.manifest
        store.advance(connection, evaluation_id, stage, "scoring", snapshot_id=manifest.snapshot_id)
        stage = "scoring"

        result = workflow.evaluate_snapshot(
            repository, manifest.snapshot_id, job["business_category"],
            rule_set_version=job["rule_set_version"], scenario_id=job["scenario_id"],
            run_id=str(evaluation_id),
        )
        gn_rows = assessment.load_result.df
        gn_names = dict(zip(gn_rows["gn_id"].astype(str), gn_rows["gn_name"].fillna("").astype(str)))
        payload = assessment_payload(job, manifest, result, gn_names)
        store.advance(connection, evaluation_id, stage, "completed", result=payload)
    except Exception as exc:
        logger.error("Evaluation %s failed during %s (%s)", evaluation_id, stage, type(exc).__name__)
        store.advance(connection, evaluation_id, stage, "failed", error_code=FAILURES[stage])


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
                    store.close_interrupted_jobs(connection)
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
