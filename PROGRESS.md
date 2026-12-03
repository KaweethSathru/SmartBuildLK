# SmartBuildLK — Progress

Format: Section 22.9 of `SmartBuildLK_Build_Specification_v3.5.md`. Updated at the end of every step with **real** test output.

| Step | Status (not started / in progress / done / blocked) | Date | Tests (passed/failed) | Real results (numbers) | Blockers / questions for the user |
|---|---|---|---|---|---|
| 1 — Skeleton, config, types, synthetic data | done | 2026-12-01 | 112 passed / 0 failed / 0 skipped / 0 xfail (test_models 17, test_sample_data 24, test_config 52, test_structure 19); Python 3.14.4, pytest 9.2.0 | Sample catalogues (SYNTHETIC DATA): 111 rows per shop (cpu 22, cooler 10, motherboard 14, ram 8, ssd 10 = 6 m2_nvme + 4 sata_ssd, hdd 5, gpu 24, psu 8, case 10). Shared products 103/111 (92.8%), 8 unique per shop (cpu 20 shared + 2 unique, gpu 22 + 2). Shared-pair price differences: 21/103 identical (20.4%), median 2.18%, max 8.59%, 4 pairs > 5%. Pooled distinct benchmark keys: cpu_gaming 24, cpu_mt 23, gpu_gaming 23, gpu_compute 22 (all >= 20). GPU chips per shop: 21. Small K-Means-skip fixture: 6 CPUs + 6 GPUs. All 11 trap rows present in both shops. App header and banner show "SYNTHETIC DATA" (Streamlit AppTest). Full output: `reports/step1_pytest_output.txt` | Approved by user. |
| 2 — Data loading and dataset audit | done | 2026-12-01 | 121 passed / 0 failed / 0 skipped / 0 xfail (test_config 52, test_data_loader 9, test_models 17, test_sample_data 24, test_structure 19); Python 3.14.4, pytest 9.2.0 | Executed `notebooks/01_dataset_audit.ipynb` (12 code cells, 0 errors) and saved `reports/source_register.csv` (7 sources). Section 23.1 reproduced exactly: Shop A 287 rows, Shop B 289 rows, 269 in both, 307 unique. Benchmark coverage: `cpu_gaming` 39/42 (92.9%), `cpu_mt` 31/42 exact (73.8%), `gpu_gaming` 33/33 (100%), `gpu_compute` 33/33 (100%). Full output: `reports/step2_pytest_output.txt`. | Approved by user (Option c: allow Intel non-F -> F/KF sibling mapping for Blender `cpu_mt` + Step 6 fallback for remaining 6). |
| 3 — Cleaning, matching, catalogues (Checkpoint 1) | done | 2026-12-01 | 128 passed / 0 failed / 0 skipped / 0 xfail (test_config 52, test_data_loader 9, test_models 17, test_sample_data 24, test_shop_files 7, test_structure 19); Python 3.14.4, pytest 9.2.0 | Built `src/prices.py`, `src/matching.py`, executed `notebooks/02_cleaning_and_matching.ipynb` (0 errors), wrote `data/processed/catalogue_shop_a.csv` (287 rows) & `catalogue_shop_b.csv` (289 rows) with exact Section 22.2 columns (`load_catalogue(..., "real")` verified), `data/processed/data_dictionary.md`, interim price CSVs, `match_review_sheet.csv` (307 rows), and 4 manual-entry templates. Full output: `reports/step3_pytest_output.txt`. | Approved by user at Checkpoint 1 (keep `DATA_SOURCE = "sample"` during core dev). |
| 4 — Market reference set and exploratory analysis | done | 2026-12-02 | 133 passed / 0 failed / 0 skipped / 0 xfail (test_config 52, test_data_loader 9, test_models 17, test_reference_set 5, test_sample_data 24, test_shop_files 7, test_structure 19); Python 3.14.4, pytest 9.2.0 | Implemented `src/reference_set.py` (`build_reference_set`), wrote `data/processed/market_reference_set.csv` (92 rows) & `data/interim/market_reference_set_real_preview.csv` (105 rows), executed `notebooks/03_exploratory_analysis.ipynb` (0 errors, 4 figures). Full output: `reports/step4_pytest_output.txt`. | Approved by user. |
| 5 — Tiers (Checkpoint 2) | done | 2026-12-02 | 142 passed / 0 failed / 0 skipped / 0 xfail (test_config 52, test_data_loader 9, test_models 17, test_reference_set 5, test_sample_data 24, test_shop_files 7, test_structure 19, test_tiers 9); Python 3.14.4, pytest 9.2.0 | Implemented `src/tiers.py`, populated sample catalogue tiers & real previews, saved 8 K-Means joblib models + `models/tier_band_edges.json`, executed `notebooks/04_cpu_gpu_tiers.ipynb` (0 errors, `fig_05`, `fig_06`). Full output: `reports/step5_pytest_output.txt`. | Approved by user at Checkpoint 2 (`TIER_METHOD = "percentile_bands"` confirmed). |
| 6 — ML-3 go/no-go | done | 2026-12-02 | 147 passed / 0 failed / 0 skipped / 0 xfail (test_config 52, test_data_loader 9, test_ml3_regression 5, test_models 17, test_reference_set 5, test_sample_data 24, test_shop_files 7, test_structure 19, test_tiers 9); Python 3.14.4, pytest 9.2.0 | Go/No-Go: GO (`cpu_mt` `n=171`, `gpu_compute` `n=95`). `cpu_mt` proxy ACCEPTED (`rho=0.9160` wider / `0.9213` shop). Executed `notebooks/05_regression_and_optional_mlp.ipynb` (0 errors, `fig_07`). Full output: `reports/step6_pytest_output.txt`. | Approved by user. |
| 7 — Rules and power | done | 2026-12-02 | 160 passed / 0 failed / 0 skipped / 0 xfail (test_config 52, test_data_loader 9, test_ml3_regression 5, test_models 17, test_reference_set 5, test_rules_and_power 13, test_sample_data 24, test_shop_files 7, test_structure 19, test_tiers 9); Python 3.14.4, pytest 9.2.0 | Implemented pure `src/rules.py` (R1-R10, `compatible_parts`) and `src/power.py` (`estimate_peak_w`, `psu_load`, `recommended_psu_w`). Full output: `reports/step7_pytest_output.txt`. | Approved by user. |
| 8 — Scoring | done | 2026-12-02 | 170 passed / 0 failed / 0 skipped / 0 xfail (test_config 52, test_data_loader 9, test_ml3_regression 5, test_models 17, test_reference_set 5, test_rules_and_power 13, test_sample_data 24, test_scoring 10, test_shop_files 7, test_structure 19, test_tiers 9); Python 3.14.4, pytest 9.2.0 | Implemented pure `src/scoring.py` (`gpu_required`, `weights_for`, `metrics_needed`, `is_eligible`, `targets_for`, `suitability`, `balance_indicator`). Full output: `reports/step8_pytest_output.txt`. | Approved by user. |
| 9 — Optimiser for one shop (Checkpoint 3) | done | 2026-12-02 | 178 passed / 0 failed / 0 skipped / 0 xfail (test_config 52, test_data_loader 9, test_ml3_regression 5, test_models 17, test_optimizer 6, test_optimizer_property 2, test_reference_set 5, test_rules_and_power 13, test_sample_data 24, test_scoring 10, test_shop_files 7, test_structure 19, test_tiers 9); Python 3.14.4, pytest 9.2.0 | Implemented OR-Tools CP-SAT `src/optimizer.py`; 60 reqs x 2 shops = 120 optimal solves, 0 rule/budget/storage/shop violations. Full output: `reports/step9_pytest_output.txt`. | Approved by user at Checkpoint 3. |
| 10 — Recommender | done | 2026-12-02 | 186 passed / 0 failed / 0 skipped / 0 xfail (test_config 52, test_data_loader 9, test_ml3_regression 5, test_models 17, test_optimizer 6, test_optimizer_property 2, test_recommender 8, test_reference_set 5, test_rules_and_power 13, test_sample_data 24, test_scoring 10, test_shop_files 7, test_structure 19, test_tiers 9); Python 3.14.4, pytest 9.2.0 | Implemented `src/recommender.py` (`recommend`, `budget_list`, `what_if`, `fix_build`, `ssd_only_fallback`). Full output: `reports/step10_pytest_output.txt`. | Approved by user. |
| 11 — Explanations | done | 2026-12-02 | 192 passed / 0 failed / 0 skipped / 0 xfail (test_config 52, test_data_loader 9, test_explain 6, test_ml3_regression 5, test_models 17, test_optimizer 6, test_optimizer_property 2, test_recommender 8, test_reference_set 5, test_rules_and_power 13, test_sample_data 24, test_scoring 10, test_shop_files 7, test_structure 19, test_tiers 9); Python 3.14.4, pytest 9.2.0 | Implemented template-based `src/explain.py` (`explain(rec)` + `part_help_texts()`). Full output: `reports/step11_pytest_output.txt`. | Approved by user. |
| 12 — Dashboard and export (Checkpoint 4) | done | 2026-12-02 | 196 passed / 0 failed / 0 skipped / 0 xfail (test_config 52, test_data_loader 9, test_explain 6, test_export_and_app 4, test_ml3_regression 5, test_models 17, test_optimizer 6, test_optimizer_property 2, test_recommender 8, test_reference_set 5, test_rules_and_power 13, test_sample_data 24, test_scoring 10, test_shop_files 7, test_structure 19, test_tiers 9); Python 3.14.4, pytest 9.2.0 | Implemented `src/export.py` (CSV + ReportLab PDF) and UI-only Streamlit dashboard in `app/app.py`. Full output: `reports/step12_pytest_output.txt`. | Approved by user at Checkpoint 4. |
| 13 — Evaluation and README | done | 2026-12-02 | 198 passed / 0 failed / 0 skipped / 0 xfail (test_config 52, test_data_loader 9, test_explain 6, test_export_and_app 4, test_ml3_regression 5, test_models 17, test_optimizer 6, test_optimizer_property 2, test_recommender 8, test_reference_set 5, test_rules_and_power 13, test_sample_data 24, test_scoring 10, test_shop_files 7, test_step13_docs_and_eval 2, test_structure 19, test_tiers 9); Python 3.14.4, pytest 9.2.0 | Executed `notebooks/06_evaluation.ipynb` (0 errors, saved `reports/fig_08_eval_budget_suitability.png` & `fig_09_eval_storage_and_runtime.png`) and wrote complete `README.md` (Section 20 + Section 19 attributions). Real results (SYNTHETIC DATA): 10/10 single-rule fault builds (`R1`-`R10`) caught; 120/120 CP-SAT solves optimal with **0 rule/budget/storage/shop violations** (solve time median `0.0292s`, p95 `0.1530s`, max `0.2581s`); Baselines (Gaming 1080p, LKR 450k): CP-SAT `0.8090` (100% valid) vs All-Money-on-GPU `0.6802`, Random Sampling `0.4513` (only `4.2%` valid), Cheapest Compatible `0.0921`; Storage mode min HDD premium LKR `14,950-15,500`; Two-shop tolerance `0%/2%/5%` Shop A/B = `17/43`, `18/42`, `19/41`; Balance gap `20/30/40` shifts `4/60` (20 vs 30) and `8/60` (30 vs 40) builds; RQ6 Video Editing vs Gaming differs in CPU on 4/5 budgets (`0.87-0.97` vs `0.49-0.64` video suitability). All 6 research questions answered. Full output: `reports/step13_pytest_output.txt`. | Approved by user. |
| 14 — Optional (MLP, ML-4) | done | 2026-12-02 | 200 passed / 0 failed / 0 skipped / 0 xfail (test_config 52, test_data_loader 9, test_explain 6, test_export_and_app 4, test_ml3_regression 7, test_models 17, test_optimizer 6, test_optimizer_property 2, test_recommender 8, test_reference_set 5, test_rules_and_power 13, test_sample_data 24, test_scoring 10, test_shop_files 7, test_step13_docs_and_eval 2, test_structure 19, test_tiers 9); Python 3.14.4, pytest 9.2.0 | **DL-1 `MLPRegressor(64,32)`** (`early_stopping=True`, `StandardScaler` target) added to `src/ml3_regression.py` & re-executed in `05_regression_and_optional_mlp.ipynb` (0 errors, updated `fig_07`): `cpu_mt` random `R²=0.8010, MAE=49.60` (5-seed `0.8077±0.1286`) vs RF `0.9169` & Linear `0.8815`; `cpu_mt >=2024` `R²=0.7510` (5-seed `0.7142±0.0429`) vs Linear `0.7155` & RF `0.6502`; `gpu_compute` random `R²=0.7547` (5-seed `0.7815±0.0152`) vs Linear `0.7872` & RF `0.6629`; `gpu_compute >=2024` `R²=-0.0544` (5-seed `0.3787±0.4371`) vs Linear `0.7202`. **ML-4 Compatibility Classifier** added & re-executed in `06_evaluation.ipynb` (0 errors; 2,000 sample builds, `18.7%` compatible, 75/25 split): `LogisticRegression` Acc `0.8180`, Prec `0.5172`, Rec `0.3226`, F1 `0.3974`, **FPR `6.88%` (28/407)**; `RandomForestClassifier` Acc `0.8920`, Prec `0.9535`, Rec `0.4409`, F1 `0.6029`, **FPR `0.49%` (2/407, approving LGA1700 CPUs on AM4/AM5 boards)**; vs `rules.py + CP-SAT` **FPR `0.00%` (0/407)**. AST test confirms zero app/core dependency on `ml3_regression` or `MLPRegressor`. Full output: `reports/step14_pytest_output.txt`. | Approved by user. |
| Real-Data Cutover (`DATA_SOURCE = "real"`) | done | 2026-12-03 | 200 passed / 0 failed / 0 skipped / 0 xfail (in `28.59s`, Python 3.14.4, pytest 9.2.0) | Populated **137 / 137** verified manufacturer rows in `data/manual_entry/*.csv` (`date_verified = 2026-12-03`: 42 CPUs, 25 motherboards, 33 GPUs, 37 cases), merged cleanly via `src.matching` (`spec_source = "manufacturer_manual"`, `match_status = "verified"`), rebuilt active `data/processed/market_reference_set.csv` (**105 rows**: `cpu_gaming=39, cpu_mt=34, gpu_gaming=16, gpu_compute=16`), populated `percentile_bands` tiers directly in `catalogue_shop_a.csv` (287) & `catalogue_shop_b.csv` (289), switched `DATA_SOURCE = "real"` in `src/config.py`, and re-executed `notebooks/06_evaluation.ipynb` (0 errors). Live real CP-SAT builds solve optimally across all 6 uses & both storage modes (`ssd_only` min LKR 141,500–189,000; `ssd_hdd` min LKR 181,000–228,500) with **0 rule violations**. Full output: `reports/real_data_pytest_output.txt`. | Approved by user. |
| Motherboard `board_class` & Rule `R11` (Platform Balance) | done | 2026-12-03 | 242 passed / 0 failed / 0 skipped / 0 xfail (in `49.68s`, Python 3.14.4, pytest 9.2.0; incl. 37 new `test_platform_balance.py` checks + 120/120 property harness + 11/11 `R1`-`R11` fault checks) | Added derived `(socket, chipset) -> board_class` (`1`=Entry, `2`=Mainstream, `3`=High-End; unknown=`None`) in `config`/`data_loader`/`matching`/`sample_data`: **59/59** unique real motherboards assigned (`class 1: 13`, `class 2: 31`, `class 3: 15`, `0` missing) and **28/28** sample motherboards assigned. Implemented `rules.required_min_board_class` & Rule `R11` (`pass`/`fail`/shop-constrained `warning`/`unverified` + `compatible_parts`), `scoring.target_board_class`, pairwise `board_class` CP-SAT objective term in `optimizer.py`, and `explain.platform_balance_note` in `explain.py` & `app/app.py`. Real live builds: `7600X3D @ LKR 525k` selects `MSI PRO B650M-P` (class `2`, `LKR 496,500`, never `A620AM-HVS`); `9800X3D @ LKR 700k/875k/1.2M` `best_performance` & `upgrade_friendly` select `MSI MAG X870E TOMAHAWK WIFI` (class `3`); `best_value` selects class `1` (`A520`) for class-1 `Ryzen 5 5600G` and stays on class `2` (`B650`) at `875k` without overpaying. Full output: `reports/board_class_r11_pytest_output.txt`. | Approved by user. |
| Cooler Rule `R12` (Thermal Balance) & CPU-Neutral Cooler Capacity | done | 2026-12-03 | 255 passed / 0 failed / 0 skipped / 0 xfail (in `53.32s`, Python 3.14.4, pytest 9.2.0; incl. 7 new config checks, 6 new `test_thermal_balance.py` checks, 120/120 property harness + 12/12 `R1`-`R12` fault checks) | Added Rule **`R12 — Thermal Balance`** (`COOLER_HIGH_CPU_MIN_W = 220`, `COOLER_HIGH_CPU_POWER_W = 105`) and `rules.required_min_cooler_w` (`pass`/`fail`/shop-constrained `warning`/`unverified` + `compatible_parts`), keeping `R7` unchanged and `data/raw/` untouched. Added CPU-neutral cooler capacity bonus (`COOLER_CAPACITY_CAP_W = 270`, `BEST_PERF = 30`, `UPGRADE = 50`, `BEST_VALUE = 0`) and `COOLING_HEADROOM_WEIGHT_BEST_VALUE = 0` in `optimizer.py`, plus `explain.thermal_balance_note` surfaced in `explain.py` and `app/app.py` (`Balance` tab). Real live builds: `7600X3D @ 525k` locked (`best_performance`, Shop B) picks `GAMDIAS BOREAS P1 720 BLACK` (`270 W`, LKR `24,500`); `525k` unlocked `best_performance` picks `7800X3D` + `BOREAS M1-620 ARGB` (`260 W`, LKR `14,000`); `700k`/`875k`/`1.2M` `best_performance` pick `9800X3D` + `BOREAS P1 720 BLACK` (`270 W`, LKR `24,500`); `best_value` at `525k`/`875k`/`1.2M` picks `RAIDMAX AM1204 DIGITAL` (`230 W`, LKR `10,000`–`10,500`) without overpaying; entry `<=65 W` non-X/non-K CPUs (`5600G`, `i3-10100`) in `180k` Office `best_value` remain free to pick `BOREAS E1-210 LITE` (`200 W`, LKR `5,000`). Full output: `reports/thermal_balance_r12_pytest_output.txt`. | None. Ready for optional-GPU UI/logic task when directed. |

---

## Checkpoint 1 Summary (after Step 3, 2026-12-01)

### Real-Catalogue Eligibility Coverage Table (Before Manual Entry)
| Slot | Shop A (eligible / total) | Shop B (eligible / total) | Missing Critical Fields / Notes |
|---|---:|---:|---|
| `cpu` | 0 / 39 | 0 / 39 | `processor_power_w` missing on all (Priority 1 manual entry) |
| `cooler` | 25 / 25 | 16 / 16 | None (all verified from shop file) |
| `motherboard` | 34 / 59 | 34 / 56 | `form_factor` missing (A: 23, B: 20); `memory_type` missing (3 LGA1700 boards) — Priority 2 |
| `ram` | 32 / 32 | 32 / 32 | None |
| `ssd` | 16 / 17 | 21 / 22 | 1 SSD is 128 GB (< `MIN_PRIMARY_SSD_GB = 250`); SATA SSDs also need verified case 2.5" bays |
| `hdd` | 10 / 10 | 15 / 15 | Includes 7 surveillance HDDs (SkyHawk/Purple); requires verified case 3.5" bays for `ssd_hdd` |
| `gpu` | 0 / 28 | 0 / 33 | `board_power_w` and `length_mm` missing on all (Priority 3 manual entry) |
| `psu` | 42 / 42 | 40 / 40 | None |
| `case` | 35 / 35 (NVMe-only) | 36 / 36 (NVMe-only) | `drive_bays_3_5` (0/37) and `drive_bays_2_5` (0/37) missing — Priority 4 (blocks `ssd_hdd` and SATA SSDs) |

### What the User Should Check at Checkpoint 1
1. **Manual-entry templates (`data/manual_entry/`):** Priority 1 `01_cpus_manual_entry.csv` (42 rows), Priority 2 `02_motherboards_manual_entry.csv` (25 rows), Priority 3 `03_gpus_manual_entry.csv` (33 rows), Priority 4 `04_cases_manual_entry.csv` (37 rows). Until verified manufacturer values are filled, development continues on `DATA_SOURCE = "sample"`.
2. **Flagged price differences (> 8%):** 2 coolers in `data/interim/shop_price_comparison.csv` — `ANTEC A35 FRGB AIR CPU COOLER` (Shop A LKR 5,500 vs Shop B LKR 6,000; 8.33%) and `GAMDIAS BOREAS E1-210 LITE CPU AIR COOLER` (Shop A LKR 5,000 vs Shop B LKR 4,500; 10.00%).
3. **RapidFuzz match review sheet:** `data/interim/match_review_sheet.csv` (307 unique items) is ready for manual accept/reject review; no unverified dataset values were auto-filled into critical fields.
4. **Surveillance HDDs:** 7 drives (4 Seagate SkyHawk, 3 WD Purple) are kept as `hdd` per Section 22.10; confirm whether to keep or exclude them.
5. **Motherboard form-factor name hints:** 36 boards inferred as `Micro ATX` from chipset `M` suffix (`spec_source = derived_name_hint`); Section 23.3 recommends spot-checking ≥10 against manufacturer pages.

---

## Checkpoint 2 Summary (after Step 5, 2026-12-02)

### Tier Method Comparison & Stability (Real Executed Numbers from `04_cpu_gpu_tiers.ipynb`)
| Dataset | Metric | `n` | K-Means Features | `is_1d` | Best `k` (Sil) | ARI vs Bands | Drop-1-Shop Changes (Bands / KM) | Drop-1-Shop Pct Delta (Med / Max) | Bootstrap Tier Change % (Bands / KM) |
|---|---|---:|---|---:|---:|---:|---|---|---|
| sample | `cpu_gaming` | 24 (KM: 23) | score + cores, threads, power | No | 2 (0.550) | 0.243 | 3/44 / 2/42 | 1.5 / 4.4 | 10.5% / 3.0% |
| sample | `cpu_mt` | 23 (KM: 22) | score + cores, threads, power | No | 2 (0.651) | 0.423 | 2/42 / 0/40 | 1.8 / 4.4 | 13.8% / 2.5% |
| sample | `gpu_gaming` | 23 | score + vram, power | No | 3 (0.498) | 0.301 | 1/42 / 0/42 | 1.9 / 4.4 | 12.5% / **36.9%** |
| sample | `gpu_compute` | 22 | score + vram, power | No | 2 (0.541) | 0.076 | 3/40 / **10/40** | 1.6 / 4.3 | 10.5% / **19.2%** |
| real_preview | `cpu_gaming` | 39 | score only | **Yes** | 2 (0.632) | 0.530 | 0/73 / 0/73 | 0.7 / 2.1 | 10.8% / 7.8% |
| real_preview | `cpu_mt` | 34 | score only | **Yes** | 2 (0.696) | 0.415 | 4/64 / 0/64 | 1.0 / 3.2 | 12.1% / 6.3% |
| real_preview | `gpu_gaming` | 16 | score only | **Yes** | 2 (0.630) | 0.308 | 1/31 / 0/31 | 0.0 / 5.6 | 14.9% / *skipped (n<15)* |
| real_preview | `gpu_compute` | 16 | score only | **Yes** | 2 (0.659) | 0.156 | 1/31 / 0/31 | 0.0 / 5.6 | 14.7% / *skipped (n<15)* |

### What the User Should Check at Checkpoint 2
1. **Primary tier method decision:** Confirm keeping `TIER_METHOD = "percentile_bands"` (`TIER_BAND_EDGES = (33, 67)`, `TIER_TIE_TOLERANCE_PCT = 1%`) as primary — K-Means collapses to 1-D on real data, prefers `k=2`, is unstable when `k` flips (`36.9%` on sample `gpu_gaming`), and cannot run on real GPU bootstrap resamples (`n=16` drops below 15).
2. **Tier labels (Entry / Mid / High):** Review the real-preview score ranges in `notebooks/04_cpu_gpu_tiers.ipynb` before we use Entry / Mid / High labels in Step 11 explanations and Step 12 UI.
3. **Saved artifacts:** `models/tier_band_edges.json`, 8 `models/kmeans_*.joblib` comparison files, `reports/fig_05_tier_feature_correlations.png`, and `reports/fig_06_tier_comparison_and_stability.png`.

---

## Checkpoint 3 Summary (after Step 9, 2026-12-02)

### Zero-Violations Property Harness (Section 22.8)
- **Generated requests:** 60 diverse requests (`RANDOM_SEED = 42`) spanning all 6 use cases + multi-use combinations, 3 budget multipliers (`1.0x`, `1.5x`, `2.5x` of `min_feasible_price`), both storage modes (`ssd_only`, `ssd_hdd`), all 3 styles (`best_performance`, `best_value`, `upgrade_friendly`), and brand filters.
- **Total CP-SAT solves:** `120` (60 requests x 2 sample shops, `TEST_SOLVE_MAX_DETERMINISTIC_TIME = 5s`).
- **Results:**
  - `optimal` status: **120 / 120**
  - Rule violations (`fail` or `unverified` from `rules.check_build`): **0**
  - Budget violations (`total_price > budget_lkr`): **0**
  - Storage-mode violations (HDD presence vs `storage_mode`): **0**
  - Mixed-shop violations: **0**
- **Invalid hand-made build harness:** 10/10 deliberate single-rule faults (`R1`–`R10`) caught cleanly by their respective rule.

### What the User Should Check at Checkpoint 3
1. **Zero-violations property harness:** All 120 solves completed optimally in 6.19s with 0 violations across rules, budget, storage mode, and shop boundaries.
2. **Design choices in `DECISIONS.md` (Step 9):** exact integer `price_int` linearisation + `100x` scaling of secondary/penalty terms in `best_value` style, keyword-only `max_deterministic_time` parameter, and auto-fix rule-probe explanations.
3. **Readiness for Step 10 (`recommender.py`):** Two-shop comparison rule, `budget_list`, `what_if`, `fix_build`, and labelled `ssd_only_fallback`.

---

## Checkpoint 4 Summary (after Step 12, 2026-12-02)

### Dashboard & Export Verification
- **Export (`src/export.py`):** CSV (`to_csv`) and ReportLab PDF (`to_pdf`) verified in `tests/test_export_and_app.py`: valid non-empty files, `hdd` row present ONLY in `ssd_hdd` mode, mandatory footer (`"Prices as of [date], from [shop]. Availability is not checked."`) present in both CSV and PDF, plus TechFuelHQ CC BY 4.0 and Section 19 attributions in PDF.
- **Dashboard (`app/app.py`):** Verified via Streamlit `AppTest` with zero exceptions:
  - `SYNTHETIC DATA` title & warning banner shown while `DATA_SOURCE = "sample"`.
  - Exact Section 22.7 sidebar input order (selection widgets only; zero free text / typed budgets).
  - All 9 required `st.session_state` keys present (`request`, `recommendation`, `chosen_shop`, `builds`, `locks`, `storage_mode`, `fallback_offer`, `last_changes`, `data_source`).
  - `SSD only` hides `HDD size` selectbox and `Bulk HDD` build row; switching to `SSD + HDD (Mixed)` re-runs and displays both.
  - All 7 tabs implemented (`Compatibility`, `Power`, `Balance`, `Shops`, `Charts` with 5 Plotly figures, `Explanations` + Beginner Help Guide, `Data coverage`) + mandatory footer & attributions.
  - AST audit confirmed zero forbidden ML/optimiser imports (`ortools`, `sklearn`, `optimizer`, `tiers`, `reference_set`, `matching`) and zero business rules inside `app/app.py`.

### What the User Should Check at Checkpoint 4
1. **Interactive review (optional):** Run `.\.venv\Scripts\streamlit.exe run app/app.py` to inspect the live UI, edit dropdowns, locks, Auto-fix, What-if, Plotly charts, and CSV/PDF downloads.
2. **UI-only architecture:** Confirm `app/app.py` purity and the Step 12 `DECISIONS.md` notes.
3. **Next step:** Approve proceeding to **Step 13 — Evaluation and README** (`notebooks/06_evaluation.ipynb`, baseline comparisons, sensitivity analyses, and full `README.md`).

---

## Final Project Status (Steps 1–14 + Real-Data Cutover Complete, 2026-12-03)
- **Automated Verification:** **200 passed / 0 failed / 0 skipped / 0 xfail** in `28.59s` (`pytest -v`, saved in `reports/real_data_pytest_output.txt`).
- **Notebooks:** All 6 notebooks (`01_dataset_audit.ipynb` through `06_evaluation.ipynb`) executed cleanly end-to-end with 0 errors, generating Figures `fig_01`–`fig_09`.
- **Architecture & Independence:** Pure-Python domain logic strictly in `src/`; UI-only Streamlit dashboard in `app/app.py` with zero business rules and zero dependency on optional ML-3 / DL-1 / ML-4 models (verified via AST tests).
- **Data Mode:** Active **`DATA_SOURCE = "real"`** backed by 137/137 manufacturer-verified manual entries (`date_verified = 2026-12-03`), 105-row pooled `market_reference_set.csv`, and populated `percentile_bands` tiers across Shop A (287 parts) and Shop B (289 parts).

### Final Real-Catalogue Eligibility Summary (Post-Manual-Entry, `ssd_hdd` Mode)
| Slot | Shop A (eligible / listed) | Shop B (eligible / listed) | Notes |
|---|---:|---:|---|
| `cpu` | 36 / 39 (Gaming) · 33 / 39 (Prod.) | 37 / 39 (Gaming) · 34 / 39 (Prod.) | 39/39 verified hardware specs; exclusions are solely CPUs absent from FPSHQ (3 / 2) or Blender (6 / 5) |
| `cooler` | 25 / 25 | 16 / 16 | 100% eligible |
| `motherboard` | 59 / 59 | 56 / 56 | 100% eligible |
| `ram` | 32 / 32 | 32 / 32 | 100% eligible |
| `ssd` | 16 / 17 | 21 / 22 | 1 SSD is 128 GB (`< MIN_PRIMARY_SSD_GB = 250`) |
| `hdd` | 10 / 10 | 15 / 15 | 100% eligible |
| `gpu` | 28 / 28 | 33 / 33 | 100% eligible (`length_mm`, `board_power_w`, `recommended_psu_w`, benchmarks) |
| `psu` | 42 / 42 | 40 / 40 | 100% eligible |
| `case` | 35 / 35 | 36 / 36 | 100% eligible (`drive_bays_3_5` & `drive_bays_2_5` verified; `SSD + HDD` fully unlocked) |
