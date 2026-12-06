"""
Data loaders for the DSS Data Layer.
"""
from pathlib import Path
import pandas as pd

from tourism_ssdss.data.config import load_schema_config
from tourism_ssdss.data.contracts import LoadResult
from tourism_ssdss.utils.logging import get_logger

logger = get_logger(__name__)

class SchemaValidationError(Exception):
    """Custom exception for schema validation errors."""
    pass

def load_gn_master_dataset(
    file_path: str | Path,
    schema_config_path: str | Path = None,
) -> LoadResult:
    """
    Load and type-cast the GN master dataset.
    Must:
    - Auto-detect CSV vs Parquet by file extension.
    - Apply the schema from config to cast columns.
    - Return a LoadResult with columns in a deterministic, documented order.
    - Log the file loaded, row count, column count, and pipeline_run_id(s) found.
    Raises:
    - FileNotFoundError if the path does not exist.
    - SchemaValidationError if required columns are missing or wrong type.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Dataset not found at {path}")
        
    if path.suffix == ".csv":
        df = pd.read_csv(path)
    elif path.suffix == ".parquet":
        try:
            import pyarrow
        except ImportError:
            raise ImportError("pyarrow is required to read/write DSS Parquet snapshots.")
        df = pd.read_parquet(path, engine="pyarrow")
    else:
        raise ValueError(f"Unsupported file extension: {path.suffix}")

    return prepare_gn_master_dataset(df, str(path), schema_config_path)


def prepare_gn_master_dataset(
    df: pd.DataFrame, source_name: str, schema_config_path: str | Path | None = None,
) -> LoadResult:
    """Validate and type GN master rows from any input source."""
    df = df.copy()
    schema_config = load_schema_config(schema_config_path)
    schema_version = schema_config.get("version", "unknown")
    columns_config = schema_config.get("columns", {})
    
    required_cols = {col for col, meta in columns_config.items() if meta.get("required")}
    optional_cols = {col for col, meta in columns_config.items() if not meta.get("required")}
    
    missing_req = required_cols - set(df.columns)
    if missing_req:
        raise SchemaValidationError(f"Missing required columns: {missing_req}")

    for col in optional_cols:
        if col not in df.columns:
            dtype = columns_config[col].get("dtype", "string")
            df[col] = pd.Series(index=df.index, dtype="boolean" if dtype == "bool" else dtype)
            logger.warning(f"Optional '{col}' missing; added with all null values.")

    try:
        for col, meta in columns_config.items():
            if col not in df.columns:
                continue
            dtype = meta.get("dtype")
            if dtype == "datetime64[ns]":
                df[col] = pd.to_datetime(df[col], errors="raise", utc=True).dt.tz_localize(None).astype(dtype)
            elif dtype == "bool" and df[col].isna().any():
                df[col] = df[col].astype("boolean")
            else:
                df[col] = df[col].astype(dtype)
    except (ValueError, TypeError) as e:
        raise SchemaValidationError(f"Failed to cast types: {e}")

    ordered_cols = list(columns_config.keys())
    extra_cols = [c for c in df.columns if c not in ordered_cols]
    df = df[ordered_cols + extra_cols]

    run_ids = df['pipeline_run_id'].unique().tolist()
    logger.info(
        f"Loaded {source_name}: {len(df)} rows, {len(df.columns)} columns. "
        f"Pipeline Run IDs: {run_ids}"
    )

    return LoadResult(df=df, source_file_path=source_name, schema_version=schema_version)

def load_ds_context_table(file_path: str | Path) -> pd.DataFrame:
    raise NotImplementedError("DS-level context table loader is not yet implemented.")

def load_run_metadata_table(file_path: str | Path) -> pd.DataFrame:
    raise NotImplementedError("Run-metadata table loader is not yet implemented.")
