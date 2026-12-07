from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pandas as pd
import pytest
from rdflib import Dataset, Namespace
from rdflib.namespace import RDF

from scripts import run_suitability_workflow as runner
from tourism_ssdss.application import worker
from tourism_ssdss.data.config import load_schema_config
from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.data.supabase import SupabaseBatchError, get_published_run_id, load_supabase_dataset
from tourism_ssdss.data.validator import validate_gn_dataset
from tourism_ssdss.export.tsvo_graph import RES_NS, TSVO_NS, canonical_gn_iri
from tourism_ssdss.utils.paths import PROJECT_ROOT
from tourism_ssdss.workflow import AssessmentService, SuitabilityWorkflow


@pytest.mark.parametrize("existing_batch", [True, False])
def test_web_worker_captures_published_run_and_persists_assessment(db, monkeypatch, tmp_path, existing_batch):
    repository = SnapshotRepository(tmp_path / "snapshots")
    workflow = SuitabilityWorkflow.create_default(assessment_service=AssessmentService(repository))
    store = MagicMock()
    job = {
        "id": uuid4(),
        "ds_id": db.ds_id,
        "business_category": "Accommodation",
        "rule_set_version": "0.2.0",
        "scenario_id": "baseline_equal_weight_v3",
    }
    batch = db.rows["dss_published_batches"][:]
    if not existing_batch:
        db.rows["dss_published_batches"].clear()

    def publish_batch(ds_id, *, progress_path):
        db.rows["dss_published_batches"].extend(batch)
        progress_path.parent.mkdir(parents=True)
        progress_path.write_text('{"stage": "saving_evidence"}', encoding="utf-8")
        assert worker.PublishedResults(tmp_path / "results").collection_progress(job["id"]) == {"stage": "saving_evidence"}
        return db.run_id

    publish = MagicMock(side_effect=publish_batch)
    monkeypatch.setattr(worker, "collect_and_publish", publish)
    monkeypatch.setattr(worker, "pipeline_root", lambda: PROJECT_ROOT)
    monkeypatch.setattr(worker, "results_root", lambda: tmp_path / "results")

    worker.process_job(store, db.connection, job, workflow, repository, "test-connection")

    if existing_batch:
        publish.assert_not_called()
    else:
        progress_path = worker.PublishedResults(tmp_path / "results").collection_progress_path(job["id"])
        publish.assert_called_once_with(db.ds_id, progress_path=progress_path)
        assert not progress_path.exists()
    transitions = store.advance.call_args_list
    assert [call.args[2:] for call in transitions] == [
        ("collecting", "capturing"), ("capturing", "scoring"), ("scoring", "completed"),
    ]
    assert transitions[0].kwargs["pipeline_run_id"] == db.run_id
    payload = transitions[-1].kwargs["result"]
    assert payload["snapshot_id"] == transitions[1].kwargs["snapshot_id"]
    assert payload["pipeline_run_id"] == db.run_id
    assert [row["gn_id"] for row in payload["divisions"]] == ["GN1", "GN2", "GN3"]
    assert payload["divisions"][-1]["score"] is None
    assert payload["divisions"][-1]["reason_codes"]
    assert "gn_details" not in payload
    published = worker.PublishedResults(tmp_path / "results")
    gn1 = published.gn_detail(job["id"], "GN1")
    gn2 = published.gn_detail(job["id"], "GN2")
    gn3 = published.gn_detail(job["id"], "GN3")
    assert published.summary(job["id"]) == payload
    assert len(gn1["businesses"]) == 1
    assert gn1["businesses"][0]["categories"] == ["Accommodation", "Food Beverage"]
    assert gn1["attractions"][0]["primary_for_gn"] and not gn1["attractions"][0]["intersects_gn"]
    assert gn2["attractions"][0]["intersects_gn"] and not gn2["attractions"][0]["primary_for_gn"]
    assert gn2["attractions"][0]["primary_gn_id"] == "GN1"
    assert gn3["explanation"] is None and gn3["indicators"] == []
    transport = next(indicator for indicator in gn1["indicators"] if indicator["id"] == "accessibility_aggregate")
    assert {source["type"] for source in transport["sources"]} == {"NearestBusStationDistance", "NearestMainRoadDistance"}
    assert all(detail["snapshot_id"] == payload["snapshot_id"] for detail in (gn1, gn2, gn3))


def test_web_worker_fails_when_the_published_run_is_replaced(db, monkeypatch, tmp_path):
    repository = SnapshotRepository(tmp_path / "snapshots")
    workflow = SuitabilityWorkflow.create_default(assessment_service=AssessmentService(repository))
    store = MagicMock()
    job = {"id": uuid4(), "ds_id": db.ds_id}
    def find_run(ds_id, *, dsn):
        run = get_published_run_id(ds_id, dsn=dsn)
        db.rows["dss_published_batches"][0]["pipeline_run_id"] = "REPLACED-RUN"
        return run

    publish = MagicMock()
    monkeypatch.setattr(worker, "get_published_run_id", find_run)
    monkeypatch.setattr(worker, "collect_and_publish", publish)
    monkeypatch.setattr(worker, "pipeline_root", lambda: PROJECT_ROOT)

    worker.process_job(store, db.connection, job, workflow, repository, "test-connection")

    store.advance.assert_called_with(db.connection, job["id"], "capturing", "failed", error_code="capture_failed")
    publish.assert_not_called()
    assert not repository.list_snapshots()


def test_web_worker_does_not_collect_if_batch_lookup_fails(db, monkeypatch, tmp_path):
    repository = SnapshotRepository(tmp_path / "snapshots")
    store = MagicMock()
    job = {"id": uuid4(), "ds_id": db.ds_id}
    db.driver.connect.side_effect = db.driver.Error("Database unavailable")
    publish = MagicMock()
    monkeypatch.setattr(worker, "collect_and_publish", publish)

    worker.process_job(store, db.connection, job, MagicMock(), repository, "test-connection")

    store.advance.assert_called_once_with(db.connection, job["id"], "collecting", "failed", error_code="capture_failed")
    publish.assert_not_called()


def test_web_worker_reports_collection_budget_failure(db, monkeypatch, tmp_path):
    db.rows["dss_published_batches"].clear()
    store = MagicMock()
    job = {"id": uuid4(), "ds_id": db.ds_id}
    collect = MagicMock(side_effect=worker.CollectionBudgetExceeded)
    monkeypatch.setattr(worker, "collect_and_publish", collect)
    monkeypatch.setattr(worker, "results_root", lambda: tmp_path / "results")
    repository = SnapshotRepository(tmp_path / "snapshots")

    worker.process_job(store, db.connection, job, MagicMock(), repository, "test-connection")

    progress_path = worker.PublishedResults(tmp_path / "results").collection_progress_path(job["id"])
    collect.assert_called_once_with(db.ds_id, progress_path=progress_path)
    store.advance.assert_called_once_with(
        db.connection, job["id"], "collecting", "failed", error_code="collection_budget_exceeded",
    )


@pytest.fixture
def db(monkeypatch):
    ds_id = "LK3239"
    run_id = "PIPELINE-TEST"
    template = {}
    for column, settings in load_schema_config()["columns"].items():
        if column in {"ds_population_density", "ds_poverty_headcount_index"}:
            continue
        template[column] = {
            "string": "fixture", "float64": 1.0, "Int64": 1, "bool": None,
            "datetime64[ns]": datetime.fromisoformat("2025-09-30T15:23:11+05:30"),
        }[settings["dtype"]]
    template.update(
        ds_id=ds_id, pipeline_run_id=run_id, data_quality_flag="PASSED_VALIDATION",
        gn_point_on_surface_lat=6.0, gn_point_on_surface_lon=80.0,
    )
    rows = {
        "dss_published_batches": [{
            "pipeline_run_id": run_id, "published_at": datetime(2025, 9, 30, 10, 47, tzinfo=timezone.utc),
            "extracted_at": datetime(2025, 10, 1, tzinfo=timezone.utc),
            "gn_rows": 3, "business_rows": 1, "category_rows": 2, "poi_rows": 1, "intersection_rows": 1,
        }],
        "gn_division_master": [
            dict(template, gn_id="GN1"),
            dict(template, gn_id="GN2", business_density_Accommodation=3.0, business_count_Accommodation=3),
            dict(template, gn_id="GN3", data_quality_flag="LIMITED_BUSINESS_COVERAGE"),
        ],
        "sme_businesses": [{
            "business_id": "B1", "business_name": 'Bay "View"', "gn_id": "GN1",
            "business_status": "OPERATIONAL", "pipeline_run_id": run_id,
        }],
        "sme_business_categories": [
            {"business_id": "B1", "business_category": "Accommodation"},
            {"business_id": "B1", "business_category": "Food_Beverage"},
        ],
        "ds_poi_attractions": [{
            "osm_uid": "way_7", "poi_name": "Beach", "poi_group": "Coastal_Asset",
            "primary_gn_id": "GN1", "license_code": "ODbL 1.0",
            "attribution_text": "OpenStreetMap contributors", "pipeline_run_id": run_id,
        }],
        "poi_gn_intersections": [{"osm_uid": "way_7", "gn_id": "GN2", "ds_id": ds_id}],
    }
    connection = MagicMock()
    connection.__enter__.return_value = connection
    queries = []

    def execute(sql, params=None):
        if sql == "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY":
            queries.append("transaction")
            return None
        assert params == (ds_id,)
        table = re.search(r"FROM public\.(\w+)", sql).group(1)
        queries.append(table)
        result = rows[table]
        cursor = MagicMock()
        cursor.__enter__.return_value = cursor
        cursor.description = [SimpleNamespace(name=name) for name in result[0]] if result else []
        values = [tuple(row.values()) for row in result]
        cursor.fetchone.return_value = values[0] if values else None
        cursor.fetchall.return_value = values
        return cursor

    connection.execute.side_effect = execute
    driver = SimpleNamespace(connect=MagicMock(return_value=connection), Error=type("DriverError", (Exception,), {}))
    monkeypatch.setitem(sys.modules, "psycopg", driver)
    monkeypatch.setenv("DSS_SUPABASE_DSN", "test-connection")
    return SimpleNamespace(rows=rows, driver=driver, connection=connection, queries=queries, ds_id=ds_id, run_id=run_id)


def test_supabase_normalises_legacy_collection_date_without_changing_valid_dates(db):
    first, second, third = db.rows["gn_division_master"]
    legacy_date = datetime(2025, 9, 30, 16, 14, 45, tzinfo=timezone.utc)
    first.update(source_name="Tourism SME Pipeline", data_collection_date=legacy_date)
    second.update(source_name="Tourism SME Pipeline")
    third.update(data_collection_date=legacy_date)

    result = load_supabase_dataset(db.ds_id, db.run_id)

    assert result.df["data_collection_date"].tolist() == [
        pd.Timestamp("2025-09-30T10:44:45"),
        pd.Timestamp("2025-09-30T09:53:11"),
        pd.Timestamp("2025-09-30T16:14:45"),
    ]
    assert first["data_collection_date"] == legacy_date
    _, quality = validate_gn_dataset(result)
    assert quality.critical_issue_count == 0


def test_supabase_cli_captures_and_replays_database_batch(db, monkeypatch, tmp_path):
    repo = SnapshotRepository(tmp_path / "snapshots")
    workflow = SuitabilityWorkflow.create_default()
    workflow.assessment_service.repository = repo
    monkeypatch.setattr(runner, "SnapshotRepository", lambda: repo)
    monkeypatch.setattr(runner, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(runner.SuitabilityWorkflow, "create_default", lambda **kwargs: workflow)
    scenario_args = ["--rule-set-version", "0.2.0", "--scenario-id", "baseline_equal_weight_v3"]
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "settings.yaml").write_bytes((PROJECT_ROOT / "config/settings.yaml").read_bytes())
    (config_dir / "supabase.local.yaml").write_text(
        'dsn: "test-connection"\n'
        f'ds_id: "{db.ds_id}"\n'
        'pipeline_run_id: "latest"\n'
        'pipeline_config: "settings.yaml"\n'
        'rule_set_version: "0.2.0"\n'
        'scenario_id: "baseline_equal_weight_v3"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(runner, "PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("DSS_SUPABASE_DSN")
    monkeypatch.setattr(sys, "argv", ["run_suitability_workflow.py", "--supabase"])
    runner.main()

    db.driver.connect.assert_called_once_with("test-connection", connect_timeout=10)
    db.connection.__exit__.assert_called_once()
    assert db.queries == ["transaction", *db.rows]
    manifest, = repo.list_snapshots()
    assert manifest.source_ds_id == db.ds_id
    assert manifest.source_table == "public.gn_division_master"
    assert manifest.pipeline_run_id == db.run_id
    assert manifest.dataset_extraction_timestamp == "2025-10-01T00:00:00+00:00"
    assert manifest.artifact_row_counts["sme_business_categories.parquet"] == 2
    assert len(manifest.artifact_checksums_sha256) == 6
    score_dir = tmp_path / "data" / "processed" / "mcda_results" / manifest.snapshot_id / "baseline_equal_weight_v3"
    manifest_path, = score_dir.glob("evaluation_*.json")
    evaluation = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert evaluation["snapshot_id"] == manifest.snapshot_id
    assert evaluation["rule_set_version"] == "0.2.0"
    csv_path, = score_dir.glob("assessment_output_*.csv")
    initial = pd.read_csv(csv_path)
    assert initial["suitability_score"].notna().sum() == 2

    snapshot_path = repo.snapshots_root / manifest.snapshot_id
    assert pd.read_parquet(snapshot_path / "gn_master_dataset.parquet")["industrial_presence_flag"].isna().all()
    loaded, _, _ = repo.load_snapshot(manifest.snapshot_id)
    assert loaded["data_collection_date"].iloc[0] == pd.Timestamp("2025-09-30T09:53:11")
    db.rows["sme_businesses"][0]["business_status"] = "CLOSED"
    assert pd.read_parquet(snapshot_path / "sme_businesses.parquet").loc[0, "business_status"] == "OPERATIONAL"
    monkeypatch.setattr(sys, "argv", [
        "run_suitability_workflow.py", "--snapshot-id", manifest.snapshot_id, "--export-evidence", *scenario_args,
    ])
    runner.main()
    db.driver.connect.assert_called_once()
    for csv_file in score_dir.glob("assessment_output_*.csv"):
        pd.testing.assert_frame_equal(initial, pd.read_csv(csv_file))

    evidence_path, = score_dir.glob("tsvo_evidence_*.trig")
    dataset = Dataset()
    dataset.parse(evidence_path, format="trig")
    query = (PROJECT_ROOT / "docs/sparql/snapshot-evidence.rq").read_text(encoding="utf-8")
    business, = list(dataset.query(query))
    assert str(business.gn) == canonical_gn_iri("GN1")
    assert str(business.businessName) == 'Bay "View"'
    assert str(business.status) == "OPERATIONAL"
    assert float(business.score) == pytest.approx(
        initial.loc[initial["gn_id"] == "GN1", "suitability_score"].iloc[0]
    )
    tsvo, res = Namespace(TSVO_NS), Namespace(RES_NS)
    graph_id, = {o for _, _, o, _ in dataset.quads((None, res.hasEvidenceGraph, None, None))}
    evidence = dataset.graph(graph_id)
    assert set(evidence.objects(business.business, tsvo.hasBusinessCategory)) == {tsvo.Accommodation, tsvo.FoodBeverage}
    poi, = evidence.subjects(RDF.type, tsvo.TouristAttraction)
    primary, = evidence.objects(poi, tsvo.hasPrimaryGNDivision)
    intersection, = evidence.objects(poi, tsvo.intersectsGNDivision)
    assert (str(primary), str(intersection)) == (canonical_gn_iri("GN1"), canonical_gn_iri("GN2"))

    (snapshot_path / "poi_gn_intersections.parquet").write_bytes(b"changed")
    with pytest.raises(ValueError, match="failed checksum.*poi_gn_intersections"):
        repo.load_snapshot(manifest.snapshot_id)


@pytest.mark.parametrize(
    "table, field, replacement, error",
    [
        ("dss_published_batches", "pipeline_run_id", "OTHER", "No current published batch"),
        ("dss_published_batches", "gn_rows", 4, "published batch count"),
        ("dss_published_batches", "intersection_rows", 2, "poi_gn_intersections"),
        ("sme_businesses", "pipeline_run_id", "OTHER", "outside the published pipeline run"),
    ],
)
def test_supabase_refuses_inconsistent_batch(db, table, field, replacement, error):
    db.rows[table][0][field] = replacement
    with pytest.raises(SupabaseBatchError, match=error):
        load_supabase_dataset(db.ds_id, db.run_id)
