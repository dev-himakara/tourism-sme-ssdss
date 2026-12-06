BEGIN;

CREATE SCHEMA IF NOT EXISTS dss_app;

CREATE TABLE IF NOT EXISTS dss_app.evaluations (
    id uuid PRIMARY KEY,
    ds_id text NOT NULL,
    ds_name text NOT NULL,
    district text NOT NULL,
    business_category text NOT NULL,
    rule_set_version text NOT NULL,
    scenario_id text NOT NULL,
    status text NOT NULL CHECK (status IN (
        'queued', 'collecting', 'capturing', 'scoring', 'completed', 'failed'
    )),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    pipeline_run_id text,
    snapshot_id text,
    error_code text,
    result jsonb,
    CHECK ((status = 'completed') = (result IS NOT NULL)),
    CHECK ((status = 'failed') = (error_code IS NOT NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS evaluations_active_request_idx
    ON dss_app.evaluations (ds_id, business_category)
    WHERE status IN ('queued', 'collecting', 'capturing', 'scoring');

CREATE INDEX IF NOT EXISTS evaluations_queue_idx
    ON dss_app.evaluations (created_at, id) WHERE status = 'queued';

COMMIT;
