# Incremental architecture refactoring

The existing stages, configuration files, calculation formulas, CLI arguments,
CSV layouts, and pickle class locations are retained. No new dependencies are
required.

## Changes

- `FeatureDerivationService` accepts an optional keyword-only `deriver`.
- `EligibilityAndNormalisationService` accepts optional keyword-only
  `gate_engine` and `normalisation_engine` arguments.
- `features.config` parses feature definitions, context fields, and
  normalisation specifications from one document. Services read fresh
  configuration each operation, so edits are not hidden by a cache.
- The normalisation engine shares constant-policy handling, direction handling,
  and benchmark construction across its existing methods. Calculations retain
  source numeric precision before benchmark metadata is converted to floats.
- `FeatureMetadata` documents the existing dictionary representation with a
  `TypedDict`; serialized dataclasses and field layouts remain unchanged.
- Duplicate feature IDs, invalid selectors, duplicate output columns, and
  inconsistent normalisation metadata raise explicit errors rather than
  silently replacing values. These checks intentionally reject malformed inputs
  that previously could proceed.
- `ConfigurationError`, `EligibilityError`, `NormalisationError`, and
  `AggregationError` inherit `ValueError`, preserving existing broad handlers.
  Existing `FeatureDerivationError` and `GateConfigError` imports remain valid.
- Snapshot creation accepts keyword-only `schema_config_path` and
  `dss_config_path`. Defaults retain the original path strings. Assessment
  passes its actual paths so custom configurations receive correct hashes.
- Runners share source bootstrapping, console logging configuration, pickle
  loading/writing, and timestamp generation. Existing filenames are retained.
- `run_assessment()` delegates to `AssessmentService` and still returns a
  `SnapshotManifest`.
- `SuitabilityWorkflow` coordinates existing services and returns intermediate
  results as well as final scores. It can evaluate supplied data, an existing
  snapshot, or a fresh assessment.

## Using the coordinator

The package must be importable, as in the existing notebooks or with `src` on
`PYTHONPATH`.

```python
from tourism_ssdss.data.repository import SnapshotRepository
from tourism_ssdss.features.service import FeatureDerivationService
from tourism_ssdss.features.eligibility_normalisation_service import EligibilityAndNormalisationService
from tourism_ssdss.knowledge.yaml_rule_provider import YAMLRuleProvider
from tourism_ssdss.mcda.service import MCDAService
from tourism_ssdss.mcda.yaml_provider import YamlScenarioProvider
from tourism_ssdss.mcda.weight_resolver import WeightResolver
from tourism_ssdss.mcda.aggregation_engine import WeightedSumAggregationEngine
from tourism_ssdss.utils.paths import CONFIGS_DIR
from tourism_ssdss.workflow import SuitabilityWorkflow

workflow = SuitabilityWorkflow(
    FeatureDerivationService(YAMLRuleProvider()),
    EligibilityAndNormalisationService(),
    MCDAService(
        YamlScenarioProvider(CONFIGS_DIR / "scenarios"),
        WeightResolver(),
        WeightedSumAggregationEngine(),
    ),
)

repository = SnapshotRepository()
snapshot_id = repository.get_latest_snapshot_id()
if snapshot_id is None:
    raise FileNotFoundError("Create a dataset snapshot before evaluating it.")
result = workflow.evaluate_snapshot(
    repository,
    snapshot_id,
    business_category="Accommodation",
    gate_config_file_name="accommodation_gates_v0_1.yaml",
    scenario_id="baseline_equal_weight_v2",
)
scores = result.aggregation_result.suitability_scores
```

To assess fresh data and evaluate it in one call:

```python
assessment, result = workflow.run(
    business_category="Accommodation",
    gate_config_file_name="accommodation_gates_v0_1.yaml",
    scenario_id="baseline_equal_weight_v2",
    pipeline_config_path="path/to/upstream/config/settings.yaml",
    dataset_path="path/to/gn_master_dataset.csv",
)
```

`assessment` exposes the loaded data, the validator's separate DataFrame, the
quality report, and the snapshot manifest. `result` exposes derivation,
eligibility, normalisation, and aggregation results. Processing results are
returned in memory; callers choose which outputs to persist. Assessment retains
the existing snapshot-writing behaviour and mandatory alignment policy.

## Behaviour changes intentionally deferred

The refactoring does not change accessibility direction, snapshot quality-flag
contents, downstream use of pipeline run IDs as snapshot IDs, hardcoded
derivation version metadata, normalisation references, gate support for derived
fields, explicit rule-version lookup, or the demonstration feature runner's
dataset path and fabricated quality report. These need separately reviewed
behaviour corrections.

Failed quality reports still block feature derivation. Assessment itself still
permits saving a failed-quality snapshot. Rank normalisation remains
unimplemented, and weighted-sum aggregation still rejects z-score inputs.

## Verification

Run the existing and added compatibility tests from the project root:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) "src"
.\.venv\Scripts\python.exe -m pytest -q tests
```

The added tests cover configuration reloads and failures, engine injection,
constant-feature policies for both implemented methods, numeric precision,
manual/coordinated workflow equivalence, snapshot provenance, failed-quality
blocking, artifact roundtrips, and direct CLI startup from another directory.
