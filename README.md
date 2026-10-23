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
