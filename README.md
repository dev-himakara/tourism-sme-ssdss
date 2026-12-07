# Tourism SME Spatial Suitability DSS

This repository implements the **Data and Model Layer** for the **Tourism SME Spatial Suitability Decision Support System (DSS)**. It evaluates the suitability of Grama Niladhari (GN) divisions for tourism SME categories (such as Accommodation) by combining spatial data validation, ontology-driven business rules, evidence-readiness gating, Multi-Criteria Decision Analysis (MCDA), and Semantic Web (TSVO RDF) exports.

## Workflow Diagram

```mermaid
flowchart TD
    A["Data Source<br/>(Local CSV/Parquet or Supabase Batch)"] --> B["Spatial Bounds Check & Validation"]
    B --> C["Parquet Snapshot<br/>(data/snapshots/)"]
    C --> D["Rule Resolution<br/>(OWL/XML Ontology or YAML)"]
    D --> E["Category Feature Derivation"]
    E --> F["Evidence-Readiness Gate<br/>(READY / INSUFFICIENT_EVIDENCE / INVALID_INPUT)"]
    F -->|Ready GNs| G["Indicator Normalisation"]
    G --> H["MCDA Weighted-Sum Aggregation"]
    H --> I["Outputs<br/>(CSV, Pickles, Evaluation JSON)"]
    H --> J["Semantic Export<br/>(TSVO Turtle .ttl / TriG .trig)"]
    J --> K["SPARQL Queries<br/>(docs/sparql/)"]
```

## Codebase Structure

| Path | Role |
| :--- | :--- |
| `src/tourism_ssdss/data/` | Dataset loading, schema/quality validation, spatial bounds alignment, Parquet snapshotting, and Supabase batch capture. |
| `src/tourism_ssdss/knowledge/` | Business rule providers (OWL/XML ontology and YAML) and evidence-readiness policy loaders. |
| `src/tourism_ssdss/features/` | Category-specific indicator derivation, pre/post-derivation readiness gating, and normalisation. |
| `src/tourism_ssdss/mcda/` | Scenario loading, weight resolution, and weighted-sum MCDA scoring. |
| `src/tourism_ssdss/export/` | Deterministic RDF serialization for TSVO results (`.ttl`) and snapshot evidence named graphs (`.trig`). |
| `src/tourism_ssdss/workflow.py` | High-level workflow coordinator connecting all stages. |
| `config/` & `configs/` | Local environment settings, data schemas, validation/readiness policies, OWL ontologies, and MCDA scenarios. |
| `scripts/` | CLI entry points for running the end-to-end workflow or individual stages. |
| `notebooks/` | Interactive Jupyter notebooks for data quality checks, feature derivation, readiness/normalisation, and MCDA analysis. |
| `docs/` | Architecture notes ([refactoring guide](docs/refactoring.md)), thesis documentation, and SPARQL queries. |
| `tests/` | Automated unit and integration test suite. |

## Setup and Installation

Install the core dependencies:

```powershell
pip install -r requirements.txt
```

To enable direct Supabase PostgreSQL batch capture, also install:

```powershell
pip install -r requirements-supabase.txt
```

> **Note:** `pyarrow` is required as the sole engine for reading and writing reproducible Parquet snapshots.

## Quick Start

### 1. Run from a local dataset

```powershell
python scripts/run_suitability_workflow.py `
  --dataset-path data/processed/gn_master_dataset/gn_master_dataset.csv `
  --rule-set-version 0.2.0 `
  --scenario-id baseline_equal_weight_v3 `
  --export-path outputs/accommodation_assessments.ttl
```

Results are written under `data/processed/mcda_results/<snapshot-id>/<scenario-id>/`.

### 2. Run from Supabase & replay offline

1. Apply [the batch contract SQL](configs/data/supabase_batch_contract.sql) once to the pipeline database and configure a read-only database role with `SELECT` access (including an RLS policy on `dss_published_batches`).
2. Copy `config/supabase.example.yaml` to `config/supabase.local.yaml` and configure your `dsn` (or set `DSS_SUPABASE_DSN` in your environment; percent-encode special characters like `@` as `%40` in the password) and `pipeline_config`.
3. Capture and score the latest published batch:

```powershell
python scripts/run_suitability_workflow.py --supabase
```

4. Replay any saved snapshot offline using its logged snapshot ID:

```powershell
python scripts/run_suitability_workflow.py --snapshot-id YOUR_SAVED_SNAPSHOT_ID `
  --rule-set-version 0.2.0 --scenario-id baseline_equal_weight_v3
```

### 3. Export & query RDF with SPARQL

- Add `--export-ttl` (or `--export-path`) to export standalone results as Turtle (`.ttl`), queryable with the examples in `docs/sparql/`.
- Add `--export-evidence` on a Supabase run or saved Supabase snapshot replay to export a TriG dataset (`tsvo_evidence_*.trig`) containing both assessment results and captured business/POI evidence graphs, queryable with [snapshot-evidence.rq](docs/sparql/snapshot-evidence.rq).

## Running Tests

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) "src"
.\.venv\Scripts\python.exe -m pytest -q tests
```
