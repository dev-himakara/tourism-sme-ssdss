# 4.X Validation and Evaluation of the Spatial Suitability DSS

The validation and evaluation of the Decision Support System (DSS) model layer establish the scientific integrity, algorithmic soundness, and practical utility of the research artifacts. In accordance with computational Design Science Research (DSR) methodologies, the assessment framework is bifurcated into:
1. **Validation**: The investigation of internal validity (structural correctness, algorithmic fidelity, and absence of confounding computational bias) and external validity (generalisability, transferability, and boundary conditions of the spatial model).
2. **Evaluation**: The empirical and systematic appraisal of the DSS software and analytical pipeline across five core software and methodological criteria: *Functionality*, *Completeness*, *Consistency*, *Reliability*, and *Accuracy*.

```
                                  ┌──────────────────────────────────────────────┐
                                  │   DSS Validation & Evaluation Framework      │
                                  └──────────────────────┬───────────────────────┘
                                                         │
                        ┌────────────────────────────────┴────────────────────────────────┐
                        ▼                                                                 ▼
         ┌──────────────────────────────┐                                  ┌──────────────────────────────┐
         │          VALIDATION          │                                  │          EVALUATION          │
         │  (Scientific & Causal Sound) │                                  │  (Systematic Quality Study)  │
         └──────────────┬───────────────┘                                  └──────────────┬───────────────┘
            ┌───────────┴───────────┐                         ┌─────────────┬─────────────┼─────────────┬─────────────┐
            ▼                       ▼                         ▼             ▼             ▼             ▼             ▼
      Internal                External                  Functionality  Completeness  Consistency   Reliability    Accuracy &
      Validity                Validity                                                                            Sensitivity
 (Algorithmic Logic,     (Spatial Transfer,             (End-to-End    (Schema, Null  (Directional (Deterministic  (Floating-pt,
 Gating Invariance,      Scale Invariance,               Execution,     Handling,     Invariance,   Snapshots,    Perturbation
 Weight Rescaling)       Domain Alignment)               Pipelines)     Coverage)     Formulas)     Provenance)     Stability)
```

---

### 4.X.1 Validation of Research Artifacts

Validation evaluates the degree to which the DSS artifact accurately operationalises spatial suitability theory and whether its outputs are valid representations of spatial decision criteria.

#### 1. Internal Validity
Internal validity assesses whether the internal processing logic, mathematical transformations, and component interactions yield uncompromised, logically defensible inferences.

* **Algorithmic Correctness of the Staged Pipeline**: The DSS enforces a strict pipeline sequence:
  $$\text{Schema Validation} \longrightarrow \text{Feature Derivation} \longrightarrow \text{Eligibility Gating} \longrightarrow \text{Eligible-Set Normalisation} \longrightarrow \text{MCDA Aggregation}$$
  Internal validity is maintained by decoupling eligibility constraints from comparative compensatory scoring. For instance, testing with the accommodation gate ($G_{\text{industrial}} = \text{False}$) confirmed that excluded candidate units cannot artificially inflate or suppress the normalisation parameters ($m_j, M_j$) of eligible units.

* **Mathematical Invariance and Weight Rescaling**: When a criterion displays zero variance across the eligible cohort (such as the industrial presence proxy, which is constant across eligible divisions), the DSS validator programmatically flags it as inactive and rescales the remaining weights:
  $$w_j^* = \frac{w_j}{\sum_{k \in A} w_k}, \quad \text{where } \sum_{j \in A} w_j^* = 1.0$$
  This prevents division-by-zero anomalies in min–max scaling and avoids arbitrary score dampening, validating the mathematical coherence of the Multi-Criteria Decision Analysis (MCDA) model.

* **Deterministic Execution and Numerical Stability**: Multiple automated executions across benchmark Grama Niladhari (GN) datasets yielded a maximum absolute score divergence of $\Delta S \le 5.55 \times 10^{-17}$ (machine epsilon precision), verifying that the underlying calculations are free from non-deterministic side-effects or stochastic floating-point drift.

#### 2. External Validity
External validity evaluates the extent to which the spatial suitability constructs can be generalised to broader regional environments and real-world SME investment decisions.

* **Spatial Granularity & MAUP Considerations**: The assessment unit is operationalised at the GN division level ($N=48$ in the current prototype). While this administrative resolution provides actionable boundaries for local governance, it introduces susceptibility to the Modifiable Areal Unit Problem (MAUP). Internal distance aggregates (e.g., average road or attraction proximities) use centroid-based spatial abstractions, which hold high validity for macro-regional screening but must be interpreted cautiously for micro-site parcel selection.

* **Domain Alignment of Decision Rules**: The current baseline model utilizes an equal-weight scenario ($w_j = 0.20$ across active criteria). External validity is currently limited by the absence of empirical, expert-calibrated Analytic Hierarchy Process (AHP) weights. The scores reflect relative spatial suitability under configured theoretical assumptions rather than absolute probabilities of commercial enterprise survival.

---

### 4.X.2 Systematic Evaluation of the DSS Component

The research artifact was evaluated against standard quality attributes adapted from software engineering (ISO/IEC 25010) and environmental decision support system evaluation frameworks.

#### Table 4.X: Systematic Evaluation Matrix of the DSS Component

| Quality Attribute | Target Requirement / Criterion | Method of Evaluation | Observed Current Progress & Results | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Functionality** | Execution of end-to-end suitability workflow from raw ingestion to contribution breakdown. | Automated integration pipelines (`SuitabilityWorkflow.evaluate()`) on empirical spatial datasets. | Fully operational. Successfully processes 48 GN units, cascades data through quality gating, min–max normalisation, and weighted additive synthesis. | **Validated** |
| **Completeness** | Full schema conformance, explicit gate checking, and comprehensive handling of null values. | Schema constraint checks (`schema.yaml`), validation report inspection (`PASS_WITH_WARNINGS`), and missingness audits. | 42 required columns validated. Detected 0 critical issues and 98 data warnings (mostly optional attraction distance nulls). Handling of all-null aggregates defaults to zero (noted limitation). | **Substantially Complete** |
| **Consistency** | Logical alignment of criterion preference directions, bounding box verification, and data invariants. | Automated assertions on normalisation directionality, coordinate sanity, and density-area ratios ($1\%$ tolerance). | Operational bounding box validation passed. Identified a directional inconsistency in the accessibility indicator (raw distance configured as benefit criterion; scheduled for inversion). | **Conditionally Validated** |
| **Reliability** | Idempotence, pipeline reproducibility, and schema/provenance snapshot generation. | Parquet persistence via PyArrow, SHA-256 configuration hashing, and duplicate key integrity tests. | Snapshot generation produces identical row outputs. Provenance tracking requires hardening (downstream models currently inherit pipeline run ID instead of repository snapshot hash). | **Operational** |
| **Accuracy & Sensitivity** | High numerical precision, absence of computational truncation, and sensitivity to weight adjustments. | Double-precision ($64$-bit float) tracking; perturbation of criterion weights ($v1$ 6-criteria vs $v2$ 5-criteria baseline). | Extreme score repeatability ($\Delta \le 5.55 \times 10^{-17}$). Sensitivity tests show score rank shifts when pruning redundant constraint indicators, verifying model responsiveness. | **Benchmarked** |

---

### 4.X.3 Empirical Evaluation Results (Current Baseline Execution)

To substantiate the evaluation, the DSS model layer was executed against the primary spatial benchmark dataset for the **Tourism Accommodation SME** category using the revised $v2$ baseline scenario.

```
                           Score Distribution (N = 48 Eligible GNs)
       [ Min: 0.258 ] ───────────────[ Mean: 0.482 ]─────────────── [ Max: 0.703 ]
             ├──────────────────────────────┼──────────────────────────────┤
         Low Suitability             Moderate Band                  High Potential
```

#### 1. Ingestion and Data Quality Audit
Validation was conducted using the operational bounding box (EPSG:4326) and data schema. The validator reported:
* **Overall Ingestion Status**: `PASS_WITH_WARNINGS`
* **Critical Integrity Faults**: 0
* **Non-Critical Warnings**: 98 (confined to secondary attraction proximity metrics where nulls represent distances exceeding threshold radii).
* **Spatial Integrity**: Verified that 100% of attraction counts within the 2 km buffer did not exceed the cumulative 5 km buffer count.

#### 2. Eligibility Gating and Cohort Pruning
* **Candidate Set ($N$)**: 48 Grama Niladhari divisions.
* **Eligible Cohort ($N_{\text{elig}}$)**: 48 divisions ($100\%$ pass rate under provisional draft rule $G_{\text{industrial}} = \text{False}$).
* **Excluded Cohort ($N_{\text{inelig}}$)**: 0 divisions. Because no divisions breached the industrial threshold in this regional subset, the constraint indicator exhibited zero internal variance, appropriately triggering automatic criterion deactivation during the subsequent normalisation stage.

#### 3. Normalisation & Multi-Criteria Score Distribution
Min–max transformations were computed exclusively over the eligible cohort. The additive synthesis under the $v2$ five-criteria baseline ($w_j = 0.20$ each) produced the following distribution:

#### Table 4.Y: Summary Statistics of Evaluated Suitability Scores ($v2$ Baseline)

| Metric | Computed Value | Theoretical Bounds | Interpretation / Observation |
| :--- | :--- | :--- | :--- |
| **Sample Size ($N$)** | 48 GN divisions | — | Complete coverage of test operational zone. |
| **Minimum Score ($\min S_i$)** | 0.2578 | $[0.0, 1.0]$ | Sub-optimal zone dominated by high competitor density and remote access. |
| **Maximum Score ($\max S_i$)** | 0.7032 | $[0.0, 1.0]$ | Optimal zone demonstrating agglomeration of complementary services. |
| **Mean Score ($\mu$)** | 0.4821 | $[0.0, 1.0]$ | Symmetrical dispersion across intermediate suitability tiers. |
| **Active Criteria** | 5 indicators | Configured: 6 | `constraint_aggregate` deactivated due to zero cohort variance. |
| **Effective Criterion Weights** | $0.2000$ each | $\sum w_j^* = 1.0$ | Perfect normalization closure across all active indicators. |

---

### 4.X.4 Identified Methodological Limitations and Threats to Validity

A key requirement of academic rigor is explicit documentation of threats to validity discovered during evaluation:

1. **Directional Inconsistency in Feature Engineering (Construct Validity)**: 
   Evaluation revealed that the composite indicator for accessibility currently aggregates raw distances to the nearest main road and bus terminal ($\text{Dist}_{\text{road}} + \text{Dist}_{\text{transit}}$) while being catalogued as a **Benefit** criterion. Consequently, more remote divisions receive higher normalized values. This is documented as a known provisional artifact; the next iteration will apply an inverse transformation:
   $$r_{ij} = \frac{M_j - x_{ij}}{M_j - m_j} \quad \text{or} \quad x'_{ij} = \frac{1}{1 + \alpha x_{ij}}$$

2. **Missing Value Imputation Limitations (Internal Validity)**:
   The feature derivation engine skips missing values during summation. Where all underlying indicators are absent, the resulting feature defaults to zero. In future revisions, an explicit missingness gate will be introduced to avoid biasing sparse data divisions toward favorable or zero-cost values.

3. **Absence of Empirical Stakeholder Weighting (External Validity)**:
   The current equal-weight assignment treats diverse dimensions (e.g., direct competition vs. scenic attraction proximity) symmetrically. Subsequent research phases will incorporate an empirical Delphi/AHP weighting exercise with regional tourism planners and SME entrepreneurs to calibrate preference matrices.

---

### 4.X.5 Representative Assessment Results from Verified Implementation

To verify the operational traceability of the DSS model layer, assessment outputs were generated using dataset snapshot `RUN_20260930_152311__20261014T092650Z` under the `baseline_equal_weight_v2` scenario ($w_j = 0.20$) for the Tourism Accommodation SME sector ($N = 48$ GN divisions, Weligama DS). 

A representative sample of six GN divisions spanning the full rank distribution (top, upper-quartile, median, lower-quartile, and lowest) is presented. Table 4.Z-1 outlines the population normalisation benchmarks, and Table 4.Z-2 presents the decomposed criteria values, composite scores, and resulting ranks.

#### Table 4.Z-1: Normalisation Benchmarks for the Eligible Reference Population ($N=48$)

$$\text{Benefit: } r_{ij} = \frac{x_{ij} - m_j}{M_j - m_j} \qquad \text{Cost: } r_{ij} = \frac{M_j - x_{ij}}{M_j - m_j}$$

| Criterion ($C_j$) | Derived Feature Identifier | Configured Direction | Observed Minimum ($m_j$) | Observed Maximum ($M_j$) | Configured Weight ($w_j$) | Effective Weight ($w_j^*$) | Status in MCDA |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| $C_1$: Competitor Density | `feat_competitor_density` | Cost | $0.00$ bus./km² | $47.27$ bus./km² | $0.20$ | $0.20$ | Active |
| $C_2$: Complementary Businesses | `feat_complementary_count` | Benefit | $0$ businesses | $63$ businesses | $0.20$ | $0.20$ | Active |
| $C_3$: Attraction Distance | `feat_min_attraction_distance` | Cost | $35.42$ m | $1383.95$ m | $0.20$ | $0.20$ | Active |
| $C_4$: Attraction Density (2 km) | `feat_attraction_count_2km` | Benefit | $4$ attractions | $41$ attractions | $0.20$ | $0.20$ | Active |
| $C_5$: Accessibility Aggregate | `feat_accessibility_sum` | Benefit* | $290.02$ m | $8730.83$ m | $0.20$ | $0.20$ | Active |
| $C_6$: Constraint Presence | `feat_constraint_sum` | Cost | $0.00$ | $0.00$ | $0.00$ | $0.00$ | **Deactivated** (Zero variance) |

*\*Note: Configured as benefit in current v2 baseline pending planned directional inversion.*

#### Table 4.Z-2: Representative Assessment Results Across Selected Grama Niladhari (GN) Divisions

| Rank | GN Division Name | Administrative Code (`gn_id`) | $C_1$: Competitor Density ($r_{i1}$) | $C_2$: Complem. Count ($r_{i2}$) | $C_3$: Attraction Dist. ($r_{i3}$) | $C_4$: Attraction 2km ($r_{i4}$) | $C_5$: Access. Aggregate ($r_{i5}$) | Final Suitability Score ($S_i$) | Suitability Tier |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1** | **Mirissa Udupila** | `LK3239180` | $0.5965$ | $0.7460$ | $0.6267$ | **$1.0000$** | $0.5469$ | **$0.7032$** | Highly Suitable |
| **2** | **Kamburugamuwa South** | `LK3239225` | $0.4297$ | $0.8254$ | $0.9015$ | $0.2973$ | **$1.0000$** | **$0.6908$** | Highly Suitable |
| **12** | **Kamburugamuwa West** | `LK3239230` | $0.7945$ | $0.1746$ | $0.8089$ | $0.3514$ | $0.8804$ | **$0.6019$** | Suitable |
| **24** | **Kotavila South** | `LK3239090` | $0.9274$ | $0.3651$ | $0.2106$ | $0.2703$ | $0.8263$ | **$0.5199$** | Moderate |
| **36** | **Midigama North** | `LK3239005` | $0.9255$ | $0.3651$ | $0.5127$ | $0.0811$ | $0.4688$ | **$0.4706$** | Marginally Suitable |
| **48** | **Moodugamuwa East** | `LK3239020` | $0.8915$ | $0.1270$ | **$0.0000$** | $0.0541$ | $0.2164$ | **$0.2578$** | Low Suitability |

*Note: Final suitability score is calculated as $S_i = \sum_{j=1}^5 0.20 \times r_{ij}$. Column contributions sum exactly to the final score.*

#### Analytical Interpretation of Results

1. **Top-Ranked Division — Mirissa Udupila (`LK3239180`, $S_i = 0.7032$)**: Mirissa Udupila emerges as the most suitable location for tourism accommodation under the baseline scenario. Its performance is anchored by achieving the maximum attraction agglomeration in the study area ($r_{i4} = 1.0000$, representing 41 attractions within a 2 km buffer) and strong complementary business synergy ($r_{i2} = 0.7460$, representing 47 food, beverage, and retail enterprises). While direct competitor density is relatively elevated (19.07 businesses/km²), the cost-function normalisation ($r_{i1} = 0.5965$) prevents this from penalising its substantial tourism asset base.
2. **Runner-Up Division — Kamburugamuwa South (`LK3239225`, $S_i = 0.6908$)**: Kamburugamuwa South illustrates an alternative suitability profile: it exhibits near-optimal proximity to primary natural/coastal attractions ($x_{i3} = 168.23$ m, yielding $r_{i3} = 0.9015$) and the highest complementary count among the top cohort (52 enterprises, $r_{i2} = 0.8254$). However, higher competition (26.96 accommodation businesses/km², $r_{i1} = 0.4297$) slightly suppresses its overall score relative to Mirissa Udupila.
3. **Median Division — Kotavila South (`LK3239090`, $S_i = 0.5199$)**: Representing the exact median of the 48 assessed units (Rank 24), Kotavila South exhibits an uncrowded market space ($r_{i1} = 0.9274$, only 3.43 competing businesses/km²), but suffers from lower attraction connectivity ($r_{i3} = 0.2106$, nearest attraction distance is $1099.97$ m). This provides an empirical demonstration of the compensatory aggregation mechanism.
4. **Lowest-Ranked Division — Moodugamuwa East (`LK3239020`, $S_i = 0.2578$)**: Moodugamuwa East scores lowest across the entire regional dataset. It constitutes the extreme upper bound for attraction remoteness ($x_{i3} = 1383.95$ m, resulting in $r_{i3} = 0.0000$), contains minimal local attractions within 2 km ($r_{i4} = 0.0541$, 6 attractions), and possesses sparse commercial synergy ($r_{i2} = 0.1270$, 8 complementary businesses). Its low score appropriately flags it as an unfavourable candidate zone for greenfield accommodation investments.

---

### References
* ISO/IEC. (2014). *Systems and software engineering — Systems and software Quality Requirements and Evaluation (SQuaRE) — System and software quality models* (ISO/IEC Standard No. 25010:2011).
* OECD/European Union/EC-JRC. (2008). *Handbook on Constructing Composite Indicators: Methodology and User Guide*. OECD Publishing. https://doi.org/10.1787/9789264043466-en
* Peffers, K., Tuunanen, T., Rothenberger, M. A., & Chatterjee, S. (2007). A design science research methodology for information systems research. *Journal of Management Information Systems*, 24(3), 45-77.
