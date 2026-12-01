"""Evidence captured during an ontology-guided assessment for RDF export."""
from dataclasses import dataclass
import math

import pandas as pd

from tourism_ssdss.knowledge.contracts import DerivationResult, RuleSet
from tourism_ssdss.mcda.contracts import AggregationResult


@dataclass(frozen=True)
class IndicatorEvidence:
    feature_id: str
    value: float
    sources: tuple[tuple[str, float], ...]
    normalised_value: float | None = None
    effective_weight: float | None = None
    contribution: float | None = None


@dataclass(frozen=True)
class GNAssessmentEvidence:
    gn_id: str
    indicators: tuple[IndicatorEvidence, ...]


@dataclass(frozen=True)
class ComponentAssessmentEvidence:
    rule_set: RuleSet
    assessments: tuple[GNAssessmentEvidence, ...]
    divisions: tuple[tuple[str, str], ...]


def collect_component_evidence(
    rule_set: RuleSet,
    raw: pd.DataFrame,
    divisions: tuple[tuple[str, str], ...],
    derivation: DerivationResult | None,
    aggregation: AggregationResult | None,
) -> ComponentAssessmentEvidence:
    if derivation is None or aggregation is None:
        return ComponentAssessmentEvidence(rule_set, (), divisions)

    scored_ids = aggregation.suitability_scores["gn_id"]
    raw_by_gn = raw[raw["gn_id"].isin(scored_ids)].set_index("gn_id")
    derived_by_gn = derivation.derived_features_df.set_index("gn_id")
    contributions = {
        (row.gn_id, row.feature_id): row
        for row in aggregation.contributions.itertuples(index=False)
    }
    assessments = []
    for gn_id in scored_ids:
        raw_row = raw_by_gn.loc[gn_id]
        derived_row = derived_by_gn.loc[gn_id]
        indicators = []
        for rule in rule_set.component_rules:
            for definition in rule.indicators:
                column = definition.output_column_name
                feature_id = definition.feature_id
                sources = tuple(
                    (key, float(raw_row[key]))
                    for key in derivation.feature_metadata[column]["resolved_source_columns"]
                )
                value = float(derived_row[column])
                if not sources or not math.isfinite(value) or any(
                    not math.isfinite(source) for _, source in sources
                ):
                    raise ValueError(f"Incomplete component evidence for '{feature_id}' on GN '{gn_id}'.")
                contribution = contributions.get((gn_id, feature_id))
                indicators.append(IndicatorEvidence(
                    feature_id, value, sources,
                    None if contribution is None else float(contribution.normalised_value),
                    None if contribution is None else float(contribution.effective_weight),
                    None if contribution is None else float(contribution.weighted_contribution),
                ))
        assessments.append(GNAssessmentEvidence(str(gn_id), tuple(indicators)))
    return ComponentAssessmentEvidence(rule_set, tuple(assessments), divisions)
