"""Export DSS results and their frozen Supabase evidence as named RDF graphs."""

from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from tourism_ssdss.data.contracts import DatabaseCapture
from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.export.adapter import ExportError, build_export_payload
from tourism_ssdss.export.tsvo_graph import (
    CANONICAL_CATEGORY_IRIS,
    DATA_NS,
    POI_IRIS,
    RDF_NS,
    RDFS_NS,
    RES_NS,
    TSVO_NS,
    TSVOGraphBuilder,
    _evaluation_key,
    _iri,
    _lit_datetime,
    _lit_str,
    canonical_dataset_version_iri,
    canonical_ds_iri,
    canonical_gn_iri,
)
from tourism_ssdss.export.turtle_writer import serialize_trig, write_rdf_file


def _text(value) -> str | None:
    return str(value) if pd.notna(value) and str(value).strip() else None


def _entity_iri(kind: str, identifier: str) -> str:
    return _iri(f"{DATA_NS}{kind}_{quote(identifier, safe='')}")


def _build_evidence_triples(capture: DatabaseCapture) -> list[tuple[str, str, str]]:
    required_tables = {"sme_businesses", "sme_business_categories", "ds_poi_attractions", "poi_gn_intersections"}
    missing = required_tables - capture.supporting_tables.keys()
    if missing:
        raise ExportError(f"Snapshot evidence is missing captured tables: {', '.join(sorted(missing))}.")

    tables = capture.supporting_tables
    triples = []

    def add(subject, property_iri, object_term):
        triples.append((subject, _iri(property_iri), object_term))

    def add_text(subject, property_iri, value):
        text = _text(value)
        if text is not None:
            add(subject, property_iri, _lit_str(text))

    def add_gn(subject, property_name, value):
        gn_id = _text(value)
        if gn_id is not None:
            add(subject, TSVO_NS + property_name, _iri(canonical_gn_iri(gn_id)))

    ds = _iri(canonical_ds_iri(capture.ds_id))
    add(ds, RDF_NS + "type", _iri(TSVO_NS + "DSDivision"))
    add_text(ds, TSVO_NS + "hasIdentifier", capture.ds_id)

    for row in tables["sme_businesses"].to_dict("records"):
        business_id = str(row["business_id"])
        business = _entity_iri("Business", business_id)
        add(business, RDF_NS + "type", _iri(TSVO_NS + "ObservedBusiness"))
        add_text(business, TSVO_NS + "hasIdentifier", business_id)
        add_text(business, RDFS_NS + "label", row["business_name"])
        add_text(business, RES_NS + "recordedBusinessStatus", row["business_status"])
        add_gn(business, "businessLocatedInGNDivision", row["gn_id"])

    for row in tables["sme_business_categories"].itertuples(index=False):
        category = _text(row.business_category)
        if category is None:
            continue
        business = _entity_iri("Business", str(row.business_id))
        category_iri = CANONICAL_CATEGORY_IRIS.get(category.strip().lower())
        if category_iri is not None:
            add(business, TSVO_NS + "hasBusinessCategory", _iri(category_iri))
        else:
            add_text(business, RES_NS + "recordedBusinessCategory", category)

    for row in tables["ds_poi_attractions"].to_dict("records"):
        osm_uid = str(row["osm_uid"])
        attraction = _entity_iri("Attraction", osm_uid)
        add(attraction, RDF_NS + "type", _iri(TSVO_NS + "TouristAttraction"))
        add_text(attraction, TSVO_NS + "hasIdentifier", osm_uid)
        add_text(attraction, RDFS_NS + "label", row["poi_name"])
        add(attraction, TSVO_NS + "touristAttractionlocatedInDSDivision", ds)
        add_gn(attraction, "hasPrimaryGNDivision", row["primary_gn_id"])
        add_text(attraction, RES_NS + "recordedLicenseCode", row["license_code"])
        add_text(attraction, RES_NS + "recordedAttribution", row["attribution_text"])
        group = POI_IRIS.get(row["poi_group"])
        if group is not None:
            add(attraction, TSVO_NS + "hasPOIGroup", _iri(TSVO_NS + group))
        else:
            add_text(attraction, RES_NS + "recordedPOIGroup", row["poi_group"])

    for row in tables["poi_gn_intersections"].itertuples(index=False):
        add_gn(_entity_iri("Attraction", str(row.osm_uid)), "intersectsGNDivision", row.gn_id)

    return triples


def export_tsvo_snapshot_evidence(
    processing_result, repository: SnapshotRepository, output_path: str | Path, *, overwrite: bool = False,
) -> Path:
    """Bundle the original results triples with the evidence for their dataset version."""
    payload = build_export_payload(processing_result)
    snapshot_id = payload.dataset_version_id
    capture = repository.load_snapshot_evidence(snapshot_id)
    evidence_graph = _entity_iri("Evidence", snapshot_id)
    results_graph = _iri(f"{DATA_NS}Results_{_evaluation_key(payload)}")
    dataset = _iri(canonical_dataset_version_iri(snapshot_id))
    results = TSVOGraphBuilder().build(payload)
    results.extend([
        (dataset, _iri(RES_NS + "hasEvidenceGraph"), evidence_graph),
        (dataset, _iri(RES_NS + "sourcePipelineRunId"), _lit_str(capture.pipeline_run_id)),
        (dataset, _iri(RES_NS + "sourceExtractedAt"), _lit_datetime(datetime.fromisoformat(capture.extracted_at_utc))),
    ])
    rdf_text = serialize_trig({results_graph: results, evidence_graph: _build_evidence_triples(capture)})
    return write_rdf_file(rdf_text, output_path, overwrite=overwrite)
