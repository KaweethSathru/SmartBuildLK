# SmartBuildLK

**ML & CP-SAT Desktop PC Component Recommendation System for Sri Lanka**

SmartBuildLK is an academic decision-support prototype for first-time PC builders. Using dated price lists from two local Sri Lankan computer shops (Shop A and Shop B), it recommends a complete, compatible desktop PC build from a single shop's catalogue (never mixing shops), checks compatibility (`R1`–`R10`), estimates peak power and PSU load, scores suitability across use-specific performance metrics, explains every choice in plain language, supports manual edits/soft locks/auto-fix, and exports CSV and ReportLab PDF summaries.

> **Academic Prototype Disclaimer:** SmartBuildLK is an academic decision-support tool. It does **not** guarantee real-world game FPS, check live store stock or availability, or verify out-of-scope physical details (BIOS versions, chipset-generation BIOS updates, PSU cable connectors, motherboard M.2/SATA port counts, RAM clearance under air coolers, or case airflow).
>
> **Synthetic Data Mode (`DATA_SOURCE = "sample"`):** While `src/config.py` has `DATA_SOURCE = "sample"`, the app runs on clearly labelled **SYNTHETIC DATA** (`data/sample/SYNTHETIC_DATA_*`) for development and testing. Switch to `DATA_SOURCE = "real"` only after populating the verified manufacturer specifications in `data/manual_entry/`.

---

## 1. Setup

Requires **Python 3.10+** (developed and tested on Python 3.14.4).

```powershell
# Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install pinned dependencies
python -m pip install --upgrade pip
pip install -r requirements.txt
```

---

## 2. Running the App, Tests, and Notebooks

### Launch the Streamlit Dashboard
```powershell
# With .venv activated (or directly via .\.venv\Scripts\streamlit.exe run app/app.py)
streamlit run app/app.py
```

### Run the Automated Test Suite (`pytest`)
```powershell
# With .venv activated (or directly via .\.venv\Scripts\python.exe -m pytest -v)
pytest -v
```

### Execute All Data Science Notebooks
```powershell
# Register the project virtual environment as a Jupyter kernel (once)
.\.venv\Scripts\python.exe -m ipykernel install --user --name smartbuildlk --display-name "SmartBuildLK (.venv)"

.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute --inplace `
  --ExecutePreprocessor.kernel_name=smartbuildlk `
  notebooks/01_dataset_audit.ipynb `
  notebooks/02_cleaning_and_matching.ipynb `
  notebooks/03_exploratory_analysis.ipynb `
  notebooks/04_cpu_gpu_tiers.ipynb `
  notebooks/05_regression_and_optional_mlp.ipynb `
  notebooks/06_evaluation.ipynb
```

---

## 3. Real Shop Files, Manual-Entry Data & Refreshing the Market Reference Set

### Placing Real Shop Files
1. Place the original partner shop Excel files (`PC_Shop_1_price.xlsx` for Shop A and `PC_Shop_2_price.xlsx` for Shop B, sheet `"PC Shop Inventory"`) and audited raw datasets inside `data/raw/`.
2. **Never edit files in `data/raw/`.** The `data/raw/` directory is excluded in `.gitignore` so partner shop price lists are never republished or committed to public repositories (Section 19).

### Entering Drive-Bay, Cooler, GPU, and CPU-Power Data (`data/manual_entry/`)
Public datasets and shop sheets lack several safety-critical fields (`processor_power_w`, `board_power_w`, GPU `length_mm`, motherboard `form_factor`/`memory_type`, and case `drive_bays_3_5`/`drive_bays_2_5`). SmartBuildLK **never guesses or zero-fills** missing critical fields — parts with unknown critical values remain `unverified` and excluded until entered from official manufacturer pages with `source_url` and `date_verified`.

Populate the priority CSV templates generated in `data/manual_entry/` (Section 23.7):
1. `01_cpus_manual_entry.csv` — `processor_power_w` (**maximum sustained power**: Intel *Maximum Turbo Power* or AMD *PPT*/TDP), `power_definition`, `boxed_cooler_included`, `integrated_graphics`, Intel `cores`/`threads`.
2. `02_motherboards_manual_entry.csv` — missing `form_factor` (`ATX`, `EATX`, `Micro ATX`, `Mini ITX`) and ambiguous LGA1700 `memory_type` (`DDR4`/`DDR5`).
3. `03_gpus_manual_entry.csv` — per-card `length_mm`, chip `board_power_w`, and `recommended_psu_w`.
4. `04_cases_manual_entry.csv` — verified `drive_bays_3_5` and `drive_bays_2_5` (required to unlock `SSD + HDD (Mixed)` mode and SATA SSDs under `R10`). *(Air cooler sockets, height, and supported power are already provided in the supplied shop Excel files; for any new cooler without them, record from the manufacturer page.)*

### Refreshing Catalogues, Market Reference Set, and Tiers
Whenever shop lists or manual-entry files are updated:
```powershell
# 1. Clean shop prices, parse names, build catalogues & manual-entry templates
.\.venv\Scripts\python.exe -m src.matching

# 2. Rebuild the pooled market reference set (shop-stocked parts with verified scores)
.\.venv\Scripts\python.exe -m src.reference_set

# 3. Recompute percentile-band tiers (primary) and K-Means comparison artifacts
.\.venv\Scripts\python.exe -m src.tiers
```
Then set `DATA_SOURCE = "real"` in `src/config.py` (or regenerate development sample data with `python -m src.sample_data` followed by `python -m src.reference_set` and `python -m src.tiers`).

---

## 4. Architecture & Module Map

Pure-Python domain logic lives strictly in `src/`; `app/app.py` is presentation-only and contains **no** business rules.

| Module | Responsibility |
|---|---|
| `src/config.py` | Single source of truth for all tunable constants (`USE_PROFILES`, `METRICS`, weights, power margins, tier edges, solver limits, file paths). |
| `src/models.py` | Immutable dataclasses (`Metric`, `Part`, `Request`, `Build`, `RuleResult`, `SolveResult`, `Recommendation`) and type aliases. |
| `src/sample_data.py` | Deterministic generator (`RANDOM_SEED = 42`) for clearly labelled `SYNTHETIC_DATA` development catalogues and trap rows. |
| `src/data_loader.py` | `load_catalogue(shop, source)` with strict `None` parsing for missing values + read-only raw Excel/CSV/JSON helpers. |
| `src/prices.py` | Interim raw CSV export, LKR integer & ISO date normalisation, normalised-name shop comparison (`PRICE_FLAG_PCT = 8%`). |
| `src/matching.py` | Category name parsers, URL-cited socket/chipset lookup tables, RapidFuzz candidate review sheet, real catalogue & template builders. |
| `src/reference_set.py` | `build_reference_set(cat_a, cat_b)` — pooled shop-stocked `(metric, benchmark_key)` population (immune to old external parts). |
| `src/tiers.py` | `percentile_rank`, `assign_band_tiers` (primary: `percentile_bands` with non-chaining 1% tie rule), and `fit_kmeans_comparison` (evaluated alternative). |
| `src/ml3_regression.py` | Optional ML-3 benchmark-score regression (Linear baseline vs Random Forest on random & newest-generation splits) and `cpu_mt` proxy check. |
| `src/rules.py` | Pure compatibility engine (`check_build` returning `R1`–`R10` in order; `compatible_parts` for same-shop edit dropdowns). |
| `src/power.py` | Pure peak power estimator (`BASE_SYSTEM_W = 50 W`, `HDD_EXTRA_W = 10 W`), PSU load bands (`green`/`amber`/`red`/`fail`), and 1.3× PSU recommendation. |
| `src/scoring.py` | Use-specific metrics (`metrics_needed`), single eligibility gate (`is_eligible`), saturating multi-use `suitability`, and `balance_indicator`. |
| `src/optimizer.py` | Deterministic OR-Tools CP-SAT single-shop optimiser (`R1`–`R10`, `ssd_only`/`ssd_hdd`, 3 build styles, soft locks, auto-fix, preference relaxation). |
| `src/recommender.py` | Two-shop rule (`recommend`, `choose_shop`), dynamic `budget_list`, `what_if`, same-shop `fix_build`, `ssd_only_fallback`, and UI data-coverage helpers. |
| `src/explain.py` | Template-based plain-language explanations (`explain`) grounded strictly in computed build values + beginner help guide (`part_help_texts`). |
| `src/export.py` | CSV (`to_csv`) and ReportLab PDF (`to_pdf`) export with mandatory price-date footer and attributions. |
| `app/app.py` | UI-only Streamlit dashboard (sidebar selection widgets, compatible edit dropdowns, locks, Auto-fix, What-if, Plotly charts, CSV/PDF download, Data coverage tab). |

---

## 5. Licensing, Attributions & Limitations

- **Relative Tiers & Percentiles:** Tiers (`percentile_bands`) and percentiles compare only parts stocked by the two partner shops, not every part ever made. Always read the raw benchmark score alongside the percentile.
- **TechFuelHQ PC Builder Parts Dataset (CC BY 4.0):** Attribution required — *TechFuelHQ PC Builder Parts Dataset (CC BY 4.0). https://techfuelhq.com/tools/pc-builder/*. Used only as a specification spot-check sample.
- **`docyx/pc-part-dataset` (MIT):** Repository is MIT-licensed; underlying specifications originate from PCPartPicker scraped data (US prices are never used).
- **`Jr23xd23/gpu-database` (Apache 2.0):** TechPowerUp-derived GPU specification supplement via `dbgpu`; theoretical compute figures are not used as benchmarks.
- **FPSHQ Open Data (CC BY 4.0 per site):** Used for gaming metrics only (`cpu_gaming`, `gpu_gaming`; GPU `bench_score` is modelled).
- **Blender Open Data (CC0 1.0 Universal / Public Domain):** Cycles render throughput (`cpu_mt`, `gpu_compute`); proxy for general multi-thread and compute workloads.
- **Partner Shop Price Lists:** Used strictly for academic study; not republished or used commercially. Every results view and export carries: `Prices as of [date], from [shop]. Availability is not checked.`
