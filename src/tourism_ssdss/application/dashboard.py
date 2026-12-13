"""Publish JSON views from one evaluation's named RDF graphs."""

from pathlib import Path
import re
from uuid import NAMESPACE_URL, UUID, uuid5

from rdflib import Dataset, Namespace, URIRef
from rdflib.namespace import RDFS

from tourism_ssdss.export.tsvo_graph import DEC_NS, RES_NS, TSVO_NS

NAMESPACES = {"tsvo": Namespace(TSVO_NS), "res": Namespace(RES_NS),
              "dec": Namespace(DEC_NS), "rdfs": RDFS}

EVALUATION = """
SELECT ?results ?run ?runId ?evaluated ?snapshot ?pipeline ?evidence ?dsId
       ?scenario ?scenarioVersion ?ruleVersion ?policyVersion WHERE {
  GRAPH ?results {
    ?run a tsvo:ModelRun ; tsvo:hasRunIdentifier ?runId ; tsvo:hasRunTime ?evaluated ;
      res:usedDatasetVersion ?dataset .
    ?dataset tsvo:hasDatasetVersionIdentifier ?snapshot ; res:hasEvidenceGraph ?evidence .
    OPTIONAL { ?dataset res:sourcePipelineRunId ?pipeline }
    OPTIONAL { ?run res:hasScenarioId ?scenario }
    OPTIONAL { ?run res:hasScenarioVersion ?scenarioVersion }
    OPTIONAL { ?run res:usedDecisionRuleSet/dec:hasRuleSetVersion ?ruleVersion }
    OPTIONAL { ?run res:hasReadinessPolicyVersion ?policyVersion }
  }
  GRAPH ?evidence { ?ds a tsvo:DSDivision ; tsvo:hasIdentifier ?dsId }
  FILTER(?results != ?evidence)
}
"""

DIVISIONS = """
SELECT ?gn ?gnId ?name ?category ?status ?reason ?affected ?score ?rank ?explanation WHERE {
  GRAPH ?results {
    ?outcome a res:EvidenceReadinessOutcome ; res:readinessOutcomeOfRun ?run ;
      tsvo:assessesGNDivision ?gn ; tsvo:forBusinessCategory ?category ;
      res:hasReadinessStatusCode ?status .
    ?gn tsvo:hasIdentifier ?gnId .
    OPTIONAL { ?gn rdfs:label ?name }
    OPTIONAL {
      ?outcome res:hasReadinessIssue ?issue .
      ?issue res:hasReadinessReasonCode ?reason .
      OPTIONAL { ?issue res:hasAffectedInputKey ?affected }
    }
    OPTIONAL {
      ?assessment a res:MCDAAssessment ; res:generatedByMCDARun ?run ;
        tsvo:assessesGNDivision ?gn ; tsvo:forBusinessCategory ?category .
      OPTIONAL { ?assessment res:hasMCDAScore ?score }
      OPTIONAL { ?assessment res:hasMCDARank ?rank }
      OPTIONAL {
        ?assessment res:hasViabilityAssessment/tsvo:hasExplanation/tsvo:hasExplanationText ?explanation
      }
    }
  }
}
"""

INDICATORS = """
PREFIX prov: <http://www.w3.org/ns/prov#>
SELECT DISTINCT ?gn ?feature ?value ?unit ?method ?ruleId ?version ?description
                ?source ?sourceType ?sourceValue ?sourceUnit ?dimension WHERE {
  GRAPH ?results {
    ?assessment a res:MCDAAssessment ; res:generatedByMCDARun ?run ;
      tsvo:assessesGNDivision ?gn ; tsvo:forBusinessCategory ?category ;
      res:hasViabilityAssessment ?viability .
    ?viability (tsvo:usesMarketStructureAssessment|tsvo:usesTourismLocationAssessment|
        tsvo:usesAccessibilityAssessment) ?component .
    ?component (tsvo:appliesMarketStructureRule|tsvo:appliesTourismLocationRule|
        dec:appliesAccessibilityRule) ?rule ; tsvo:usesMeasure ?derived .
    ?rule dec:hasIndicatorDefinition ?definition .
    ?definition dec:hasFeatureId ?feature .
    ?derived tsvo:hasMeasureType/rdfs:seeAlso ?definition .
    OPTIONAL { ?derived tsvo:hasNumericValue ?value }
    OPTIONAL { ?derived tsvo:hasUnit ?unit }
    OPTIONAL { ?derived tsvo:hasCalculationMethod ?method }
    OPTIONAL { ?rule tsvo:hasRuleIdentifier ?ruleId }
    OPTIONAL { ?rule dec:hasRuleVersion ?version }
    OPTIONAL { ?rule tsvo:hasRuleDescription ?description }
    OPTIONAL {
      ?derived prov:wasDerivedFrom ?source .
      ?source tsvo:hasMeasureType ?sourceType ; tsvo:hasNumericValue ?sourceValue ; tsvo:hasUnit ?sourceUnit .
      OPTIONAL { ?source (tsvo:forCountedBusinessCategory|tsvo:forPOIGroup) ?dimension }
    }
  }
}
ORDER BY ?gn ?feature ?ruleId ?source
"""

BUSINESSES = """
SELECT DISTINCT ?gn ?business ?id ?name ?status ?category WHERE {
  GRAPH ?evidence {
    ?business a tsvo:ObservedBusiness ; tsvo:businessLocatedInGNDivision ?gn .
    OPTIONAL { ?business tsvo:hasIdentifier ?id }
    OPTIONAL { ?business rdfs:label ?name }
    OPTIONAL { ?business res:recordedBusinessStatus ?status }
    OPTIONAL { ?business (tsvo:hasBusinessCategory|res:recordedBusinessCategory) ?category }
  }
}
"""

ATTRACTIONS = """
SELECT DISTINCT ?gn ?attraction ?id ?name ?group ?relationship ?primary ?license ?attribution WHERE {
  VALUES ?relationship { tsvo:hasPrimaryGNDivision tsvo:intersectsGNDivision }
  GRAPH ?evidence {
    ?attraction a tsvo:TouristAttraction ; ?relationship ?gn .
    OPTIONAL { ?attraction tsvo:hasIdentifier ?id }
    OPTIONAL { ?attraction rdfs:label ?name }
    OPTIONAL { ?attraction (tsvo:hasPOIGroup|res:recordedPOIGroup) ?group }
    OPTIONAL { ?attraction tsvo:hasPrimaryGNDivision ?primary }
    OPTIONAL { ?attraction res:recordedLicenseCode ?license }
    OPTIONAL { ?attraction res:recordedAttribution ?attribution }
  }
}
"""


def _text(term):
    return str(term) if term is not None else None


def _number(term, convert=float):
    return convert(term) if term is not None else None


def _label(term):
    if isinstance(term, URIRef):
        name = str(term).rsplit("#", 1)[-1].rsplit("/", 1)[-1]
        return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)
    return _text(term)


def _ordered_records(records):
    return sorted(records.values(), key=lambda row: ((row["name"] or "").casefold(), row["iri"]))


def prepare_dashboard(
    path: Path, *, evaluation_id: UUID | None = None, gn_names: dict[str, str] | None = None,
    gn_warnings: dict[str, list[str]] | None = None,
) -> dict:
    """Read the export once and prepare the overview and independent GN responses."""
    dataset = Dataset()
    dataset.parse(path, format="trig")
    metadata = list(dataset.query(EVALUATION, initNs=NAMESPACES))
    if len(metadata) != 1:
        raise ValueError("Expected one evaluation linked to its named snapshot evidence graph.")
    meta = metadata[0]
    if evaluation_id is not None and str(evaluation_id) != str(meta.runId):
        raise ValueError("The export belongs to a different evaluation run.")
    published_id = evaluation_id or uuid5(NAMESPACE_URL, f"{meta.results}|{meta.evaluated}")
    bindings = {"results": meta.results, "evidence": meta.evidence, "run": meta.run}

    def query(statement, **extra_bindings):
        return dataset.query(statement, initNs=NAMESPACES, initBindings=bindings | extra_bindings)

    rows = {}
    details = {}
    categories = set()
    for item in query(DIVISIONS):
        gn_id = str(item.gnId)
        categories.add(item.category)
        row = rows.setdefault(item.gn, {
            "gn_id": gn_id, "gn_name": _text(item.name) or (gn_names or {}).get(gn_id) or gn_id,
            "readiness_status": str(item.status), "reason_codes": [], "affected_inputs": [],
            "warnings": (gn_warnings or {}).get(gn_id, []),
            "score": _number(item.score), "rank": _number(item.rank, int),
        })
        for field, term in (("reason_codes", item.reason), ("affected_inputs", item.affected)):
            value = _text(term)
            if value is not None and value not in row[field]:
                row[field].append(value)
        details.setdefault(item.gn, {
            "evaluation_id": str(published_id), "snapshot_id": str(meta.snapshot), "gn_id": gn_id,
            "explanation": _text(item.explanation), "indicators": [], "businesses": [], "attractions": [],
        })

    if len(categories) != 1 or len({row["gn_id"] for row in rows.values()}) != len(rows):
        raise ValueError("Expected unique GN identifiers and one assessed business category.")
    category = categories.pop()
    indicators = {gn: {} for gn in details}
    for item in query(INDICATORS, category=category):
        if item.gn in details:
            indicator = indicators[item.gn].setdefault((item.feature, item.ruleId), {
                "id": str(item.feature), "value": _number(item.value), "unit": _text(item.unit),
                "method": _text(item.method), "rule_id": _text(item.ruleId),
                "rule_version": _text(item.version), "rule_description": _text(item.description), "sources": [],
            })
            if item.source is not None:
                indicator["sources"].append({
                    "type": str(item.sourceType).removeprefix(TSVO_NS), "value": float(item.sourceValue),
                    "unit": str(item.sourceUnit), "label": _label(item.dimension),
                })
    for gn, items in indicators.items():
        details[gn]["indicators"] = list(items.values())

    businesses = {gn: {} for gn in rows}
    for item in query(BUSINESSES):
        if item.gn not in businesses:
            continue
        record = businesses[item.gn].setdefault(item.business, {
            "iri": str(item.business), "id": _text(item.id), "name": _text(item.name),
            "status": _text(item.status), "categories": set(),
        })
        if item.category is not None:
            record["categories"].add(_label(item.category))

    attractions = {gn: {} for gn in rows}
    for item in query(ATTRACTIONS):
        if item.gn not in attractions:
            continue
        record = attractions[item.gn].setdefault(item.attraction, {
            "iri": str(item.attraction), "id": _text(item.id), "name": _text(item.name),
            "group": _label(item.group), "primary_for_gn": False, "intersects_gn": False,
            "primary_gn_id": rows.get(item.primary, {}).get("gn_id"), "license": _text(item.license),
            "attribution": _text(item.attribution),
        })
        if item.relationship == NAMESPACES["tsvo"].hasPrimaryGNDivision:
            record["primary_for_gn"] = True
        else:
            record["intersects_gn"] = True

    for gn, detail in details.items():
        for record in businesses[gn].values():
            record["categories"] = sorted(record["categories"])
        detail["businesses"] = _ordered_records(businesses[gn])
        detail["attractions"] = _ordered_records(attractions[gn])
        rows[gn]["reason_codes"].sort()
        rows[gn]["affected_inputs"].sort()

    return {
        "evaluation_id": str(published_id), "ds_id": str(meta.dsId), "ds_name": None, "district": None,
        "business_category": _label(category), "snapshot_id": str(meta.snapshot),
        "pipeline_run_id": _text(meta.pipeline), "scenario_id": _text(meta.scenario),
        "scenario_version": _text(meta.scenarioVersion), "rule_set_version": _text(meta.ruleVersion),
        "readiness_policy_version": _text(meta.policyVersion), "evaluated_at": str(meta.evaluated),
        "has_gn_details": True,
        "divisions": sorted(rows.values(), key=lambda row: (
            row["rank"] is None, row["rank"] or 0, row["gn_name"].casefold(), row["gn_id"],
        )),
        "gn_details": {detail["gn_id"]: detail for detail in details.values()},
    }
