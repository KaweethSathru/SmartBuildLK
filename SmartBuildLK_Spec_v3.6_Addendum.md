# SmartBuildLK — Specification v3.6 Addendum (Live ML Models, Admin Data Refresh, Evaluation Additions)

> **How to use this file.** This addendum extends `SmartBuildLK_Build_Specification_v3.5.md`. It does **not** replace it.
> Read the v3.5 spec first, then this file. All v3.5 rules still apply (Section 0 rules 1–12, gates, `PROGRESS.md` / `DECISIONS.md` formats).
>
> **Conflicts:** For the topics covered here (Sections A, 24–29 and Steps 15–23), this addendum wins over v3.5.
> For everything else, v3.5 stays binding. Section 28 of this file is binding on names, columns, signatures and numbers for the new parts, in the same way as v3.5 Section 22.
>
> **First action:** add Steps 15–23 to the `PROGRESS.md` table with status `not started`. Then begin at Step 15.
>
> Values marked **[ASSUMPTION]** are defaults; keep them in `src/config.py`. Anything that changes a result must be written in `DECISIONS.md` and flagged "needs user confirmation".

---

## Changelog (v3.5 → v3.6)

| Area | Change |
|---|---|
| ML-3 | Promoted from offline notebook to a **live** component: estimated benchmark scores written into catalogues and shown in the app (Section 24.1) |
| Model A (new) | **Fair Price Model** (hedonic pricing): predicts an expected LKR price per part from its specs; shown in the app; optional soft term in `best_value` (Section 24.2) |
| Model B (new) | **Product Matching Classifier** (entity resolution): links new shop product names to known products and benchmark records during data refresh (Section 24.3) |
| Model C (new) | **Data-driven suitability weights** learned from blind expert ratings, adopted only if they beat the manual weights on held-out ratings (Section 24.4) |
| Admin | **Admin Data Refresh** page and pipeline: upload a new price list, validate, match, review, rebuild, preview the diff, publish, roll back (Section 25) |
| Evaluation | Weight sensitivity, ablation, usability study (SUS), blind expert evaluation, second price snapshot study, reframed ML-4 (Section 26) |
| Engineering | Frontend tests, bundle splitting, mobile layout, deployment, Streamlit role (Section 27) |
| Existing sections | Framing, ML status table, inconsistency fixes, mandatory accuracy audit numbers (Section A) |

---

## A. Amendments to existing v3.5 sections

### A.1 Section 1 — Product summary: framing of the data science components
Replace the paragraph "Data science components (all required unless marked)" with:

> SmartBuildLK is a **prescriptive analytics** system. Descriptive analytics (catalogue and price analysis), predictive models (benchmark-score estimation, fair-price estimation, product matching, learned suitability weights) and prescriptive optimisation (OR-Tools CP-SAT under hard compatibility rules) work together. The final build is chosen by the optimiser, not by an ML model. Hard safety rules (R1–R13) are deterministic and are never replaced by a learned model (see Section 26.6).
>
> **Live ML components (used by the running app):** ML-3 estimated benchmark scores (24.1), Model A fair price (24.2), Model B product matching (24.3, data refresh pipeline), Model C learned suitability weights (24.4, only if adopted).
> **Research components (notebooks only):** K-Means tier comparison (7.1), DL-1 MLP comparison (7.3), ML-4 compatibility classifier demonstration (26.6).

### A.2 Section 7 — ML status table
Replace the table at the top of Section 7 with:

| Module | Status | Used by the live app | Purpose |
|---|---|---|---|
| ML-1/ML-2 tiers (percentile bands) | Core | Yes (labels and percentiles) | CPU and GPU tiers within the shop market reference set |
| K-Means tier comparison | Research | No | Evaluated alternative to percentile bands |
| ML-3 benchmark-score regression | **Core (live)** | Yes, through catalogue columns | Estimate missing `cpu_mt` (and `gpu_compute` if its gate passes) |
| DL-1 MLP | Research | No | Compared with ML-3 |
| **Model A — Fair Price** | **Core (live)** | Yes, through catalogue columns | Expected LKR price per part from specs |
| **Model B — Matching Classifier** | **Core (live, pipeline)** | Yes, in the admin refresh pipeline | Link new shop names to known products and benchmark records |
| **Model C — Learned weights** | **Core if adopted** | Yes, through `models/learned_use_weights.json` when `WEIGHT_SOURCE = "learned"` | Data-driven `USE_PROFILES` weights |
| ML-4 compatibility classifier | Research (demonstration) | No | Shows why hard rules must stay deterministic (26.6) |
| ML-4 budget-share model (7.4) | Optional, unchanged | Only if built | Budget split per use |

### A.3 Inconsistency fixes
- Section 17 Step 7: "`rules.py` (R1–R10, pure functions)" → "R1–R13". "every rule R1–R10" → "every rule R1–R13".
- Section 16 Optimiser row and Checkpoint wording: build styles are **two** (`best_performance`, `best_value`); remove every remaining mention of three styles and `upgrade_friendly`.
- Section 3.4 and Section 14 availability tags: use `config.shop_display_name(...)` in both places, i.e. the tag text is `[Both Shops]`, `[<display name A> only]`, `[<display name B> only]`. Section 3.4 examples that say `[Shop A only]` are examples only.

### A.4 Section 5.7 — Mandatory audit numbers
Add these rows to the acceptance table. Their real numbers must appear in `PROGRESS.md` (Step 22).

| Check | Method | Target |
|---|---|---|
| Matching accuracy (audit) | Random sample of `MATCH_AUDIT_SAMPLE_N = 60` matched products (seed `RANDOM_SEED`), each re-checked by hand against the source record; stratified by slot | ≥95% correct; report the exact % and list every error |
| Manual-entry accuracy (audit) | Random `MANUAL_ENTRY_AUDIT_FRACTION = 0.20` of manual-entry rows re-checked against the cited `source_url` by a second person (or a second pass on another day) | Report the error rate per field; fix every error found; re-run Steps 3–5 after fixes |
| Name-hint spot check | ≥10 motherboards whose form factor came from `derived_name_hint` (if any remain) checked against maker pages | 0 errors, otherwise treat all name hints as manual entries (23.3) |

---

## 24. Live ML models

All four models follow the same rules:

1. **Training and inference run offline** (in `src/` modules called by the refresh pipeline or by CLI commands). Their outputs are written to CSV/JSON files.
2. `app/app.py`, `api/` and `frontend/` **only read those files**. They never import `sklearn`, `scipy`, `ml3_regression`, `ml3_apply`, `price_model`, `match_model` or `weight_learning`. The existing AST purity tests must keep passing and must be extended to the new module names.
3. **Every model has an acceptance gate.** If the gate fails, the model's output is not used and the app behaves exactly as in v3.5 (Section 0 rule 6). The gate result is saved in `models/<model>_metrics.json` and shown in the Data coverage tab.
4. **Deterministic:** every model uses `random_state = RANDOM_SEED`; CV folds are fixed.
5. **No leakage:** no target-derived feature; grouped CV wherever several rows share one underlying model (Section 24.2.5).
6. **Missing values:** a model may impute **inside its own pipeline** (median + missing-indicator column) for prediction only. Imputed values are **never** written back into catalogue spec columns. Critical rule fields stay `None` when unknown (v3.5 Section 0 rule 3).
7. **Artifacts** are saved as `models/<model>_<snapshot_id>.joblib` plus `models/<model>_<snapshot_id>_metrics.json` (snapshot ids: Section 25.3).

---

### 24.1 ML-3 Integration — live estimated benchmark scores

#### 24.1.1 Problem
Some shop CPUs have no Blender `cpu_mt` score (6 in the supplied lists: Ryzen 5 3400G, Ryzen 5 8400F, Ryzen 5 8500G, Ryzen 5 PRO 8600G, Ryzen 5 5600GT, Core i3-14100). Today they are excluded from every request that needs `cpu_mt`. ML-3 (Step 6, GO for `cpu_mt`) can estimate these scores. v3.5 Section 8.1 already allows a validated estimate as the first fallback.

#### 24.1.2 Scope
- Metrics: every metric whose Step 6 go/no-go is GO. Today that is `cpu_mt`. Run the same code for `gpu_compute`; apply its estimates only if its gate (24.1.5) passes. `cpu_gaming` and `gpu_gaming` are **not** estimated (no training-size check was done for them).
- Only parts that are stocked by a shop, are missing the metric score, and have **every** model feature verified.
- **A measured, modelled or proxy score is never overwritten by an estimate.**

#### 24.1.3 Features for the shop parts
- Use exactly the feature list of the trained ML-3 model (`ml3_regression.FEATURES[metric]`; record it in `models/ml3_<metric>_<snapshot_id>_metrics.json`).
- Take each feature from the catalogue if present. Otherwise take it from a new manual-entry template `data/manual_entry/05_ml3_features_manual_entry.csv` (columns: `product_id`, `shop`, `shop_product_name`, `metric`, one column per feature, `source_url`, `date_verified`). The template is generated for every part that needs an estimate and lacks a feature.
- If any feature is still missing → **no estimate**. The part stays excluded for that metric, and the Data coverage tab names the missing feature.

#### 24.1.4 Model selection (by generalisation to new parts)
The parts that need estimates are mostly new generations, so the model is chosen on the **newest-generation split**, not on the random split.
1. Candidates: `linear` (baseline), `random_forest`, `ensemble_mean` (mean of linear and random forest predictions).
2. For each candidate compute on the newest-generation held-out set (`release_year >= ML3_NEWGEN_YEAR`, default 2024, the Step 6 split): R², MAE, MAPE. Also compute them on the random split.
3. Choose the candidate with the **lowest newest-gen MAPE**. Ties within 1 percentage point → choose the simpler (`linear` < `ensemble_mean` < `random_forest`).
4. Refit the chosen candidate on **all** wider-dataset rows before predicting the shop parts.

Step 6 reported newest-gen R² = 0.7155 for linear and 0.6502 for random forest. Expect `linear` or `ensemble_mean` to win, and report the actual numbers.

#### 24.1.5 Acceptance gate (per metric)
The estimates are applied only if all hold:
- newest-gen R² ≥ `ML3_MIN_NEWGEN_R2` (0.60) **[ASSUMPTION]**;
- newest-gen MAPE ≤ `ML3_MAX_NEWGEN_MAPE` (25.0 %) **[ASSUMPTION]**;
- the chosen model beats the "predict the training median" baseline on newest-gen MAE.

If the gate fails: write no estimates, record why, keep v3.5 behaviour (proxy, then exclusion).

#### 24.1.6 Prediction interval (split-conformal)
1. Fit the chosen model on the newest-gen **training** part. Compute absolute residuals on the newest-gen **held-out** part (the calibration set).
2. `q = quantile(abs_residuals, ML3_INTERVAL_COVERAGE)` with `ML3_INTERVAL_COVERAGE = 0.80` **[ASSUMPTION]** (use the finite-sample conformal quantile: rank `ceil((n+1)·0.80)`).
3. For each shop part: `est_low = max(0, estimate − q)`, `est_high = estimate + q`.
4. Report the empirical coverage of the interval with a bootstrap over the calibration set in the notebook.

#### 24.1.7 Writing estimates into the catalogues
For each estimated part and metric, write into the catalogue:
- `<metric>_score` = estimate (rounded to 1 decimal),
- `<metric>_type` = `estimated`,
- `<metric>_key` = `est:<normalised product name>` (an estimated part has its own benchmark key; two products estimated from identical features share one key),
- new columns `<metric>_est_low`, `<metric>_est_high`, `<metric>_est_model` (e.g. `linear`), `<metric>_est_snapshot` (snapshot id).

Columns of non-estimated rows stay empty.

#### 24.1.8 Market reference set and percentiles
- If the gate passed **and** `ML3_ESTIMATES_IN_REFERENCE_SET = True` (default) **[ASSUMPTION]**, estimated parts join the market reference set (v3.5 7.2 allows this when the error is acceptable), with `benchmark_type = estimated`.
- Pipeline order (also used by the admin refresh, Section 25): `matching → ml3_apply → reference_set → tiers → price_model`.
- Percentiles and tiers are recomputed after the estimates are added. A measured part's percentile may change; this is expected and is reported (count of parts whose tier changed).

#### 24.1.9 Fallback order (v3.5 Section 8.1, unchanged in meaning)
1. Validated ML-3 estimate (`estimated`).
2. `cpu_mt` proxy (`proxy`) only for parts with no estimate.
3. Excluded for requests that need the metric.

#### 24.1.10 App, API and explanations
- `scoring.is_eligible` already accepts `estimated`; no change needed beyond reading the new columns.
- UI (React and Streamlit): next to the score show a badge **"Estimated by ML"** and the range, e.g. `cpu_mt 912 (est. 840–985)`. The tooltip says: "This processor has no published render benchmark. The score was estimated by a regression model trained on N processors; 80% of similar estimates fall inside this range."
- `explain.explain(rec)` adds, for every estimated part in the build: "The [CPU] has no published multi-core render score, so we estimated it at [score] (likely range [low]–[high]) with a [model] model trained on [n] processors."
- Data coverage tab: per shop and metric, count of `measured`, `modelled`, `estimated`, `proxy`, `missing`.
- API: the part DTO gets optional fields `est_low`, `est_high`, `est_model` per metric (serializer reads catalogue columns; no ML import).

#### 24.1.11 Files and functions
- New module `src/ml3_apply.py` (may import `ml3_regression`; never imported by app or api).
- New CLI: `python -m src.ml3_apply --metric cpu_mt --snapshot <id>`.
- `src/models.py`: extend `Metric` with optional fields `est_low: Optional[float] = None`, `est_high: Optional[float] = None`, `est_model: Optional[str] = None` (defaults keep all existing code valid).
- `src/data_loader.py`: read the new columns into `Metric`.

#### 24.1.12 Tests (`tests/test_ml3_apply.py`)
- Model selection picks the lowest newest-gen MAPE; tie rule works on a fixture.
- Gate failure writes nothing and leaves catalogues byte-identical.
- A measured score is never overwritten.
- A part missing one feature gets no estimate and appears in the coverage output.
- Interval: `est_low ≤ score ≤ est_high`; `est_low ≥ 0`.
- After apply on the real catalogues: the 6 CPUs are eligible for a programming request (if the gate passes) and carry `type = estimated`.
- The property harness (v3.5 22.8) still shows zero violations.
- AST: `app/app.py` and `api/*.py` do not import `ml3_apply` or `ml3_regression`.

---

### 24.2 Model A — Fair Price Model (hedonic pricing)

#### 24.2.1 Problem
A first-time builder cannot tell whether a part's price is reasonable for what it offers. Model A predicts the **expected LKR price of a part from its specifications**, learned from the two shops' own listings. The app shows whether each listed price is below, within or above the expected range.

This differs from `analytics.compute_value_frontier` (performance per rupee within CPUs or GPUs only): Model A covers **every slot** and uses all relevant specs, not only one benchmark score. Keep both.

#### 24.2.2 Training data
1. Start from both shop catalogues of the active snapshot.
2. Build **one row per unified product** (normalised product name, `prices.normalize_product_name`). This avoids counting the same product twice.
3. Target: `y = ln(mean price across the shops that list it)`. The shop is **not** a feature.
4. Exclude rows whose price is flagged as abnormal in data prep (v3.5 5.2 flag) **only from training**; they still receive a prediction.
5. Train one model **per slot** (`cpu`, `cooler`, `motherboard`, `ram`, `ssd`, `hdd`, `gpu`, `psu`, `case`). A slot with fewer than `PRICE_MODEL_MIN_ROWS = 20` **[ASSUMPTION]** rows is skipped (no fair price for that slot; reason recorded).

#### 24.2.3 Features per slot
Use only verified catalogue columns plus explicit name tokens parsed with tested regexes (`spec_source = parsed_name`). Never use price-derived features.

| Slot | Numeric features | Categorical features (one-hot) | Parsed name tokens (boolean) |
|---|---|---|---|
| cpu | `cores`, `threads`, `boost_clock_ghz`, `cache_mb`, `processor_power_w`, `cpu_gaming_score`, `cpu_mt_score`, `release_year` | `socket`, `brand`, `integrated_graphics` | `x3d`, `unlocked` (X/XT/K/KF/KS) |
| gpu | `gpu_gaming_score`, `gpu_compute_score`, `vram_gb`, `board_power_w`, `length_mm` | `brand` | `oc`, `rgb`, `white` |
| motherboard | `board_class` | `socket`, `chipset`, `memory_type`, `form_factor`, `brand` | `wifi` |
| ram | `capacity_gb`, `speed_mhz`, `module_count` | `ddr_generation`, `brand` | `rgb` |
| ssd | `capacity_gb` | `storage_type`, `brand` | — |
| hdd | `capacity_gb` | `brand` | `surveillance` (SkyHawk/Purple) |
| psu | `rated_wattage_w` | `brand` | `gold`, `bronze`, `platinum`, `modular` |
| case | `case_class`, `max_gpu_length_mm`, `max_cooler_height_mm` | `brand` | `glass`, `argb` |
| cooler | `supported_power_w`, `cooler_height_mm` | `brand` | `dual_tower`, `argb` |

- Brands with fewer than 3 rows in a slot are grouped into `other`.
- A parsed token that matches nothing in a slot is dropped from that slot's model.
- Write the final feature list per slot in the metrics JSON.

#### 24.2.4 Candidate models
1. `median_baseline`: predict the slot's median log price (reference only).
2. `ridge`: `Ridge(alpha)` on standardised numeric + one-hot features, alpha chosen by inner CV from `(0.1, 1, 10, 100)`.
3. `random_forest`: `RandomForestRegressor(n_estimators=500, min_samples_leaf=2)`.
4. `hist_gb`: `HistGradientBoostingRegressor(max_depth=3, learning_rate=0.05, max_iter=300, l2_regularization=1.0)` (native missing-value support).

No new dependency is needed (all in scikit-learn).

#### 24.2.5 Validation (grouped, repeated)
- **Groups:** for `cpu` the `cpu_mt_key` (fallback `cpu_gaming_key`); for `gpu` the `gpu_gaming_key` (the chip). Products sharing a chip must never be split across train and test. For other slots each unified product is its own group.
- `GroupKFold(n_splits=5)` repeated `PRICE_MODEL_CV_REPEATS = 5` times with shuffled group order (seeds `RANDOM_SEED + r`).
- Metrics on the LKR scale (after `exp`): MAE (LKR), MAPE (%), median APE (%), and R² on the log scale. Report mean ± SD over repeats.
- Choose the candidate with the lowest mean MAPE; ties within 1 point → simpler (`ridge` < `random_forest` < `hist_gb`).

#### 24.2.6 Acceptance gate (per slot)
Fair prices are published for a slot only if:
- chosen model MAPE ≤ `PRICE_MODEL_MAX_MAPE` (15.0 %) **[ASSUMPTION]**, **and**
- chosen model MAE is at least `PRICE_MODEL_MIN_GAIN_PCT` (20 %) **[ASSUMPTION]** lower than `median_baseline` MAE.

Slots that fail show no fair price; the UI says "Not enough data to estimate a fair price for this part type." Report which slots passed. A failing GPU slot is an acceptable, honest result.

#### 24.2.7 Fair price output (out-of-fold, never in-sample)
A part's fair price must come from a model that **did not see that part**:
1. For each repeat, keep the out-of-fold (OOF) prediction of every product; `fair_log = mean OOF prediction over repeats`.
2. `fair_price_lkr = round(exp(fair_log) / 500) × 500` (whole LKR, rounded to LKR 500).
3. Interval: from the slot's OOF log residuals `r = y − fair_log`, take the `PRICE_MODEL_INTERVAL_COVERAGE = 0.80` **[ASSUMPTION]** quantile of `abs(r)` (call it `q`). Then `fair_price_low_lkr = round(exp(fair_log − q))` and `fair_price_high_lkr = round(exp(fair_log + q))`.
4. Per shop row: `price_gap_pct = round(100 × (price_lkr − fair_price_lkr) / fair_price_lkr, 1)`.
5. `price_label`:
   - `good_deal` if `price_lkr < fair_price_low_lkr`,
   - `overpriced` if `price_lkr > fair_price_high_lkr`,
   - otherwise `fair`.
6. `price_model_id` = `<slot>:<model>:<snapshot_id>`.

For new products added in a later snapshot, the same procedure runs on the new snapshot (the model is retrained, Section 25), so OOF predictions still apply.

#### 24.2.8 Use in the optimiser (optional, off by default)
- Config `FAIR_PRICE_IN_OPTIMIZER = False` **[ASSUMPTION, needs user confirmation]**.
- When `True`, and only in `best_value`, add a per-part secondary term `− FAIR_PRICE_PENALTY_BEST_VALUE × x[part]` for every part with `price_label == "overpriced"` (default 10 per 1000 suitability units, scaled like the other `best_value` secondary terms, v3.5 DECISIONS Step 9). `best_performance` never uses it.
- It is a soft term only: it never breaks a hard rule, the budget or the storage mode.
- Its effect is measured in the ablation study (26.2). Turn it on only if the ablation shows no loss of suitability beyond `0.01` on average.

#### 24.2.9 App, API and explanations
- **Build list and Manual Build cards:** a small chip next to the price: `Good deal` (emerald), `Fair price` (slate), `Above expected` (amber), plus a tooltip: "Expected price for these specs at these two shops: LKR [low]–[high]."
- **Charts tab:** new chart "Price vs expected price" per slot (scatter of `price_lkr` vs `fair_price_lkr` with the y = x line and the interval band, n shown).
- **Explanations:** "The [part] costs LKR [price], which is [gap]% [below/above] the expected price for its specs (LKR [low]–[high])." Only for parts whose slot passed the gate.
- **Mandatory disclaimer** wherever a fair price is shown: "Expected prices are estimated from these two shops' own listings on [date]; they are not market prices."
- API: part DTO gets `fair_price_lkr`, `fair_price_low_lkr`, `fair_price_high_lkr`, `price_gap_pct`, `price_label` (read from catalogue).

#### 24.2.10 Files and functions
- New module `src/price_model.py`; CLI `python -m src.price_model --snapshot <id>`.
- Notebook `notebooks/08_fair_price_model.ipynb`: data per slot, feature lists, CV table per candidate, gate results, predicted-vs-actual plots, residual plots, top over/under-priced parts, interval coverage.
- `src/models.py`: new frozen dataclass `FairPrice` (fields: `fair_price_lkr: int`, `low_lkr: int`, `high_lkr: int`, `gap_pct: float`, `label: Literal["good_deal","fair","overpriced"]`, `model_id: str`) and new optional field `Part.fair_price: Optional[FairPrice] = None`.

#### 24.2.11 Tests (`tests/test_price_model.py`)
- One row per unified product; shop is not a feature; no price-derived feature.
- GroupKFold never splits a chip across train/test (assert on fold indices).
- Fair price for every product comes from OOF predictions (fixture: a product with an extreme price does not pull its own fair price).
- Gate failure → no fair-price columns written for that slot.
- Labels follow the interval rule; `fair_price_lkr` is an integer multiple of 500.
- With `FAIR_PRICE_IN_OPTIMIZER = False` every optimiser output is identical to v3.5 (byte-identical builds on the property harness requests).
- With it `True`, the property harness still shows zero violations.

---

### 24.3 Model B — Product Matching Classifier (entity resolution)

#### 24.3.1 Problem
When a new price list arrives (Section 25), each shop product name must be linked to:
- **Task B1 (snapshot linking):** a known product of the previous snapshot, so verified specs carry over; or
- **Task B2 (benchmark linking):** for CPUs and GPUs, a benchmark record (`benchmark_key`) in FPSHQ / Blender.

Today this uses a RapidFuzz score plus full manual review. Model B predicts `P(match)` for a (query name, candidate record) pair, so confident matches can be accepted automatically and the review effort goes to uncertain ones.

#### 24.3.2 Candidate generation (blocking)
For each query product:
1. Candidates must have the same `slot` (B1) or the same category (B2).
2. Same brand, if both have a brand (GPU board makers vs chip names: for B2 GPUs, skip the brand block).
3. Keep the top `MATCH_CANDIDATES_K = 10` **[ASSUMPTION]** candidates by RapidFuzz `token_set_ratio` on normalised names.

#### 24.3.3 Labelled data
- **Positives:** every verified link that exists today: (a) the 269 same-name pairs across the two shops (B1 stand-in); (b) every accepted row of `data/interim/match_review_sheet.csv`; (c) every catalogue CPU/GPU with a verified benchmark key (B2).
- **Negatives:** the other top-K candidates of the same query (hard negatives), plus up to 5 random same-slot records per query (easy negatives).
- **Synthetic variant negatives:** for each positive, create look-alike negatives by changing one critical token (e.g. `8GB` → `16GB`, `RTX 5060` → `RTX 5060 Ti`, `7600X` → `7600X3D`, `650W` → `750W`) only when such a real record exists in the candidate pool.
- Save as `data/interim/match_training_pairs.csv` (columns: `task`, `query_id`, `query_name`, `candidate_id`, `candidate_name`, `label`, `label_source`).

#### 24.3.4 Features per pair
| Group | Features |
|---|---|
| String similarity | RapidFuzz `ratio`, `partial_ratio`, `token_sort_ratio`, `token_set_ratio`, `WRatio`; Jaro-Winkler (`rapidfuzz.distance.JaroWinkler`) |
| Model-number tokens | Alphanumeric tokens containing a digit (e.g. `7600X3D`, `B650M`, `RTX5060`): exact-overlap count, Jaccard, "longest model token equal" (bool) |
| Critical numeric tokens | Parsed capacity GB, VRAM GB, wattage W, RAM speed MHz: `equal`, `conflict` (both present and different), `missing` |
| Suffix tokens | `Ti`, `SUPER`, `X3D`, `X`, `XT`, `K`, `KF`, `F`, `G`, `GT`: `equal` / `conflict` |
| Other | Brand equal (bool), length difference in tokens, slot (one-hot), task (B1/B2) |

#### 24.3.5 Hard veto (before the model)
If any **critical numeric token** or **suffix token** conflicts, the pair can never be auto-accepted, whatever the model says. It can still go to review.

#### 24.3.6 Candidate models and validation
1. `fuzzy_threshold` baseline: `token_set_ratio ≥ t`, `t` tuned on training folds.
2. `logistic`: `LogisticRegression(C chosen by inner CV, class_weight="balanced")` on standardised features.
3. `hist_gb`: `HistGradientBoostingClassifier(max_depth=4, learning_rate=0.05, max_iter=300)`.
- `GroupKFold(n_splits=5)` grouped by `query_id` (all candidates of one query stay together).
- Metrics: precision, recall, F1 at the chosen thresholds, PR-AUC, **top-1 accuracy per query** (is the highest-probability candidate the correct one), and false-auto-accept count.
- **Temporal check:** when the second price snapshot exists (26.5), evaluate the chosen model on the new snapshot's B1 links without retraining and report the same metrics.

#### 24.3.7 Thresholds and decisions
- `MATCH_TARGET_PRECISION = 0.98` **[ASSUMPTION]**.
- `MATCH_AUTO_ACCEPT_P`: the lowest probability threshold whose CV precision ≥ `MATCH_TARGET_PRECISION` (computed from OOF predictions; saved in the metrics JSON).
- `MATCH_REJECT_P = 0.20` **[ASSUMPTION]**.
- Decision per query, using its top candidate:
  - **auto_accept** if `p ≥ MATCH_AUTO_ACCEPT_P` **and** no hard veto **and** the top candidate's `p` exceeds the second candidate's by ≥ `MATCH_MARGIN_P = 0.20` **[ASSUMPTION]**;
  - **reject** (treated as a new product) if every candidate has `p < MATCH_REJECT_P`;
  - **review** otherwise.
- If no threshold reaches the target precision, auto-accept is **disabled** and every query goes to review (record why).

#### 24.3.8 What an accepted match does
- **B1:** the new row inherits the verified spec columns of the matched known product (`match_method = "ml_classifier"`, `match_confidence = round(100·p)`, `spec_source` unchanged from the known product). Price, price date and shop come from the new list.
- **B2:** the CPU/GPU gets the matched `benchmark_key` and score.
- **Critical spec values are never created by Model B**; they only carry over from records that were already verified. A rejected or new product goes to the manual-entry queue (Section 25.6).

#### 24.3.9 Files and functions
- New module `src/match_model.py`; CLI `python -m src.match_model --train --snapshot <id>` and `--predict`.
- `src/matching.py`: the existing RapidFuzz candidate code is reused for blocking; add a `match_with_model(...)` path used by the refresh pipeline.
- Notebook `notebooks/09_matching_classifier.ipynb`: label counts, feature distributions, CV results per candidate, PR curve, chosen thresholds, error analysis of every false positive.

#### 24.3.10 Tests (`tests/test_match_model.py`)
- GroupKFold keeps each `query_id` in one fold.
- Hard veto: `RTX 5060 Ti 8GB` vs `RTX 5060 Ti 16GB` is never auto-accepted.
- Threshold selection reaches ≥ target precision on OOF predictions, or disables auto-accept.
- Auto-accepted B1 rows copy only verified spec columns; price and date come from the new list.
- The CLI is deterministic (two runs, identical outputs).

---

### 24.4 Model C — Data-driven suitability weights

#### 24.4.1 Problem
The per-use weights (`wCPU`, `wGPU`, `wRAM`, `wStorage`, v3.5 Section 8.2) are assumptions. Model C learns them from **blind expert ratings** of builds and adopts them only if they predict held-out expert judgement better than the manual weights.

#### 24.4.2 Expert rating data collection
- **Raters:** at least `WEIGHT_MIN_RATERS = 3` (target 5) people with real PC-building experience (shop technicians, experienced builders). Record only an anonymous `rater_id` and years of experience (Section 19 consent rules apply).
- **Scenarios:** 6 uses × 3 budgets (low, mid, high, chosen from each use's budget list: about 1.2×, 2×, 3.5× the minimum feasible price) = **18 scenarios**; Gaming scenarios fixed at 1440p, storage `ssd_only`.
- **Builds per scenario: 5**, all compatible (zero rule `fail`/`unverified`) and within budget:
  1. optimiser `best_performance` (manual weights),
  2. optimiser `best_value`,
  3. optimiser `best_performance` with CPU-heavy perturbed weights,
  4. optimiser `best_performance` with GPU/RAM-heavy perturbed weights,
  5. a random compatible build (from the Step 13 random-sampling baseline).

  Perturbed weights give the variety the regression needs. Perturbation: move 0.15 from one weight to another, clip at 0, renormalise.
- **Total:** 90 builds; each rater rates all 90 (about 60–90 minutes; allow two sessions).
- **Blinding:** raters see only the part list, prices and total, never the method. Order is randomised per rater (seeded).
- **Question:** "For a beginner who wants **[use]** with a budget of **LKR [budget]**, how suitable is this build?" 1 = very poor … 5 = excellent. Optional free-text comment.
- **Form:** a simple printable sheet or a Google Form; results transcribed to `data/evaluation/expert_ratings.csv` with columns `rater_id`, `scenario_id`, `use`, `budget_lkr`, `build_id`, `rating`, `comment`, `session_date`. The builds are stored in `data/evaluation/expert_builds.csv` (`build_id`, `scenario_id`, `method`, `shop`, `part_ids` `;`-separated, `total_lkr`).
- **The same study also produces the expert evaluation of Section 26.4.**

#### 24.4.3 Train / held-out split (no leakage)
- Split **by scenario** (seed `RANDOM_SEED`): 12 scenarios → **Set T** (training), 6 scenarios → **Set E** (held-out). Each use contributes 2 scenarios to T and 1 to E.
- Set E is used **only** for the final comparison (24.4.6) and for Section 26.4.

#### 24.4.4 Rating preprocessing and reliability gate
1. Per rater, z-score the ratings (removes harsh/lenient raters).
2. Build target `y = mean z-score over raters` per build, then min-max scale within each use to [0, 1].
3. **Inter-rater reliability:** Krippendorff's alpha (ordinal) over all ratings; also ICC(2,k). If alpha < `WEIGHT_MIN_ALPHA = 0.40` **[ASSUMPTION]**, **stop**: do not learn weights, report the reliability result as a finding, keep `WEIGHT_SOURCE = "manual"`. (Add `krippendorff` to `requirements.txt` only if needed; otherwise implement alpha directly.)

#### 24.4.5 Model
For each use `u` and each build `b` in Set T compute the four per-use terms with the current targets: `CPU_term`, `GPU_term`, `RAM_suit`, `Storage_suit` (v3.5 8.2; `scoring` already has these, expose them via a new pure helper `scoring.use_terms(build, use, req)`).

Fit, per use, the constrained model
```
y_b ≈ a + s · Σ_k w_k · term_k(b)
subject to  w_k ≥ 0,  Σ_k w_k = 1,  s > 0,
            w_k = 0 for every k whose manual weight is 0 (Office GPU stays 0)
minimise    Σ_b (y_b − a − s·Σ_k w_k·term_k(b))²  +  λ · Σ_k (w_k − w_k^manual)²
```
- The prior term (shrinkage toward the manual weights) is necessary because each use has few builds.
- Solve with `scipy.optimize.minimize(method="SLSQP")` from the manual weights as the start point.
- Choose `λ` from `WEIGHT_LAMBDA_GRID = (0.0, 0.1, 0.3, 1.0, 3.0)` by **leave-one-scenario-out CV on Set T** (criterion: mean Spearman between predicted suitability and `y` on the left-out scenario).
- Targets (`cpu_target_pct`, `gpu_target_pct`, RAM/storage targets) are **not** learned (out of scope; state as a limitation).

#### 24.4.6 Comparison on Set E and adoption gate
On Set E, for each use and overall:
- Spearman ρ between suitability (manual weights) and mean expert rating; the same with learned weights.
- **Pairwise accuracy:** for every pair of builds in the same scenario whose mean ratings differ by ≥ 0.5, the share of pairs where the higher-suitability build is also the higher-rated one.
- Bootstrap 95% CI of the difference (learned − manual), resampling scenarios.

Adopt the learned weights (`WEIGHT_SOURCE = "learned"`) only if:
- overall Spearman improves by ≥ `WEIGHT_LEARNING_MIN_GAIN = 0.05` **[ASSUMPTION]**, **and**
- no single use gets worse by more than 0.05, **and**
- the property harness (v3.5 22.8) with the learned weights shows zero violations.

Otherwise keep `"manual"` and report the result honestly (a "manual weights were already good" result is a valid finding).

#### 24.4.7 Use in the app
- Output file `models/learned_use_weights.json`: `{ "snapshot_id", "created", "lambda", "raters", "alpha", "weights": {use: {cpu, gpu, ram, storage}}, "set_e": {...metrics...} }`.
- `src/config.py`: `WEIGHT_SOURCE = "manual"` (default) **[ASSUMPTION, needs user confirmation to switch]**. A small loader `config.active_use_weights()` returns the learned weights if `WEIGHT_SOURCE == "learned"` and the JSON is present and valid (every use present, each sums to 1 ± 1e-6, no negative), otherwise the manual `USE_PROFILES` weights, with a logged warning.
- `scoring.weights_for` reads from `config.active_use_weights()`. The GPU-drop-and-renormalise rule is unchanged.
- The About panel states which weight source is active and, if learned, the number of raters, alpha and the Set E improvement.

#### 24.4.8 Files and functions
- New module `src/weight_learning.py`; CLI `python -m src.weight_learning --fit` (uses `scipy`; never imported by app/api).
- New helper `src/expert_study.py`: `generate_expert_builds(...)` (creates the 90 builds and both CSV templates), `load_ratings(...)`, `reliability(...)`.
- Notebook `notebooks/10_expert_ratings_and_weights.ipynb`: study design, rater counts, reliability, CV for λ, learned vs manual weights table, Set E comparison with CIs, build changes when switching weights.

#### 24.4.9 Tests (`tests/test_weight_learning.py`)
- Learned weights satisfy all constraints (non-negative, sum 1, Office GPU 0).
- With λ very large the learned weights equal the manual weights (±0.01).
- On a synthetic ratings fixture generated from known weights plus noise, the method recovers them within 0.05.
- Scenario split puts no Set E scenario into training.
- Invalid or missing JSON → manual weights, warning logged, app unaffected.

---

## 25. Admin Data Refresh (page + pipeline)

### 25.1 Purpose
Let the maintainer refresh the shop price lists without running notebooks: upload new files, check them, link products (Model B), fill missing specs, rebuild everything (ML-3 estimates, reference set, tiers, Model A), inspect what changed, publish, and roll back if needed. It also produces the second price snapshot for Section 26.5.

### 25.2 Users and access
- One role: **admin** (the maintainer). Normal users never see the page (no link in the main navigation; route `/admin`).
- Access token from environment variable `SMARTBUILDLK_ADMIN_TOKEN`. Every `/api/admin/*` request needs the header `X-Admin-Token`. If the variable is unset, all admin endpoints return HTTP 503 "Admin disabled".
- The token is never committed; document it in `.env.example` only as a placeholder.
- Intended for local or demo deployment; this is not production-grade security (state as a limitation).

### 25.3 Snapshots (versioned data)
Each published dataset is a **snapshot**: `snapshot_id = <YYYY-MM-DD>_<n>` (date of the price lists, counter for same-day refreshes).

```
data/snapshots/
├── active.json                      {"snapshot_id": "...", "published_at": "...", "previous": "..."}
└── <snapshot_id>/
    ├── raw/                         copies of the uploaded files (never edited)
    ├── interim/                     cleaned prices, match pairs, review decisions
    ├── processed/                   catalogue_shop_a.csv, catalogue_shop_b.csv, market_reference_set.csv
    ├── models/                      ml3, price_model, match_model artifacts + metrics JSON
    ├── reports/                     validation_report.json, diff_report.json, harness_report.json
    └── status.json                  stage, state per stage, timestamps, errors
```

- **Migration (Step 18):** the current processed files become the first snapshot `2026-11-14_1`, and `active.json` points to it.
- `config.py`: `SNAPSHOTS_DIR`, `ACTIVE_SNAPSHOT_FILE`, and `config.active_processed_dir()`. `data_loader.load_catalogue(shop, "real")` reads from the active snapshot's `processed/` (signature unchanged).
- `data/snapshots/*/raw/` is git-ignored (v3.5 Section 19).
- Keep the last `SNAPSHOT_KEEP = 10` snapshots; never delete the active one or its `previous`.

### 25.4 Pipeline stages (`src/refresh_pipeline.py`)
CLI: `python -m src.refresh_pipeline --snapshot <id> --stage <stage>` (or `--all`). Every stage is **idempotent** (re-running gives the same result), writes its state to `status.json`, and stops the pipeline on error with a plain-language message.

| # | Stage | What it does | Output |
|---|---|---|---|
| 1 | `upload` | Store both files in `raw/` with SHA-256 hashes | raw copies |
| 2 | `validate` | Checks in 25.5 | `validation_report.json` |
| 3 | `clean` | Same code as Step 3 (`prices.py`): LKR integers, ISO dates, parsed name fields | `interim/` prices |
| 4 | `link` | Exact normalised-name carry-over from the previous snapshot, then Model B (B1, B2) for the rest | `interim/link_decisions.csv` |
| 5 | `review` | Waits for the admin's match decisions and manual entries (25.6, 25.7) | review complete flag |
| 6 | `build_catalogues` | Same code as Step 3 catalogue builder, using link decisions + manual entries | `processed/catalogue_shop_*.csv` |
| 7 | `ml3_apply` | Section 24.1 | estimates in catalogues |
| 8 | `reference_set` | `reference_set.build_reference_set` | `processed/market_reference_set.csv` |
| 9 | `tiers` | `tiers.assign_band_tiers` per metric | tiers in catalogues |
| 10 | `price_model` | Retrain and apply Model A (24.2) | fair-price columns, metrics |
| 11 | `match_model_retrain` | Optional: add this snapshot's confirmed links to the training pairs and retrain Model B | new match model |
| 12 | `harness` | Publish gate (25.9) | `harness_report.json` |
| 13 | `diff` | Diff report (25.8) | `diff_report.json` |

Stages 1–4 run automatically after upload. Stage 5 waits for the admin. Stages 6–13 run when the admin presses **Rebuild**.

### 25.5 Validation checks (stage 2)
Blocking errors (pipeline stops):
- Sheet `PC Shop Inventory` missing; any of the 13 columns of v3.5 23.1 missing or renamed.
- A price that cannot be parsed to a positive integer.
- More than one price date in one shop file (v3.5 5.2), or a date that cannot be parsed.
- Unknown `Category` value.

Warnings (shown, not blocking):
- Duplicate normalised product names inside one shop.
- Price changes of more than `REFRESH_PRICE_JUMP_FLAG_PCT = 30` % **[ASSUMPTION]** vs the previous snapshot for the same product.
- Same-product price difference between shops above `PRICE_FLAG_PCT` (v3.5).
- Row count change of more than 20 % in any category vs the previous snapshot.
- Price date older than the previous snapshot's date.

### 25.6 Match review (stage 5, part 1)
Table of every `link_decisions.csv` row whose decision is `review` (and, on request, `auto_accept` rows for spot checks):
- columns: shop, new product name, top 3 candidates with `p` and similarity, hard-veto reason if any, suggested decision;
- actions per row: **Accept candidate N**, **New product**, **Skip** (row excluded from this snapshot);
- every decision is saved to `interim/review_decisions.csv` with `decided_by = admin` and a timestamp;
- bulk action "accept all auto-accepted" is allowed, with a random sample of 10 auto-accepts shown first for spot checking.

### 25.7 Manual-entry queue (stage 5, part 2)
For every new product (and every product still missing a critical field):
- a form per slot listing only the missing **critical fields** (v3.5 23.7 template fields; the ML-3 features of 24.1.3 for CPUs needing an estimate), plus required `source_url` and `date_verified`;
- type and range validation (e.g. `processor_power_w` 15–400, `length_mm` 100–450, `drive_bays_3_5` 0–12, `form_factor` in the 23.2 vocabulary);
- saving appends to the matching `data/manual_entry/*.csv` with `snapshot_id`; earlier verified rows are never overwritten (v3.5 cutover rule);
- partial entry is allowed: the part stays `unverified` and excluded, and the Data coverage tab shows it;
- the queue shows progress ("12 of 15 new products complete").

The admin may press Rebuild with an incomplete queue; incomplete parts are simply excluded.

### 25.8 Diff report (stage 13)
Against the active (previous) snapshot:
- products added, removed, and price-changed per slot and shop (count, median and max % change);
- eligibility changes per slot (e.g. "GPU eligible 28 → 30");
- percentile and tier changes for CPUs/GPUs present in both snapshots (count changed, median and max percentile change);
- Model A gate results and MAPE per slot, old vs new;
- **build changes** for the fixed benchmark request set `REFRESH_BENCHMARK_REQUESTS` (12 requests: Gaming 1080p/1440p, Video editing, Programming, Office, General, each at the old snapshot's 1.5× and 3× minimum budget, `ssd_only`, `best_performance`): old build total, new build total, parts that changed, suitability change.

### 25.9 Publish gate and publishing
- **Gate (stage 12):** the property harness of v3.5 22.8 with 24 requests (fixed seed) on the staged catalogues must show **zero** rule, budget, storage-mode and mixed-shop violations; every optimiser solve must finish `optimal` or `feasible`; both catalogues must load with `load_catalogue`. Gate failure blocks publishing.
- **Publish:** write `active.json` atomically (write to a temp file, then `os.replace`). Set `previous` to the old snapshot id.
- **Reload:** after publish the API reloads its cached catalogues, unified catalogue and image manifest (the lifespan cache becomes reloadable via an internal `reload_state()` function); Streamlit's cache is cleared on next run by keying caches on `snapshot_id`.
- **Rollback:** sets `active.json` back to `previous` (atomic) and reloads. A rollback is itself logged.
- Every publish and rollback is appended to `data/snapshots/history.csv` (`timestamp`, `action`, `snapshot_id`, `previous`, `note`).

### 25.10 Background jobs (keeps `api/` pure)
- The API never imports pipeline or ML modules. `src/refresh_jobs.py` (no `sklearn`/`scipy`/`ortools` imports) starts the pipeline with `subprocess.Popen([sys.executable, "-m", "src.refresh_pipeline", ...])`, writes `job_id`, and reads progress from `status.json`.
- One refresh job at a time (lock file `data/snapshots/.refresh.lock`); a second start returns HTTP 409.
- Logs of each job: `data/snapshots/<id>/reports/pipeline.log`.

### 25.11 API endpoints (`api/admin.py`, router prefix `/api/admin`)
| Method | Path | Purpose |
|---|---|---|
| GET | `/snapshots` | List snapshots, active and previous ids, history |
| POST | `/snapshots` | Create a staging snapshot (multipart: `shop_a_file`, `shop_b_file`, optional `note`); max `ADMIN_MAX_UPLOAD_MB = 10` per file; starts stages 1–4 |
| GET | `/snapshots/{id}/status` | Stage states, progress, errors |
| GET | `/snapshots/{id}/validation` | Validation report |
| GET | `/snapshots/{id}/review` | Match-review rows (paged; filter by slot/decision) |
| POST | `/snapshots/{id}/review` | Save match decisions (list of `{row_id, decision, candidate_id?}`) |
| GET | `/snapshots/{id}/manual-entry` | Manual-entry queue with required fields per row |
| POST | `/snapshots/{id}/manual-entry` | Save entries (validated server-side; per-field errors returned) |
| POST | `/snapshots/{id}/rebuild` | Run stages 6–13 |
| GET | `/snapshots/{id}/diff` | Diff report |
| POST | `/snapshots/{id}/publish` | Publish (only if gate passed) |
| POST | `/rollback` | Roll back to `previous` |
| GET | `/models/{id}` | Model metrics JSON for ML-3, A, B (and C if present) |

All responses are JSON. Errors use HTTP 400 (bad input), 401 (bad token), 409 (job running / gate not passed), 503 (admin disabled).

### 25.12 Admin frontend (`frontend/src/components/admin/`)
Route `/admin`, same design system, desktop-first. On first visit the page asks for the token (kept in memory only, not in `localStorage`).
1. **Snapshots** — table of snapshots (id, dates, status, active badge), buttons New refresh / Roll back, history list.
2. **Upload wizard** — two file inputs (Shop A, Shop B), note, Start. Shows stages 1–4 progress by polling `/status` every 2 s.
3. **Validation** — blocking errors (red) and warnings (amber) with row references; "Continue" only when no blocking error.
4. **Match review** — table from 25.6 with filters (slot, decision), candidate comparison side by side, bulk accept.
5. **Manual entry** — the queue from 25.7 as per-product forms with inline validation and progress bar.
6. **Rebuild** — start button, live stage progress, link to the log.
7. **Diff & models** — diff report sections (25.8) as tables and small charts; model metrics and gate results for ML-3, A, B.
8. **Publish** — enabled only when the gate passed; confirmation dialog showing the summary; after publish, a success state with the new active id.

### 25.13 Tests
- `tests/test_refresh_pipeline.py`: full pipeline on a synthetic fixture pair of `.xlsx` files (generated from the sample data, labelled SYNTHETIC); each validation error case; idempotency (stage run twice → identical files); carry-over of verified specs; incomplete manual entry keeps parts excluded; gate failure blocks publish; publish and rollback are atomic and update `history.csv`.
- `tests/test_api_admin.py` (FastAPI `TestClient`): token required (401), admin disabled (503), upload size limit, 409 on concurrent jobs, publish only after gate, rollback, catalogue reload visible through `/api/health`.
- AST purity: `api/admin.py` and `src/refresh_jobs.py` contain no forbidden imports (extend the v3.5 list with `ml3_apply`, `price_model`, `match_model`, `weight_learning`, `refresh_pipeline`).
- Frontend: Vitest tests for the upload wizard state machine and manual-entry validation; one Playwright e2e run of the whole admin flow against the synthetic fixture.

---

## 26. Evaluation additions

Add each item below as a row in v3.5 Section 16 with its evidence. Results go into `notebooks/06_evaluation.ipynb` (26.1–26.3, 26.6) or the new notebooks named below.

### 26.1 Weight sensitivity analysis
- For each use, perturb each weight by ±10 % and ±20 % (multiplicative), renormalise, and re-solve the `REFRESH_BENCHMARK_REQUESTS` set (both styles).
- Report: share of builds that change at least one part; mean absolute suitability change; Kendall τ between the ranking of the 5 expert-study builds per scenario under manual vs perturbed weights.
- Conclusion: which uses are sensitive to which weight.

### 26.2 Ablation study
Re-solve the same request set with each component switched off (one at a time): R11, R12, R13 (as hard constraints), each secondary objective term (cooling headroom, cooler capacity, board class, case class, NVMe preference), the dynamic Gaming RAM target, the auto primary SSD floor, and (if enabled) the fair-price term.

Report per ablation: suitability change, price change, parts changed, and a short judgement ("R12 changed the cooler in 9/24 builds at a median cost of LKR 9,500").

### 26.3 Model C weights vs manual weights
Summarise the Section 24.4.6 results here (Set E Spearman, pairwise accuracy, CIs, adoption decision).

### 26.4 Blind expert evaluation of builds
Using **Set E only** (24.4.3) to avoid leakage with Model C:
- mean rating per method (optimiser best_performance, best_value, perturbed, random compatible) with 95% bootstrap CI;
- Wilcoxon signed-rank test (paired by scenario) optimiser vs random compatible, with effect size;
- inter-rater reliability (from 24.4.4);
- themes from the free-text comments (short qualitative summary).

### 26.5 Usability study (first-time builders)
- **Participants:** `USABILITY_MIN_PARTICIPANTS = 5` (target 8–10) people who have never built a PC. Consent form; no personal data beyond age band and prior experience (yes/no).
- **Tasks** (React app, real data, think-aloud, observer takes notes):
  1. Get an Auto Build for gaming at 1440p with a given budget and say which shop it comes from.
  2. Find out why one part was chosen (Explanations).
  3. Lock the GPU, change the case to a given one, and use Fix my build.
  4. Switch to `SSD + HDD` and say what the HDD costs.
  5. In Manual Build, choose a given CPU and motherboard and find a compatible RAM kit.
  6. Compare the two shops for that manual build and export the cheaper one as PDF.
- **Measures:** task completion (success / with help / fail), time per task, errors, and the standard 10-item **System Usability Scale** (Brooke, 1996) in its original wording (Sinhala translation optional, back-translated). Report the SUS score (0–100) with mean, SD, and the adjective band.
- **Analysis:** completion rate per task, median time, list of usability problems with severity (cosmetic / minor / major), and the fixes made afterwards.
- Notebook `notebooks/11_usability_study.ipynb`; raw data `data/evaluation/usability_sessions.csv` and `data/evaluation/sus_responses.csv`.

### 26.6 ML-4 compatibility classifier — reframed
Replace the v3.5 Step 14 framing "ML classifier vs rules (FPR 0.00 %)" with:

> The labels were produced by `rules.check_build`, so the rules are correct **by construction** on this data; comparing their FPR with the classifiers' FPR measures nothing about the rules. The experiment is kept as a **demonstration**: even a strong classifier (Random Forest, FPR 0.49 %) approves physically impossible builds (e.g. an LGA1700 CPU on an AM5 board). Hard compatibility is a logical constraint, not a statistical pattern, so it must be enforced by deterministic rules and the optimiser. ML is used where uncertainty is real (estimating scores, prices, matches and preferences).

### 26.6b Second price snapshot study
- **Data:** a second price list from both shops, at least `SECOND_SNAPSHOT_MIN_DAYS = 21` days after the first **[ASSUMPTION]**, loaded through the admin pipeline (Section 25) as a new snapshot.
- **Notebook:** `notebooks/07_price_snapshot_comparison.ipynb`.
- **Analyses:**
  1. Products added / removed / unchanged per slot and shop.
  2. Price changes for products in both snapshots: share unchanged, median and IQR % change per slot, Wilcoxon signed-rank per slot (zero differences reported, v3.5 Section 6 rule), effect sizes.
  3. Did the cheaper shop change? Share of products where the cheaper shop flipped.
  4. Percentile and tier stability of CPUs/GPUs present in both snapshots (tier changes, percentile change median/max): an empirical test of "tiers are relative to shop stock".
  5. Build stability: the `REFRESH_BENCHMARK_REQUESTS` builds in both snapshots (parts changed, total change, suitability change, chosen shop change).
  6. Model A: train on snapshot 1, predict snapshot 2 prices of unchanged products and of new products (temporal validation); compare with retraining on snapshot 2.
  7. Model B: temporal evaluation (24.3.6).
- **Chart rules** of v3.5 Section 6 apply; no trend claims from two snapshots ("two points are not a trend").

### 26.7 New research questions (add to v3.5 Section 16)
- **RQ7:** Does integrating ML-estimated benchmark scores increase the number of eligible parts without increasing rule violations, and how accurate are the estimates on new generations?
- **RQ8:** How well can a part's local price be predicted from its specifications, per part type, and how stable is that model across two price snapshots?
- **RQ9:** Do expert-derived weights predict expert judgement of builds better than the designed weights, and how usable is the system for first-time builders (SUS, task completion)?

---

## 27. Engineering polish

### 27.1 Frontend tests
- Add `vitest`, `@testing-library/react`, `@testing-library/jest-dom`, `jsdom` (dev dependencies) and `@playwright/test`.
- Vitest: formatters (`utils/format.ts`), `BuildPartCard` (lock toggle, fair-price chip, estimated badge), `ManualSlotRow` (required highlighting rules), `PartPickerDrawer` (search/sort/filter, pinned current selection), admin wizard state.
- Playwright e2e (against a running API on sample data): Auto Build default load → swap a part → Fix my build → export PDF; Manual Build → compare shops → inline substitute → export CSV; Admin flow (25.13).
- Scripts: `npm.cmd run test`, `npm.cmd run test:e2e`. Report counts in `PROGRESS.md`.

### 27.2 Bundle size
- Lazy-load the Charts panel and the Admin route with `React.lazy` + `Suspense`; split Recharts into its own chunk (`build.rollupOptions.output.manualChunks`).
- Target: initial JS chunk ≤ `FRONTEND_INITIAL_JS_KB = 400` kB raw **[ASSUMPTION]** (currently about 875 kB). Report before/after.

### 27.3 Mobile layout
- Breakpoints: 375 px (phone), 768 px (tablet), ≥1280 px (desktop).
- On phones: sidebar becomes a top drawer; build list cards stack; the two-shop comparison becomes tabs (Shop A / Shop B) instead of side-by-side columns; charts get horizontal scroll or a simplified view.
- Check every screen at 375 px with no horizontal page scroll; record screenshots in `reports/mobile/`. The admin page stays desktop-only (show a notice on small screens).

### 27.4 Deployment and demo
- `Dockerfile.api` (Python 3.12-slim or the tested version; installs `requirements.txt`; runs `uvicorn api.main:app`), `frontend/Dockerfile` (build with Vite, serve static files with nginx; proxy `/api` and `/assets` to the API), and `docker-compose.yml` with both services and a volume for `data/` and `models/`.
- `.env.example` with `SMARTBUILDLK_ADMIN_TOKEN=change-me` and `VITE_API_BASE_URL`.
- Deploy one live demo (any host that runs Docker). Record a 5–8 minute offline demo video covering Auto Build, Manual Build, explanations, charts (incl. fair price) and the admin refresh, as a fallback for the viva.

### 27.5 Role of the Streamlit app
- The **React app is the primary user interface**. `app/app.py` is kept as an internal **research dashboard** (data coverage, charts, quick checks). It must keep working and keep passing its AppTest and AST tests, and it shows the same ML badges (estimated score, fair price) by reading the same catalogue columns.
- No new user features are added to Streamlit after v3.6.

---

## 28. Implementation contract additions (binding for v3.6)

### 28.1 New constants in `src/config.py`
| Constant | Default | Used in |
|---|---|---|
| `ML3_NEWGEN_YEAR` | 2024 | 24.1.4 |
| `ML3_MIN_NEWGEN_R2` | 0.60 **[ASSUMPTION]** | 24.1.5 |
| `ML3_MAX_NEWGEN_MAPE` | 25.0 **[ASSUMPTION]** | 24.1.5 |
| `ML3_INTERVAL_COVERAGE` | 0.80 **[ASSUMPTION]** | 24.1.6 |
| `ML3_ESTIMATES_IN_REFERENCE_SET` | True **[ASSUMPTION]** | 24.1.8 |
| `PRICE_MODEL_MIN_ROWS` | 20 **[ASSUMPTION]** | 24.2.2 |
| `PRICE_MODEL_CV_REPEATS` | 5 | 24.2.5 |
| `PRICE_MODEL_MAX_MAPE` | 15.0 **[ASSUMPTION]** | 24.2.6 |
| `PRICE_MODEL_MIN_GAIN_PCT` | 20 **[ASSUMPTION]** | 24.2.6 |
| `PRICE_MODEL_INTERVAL_COVERAGE` | 0.80 **[ASSUMPTION]** | 24.2.7 |
| `FAIR_PRICE_ROUNDING_LKR` | 500 | 24.2.7 |
| `FAIR_PRICE_IN_OPTIMIZER` | False **[ASSUMPTION, needs user confirmation]** | 24.2.8 |
| `FAIR_PRICE_PENALTY_BEST_VALUE` | 10 **[ASSUMPTION]** | 24.2.8 |
| `MATCH_CANDIDATES_K` | 10 **[ASSUMPTION]** | 24.3.2 |
| `MATCH_TARGET_PRECISION` | 0.98 **[ASSUMPTION]** | 24.3.7 |
| `MATCH_REJECT_P` | 0.20 **[ASSUMPTION]** | 24.3.7 |
| `MATCH_MARGIN_P` | 0.20 **[ASSUMPTION]** | 24.3.7 |
| `MATCH_AUDIT_SAMPLE_N` | 60 | A.4 |
| `MANUAL_ENTRY_AUDIT_FRACTION` | 0.20 | A.4 |
| `WEIGHT_SOURCE` | `"manual"` **[ASSUMPTION, needs user confirmation to switch]** | 24.4.7 |
| `WEIGHT_MIN_RATERS` | 3 | 24.4.2 |
| `WEIGHT_MIN_ALPHA` | 0.40 **[ASSUMPTION]** | 24.4.4 |
| `WEIGHT_LAMBDA_GRID` | (0.0, 0.1, 0.3, 1.0, 3.0) | 24.4.5 |
| `WEIGHT_LEARNING_MIN_GAIN` | 0.05 **[ASSUMPTION]** | 24.4.6 |
| `USABILITY_MIN_PARTICIPANTS` | 5 | 26.5 |
| `SECOND_SNAPSHOT_MIN_DAYS` | 21 **[ASSUMPTION]** | 26.6b |
| `SNAPSHOTS_DIR`, `ACTIVE_SNAPSHOT_FILE` | `data/snapshots`, `data/snapshots/active.json` | 25.3 |
| `SNAPSHOT_KEEP` | 10 | 25.3 |
| `REFRESH_PRICE_JUMP_FLAG_PCT` | 30 **[ASSUMPTION]** | 25.5 |
| `REFRESH_BENCHMARK_REQUESTS` | the 12 requests of 25.8 (tuple of `Request` specs, budgets as multiples of the minimum) | 25.8, 26.1, 26.2, 26.6b |
| `ADMIN_MAX_UPLOAD_MB` | 10 | 25.11 |
| `FRONTEND_INITIAL_JS_KB` | 400 **[ASSUMPTION]** | 27.2 |

### 28.2 New catalogue columns (append to v3.5 22.2, after the existing columns)
| Group | Columns |
|---|---|
| Common | `snapshot_id` |
| Metric estimates (for each metric in `METRICS`) | `<metric>_est_low`, `<metric>_est_high`, `<metric>_est_model`, `<metric>_est_snapshot` (empty unless `<metric>_type = estimated`) |
| Fair price (all slots) | `fair_price_lkr`, `fair_price_low_lkr`, `fair_price_high_lkr`, `price_gap_pct`, `price_label` (`good_deal`\|`fair`\|`overpriced`), `price_model_id` (empty if the slot's gate failed) |

`config.CATALOGUE_COLUMNS` must be updated; the Step 3 column test must be updated to the new list.

### 28.3 New and changed types (`src/models.py`)
```python
@dataclass(frozen=True)
class Metric:
    benchmark_key: str
    score: float
    type: Literal["measured", "modelled", "estimated", "proxy"]
    percentile: float
    tier: int
    est_low: Optional[float] = None        # v3.6
    est_high: Optional[float] = None       # v3.6
    est_model: Optional[str] = None        # v3.6

@dataclass(frozen=True)
class FairPrice:                           # v3.6
    fair_price_lkr: int
    low_lkr: int
    high_lkr: int
    gap_pct: float
    label: Literal["good_deal", "fair", "overpriced"]
    model_id: str

# Part gets one new optional field (default keeps all existing code valid):
#   fair_price: Optional[FairPrice] = None
```

### 28.4 New module APIs
```python
# ml3_apply.py (offline)
def select_model(metric: str, snapshot_id: str) -> dict: ...                  # chosen model, metrics, gate result
def estimate_missing_scores(parts: list[Part], metric: str, selection: dict) -> "pd.DataFrame": ...
def apply_estimates(snapshot_id: str, metric: str) -> dict: ...               # writes catalogue columns; returns summary

# price_model.py (offline)
def build_training_table(cats: dict[ShopId, list[Part]], slot: str) -> "pd.DataFrame": ...
def evaluate_candidates(table: "pd.DataFrame", slot: str) -> dict: ...         # grouped repeated CV results
def fit_and_predict_oof(table: "pd.DataFrame", slot: str, model_name: str) -> "pd.DataFrame": ...
def apply_fair_prices(snapshot_id: str) -> dict: ...                          # per-slot gate results

# match_model.py (offline)
def generate_candidate_pairs(queries: "pd.DataFrame", records: "pd.DataFrame", task: Literal["B1","B2"]) -> "pd.DataFrame": ...
def pair_features(pairs: "pd.DataFrame") -> "pd.DataFrame": ...
def hard_veto(query_name: str, candidate_name: str) -> Optional[str]: ...     # reason or None
def train(snapshot_id: str) -> dict: ...
def predict_decisions(pairs: "pd.DataFrame", model_path: str) -> "pd.DataFrame": ...  # p, decision

# weight_learning.py (offline) / expert_study.py
def generate_expert_builds(cats: dict[ShopId, list[Part]], seed: int) -> "pd.DataFrame": ...
def load_ratings(path: str) -> "pd.DataFrame": ...
def reliability(ratings: "pd.DataFrame") -> dict: ...                         # alpha, icc
def fit_weights(ratings: "pd.DataFrame", builds: "pd.DataFrame", cats: dict[ShopId, list[Part]]) -> dict: ...

# scoring.py (pure, new helper)
def use_terms(build: Build, use: str, req: Optional[Request] = None) -> dict[str, float]: ...  # cpu, gpu, ram, storage terms

# config.py (new helpers)
def active_use_weights() -> dict[str, dict[str, float]]: ...
def active_processed_dir() -> Path: ...

# refresh_pipeline.py (offline) / refresh_jobs.py (no ML imports)
def run_stage(snapshot_id: str, stage: str) -> dict: ...
def start_job(snapshot_id: str, stages: tuple[str, ...]) -> str: ...          # returns job_id
def job_status(snapshot_id: str) -> dict: ...
def publish(snapshot_id: str) -> None: ...
def rollback() -> str: ...                                                    # returns the new active id
```

### 28.5 Allowed imports (update v3.5 22.3)
- `app/app.py`: unchanged list, plus read-only use of `config.active_use_weights` (through `scoring`).
- `api/`: unchanged list, plus `src.refresh_jobs` (admin router only).
- Forbidden in `app/` and `api/` (extend the AST tests): `sklearn`, `scipy`, `ortools` (direct), `ml3_regression`, `ml3_apply`, `price_model`, `match_model`, `weight_learning`, `expert_study`, `refresh_pipeline`.

### 28.6 New project tree entries (add to v3.5 4.1)
```
data/snapshots/                     versioned datasets (25.3)
data/evaluation/                    expert_builds.csv, expert_ratings.csv, usability_sessions.csv, sus_responses.csv
notebooks/07_price_snapshot_comparison.ipynb
notebooks/08_fair_price_model.ipynb
notebooks/09_matching_classifier.ipynb
notebooks/10_expert_ratings_and_weights.ipynb
notebooks/11_usability_study.ipynb
src/ml3_apply.py  src/price_model.py  src/match_model.py
src/weight_learning.py  src/expert_study.py
src/refresh_pipeline.py  src/refresh_jobs.py
api/admin.py
frontend/src/components/admin/
Dockerfile.api  frontend/Dockerfile  docker-compose.yml  .env.example
```

### 28.7 New edge cases (add to v3.5 Section 18)
- A model's gate fails → its output is not written; the app behaves as v3.5; the Data coverage tab says which gate failed and why.
- ML-3 feature missing for a part → no estimate; part excluded for that metric only.
- Fair price slot gate fails → no chip shown for that slot; explanation omits the sentence.
- Model B disables auto-accept (target precision not reached) → every new product goes to review.
- Expert ratings missing or below the reliability gate → `WEIGHT_SOURCE` stays `manual`.
- Invalid `learned_use_weights.json` → manual weights with a warning.
- Upload with blocking validation errors → snapshot stays in `validate` state; nothing is built.
- Pipeline crashes mid-stage → `status.json` shows the error; re-running the stage is safe (idempotent); the active snapshot is never touched until publish.
- Publish gate fails → publish button disabled; reasons shown.
- Second snapshot has products with no specs → excluded until entered; the diff report counts them.

---

## 29. Implementation order for v3.6 (Steps 15–23)

Same rules as v3.5 Section 17: re-read the listed sections first, run `pytest` (and frontend tests where relevant), check every **Done when** item, record real numbers in `PROGRESS.md` and choices in `DECISIONS.md`. Stop at each **Checkpoint** for user review.

**Step 15 — ML-3 integration**
- Read first: v3.5 7.2, 8.1, 22.6; this file 24, 24.1, 28.
- Do: `src/ml3_apply.py`, `Metric` fields, data loader columns, manual-entry template `05_ml3_features_manual_entry.csv`, UI badges (React + Streamlit), explanation sentence, coverage counts, tests.
- Done when: model selection table (linear / RF / ensemble, random and newest-gen R², MAE, MAPE) is in `PROGRESS.md`; the gate decision is recorded; if it passed, the estimated CPUs carry `type = estimated` with intervals and are eligible; interval coverage is reported; property harness zero violations; AST tests pass.

**Step 16 — Model B (matching classifier)**
- Read first: v3.5 5.5, 23.4; this file 24.3.
- Do: training pairs, features, hard veto, candidates, CV, thresholds, `notebooks/09_matching_classifier.ipynb`, tests.
- Done when: CV table (baseline vs logistic vs HistGB: precision, recall, F1, PR-AUC, top-1) and the chosen thresholds are reported; every false positive in CV is listed and explained; the hard-veto tests pass.

**Step 17 — Model A (fair price)**
- Read first: v3.5 6, 22.2; this file 24.2.
- Do: `src/price_model.py`, `FairPrice` type, catalogue columns, `notebooks/08_fair_price_model.ipynb`, UI chips, chart, explanation, disclaimer, tests.
- Done when: per-slot CV results and gate decisions are reported; fair prices exist only for passing slots and come from OOF predictions; interval coverage reported; with `FAIR_PRICE_IN_OPTIMIZER = False` the optimiser outputs are identical to before.

**Step 18 — Admin pipeline and API** (**Checkpoint 5**)
- Read first: this file 25, 28.
- Do: snapshot folders and migration of the current data to `2026-11-14_1`, `refresh_pipeline.py`, `refresh_jobs.py`, `api/admin.py`, reloadable API state, tests.
- Done when: the synthetic fixture runs through all 13 stages; publish and rollback work atomically; every validation error case is tested; the app on the migrated snapshot gives the same builds as before migration (compare the 12 benchmark requests).

**Step 19 — Admin frontend**
- Read first: this file 25.12, 27.1.
- Do: the 8 admin screens, Vitest and Playwright tests for the admin flow.
- Done when: the full admin flow works end to end on the synthetic fixture in the browser; `tsc --noEmit` 0 errors; tests pass.

**Step 20 — Expert and usability studies (data collection)**
- Read first: this file 24.4.2–24.4.3, 26.4, 26.5.
- Do: `expert_study.generate_expert_builds`, rating sheets, run the expert sessions and usability sessions, transcribe data.
- Done when: `expert_ratings.csv` has ratings from ≥ `WEIGHT_MIN_RATERS` raters for all 90 builds; usability data from ≥ `USABILITY_MIN_PARTICIPANTS` participants; consent records stored outside the repository.

**Step 21 — Model C (learned weights)**
- Read first: this file 24.4.
- Do: `src/weight_learning.py`, `config.active_use_weights`, `scoring.use_terms`, `notebooks/10_expert_ratings_and_weights.ipynb`, tests.
- Done when: reliability (alpha, ICC) reported; λ chosen by CV; learned vs manual comparison on Set E with CIs reported; the adoption decision is recorded (and the user has confirmed any switch to `"learned"`).

**Step 22 — Evaluation additions** (**Checkpoint 6**)
- Read first: this file A.4, 26.
- Do: matching and manual-entry audits, sensitivity, ablation, expert evaluation (Set E), usability analysis (`notebooks/11_usability_study.ipynb`), second snapshot through the admin pipeline and `notebooks/07_price_snapshot_comparison.ipynb`, ML-4 reframing text in `06_evaluation.ipynb`.
- Done when: every new Section 16 row has evidence; RQ7–RQ9 are answered with real numbers; audit accuracies are reported; missed targets are reported with reasons.

**Step 23 — Engineering polish**
- Read first: this file 27.
- Do: frontend tests, bundle splitting, mobile layout, Docker files, deployment, demo video, Streamlit badges.
- Done when: frontend unit and e2e test counts are in `PROGRESS.md`; initial JS ≤ `FRONTEND_INITIAL_JS_KB`; every screen passes the 375 px check; `docker compose up` starts both services; the live URL and the video file name are recorded; all Python tests still pass.

**If effort is limited, keep this priority:** Step 15 → Step 17 → Step 22 (audits, sensitivity, ablation, usability) → Step 18–19 → Step 16 → Step 20–21 → Step 23. Model C depends on the expert study; if the study cannot be run, record Step 20–21 as blocked and keep manual weights.