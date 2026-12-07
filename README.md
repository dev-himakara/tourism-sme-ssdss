# Tourism SME Spatial Suitability DSS - Data Layer

This project implements the data layer for an academic research Decision Support System (DSS) called the Tourism SME Spatial Suitability DSS. It handles the loading, validation, and snapshotting of GN (Grama Niladhari) division datasets.

## Setup and Installation

Install the project dependencies using pip:

```bash
pip install -r requirements.txt
```

**Note on Parquet Snapshots**: `pyarrow` is explicitly required as the sole engine for reading and writing reproducible Parquet snapshots of the GN master datasets. Do not uninstall it or fall back to alternative formats.

The project also implements category-specific feature derivation, eligibility,
normalisation, and MCDA scoring. See [the refactoring guide](docs/refactoring.md)
for the reusable workflow coordinator, extension points, compatibility policy,
and deferred behaviour corrections.

To run the accommodation model with the component rules and export the expanded TSVO graph:

```powershell
python scripts/run_suitability_workflow.py --dataset-path data/processed/gn_master_dataset/gn_master_dataset.csv --rule-set-version 0.2.0 --scenario-id baseline_equal_weight_v3 --export-path outputs/accommodation_assessments.ttl
```

Rule set `0.2.0` reads its indicator definitions from OWL/XML and exports the
market, tourism-location, accessibility and overall assessments for scored GN
divisions. Use `baseline_equal_weight_v2` to compare rule versions with the
historical scoring settings. Scenario `baseline_equal_weight_v3` treats the
sum of road and bus distances as a cost and keeps the five equal weights.
Omitting the rule version selects `0.1.0` according to
`configs/rules/ontology_defaults.yaml`.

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

`pipeline_run_id: "latest"` selects the current published batch for `ds_id`.
Enter a specific run ID to pin the selection. Explicit CLI flags override
the corresponding saved settings. Use `--supabase-config` to load a different
configuration file.

```powershell
python scripts/run_suitability_workflow.py --supabase
```

The workflow reads the requested batch in a single read-only repeatable-read
transaction. It saves the GN rows, business and POI evidence fields, memberships,
and intersection links under `data/snapshots/<snapshot-id>/`. The manifest
records file hashes and the scoring run writes a separate evaluation manifest
with the selected configuration. The score uses the saved GN data. Use the
logged snapshot ID and the same model settings to replay offline:

```powershell
python scripts/run_suitability_workflow.py --snapshot-id YOUR_SAVED_SNAPSHOT_ID `
  --rule-set-version 0.2.0 --scenario-id baseline_equal_weight_v3
```

Only the current published batch for a DS can be captured from Supabase.
Use an existing local snapshot to replay a batch that has since been replaced.

### Query a scored snapshot with SPARQL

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
