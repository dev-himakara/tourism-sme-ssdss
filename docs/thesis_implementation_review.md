# Implementation review supporting the thesis draft

Reviewed on 1 November 2026 against the local repository. This review concerns the methodology prose; the assessment code and model configurations were not revised.

## Main corrections to the supplied draft

- Replace promises to specify implemented methods later with the actual checks, formulas, eligibility rule, scenario weights, and output interpretation.
- Describe the current scope as an accommodation prototype. Five business categories occur in the input schema, but only accommodation has a configured assessment rule set and gate file.
- State that YAML is the working rule source. `OntologyRuleProvider.resolve_rules()` raises `NotImplementedError`.
- Add the operational-bounds alignment check before fresh assessment. Describe spatial validation as a bounding-box check. Point-in-polygon and polygon-geometry validation are outside the implemented scope.
- Describe duplicate detection, not automatic deduplication. The DS identifier check verifies presence, not membership in an independently loaded parent table.
- Distinguish storing a quality report from storing recalculated quality flags: snapshots contain `load_result.df`, while validation returns a separate flagged dataframe.
- Qualify reproducibility. The derivation stage uses `quality_report.pipeline_run_id` as `snapshot_id`, and this identifier flows to downstream artifacts. Saved manifests also show incomplete configuration provenance.
- Specify accommodation's sole current gate: `industrial_presence_flag equals false`. The configuration marks it as draft and pending validation.
- Specify min–max normalisation across eligible GN divisions, with constant criteria excluded by default.
- Describe the current v2 baseline as weighted-sum aggregation across five indicators at 0.20 each. The older v1 baseline selects six indicators at 1/6 each. The scenario must be identified rather than assuming a universal weight set.
- Explain that inactive selected criteria trigger weight rescaling, while absent selected metadata or missing/non-finite active values trigger errors. Unavailable criteria are not all silently omitted.
- Disclose the accessibility inconsistency: the sum of two raw distances is configured as benefit, so larger distances improve the score.
- Treat skip-null aggregation and all-null sums becoming zero as limitations, not validated imputation.
- Retain the distinction between relative suitability and probability of business success.

## Main implementation evidence

| Concern | Evidence |
| --- | --- |
| Service composition and assessment policy | `src/tourism_ssdss/workflow.py` |
| CSV/Parquet loading and schema casting | `src/tourism_ssdss/data/loader.py`; `configs/data/schema.yaml` |
| Validation and quality statuses | `src/tourism_ssdss/data/validator.py`; `configs/data/validation_rules.yaml` |
| Snapshot contents and manifest | `src/tourism_ssdss/data/repository.py` |
| Feature operations and downstream identifier limitation | `src/tourism_ssdss/features/category_feature_deriver.py` |
| Category-specific sources and draft status | `configs/rules/accommodation_v0_1.yaml` |
| Indicator directions and constant policy | `configs/features/category_indicator_definitions.yaml` |
| Eligibility condition and justification status | `configs/gates/accommodation_gates_v0_1.yaml` |
| Gate execution and failure details | `src/tourism_ssdss/features/eligibility_gate_engine.py` |
| Eligible-only normalisation and formulas | `src/tourism_ssdss/features/normalisation_engine.py` |
| Weight filtering and rescaling | `src/tourism_ssdss/mcda/weight_resolver.py` |
| Score bounds, contributions, and invalid-input handling | `src/tourism_ssdss/mcda/aggregation_engine.py` |
| Five-criterion v2 baseline and provisional rationale | `configs/scenarios/baseline_equal_weight_v2.yaml` |
| Previously documented deferred corrections | `docs/refactoring.md` |

## Execution verification

The existing GN master CSV was loaded, validated, and passed through `SuitabilityWorkflow.evaluate()` using accommodation rules, accommodation gates, and `baseline_equal_weight_v2`. No fresh snapshot was created and no upstream pipeline alignment check was performed in this verification. The saved score CSV was compared by GN identifier with the newly computed scores.

| Check | Result |
| --- | --- |
| Input rows | 48 |
| Quality status | PASS_WITH_WARNINGS |
| Critical issue entries | 0 |
| Warning entries | 98 |
| Eligible GN divisions | 48 |
| Ineligible GN divisions | 0 |
| Score rows | 48 |
| Minimum score | 0.25778091904996947 |
| Maximum score | 0.7032305246139074 |
| Effective weights | Five selected criteria, 0.20 each |
| Constant feature | constraint_aggregate |
| Downstream snapshot identifier | RUN-20260930-152311 (pipeline run identifier) |
| Matched saved score rows | 48 |
| Maximum absolute score difference | 5.551115123125783e-17 |

The saved snapshot manifest `data/snapshots/RUN_20260930_152311__20261014T092650Z/manifest.json` records 48 rows, 42 columns, an unknown schema checksum, null DSS/pipeline configuration hashes, and `pipeline_config_alignment_status: not_checked`. Its presence does not establish that the current default fresh-assessment alignment policy was followed when that historical artifact was created.

The full pytest suite was attempted. The initial run reported 55 passed, three failures, and 55 errors; the reported failures and errors involved Windows access to temporary directories. Retrying with a new workspace-local temporary root also encountered directory access errors, including at session cleanup. The full suite therefore could not be verified in this environment. The successful direct data-processing rerun above is separate evidence and does not imply that the full test suite passed.

## Academic use

The thesis draft distinguishes implemented functionality, provisional modelling assumptions, and remaining work. Its progress figures concern the available dataset and scenario only. They are not evidence of predictive accuracy, expert agreement, legal eligibility, nationwide generalisability, or empirical business outcomes.

The methodological reference was verified against the official OECD publication page: https://www.oecd.org/en/publications/handbook-on-constructing-composite-indicators-methodology-and-user-guide_9789264043466-en.html
