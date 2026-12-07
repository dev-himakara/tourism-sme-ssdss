"""Read a published Supabase batch without coupling the DSS to PostgreSQL."""

from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta, timezone
import os
from pathlib import Path

import pandas as pd

from tourism_ssdss.data.contracts import DatabaseCapture, LoadResult
from tourism_ssdss.data.loader import prepare_gn_master_dataset
from tourism_ssdss.utils.logging import get_logger

logger = get_logger(__name__)
SRI_LANKA_TIME = timezone(timedelta(hours=5, minutes=30))


class SupabaseBatchError(RuntimeError):
    """A complete and coherent database batch could not be read."""


GN_MASTER = "public.gn_division_master"
SUPPORTING_QUERIES = {
    "sme_businesses": """
        SELECT business_id, ds_id, gn_id, business_name, gps_latitude, gps_longitude,
               assignment_method, google_rating, review_count, business_status,
               data_collection_at, data_source, pipeline_run_id
        FROM public.sme_businesses WHERE ds_id = %s ORDER BY business_id
    """,
    "sme_business_categories": """
        SELECT c.business_id, c.business_category, c.ds_id
        FROM public.sme_business_categories c
        JOIN public.sme_businesses b ON b.business_id = c.business_id
        WHERE b.ds_id = %s ORDER BY c.business_id, c.business_category
    """,
    "ds_poi_attractions": """
        SELECT p.osm_uid, p.ds_id, p.primary_gn_id, p.poi_name, p.poi_group, p.poi_subtype,
               p.osm_element_type, p.osm_element_id, p.poi_point_on_surface_lat,
               p.poi_point_on_surface_lon, p.poi_area_km2, p.geometry_type,
               p.osm_extraction_at, p.license_code, l.attribution_text, p.pipeline_run_id
        FROM public.ds_poi_attractions p
        LEFT JOIN public.data_licenses l ON l.license_code = p.license_code
        WHERE p.ds_id = %s ORDER BY p.osm_uid
    """,
    "poi_gn_intersections": """
        SELECT i.osm_uid, i.gn_id, i.ds_id
        FROM public.poi_gn_intersections i
        JOIN public.ds_poi_attractions p ON p.osm_uid = i.osm_uid
        WHERE p.ds_id = %s ORDER BY i.osm_uid, i.gn_id
    """,
}
BATCH_COUNT_COLUMNS = {
    "sme_businesses": "business_rows",
    "sme_business_categories": "category_rows",
    "ds_poi_attractions": "poi_rows",
    "poi_gn_intersections": "intersection_rows",
}


@contextmanager
def _connection(dsn: str):
    try:
        import psycopg
    except ImportError:
        raise SupabaseBatchError(
            "Install the database driver with pip install -r requirements-supabase.txt."
        ) from None

    try:
        with psycopg.connect(dsn, connect_timeout=10) as connection:
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            yield connection
    except (psycopg.Error, ValueError) as exc:
        # Connection and server messages may include credentials or row values.
        state = getattr(exc, "sqlstate", None)
        if state in {"42P01", "42703"}:
            message = "The Supabase DSS batch schema is missing or out of date."
        elif state == "42501":
            message = "The Supabase database role cannot read the DSS batch tables."
        else:
            message = "The Supabase database extract failed. Check the connection and database configuration."
        raise SupabaseBatchError(f"{message} (SQLSTATE {state or 'unavailable'})") from None


def _read_frame(connection, sql: str, ds_id: str) -> pd.DataFrame:
    with connection.execute(sql, (ds_id,)) as cursor:
        # dtype=object preserves native nullable integers until schema casting.
        return pd.DataFrame(cursor.fetchall(), columns=[col.name for col in cursor.description], dtype=object)


def _read_published_batch(connection, ds_id: str) -> dict:
    with connection.execute(
        """
        SELECT pipeline_run_id, published_at, statement_timestamp() AS extracted_at,
               gn_rows, business_rows, category_rows, poi_rows, intersection_rows
        FROM public.dss_published_batches WHERE ds_id = %s
        """,
        (ds_id,),
    ) as cursor:
        row = cursor.fetchone()
        return {} if row is None else dict(zip((col.name for col in cursor.description), row, strict=True))


def get_published_run_id(ds_id: str, *, dsn: str) -> str | None:
    """Return the current published run, or None when the DS has no published batch."""
    with _connection(dsn) as connection:
        return _read_published_batch(connection, ds_id).get("pipeline_run_id")


def _normalise_legacy_collection_dates(df: pd.DataFrame, published_at) -> None:
    # Older pipeline runs exported Sri Lanka wall-clock time in a timezone-naive field.
    # Reinterpret only known pipeline rows that otherwise appear to postdate publication.
    dates = df["data_collection_date"]
    published = pd.Timestamp(published_at).tz_convert("UTC").tz_localize(None)
    candidates = dates.loc[dates.gt(published) & df["source_name"].eq("Tourism SME Pipeline")]
    corrected = candidates.dt.tz_localize(SRI_LANKA_TIME).dt.tz_convert("UTC").dt.tz_localize(None)
    corrected = corrected.loc[corrected.le(published)]
    if not corrected.empty:
        df.loc[corrected.index, "data_collection_date"] = corrected
        logger.info("Normalised legacy collection timestamps for %s GN rows.", len(corrected))


def load_supabase_dataset(
    ds_id: str,
    pipeline_run_id: str | None,
    schema_config_path: str | Path | None = None,
    *,
    dsn: str | None = None,
) -> LoadResult:
    """Capture a published batch. None selects the current published run for the DS."""
    if not ds_id.strip() or (pipeline_run_id is not None and not pipeline_run_id.strip()):
        raise SupabaseBatchError("A non-empty DS ID and, if supplied, pipeline run ID are required.")
    connection_string = dsn if dsn is not None else os.environ.get("DSS_SUPABASE_DSN")
    if not connection_string:
        raise SupabaseBatchError("Set the Supabase YAML dsn or DSS_SUPABASE_DSN to a read-only PostgreSQL connection string.")

    with _connection(connection_string) as connection:
        batch = _read_published_batch(connection, ds_id)
        published_run = batch.get("pipeline_run_id")
        if published_run is None or (pipeline_run_id is not None and published_run != pipeline_run_id):
            requested = f" and run '{pipeline_run_id}'" if pipeline_run_id is not None else ""
            raise SupabaseBatchError(
                f"No current published batch for DS '{ds_id}'{requested}. "
                "Check the published run or replay a saved snapshot."
            )
        extracted_at = batch["extracted_at"]
        gn_master = _read_frame(connection, f"SELECT * FROM {GN_MASTER} WHERE ds_id = %s ORDER BY gn_id", ds_id)
        support = {
            table: _read_frame(connection, sql, ds_id) for table, sql in SUPPORTING_QUERIES.items()
        }
        if gn_master.empty or len(gn_master) != batch["gn_rows"]:
            raise SupabaseBatchError("GN master rows do not match the published batch count.")
        for table, frame in support.items():
            if len(frame) != batch[BATCH_COUNT_COLUMNS[table]]:
                raise SupabaseBatchError(f"Rows in '{table}' do not match the published batch count.")
        for name, frame in (
            ("gn_division_master", gn_master),
            ("sme_businesses", support["sme_businesses"]),
            ("ds_poi_attractions", support["ds_poi_attractions"]),
        ):
            if not frame["pipeline_run_id"].eq(published_run).all():
                raise SupabaseBatchError(f"'{name}' contains rows outside the published pipeline run.")

    load_result = prepare_gn_master_dataset(gn_master, GN_MASTER, schema_config_path)
    _normalise_legacy_collection_dates(load_result.df, batch["published_at"])
    capture = DatabaseCapture(
        GN_MASTER, ds_id, published_run, extracted_at.astimezone(timezone.utc).isoformat(), support,
    )
    return replace(load_result, database_capture=capture)
