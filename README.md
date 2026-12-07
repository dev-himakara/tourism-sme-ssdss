# Tourism SME Spatial Suitability DSS

This repository implements the **Data and Model Layer** for the **Tourism SME Spatial Suitability Decision Support System (DSS)**. It covers dataset ingestion, spatial drift checking, schema and quality validation, reproducible Parquet snapshotting, direct Supabase batch capture, ontology- and YAML-driven feature derivation, evidence-readiness gating, indicator normalisation, Multi-Criteria Decision Analysis (MCDA) aggregation, and Semantic Web (TSVO RDF/Turtle/TriG) results export for Grama Niladhari (GN) divisions.

## Architecture Overview

The pipeline is coordinated by `SuitabilityWorkflow` and `AssessmentService` in [`src/tourism_ssdss/workflow.py`](src/tourism_ssdss/workflow.py) across five composable stages:

1. **Assessment & Snapshotting (`tourism_ssdss.data`)**: Verifies upstream spatial bounding-box alignment (`config_alignment.py`), loads CSV/Parquet inputs or captures a published Supabase batch (`supabase.py`), validates schema/domain rules (`validator.py`), and writes checksum-verified Parquet snapshots (`repository.py`).
2. **Knowledge & Rule Resolution (`tourism_ssdss.knowledge`)**: Resolves category-specific rule sets and component rules from OWL/XML ontologies (`OntologyRuleProvider`, default) or YAML (`YAMLRuleProvider`), plus two-stage readiness policies (`GateConfigProvider`).
3. **Feature Derivation (`tourism_ssdss.features`)**: Computes category-specific indicators (competition, synergy, attraction proximity/counts, and accessibility) using `CategoryFeatureDeriver` and `FeatureDerivationService`.
4. **Evidence-Readiness Gating & Normalisation (`tourism_ssdss.features`)**: Evaluates pre- and post-derivation evidence sufficiency (`READY_FOR_SCORING`, `INSUFFICIENT_EVIDENCE`, `INVALID_INPUT`) via `EligibilityAndNormalisationService` and normalises ready divisions (min-max / z-score) with configurable direction overrides and constant-feature policies.
5. **MCDA Aggregation & TSVO Export (`tourism_ssdss.mcda`, `tourism_ssdss.export`)**: Resolves weights and scenario digests (`WeightResolver`, `YamlScenarioProvider`), computes weighted-sum suitability scores and per-criterion contributions (`MCDAService`), and serializes deterministic RDF Turtle (`.ttl`) or TriG (`.trig`) exports aligned with the TSVO ontologies (`tsvo`, `dec`, `res`).

See [the refactoring guide](docs/refactoring.md) for service injection details, compatibility guarantees, and deferred behaviour notes.

## Setup and Installation

Install the core dependencies:

```powershell
pip install -r requirements.txt
```

To enable direct Supabase PostgreSQL batch capture, install the optional database dependencies:

```powershell
pip install -r requirements-supabase.txt
```

**Note on Parquet Snapshots**: `pyarrow` is explicitly required as the sole engine for reading and writing reproducible Parquet snapshots of the GN master datasets and captured supporting tables. Do not uninstall it or fall back to alternative formats.

## End-to-End Suitability Workflow

Use `scripts/run_suitability_workflow.py` to run the full workflow from a local dataset, a saved snapshot, or Supabase.

### Run from a local dataset

To run the accommodation model with ontology component rules (`0.2.0`), scenario `baseline_equal_weight_v3`, and export the expanded TSVO Turtle graph:

```powershell
python scripts/run_suitability_workflow.py `
  --dataset-path data/processed/gn_master_dataset/gn_master_dataset.csv `
  --rule-set-version 0.2.0 `
  --scenario-id baseline_equal_weight_v3 `
  --export-path outputs/accommodation_assessments.ttl
```

- **Rule providers & versions**: `--rule-provider` defaults to `ontology` (reads OWL/XML artifacts in `configs/ontology/`; `yaml` is also supported). Omitting `--rule-set-version` uses the category default in `configs/rules/ontology_defaults.yaml` (`0.1.0` for `Accommodation`). Selecting `0.2.0` resolves component rules from OWL/XML and exports market-structure, tourism-location, accessibility, and overall assessments with component evidence provenance.
- **Scenarios**: Defined under `configs/scenarios/`. `baseline_equal_weight_v2` is the CLI default; `baseline_equal_weight_v3` keeps the five equal weights (0.20 each) and sets `normalisation_directions: { accessibility_aggregate: cost }` so shorter recorded road and bus distances score higher.
- **Evidence-readiness gating**: By default, `SuitabilityWorkflow` uses the category's evidence-readiness policy (`configs/gates/accommodation_readiness_v1_0.yaml`), classifying each GN division as `READY_FOR_SCORING`, `INSUFFICIENT_EVIDENCE`, or `INVALID_INPUT` before scoring. Legacy eligibility gate files (such as the deprecated `accommodation_gates_v0_1.yaml`) can still be passed via `--gate-config` for historical regression checks.

### Outputs

Scoring runs write timestamped artifacts under `data/processed/mcda_results/<snapshot-id>/<scenario-id>/`:

- `assessment_output_<timestamp>.csv` — combined readiness status, reasons, MCDA scores, and ranks across all GN divisions.
- `readiness_report_<timestamp>.pkl` — serialized `ReadinessReport` (or `gate_report` for legacy gate runs).
- `aggregation_result_<timestamp>.pkl` — serialized `AggregationResult` with scores, contributions, resolved weights, and `scenario_digest`.
- `evaluation_<timestamp>.json` — run provenance manifest written for `--supabase` runs (snapshot ID, upstream `pipeline_run_id`, `ds_id`, rule set, readiness policy, and scenario digest).
- Optional RDF exports via `--export-ttl`, `--export-path` (`.ttl`), or `--export-evidence` (`.trig`). Pass `--overwrite-export` to replace an existing RDF file.

## Run directly from Supabase

Install the optional database driver with `pip install -r requirements-supabase.txt`.
Apply [the batch contract SQL](configs/data/supabase_batch_contract.sql) once
to the pipeline database. It adds run IDs to the business and POI tables
and a current published batch per DS. Existing rows remain unassigned until
the pipeline publishes a complete batch.

Update the pipeline publisher to do the following in one database transaction:

1. Lock the selected `admin_ds_divisions` row with `SELECT ... FOR UPDATE`
   before writing, so concurrent publishers for the same DS run in sequence.
2. Publish the complete GN master, business records, category memberships,
   POIs, and POI–GN intersections for the selected DS. Stamp the GN master and
   parent business and POI rows with the run ID. Replace stale rows and links
   owned by that DS, and validate the expected GN population before publishing.
3. Call `SELECT public.publish_dss_batch(ds_id, pipeline_run_id)` and commit.
   Pass the actual DS and run IDs as parameters. A failure rolls back the
   publication. Keep later edits to these tables within this publication
   procedure so the marker and rows remain aligned.

Use a dedicated read-only database role for the DSS. Give it SELECT access to `dss_published_batches`,
`gn_division_master`, `sme_businesses`, `sme_business_categories`,
`ds_poi_attractions`, `poi_gn_intersections`, and `data_licenses`. Configure
the applicable row-level policies for that role. In particular,
`dss_published_batches` has row-level security enabled and needs an explicit
SELECT policy for a reader subject to RLS. The pipeline publisher needs
the relevant write permissions and policies, plus EXECUTE on
`public.publish_dss_batch(text, text)` if it is not the function owner.

Copy `config/supabase.example.yaml` to `config/supabase.local.yaml` if that
file does not already exist. In the local file, set `dsn` to the TLS-enabled
connection string and enter the path to the pipeline's settings YAML. Relative
paths are resolved from the configuration file's directory. Git ignores the
local file. You can leave `dsn` blank and supply `DSS_SUPABASE_DSN` through
your environment or secret manager. The environment variable takes precedence.
Note: if your database password contains special URL characters such as `@`, percent-encode them in the DSN (for example, `%40`).

`pipeline_run_id: "latest"` selects the current published batch for `ds_id`.
Enter a specific run ID to pin the selection. Explicit CLI flags (`--ds-id`, `--pipeline-run-id`, `--pipeline-config`, `--rule-set-version`, `--scenario-id`) override
the corresponding saved settings. Use `--supabase-config` to load a different
configuration file.

```powershell
python scripts/run_suitability_workflow.py --supabase
```

The workflow checks spatial bounds against `--pipeline-config` and reads the requested batch in a single read-only repeatable-read
transaction. It saves the GN rows, business and POI evidence fields, memberships,
and intersection links as Parquet artifacts under `data/snapshots/<snapshot-id>/`. The manifest
records file hashes and the scoring run writes a separate `evaluation_*.json` manifest
with the selected configuration. The score uses the saved GN data. Use the
logged snapshot ID and the same model settings to replay offline:

```powershell
python scripts/run_suitability_workflow.py --snapshot-id YOUR_SAVED_SNAPSHOT_ID `
  --rule-set-version 0.2.0 --scenario-id baseline_equal_weight_v3
```

Only the current published batch for a DS can be captured from Supabase.
Use an existing local snapshot to replay a batch that has since been replaced.

## Querying Scored Results and Snapshots with SPARQL

### Query a scored snapshot with evidence (`--export-evidence`)

Add `--export-evidence` to a Supabase run or an offline replay of a saved
Supabase snapshot:

```powershell
python scripts/run_suitability_workflow.py --supabase --export-evidence

python scripts/run_suitability_workflow.py --snapshot-id YOUR_SAVED_SNAPSHOT_ID `
  --rule-set-version 0.2.0 --scenario-id baseline_equal_weight_v3 --export-evidence
```

Load the logged `tsvo_evidence_*.trig` file into an RDF dataset and run
[the example SPARQL query](docs/sparql/snapshot-evidence.rq). The file contains
the assessment results and the captured businesses and attractions in two
named graphs. Follow `res:hasEvidenceGraph` from the evaluation's dataset
version to query only its evidence. The evidence shows recorded categories,
business assignments, primary GN assignments and POI intersections. It does
not identify the individual records included in each scoring aggregate.
Use `--export-ttl` as well if you need the standalone results Turtle file.

### Standalone results & competency-question SPARQL queries

For standalone `.ttl` exports generated with `--export-ttl` or `--export-path`, curated SPARQL queries are provided in `docs/sparql/`:

- `docs/sparql/01-evaluation-runs.rq` through `07-market-assumptions.rq` — inspect evaluation runs, top accommodation locations, GN assessment summaries, withheld locations, shortlisted comparisons, indicator evidence/rules, and market assumptions.
- `docs/sparql/competency-questions/CQ01.rq`–`CQ35.rq` — ontology competency-question queries with expected coverage notes in [coverage.txt](docs/sparql/competency-questions/coverage.txt).

## Stage-by-Stage Scripts and Notebooks

In addition to `scripts/run_suitability_workflow.py`, individual pipeline stages can be run independently:

| Script | Purpose |
| :--- | :--- |
| `scripts/verify_pipeline_config_alignment.py` | Verify `config/settings.yaml` matches the upstream pipeline's `sri_lanka_operational_bbox`. |
| `scripts/run_assessment.py` | Run spatial drift check, validate the GN master dataset, and create a Parquet snapshot (`--pipeline-config`, `--dataset-path`, etc.). |
| `scripts/run_feature_derivation.py` | Derive category-specific indicators for a business category (`--business-category`, `--rule-provider`, `--rule-set-version`, `--snapshot-id`). |
| `scripts/run_eligibility_normalisation.py` | Run evidence-readiness gating (or legacy eligibility gate) and feature normalisation from a `DerivationResult` pickle (`--derivation-result`, `--gate-config`, `--scenario-id`). |
| `scripts/run_mcda_aggregation.py` | Run weighted-sum MCDA weighting and aggregation from a `NormalisedFeatureSet` pickle (`--normalisation-result`, `--scenario-id`). |

Interactive inspection notebooks are available under `notebooks/`:

- `notebooks/01_pipeline_output_quality_check.ipynb` — pipeline output quality validation and snapshot checks.
- `notebooks/03_category_specific_feature_derivation.ipynb` — category-specific feature derivation from snapshots.
- `notebooks/04_eligibility_and_normalisation.ipynb` — evidence-readiness gating and feature normalisation.
- `notebooks/05_mcda_aggregation.ipynb` — MCDA weighting and aggregation analysis.

## Running Tests

Run the test suite from the project root with `src` on `PYTHONPATH`:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) "src"
.\.venv\Scripts\python.exe -m pytest -q tests
```
