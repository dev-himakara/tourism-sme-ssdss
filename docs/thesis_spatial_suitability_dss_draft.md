# 3.6 Design and development of the spatial suitability DSS

The spatial suitability decision support system (DSS) was developed as a modular Python prototype for assessing the relative suitability of Grama Niladhari (GN) divisions for tourism small and medium-sized enterprises (SMEs). It uses a preprocessed GN-level master dataset containing administrative identifiers, business counts and densities, attraction proximity measures, accessibility measures, and contextual attributes. The GN division is the spatial unit of assessment; the model does not evaluate individual land parcels or estimate business success probabilities.

The implementation separates data management, category-specific rule retrieval, feature derivation, eligibility screening, normalisation, and multi-criteria decision analysis (MCDA). These components exchange structured data objects, while YAML configuration files define the data schema, validation rules, category relationships, indicator definitions, eligibility conditions, and scoring scenarios. A reusable workflow coordinator connects the stages, which can be executed through Python services, command-line scripts, and notebooks. The currently configured assessment concerns accommodation as an aggregated SME category. Other business categories occur in the input dataset, but corresponding assessment rule sets and eligibility configurations have not yet been supplied. Category rules are currently retrieved from YAML files; ontology-based rule retrieval remains unimplemented.

For a fresh assessment, the workflow is:

> Spatial configuration alignment → dataset loading → validation and quality reporting → snapshot creation → category-specific feature derivation → eligibility screening → normalisation of eligible GN divisions → weight resolution and MCDA scoring.

## 3.6.1 Dataset loading, validation, and snapshotting

Before a fresh assessment, the assessment service requires the DSS operational bounding-box configuration to match the supplied upstream data-pipeline configuration under the current default policy. This check maintains consistency between the spatial bounds used for data preparation and assessment. Coordinate validation uses an operational bounding box in EPSG:4326; it does not establish whether a point lies within an administrative polygon or whether polygon geometry is valid.

The data loader accepts CSV and Parquet datasets, verifies required columns, applies schema-defined data types, and adds absent optional columns as null values. Validation checks duplicate combinations of pipeline run identifier and GN identifier; missing DS identifiers; positive GN area; non-negative distances, counts, and densities; coordinate bounds; and future collection dates. Additional consistency checks compare business density with business count divided by GN area, using a 1% relative tolerance, and verify that attraction counts within 2 km do not exceed the corresponding counts within 5 km. Duplicate records are reported rather than automatically removed. Missing-value severity depends on the field: optional fields and nearest-attraction distances generate warnings, whereas other required fields normally generate critical issues.

Validation produces a quality report with an overall status of PASS, PASS_WITH_WARNINGS, or FAIL, together with a separate dataframe containing GN-level quality flags. Feature derivation rejects a FAIL report by default. Snapshot creation can nevertheless preserve a failed-quality input for inspection. Each snapshot contains the schema-cast input dataset in Parquet format, a JSON quality report, and a manifest recording identifiers, timestamps, quality status, and available source and configuration provenance. The snapshot currently preserves the loaded dataframe rather than the separate dataframe with recalculated quality flags.

Snapshotting provides a basis for reproducibility, although provenance is not yet complete. Downstream artifacts currently carry the pipeline run identifier in their snapshot identifier field rather than the repository's unique snapshot identifier. Existing saved manifests also contain incomplete configuration hashes and alignment records. A complete, unambiguous link between each score, its exact snapshot, and all processing configurations therefore remains development work.

## 3.6.2 Category-specific feature derivation

The feature-derivation stage transforms preprocessed input attributes into indicators relevant to the proposed SME category. A taxonomy mapping resolves category labels to dataset columns, and the category rule set specifies the direct competitors, complementary businesses, relevant attractions, accessibility variables, and constraints to include. For accommodation, six indicators are currently derived:

| Indicator | Implemented derivation | Unit | Configured direction |
| --- | --- | --- | --- |
| Direct competitor density | Density of existing accommodation businesses | Businesses/km² | Cost |
| Complementary business count | Sum of food and beverage, activity and tour, and retail and handicraft business counts | Businesses | Benefit |
| Relevant attraction distance | Minimum nearest-attraction distance across coastal, nature, and cultural attraction groups | Metres | Cost |
| Relevant attraction count | Sum of coastal, nature, and cultural attraction counts within 2 km | Count | Benefit |
| Accessibility aggregate | Distance to the bus station plus distance to the main road | Metres | Benefit, pending correction |
| Constraint aggregate | Numeric representation of the industrial-presence flag | Binary indicator | Cost |

Feature metadata records the resolved source columns, aggregation operation, rule-set information, and missing-value behaviour. Missing mapped columns cause an error. Numerical aggregation currently skips null values; notably, a sum of entirely missing source values can become zero. This behaviour is an implementation limitation requiring review rather than a justified imputation procedure.

The accessibility indicator contains a methodological inconsistency: it sums distances but is configured as a benefit criterion, so larger distances receive higher normalised values. This direction requires correction, or the raw distances require transformation into an accessibility measure for which larger values are preferable. Current scores should therefore be treated as provisional outputs of the implemented configuration.

## 3.6.3 Eligibility assessment

Eligibility screening is applied before comparative scoring. The configured accommodation rule requires the industrial-presence flag to be false. A GN division that fails this condition is excluded from the normalised dataset and receives no MCDA suitability score. The gate report retains its identity and the failed rule, including the observed value, threshold, comparison operator, and explanatory message.

The separation of eligibility from scoring prevents favourable performance on other indicators from compensating for failure of the configured mandatory condition. However, the industrial-presence exclusion is explicitly a draft rule awaiting literature-based and expert validation. It represents a provisional modelling assumption rather than an established statutory restriction. The gate engine requires referenced fields to be present, but a separate indeterminate classification for incomplete eligibility evidence has not been implemented.

## 3.6.4 Normalisation

The current configuration applies min–max normalisation using only the GN divisions that pass eligibility screening. For indicator value \(x_{ij}\) of GN division \(i\) on criterion \(j\), the normalised value \(r_{ij}\) is:

\[
r_{ij}=\frac{x_{ij}-m_j}{M_j-m_j}\qquad\text{for a benefit criterion},
\]

\[
r_{ij}=\frac{M_j-x_{ij}}{M_j-m_j}\qquad\text{for a cost criterion},
\]

where \(m_j\) and \(M_j\) are the minimum and maximum observed values among eligible GN divisions with available values for criterion \(j\). Non-constant indicators are thereby expressed on a common scale from 0 to 1 according to their configured direction. Benchmark metadata records the bounds, eligible population size, method, and aggregation status. Normalisation stops if no GN division is eligible.

Under the current default policy, a criterion that is constant across eligible GN divisions is marked inactive and excluded from aggregation. In particular, the industrial-presence indicator becomes zero for all eligible divisions under the accommodation rule. Missing values are not generally imputed during normalisation; any missing or non-finite value remaining in an active, positively weighted criterion causes aggregation to stop.

Because the normalisation bounds depend on the eligible dataset, the resulting scores are relative to that reference population and configuration. They should not be interpreted as directly comparable across different datasets or scenarios without examining changes in bounds, eligibility, and weights. These design choices are considered within the broader guidance on normalisation, weighting, and aggregation in the OECD/European Union/EC-JRC (2008) handbook.

## 3.6.5 MCDA scoring and explanation

The implemented MCDA method is a weighted additive model. The current v2 baseline scenario selects five criteria: competitor density, complementary business count, relevant attraction distance, relevant attraction count, and accessibility. Each receives an initial weight of 0.20. The constraint indicator is omitted from this scenario because industrial presence is already handled through eligibility screening. An earlier six-criterion baseline remains available, but the v2 scenario is used for the progress verification reported here.

The weights are a draft methodological baseline, not expert-validated preferences. Equal weights apply to individual indicators rather than thematic groups; consequently, the two attraction indicators together receive 40% of the configured weight when all five selected criteria are active.

Let \(A\) denote the selected criteria that remain active and have positive configured weights. The effective weight and suitability score are calculated as:

\[
w_j^*=\frac{w_j}{\sum_{k\in A}w_k},\qquad
S_i=\sum_{j\in A}w_j^*r_{ij}.
\]

Configured weights must be finite, non-negative, and sum to one within the implemented numerical tolerance. When selected criteria are inactive, the remaining positive weights are rescaled to sum to one. Processing stops if no positively weighted active criterion remains. A criterion missing from normalisation metadata causes an error rather than automatic exclusion, and missing active observations are not handled through GN-specific weight redistribution.

The aggregation engine produces suitability scores on the 0–1 scale and a contribution table showing each active criterion's normalised value, configured weight, effective weight, and weighted contribution. These outputs support inspection of the factors underlying each assessment. Although the normalisation engine also supports z-scores, the weighted-sum engine rejects them because it requires bounded inputs. Higher scores indicate higher relative spatial suitability under the stated provisional configuration; they are not probabilities of business success.

## 3.6.6 Current implementation progress

The main components of the DSS have been developed and connected into a staged assessment workflow. These components load and check the GN-level dataset, save dataset snapshots, derive category-specific indicators, apply eligibility rules, normalise indicators, and calculate suitability scores using weighted-sum aggregation. The system also produces reports and criterion-level contributions to explain the assessments. The current implementation supports the accommodation category, with rules, indicators, and scoring settings defined in configuration files.

The next stage will refine the assessment rules and scoring settings. This includes correcting how accessibility distances affect suitability, reviewing the treatment of missing values, and using literature and expert input to justify category relationships, eligibility conditions, and criterion weights. Further development will improve the links between assessment outputs, dataset snapshots, and processing settings. Ontology-based rule retrieval is also planned. The completed model will then be evaluated to assess the stability of its results and its usefulness for location decisions.

## Reference

OECD/European Union/EC-JRC. (2008). *Handbook on Constructing Composite Indicators: Methodology and User Guide*. OECD Publishing. https://doi.org/10.1787/9789264043466-en
