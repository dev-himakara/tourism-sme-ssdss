"""Ontology-based business rule provider reading local OWL/XML artifacts."""
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
import xml.etree.ElementTree as ET
import yaml

from tourism_ssdss.knowledge.contracts import (
    ComponentRule,
    FeatureDefinition,
    RULE_SOURCE_SELECTORS,
    RuleNotFoundError,
    RuleProvider,
    RuleSet,
    RuleValidationError,
)
from tourism_ssdss.utils.paths import CONFIGS_DIR

OWL_NS = "http://www.w3.org/2002/07/owl#"
RDFS_NS = "http://www.w3.org/2000/01/rdf-schema#"
DEFAULT_DECISION_FILENAME = "tsvo-decision-knowledge"
TSVO_NS = "https://www.ruh.ac.lk/ontology/tsvo#"
COMPONENT_PROPERTIES = (
    ("market", "usesMarketStructureRule", f"{TSVO_NS}MarketStructureRule"),
    ("tourism", "usesTourismLocationRule", f"{TSVO_NS}TourismLocationRule"),
    ("accessibility", "usesAccessibilityRule", None),
)


def _tag(local: str) -> str:
    return f"{{{OWL_NS}}}{local}"


def _iri_base(ontology_elem: ET.Element, fallback_path: Path) -> str:
    base = (
        ontology_elem.attrib.get("{http://www.w3.org/XML/1998/namespace}base")
        or ontology_elem.attrib.get("ontologyIRI")
        or fallback_path.as_uri()
    )
    return base.rstrip("#/")


def _resolve_ref(elem: ET.Element, base_iri: str, prefixes: Dict[str, str]) -> str:
    if "IRI" in elem.attrib:
        raw = elem.attrib["IRI"]
        if raw.startswith("#"):
            return f"{base_iri}{raw}"
        if "://" in raw or raw.startswith("urn:"):
            return raw
        return f"{base_iri}#{raw}"
    if "abbreviatedIRI" in elem.attrib:
        abbr = elem.attrib["abbreviatedIRI"]
        if ":" in abbr:
            prefix, local = abbr.split(":", 1)
            if prefix in prefixes:
                return f"{prefixes[prefix]}{local}"
        return abbr
    raise RuleValidationError(f"OWL element <{elem.tag}> is missing IRI or abbreviatedIRI.")


def _local_name(iri: str) -> str:
    if "#" in iri:
        return iri.rsplit("#", 1)[1]
    return iri.rstrip("/").rsplit("/", 1)[-1]


class _ParsedOntologyGraph:
    """In-memory index of assertions merged from a decision ontology and its local imports."""

    def __init__(self, decision_base_iri: str):
        self.decision_base_iri = decision_base_iri
        self.class_assertions: Dict[str, Set[str]] = defaultdict(set)
        self.object_assertions: Dict[Tuple[str, str], List[str]] = defaultdict(list)
        self.data_assertions: Dict[Tuple[str, str], List[str]] = defaultdict(list)
        self.annotation_assertions: Dict[Tuple[str, str], List[str]] = defaultdict(list)

    def d_iri(self, local: str) -> str:
        return f"{self.decision_base_iri}#{local}"


class OntologyRuleProvider(RuleProvider):
    """Resolves category-specific RuleSets from local OWL/XML ontology files."""

    def __init__(
        self,
        ontology_dir: Optional[Path] = None,
        decision_ontology_path: Optional[Path] = None,
        *,
        defaults_path: Optional[Path] = None,
    ):
        self.ontology_dir = Path(ontology_dir) if ontology_dir is not None else (CONFIGS_DIR / "ontology")
        if decision_ontology_path is not None:
            self.decision_ontology_path = Path(decision_ontology_path)
        else:
            default_path = self.ontology_dir / DEFAULT_DECISION_FILENAME
            owl_fallback = self.ontology_dir / f"{DEFAULT_DECISION_FILENAME}.owl"
            self.decision_ontology_path = default_path if default_path.exists() or not owl_fallback.exists() else owl_fallback
        self.defaults_path = defaults_path
        if defaults_path is None and ontology_dir is None and decision_ontology_path is None:
            self.defaults_path = CONFIGS_DIR / "rules" / "ontology_defaults.yaml"

    def resolve_rules(
        self,
        proposed_business_category: str,
        *,
        destination_type: Optional[str] = None,
        rule_set_version: Optional[str] = None,
    ) -> RuleSet:
        graph = self._load_graph()
        rule_class_iri = graph.d_iri("CategoryDecisionRuleSet")

        candidate_iris = [
            subj for subj, classes in graph.class_assertions.items() if rule_class_iri in classes
        ]
        if not candidate_iris:
            raise RuleNotFoundError(
                f"No CategoryDecisionRuleSet individuals found in '{self.decision_ontology_path}'."
            )

        matched: List[Tuple[str, str, Optional[str], bool]] = []
        for rule_iri in candidate_iris:
            cat_targets = graph.object_assertions.get((rule_iri, graph.d_iri("ruleSetForCategory")), [])
            if len(cat_targets) != 1:
                raise RuleValidationError(
                    f"Rule individual '{_local_name(rule_iri)}' must have exactly one ruleSetForCategory assertion."
                )
            cat_key = self._require_dss_key(graph, cat_targets[0], context=_local_name(rule_iri))
            if cat_key.lower() != proposed_business_category.lower():
                continue

            if rule_set_version is not None:
                versions = graph.data_assertions.get((rule_iri, graph.d_iri("hasRuleSetVersion")), [])
                if rule_set_version not in versions:
                    continue

            dest_targets = graph.object_assertions.get((rule_iri, graph.d_iri("ruleSetForDestinationType")), [])
            if destination_type is not None:
                if dest_targets:
                    if not any(self._matches_destination(graph, dt, destination_type) for dt in dest_targets):
                        continue
                    matched.append((rule_iri, cat_key, destination_type, True))
                else:
                    matched.append((rule_iri, cat_key, None, False))
            else:
                if not dest_targets:
                    matched.append((rule_iri, cat_key, None, False))

        if not matched:
            raise RuleNotFoundError(
                f"Could not find ontology rule set for category '{proposed_business_category}'"
                + (f" (version='{rule_set_version}')" if rule_set_version else "")
                + (f" (destination_type='{destination_type}')" if destination_type else "")
            )

        if destination_type is not None:
            specific = [m for m in matched if m[3]]
            if specific:
                matched = specific

        if rule_set_version is None and self.defaults_path is not None and not any(m[3] for m in matched):
            defaults = yaml.safe_load(self.defaults_path.read_text(encoding="utf-8"))
            if not isinstance(defaults, dict):
                raise RuleValidationError("Ontology rule defaults must be a category-to-version mapping.")
            default_version = defaults.get(matched[0][1])
            if default_version is not None:
                matched = [
                    candidate for candidate in matched
                    if default_version in graph.data_assertions.get(
                        (candidate[0], graph.d_iri("hasRuleSetVersion")), []
                    )
                ]
                if not matched:
                    raise RuleValidationError(
                        f"Configured default rule version '{default_version}' does not match "
                        f"'{proposed_business_category}'."
                    )

        if len(matched) > 1:
            names = [_local_name(m[0]) for m in matched]
            raise RuleValidationError(
                f"Ambiguous ontology rule sets for category '{proposed_business_category}': {names}"
            )

        selected_iri, canonical_category, _, _ = matched[0]
        return self._build_rule_set(graph, selected_iri, canonical_category)

    def _load_graph(self) -> _ParsedOntologyGraph:
        if not self.decision_ontology_path.exists():
            raise RuleNotFoundError(f"Decision ontology file not found: {self.decision_ontology_path}")

        iri_index = self._index_local_ontologies()
        decision_root = self._parse_xml(self.decision_ontology_path)
        decision_base = _iri_base(decision_root, self.decision_ontology_path)
        graph = _ParsedOntologyGraph(decision_base)

        visited: Set[Path] = set()
        self._ingest_ontology_tree(self.decision_ontology_path, decision_root, graph, iri_index, visited)
        return graph

    def _index_local_ontologies(self) -> Dict[str, Path]:
        index: Dict[str, Path] = {}
        if not self.ontology_dir.exists():
            return index
        for candidate in sorted(self.ontology_dir.iterdir()):
            if not candidate.is_file():
                continue
            try:
                root = self._parse_xml(candidate)
            except RuleValidationError:
                continue
            for attr in ("ontologyIRI", "versionIRI"):
                iri = root.attrib.get(attr)
                if iri:
                    index[iri] = candidate
        return index

    @staticmethod
    def _parse_xml(path: Path) -> ET.Element:
        try:
            tree = ET.parse(path)
        except ET.ParseError as exc:
            raise RuleValidationError(f"Failed to parse OWL/XML file '{path}': {exc}") from exc
        root = tree.getroot()
        if root.tag != _tag("Ontology"):
            raise RuleValidationError(f"File '{path}' is not an OWL/XML <Ontology> document (got {root.tag}).")
        return root

    def _ingest_ontology_tree(
        self,
        path: Path,
        root: ET.Element,
        graph: _ParsedOntologyGraph,
        iri_index: Dict[str, Path],
        visited: Set[Path],
    ) -> None:
        resolved = path.resolve()
        if resolved in visited:
            return
        visited.add(resolved)

        base_iri = _iri_base(root, path)
        prefixes: Dict[str, str] = {}
        for pref in root.findall(_tag("Prefix")):
            name = pref.attrib.get("name")
            iri = pref.attrib.get("IRI")
            if name is not None and iri is not None:
                prefixes[name] = iri

        for imp in root.findall(_tag("Import")):
            imp_iri = (imp.text or "").strip()
            if not imp_iri:
                continue
            imp_path = iri_index.get(imp_iri)
            if imp_path is None:
                raise RuleValidationError(
                    f"Imported ontology '{imp_iri}' required by '{path.name}' was not found in '{self.ontology_dir}'."
                )
            imp_root = self._parse_xml(imp_path)
            self._ingest_ontology_tree(imp_path, imp_root, graph, iri_index, visited)

        for axiom in root.findall(_tag("ClassAssertion")):
            children = list(axiom)
            if len(children) >= 2 and children[0].tag == _tag("Class") and children[1].tag == _tag("NamedIndividual"):
                cls_iri = _resolve_ref(children[0], base_iri, prefixes)
                ind_iri = _resolve_ref(children[1], base_iri, prefixes)
                graph.class_assertions[ind_iri].add(cls_iri)

        for axiom in root.findall(_tag("ObjectPropertyAssertion")):
            children = list(axiom)
            if len(children) >= 3 and children[0].tag == _tag("ObjectProperty"):
                prop_iri = _resolve_ref(children[0], base_iri, prefixes)
                subj_iri = _resolve_ref(children[1], base_iri, prefixes)
                obj_iri = _resolve_ref(children[2], base_iri, prefixes)
                graph.object_assertions[(subj_iri, prop_iri)].append(obj_iri)

        for axiom in root.findall(_tag("DataPropertyAssertion")):
            children = list(axiom)
            if len(children) >= 3 and children[0].tag == _tag("DataProperty"):
                prop_iri = _resolve_ref(children[0], base_iri, prefixes)
                subj_iri = _resolve_ref(children[1], base_iri, prefixes)
                literal = children[2].text or ""
                graph.data_assertions[(subj_iri, prop_iri)].append(literal)

        for axiom in root.findall(_tag("AnnotationAssertion")):
            children = list(axiom)
            if len(children) >= 3 and children[0].tag == _tag("AnnotationProperty"):
                prop_iri = _resolve_ref(children[0], base_iri, prefixes)
                target_elem = children[1]
                if target_elem.tag not in (_tag("IRI"), _tag("AbbreviatedIRI")):
                    continue
                subj_raw = (target_elem.text or "").strip()
                if target_elem.tag == _tag("IRI"):
                    subj_iri = f"{base_iri}{subj_raw}" if subj_raw.startswith("#") else subj_raw
                else:
                    prefix, local = subj_raw.split(":", 1)
                    subj_iri = f"{prefixes.get(prefix, '')}{local}"
                literal = children[2].text or ""
                graph.annotation_assertions[(subj_iri, prop_iri)].append(literal)

    def _build_rule_set(
        self,
        graph: _ParsedOntologyGraph,
        rule_iri: str,
        canonical_category: str,
    ) -> RuleSet:
        rule_name = _local_name(rule_iri)
        rule_set_id = self._require_single_data(graph, rule_iri, "hasRuleSetId", rule_name)
        version = self._require_single_data(graph, rule_iri, "hasRuleSetVersion", rule_name)
        status = self._require_single_data(graph, rule_iri, "hasRuleSetStatus", rule_name)

        direct_comp = self._resolve_selector_keys(graph, rule_iri, "includesDirectCompetitorCategory", rule_name)
        complementary = self._resolve_selector_keys(graph, rule_iri, "includesComplementaryBusinessCategory", rule_name)
        attractions = self._resolve_selector_keys(graph, rule_iri, "includesRelevantPOIGroup", rule_name)
        accessibility = self._resolve_selector_keys(graph, rule_iri, "includesAccessibilityIndicator", rule_name)
        constraints = self._resolve_selector_keys(graph, rule_iri, "includesConstraintIndicator", rule_name)

        explanation_labels: Dict[str, str] = {}
        for label_iri in graph.object_assertions.get((rule_iri, graph.d_iri("hasRuleExplanationLabel")), []):
            label_name = _local_name(label_iri)
            exp_key = self._require_single_data(graph, label_iri, "hasExplanationKey", label_name)
            exp_text = self._require_single_data(graph, label_iri, "hasExplanationLabelText", label_name)
            if exp_key in explanation_labels:
                raise RuleValidationError(f"Duplicate explanation key '{exp_key}' in rule '{rule_name}'.")
            explanation_labels[exp_key] = exp_text

        source_basis = list(graph.data_assertions.get((rule_iri, graph.d_iri("hasRuleSetSourceBasis")), []))
        eff_from_list = graph.data_assertions.get((rule_iri, graph.d_iri("hasEffectiveFrom")), [])
        eff_to_list = graph.data_assertions.get((rule_iri, graph.d_iri("hasEffectiveTo")), [])

        return RuleSet(
            rule_set_id=rule_set_id,
            version=version,
            status=status,
            proposed_business_category=canonical_category,
            direct_competitor_categories=direct_comp,
            complementary_business_categories=complementary,
            relevant_attraction_groups=attractions,
            applicable_accessibility_indicators=accessibility,
            applicable_constraint_indicators=constraints,
            explanation_labels=explanation_labels,
            source_basis=source_basis,
            provider_type="ontology",
            effective_from=eff_from_list[0] if eff_from_list else None,
            effective_to=eff_to_list[0] if eff_to_list else None,
            rule_set_iri=rule_iri,
            component_rules=self._build_component_rules(graph, rule_iri),
        )

    def _build_component_rules(
        self, graph: _ParsedOntologyGraph, rule_set_iri: str,
    ) -> tuple[ComponentRule, ...]:
        links = [
            graph.object_assertions.get((rule_set_iri, graph.d_iri(prop)), [])
            for _, prop, _ in COMPONENT_PROPERTIES
        ]
        if not any(links):
            return ()
        rules = []
        feature_ids: set[str] = set()
        columns = {"gn_id", "ds_id"}
        for (family, prop, cls), targets in zip(COMPONENT_PROPERTIES, links):
            if len(targets) != 1:
                raise RuleValidationError(f"{rule_set_iri} requires exactly one '{prop}' target.")
            rule_iri = targets[0]
            if (cls or graph.d_iri("AccessibilityRule")) not in graph.class_assertions.get(rule_iri, set()):
                raise RuleValidationError(f"Wrong type for '{prop}' target '{rule_iri}'.")
            version = self._require_data_iri(graph, rule_iri, graph.d_iri("hasRuleVersion"))
            indicators = []
            for iri in graph.object_assertions.get((rule_iri, graph.d_iri("hasIndicatorDefinition")), []):
                if graph.d_iri("DSSIndicator") not in graph.class_assertions.get(iri, set()):
                    raise RuleValidationError(f"'{iri}' must be an asserted DSSIndicator.")
                fields = {
                    name: self._require_data_iri(graph, iri, graph.d_iri(name))
                    for name in (
                        "hasFeatureId", "hasOutputColumn", "hasSourceSelectorKey",
                        "hasSourceMetricKey", "hasAggregationMethod",
                    )
                }
                feature_id = fields["hasFeatureId"]
                column = fields["hasOutputColumn"]
                selector = fields["hasSourceSelectorKey"]
                method = fields["hasAggregationMethod"]
                if feature_id in feature_ids or column in columns:
                    raise RuleValidationError(f"Duplicate feature ID or reserved output column in '{iri}'.")
                if selector not in RULE_SOURCE_SELECTORS or method not in {"sum", "minimum", "mean", "passthrough"}:
                    raise RuleValidationError(f"Unsupported source selector or aggregation method in '{iri}'.")
                feature_ids.add(feature_id)
                columns.add(column)
                indicators.append(FeatureDefinition(
                    feature_id, column, family, True, selector, method,
                    fields["hasSourceMetricKey"], "", version, ontology_iri=iri,
                ))
            if not indicators:
                raise RuleValidationError(f"Component rule '{rule_iri}' has no indicator definitions.")
            rules.append(ComponentRule(
                family, rule_iri,
                self._require_data_iri(graph, rule_iri, f"{TSVO_NS}hasRuleIdentifier"),
                version,
                self._require_data_iri(graph, rule_iri, graph.d_iri("hasRuleStatus")),
                self._require_data_iri(graph, rule_iri, f"{TSVO_NS}hasRuleDescription"),
                tuple(indicators),
            ))
        return tuple(rules)

    @staticmethod
    def _require_data_iri(graph: _ParsedOntologyGraph, subject: str, prop: str) -> str:
        values = graph.data_assertions.get((subject, prop), [])
        if len(values) != 1 or not values[0].strip():
            raise RuleValidationError(f"'{subject}' requires exactly one non-empty '{prop}' value.")
        return values[0].strip()

    @staticmethod
    def _require_single_data(
        graph: _ParsedOntologyGraph,
        subj_iri: str,
        prop_local: str,
        context: str,
    ) -> str:
        values = graph.data_assertions.get((subj_iri, graph.d_iri(prop_local)), [])
        if len(values) != 1:
            raise RuleValidationError(
                f"Individual '{context}' must have exactly one '{prop_local}' value (got {len(values)})."
            )
        return values[0]

    @staticmethod
    def _require_dss_key(graph: _ParsedOntologyGraph, ind_iri: str, *, context: str) -> str:
        keys = graph.annotation_assertions.get((ind_iri, graph.d_iri("hasDSSKey")), [])
        if len(keys) != 1 or not keys[0].strip():
            raise RuleValidationError(
                f"Individual '{_local_name(ind_iri)}' referenced by '{context}' must have a single non-empty hasDSSKey annotation."
            )
        return keys[0].strip()

    def _resolve_selector_keys(
        self,
        graph: _ParsedOntologyGraph,
        rule_iri: str,
        prop_local: str,
        rule_name: str,
    ) -> List[str]:
        targets = graph.object_assertions.get((rule_iri, graph.d_iri(prop_local)), [])
        keys: List[str] = []
        seen: Set[str] = set()
        for target_iri in targets:
            key = self._require_dss_key(graph, target_iri, context=f"{rule_name}.{prop_local}")
            if key in seen:
                raise RuleValidationError(
                    f"Duplicate entries found in '{prop_local}' for rule '{rule_name}': '{key}'."
                )
            seen.add(key)
            keys.append(key)
        return keys

    def _matches_destination(
        self,
        graph: _ParsedOntologyGraph,
        dest_iri: str,
        destination_type: str,
    ) -> bool:
        target = destination_type.strip().lower()
        candidates = set(graph.annotation_assertions.get((dest_iri, graph.d_iri("hasDSSKey")), []))
        candidates.update(graph.annotation_assertions.get((dest_iri, f"{RDFS_NS}label"), []))
        candidates.add(_local_name(dest_iri))
        return any(c.strip().lower() == target for c in candidates)
