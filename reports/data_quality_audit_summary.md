# SmartBuildLK — Section A.4 Data Quality Human Audit Summary

- **Total Audited Records:** `103` (`0` blank auditor cells; `all_complete = True`)
- **Audit Dates (normalised):** Matching `2026-12-26`, Manual Entry `2026-12-25`, Motherboard Hints `2026-12-26`
- **Evidence Integrity:** All 3 human-audit CSVs under `data/evaluation/` are kept strictly immutable (Excel `M/D/YYYY` date cells normalised in memory only).

## Headline Accuracy & 95% Wilson Confidence Intervals

| Audit Sheet | `n` | Metric | Exact | Accuracy | 95% Wilson CI |
|---|---:|---|---:|---:|---|
| `audit_matching_60.csv` | 60 | Strict match accuracy | 58 / 60 | 96.67% | [88.64%, 99.08%] |
| `audit_matching_60.csv` | 60 | Material accuracy (excl. benign compute-equivalent `M020`) | 59 / 60 | 98.33% | [91.14%, 99.71%] |
| `audit_manual_entry_20pct.csv` | 28 | **Revised** hardware-specs accuracy | 26 / 28 | 92.86% | [77.35%, 98.02%] |
| `audit_manual_entry_20pct.csv` | 28 | **Revised** all-fields accuracy (incl. `source_url`) | 23 / 28 | 82.14% | [64.41%, 92.12%] |
| `audit_manual_entry_20pct.csv` | 28 | Original audit: hardware specs (superseded) | 28 / 28 | 100.00% | [87.94%, 100.00%] |
| `audit_manual_entry_20pct.csv` | 28 | Original audit: all fields (superseded) | 25 / 28 | 89.29% | [72.80%, 96.29%] |
| `audit_mobo_name_hints.csv` | 15 | Motherboard form-factor name-hint accuracy | 15 / 15 | 100.00% | [79.61%, 100.00%] |

**Use the revised manual-entry figures.** On 2026-12-28 a later review found 2 wrong hardware values in rows the human audit had marked correct:

| Audit row | Product | Field | Recorded | Corrected |
|---|---|---|---|---|
| `ME008` | Intel Core Ultra 7 270K Plus | cores, threads | 8 cores, 16 threads | 24 cores, 24 threads |
| `ME023` | Corsair 3200D RS ARGB | max_cooler_height_mm, source_url | 170 mm (the link opened a different case) | 165 mm |

The review checked source links and did not re-check every hardware field, so these figures count known errors only and could still be too high. Both values are corrected in `data/manual_entry/`. The published snapshots `2026-11-14_1` and `2026-12-16_1` keep the old values, because published snapshots are not edited.

## Breakdowns (original audit marks)

- **Matching by slot:** `case` 7/7, `cooler` 5/5, `cpu` 6/8, `gpu` 7/7, `hdd` 3/3, `motherboard` 12/12, `psu` 8/8, `ram` 6/6, `ssd` 4/4
- **Matching by `match_method`:** `derived_table` 18/20, `parsed_name` 28/28, `shop_file` 12/12
- **Matching by `match_status`:** `derived` 7/7, `parsed` 21/21, `verified` 30/32
- **Manual entry by file:** `01_cpus_manual_entry.csv` 5/8, `02_motherboards_manual_entry.csv` 5/5, `03_gpus_manual_entry.csv` 7/7, `04_cases_manual_entry.csv` 7/7, `05_ml3_features_manual_entry.csv` 1/1
- **Motherboard hint URLs verified:** `15/15` valid `http://`/`https://` manufacturer URLs (`0` invalid).

## Root-Cause Trace & Post-Audit Remediation

1. **`M016` (`AMD RYZEN 5 PRO 8600G`, `wrong_model` — material):** In published snapshots `2026-11-14_1` and `2026-12-16_1`, `src/ml3_apply.py` deduplicated estimated benchmark keys by 8-feature signature (`feature_sig_to_key`), causing `PRO 8600G` to inherit `est:amd ryzen 5 8500g ...` because both CPUs share the exact 8 ML-3 features (`release_year=2024, cores=6, threads=12, boost=5.0, l3=16, vcache=0, tdp=65, brand=AMD`). **Fix (Option A):** Updated `src/ml3_apply.py` so every distinct normalised product receives its own `est:<norm_name>` key in future snapshots (identical SKUs across Shop A & Shop B still share one key), while leaving published snapshots `2026-11-14_1` and `2026-12-16_1` immutable for Step 22B reproducibility. **Model limitation:** Because ML-3's 8 features do not encode hybrid-core microarchitecture (`Zen 4` vs `Zen 4c`), `8500G` (`2×Zen4 + 4×Zen4c`) and `PRO 8600G` (`6×Zen4`) still receive the same linear point prediction (`194.3`, 80% interval `[99.5, 289.1]`).
2. **`M020` (`INTEL CORE ULTRA 5 245K`, `wrong_suffix` — benign):** Intentional Step 2 `INTEL_SIBLING_BLENDER_MAP` mapping (`245K -> 245KF`) in `src/matching.py` because raw Blender Open Data lists only `245KF` (`333.01`). `cpu_gaming` matches exact `245K` (`6710.0`), `integrated_graphics = True` comes from `01_cpus_manual_entry.csv` (so Rule `R8` is unaffected), and `K`/`KF` share identical compute silicon.
3. **`ME001`, `ME002`, `ME006` (`01_cpus_manual_entry.csv`, `source_url`-only):** The auditor flagged only links and marked all 28 hardware rows correct; the later review above found 2 of those rows wrong. The 3 broken/wrong manufacturer URLs (rows 3, 5, 37) were updated in `data/manual_entry/01_cpus_manual_entry.csv` (preserving `date_verified = 2026-12-03`).
4. **Motherboard Name-Hint Scope Limitation:** All 15 sampled derived_name_hint motherboards (and all 34 in the real catalogue population) are Micro ATX inferred via the chipset M-suffix rule; ATX and Mini-ITX boards are verified separately via manufacturer manual entry.
