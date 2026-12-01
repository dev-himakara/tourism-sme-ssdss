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
