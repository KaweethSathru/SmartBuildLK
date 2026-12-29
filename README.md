# SmartBuildLK

**Prescriptive analytics, supported by machine learning, for choosing desktop PC parts in Sri Lanka**

SmartBuildLK recommends a complete, compatible desktop PC for a given use and budget, using dated price lists from two Sri Lankan shops: **Gamestreet** (`shop_a`) and **MSK Computers** (`shop_b`). It is an academic decision-support prototype for first-time PC builders.

- **Auto Build** recommends one build for a use, budget, storage mode and style (*Best Performance* or *Best Value*). Every build comes from a single shop. You can swap or lock parts, let the system fix a conflict, and try other budgets.
- **Manual Build** checks a build you pick yourself and compares what it costs at each shop.
- **Admin** (`/admin`) loads new shop price lists, checks them, and publishes them as a new data snapshot. The previous snapshot can be restored.

Results can be exported as CSV or PDF.

> **What it does not do.** SmartBuildLK does not guarantee real game FPS, does not check stock, and does not verify BIOS versions, PSU cable connectors, motherboard M.2/SATA port counts, RAM clearance under air coolers, or case airflow.

---

## 1. How it works

The recommendation itself is **prescriptive**: it comes from fixed compatibility rules and an optimiser, not from a trained model.

1. **Rules `R1`–`R13`** decide whether parts work together. A part with a missing safety-critical value is excluded, never guessed.
2. **Scoring** rates each part for the chosen use, relative to the parts these two shops stock.
3. **OR-Tools CP-SAT** picks the best valid build at each shop within the budget.
4. **The two-shop rule** picks the higher score, or the cheaper build when the scores are within 2% of each other.

Machine learning supports this in three places. Each model runs offline during a data refresh, and the first two are used only where they pass an accuracy check.

| Model | What it does | Measured result | How it is used |
|---|---|---|---|
| **ML-3** benchmark estimates | Estimates missing CPU multi-thread scores (`cpu_mt`) | 14.4% average error on 2024 and newer CPUs | Fills 11 listings and is labelled "Estimated". GPU compute estimates fail the check (32.1% error) and are not used. |
| **Model A** fair price | Estimates the expected price of a part from its specifications | December: CPU 12.5% and GPU 9.4% average error | Shown beside the listed price. It does not affect the recommendation. RAM is withheld in December (15.6%, limit 15%). |
| **Model B** product matching | Links new shop listings to known products | See [Matching](#matching-on-original-shop-names) | Suggests links during a refresh. Exact names link first and uncertain links go to a person. |

---

## 2. Setup

You need **Python 3.10+** (developed on 3.14.4) and **Node.js** (developed on 26.15) on Windows PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt

cd frontend
npm.cmd install
cd ..
```

## 3. Running the app

```powershell
.\start_dev.ps1
```

This starts the FastAPI backend on `http://127.0.0.1:8000` and the React app on **`http://localhost:5173`**. To start them separately:

```powershell
.\.venv\Scripts\uvicorn.exe api.main:app --reload --port 8000   # terminal 1
cd frontend; npm.cmd run dev                                    # terminal 2
```

**Admin page.** Set a token in the same terminal before starting the backend, then open `http://localhost:5173/admin` and sign in with it. Without a token the admin API is switched off. The backend does not read `.env` files itself.

```powershell
$env:SMARTBUILDLK_ADMIN_TOKEN = "choose-a-long-random-value"
.\start_dev.ps1
```

**Older interface.** The first version of the interface still runs with `streamlit run app/app.py`. It has no admin page.

---

## 4. Updating prices (Admin)

Each update creates a versioned snapshot in `data/snapshots/`. The app keeps serving the live snapshot until a new one is published.

1. **Upload** the two shop Excel files (sheet `PC Shop Inventory`, 10 MB at most each). The files are validated, cleaned and linked to known products.
2. **Review** uncertain product links, and enter any missing specifications with a manufacturer link.
3. **Rebuild** the catalogues, ML-3 estimates, reference set, tiers and fair prices. Retraining Model B is optional.
4. **Check** the publish gate (24 benchmark requests, 48 solves, no rule violations allowed) and the report of what changed.
5. **Publish**, or **roll back** to the previous snapshot. Publishing is refused if any checked file changed after the gate ran.

| Snapshot | Gamestreet | MSK Computers | Status |
|---|---:|---:|---|
| `2026-11-14_1` | 287 products | 289 products | Previous |
| `2026-12-16_1` | 278 products | 279 products | Live |

### Data files

- **`data/raw/`** holds the shop price lists and public datasets. It is git-ignored and must never be edited or published. For a fresh clone, add these files yourself.
- **`data/manual_entry/`** holds specifications taken from manufacturer pages, each with `source_url` and `date_verified`:
  - `01_cpus`: `processor_power_w` (maximum sustained power), cores, threads, integrated graphics, boxed cooler
  - `02_motherboards`: `form_factor`, `memory_type`
  - `03_gpus`: `length_mm`, `board_power_w`, `recommended_psu_w`
  - `04_cases`: `drive_bays_3_5`, `drive_bays_2_5` and clearances (needed for SSD + HDD builds)
  - `05_ml3_features`: CPU features used by ML-3
- **`data/evaluation/`** holds the completed human audit sheets. They are evidence and are never edited.

### Rebuilding the original baseline

These commands rebuild the first catalogues in `data/processed/`. They overwrite tracked files and do not change the live app, which reads `data/snapshots/`.

```powershell
python -m src.matching        # catalogues from the raw shop files
python -m src.reference_set   # pooled reference set
python -m src.tiers           # percentile tiers and the K-Means comparison
```

For development without shop files, set `DATA_SOURCE = "sample"` in `src/config.py`. The app then runs on generated parts and is clearly marked **SYNTHETIC DATA**.

---

## 5. Results

### Optimiser

- **No violations:** 120 solves on sample data broke no rule, budget or storage limit, in a median of 0.05 seconds. The publish gate found none in 48 solves on each real snapshot.
- **Better than simple methods:** for 1080p gaming at LKR 450,000 (sample data), it scored 0.759. Spending the most on the GPU scored 0.595, random valid builds 0.395, and the cheapest valid build 0.042.
- **A bigger budget never lowers a shop's score** for the same request (628 solves, 0 drops).
- **Mostly stable when the use weights change:** moving one weight by up to 20% changed 21 of 336 builds, 20 of them for video editing.
- **Prices matter:** with the same budgets, 17 of 24 benchmark builds changed at least one part between November and December, and the recommended shop changed for 10.

### Interval accuracy

ML-3 and Model A show an 80% range around each estimate. The coverage of about 83% to 85% stored with the models, including the "80% Coverage" on the Admin page, is **in-sample**: it is measured on the same data that set the width. On parts that played no role in setting it, coverage is lower:

| Interval | In-sample | Out-of-sample |
|---|---:|---:|
| ML-3 `cpu_mt`, 2024 and newer CPUs | 83.3% | **72.2%** (26/36, 95% CI 56.0% to 84.2%) |
| Model A, November: CPU / GPU / RAM | 83.3% / 84.8% / 84.4% | 79.1% / 81.8% / 82.5% |
| Model A, December: CPU / GPU | 83.7% / 83.3% | 78.6% / 76.0% |

All 10 ML-3 misses scored above the range, so ML-3 tends to underestimate new CPUs. Prices also move: November ranges covered only 17 of 30 GPUs at December prices.

### Matching on original shop names

MSK Computers' product names were standardised by hand to match Gamestreet's, so the 269 (November) and 259 (December) shared products are counted **after** that step. On the original names, exact matching links 151 (56.1%) and 142 (54.8%).

On the 118 shared November products whose original names do not match exactly:

| Method | Correct links | Wrong links |
|---|---:|---:|
| Fuzzy matching, tuned | 106 | 3 |
| Model B, live version | 89 | 0 |
| Model B retrained on original names (cross-validated) | 113 | 0 |

The live Model B is safe but misses 28 renamed products. The retrained version is an evaluation result and is not in use.

### Data quality

| Human audit | Accuracy | 95% CI |
|---|---:|---|
| Product and benchmark matching | 58/60 = 96.7% | 88.6% to 99.1% |
| Manual entry: hardware values | **26/28 = 92.9%** | 77.4% to 98.0% |
| Manual entry: all fields, including links | **23/28 = 82.1%** | 64.4% to 92.1% |
| Motherboard size read from the name | 15/15 = 100% | 79.6% to 100% |

The manual-entry figures are revised. The audit first recorded 28/28 and 25/28, but a later review found two wrong hardware values in rows it had passed. The review did not re-check every value, so 26/28 counts known errors only.

### Not done

The expert and usability studies are deferred, so the use weights are assumptions rather than expert-derived. A model that would have learned them from experts (Model C) was dropped. The two price snapshots are 32 days apart, which is not enough to show a trend.

**Full results:** `reports/data_quality_audit_summary.md`, `reports/real_name_matching_summary.md`, `reports/interval_coverage_summary.json`, and notebooks `06` to `09`. Design decisions are in `DECISIONS.md` and progress is in `PROGRESS.md`.

---

## 6. Tests and notebooks

```powershell
python -m pytest                                          # 395 backend tests
python -m pytest reports/test_real_name_matching_eval.py  # 6 tests for the matching evaluation

cd frontend
npm.cmd run test        # 17 Vitest tests
npm.cmd run typecheck   # TypeScript
```

The backend suite takes over 10 minutes in one process. Some tests read `data/raw/`, so they need the raw files.

Notebooks `06` to `09` only read data, and save figures to `reports/`:

```powershell
python -m jupyter nbconvert --to notebook --execute --inplace `
  --ExecutePreprocessor.kernel_name=python3 --ExecutePreprocessor.timeout=1800 `
  notebooks/06_evaluation.ipynb notebooks/07_price_snapshot_comparison.ipynb `
  notebooks/08_fair_price_model.ipynb notebooks/09_matching_classifier.ipynb
```

Notebooks `01` to `05` cover the data audit, matching, exploration, tiers and ML-3. Some of them overwrite files in `data/` or `models/`, so rerun them only when rebuilding the baseline.

Two evaluations run separately: `python reports/real_name_matching_eval.py` and `python reports/interval_coverage_eval.py`.

---

## 7. Code map

All business rules are in `src/`. `api/`, `frontend/` and `app/` only present results.

| Area | Files |
|---|---|
| Settings and types | `src/config.py` (every weight, limit and threshold), `src/models.py` |
| Data | `src/data_loader.py`, `src/prices.py`, `src/matching.py`, `src/reference_set.py`, `src/tiers.py`, `src/sample_data.py`, `src/media.py` |
| Recommendation | `src/rules.py` (`R1`–`R13`), `src/power.py`, `src/scoring.py`, `src/optimizer.py`, `src/recommender.py`, `src/manual_builder.py` |
| Explanation and export | `src/explain.py`, `src/analytics.py`, `src/export.py` |
| Models, offline only | `src/ml3_regression.py`, `src/ml3_apply.py`, `src/price_model.py` (A), `src/match_model.py` (B) |
| Refresh | `src/refresh_pipeline.py` (13 stages), `src/refresh_jobs.py` (jobs, publish, rollback) |
| Evaluation, offline only | `src/evaluation.py`, `reports/*_eval.py` |
| Interfaces | `api/` (FastAPI), `frontend/` (React, TypeScript, Vite, Tailwind), `app/app.py` (Streamlit) |

---

## 8. Licences, attributions and limits

- **Tiers and percentiles** compare only parts stocked by the two shops, not every part made. Read the raw benchmark score as well.
- **TechFuelHQ PC Builder Parts Dataset (CC BY 4.0).** Attribution: *TechFuelHQ PC Builder Parts Dataset (CC BY 4.0). https://techfuelhq.com/tools/pc-builder/*. Used only to spot-check specifications.
- **`docyx/pc-part-dataset` (MIT).** The specifications originate from PCPartPicker. Its US prices are never used.
- **`Jr23xd23/gpu-database` (Apache 2.0).** GPU specifications derived from TechPowerUp. Its theoretical compute figures are not used as benchmarks.
- **FPSHQ Open Data (CC BY 4.0, per its site).** Used for gaming scores only. Its GPU scores are modelled, not measured.
- **Blender Open Data (CC0 1.0).** Rendering speed, used as a stand-in for general multi-thread and compute work.
- **Shop price lists.** Used for academic study only, never republished or used commercially. Every result and export carries: `Prices as of [date], from [shop]. Availability is not checked.`
