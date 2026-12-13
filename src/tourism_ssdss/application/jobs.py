"""PostgreSQL evaluation queue and results repository."""

from contextlib import contextmanager
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from tourism_ssdss.application.catalogue import AssessmentModel, Division

# All app workers connected to this database share one collection slot.
WORKER_LOCK = 839741621118
PUBLIC_COLUMNS = """
    id, ds_id, ds_name, district, business_category, rule_set_version, scenario_id,
    status, created_at, updated_at, pipeline_run_id, snapshot_id, error_code
"""


class JobStore:
    def __init__(self, dsn: str):
        self.dsn = dsn

    def _connect(self, *, autocommit: bool = False):
        return psycopg.connect(self.dsn, autocommit=autocommit, row_factory=dict_row, connect_timeout=10)

    def enqueue(self, division: Division, model: AssessmentModel) -> dict:
        statement = f"""
            INSERT INTO dss_app.evaluations (
                id, ds_id, ds_name, district, business_category, rule_set_version, scenario_id, status
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, 'queued')
            ON CONFLICT (ds_id, business_category)
                WHERE status IN ('queued', 'collecting', 'capturing', 'scoring')
            DO UPDATE SET ds_id = EXCLUDED.ds_id
            RETURNING {PUBLIC_COLUMNS}
        """
        with self._connect() as connection:
            return connection.execute(statement, (
                uuid4(), division.ds_id, division.name, division.district,
                model.business_category, model.rule_set_version, model.scenario_id,
            )).fetchone()

    def get(self, evaluation_id: UUID, *, include_result: bool = False) -> dict | None:
        columns = PUBLIC_COLUMNS + (", result" if include_result else "")
        with self._connect() as connection:
            return connection.execute(
                f"SELECT {columns} FROM dss_app.evaluations WHERE id = %s", (evaluation_id,),
            ).fetchone()

    @contextmanager
    def worker_session(self):
        with self._connect(autocommit=True) as connection:
            acquired = connection.execute("SELECT pg_try_advisory_lock(%s) AS acquired", (WORKER_LOCK,)).fetchone()
            yield connection if acquired["acquired"] else None

    def close_interrupted_jobs(self, connection, published_summary) -> None:
        scoring_jobs = connection.execute("SELECT id FROM dss_app.evaluations WHERE status = 'scoring'").fetchall()
        for job in scoring_jobs:
            summary = published_summary(job["id"])
            if summary is not None:
                self.advance(connection, job["id"], "scoring", "completed", result=summary)
        connection.execute("""
            UPDATE dss_app.evaluations
            SET status = 'failed', error_code = 'worker_interrupted', updated_at = now()
            WHERE status IN ('collecting', 'capturing', 'scoring')
        """)

    def claim(self, connection) -> dict | None:
        return connection.execute(f"""
            WITH next_job AS (
                SELECT id FROM dss_app.evaluations WHERE status = 'queued'
                ORDER BY created_at, id LIMIT 1 FOR UPDATE
            )
            UPDATE dss_app.evaluations
            SET status = 'collecting', updated_at = now()
            WHERE id = (SELECT id FROM next_job)
            RETURNING {PUBLIC_COLUMNS}
        """).fetchone()

    def advance(self, connection, evaluation_id: UUID, expected: str, next_status: str, *,
                pipeline_run_id: str | None = None, snapshot_id: str | None = None,
                error_code: str | None = None, result: dict | None = None) -> None:
        cursor = connection.execute("""
            UPDATE dss_app.evaluations
            SET status = %s, updated_at = now(),
                pipeline_run_id = COALESCE(%s, pipeline_run_id),
                snapshot_id = COALESCE(%s, snapshot_id),
                error_code = %s, result = %s
            WHERE id = %s AND status = %s
        """, (
            next_status, pipeline_run_id, snapshot_id, error_code,
            Jsonb(result) if result is not None else None, evaluation_id, expected,
        ))
        if cursor.rowcount != 1:
            raise RuntimeError(f"Evaluation {evaluation_id} is no longer in state {expected}.")
