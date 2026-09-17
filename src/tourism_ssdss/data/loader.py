"""
Data loaders for the DSS Data Layer.
"""
from pathlib import Path
import pandas as pd

from tourism_ssdss.data.schema import get_gn_master_schema
from tourism_ssdss.utils.logging import get_logger

logger = get_logger(__name__)

class SchemaValidationError(Exception):
    """Custom exception for schema validation errors."""
    pass

def load_gn_master_dataset(
    file_path: str | Path,
    schema_config_path: str | Path,
) -> pd.DataFrame:
    """
    Load and type-cast the GN master dataset.
    Must:
    - Auto-detect CSV vs Parquet by file extension.
    - Apply the schema from schema.py / feature_schema.yaml to cast columns.
    - Ensure gn_id is unique within a single pipeline_run_id.
    - Return a pandas DataFrame with columns in a deterministic, documented order.
    - Log the file loaded, row count, column count, and pipeline_run_id(s) found.
    Raises:
    - FileNotFoundError if the path does not exist.
    - SchemaValidationError if required columns are missing or wrong type.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Dataset not found at {path}")
        
    # Auto-detect file format
    if path.suffix == ".csv":
        df = pd.read_csv(path)
    elif path.suffix == ".parquet":
        try:
            import pyarrow
        except ImportError:
            raise ImportError("pyarrow is required to read/write DSS Parquet snapshots. Install the project dependencies before running the snapshot repository.")
        df = pd.read_parquet(path, engine="pyarrow")
    else:
        raise ValueError(f"Unsupported file extension: {path.suffix}")

    expected_schema = get_gn_master_schema(str(schema_config_path))
    
    # Check for missing required columns (data_quality_flag is optional)
    missing_cols = set(expected_schema.keys()) - set(df.columns)
    if missing_cols:
        raise SchemaValidationError(f"Missing required columns: {missing_cols}")

    # Ensure optional column exists so casting doesn't fail
    if "data_quality_flag" not in df.columns:
        df["data_quality_flag"] = pd.Series(dtype="string")
        logger.warning("Optional 'data_quality_flag' missing; added with all null values.")

    # Cast columns
    try:
        # We process column by column to avoid silent coercion
        for col, dtype in expected_schema.items():
            if dtype == "datetime64[ns]":
                df[col] = pd.to_datetime(df[col], errors='raise')
            else:
                df[col] = df[col].astype(dtype)
                
        # Optional field
        df["data_quality_flag"] = df["data_quality_flag"].astype("string")
    except (ValueError, TypeError) as e:
        raise SchemaValidationError(f"Failed to cast types: {e}")

    # Ensure gn_id is unique within a single pipeline_run_id
    dups = df.duplicated(subset=['pipeline_run_id', 'gn_id'])
    if dups.any():
        raise SchemaValidationError("Duplicate gn_id found within a pipeline_run_id.")

    # Deterministic column order (required fields then optional)
    ordered_cols = list(expected_schema.keys()) + ["data_quality_flag"]
    # Add any other extra columns that might be present (to avoid dropping unexpectedly)
    extra_cols = [c for c in df.columns if c not in ordered_cols]
    df = df[ordered_cols + extra_cols]

    # Logging
    run_ids = df['pipeline_run_id'].unique().tolist()
    logger.info(
        f"Loaded {path.name}: {len(df)} rows, {len(df.columns)} columns. "
        f"Pipeline Run IDs: {run_ids}"
    )

    return df


def load_ds_context_table(file_path: str | Path) -> pd.DataFrame:
    """
    Load the DS-level context table.
    Expected structure: one row per ds_id, containing ds_population_density, 
    ds_poverty_headcount_index, destination_type, etc.
    
    # TODO — CONFIRM FILE PATH WITH RESEARCHER
    """
    raise NotImplementedError("DS-level context table loader is not yet implemented.")


def load_run_metadata_table(file_path: str | Path) -> pd.DataFrame:
    """
    Load the run-metadata table.
    Expected structure: one row per pipeline_run_id, containing extraction dates 
    and source versions for Google Maps/OSM/government data.
    
    # TODO — CONFIRM FILE PATH WITH RESEARCHER
    """
    raise NotImplementedError("Run-metadata table loader is not yet implemented.")
