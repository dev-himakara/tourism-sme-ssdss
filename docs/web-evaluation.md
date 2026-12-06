# Web evaluation setup

The browser submits an evaluation to the API and polls the evaluation URL. The worker runs the upstream collector in its own working directory, verifies the publication receipt, and captures that DS and run from Supabase. It reuses the DSS research workflow and stores the scored and withheld GN divisions in the evaluation result.

The web configuration enables Accommodation using ontology rule set `0.2.0` and scenario `baseline_equal_weight_v3`. To add another category, configure its rules, readiness policy, and scoring scenario and register it in `src/tourism_ssdss/application/catalogue.py`.

## Prepare Supabase and the boundaries

1. Use a Supabase database that has the pipeline's normalized PostGIS schema. Apply [the batch contract](../configs/data/supabase_batch_contract.sql) if it has not already been applied. The pipeline needs write permissions and permission to execute that contract. The DSS evidence reader needs the read permissions documented in the [DSS README](../README.md).
2. Apply [the evaluation jobs migration](../configs/data/evaluation_jobs.sql) in the same database. The application database role needs `USAGE` on schema `dss_app` and `SELECT`, `INSERT`, and `UPDATE` on `dss_app.evaluations`. Use a direct connection or a session pooler for this role because the worker uses a session-level PostgreSQL advisory lock.
3. Place the official `lka_admin3.geojson` and `lka_admin4.geojson` in the pipeline repository's `input/admin_boundaries/`, or point Compose's `DSS_BOUNDARIES_DIR` at the directory that contains both files. The API uses the ADM3 properties for its DS catalogue.

For a fresh database, initialize the normalized tables before applying the batch contract. From the pipeline repository, with its dependencies and `SUPABASE_DB_URL` configured, run the following against the development database.

```powershell
python -c "from src.db_exporter import SupabasePostGISExporter; from src.db_schema import ensure_normalized_schema; db = SupabasePostGISExporter(); db.verify_postgis(); ensure_normalized_schema(db.engine)"
```

## Run with Docker Compose

From the DSS repository, copy `.env.example` to `.env` and set the three database connection strings and Google Places key. Use TLS-enabled DSNs. Start the backend.

```powershell
docker compose up --build
```

The API listens on `http://127.0.0.1:8000`. The worker stores evidence snapshots on the `snapshots` volume. The database stores the evaluation and its completed result.

From the separate `tourism-sme-dss-web` repository, run:

```powershell
npm ci
npm run dev
```

Open the URL printed by Vite. It proxies `/api` to the backend. For a hosted deployment, serve the built frontend and reverse-proxy `/api` under the same origin. The included setup targets trusted local development. Put authentication, ownership checks and rate limiting in place before exposing live collection to public users.

## Run the backend without Docker

Install both sets of Python dependencies in one virtual environment from the DSS repository.

```powershell
python -m pip install -r requirements-app.txt -r ../Map-API-data-pipeline/requirements.txt
$env:PYTHONPATH = (Resolve-Path src).Path
python -m uvicorn tourism_ssdss.application.api:app
```

In a second shell, set `PYTHONPATH` in the same way and run `python -m tourism_ssdss.application.worker`. Export `DSS_JOBS_DSN` in both shells and `DSS_SUPABASE_DSN`, `SUPABASE_DB_URL`, and `GOOGLE_MAPS_API_KEY` in the worker shell. For a checkout in another location, set `DSS_PIPELINE_ROOT`. To override boundary file paths individually, set `DSS_ADM3_BOUNDARY` and `DSS_ADM4_BOUNDARY` as appropriate.

## Evaluation behavior

- A new evaluation collects fresh data. Submitting the same DS and category while its evaluation is active returns the existing job.
- One worker processes jobs at a time. After a worker restart, queued jobs are processed and interrupted jobs are marked failed so a paid collection is not repeated automatically. Start a new assessment to retry a failed job.
- The worker checks the exact published run before taking the snapshot. If another publication supersedes or invalidates that batch before capture, the evaluation fails at capture.
- Evidence readiness can withhold some or all GN scores. A completed result retains those GN divisions and the reasons scores were withheld.
- The progress and results page can be reopened with the evaluation URL. The latest database publication can change afterward without changing the saved assessment.
