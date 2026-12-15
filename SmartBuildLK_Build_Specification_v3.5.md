# SmartBuildLK — Build Specification v3.5 (final project plan, for Google Antigravity)

> Put this file in the project root. Treat it as the single source of truth for what to build.
> Sections marked **[ASSUMPTION]** are defaults chosen to fill gaps; keep them in `config.py` so they can be changed.

## START HERE (read this before anything else)

1. **Three sections control the build:** Section 0 (rules), **Section 17 (build order and gates)** and **Section 22 (binding technical contract: names, columns, function signatures, numbers)**. Sections 1–16 and 18–21 are the requirements that those three sections point to. **Section 23 records what the real shop files contain**; Steps 2 and 3 must reproduce its numbers.
2. **Never start coding from Section 17 alone.** Each step in Section 17 lists the sections you must **re-read first**. Re-read them from the file; do not rely on memory.
3. **Conflicts:** Section 22 wins on names, columns, signatures and numbers. The numbered requirement sections win on behaviour. If something is still unclear, write it in `DECISIONS.md` and ask the user (Section 0, rule 4).
4. **First action, before any code:** create `PROGRESS.md` and `DECISIONS.md` in the project root (formats in Section 22.9), then begin Section 17 at Step 1.
5. **Do not skip ahead.** Step N+1 starts only when Step N's "Done when" list is true and recorded in `PROGRESS.md` with real test output.

---

## 0. Instructions for the coding agent

1. **Read the whole file before writing code.** Build in the order given in Section 17.
2. **Never invent data.** Do not fabricate prices, specifications, benchmark scores or dataset field names. Inspect the real files first. If a file is missing, use the clearly labelled synthetic sample data (Section 5.8) and say so.
3. **Never treat a missing value as zero or as "compatible".** Missing critical values are flagged `unverified` (Section 9).
4. **Ask the user** when blocked by something only they can provide: shop price files, dataset downloads that fail, licence doubts, drive-bay or cooler data that cannot be found, or a decision not covered here.
5. **Keep modules separate and testable.** Pure-Python logic in `src/`, UI only in `app/app.py`. The UI must contain no business rules.
6. **Optional modules must never break the core app.** If an optional model or data file is absent, the app still runs.
7. After each module, write tests in `tests/` and run them. Report real results, not expected ones.
8. Use Python 3.10+. Pin dependencies in `requirements.txt`. Add type hints and short docstrings.
9. **Drive-bay, cooler-height and CPU-power data are partly manual-entry** (datasets often have gaps). Take them only from manufacturer pages, record URL + date, and never guess. A case with unknown 3.5" bay count cannot be used in `Mixed` mode (an SSD-only build can still use it if its 2.5" data is not needed, see R10).
10. **Follow the gates in Section 17.** Re-read the listed sections at the start of every step; do not start a step until the previous step's "Done when" list is true; stop at the four checkpoints.
11. **Section 22 is binding** for names, columns, signatures and numbers. Do not rename fields or change defaults without writing it in `DECISIONS.md`.
12. **Keep `PROGRESS.md` and `DECISIONS.md` current** (formats in 22.9). Record every choice the spec did not cover, and report real test results, not expected ones.

---

## 1. Product summary

**SmartBuildLK** is a Streamlit web app that recommends a complete, compatible **desktop PC build** for a chosen use and **LKR budget**, using price lists from **two Sri Lankan computer shops** (Shop A and Shop B). It builds one PC from each shop's catalogue (never mixing shops), checks compatibility, estimates power, scores suitability, explains the choice, lets the user edit/lock/auto-fix parts and exports the result.

It is an **academic decision-support prototype** for first-time PC builders. It does **not** guarantee game frame rates, check stock or availability, or cover every compatibility condition.

**User:** first-time builder with no hardware knowledge. All input is through **selection boxes only** (no free text, no typed budgets).

**Data science components (all required unless marked):**
- Data engineering: clean shop listings, match them to specifications and benchmarks.
- Data analysis and visualisation (notebooks + app charts).
- ML-1 / ML-2: CPU and GPU tiers per performance metric (gaming; multi-thread / compute) on the **shop-stocked market reference set**: **percentile bands (primary, core)**, with **K-Means as an evaluated alternative** (comparison component).
- ML-3: benchmark-score regression, trained on the wider dataset, mainly to estimate missing productivity scores (**planned, behind a data check; becomes core if the check passes**).
- DL-1: small MLP (**optional**). ML-4: budget-share model (**optional**).
- Constraint optimisation with OR-Tools CP-SAT.

---

## 2. Scope (fixed choices)

| Included | Excluded |
|---|---|
| Desktop parts: CPU, **air CPU cooler**, motherboard, RAM, **storage (primary SSD: M.2 NVMe or SATA; bulk HDD only when the user chooses `SSD + HDD`)**, GPU (where required), PSU, case | Laptops, prebuilt PCs, monitors, keyboards, mice, peripherals |
| Nvidia and AMD graphics cards (note: the supplied real shop files stock Nvidia GPUs only; UI dropdowns reflect loaded stock) | Other GPU vendors (e.g. Intel Arc) |
| **Air CPU coolers only** | Liquid cooling of any kind (AIO and custom/open-loop) |
| Six use cases; LKR budgets chosen from a list | Free-text requirements, typed budgets |
| Two dated local shop price lists | Live price scraping, stock status, availability |
| Rule-based compatibility, ML tiers, constraint optimisation | Claims that ML guarantees compatibility or real-world FPS |

**Not checked (out of scope, show as limitation only):** BIOS versions, chipset-generation support, PSU connector types, **motherboard M.2 slot / SATA port counts**, RAM-slot clearance under large air coolers, case airflow design.

**Simplifying assumptions (state in the report and in the app's "About" panel):**
- Every catalogue motherboard is assumed to have at least one M.2 slot and at least two SATA ports (enough for one primary SSD plus one HDD). Drive *bays* in the case **are** checked (R10).
- A CPU whose socket equals the motherboard socket is treated as compatible.

**Required slots per build (8 when a GPU is required, otherwise 7):** CPU, Cooler, Motherboard, RAM, **Primary storage (SSD)**, GPU (when required), PSU, Case.
**9th slot, controlled by the user's storage mode:** **Bulk storage (HDD)**. It exists only when the user selects `SSD + HDD (Mixed)`. In `SSD only` mode it is never included.

---

## 3. User inputs and flow

### 3.1 Inputs (selection widgets only)

The dashboard provides two top-level build modes via a mode selector (default: **`Auto Build`**):
- **`Auto Build` (default):** automated CP-SAT recommendation workflow (inputs and flow below, 100% unchanged).
- **`Manual Build` (Custom PC Builder):** interactive custom component picker drawing from a deduplicated unified catalogue of both shops, with live `R1`–`R13` validation and side-by-side single-shop comparison with automatic compatible substitutes (see Section 3.4).

#### Auto Build inputs
| Input | Widget | Rule |
|---|---|---|
| Uses | multiselect | Gaming; Video Editing and Content Creation; Programming (incl. data science); Office Work; Education and Study; General Use. At least one. |
| Gaming resolution | selectbox | Shown **only if Gaming is selected**: 1080p, 1440p, 4K |
| Budget (LKR) | select_slider or selectbox | Values start at the cheapest budget that gives a valid build for the chosen needs **and storage mode** (Section 11.7) |
| CPU brand | selectbox (optional) | Any / Intel / AMD (filtered to brands with eligible parts in loaded catalogues) |
| GPU brand | selectbox (optional) | Any / Nvidia / AMD; only brands that have at least one eligible GPU in the loaded catalogues are listed (the supplied shops stock Nvidia only) |
| **Storage mode** | selectbox | **`SSD only` / `SSD + HDD (Mixed)`**. Default `SSD only` **[ASSUMPTION]**. When Video Editing is selected, show a hint: "Video editing often needs a lot of storage; `SSD + HDD` adds cheap extra space." The hint never changes the selection automatically. |
| Primary SSD size | selectbox (optional) | Auto / 500 GB / 1 TB / 2 TB (values from catalogue) |
| HDD size | selectbox (optional) | Shown **only if Storage mode = `SSD + HDD`**: Auto / sizes available in the catalogue (e.g. 1 TB / 2 TB / 4 TB) |
| Build style | selectbox | Best Performance / Best Value |

Every build uses an air cooler, so there is no cooler-type input.

### 3.2 Flow (Auto Build)
1. **Select needs** → only relevant options appear.
2. **Select storage mode and budget.**
3. **Auto Build** → run the optimiser for Shop A and Shop B, apply the two-shop rule.
4. **Review** panels: compatibility, power load, performance balance, prices, budget shares, reasons.
5. **Edit** any part via a dropdown listing only compatible parts **from the chosen shop**; totals and checks recalculate. (Changing the storage mode is done with the Storage mode box, which re-runs the build; the edit dropdowns never add or remove the HDD slot.)
6. **Lock / Auto-fix:** lock parts to keep; press **Fix my build** after a conflict → re-optimise, keep locked parts where possible, explain every change.
7. **Export** PDF or CSV (parts, prices, shop, price date).

### 3.3 Features checklist
F1 selection-box input only · F2 Auto Build in one click · F3 price + budget share per part · F4 two build styles (Best Performance / Best Value) · F5 edit any part from compatible choices (same shop) · F6 soft locks + Auto-fix · F7 compatibility pass/warning/fail with reason · F8 power-load panel · F9 performance-balance indicator · F10 two-shop comparison (other shop's build viewable) · F11 "what if" advice at next budget step · F12 plain-language explanations · F13 charts (budget split, price vs benchmark, shop price differences) · F14 PDF/CSV export · **F15 user-chosen storage mode (SSD only / SSD + HDD)** · **F16 air-cooler fit explanation (socket, height, power)** · **F17 Manual Build (Custom PC Builder) with unified two-shop catalogue, Smart Compatibility Filter toggle, free storage choice (SSD only / HDD only / SSD + HDD), and side-by-side two-shop comparison with inline compatible substitutes**.

**Mandatory footer on every results view and export:** `Prices as of [date], from [shop]. Availability is not checked.`

### 3.4 Manual Build mode (Custom PC Builder)
Manual Build lets users pick components freely from a **unified, deduplicated two-shop catalogue** (`src/manual_builder.py`) and compare the finalised build across **Shop A** and **Shop B** side by side — **strictly single-shop per column, never mixing shops**:
1. **Unified Part Picker (guided top-to-bottom slot order):**
   `CPU` → `Motherboard` → `RAM` → `Air Cooler` → `GPU` *(optional: `"None (Use CPU Integrated Graphics)"`)* → `SSD` *(optional: `"None"`)* → `HDD` *(optional: `"None"`)* → `PSU` → `Case`.
   - Products stocked by both shops are merged by normalised product name (`prices.normalize_product_name`, Section 23.4 — yielding 307 unique unified SKUs across the supplied real catalogues: 269 `[Both Shops]`, 18 `[Shop A only]`, 20 `[Shop B only]`).
   - Each dropdown entry shows the product name, concise verified spec summary, LKR price (or `min–max` range across shops), and availability tag (`[Both Shops]`, `[Shop A only]`, `[Shop B only]`).
   - **Live Partial-Build Summary Bar** (`summarize_partial_selection`, reusing `src/power.py`): displayed prominently above the component pickers and updated live as each part is chosen — showing **Estimated Total (LKR)** (`min`–`max` across shops), **Draws About (W) + Suggested PSU (W)** (`BASE_SYSTEM_W` once ≥1 part is chosen + CPU sustained power + GPU board power + `HDD_EXTRA_W`, mapped to the smallest standard PSU covering `PSU_RECOMMEND_MARGIN_PCT` [130%] and any selected GPU's `recommended_psu_w`), and **Parts Chosen** count.
   - **Compact Per-Slot Search, Filters & Price Sorting** (`get_slot_filter_options`, `apply_slot_filters_and_sort`): each slot card includes a collapsed `"Filter & sort"` expander (showing active filter count and `"Showing X of Y"` badge) with **Search** (case-insensitive substring on name/brand), **Sort** (`Price: Low to High` default, `Price: High to Low`, `Name A–Z`), and 2–3 high-value slot filters (`CPU`: Brand, Socket; `Motherboard`: Brand, Socket, Chipset; `RAM`: Brand, DDR Type, Capacity; `Air Cooler`: Brand, Min TDP [180/220/250 W]; `GPU`: Brand, Vendor, VRAM; `SSD`: Brand, Capacity, Type; `HDD`: Brand, Capacity; `PSU`: Brand, Wattage; `Case`: Brand, Case Class). Composes cleanly on top of Smart Compatibility Filter (when ON) and **never silently drops an already-selected compatible part** when search/filters narrow the visible list (keeping the current pick pinned with an explicit caption).
2. **Storage Freedom (no `Storage mode` toggle):**
   - Both `SSD` and `HDD` dropdowns include `"None"`, allowing **SSD only**, **HDD only**, or **SSD + HDD** — requiring only that **at least one** storage drive (`SSD` or `HDD`) is selected.
   - An HDD-only manual build verifies the case's 3.5" bay (`R10`) and displays a non-blocking informational `warning` tip recommending an SSD for faster OS boot and app loading (Auto Build's `R10` remains 100% unchanged).
3. **Smart Compatibility Filter toggle (default ON) & Live Validation (`R1`–`R13`):**
   - **ON:** filters subsequent dropdowns using `src/rules.py` logic against already-selected slots so incompatible parts are hidden before selection.
   - **OFF (Free Mode):** all verified unified parts remain selectable in every slot, while live `R1`–`R13` checks show real-time `pass` / `warning` / `fail` / `unverified` feedback with plain-language reasons.
4. **Optional Use-Case Selector:**
   - Default `None (Compatibility & Price Only)`, or any single use from `USE_PROFILES` (with `Gaming resolution` if Gaming is selected) to unlock optional **Suitability Score** (`scoring.suitability`) and **CPU–GPU / Platform / Thermal / Chassis Balance** notes.
5. **"Build & Compare Shops" — Single-Shop Resolution & Inline Substitutes:**
   - Resolves the user's picks independently for **Shop A** and **Shop B** (never mixing shops):
     - Stocked in that shop → exact `Part` and exact LKR price.
     - Not stocked in that shop → clearly marked `"Not available in [Shop]"`, paired with an automatically recommended **best compatible same-shop substitute** (passing `R1`–`R13` with the rest of that shop's build, deterministically ranked by closest performance/spec match per slot then closest LKR price), plus an **inline substitute dropdown** inside that shop's column listing all compatible alternatives in that shop. Changing a substitute immediately recalculates that shop's total LKR price, savings vs the other shop, PSU load, `R1`–`R13` results, and balance notes.
   - Displays a side-by-side comparison summary: Total LKR for Shop A vs Shop B, exact LKR savings (highlighting the cheaper complete shop), exact-match vs substituted part counts, live Power & PSU Load Meter, `R1`–`R13` checklist, Balance insights, and CSV/PDF export buttons for either shop's finalised build (with mandatory price-date footer and attributions).

---

## 4. Architecture

Five layers:
1. **Input** — selections from the UI.
2. **Data** — two shop catalogues, specification records, benchmark records.
3. **Analysis and ML** — descriptive analysis, CPU/GPU clustering (on the market reference set), optional regression.
4. **Decision** — compatibility rules, power estimate, suitability score, optimiser, two-shop rule.
5. **Presentation** — Streamlit dashboard, charts, explanations, export.

```
User selections ──► Optimiser (run once for Shop A, once for Shop B)
                      ▲                         ▲
   Shop A catalogue ──┘                         └── Shop B catalogue
   (specs + benchmark + ML tier + rules + power)
                      │
                      ▼
          Two-shop rule ──► Chosen build ──► Dashboard (parts, prices, panels, explanations, charts)
                                              edit / lock ──► checks re-run ──► Auto-fix (same shop)
```

### 4.1 Project structure
```
smartbuildlk/
├── data/
│   ├── raw/          original datasets and shop price lists (never edited)
│   ├── interim/      normalised and matched records
│   ├── processed/    specs_master, benchmarks, catalogues, market_reference_set, reference builds
│   ├── manual_entry/ templates, verified specs (Section 23.7), and editable `product_images.csv` manifest
│   └── sample/       synthetic development data (clearly labelled)
├── assets/
│   └── images/
│       ├── placeholders/  clean local SVG fallback icons (`cpu.svg`, `motherboard.svg`, `ram.svg`, `air_cooler.svg`, `gpu.svg`, `ssd.svg`, `hdd.svg`, `psu.svg`, `case.svg`)
│       └── products/      user-supplied local product images referenced from `product_images.csv`
├── notebooks/
│   ├── 01_dataset_audit.ipynb
│   ├── 02_cleaning_and_matching.ipynb
│   ├── 03_exploratory_analysis.ipynb
│   ├── 04_cpu_gpu_tiers.ipynb
│   ├── 05_regression_and_optional_mlp.ipynb
│   └── 06_evaluation.ipynb
├── src/
│   ├── config.py            all tunable constants (weights, thresholds, tolerance, storage-mode settings)
│   ├── models.py            dataclasses and type aliases (Section 22.1)
│   ├── data_loader.py
│   ├── matching.py
│   ├── prices.py
│   ├── reference_set.py     builds the market reference set from the two catalogues
│   ├── tiers.py             percentile-band tiers (primary), K-Means comparison fit, tier lookup
│   ├── scoring.py           percentiles, suitability, balance indicator
│   ├── rules.py             R1–R13
│   ├── power.py
│   ├── optimizer.py         CP-SAT model, styles, storage modes, locks, auto-fix
│   ├── recommender.py       two-shop rule, budget list, what-if
│   ├── manual_builder.py    unified two-shop catalogue, smart filter, per-shop resolution & substitute ranking
│   ├── analytics.py         Pareto value frontier, log-linear value anomaly detection, live budget sensitivity & Kneedle sweet-spot curve
│   ├── media.py             product image manifest loader, resolver (`assets/images/` + URLs + SVG fallbacks), coverage summary
│   ├── explain.py           explanation templates
│   └── export.py            PDF (ReportLab) and CSV
├── models/           saved scalers, K-Means comparison models (joblib), tier band edges, with the reference-set snapshot date
├── api/              thin FastAPI REST bridge (`main.py`, `schemas.py`, `serializers.py`) for the React + Tailwind frontend (zero business rules; calls `src/` directly)
├── frontend/         React + TypeScript + Tailwind CSS (Vite) frontend consuming `api/` (Modern Minimalist Light/Dark-Mix Blue theme; zero business rules)
├── app/app.py        Streamlit dashboard (UI only; kept 100% intact alongside `api/` and `frontend/`)
├── tests/            good and bad test builds, optimiser tests, FastAPI integration tests (`test_api.py`)
├── reports/          figures and result tables
├── requirements.txt
├── PROGRESS.md       step status and real test results (Section 22.9)
├── DECISIONS.md      choices the spec did not cover (Section 22.9)
└── README.md
```

---

## 5. Data

Three kinds of data are kept separate: **specifications**, **benchmark scores**, **local prices**.

### 5.1 Files
| File | Purpose | Source |
|---|---|---|
| `shop_a_prices_raw.csv`, `shop_b_prices_raw.csv` | Shop product names exactly as listed, prices, date, notes | The two partner shops (supplied as CSV/Excel/PDF; convert to CSV) |
| `specs_master.csv` | One verified record per hardware model | Public datasets + manufacturer pages |
| `benchmarks.csv` | CPU and GPU scores with source, score name, date, score type | Benchmark dataset after audit |
| `catalogue_shop_a.csv`, `catalogue_shop_b.csv` | Shop parts joined to specs, prices, benchmark scores, tier | Created by the project |
| `market_reference_set.csv` | The CPUs and GPUs (with benchmark scores and core specs) stocked by **either** shop; the population used for tiers and percentiles | Created by the project from the two catalogues |
| `optional_reference_builds.csv` | Example builds (only for optional ML-4) | Hand-collected, cited |
| `data_dictionary.md` | Field definitions, units, missing-value rules, provenance | Created by the project |

### 5.2 Shop price file schema
| Column | Meaning |
|---|---|
| shop | Shop name |
| shop_product_name | Name exactly as listed |
| product_id | Filled after matching |
| price_lkr | Whole-number LKR price |
| date_checked | Date of the list |
| notes | Tax included, bundle, warranty |

The supplied files use different column names and price text such as `31,000 LKR`; Section 23.2 gives the exact mapping. Rules: all prices from a shop share one date; treat tax and warranty the same for all parts; flag any price that differs from the other shop's price for the same part by more than `PRICE_FLAG_PCT` (22.4); **no stock column**; keep raw files unchanged.

### 5.3 Candidate datasets (all must be audited before use)
| Candidate | Role | Notes |
|---|---|---|
| `docyx/pc-part-dataset` (GitHub) | Main specification source | MIT. ~61k parts scraped from PCPartPicker, last updated 14 May 2024; JSON / JSONL / CSV; CPUs, coolers, motherboards, memory, storage, video cards, cases, PSUs. Parts released after May 2024 are missing → enter by hand from manufacturer pages. **Its prices are not local; do not use them.** Expect gaps in cooler-height, case drive-bay and CPU-power fields (check in the audit). |
| `Jr23xd23/gpu-database` (Hugging Face) | GPU spec supplement | Apache 2.0. 2,000+ GPUs from TechPowerUp (via `dbgpu`); memory, bus width, clocks, TDP. Its performance figure is theoretical, **not a benchmark**. |
| TechFuelHQ PC Builder Parts | Small spot-check sample | CC BY 4.0 (attribution required). Only 30 parts; tier labels are editorial. Use only to sanity-check specs and tiers. |
| FPSHQ Open Data (fpshq.com) | Gaming benchmark candidate (`cpu_gaming`, `gpu_gaming`) | CC BY 4.0 per site. GPU `bench_score` is a **modelled** 0–10,000 value; CPUs have `gaming_score`. Label as "FPSHQ score". Audit exact fields and coverage. These are **gaming** measures: use them only for the gaming metrics, never for productivity uses (Section 8.1). Its documentation pages block automated fetching; if the agent cannot read them, ask the user to download the data and licence text by hand. |
| Blender Open Data (opendata.blender.org) | Productivity candidate (`cpu_mt`, `gpu_compute`) | Public Cycles render benchmark results for CPU and GPU devices (samples per minute), downloadable as JSON/CSV; the site describes itself as license-free open data. **Confirm the exact terms and the download format in the audit.** Measures path-tracing render throughput: a good proxy for multi-thread CPU and GPU compute work, a weaker proxy for other uses. Device names need fuzzy matching; check coverage of the newest parts. |
| PassMark | Fallback only | Do **not** use until terms of use are checked. |
| Manufacturer pages (Intel ARK, AMD, Nvidia, board/case/PSU/cooler makers) | Verification, gap filling | Record URL and date for each manual entry. **Primary source for case drive-bay counts, air-cooler height and supported power, and CPU maximum power.** |

**Selection:** docyx for specs; GPU database + manufacturer pages for missing/critical fields; FPSHQ for the gaming metrics and Blender Open Data for the productivity metrics; TechFuelHQ as check sample. If a source fails the audit (licence, fields, coverage), switch to another eligible source and document why.

**Role of the large datasets (important):** the datasets are **lookup sources** (specs and scores for parts the shops sell). They are **not** the population that defines tiers or percentiles. The only exception is ML-3 regression, which needs many models to train (Section 7.2).

### 5.4 Dataset audit (run first; `01_dataset_audit.ipynb`)
- Download real files; inspect columns and dtypes. **Do not assume field names.**
- Read licence files and source-data restrictions.
- Count records by category; find duplicates.
- Measure missing values in every field used by rules, tiers and regression (including cooler height, cooler supported power, case drive-bay and CPU-power fields).
- Check whether the exact models in the shop lists appear in the datasets (matching sample).
- Benchmarks, per metric (Section 8.1): identify score name, definition, measured vs modelled, licence; check whether FPSHQ contains any non-gaming CPU or GPU score. If a site blocks automated access, ask the user to download the file by hand (Section 0, rule 4).
- Check newest parts in each dataset to confirm recency; list shop CPUs/GPUs that are newer than the dataset.
- Output a source register (name, version, URL, download date, licence, attribution).

### 5.5 Matching shop items to specification records
1. Keep the original shop name unchanged in the raw file.
2. Create a normalised matching name: remove marketing words and warranty text, **keep model identifiers**.
3. Use **RapidFuzz** to suggest candidates (restrict candidates to the same category/brand to cut false matches).
4. **Manually verify every accepted match** (model suffixes, memory variants, revisions, **case variants such as colour/window/fan-count that can change drive-bay counts**, **drive variants that change capacity or type: NVMe vs SATA, SSD vs HDD**). Provide a review sheet (CSV/notebook) listing shop name, suggested match, score, accept/reject columns.
5. Record `match_method`, `match_confidence`, `spec_source`.
   Shop-to-shop matching (same product in both shops, for price comparison) uses the **normalised product name**; `Model code` is unreliable as a key (Section 23.4).
6. Exclude uncertain matches or enter critical specs by hand from a manufacturer page.
An incorrect match gives the wrong socket / memory type / power / size, so accuracy matters more than coverage.

### 5.6 Master fields
| Category | Fields |
|---|---|
| Common | product_id, category, brand, exact_model, source_url, source_name, date_verified, match_status |
| CPU | socket, generation, release_year, cores, threads, base_clock, boost_clock, cache, **processor_power_W** (see note), integrated_graphics, boxed_cooler_included |
| Cooler (air only) | supported_sockets, supported_power_W, cooler_height_mm |
| Motherboard | socket, chipset, **board_class** (`1` = entry, `2` = mainstream, `3` = high-end; unknown = `None`), memory_type, form_factor |
| RAM | DDR_generation, capacity_GB, module_count, speed |
| Storage (SSD/HDD) | capacity_GB, **storage_type** (`m2_nvme` \| `sata_ssd` \| `hdd`), **drive_form** (`m2` \| `2.5in` \| `3.5in`) |
| GPU | GPU_model, release_year, VRAM_GB, board_power_W, length_mm, recommended_PSU_W (if known) |
| PSU | rated_wattage_W |
| Case | supported_motherboard_form_factors, max_GPU_length_mm, max_cooler_height_mm, **drive_bays_3_5, drive_bays_2_5**, **case_class** (`1` = Entry/Compact, `2` = Mainstream Mid-Tower, `3` = Enthusiast/Full-Tower; derived strictly from verified physical dimensions, unknown = `None`) |
| Benchmark | benchmark_key, metric (`cpu_gaming`, `cpu_mt`, `gpu_gaming` or `gpu_compute`), score_name, score, score_type, source_url, date_accessed, measured_or_modelled |

**`processor_power_W` definition (record in the data dictionary):** use the CPU's **maximum sustained power**, because that is what the cooler and PSU must handle: for Intel the *Maximum Turbo Power*; for AMD the *PPT* when known, otherwise TDP. Do not use Intel's low base power (for example 125 W "processor base power") as peak power. Mark which definition was used for each record.

### 5.7 Quality rules and acceptance criteria
- Check duplicate models and variants (different memory/power/size).
- Standardise units: W, mm, GB, GHz, LKR.
- **Never fill missing critical values with zero**; keep an explicit missing flag.
- Check outliers against the source.
- Keep raw files unchanged; every cleaning step lives in a notebook or script.

| Check | Target |
|---|---|
| Matched shop items | ≥95% correct in a random audit sample; all rule fields checked |
| Critical fields | A part with an unknown critical field is excluded from the optimiser or entered by hand |
| Benchmark coverage | Report, **for each metric**, the exact % of shop CPUs/GPUs matched to a benchmark record. Below `MIN_METRIC_COVERAGE` the gate in Section 8.1 applies. **This number also decides how large the market reference set is (Section 7.1).** |
| Drive-bay data | Report how many shop cases have verified 3.5" and 2.5" bay counts. Cases without a verified 3.5" count cannot be used in `SSD + HDD` mode. |
| Traceability | Every spec and benchmark record has a source and access date |

### 5.8 Synthetic sample data (development only)
Until real shop lists arrive, generate `data/sample/` with plausible synthetic catalogues for two fictional shops, covering all categories (air coolers, cases with drive-bay counts, M.2 NVMe and SATA SSDs, and HDDs) and satisfying the size guide in Section 22.5. Rules: every sample file name and the app header must say **SYNTHETIC DATA**; show a visible banner when sample data is loaded; the code path must be identical to the real-data path (only the file location changes, set in `config.py`).

---

## 6. Data analysis and visualisation (notebooks + app charts)

| Question | Methods | Visualisation |
|---|---|---|
| What does the catalogue look like? | Counts by category, brand, socket, generation, memory size, power, **storage type** | Bar charts, histograms, summary tables |
| How do the two shops' prices differ for the same item? | Join matched products by normalised product name; absolute and % differences; share of identical prices; report unmatched separately | Paired price plot, difference bars, box plots |
| Which parts give more performance per rupee? | Within CPUs and within GPUs: benchmark vs price | Separate CPU and GPU scatter plots with trend lines |
| Do the gaming and productivity metrics agree? | Spearman correlation and rank differences between `cpu_gaming` and `cpu_mt` (and `gpu_gaming` and `gpu_compute`) on parts that have both | Scatter plots of percentiles; table of the largest rank differences |
| How does price vary by performance tier? | Price distribution per tier (market reference set; percentile bands, K-Means shown for comparison) | Box plots, annotated scatter |
| How sensitive is the build to budget? | Re-run optimiser over a range of budgets | Budget-vs-score line chart, component-change table |
| How do user needs change the build? | Compare builds across use cases with the documented weights, and against a gaming-score-only baseline to show what the use-specific metrics change | Grouped bars |
| **How does the storage mode change the build?** | Compare builds with `SSD only` vs `SSD + HDD` across uses and budgets: total capacity, storage suitability, cost of the HDD, and what was traded away (e.g. GPU or CPU tier) | Grouped bars, component-change table, table of cases that block `Mixed` and why |

**Statistics:** start with median, quartiles, range, missingness. Use Wilcoxon signed-rank (where a paired t-test is unsuitable) only for the same product priced by both shops. Many pairs have identical prices (19% in the supplied files): report that number and state how zero differences are handled. Use Kruskal-Wallis with a suitable post-hoc test for price across tiers. Report sample sizes and effect sizes, not only p-values.

**Chart rules:** no CPU and GPU raw scores on one shared scale; never plot missing prices as zero; no market-trend claims from price snapshots; no causal claims from price–score correlation; show the number of records behind each chart. Use Plotly in the app; Matplotlib/Seaborn allowed for report figures.

---

## 7. Machine learning

| Module | Status | Purpose |
|---|---|---|
| ML-1 CPU tiers | **Core** (primary: percentile bands; K-Means evaluated as an alternative) | Group the **shop-stocked** CPUs into performance tiers |
| ML-2 GPU tiers | **Core** (primary: percentile bands; K-Means evaluated as an alternative) | Group the **shop-stocked** GPUs into performance tiers |
| ML-3 Benchmark-score regression | Planned (data check first); **core if the check passes** | Estimate missing scores, mainly the productivity metrics, from specs (trained on the wider dataset) |
| DL-1 Small MLP | Optional | Compare with ML-3 |
| ML-4 Budget-share model | Optional | Predict budget split per use |

### 7.1 ML-1 CPU tiers / ML-2 GPU tiers

**Primary method: percentile bands. Evaluated alternative: K-Means.**

**Why percentile bands are primary (state in the report):**
- The reference set (parts stocked by the two shops with a verified score) is small, probably tens of parts per category. K-Means is unstable at small n: adding or removing one part can move a boundary.
- The useful features (benchmark score, cores, threads, power) are strongly correlated, so the data is close to **one-dimensional**. K-Means then behaves like a 1-D split and adds little beyond sorting by score.
- Tiers are used only as **labels and explanations**. The optimiser uses **percentiles** (Section 8.1), so the tier method does not change which build is chosen.
- A tier method must give the same answer to the same part for the same shop lists, and be easy to explain to a first-time builder.

**Reference population = the market reference set, one per metric (Section 8.1).** Everything below applies to each metric (`cpu_gaming`, `cpu_mt`, `gpu_gaming`, `gpu_compute`) separately.
- The population used to compute tiers **and** percentiles (Section 8.1) is the set of CPUs (and, separately, GPUs) that are **stocked by at least one of the two shops and have a verified benchmark score**. Pool **both shops together** so tiers mean the same thing in Shop A and Shop B. **One entry per benchmark model:** several products can share one benchmark entry (for example different makers' cards with the same GPU chip), and the set counts that model once (`benchmark_key`, Section 22.2). The supplied lists have 33 GPU products but 16 distinct chips.
- **Do not** use every CPU/GPU in the datasets. Old dataset-only parts would stretch the score range and push today's mid-range parts into higher tiers than they deserve in the current market.
- Store `market_reference_set.csv` with the price date of each shop list; save it next to the tier settings so tiers are reproducible. **Recompute tiers and percentiles whenever a shop list is refreshed.**

**Primary method: percentile bands** (all values in `config.py`):
- `TIER_METHOD = "percentile_bands"` (default). `TIER_BAND_EDGES = (33, 67)`: lowest 33% = tier 0, next 34% = tier 1, top 33% = tier 2 **[ASSUMPTION]**. Bands are computed per metric, on that metric's score within its market reference set.
- Parts with identical or near-identical scores (within `TIER_TIE_TOLERANCE_PCT`, default 1% **[ASSUMPTION]**) are kept in the same tier, so a tiny score gap never splits two almost-equal parts.
- Name tiers (Entry / Mid / High) **only after inspecting** score ranges and representative models. Sanity check: list the parts you consider mid-range and confirm none sits in the top tier because of how the reference set was built.
- The app shows the **tier label, the percentile and the original benchmark score together**. For parts close to a band edge, the percentile is the more reliable figure; the tier is a label only.
- The method name ("percentile bands") is shown beside tiers in the app and the report.

**Evaluated alternative: K-Means (comparison component, `04_cpu_gpu_tiers.ipynb`):**
- Fit K-Means per metric, and only if the metric's reference set has at least `MIN_PARTS_FOR_KMEANS = 15` distinct benchmark models (`benchmark_key`). Below that, skip it and say so.
- k range: 2…4 when fewer than 40 parts, otherwise 2…6. Compare silhouette scores plus visual checks; prefer the smaller k when scores are close.
- **Separate models** per metric; never combine CPUs and GPUs; never mix scores from different tests or metrics.
- Features: the metric's score plus the technical features of that part type: CPU `cores`, `threads`, `processor_power_w`; GPU `vram_gb`, `board_power_w`. **Feature selection by coverage:** a feature is used only if at least `KMEANS_MIN_FEATURE_COVERAGE` (0.90) of the reference set has a verified value. Rows still missing a selected feature are dropped from the K-Means fit (never zero-filled) and counted in the report; if fewer than `MIN_PARTS_FOR_KMEANS` rows remain, skip the comparison and say so. If only the score survives, K-Means is a one-dimensional split: report it as such. **Exclude price.** Scale features (StandardScaler). Order clusters by mean score ascending (0 = lowest).
- **VRAM and chip-level features:** reference rows are per `benchmark_key`. If the benchmark source scores VRAM variants separately, the key includes the VRAM size (for example `RTX 5060 Ti 16GB`); otherwise `vram_gb` stays empty for a key whose products have different VRAM sizes, and the coverage rule above drops the feature.
- Save scaler + model with joblib in `models/`.
- **K-Means labels are not used by the optimiser, the balance indicator or the displayed tier** unless the evaluation below shows it is clearly better **and** the maintainer sets `TIER_METHOD = "kmeans"`. Default stays percentile bands.
- **Optional second comparison:** natural breaks (Jenks, `jenkspy`) on the one-dimensional score, because it is the proper 1-D version of clustering. Skip it if the dependency causes trouble.

**Evaluation questions (answer with real numbers; a negative result is still a valid finding):**
1. **How one-dimensional is the data?** Report Pearson/Spearman correlations between benchmark score, cores, threads and power for the reference set. If they are high, say that clustering adds little over the score alone.
2. **Do the methods agree?** Adjusted Rand Index (and a cross-table) between percentile-band tiers and K-Means tiers, per category.
3. **How good is the K-Means structure?** Silhouette per k; inspect representative and boundary parts.
4. **How stable is each method?** Bootstrap resamples and "drop one shop" (see Section 16): number of parts whose tier changes **and** the change in each part's percentile.
5. **Conclusion:** state whether K-Means is suitable for this small, near-1-D data, and why percentile bands were kept as primary.

**Limitations to state in the report and About panel:** tiers and percentiles are **relative to what these two shops stock**, not a universal market ranking. If a shop stocked only entry-level GPUs, its best GPU would still get a high percentile. Therefore always display the original benchmark score next to the percentile, and do not describe tiers as absolute quality. Percentile bands always split the set by rank into three groups of roughly equal size, so a shop list with all-similar parts still produces three tiers; the displayed score range per tier shows how wide each tier really is.

### 7.2 ML-3 Benchmark-score regression (planned; promoted to core if the go/no-go check passes)
**Go/no-go check:** run only if each of CPUs and GPUs has **~100+ models** with a benchmark score and complete features **in the wider dataset** (this is the one place where the full dataset, including older parts, is used, because regression needs many examples). If the check passes, ML-3 is the main predictive ML component of the project. Otherwise skip it; the core ML is then the tier work in Section 7.1 (percentile bands with the K-Means comparison).

| Element | Design |
|---|---|
| Targets | One model per metric that may need estimates (mainly `cpu_mt` and `gpu_compute`), each trained on that metric's own source; separate models |
| Baseline | Linear Regression |
| Main model | Random Forest Regressor (gradient boosting only if time permits) |
| Features | Technical specs; missing values handled explicitly; **no features that encode the target (leakage)** |
| Evaluation | MAE, RMSE, R² on held-out data; compare with baseline |
| Generalisation | Hold out the newest generation/model family where sample size permits, plus a random split. This matters because the app applies the model to **new** shop parts. |
| Use in the app | Estimate a missing score for a **shop part** only if validation is acceptable; label it **"estimated"**. Estimated scores may join the market reference set only if the evaluation shows acceptable error. |

### 7.3 DL-1 small neural network (optional)
Only if ML-3 is done. `sklearn.neural_network.MLPRegressor`, two hidden layers, same features/targets/held-out data as ML-3. Optionally train 5 seeds, report mean and spread. Report the result even if Random Forest is as good or better. The app must not depend on it.

### 7.4 ML-4 budget-share model (optional, first to cut)
Only if ≥~60 reference builds are collected (hand-recorded, cited, no scraping; fields: source, date, use case, total price + currency, CPU, GPU, RAM GB, storage GB, each part's price). Multi-output Random Forest predicts budget share per part type from use, budget band, resolution, GPU-needed; rescale shares to sum to 100%. Compare with average-share-per-use and fixed rule-of-thumb shares using cross-validation. If used, output enters the optimiser only as a **soft guide** (penalty for straying from the predicted split).

---

## 8. Scoring

### 8.1 Performance metrics and normalisation

One benchmark cannot judge every use. Gaming scores (FPSHQ) measure games; they say little about video editing, programming or office work. The app therefore keeps **four metrics**, each with its own source, its own market reference set and its own percentile. Every use names the metrics it relies on (table in 8.2).

| Metric | Part | What it measures | Candidate source (audited in Step 2) | Used by |
|---|---|---|---|---|
| `cpu_gaming` | CPU | gaming performance | FPSHQ `gaming_score` | Gaming |
| `cpu_mt` | CPU | multi-thread throughput (rendering, encoding, compiling-type work) | Blender Open Data CPU score | Video editing, Programming, Education, General, Office |
| `gpu_gaming` | GPU | gaming performance (modelled) | FPSHQ `bench_score` | Gaming, Education, General |
| `gpu_compute` | GPU | GPU compute and render throughput | Blender Open Data GPU score | Video editing, Programming |

The sources are candidates. The audit (Step 2) confirms the exact fields, licence terms and coverage of each, including whether FPSHQ offers any non-gaming score; if a candidate fails, switch to another eligible source and document why. Metric names, sources and uses live in `config.py` (`METRICS`, `USE_PROFILES`).

**Normalisation rules**
- Compare a score only with scores of the **same metric**. Never compare a CPU score with a GPU score, a gaming score with a compute score, or scores from different tests.
- Convert each score to a **percentile (0–100) within the market reference set of that metric** (Section 7.1), not within the full dataset. Keep the original score for display.
- Record source, score name, date and `measured | modelled | estimated | proxy` for every score.
- Percentiles are recomputed when a reference set changes (new shop list). Store the reference-set snapshot date with them.

**When a source does not cover a part that a request needs, use this order**
1. A **validated estimate** from ML-3 (Section 7.2), labelled `estimated`.
2. For `cpu_mt` only, a **proxy**: `threads × boost_clock_ghz`, labelled `proxy`. It is accepted only if its Spearman correlation with the measured `cpu_mt` score on the parts that have both is at least `PROXY_MIN_SPEARMAN`; the app shows a "proxy" badge beside it.
3. Otherwise the part is **not eligible for requests that need that metric** (other requests may still use it). The Data coverage tab says why.

**Coverage gate.** If a needed metric covers less than `MIN_METRIC_COVERAGE` of the shop CPUs (or GPUs) and no validated fallback exists, stop and ask the user (Section 0, rule 4).

**What is and is not measured (state in the report and the About panel).** No benchmark measures "office suitability" or "study suitability". For light uses the suitability score is a **sufficiency rule** (a processor or card above a target percentile adds nothing more, see 8.2), not a speed measurement. Blender scores measure render throughput; they are a proxy for other multi-thread work.

### 8.2 Suitability score

Computed **per selected use**, then averaged:

```
S_use        = wCPU·CPU_term + wGPU·GPU_term + wRAM·RAM_suit + wStorage·Storage_suit
CPU_term     = min(CPU_pct / cpu_target_pct, 1)      CPU_pct = percentile on the use's cpu_metric
GPU_term     = min(GPU_pct / gpu_target_pct, 1)      GPU_pct = percentile on the use's gpu_metric
RAM_suit     = min(RAM_GB / target_RAM_GB, 1)
Storage_suit = min((SSD_GB + HDD_CREDIT·HDD_GB) / target_storage_GB, 1)
Suitability  = average of S_use over the selected uses
```

- `HDD_GB = 0` when the storage mode is `SSD only` (no HDD exists in the build).
- `HDD_CREDIT = 0.5` **[ASSUMPTION]**: an HDD adds capacity but is slower, so each HDD gigabyte counts as half an SSD gigabyte. A build always needs a primary SSD of at least `MIN_PRIMARY_SSD_GB` (default 250 GB **[ASSUMPTION]**); an HDD alone never satisfies the storage slot.
- If no dedicated GPU is used, **drop the GPU term of every use and renormalise** that use's remaining weights so no penalty occurs.
- **CPU and GPU targets saturate per use.** `cpu_target_pct` is the percentile above which a faster processor no longer helps that use; 100 means no saturation. For Office, any processor at or above the 40th percentile scores fully, so the optimiser spends the money on memory and storage first, and ties go to the cheaper build (Section 22.6).
- Several uses selected → the **average** of the per-use scores, each with its own metrics, weights and CPU/GPU targets; RAM and storage targets take the **maximum** over the selected uses.
- A request that selects Gaming and a productivity use needs both `cpu_gaming` and `cpu_mt` for every CPU it can pick (Section 22.6, eligibility).

Starting values (store in `config.py`; test in sensitivity analysis; document in the report):

| Use | wCPU | wGPU | wRAM | wStorage | cpu_metric | gpu_metric | cpu_target_pct | gpu_target_pct |
|---|---|---|---|---|---|---|---|---|
| Gaming | 0.30 | 0.50 | 0.10 | 0.10 | `cpu_gaming` | `gpu_gaming` | 100 | 100 |
| Video editing and content creation | 0.35 | 0.30 | 0.20 | 0.15 | `cpu_mt` | `gpu_compute` | 100 | 100 |
| Programming and data science | 0.40 | 0.10 | 0.30 | 0.20 | `cpu_mt` | `gpu_compute` | 80 | 50 |
| Office work | 0.40 | 0.00 | 0.30 | 0.30 | `cpu_mt` | none | 40 | none |
| Education and study | 0.35 | 0.10 | 0.30 | 0.25 | `cpu_mt` | `gpu_gaming` | 50 | 40 |
| General use | 0.35 | 0.20 | 0.25 | 0.20 | `cpu_mt` | `gpu_gaming` | 60 | 50 |

The weights are from the original design; the metric and target columns are **[ASSUMPTION]**.

RAM and storage targets **[ASSUMPTION]**: Base RAM target — Office 16 GB; Video editing 32 GB; Programming/data science 32 GB; Gaming 16 GB; Education 16 GB; General 16 GB. **Resolution- and budget-aware Gaming RAM target (`scoring.ram_target_for_request(req)`):** when Gaming is selected, raise `ram_target_gb` from `16` to at least `GAMING_HIGH_RES_RAM_TARGET_GB` (`32 GB`) if `resolution in ("1440p", "4K")`, **or** if `resolution == "1080p"` and `budget_lkr >= GAMING_1080P_32GB_BUDGET_LKR` (`450,000` LKR); `32 GB` remains the gaming suitability ceiling because 64 GB DDR5 kits cost LKR 310,000+ in the real catalogues and raising `ram_target_gb` to 64 would downgrade 4K GPUs. Storage target (SSD + credited HDD) — Gaming 1000 GB; Video editing 2000 GB; others 500 GB.

The score supports decisions; it does **not** predict real application speed. Say so in the UI. Neither the cooler, motherboard `board_class`, nor case `case_class` enters the suitability score; they enter only via compatibility rules (R5–R7, R11–R13) and small secondary objective terms (Section 11.3).

### 8.3 When a GPU is included **[ASSUMPTION]**
Decide per request, before optimising:
- GPU **required** if Gaming or Video Editing is selected.
- Otherwise GPU is **not** included (integrated graphics; the CPU must have integrated graphics, rule R8) unless the user picked a GPU brand (≠ Any), which means a GPU is included.
- Gaming resolution sets a **minimum GPU percentile** floor on the `gpu_gaming` metric: 1080p = 0, 1440p = 40, 4K = 60 (configurable). These percentiles are relative to that metric's market reference set (Section 7.1). The floor applies only when Gaming is selected.

### 8.4 Performance-balance indicator (transparent heuristic, percentile gap)
Applied only for Gaming and Video Editing (and only when a GPU exists). It uses the **percentiles** of the use's own metrics (Gaming: `cpu_gaming` and `gpu_gaming`; Video Editing: `cpu_mt` and `gpu_compute`; if both uses are selected, Gaming decides), **not the tier index**, so a part sitting just across a tier boundary cannot flip the message.

```
gap = GPU_pct − CPU_pct          (both 0–100, each within its own metric's reference set)
gap ≤ −BALANCE_PCT_GAP   → "graphics card limits the build"
gap ≥ +BALANCE_PCT_GAP   → "processor limits the build"
otherwise                → "balanced"
```
- `BALANCE_PCT_GAP = 30` percentile points **[ASSUMPTION]**, in `config.py`. Test the effect with 20 / 30 / 40 in the sensitivity analysis and report how many builds change message.
- Always show both percentiles and both original benchmark scores beside the message, e.g. "GPU 35th percentile, CPU 72nd percentile (relative to these two shops' stock)". Tier labels may be shown as extra information but are not used in the rule.
- Never report a measured bottleneck percentage or FPS loss. The indicator is a heuristic about how well the two parts match relative to the shops' stock.
- For Video Editing, the message is advisory only (the CPU often matters more than the GPU for some workloads).

**Platform-balance note (CPU vs motherboard `board_class`):** Alongside the CPU/GPU percentile-gap indicator, `explain.platform_balance_note` checks the selected CPU tier/class against the motherboard `board_class` (`1` = Entry, `2` = Mainstream, `3` = High-End) and surfaces a plain-language note in the Balance and Explanations tabs:
- When R11 emits a shop-constrained fallback `warning`, explicitly states why an entry-class board was used and that no eligible mainstream/high-end board was available for that CPU in the chosen shop.
- When a High-tier CPU (`tier == 2` or `X3D` / Ryzen 9 / Core i9 / Core Ultra 9) is paired with a class-2 (Mainstream) vs class-3 (High-End) motherboard, explains the trade-off transparently (e.g., mainstream board keeps budget on CPU/GPU vs high-end board provides expanded VRM/I/O headroom at higher budgets).
- Otherwise confirms that the motherboard class matches the processor class.

**Thermal-balance note (CPU vs air cooler `supported_power_w`):** Alongside CPU/GPU and platform balance, `explain.thermal_balance_note` reports the cooler's rated power vs the CPU's sustained power draw and headroom ratio (`supported_power_w / processor_power_w`), explaining when R12 required a performance tower cooler (`>= COOLER_HIGH_CPU_MIN_W`), when R12 emitted a shop-constrained fallback warning, or when `best_performance` stepped up to a higher-capacity cooler within budget.

**Chassis-balance note (build tier vs case `case_class`):** Alongside CPU/GPU, platform, and thermal balance, `explain.chassis_balance_note` reports the selected case's derived physical class (`1` = Entry/Compact, `2` = Mainstream Mid-Tower, `3` = Enthusiast/Full-Tower), supported form factors, GPU length clearance, and cooler height clearance against `required_min_case_class` and `target_case_class`, explaining when R13 required a Class-2+ mid-tower, when R13 emitted a shop-constrained fallback warning, or why a Class-3 enthusiast chassis vs Class-2 mid-tower was chosen for the selected budget and style.

---

## 9. Compatibility rules

Each check returns `pass | warning | fail | unverified` plus a plain-language reason.

| Rule | Check | Result |
|---|---|---|
| R1 | CPU socket = motherboard socket | Fail if not |
| R2 | RAM type (DDR4/DDR5) matches motherboard | Fail if not |
| R3 | Motherboard form factor supported by case | Fail if not |
| R4 | GPU length ≤ case `max_GPU_length_mm` | Fail if not; unverified if a value is missing |
| R5 | Air cooler supports the CPU socket | Fail if not |
| R6 | Air cooler height ≤ case max cooler height | Fail if not; unverified if missing |
| R7 | Air cooler strong enough for CPU (or CPU has boxed cooler), using `supported_power_W` | Warning/fail by documented thresholds |
| R8 | CPU without integrated graphics has a GPU | Fail if not |
| R9 | PSU wattage ≥ 1.2 × estimated peak power **and** ≥ GPU's recommended PSU when known | Fail if not |
| **R10** | **Drive bays and storage mode** (see below) | Fail if not; unverified if bay counts are missing |
| **R11** | **Platform balance** (`board_class` ≥ `required_min_board_class(cpu)`) | Pass / fail; shop-constrained warning if shop stocks no higher class; unverified if `board_class` is missing |
| **R12** | **Thermal balance** (`supported_power_w` ≥ `required_min_cooler_w(cpu)` for High-tier / X3D / unlocked / ≥105 W CPUs) | Pass / fail; shop-constrained warning if shop stocks no qualifying tower cooler; unverified if cooler power is missing |
| **R13** | **Chassis balance** (`case_class` ≥ `required_min_case_class(cpu, gpu, motherboard)`) | Pass / fail; shop-constrained warning if shop stocks no qualifying Class-2+ case; unverified if `case_class` is missing |

### R7 thresholds **[ASSUMPTION]**
Pass if `cooler_supported_W ≥ CPU_power_W`; warning if between 80% and 100%; fail below 80%. If the CPU includes a boxed cooler and the chosen cooler is weak → warning instead of fail. `CPU_power_W` is the maximum-sustained-power definition from Section 5.6. If a cooler has no `supported_power_W`, mark R7 `unverified` and exclude that cooler from automatic recommendations.

### R10 drive bays and storage mode
- **Primary SSD:** a SATA SSD (`sata_ssd`, 2.5") needs ≥1 free 2.5" bay in the case. An M.2 NVMe SSD needs no bay.
- **HDD (only in `SSD + HDD` mode):** an HDD (`hdd`, 3.5") needs ≥1 free 3.5" bay.
- Bay counts are summed over all selected drives (one primary SSD + at most one HDD).
- **Storage-mode consistency (Auto Build, default `allow_hdd_only=False`):** `SSD only` with an HDD present → **fail** ("SSD only mode was selected but the build contains an HDD"). `SSD + HDD` with no HDD present → **warning** with a reason (for example "No HDD fits within budget" or "This case has no verified 3.5-inch bay"); a build is never silently labelled `SSD + HDD` without an HDD. A build with an HDD but no primary SSD (or with a primary SSD smaller than `MIN_PRIMARY_SSD_GB`) → **fail**.
- **Manual Build storage freedom (`allow_hdd_only=True`):** used exclusively by `src/manual_builder.py` (where no `Storage mode` toggle exists). Requires **at least one** storage drive (`ssd` or `hdd`; if both are absent → **fail**). If `ssd is None` and `hdd is not None`, verifies the case's `drive_bays_3_5 >= 1` (`fail` / `unverified` if lacking) and returns a **non-blocking `warning`** tip ("HDD-only storage fits this case's 3.5-inch bay(s); adding an SSD is strongly recommended for faster OS boot and app loading."). When an SSD is present, verifies `capacity_gb >= MIN_PRIMARY_SSD_GB` and 2.5"/3.5" bays as usual without emitting a storage-mode mismatch.
- Result is **unverified** if a needed bay count is missing; such a case is excluded from automatic builds that need that bay type.

### R11 platform balance (motherboard `board_class`) **[ASSUMPTION]**
Prevents the optimiser from pairing mid-range, high-end, X3D, unlocked, or higher-power processors with entry-level motherboards solely to save money:
- **`required_min_board_class(cpu: Part) -> int`:** returns `2` (Mainstream) if **any** of the following holds:
  1. The CPU has `Mid` (`tier == 1`) or `High` (`tier == 2`) tier on any available metric (`cpu_gaming` or `cpu_mt`); **or**
  2. The CPU model name indicates `X3D` or an unlocked `X` / `XT` / `K` / `KF` / `KS` desktop suffix (matched via `\b\d{3,5}(?:X3D|XT|X|KF|KS|K)\b`, e.g. `5600X`, `7600X`, `7600X3D`, `9800X3D`, `14600K`, `14700K`, `14900K`, `245K`, `265K`, `270K`, `285K`); **or**
  3. `processor_power_w > 65`.
  Otherwise returns `1` (Entry; e.g. entry-tier ≤65 W CPUs such as `i3-10100`, `i5-10400`, `Ryzen 5 3400G/3600/5600/5600G/5600GT/8400F/8500G/PRO 8600G`).
- **Rule outcomes in `check_build(build, catalogue=None)`:**
  - `unverified` if CPU or motherboard is missing, or if `motherboard.specs["board_class"]` is `None` (unknown chipset — never treated as `0`, excluded from automatic builds).
  - `pass` if `board_class >= required_min_board_class(cpu)`.
  - `fail` if `board_class < required_min_board_class(cpu)` when `catalogue is None` (standalone rule check) **or** when `catalogue` is provided and the build's shop has at least one eligible compatible motherboard matching the CPU socket (and RAM DDR / case form factor when present) with `board_class >= required_min_board_class(cpu)`.
  - `warning` (shop-constrained fallback, never silent) if `board_class < required_min_board_class(cpu)` **and** `catalogue` is provided **and** the build's shop has **no** eligible compatible motherboard with `board_class >= required_min_board_class(cpu)` for that CPU. The plain-language reason explicitly states the recommended minimum class, the chosen chipset/class, and that no higher-class board is available in that shop.

### R12 thermal balance (air cooler minimum class for High-tier / X3D / unlocked / ≥105 W CPUs) **[ASSUMPTION]**
Prevents the optimiser from pairing High-tier, X3D, unlocked, or higher-power processors with compact entry-level air coolers (note: in the supplied real shop files, compact entry cooler `GAMDIAS BOREAS E1-210 LITE` [133 mm, LKR 4,500–5,000] is listed at `200 W`, whereas all full-size 120 mm / dual-tower performance coolers start at **`>= 220 W`** across both real shops and both sample shops):
- **`required_min_cooler_w(cpu: Part) -> Optional[int]`:** returns `COOLER_HIGH_CPU_MIN_W` (`220 W`) if **any** of the following holds:
  1. The CPU is High-tier (`tier == 2` on `cpu_gaming` or `cpu_mt`, or `X3D` / Ryzen 9 / Core i9 / Core Ultra 9); **or**
  2. The CPU model name indicates `X3D` or an unlocked `X` / `XT` / `K` / `KF` / `KS` desktop suffix (`\b\d{3,5}(?:X3D|XT|X|KF|KS|K)\b`); **or**
  3. `processor_power_w >= COOLER_HIGH_CPU_POWER_W` (`105 W`).
  Otherwise returns `None` (entry / `<= 104 W` non-X3D/non-K CPUs remain governed solely by R7, so `best_value` and budget builds may use entry coolers without overpaying).
- **Rule outcomes in `check_build(build, catalogue=None)`:**
  - `unverified` if CPU or cooler is missing, or if `cooler.specs["supported_power_w"]` is `None`.
  - `pass` if `required_min_cooler_w(cpu) is None` **or** `cooler.supported_power_w >= required_min_cooler_w(cpu)`.
  - `fail` if `cooler.supported_power_w < req_w` when `catalogue is None` (standalone check) **or** when `catalogue` is provided and the build's shop has at least one eligible compatible air cooler supporting `cpu.socket` (and fitting at least one shop case height when cases exist in `catalogue`) with `supported_power_w >= req_w`.
  - `warning` (shop-constrained fallback, never silent) if `cooler.supported_power_w < req_w` **and** `catalogue` is provided **and** the build's shop has **no** eligible compatible cooler meeting `req_w` for that CPU. The plain-language reason explicitly states the recommended minimum wattage, the chosen cooler's wattage, and that no qualifying tower cooler is in stock in that shop.

### R13 chassis balance (case `case_class`, strictly physical specs) **[ASSUMPTION]**
Prevents the optimiser from pairing High-tier CPUs, High-tier / high-power GPUs, or High-End Class-3 motherboards with compact/entry cases solely to save money. `case_class` is derived strictly from verified physical engineering dimensions (`supported_form_factors`, `max_gpu_length_mm`, `max_cooler_height_mm`) — **never using `price_lkr` or brand names** (see Section 23.3):
- **`required_min_case_class(cpu=None, gpu=None, motherboard=None) -> int`:** returns `2` (Mainstream Mid-Tower) if **any** of the following holds:
  1. `cpu` is High-tier (`tier == 2` on `cpu_gaming` or `cpu_mt`, or `X3D` / Ryzen 9 / Core i9 / Core Ultra 9); **or**
  2. `gpu` is High-tier (`tier == 2` on `gpu_gaming` or `gpu_compute`) **or** `gpu.specs["board_power_w"] >= CASE_HIGH_GPU_POWER_W` (`250 W`); **or**
  3. `motherboard` has `board_class == 3` **or** `form_factor == "EATX"`.
  Otherwise returns `1` (Entry/Compact; e.g. budget Office/Education/entry Gaming builds remain free to use compact Micro-ATX / entry cases).
- **Rule outcomes in `check_build(build, catalogue=None)`:**
  - `unverified` if case is missing, or if `case.specs["case_class"]` is `None` (unknown critical case dimensions — never treated as `0`, excluded from automatic builds).
  - `pass` if `case_class >= required_min_case_class(cpu, gpu, motherboard)`.
  - `fail` if `case_class < req_min` when `catalogue is None` (standalone rule check) **or** when `catalogue` is provided and the build's shop has at least one eligible compatible case (matching motherboard form factor, GPU length, cooler height, and drive-bay requirements when present) with `case_class >= req_min`.
  - `warning` (shop-constrained fallback, never silent) if `case_class < req_min` **and** `catalogue` is provided **and** the build's shop has **no** eligible compatible case with `case_class >= req_min` for that build. The plain-language reason explicitly states the recommended minimum case class, the chosen case's class, and that no higher-class compatible case is in stock in that shop.

If a value needed by a rule is missing: show `unverified` and **exclude the part from automatic recommendations** unless the value was entered by hand. `rules.py` must be pure functions (inputs: selected parts and storage mode; output: list of rule results), reused by the optimiser tests, the UI checks and manual edits.

---

## 10. Power estimate

- Estimated peak power = CPU power (maximum sustained) + GPU board power + **50 W** (motherboard, RAM, SSD, fans; documented assumption, test its effect) + **`HDD_EXTRA_W` = 10 W** if an HDD is present **[ASSUMPTIONS, in `config.py`]**.
- PSU load % = estimated peak / PSU wattage. Green < 60%, amber 60–80%, red > 80%, **fail > 100%**.
- Recommended PSU = estimated peak × 1.3, rounded up to a standard size (e.g. 450, 550, 650, 750, 850, 1000 W).
- Always show: "This is an estimate; short power spikes and PSU quality are not captured."

---

## 11. Optimiser (OR-Tools CP-SAT; PuLP acceptable alternative)

Run **separately per shop**. Catalogues are small (tens of parts per slot), so enumerate eligible parts per slot and use boolean decision variables.

### 11.1 Variables and eligibility
One boolean `x[slot, part]` per eligible part. A part is eligible only if all critical fields are known and it is matched/verified. Apply brand preferences and the primary-SSD size choice as filters when a feasible build still exists. All coolers are air coolers.

**Storage mode** is a hard input, not a free variable:
- `SSD only`: no HDD variable exists (equivalent to `use_hdd = 0`). HDD parts are never eligible.
- `SSD + HDD`: HDD parts are eligible and `use_hdd = 1` is required (exactly one HDD, honouring the HDD-size choice when given). If this is infeasible, the optimiser does **not** silently drop the HDD; see 11.7 for how the infeasibility is reported.

### 11.2 Hard constraints
- Exactly one part per required slot (GPU only if required by Section 8.3); the primary storage part must be an SSD with capacity ≥ `MIN_PRIMARY_SSD_GB` (250 GB). When `req.ssd_size_gb is None` ("Auto"), the optimiser targets `scoring.auto_min_primary_ssd_gb(req)` (`250 GB` below `SSD_500GB_BUDGET_LKR`, `500 GB` from `350k`, `1000 GB` from `650k`, `2000 GB` from `1.2M` — both `ssd_hdd` and `ssd_only`), stepping down gracefully to the largest feasible eligible SSD in the shop if stock or a tight budget prevents reaching the auto target (never applied inside `min_feasible_price`, and never overriding an explicit `req.ssd_size_gb`).
- HDD count = 0 in `SSD only`; HDD count = 1 in `SSD + HDD`.
- Total price ≤ budget.
- Rules R1–R13 hold. Suggested encoding (integers only — scale decimals):
  - R1/R2: for each socket (or memory type) value `v`: `Σ x[cpu with v] = Σ x[mobo with v]`.
  - R3, R4, R5, R6, R8: for incompatible part pairs add `x[a] + x[b] ≤ 1`.
  - R7: pairwise forbid cooler–CPU pairs below the fail threshold.
  - **R10:** forbid (SATA SSD, case) pairs where the case has no 2.5" bay, and (HDD, case) pairs where the case has no 3.5" bay. When a build uses both a SATA SSD and an HDD, the two bay types are independent. If a later catalogue allows more than one drive of a type, sum drives per bay type and compare with the case's bay count.
  - R9: `1.2·(Σ cpu_power·x + Σ gpu_power·x + 50 + HDD_EXTRA_W·x[hdd]) ≤ Σ psu_W·x`; also forbid PSUs below a chosen GPU's recommended wattage. Integer form: `120·(…) ≤ 100·Σ psu_W·x` (Section 22.6).
  - **R11 (Platform balance):** for every eligible CPU `u` with `req_min = required_min_board_class(u) > 1`, check whether the shop has at least one eligible compatible motherboard matching `u.socket` with `board_class ≥ req_min`. If yes, add hard pair constraints `x[cpu, u] + x[mobo, m] ≤ 1` for every motherboard `m` with `board_class < req_min`. If no such board exists in that shop for `u.socket`, relax R11 for `u` and surface an explicit `"warning"` in `RuleResult("R11", ...)` (never silently).
  - **R12 (Thermal balance):** for every eligible CPU `u` with `req_w = required_min_cooler_w(u)` not `None`, check whether the shop has at least one eligible compatible air cooler supporting `u.socket` (passing R7 and fitting ≥1 eligible case height) with `supported_power_w ≥ req_w`. If yes, add hard pair constraints `x[cpu, u] + x[cooler, k] ≤ 1` for every cooler `k` with `supported_power_w < req_w`. If no such cooler exists in that shop for `u`, relax R12 for `u` and surface an explicit `"warning"` in `RuleResult("R12", ...)` (never silently).
  - **R13 (Chassis balance):** whenever an eligible CPU `u`, GPU `g`, or motherboard `m` triggers `required_min_case_class == 2`, check whether the shop has at least one eligible compatible case (satisfying form-factor/length/bay compatibility for that part) with `case_class ≥ 2`. If yes, add hard pair constraints (`x[cpu, u] + x[case, c] ≤ 1`, `x[gpu, g] + x[case, c] ≤ 1`, `x[mobo, m] + x[case, c] ≤ 1`) for every case `c` with `case_class < 2`. If no qualifying Class-2+ case exists in that shop for that part, relax R13 for it and surface an explicit `"warning"` in `RuleResult("R13", ...)` (never silently).
- All parts from the same shop.

### 11.3 Objective and styles
- **Best Performance:** maximise suitability within budget, together with the balanced secondary hardware terms below (cooling headroom & capacity, motherboard platform class, chassis class, and M.2 NVMe preference).
- **Best Value:** maximise suitability relative to cost, with a **suitability floor** so very cheap unsuitable builds are not favoured **[ASSUMPTION]**: require suitability ≥ 60% of the best-performance suitability found for that budget (same storage mode); then maximise `suitability_scaled − λ·price_scaled` (or evaluate the ratio over candidate solutions), setting all optional secondary upgrade bonuses to `0` so Best Value never spends extra above the hard compatibility floors (R7, R11–R13).
- *(Note: `upgrade_friendly` was retired and logged in `DECISIONS.md` because `best_performance` already incorporates platform, thermal, chassis, RAM, and NVMe balance under R11–R13, and `upgrade_friendly` produced near-identical builds on the real catalogues.)*
- **Cooling headroom & thermal capacity (secondary term, scaled to `SUITABILITY_SCALE = 1000`):**
  - Pairwise headroom ratio: `COOLING_HEADROOM_WEIGHT · min(cooler_supported_W / CPU_power_W, COOLING_HEADROOM_CAP)` (with `COOLING_HEADROOM_WEIGHT = 20` in `best_performance` and `COOLING_HEADROOM_WEIGHT_BEST_VALUE = 0` in `best_value` so Best Value never spends extra above R7/R12 minimums).
  - **CPU-neutral cooler capacity bonus:** add `capacity_w · min(cooler_supported_W, COOLER_CAPACITY_CAP_W) / COOLER_CAPACITY_CAP_W` (`COOLER_CAPACITY_CAP_W = 270 W`; `COOLER_CAPACITY_WEIGHT_BEST_PERF = 30`, `COOLER_CAPACITY_WEIGHT_BEST_VALUE = 0`) so that in `best_performance`, when budget headroom exists, the optimiser rewards stepping up into `240 W`–`270 W` full-size/dual-tower coolers **without** penalising higher-wattage flagship CPUs (`120–253 W`) relative to `65 W` CPUs. Never breaks a hard rule.
- **Motherboard platform balance (secondary term, scaled to `SUITABILITY_SCALE = 1000`):** define `target_board_class(cpu, budget_lkr) -> int` (`3` if CPU is High-tier [`tier == 2` on `cpu_gaming` or `cpu_mt`, or `X3D` / Ryzen 9 / Core i9 / Core Ultra 9] AND `budget_lkr ≥ BOARD_HIGH_BUDGET_LKR`; `2` if `required_min_board_class(cpu) == 2`; else `1`). For each valid `(mobo, cpu)` pair, reward `+bonus_w · (min(board_class, target) − 1)` up to `target_board_class` and penalise `−BOARD_CLASS_PENALTY · max(0, target − board_class)` below target. Style scaling: `best_performance` uses `BOARD_CLASS_BONUS_BEST_PERF` + `BOARD_CLASS_PENALTY`; `best_value` sets both the above-minimum bonus (`BOARD_CLASS_BONUS_BEST_VALUE = 0`) and above-minimum penalty to `0` so it never spends extra money above the R11 minimum unless needed. Never lets a secondary term break a hard rule.
- **Chassis balance (secondary term, scaled to `SUITABILITY_SCALE = 1000`):** define `target_case_class(cpu, gpu, budget_lkr, motherboard=None) -> int` (`3` if `budget_lkr ≥ CASE_HIGH_BUDGET_LKR` AND `required_min_case_class(cpu, gpu, motherboard) ≥ 2` [High-tier CPU, High-tier / `≥ 250 W` GPU, or Class-3/EATX board]; `2` if `budget_lkr ≥ CASE_MID_BUDGET_LKR` OR `required_min_case_class(cpu, gpu, motherboard) ≥ 2`; else `1`). Reward `+bonus_w · (min(case_class, target) − 1)` up to `target_case_class` and penalise `−CASE_CLASS_PENALTY · max(0, target − case_class)` below target. Style scaling: `best_performance` uses `CASE_CLASS_BONUS_BEST_PERF` (`15`) + `CASE_CLASS_PENALTY` (`20`); `best_value` sets both the above-minimum bonus (`CASE_CLASS_BONUS_BEST_VALUE = 0`) and above-minimum penalty to `0` so it never overpays above the R13 minimum (and budget builds continue using affordable Class-1 cases). Weights are deliberately smaller than motherboard/GPU suitability swings so a secondary chassis preference never downgrades a primary GPU or CPU tier, and never breaks a hard rule.
- **Primary M.2 NVMe preference (secondary term, scaled to `SUITABILITY_SCALE = 1000`):** add `+NVME_PRIMARY_BONUS` per `m2_nvme` primary SSD (`NVME_PRIMARY_BONUS_BEST_PERF = 15`, `NVME_PRIMARY_BONUS_BEST_VALUE = 0`) so `best_performance` prefers faster M.2 NVMe drives over 2.5" SATA SSDs when budget headroom exists (e.g., 1 TB / 2 TB NVMe at LKR 750k–2M), while being strictly smaller than CPU/GPU/motherboard/case swings so it never downgrades a primary GPU or CPU on tight flagship budgets (e.g., LKR 3M RTX 5090) and never forces extra cost in `best_value`.
- Suitability is linear in the selections (percentiles and capacities are per-part constants) → scale to integers (e.g. ×1000) for CP-SAT. In `SSD + HDD` mode the HDD's credited capacity enters the storage term, so the optimiser chooses HDD size and SSD size together within budget.

### 11.4 Locks
Locks are **soft**: a penalty for changing a locked part. If locked parts conflict, change the **fewest** locked parts and explain which and why. The storage mode is never overridden by a lock.

### 11.5 Auto-fix ("Fix my build")
After an edit causes a conflict: re-run the optimiser inside the **same shop's** catalogue and **same storage mode** with the user's edited part and locked parts as high-penalty soft locks; return a minimal-change build and **list every replacement** with a reason (for example "case changed because the new motherboard needs a different form factor", or "case changed because your HDD needs a 3.5-inch bay").

### 11.6 Edits
The edit dropdown for a slot lists only parts that are compatible with the **other currently selected parts** (use `rules.py`). Recompute total and checks after each edit. Specific cases:
- **Cooler dropdown:** shows air coolers that pass R5–R7 and R12 (and R6 for the selected case; compact `< COOLER_HIGH_CPU_MIN_W` coolers are excluded for High-tier / X3D / unlocked / ≥105 W CPUs when the shop stocks qualifying `>= 220 W` coolers, and remain selectable with an R12 warning only when none exist).
- **Motherboard dropdown:** shows motherboards that pass R1, R2, R3, and R11 for the selected CPU, RAM, and case (class-1 boards are excluded when `required_min_board_class(cpu) == 2` and the shop stocks eligible class-2+ boards for that CPU; if the shop stocks none, class-1 boards remain selectable with an R11 warning).
- **Case dropdown:** lists only cases that pass R3, R4, R6, R10, and R13 for the other selected parts (so in `SSD + HDD` mode, only cases with a verified 3.5" bay; and when `required_min_case_class == 2`, Class-1 cases are excluded when the shop stocks eligible compatible Class-2+ cases and remain selectable with an R13 warning only when none exist).
- **Storage:** in `SSD only` mode there is only the primary-SSD dropdown. In `SSD + HDD` mode there are two dropdowns: primary SSD (M.2 NVMe or SATA SSD; SATA options only for cases with a 2.5" bay) and HDD (only for cases with a 3.5" bay). HDD options never appear in the primary-SSD dropdown.
- The edit dropdowns never add or remove the HDD slot; the user changes that with the Storage mode box.

### 11.7 Budget list, "what if" and infeasible results
- Lowest budget offered = cost of the cheapest valid build (minimise price under all hard constraints **including the chosen storage mode**, per shop, take the lower) for the chosen needs. In `SSD + HDD` mode this minimum is higher than in `SSD only`; the app shows both minimums so the user sees what the HDD costs. **[ASSUMPTION]** Step sizes grow with the budget (`BUDGET_STEPS`), up to `BUDGET_MAX_LKR`.
- "What if": solve again at the next budget step and describe what improves.
- If no feasible build exists for a budget, **explain which constraints prevent it** (e.g. "no GPU in this catalogue fits the case and PSU within this budget"; "no case in this shop has a verified 3.5-inch bay, so `SSD + HDD` is not possible here").
- **`SSD + HDD` infeasible but `SSD only` feasible:** explain the reason (budget, no verified 3.5" bay, or no HDD in the catalogue) and offer the best `SSD only` build, clearly labelled as a fallback that does not match the selected mode. The app never presents it as an `SSD + HDD` build and requires the user to accept it (button) or change settings.

---

## 12. Two-shop rule

1. Each shop has its own catalogue and prices. **A build never mixes shops.**
2. Run the same request (same storage mode) through the optimiser for Shop A, then Shop B.
3. If only one shop can form a valid build, show it and explain why the other could not.
4. If both can: compare suitability. If the relative difference is within a **tolerance**, choose the **lower-priced** build; otherwise choose the **higher-suitability** build. Default tolerance **2%** **[ASSUMPTION]**; make it a parameter and support testing 0%, 2%, 5%.
5. Show both totals and the reason for the choice. The other shop's build stays viewable.

---

## 13. Explanations

Template-based text built from real results (no free-form LLM text). Examples:
- "The graphics card gets 28% of your budget because you selected gaming at 1080p."
- "We chose Part A over Part B because it scores about 12% higher for LKR 6,000 more."
- "Shop A is LKR 8,400 cheaper for this build."
- "The graphics card is at the 35th percentile and the processor at the 72nd percentile of what these shops sell, so the graphics card limits the build for gaming."
- Use-case reason, e.g. "Video editing needs many processor cores and plenty of memory, so the processor and memory get a larger share of your budget."
- **Resolution-/budget-aware Gaming RAM target:** when Gaming raises `ram_target_for_request(req)` to `32 GB` (at `1440p`/`4K`, or `1080p` with `budget_lkr >= GAMING_1080P_32GB_BUDGET_LKR`), state the `32 GB` target, why it was raised, and the chosen RAM capacity and LKR price (or note when a tighter budget kept `16 GB` to prioritise the GPU/CPU).
- **Cooler & thermal balance:** "The [cooler] supports [socket] and handles up to [N] W; the [CPU] draws up to [N] W. It is [N] mm tall and the case allows [N] mm." Plus `explain.thermal_balance_note` stating the headroom ratio (`N.N×`), when R12 required a `>= 220 W` tower cooler (or emitted a shop-constrained fallback warning), and the thermal headroom choice for the selected build style.
- **Motherboard platform balance:** "The [motherboard] uses a [chipset] chipset (class [1/2/3] — [Entry/Mainstream/High-End]), matching the [CPU]." When a High-tier CPU is paired with a class-2 vs class-3 board, explain the budget trade-off; when R11 emits a shop-constrained fallback warning, explicitly explain that no eligible class-2+ board was in stock for that socket in the chosen shop.
- **Chassis balance:** `explain.chassis_balance_note` states the selected case's derived physical class (`1` = Entry/Compact, `2` = Mainstream Mid-Tower, `3` = Enthusiast/Full-Tower), supported form factors, GPU length clearance (`mm`), and cooler height clearance (`mm`), explaining R13 requirements (or shop-constrained fallback warnings) and the Class-2 vs Class-3 trade-off for the chosen budget and style.
- **Storage, SSD only:** "You chose SSD only, so the build uses a [N] GB [NVMe/SATA] SSD and no hard disk."
- **Storage, Mixed:** "You chose SSD + HDD. The [N] GB SSD keeps the system fast, and the [N] GB HDD adds cheap extra space for large files, for LKR [N]."
- **Auto primary SSD budget scaling:** when `req.ssd_size_gb is None` and `auto_min_primary_ssd_gb(req) > MIN_PRIMARY_SSD_GB`, state the automatic minimum primary SSD capacity targeted for the chosen LKR budget and the selected SSD capacity, type (NVMe/SATA), and LKR price (or note when shop stock / budget stepped down to the largest feasible SSD).
- **Mixed not possible:** "An HDD could not be added because [this case has no verified 3.5-inch bay / the budget is too low / this shop lists no HDD that fits]. This is an SSD-only build."
- **Metric used:** "For video editing the processors are compared by a multi-core rendering score, not by gaming performance." (the sentence names the metric actually used, and a `proxy` or `estimated` score is labelled as such).
- **Saturation:** "For office work a processor above the 40th percentile of what these shops sell is already enough, so the budget went to memory and storage." (numbers from the computed build and `USE_PROFILES`).
- **Tiers:** "Tiers and percentiles compare parts sold by these two shops, not every part ever made. The original benchmark score is shown beside them."

Add short beginner help text for each part type (including "SSD vs HDD" and "What does the cooler do?"). Every number in an explanation must come from the computed build.

---

## 14. Dashboard (Streamlit, `app/app.py`)

| Area | Content |
|---|---|
| Mode switcher | Top-level selector (`Auto Build` [default] / `Manual Build`) keeping Auto Build untouched as the landing experience |
| Input panel (Auto Build) | Multiselect uses, budget select-slider, resolution dropdown (only if Gaming), brand dropdowns, **Storage mode dropdown (SSD only / SSD + HDD)**, primary-SSD-size dropdown, **HDD-size dropdown (only in SSD + HDD mode)**, build-style dropdown |
| Build list (Auto Build) | One row per slot (CPU, Cooler, Motherboard, RAM, Primary SSD, **HDD row only in SSD + HDD mode**, GPU, PSU, Case): resolved thumbnail/SVG placeholder (`src/media.py`), part name, price, budget share, change dropdown, lock toggle; "n / N required selected" (N = 8 with a GPU, 7 without); running total; money left; shop display name (`config.shop_display_name`); storage-mode label |
| Buttons (Auto Build) | **Auto Build**, **Fix my build**, **Show the other shop's build**, **Export** (and "Accept SSD-only fallback" when 11.7 applies) |
| Manual Build view | Live Partial-Build Summary Bar (**Estimated Total (LKR)**, **Draws About (W) + Suggested PSU (W)**, **Parts Chosen**); guided unified part pickers (`CPU → Motherboard → RAM → Air Cooler → GPU [optional] → SSD [optional] → HDD [optional] → PSU → Case`) in compact cards with resolved thumbnails/SVG placeholders, collapsed per-slot `"Filter & sort"` expanders (Search, Price/Name Sort, 2–3 key slot filters, `"Showing X of Y"` count badge, preserving active selections) and `[Both Shops]` / `[Gamestreet only]` / `[MSK Computers only]` (or Sample) badges; **Smart Compatibility Filter** toggle (default ON); optional Use-Case selector; live `R1`–`R13` status bar; **Build & Compare Shops** side-by-side shop comparison with resolved thumbnails, total LKR savings, exact vs substituted counts, inline substitute dropdowns for unavailable parts, Power & PSU Load Meter, `R1`–`R13` checklist, Balance insights, and per-shop CSV/PDF export |
| Panels | Compatibility (per rule R1–R13, coloured), Power load (green/amber/red), Performance, platform, thermal & chassis balance, Shop comparison |
| Charts (Plotly) | Budget split bars, **Pareto Efficiency Frontier & Value Outliers** (separate CPU & GPU plots with log-linear trend, Pareto frontier line, `Undervalued Gem` / `Fair Value` / `Overpriced Outlier` labels, and "Top Undervalued Gems" table), **Live Budget Sensitivity & Diminishing Returns Curve** (on-demand/cached, with Kneedle Sweet Spot marker, current-budget marker, marginal gain per LKR 100k, and hardware tier upgrades), shop price comparison |
| Footer | "Prices as of [date], from [shop]. Availability is not checked." plus required dataset attributions and the note that tiers are relative to the two shops' stock |

Use `st.session_state` for the current build, locks, storage mode, chosen shop, and Manual Build state (`manual_*` keys). Keep a clean, simple layout aimed at beginners; show reasons next to every warning/fail.

---

## 15. Export

- **CSV:** one row per part: slot, part name, shop, price_lkr, budget_share, price date (HDD row only when present); plus the **storage mode** (or `HDD only (Manual Build)` when applicable), total and money left. Supports both Auto Build recommendations and finalised single-shop Manual Builds (via `manual_builder.to_recommendation`).
- **PDF (ReportLab):** title, selections (including storage mode), build table, compatibility results (R1–R13), power load, performance, platform, thermal & chassis balance, explanations, price-date footer, attributions. Supports both Auto Build and Manual Build.

---

## 16. Testing and evaluation

Write automated tests (`pytest`) and notebook evidence:

| Area | Method | Evidence |
|---|---|---|
| Data matching | Manual inspection of a random sample + all rule fields | Match accuracy, unresolved items, coverage |
| Data analysis | Plots and stats reproduce from cleaned files | Notebook, figures, sample counts |
| **Market reference set** | Check it contains only shop-stocked parts with verified scores; **adding old dataset-only parts must not change any shop part's percentile or tier**; report set size per category | Table of sizes, test result |
| **Tier method comparison** | Percentile bands (primary) vs K-Means (and optional Jenks): feature correlations (how 1-D is the data), Adjusted Rand Index, silhouette per k, cluster profiles, boundary parts | Correlation table, ARI, silhouette, cluster profiles, visuals, written conclusion on K-Means suitability |
| **Tier stability** | For **each** method: re-compute with bootstrap resamples and by dropping one shop; report **how many parts change tier** and **the change in each part's percentile** (median and maximum) | Stability numbers per method, limitations |
| **Small-sample behaviour** | Force a reference set below `MIN_PARTS_FOR_KMEANS`: confirm K-Means comparison is skipped with a message, and percentile-band tiers (the primary method) still work and are labelled | Test |
| **Use-specific metrics** | For every use, the metric named in `USE_PROFILES` is the one used; a processor above `cpu_target_pct` adds nothing for that use (Office); a part missing a needed metric is excluded for that request only; a proxy is accepted only when Spearman ≥ `PROXY_MIN_SPEARMAN`; a Gaming + Video request needs both CPU metrics | Test table |
| **Balance indicator** | Test known CPU/GPU pairs on both sides of `BALANCE_PCT_GAP`; confirm a part just across a tier boundary does not change the message; sensitivity at 20/30/40 | Test table, count of builds whose message changes |
| Regression (if run) | Linear vs Random Forest (and MLP if run) on held-out data (random split + newest generation held out) | MAE, RMSE, R², split strategy |
| Compatibility | Manually verified good and bad builds for **every rule R1–R13** | Error table; hard incompatibilities blocked |
| **Air cooler (R5–R7, R12)** | Socket not supported; cooler too tall for case; cooler weaker than CPU (80–100% = warning, <80% = fail); boxed-cooler CPU with weak cooler (warning); missing height or power (unverified); **R12 thermal balance:** High-tier / X3D / unlocked / ≥105 W CPU rejects `< COOLER_HIGH_CPU_MIN_W` (`220 W`, incl. `BOREAS E1-210 LITE` `200 W`) when shop stocks `>= 220 W` tower coolers (`fail`), relaxes to explicit `warning` only when shop has none; `best_performance` rewards higher-capacity `240–270 W` coolers without penalising high-wattage CPUs; `best_value` allows entry coolers for entry `<= 104 W` non-X3D/non-K CPUs without overpaying | Test table & real-catalogue integration tests |
| **Storage mode and drive bays (R10)** | `SSD only` never contains an HDD; `SSD + HDD` contains exactly one HDD when feasible; HDD with a case lacking a 3.5" bay (fail); SATA SSD with a case lacking a 2.5" bay (fail); M.2 SSD needs no bay; HDD never counts as the primary drive; `SSD only` with an HDD present (fail); missing bay counts (unverified, case excluded); `SSD + HDD` infeasible gives an explained SSD-only fallback that is clearly labelled | Tests |
| **Platform balance (R11 & `board_class`)** | All chipsets map cleanly to `board_class` (`1`/`2`/`3`); unknown chipset stays `None` (`unverified`, excluded); entry ≤65 W CPU allows class-1 board (`pass`); Mid/High/X3D/`X`/`K`/`>65 W` CPU rejects class-1 board (`fail` standalone / when class-2+ exists, `warning` only when shop lacks any eligible class-2+ board); `7600X3D` at LKR 525k picks class-2 B650/B840/B850; High-tier CPU at ≥`BOARD_HIGH_BUDGET_LKR` upgrades to class-3 in `best_performance` when budget permits while `best_value` stays at R11 minimum | Unit, optimiser, and live real-catalogue tests |
| **Chassis balance (R13 & `case_class`)** | `case_class` derived strictly from physical specs (zero price/brand inputs): 37/37 real cases and 11/11 sample cases classified; missing critical case dimension stays `None` (`unverified`, excluded); missing optional `drive_bays_3_5` does NOT invalidate `case_class` in `ssd_only` mode; High-tier CPU, High-tier / `>= 250 W` GPU, or Class-3/EATX board rejects Class-1 case (`fail` standalone / when Class-2+ exists, `warning` only when shop lacks compatible Class-2+); LKR 500k+ builds pick Class-2 mid-towers and LKR 700k–1M+ `best_performance` builds upgrade to Class-3 enthusiast chassis (`ASUS TUF GAMING GT501`+) when headroom permits, while `best_value` never overpays above R13 minimum and LKR 150k–250k budget builds stay on Class-1 cases | Unit, optimiser, and live real-catalogue tests |
| **Gaming RAM scaling (`ram_target_for_request`)** | `1080p` below `GAMING_1080P_32GB_BUDGET_LKR` keeps `16 GB` target; `1440p`/`4K` and `1080p >= 450k` raise target to `32 GB`; `suitability(build, uses, req)` matches CP-SAT integer `ram_suit` exactly; LKR 700k–1.2M real `1440p`/`4K` builds step up to `32 GB` DDR5 without downgrading GPUs or breaking `min_feasible_price` | Unit and live real-catalogue tests |
| **Auto primary SSD scaling (`auto_min_primary_ssd_gb` & NVMe preference)** | `auto_min_primary_ssd_gb` scales `250 / 500 / 1000 / 2000 GB` across `SSD_500GB_BUDGET_LKR` / `SSD_1TB_BUDGET_LKR` / `SSD_2TB_BUDGET_LKR`; explicit `req.ssd_size_gb` overrides; `min_feasible_price` unaffected; graceful step-down when shop lacks larger SSDs; live real `ssd_hdd` builds scale 256 GB (250k) → 512 GB (500k) → 1 TB NVMe (875k–1M) → 2 TB NVMe (1.5M–2M) without downgrading GPU/CPU tiers | Unit and live real-catalogue tests |
| **Manual Build & two-shop substitution (`src/manual_builder.py`)** | Unified catalogue deduplicates shared SKUs accurately (`307` unique real SKUs: `269` both, `18` A-only, `20` B-only); `summarize_partial_selection` computes live partial counts, min–max LKR totals, incremental `power.py`-aligned wattage (`BASE_SYSTEM_W` + CPU + GPU + `HDD_EXTRA_W`), and suggested PSU wattage (honouring 130% margin + GPU `recommended_psu_w`, `0` when empty); `get_slot_filter_options` & `apply_slot_filters_and_sort` verify search, per-slot filters across all 9 slots, price/name sort orders, composition with Smart Filter, and preservation of currently selected compatible parts; Smart Filter ON hides incompatible options while Filter OFF allows free picks with live `R1`–`R13` pass/warning/fail checks; storage freedom supports SSD-only, HDD-only (`R10` non-blocking warning tip with 3.5" bay check while Auto Build `R10` stays `fail`), and SSD+HDD (blocking zero storage); single-shop comparison never mixes shops, auto-substitutes compatible parts for shop-exclusive picks (e.g., `7800X3D`, `TOSHIBA` HDD) ranked deterministically, honours inline substitute overrides with live price/savings/rule recalculation, and exports valid CSV/PDF with mandatory footer; `app/app.py` AST purity and default Auto Build + Manual Build `AppTest` smoke tests remain 100% green | Unit, real-catalogue integration, and Streamlit `AppTest` tests |
| **Shop display names & product media (`config.shop_display_name`, `src/media.py`)** | `config.shop_display_name` maps `shop_a`/`shop_b` to `Gamestreet`/`MSK Computers` for `real` and `Sample Shop A`/`Sample Shop B` for `sample` across `app/app.py`, `manual_builder.py`, `explain.py`, `export.py`, `recommender.py`, `optimizer.py`, and `rules.py` (keeping internal `ShopId` and CSV filenames unchanged); `data/manual_entry/product_images.csv` pre-populated with all 307 unique real SKUs and preserves manual edits on re-generation; all 9 local SVG placeholders exist under `assets/images/placeholders/`; `resolve_part_image` resolves valid local files & `http(s)://` URLs and falls back cleanly on missing/broken local paths; `image_coverage_summary` reports accurate custom vs placeholder counts; `app/app.py` AST purity and Auto/Manual `AppTest` checks pass | Unit (`test_media.py`) & `AppTest` tests |
| **Data Science Analytics (`src/analytics.py`)** | `compute_value_frontier` identifies exact non-dominated Pareto parts and classifies `Undervalued Gem` / `Fair Value` / `Overpriced Outlier` via `±VALUE_OUTLIER_Z_THRESHOLD` (`1.0σ`) log-linear residuals separately per CPU/GPU metric (never mixing scales or plotting missing prices as zero); `compute_budget_sensitivity_curve` + `detect_budget_sweet_spot` compute valid single-shop budget curves, marginal gains per LKR 100k, upgrade notes, and Kneedle elbow; `Auto Build -> Charts` Pareto & on-demand Sensitivity smoke check passes while preserving `test_core_app_has_zero_dependency_on_ml3_or_mlp` and `test_app_py_has_no_forbidden_imports_or_business_rules` | Unit (`test_analytics.py`) & Streamlit `AppTest` tests |
| **Thin FastAPI REST Bridge (`api/`)** | FastAPI `TestClient` verifies all 15 REST endpoints (`GET /api/health`, `GET /api/meta/options`, `POST /api/auto/{budget-list,recommend,compatible-parts,edit-build,fix-build,what-if}`, `GET /api/manual/catalogue`, `POST /api/manual/{evaluate,compare}`, `GET /api/analytics/{pareto,shop-prices}`, `POST /api/analytics/budget-sensitivity`, `POST /api/export/{csv,pdf}`), static `/assets/images/...` SVG serving, stateless `part_id` validation (rejecting cross-shop IDs with HTTP 400), AST purity of `api/` (zero business logic / forbidden imports), and zero regression to `app/app.py` and existing 300 tests | Integration & AST tests (`tests/test_api.py`) |
| Power estimate | Compare with published component power; test the 50 W allowance and the HDD extra | Assumptions and test cases |
| Optimiser | 50–100 generated requests across uses, budgets, preferences, **both storage modes**; verify every output | **Zero rule violations, zero budget violations, zero storage-mode violations** |
| Two-shop rule | Identical requests vs both shops; tolerances 0/2/5% | Decisions follow the rule; no mixed-shop build |
| Build quality | Compare with baselines: cheapest compatible, random compatible, "all money on the GPU" | Suitability, cost, trade-offs |
| Reviewer rating (optional) | 5–10 reviewers rate 10–15 scenarios 1–5, order hidden, with consent | Anonymous ratings, sample size, limitations |

Also test: only one shop can form a build; infeasible budgets (app must explain why); deliberately incompatible manual edits; missing prices or specs (never zero); a shop with no case that has a verified 3.5" bay (`SSD + HDD` explained as impossible, `SSD only` still works). Report real results; if a target is missed, say why and what it affects.

**Research questions the evaluation should answer:** (1) how specs, benchmarks and prices compare across the two shops; (2) whether percentile-band tiers are stable and interpretable **within the parts these shops sell**, and whether K-Means adds anything over them (agreement, stability, one-dimensional structure); (3) how builds change across uses, budgets, shops **and storage modes** (what the HDD costs and what is traded away to afford it); (4) whether optimised builds satisfy rules more consistently than simple baselines; (5) if data allows, whether specs predict benchmark scores better than a linear baseline and whether a small MLP adds anything; (6) whether use-specific metrics change the recommended builds compared with a single gaming score.

---

## 17. Implementation order (gated build plan)

**How to use this section.** The steps run in order. For every step: (a) re-read the sections under **Read first**; (b) do the work; (c) run `pytest`; (d) check every **Done when** item; (e) record real results in `PROGRESS.md` and any choice the spec did not cover in `DECISIONS.md`. A step that cannot meet its "Done when" list is **not finished**: stop and ask the user (Section 0, rule 4). **Checkpoints** (after Steps 3, 5, 9 and 12): write a short summary in `PROGRESS.md` and **stop for user review** before the next step. If the run is unattended, continue but mark the checkpoint "not reviewed" so the user sees it later.

**Step 1 — Skeleton, config, types, synthetic data**
- Read first: Sections 0, 4.1, 5.8, 20, 22.1, 22.2, 22.4, 22.5.
- Do: create the folder tree (4.1); `src/config.py` with every constant in 22.4; `src/models.py` with the types in 22.1; `requirements.txt` (pinned); synthetic data generator.
- Done when: the tree matches 4.1; every constant in 22.4 exists in `config.py` with the stated default; `tests/test_models.py` and `tests/test_sample_data.py` pass; the generated sample files meet the counts and trap cases in 22.5 and the app header and file names say **SYNTHETIC DATA**.

**Step 2 — Data loading and dataset audit**
- Read first: Sections 5.1–5.4, 19.
- Do: `data_loader.py`; `01_dataset_audit.ipynb` run on the real files; source register.
- Done when: the notebook has been executed and shows real counts, missing-value rates and licence notes, **or** states plainly that a file could not be downloaded. The supplied shop files are loaded and the counts in Section 23.1 are reproduced (Shop A 287 rows, Shop B 289 rows, per-category counts), or any difference is explained. Per-metric benchmark coverage (Section 8.1) is reported and the coverage gate is applied: if a needed metric covers less than `MIN_METRIC_COVERAGE` of the shop CPUs or GPUs and no validated fallback exists, stop and ask the user. If a download fails or a licence is unclear, **stop and ask the user**; never continue by inventing field names.

**Step 3 — Cleaning, matching, catalogues** (**Checkpoint 1**)
- Read first: Sections 5.5–5.7, 22.2, 23.
- Do: `matching.py`, `prices.py`; name parsers and lookup tables (23.3) with `tests/test_shop_files.py`; manual-entry templates in `data/manual_entry/` (23.7); `02_cleaning_and_matching.ipynb`; review sheet; `catalogue_shop_a.csv` and `catalogue_shop_b.csv`; `data_dictionary.md`.
- Done when: both catalogue files have **exactly** the columns in 22.2; no critical field holds 0, `-1` or an empty string for "unknown" (unknown is empty/`None`); the match review sheet exists; benchmark coverage % and verified drive-bay counts are reported with real numbers. The parsers reproduce the coverage figures in 23.3 on the supplied files. A manual-entry template exists for every field the files do not provide. At **Checkpoint 1** give the user the coverage table (eligible vs missing per slot) and the manual-entry priority (23.7); until verified values come back, continue development on the synthetic data (`DATA_SOURCE = "sample"`) and say so in `PROGRESS.md`. Never fill a missing value to make a build possible.

**Step 4 — Market reference set and exploratory analysis**
- Read first: Sections 6, 7.1 (reference population), 8.1, 22.6.
- Do: `reference_set.py`; `03_exploratory_analysis.ipynb`.
- Done when: `market_reference_set.csv` holds only shop-stocked parts with verified scores, one row per metric and `benchmark_key`; the test "adding old dataset-only parts does not change any shop part's percentile or tier" passes; set sizes per category are reported; the charts follow the chart rules in Section 6.

**Step 5 — Tiers (percentile bands primary, K-Means comparison)** (**Checkpoint 2**)
- Read first: Sections 7.1, 8.1, 16 (tier rows), 22.6.
- Do: `tiers.py` (per metric); `04_cpu_gpu_tiers.ipynb`.
- Done when: percentile-band tiers are stored in the catalogues; the K-Means comparison runs when a category has at least `MIN_PARTS_FOR_KMEANS` parts and is skipped with a message otherwise; the notebook answers the five evaluation questions in 7.1 with real numbers; stability results (tier changes **and** percentile change) are reported; the small-sample test passes.

**Step 6 — ML-3 go/no-go**
- Read first: Sections 7.2, 7.3, 5.4.
- Do: for each metric that may need estimates (`cpu_mt`, `gpu_compute`), count models with a benchmark score and complete features in the wider dataset; apply the go/no-go rule; test the `cpu_mt` proxy against `PROXY_MIN_SPEARMAN`.
- Done when: the decision and the counts are in `PROGRESS.md`; on "go", `05_regression_and_optional_mlp.ipynb` reports MAE, RMSE and R² on a random split and a newest-generation split, against the linear baseline; on "no-go", the reason is written and nothing else depends on ML-3.

**Step 7 — Rules and power**
- Read first: Sections 9, 10, 22.1, 22.3, 22.6.
- Do: `rules.py` (R1–R10, pure functions); `power.py`.
- Done when: tests cover **every** rule R1–R10 with at least one pass, one fail and one `unverified` case (where the rule can be `unverified`); the R7 and R10 test tables in Section 16 pass; the power tests include the 50 W allowance and the HDD extra.

**Step 8 — Scoring**
- Read first: Sections 8.1–8.4, 22.6.
- Do: `scoring.py`.
- Done when: tests cover percentile calculation (including ties and n = 1), per-use suitability averaged over several uses, the saturating CPU and GPU terms, the metric chosen per use, a part missing a needed metric (excluded for that request only), dropping the GPU term, the storage term with and without an HDD, and the balance indicator on both sides of `BALANCE_PCT_GAP`.

**Step 9 — Optimiser for one shop** (**Checkpoint 3**)
- Read first: Sections 8.2, 8.3, 9, 11, 22.3, 22.6.
- Do: `optimizer.py` (budget, R1–R13, both storage modes, two styles, soft locks).
- Done when: the property test in 22.8 (60 generated requests, both storage modes, two styles) shows **zero** rule, budget and storage-mode violations, checked by calling `rules.check_build` on every output; results are identical on two runs (determinism, 22.6); the infeasible-case tests return explained reasons.

**Step 10 — Recommender**
- Read first: Sections 11.4–11.7, 12, 22.3, 22.6.
- Do: `recommender.py` (two-shop rule, locks, auto-fix, budget list per storage mode, what-if, SSD-only fallback).
- Done when: tests cover the two-shop rule at tolerances 0%, 2% and 5%; a build never mixes shops; the SSD-only fallback is labelled and never presented as `SSD + HDD`; the budget list starts at the cheapest valid build for the chosen storage mode.

**Step 11 — Explanations**
- Read first: Sections 13, 22.3.
- Do: `explain.py`.
- Done when: every number in every explanation is read from the computed build (a test compares explanation numbers with the build); all templates in Section 13 exist.

**Step 12 — Dashboard and export** (**Checkpoint 4**)
- Read first: Sections 3, 14, 15, 22.7.
- Do: `app/app.py` (UI only); `export.py`.
- Done when: `streamlit run app/app.py` starts; the sample-data banner shows when sample data is loaded; the HDD row and HDD-size box appear only in `SSD + HDD` mode; the mandatory footer is on every results view and export; CSV and PDF export work; `app.py` contains no business rules (it only calls `recommender`, `rules`, `explain`, `export`).

**Step 13 — Evaluation and README**
- Read first: Sections 6, 16, 20.
- Do: `06_evaluation.ipynb`, baselines, final test run, README.
- Done when: every row of the Section 16 table has evidence; the five research questions are answered with real numbers; missed targets are reported with the reason; the README covers every item listed in Section 20.

**Step 14 — Optional, last**
- DL-1 MLP, ML-4 budget-share model, reviewer study (Sections 7.3, 7.4, 16). The core app must still run if these are absent.

**If effort is limited, keep this priority:**
1. Must: verified catalogues, data analysis, compatibility rules, power estimate, optimiser, two-shop logic, working dashboard.
2. Core ML: CPU and GPU percentile-band tiers (reference set) with the K-Means comparison and stability evaluation; ML-3 regression joins the core if its data check passes.
3. Planned: benchmark regression (if the data check passes).
4. Cut first: optional MLP, optional budget-share model, reviewer study, then non-essential dashboard features. If drive-bay data collection is too slow, offer `SSD + HDD` only for the cases whose 3.5" bay count is verified rather than guessing.

---

## 18. Edge cases the code must handle

- Shop list missing or partial → run with the available shop and say so.
- A part matched to specs but no benchmark → exclude from tier-based scoring unless an *estimated* score is allowed (ML-3 validated); label it.
- Product listed by only one shop → keep, flag as single-shop in the price comparison; it still counts in the market reference set.
- No feasible build for a budget/style → explain the blocking constraints.
- **A required slot has no eligible part** (for example every GPU lacks a verified length and power) → say which field is missing and for how many parts (Data coverage tab); do not build and do not fill the gap.
- Missing rule fields → `unverified`, excluded from auto recommendations.
- Price far from the other shop's price for the same part → flag for review during data prep.
- A CPU with unknown or contradictory power data → `unverified` (R7 and R9 cannot be confirmed), excluded from auto recommendations unless entered by hand.
- Cooler with unknown height or supported power → `unverified`, excluded from auto recommendations.
- **`SSD + HDD` selected but the shop lists no HDD, no case has a verified 3.5" bay, or the budget is too low → explain, offer the labelled SSD-only fallback (Section 11.7).**
- **`SSD only` selected → never add an HDD, even if the budget allows it and the case has a bay.**
- **HDD-only storage (no primary SSD) → fail; a primary SSD is always required.**
- **Reference set too small for the K-Means comparison → skip it; percentile-band tiers (the primary method) are always available (Section 7.1).**

---

## 19. Licensing, ethics and attribution (affects code and UI)

- Record name, version, URL, download date, licence and required attribution for every dataset (source register).
- TechFuelHQ (CC BY 4.0) **requires attribution** if used — include an attribution line in the app footer/About page and the PDF export.
- docyx data originates from PCPartPicker; a repo licence does not settle the terms of scraped source data — note this in the About page/report.
- Manufacturer-page data (drive bays, cooler specs, power figures) entered by hand: record URL and date; use for the academic purpose only.
- Shop price data: use only for the agreed academic purpose, credit the shops as sources, **do not republish or use commercially**. Do not commit raw shop files to any public repository (add `data/raw/` to `.gitignore`).
- No scraping and no unofficial APIs unless a shop agrees in writing.
- Reviewer study (if run): voluntary, informed consent, no unnecessary personal data, anonymous results.

---

## 20. Coding conventions

- Python 3.10+; `pandas`, `numpy`, `scikit-learn`, `rapidfuzz`, `ortools`, `streamlit`, `plotly`, `reportlab`, `joblib`, `scipy`, `statsmodels`, `pytest` (optional: `shap`, `matplotlib`, `seaborn`).
- Local storage: CSV files (SQLite optional).
- All tunable constants (weights, targets, thresholds, tolerance, budget step, file paths, resolution floors, **HDD_EXTRA_W, HDD_CREDIT, MIN_PRIMARY_SSD_GB, SSD_500GB_BUDGET_LKR, SSD_1TB_BUDGET_LKR, SSD_2TB_BUDGET_LKR, NVME_PRIMARY_BONUS_BEST_PERF, NVME_PRIMARY_BONUS_BEST_VALUE, DEFAULT_STORAGE_MODE, GAMING_HIGH_RES_RAM_TARGET_GB, GAMING_1080P_32GB_BUDGET_LKR, COOLING_HEADROOM_WEIGHT, COOLING_HEADROOM_WEIGHT_BEST_VALUE, COOLER_HIGH_CPU_MIN_W, COOLER_HIGH_CPU_POWER_W, COOLER_CAPACITY_CAP_W, COOLER_CAPACITY_WEIGHT_BEST_PERF, COOLER_CAPACITY_WEIGHT_BEST_VALUE, BOARD_HIGH_BUDGET_LKR, BOARD_CLASS_BONUS_BEST_PERF, BOARD_CLASS_BONUS_BEST_VALUE, BOARD_CLASS_PENALTY, CASE_CLASS_3_MIN_GPU_MM, CASE_CLASS_3_MIN_COOLER_MM, CASE_CLASS_2_MIN_GPU_MM, CASE_CLASS_2_MIN_COOLER_MM, CASE_HIGH_GPU_POWER_W, CASE_MID_BUDGET_LKR, CASE_HIGH_BUDGET_LKR, CASE_CLASS_BONUS_BEST_PERF, CASE_CLASS_BONUS_BEST_VALUE, CASE_CLASS_PENALTY, TIER_METHOD, TIER_BAND_EDGES, TIER_TIE_TOLERANCE_PCT, BALANCE_PCT_GAP, MIN_PARTS_FOR_KMEANS, k ranges, SOLVE_MAX_DETERMINISTIC_TIME, TEST_SOLVE_MAX_DETERMINISTIC_TIME, METRICS, MIN_METRIC_COVERAGE, PROXY_MIN_SPEARMAN, KMEANS_MIN_FEATURE_COVERAGE, BUDGET_STEPS**) live in `src/config.py`.
- Deterministic results: fixed random seeds for K-Means, regression and sampling.
- Keep raw data immutable; all transformations scripted and reproducible.
- README must include: setup, how to place real shop files, **how to enter drive-bay, cooler and CPU-power data and refresh the market reference set**, how to run notebooks, how to run tests, `streamlit run app/app.py`.
- Short commit-sized steps; run tests after each module.

---

## 21. Glossary (for UI help text and report)

**Benchmark** – a defined test of a part's performance · **K-Means** – unsupervised grouping into k clusters · **Silhouette score** – −1 to 1 measure of cluster fit · **Regression** – predicting a number from other values · **MAE / RMSE / R²** – average error / root mean squared error / share of variation explained · **Random Forest** – many decision trees combined · **Held-out data** – data kept for testing only · **Data leakage** – target/test information entering training · **Fuzzy matching** – matching similar but not identical names · **Percentile score** – position (0–100) within its own group (here: the parts these shops sell) · **Market reference set** – the CPUs/GPUs stocked by the shops with verified scores, used for tiers and percentiles · **Suitability score** – project-defined build score, not real speed · **Soft lock** – a part kept unless no alternative · **Socket / chipset / form factor** – CPU connection / board control chip / board or case size standard · **DDR4 / DDR5** – memory types, not interchangeable · **TDP / board power** – how much power a part can draw · **PPT / Maximum Turbo Power** – the highest sustained power an AMD / Intel CPU is allowed to draw · **PSU** – power supply unit · **Air cooler** – a heatsink with a fan that sits on the CPU; its height must fit under the case side panel · **NVMe** – fast M.2 SSD interface · **SSD / HDD** – solid-state (fast) / hard-disk (slow, cheap, large) drive · **Storage mode** – the user's choice between `SSD only` and `SSD + HDD` (an SSD for the system plus an HDD for extra space) · **Drive bay (2.5" / 3.5")** – a slot in the case that holds a SATA SSD (2.5") or an HDD (3.5") · **Price snapshot** – a shop's prices on one date.

---

## 22. Implementation contract (binding)

This section fixes the names, columns, signatures and numbers that Sections 1–21 leave open. Modules written at different times must fit together, so **use these names exactly**. Values marked **[ASSUMPTION]** are defaults; keep them in `config.py`. Anything not covered here or elsewhere in the spec: choose the simplest option, write it in `DECISIONS.md`, and tell the user at the next checkpoint.

### 22.1 Core types (`src/models.py`)

```python
from dataclasses import dataclass, field
from typing import Any, Literal, Mapping, Optional

Slot = Literal["cpu", "cooler", "motherboard", "ram", "ssd", "hdd", "gpu", "psu", "case"]
StorageMode = Literal["ssd_only", "ssd_hdd"]          # UI labels: "SSD only", "SSD + HDD (Mixed)"
Style = Literal["best_performance", "best_value"]
Status = Literal["pass", "warning", "fail", "unverified"]
ShopId = Literal["shop_a", "shop_b"]

REQUIRED_SLOTS = ("cpu", "cooler", "motherboard", "ram", "ssd", "psu", "case")   # gpu and hdd are conditional

@dataclass(frozen=True)
class Metric:
    benchmark_key: str                # benchmark model (CPU model or GPU chip); several products may share one
    score: float
    type: Literal["measured", "modelled", "estimated", "proxy"]
    percentile: float                 # 0-100 within that metric's market reference set
    tier: int                         # 0 = lowest

@dataclass(frozen=True)
class Part:
    part_id: str                      # unique across both shops, e.g. "shop_a:cpu:0007"
    slot: Slot                        # primary storage is "ssd", bulk storage is "hdd"
    shop: ShopId
    name: str                         # shop_product_name as listed
    brand: str
    price_lkr: int                    # whole LKR, never None for a purchasable part
    price_date: str                   # ISO date of the shop list
    specs: Mapping[str, Any]          # keys exactly as in 22.2; unknown = None (never 0, "", -1)
    metrics: Mapping[str, Metric] = field(default_factory=dict)   # key = metric name (22.4 METRICS); cpu and gpu parts only
    reference_only: bool = False          # True = in reference set but not purchasable

@dataclass(frozen=True)
class Request:
    uses: tuple[str, ...]             # keys of USE_PROFILES in config.py
    resolution: Optional[Literal["1080p", "1440p", "4K"]]   # only when "gaming" in uses
    budget_lkr: int
    cpu_brand: Literal["any", "intel", "amd"] = "any"
    gpu_brand: Literal["any", "nvidia", "amd"] = "any"
    storage_mode: StorageMode = "ssd_only"
    ssd_size_gb: Optional[int] = None     # None = auto
    hdd_size_gb: Optional[int] = None     # None = auto; ignored in ssd_only
    style: Style = "best_performance"

@dataclass(frozen=True)
class Build:
    shop: ShopId
    storage_mode: StorageMode
    parts: Mapping[str, Part]             # key = slot; "gpu" absent if not required; "hdd" present only in ssd_hdd
    locked: frozenset[str] = frozenset()  # slots the user locked

    def total_price(self) -> int: ...

@dataclass(frozen=True)
class RuleResult:
    rule_id: Literal["R1","R2","R3","R4","R5","R6","R7","R8","R9","R10","R11","R12","R13"]
    status: Status
    reason: str                           # plain language; every number comes from the build

@dataclass(frozen=True)
class SolveResult:
    status: Literal["optimal", "feasible", "infeasible"]
    build: Optional[Build]
    suitability: Optional[float]          # 0-1
    blocking: tuple[str, ...] = ()        # plain-language reasons when infeasible
    dropped_preferences: tuple[str, ...] = ()   # e.g. "cpu_brand", "ssd_size" if relaxed (22.6)
    changes: tuple[str, ...] = ()         # auto-fix: one reason per replaced part

@dataclass(frozen=True)
class Recommendation:
    request: Request
    results_by_shop: Mapping[ShopId, SolveResult]
    chosen_shop: Optional[ShopId]
    choice_reason: str
    rules_by_shop: Mapping[ShopId, tuple[RuleResult, ...]] = field(default_factory=dict)
    peak_w_by_shop: Mapping[ShopId, int] = field(default_factory=dict)
    psu_load_by_shop: Mapping[ShopId, tuple[float, Literal["green","amber","red","fail"]]] = field(default_factory=dict)
    recommended_psu_w_by_shop: Mapping[ShopId, int] = field(default_factory=dict)
    balance_by_shop: Mapping[ShopId, tuple[Literal["balanced","gpu_limits","cpu_limits"], int]] = field(default_factory=dict)
    price_dates: Mapping[ShopId, str] = field(default_factory=dict)
```

**Missing values:** unknown = `None` (CSV: empty cell). A rule that needs a `None` value returns `unverified`; the part is excluded from automatic builds (Section 9). Nothing is ever replaced by 0.

### 22.2 Catalogue columns (`catalogue_shop_a.csv`, `catalogue_shop_b.csv`)

One wide table, one row per purchasable part. **snake_case, units in the name, booleans as `true`/`false`, lists separated by `;`.** Columns that do not apply to a slot are empty.

| Group | Columns |
|---|---|
| Common | `part_id`, `slot`, `shop`, `shop_product_name`, `name`, `brand`, `model_code`, `warranty`, `price_lkr`, `price_date`, `match_status`, `match_method`, `match_confidence`, `spec_source`, `source_url`, `date_verified` |
| Metrics (cpu and gpu rows) | For each metric in `METRICS` (`cpu_gaming`, `cpu_mt`, `gpu_gaming`, `gpu_compute`): `<metric>_key` (benchmark model; several products may share one), `<metric>_score`, `<metric>_type` (`measured`, `modelled`, `estimated` or `proxy`), `<metric>_pct`, `<metric>_tier`; plus `tier_method`. A CPU row fills only the `cpu_` metrics, a GPU row only the `gpu_` ones |
| cpu | `socket`, `generation`, `release_year`, `cores`, `threads`, `base_clock_ghz`, `boost_clock_ghz`, `cache_mb`, `processor_power_w`, `power_definition` (`max_turbo`\|`ppt`\|`tdp`), `integrated_graphics`, `boxed_cooler_included` |
| cooler | `supported_sockets`, `supported_power_w`, `cooler_height_mm` |
| motherboard | `socket`, `chipset`, `board_class` (`1`\|`2`\|`3`; unknown = empty/`None`, never `0`), `memory_type` (`DDR4`\|`DDR5`), `form_factor` |
| ram | `ddr_generation`, `capacity_gb`, `module_count`, `speed_mhz` |
| ssd / hdd | `capacity_gb`, `storage_type` (`m2_nvme`\|`sata_ssd`\|`hdd`), `drive_form` (`m2`\|`2.5in`\|`3.5in`) |
| gpu | `gpu_model`, `gpu_vendor` (`nvidia`\|`amd`), `release_year`, `vram_gb`, `board_power_w`, `length_mm`, `recommended_psu_w` |
| psu | `rated_wattage_w` |
| case | `supported_form_factors`, `max_gpu_length_mm`, `max_cooler_height_mm`, `drive_bays_3_5`, `drive_bays_2_5`, `case_class` (`1`\|`2`\|`3`; derived strictly from physical specs, unknown = empty/`None`, never `0`) |

`market_reference_set.csv` columns: `metric`, `category` (`cpu` or `gpu`), `benchmark_key`, `model_name`, `benchmark_score`, `benchmark_type`, `cores`, `threads`, `processor_power_w`, `vram_gb`, `board_power_w`, `part_ids` (all products sharing this benchmark model, `;`-separated), `shops` (e.g. `shop_a;shop_b`), `price_snapshot_dates`, `reference_only`. One row per `metric` and `benchmark_key` (spec columns apply to the respective category; non-applicable cells stay empty/`None`).

### 22.3 Module API (public functions; keep these signatures)

```python
# data_loader.py
def load_catalogue(shop: ShopId, source: Literal["real", "sample"]) -> list[Part]: ...
# reference_set.py
def build_reference_set(cat_a: list[Part], cat_b: list[Part]) -> "pd.DataFrame": ...    # 22.2 columns
# tiers.py
def percentile_rank(score: float, reference_scores: list[float]) -> float: ...            # 22.6
def assign_band_tiers(ref: "pd.DataFrame", metric: str) -> "pd.DataFrame": ...             # adds percentile, tier, tier_method
def fit_kmeans_comparison(ref: "pd.DataFrame", metric: str) -> Optional[dict]: ...         # None if below MIN_PARTS_FOR_KMEANS or too few features
# scoring.py
def weights_for(use: str, gpu_included: bool) -> dict[str, float]: ...                     # one use; GPU weight dropped and renormalised if no GPU
def metrics_needed(req: Request) -> frozenset[str]: ...                                    # cpu/gpu metrics of the selected uses (gpu metrics only if a GPU is included)
def is_eligible(part: Part, req: Request) -> bool: ...                                     # critical fields known AND every needed metric present
def targets_for(uses: tuple[str, ...]) -> tuple[int, int]: ...                            # (ram_target_gb, storage_target_gb), base maxima
def ram_target_for_request(req: Request) -> int: ...                                      # 8.2, 22.6 (resolution- & budget-aware RAM target)
def auto_min_primary_ssd_gb(req: Request) -> int: ...                                     # 11.2, 22.6 (budget-aware Auto primary SSD floor)
def suitability(build: Build, uses: tuple[str, ...], req: Optional[Request] = None) -> float: ...  # 0-1, average of per-use scores (8.2)
def balance_indicator(cpu_pct: float, gpu_pct: float) -> tuple[Literal["balanced","gpu_limits","cpu_limits"], int]: ...  # (label, gap)
def gpu_required(req: Request) -> bool: ...                                               # 8.3
def target_board_class(cpu: Part, budget_lkr: int) -> int: ...                            # 11.3, 22.6 (1, 2, or 3)
def target_case_class(cpu: Optional[Part], gpu: Optional[Part], budget_lkr: int,
                      motherboard: Optional[Part] = None) -> int: ...                     # 11.3, 22.6 (1, 2, or 3)
# rules.py (pure)
def required_min_board_class(cpu: Part) -> int: ...                                       # 9 (R11: 1 or 2)
def required_min_cooler_w(cpu: Part) -> Optional[int]: ...                                # 9 (R12: COOLER_HIGH_CPU_MIN_W or None)
def required_min_case_class(cpu: Optional[Part] = None, gpu: Optional[Part] = None,
                            motherboard: Optional[Part] = None) -> int: ...               # 9 (R13: 1 or 2)
def check_build(build: Build, catalogue: list[Part] | None = None, *,
                allow_hdd_only: bool = False) -> list[RuleResult]: ...                    # always returns R1..R13 in order
def compatible_parts(slot: str, build: Build, catalogue: list[Part], *,
                     allow_hdd_only: bool = False) -> list[Part]: ...                     # edit dropdowns (11.6)
# power.py
def estimate_peak_w(build: Build) -> int: ...
def psu_load(build: Build) -> tuple[float, Literal["green","amber","red","fail"]]: ...
def recommended_psu_for_watts(peak_w: int, gpu_recommended_psu_w: Optional[int] = None) -> int: ...
def recommended_psu_w(build: Build) -> int: ...
# optimizer.py
def solve(req: Request, catalogue: list[Part], locks: dict[str, Part] | None = None,
          edited: dict[str, Part] | None = None) -> SolveResult: ...
def min_feasible_price(req: Request, catalogue: list[Part]) -> Optional[int]: ...
# recommender.py
def recommend(req: Request, cats: dict[ShopId, list[Part]]) -> Recommendation: ...        # two-shop rule; populates full Recommendation
def budget_list(req: Request, cats: dict[ShopId, list[Part]]) -> list[int]: ...
def what_if(req: Request, cats: dict[ShopId, list[Part]]) -> Recommendation: ...          # next budget step
def fix_build(build: Build, edited: dict[str, Part], req: Request, catalogue: list[Part]) -> SolveResult: ...
def ssd_only_fallback(req: Request, cats: dict[ShopId, list[Part]]) -> Optional[SolveResult]: ...
# manual_builder.py (pure; Section 3.4)
# Dataclasses: UnifiedPartOption, PartialBuildSummary, ShopSlotResolution, ManualShopComparison, ManualComparisonResult
MANUAL_SLOT_ORDER: tuple[str, ...] = ("cpu", "motherboard", "ram", "cooler", "gpu", "ssd", "hdd", "psu", "case")
def build_unified_catalogue(cats: dict[ShopId, list[Part]]) -> dict[str, list[UnifiedPartOption]]: ...
def summarize_partial_selection(selection: Mapping[str, Optional[str]],
                                unified: Mapping[str, list[UnifiedPartOption]]) -> PartialBuildSummary: ...
def get_slot_filter_options(options: list[UnifiedPartOption], slot: Slot) -> dict[str, list[Any]]: ...
def apply_slot_filters_and_sort(options: list[UnifiedPartOption], slot: Slot, *,
                                search_query: str = "",
                                filters: Optional[Mapping[str, Any]] = None,
                                sort_by: Literal["price_asc", "price_desc", "name_asc"] = "price_asc") -> list[UnifiedPartOption]: ...
def filter_unified_options(slot: str, selections: Mapping[str, str],
                           unified: dict[str, list[UnifiedPartOption]],
                           cats: dict[ShopId, list[Part]], *,
                           smart_filter: bool = True) -> list[UnifiedPartOption]: ...
def evaluate_partial_selection(selections: Mapping[str, str],
                               unified: dict[str, list[UnifiedPartOption]],
                               cats: dict[ShopId, list[Part]]) -> list[RuleResult]: ...
def rank_substitutes(slot: str, target_part: Part, shop_build_parts: Mapping[str, Part],
                     shop: ShopId, shop_catalogue: list[Part], *,
                     allow_hdd_only: bool = True) -> list[Part]: ...
def compare_manual_build(selections: Mapping[str, str],
                         unified: dict[str, list[UnifiedPartOption]],
                         cats: dict[ShopId, list[Part]], *,
                         overrides_by_shop: Optional[Mapping[ShopId, Mapping[str, Part]]] = None,
                         use_case: Optional[str] = None,
                         resolution: Optional[Literal["1080p", "1440p", "4K"]] = None) -> ManualComparisonResult: ...
def to_recommendation(comp: ManualComparisonResult, shop: ShopId) -> Recommendation: ...  # bridge for export.to_csv/to_pdf
# config.py (display helper)
def shop_display_name(shop_id: str, data_source: Optional[str] = None) -> str: ...        # "Gamestreet"/"MSK Computers" (real) or "Sample Shop A"/"Sample Shop B" (sample)
# media.py (presentation-only image manifest & resolver)
SLOT_PLACEHOLDER_FILENAMES: dict[str, str]                                                # cpu.svg, motherboard.svg, ram.svg, air_cooler.svg, gpu.svg, ssd.svg, hdd.svg, psu.svg, case.svg
def placeholder_path(slot: str) -> Path: ...
def load_image_manifest(path: Optional[Path] = None) -> dict[str, str]: ...               # graceful {} if manifest missing
def resolve_part_image(slot: Slot, product_name: str,
                       manifest: Optional[Mapping[str, str]] = None) -> tuple[str, bool]: ...  # (path_or_url, is_custom_image)
def generate_image_manifest(unified: Mapping[str, list[Any]], path: Optional[Path] = None, *,
                            overwrite: bool = False) -> Path: ...                         # preserves filled entries when overwrite=False
def image_coverage_summary(unified: Mapping[str, list[Any]],
                           manifest: Optional[Mapping[str, str]] = None) -> dict[str, Any]: ...
# analytics.py (pure Data Science & analytics; Section 6 & 14)
def compute_value_frontier(parts: list[Part], metric: str, *,
                           z_threshold: Optional[float] = None) -> "pd.DataFrame": ...     # Pareto frontier + log-linear value outliers (never mixes CPU/GPU)
def compute_budget_sensitivity_curve(req: Request, cats: dict[ShopId, list[Part]], *,
                                     max_points: int = 9,
                                     max_deterministic_time: float = 5.0) -> "pd.DataFrame": ...
def detect_budget_sweet_spot(curve_df: "pd.DataFrame") -> Optional[dict[str, Any]]: ...    # Kneedle / max perpendicular distance elbow
# explain.py
def explain(rec: Recommendation) -> list[str]: ...
def platform_balance_note(build: Build, req: Request, r11_result: Optional[RuleResult] = None) -> str: ...  # 8.4, 13
def thermal_balance_note(build: Build, req: Request, r7_result: Optional[RuleResult] = None, r12_result: Optional[RuleResult] = None) -> str: ...  # 8.4, 13
def chassis_balance_note(build: Build, req: Request, r13_result: Optional[RuleResult] = None) -> str: ...  # 8.4, 13
# export.py
def to_csv(rec: Recommendation, path: str) -> None: ...
def to_pdf(rec: Recommendation, path: str) -> None: ...
```

`app.py` may call only `data_loader`, `recommender`, `manual_builder`, `analytics`, `media`, `rules.compatible_parts` / `rules.check_build`, `power`, `scoring.balance_indicator`, `explain` and `export`.

**Thin FastAPI Bridge (`api/main.py`, `api/schemas.py`, `api/serializers.py`):**
- Strictly transport, Pydantic validation, static asset mounting (`/assets/images`), CORS for local React Vite dev (`http://localhost:5173`, `http://127.0.0.1:5173`), and JSON/binary serialisation calling the exact same allowed `src/` service layer as `app/app.py` (zero business rules; never imports `ortools`, `sklearn`, `scipy`, `rapidfuzz`, `optimizer`, `tiers`, `reference_set`, `matching`, or `ml3_regression`).
- Endpoints:
  - `GET /api/health` · `GET /api/meta/options`
  - `POST /api/auto/budget-list` · `POST /api/auto/recommend` · `POST /api/auto/compatible-parts` · `POST /api/auto/edit-build` · `POST /api/auto/fix-build` · `POST /api/auto/what-if`
  - `GET /api/manual/catalogue` · `POST /api/manual/evaluate` · `POST /api/manual/compare`
  - `GET /api/analytics/pareto` · `POST /api/analytics/budget-sensitivity` · `GET /api/analytics/shop-prices`
  - `POST /api/export/csv` · `POST /api/export/pdf` (Auto Build or Manual Build via `manual_builder.to_recommendation`)

### 22.4 Constants in `src/config.py` (defaults)

| Constant | Default | Used in |
|---|---|---|
| `USE_PROFILES` | per use: weights, `cpu_metric`, `gpu_metric`, `cpu_target_pct`, `gpu_target_pct`, RAM and storage targets, exactly as in Section 8.2 | 8.2 |
| `METRICS` | `cpu_gaming`, `cpu_mt`, `gpu_gaming`, `gpu_compute` with their sources (Section 8.1) | 8.1 |
| `MIN_METRIC_COVERAGE` | 0.80 **[ASSUMPTION]** | 5.7, 8.1 |
| `PROXY_MIN_SPEARMAN` | 0.85 **[ASSUMPTION]** | 8.1 |
| `KMEANS_MIN_FEATURE_COVERAGE` | 0.90 **[ASSUMPTION]** | 7.1 |
| `HDD_CREDIT` | 0.5 | 8.2 |
| `MIN_PRIMARY_SSD_GB` | 250 | 8.2, R10 |
| `SSD_500GB_BUDGET_LKR` | 350000 (Auto primary SSD floor rises to `500 GB` at/above this budget when `ssd_size_gb is None`) **[ASSUMPTION]** | 11.2, 22.6 |
| `SSD_1TB_BUDGET_LKR` | 650000 (Auto primary SSD floor rises to `1000 GB` at/above this budget when `ssd_size_gb is None`) **[ASSUMPTION]** | 11.2, 22.6 |
| `SSD_2TB_BUDGET_LKR` | 1200000 (Auto primary SSD floor rises to `2000 GB` at/above this budget when `ssd_size_gb is None`) **[ASSUMPTION]** | 11.2, 22.6 |
| `NVME_PRIMARY_BONUS_BEST_PERF` | 15 (soft preference for `m2_nvme` over `sata_ssd` in `best_performance`, per 1000 suitability units; smaller than CPU/GPU swings) **[ASSUMPTION]** | 11.3, 22.6 |
| `NVME_PRIMARY_BONUS_BEST_VALUE` | 0 (`best_value` does not pay extra for NVMe over SATA when SATA is cheaper) **[ASSUMPTION]** | 11.3, 22.6 |
| `GPU_PERCENTILE_FLOOR` | `{"1080p": 0, "1440p": 40, "4K": 60}` | 8.3 |
| `GAMING_HIGH_RES_RAM_TARGET_GB` | 32 (Gaming RAM target for `1440p`/`4K`, and for `1080p` when `budget_lkr >= GAMING_1080P_32GB_BUDGET_LKR`) **[ASSUMPTION]** | 8.2, 22.6 |
| `GAMING_1080P_32GB_BUDGET_LKR` | 450000 (`1080p` Gaming budget threshold that raises `ram_target_gb` from 16 to 32 GB) **[ASSUMPTION]** | 8.2, 22.6 |
| `BASE_SYSTEM_W` | 50 | 10 |
| `HDD_EXTRA_W` | 10 | 10 |
| `PSU_HARD_MARGIN_PCT` | 120 (R9: PSU ≥ 1.2 × peak) | R9 |
| `PSU_RECOMMEND_MARGIN_PCT` | 130 | 10 |
| `STANDARD_PSU_SIZES_W` | (450, 550, 600, 650, 750, 850, 1000, 1200, 1600) | 10 |
| `PSU_LOAD_GREEN_MAX_PCT` / `AMBER_MAX_PCT` | 60 / 80 | 10 |
| `R7_WARNING_MIN_PCT` | 80 | R7 |
| `TIER_METHOD` | `"percentile_bands"` | 7.1 |
| `TIER_BAND_EDGES` | (33, 67) | 7.1 |
| `TIER_TIE_TOLERANCE_PCT` | 1 | 7.1, 22.6 |
| `BALANCE_PCT_GAP` | 30 | 8.4 |
| `MIN_PARTS_FOR_KMEANS` | 15 | 7.1 |
| `KMEANS_K_RANGE_SMALL` / `LARGE` | (2, 4) if n < 40 / (2, 6) | 7.1 |
| `RANDOM_SEED` | 42 | all |
| `PRICE_FLAG_PCT` | 8 **[ASSUMPTION]** (flag a same-product price difference above this share; the supplied files reach 10%) | 5.2 |
| `TWO_SHOP_TOLERANCE` | 0.02 | 12 |
| `BUDGET_STEPS` | `((500000, 10000), (1500000, 25000), (3000000, 100000))` **[ASSUMPTION]**: step size up to each limit | 11.7 |
| `BUDGET_MAX_LKR` | 3000000 **[ASSUMPTION]** (the dearest GPU in the supplied lists is LKR 2,399,000) | 11.7 |
| `DEFAULT_STORAGE_MODE` | `"ssd_only"` | 3.1 |
| `VALUE_FLOOR_PCT` | 60 | 11.3 |
| `VALUE_LAMBDA_PCT` | 50 (λ = 0.50) **[ASSUMPTION]** | 11.3, 22.6 |
| `COOLING_HEADROOM_WEIGHT` | 20 (per 1000 suitability units in `best_performance`) **[ASSUMPTION]** | 11.3 |
| `COOLING_HEADROOM_WEIGHT_BEST_VALUE` | 0 (`best_value` does not overpay above R7/R12 minimums) **[ASSUMPTION]** | 11.3, 22.6 |
| `COOLER_HIGH_CPU_MIN_W` | 220 (minimum cooler `supported_power_w` for High-tier / X3D / unlocked / ≥105 W CPUs under R12; excludes compact `<= 200 W` coolers incl. `BOREAS E1-210 LITE`) **[ASSUMPTION]** | 9 (R12), 11.2 |
| `COOLER_HIGH_CPU_POWER_W` | 105 (CPU sustained power threshold triggering R12) **[ASSUMPTION]** | 9 (R12) |
| `COOLER_CAPACITY_CAP_W` | 270 (cap for CPU-neutral cooler capacity bonus) **[ASSUMPTION]** | 11.3, 22.6 |
| `COOLER_CAPACITY_WEIGHT_BEST_PERF` | 30 (CPU-neutral cooler capacity bonus in `best_performance`, per 1000 suitability units) **[ASSUMPTION]** | 11.3, 22.6 |
| `COOLER_CAPACITY_WEIGHT_BEST_VALUE` | 0 (`best_value` does not overpay for extra cooler capacity above R7/R12) **[ASSUMPTION]** | 11.3, 22.6 |
| `BOARD_HIGH_BUDGET_LKR` | 700000 (budget threshold for class-3 High-End motherboard target on High-tier CPUs) **[ASSUMPTION]** | 11.3, 22.6 |
| `BOARD_CLASS_BONUS_BEST_PERF` | 25 (per class step up to `target_board_class` in `best_performance`, per 1000 suitability units) **[ASSUMPTION]** | 11.3, 22.6 |
| `BOARD_CLASS_BONUS_BEST_VALUE` | 0 (`best_value` does not spend extra above the R11 minimum) **[ASSUMPTION]** | 11.3, 22.6 |
| `BOARD_CLASS_PENALTY` | 30 (per class step below `target_board_class` in `best_performance`; 0 above R11 minimum in `best_value`) **[ASSUMPTION]** | 11.3, 22.6 |
| `CASE_CLASS_3_MIN_GPU_MM` | 390 (Class 3 Enthusiast/Full-Tower minimum `max_gpu_length_mm`, combined with `EATX` + `max_cooler_height_mm >= 175`) **[ASSUMPTION]** | 5.6, 23.3 |
| `CASE_CLASS_3_MIN_COOLER_MM` | 175 (Class 3 wide-body minimum `max_cooler_height_mm`, separating wide enthusiast/full towers from 160–170 mm mid-towers) **[ASSUMPTION]** | 5.6, 23.3 |
| `CASE_CLASS_2_MIN_GPU_MM` | 360 (Class 2 Mainstream Mid-Tower minimum `max_gpu_length_mm`, combined with `ATX` + `max_cooler_height_mm >= 160`) **[ASSUMPTION]** | 5.6, 23.3 |
| `CASE_CLASS_2_MIN_COOLER_MM` | 160 (Class 2 Mainstream Mid-Tower minimum `max_cooler_height_mm`) **[ASSUMPTION]** | 5.6, 23.3 |
| `CASE_HIGH_GPU_POWER_W` | 250 (GPU board power threshold triggering R13 `case_class >= 2`) **[ASSUMPTION]** | 9 (R13) |
| `CASE_MID_BUDGET_LKR` | 400000 (budget threshold for Class-2 mid-tower target in `best_performance`) **[ASSUMPTION]** | 11.3, 22.6 |
| `CASE_HIGH_BUDGET_LKR` | 700000 (budget threshold for Class-3 enthusiast chassis target on High-tier builds) **[ASSUMPTION]** | 11.3, 22.6 |
| `CASE_CLASS_BONUS_BEST_PERF` | 15 (per class step up to `target_case_class` in `best_performance`, per 1000 suitability units) **[ASSUMPTION]** | 11.3, 22.6 |
| `CASE_CLASS_BONUS_BEST_VALUE` | 0 (`best_value` does not spend extra above the R13 minimum) **[ASSUMPTION]** | 11.3, 22.6 |
| `CASE_CLASS_PENALTY` | 20 (per class step below `target_case_class` in `best_performance`; 0 above R13 minimum in `best_value`) **[ASSUMPTION]** | 11.3, 22.6 |
| `LOCK_PENALTY` | 150 per locked slot changed **[ASSUMPTION]** | 11.4 |
| `EDIT_PENALTY` | 100000 (user's edited part in auto-fix; effectively fixed) | 11.5 |
| `SOLVE_TIME_LIMIT_S` | 60 (wall-clock safety cap only) | 11 |
| `SOLVE_MAX_DETERMINISTIC_TIME` | 20 | 11, 22.6 |
| `TEST_SOLVE_MAX_DETERMINISTIC_TIME` | 5 **[ASSUMPTION]** (used by the property tests) | 22.8 |
| `DATA_SOURCE` | `"sample"` until real files exist; `"real"` otherwise | 5.8 |
| `SHOP_DISPLAY_NAMES_REAL` / `SHOP_DISPLAY_NAMES_SAMPLE` | `{"shop_a": "Gamestreet", "shop_b": "MSK Computers"}` / `{"shop_a": "Sample Shop A", "shop_b": "Sample Shop B"}` (single-line toggleable via `config.shop_display_name`) | 12, 13, 14, 15 |
| `VALUE_OUTLIER_Z_THRESHOLD` | 1.0 (`±1.0σ` standardized residual on log-linear `score ~ a + b * ln(price_lkr)` separating `Undervalued Gem` / `Fair Value` / `Overpriced Outlier`) **[ASSUMPTION]** | 6, 14 (`analytics.py`) |
| `SENSITIVITY_CURVE_DEFAULT_POINTS` | 9 (number of budget points sampled for live diminishing-returns sensitivity curve) **[ASSUMPTION]** | 6, 14 (`analytics.py`) |

### 22.5 Synthetic sample data (the "size guide" used by Section 5.8)

Two fictional shops, "Sample Shop A" and "Sample Shop B", prices in plausible LKR, one price date each. Target counts **per shop**:

| Slot | Count | Required content |
|---|---|---|
| cpu | 22 (20 shared with the other shop, 2 unique) | at least 3 sockets (e.g. AM4, AM5, LGA1700), both Intel and AMD, some with integrated graphics and some without, some with a boxed cooler |
| cooler | 10 | air only; different supported sockets and heights; supported power from low to high |
| motherboard | 14 | each CPU socket covered; DDR4 and DDR5; at least 2 form factors; verified `chipset` and `board_class` (`1`, `2`, `3`) |
| ram | 8 | DDR4 and DDR5; 8, 16, 32 and 64 GB |
| ssd | 10 | 6 `m2_nvme`, 4 `sata_ssd`; 250 GB to 2 TB |
| hdd | 5 | 1, 2 and 4 TB |
| gpu | 24 (22 shared, 2 unique; at least 20 distinct chips, a few chips appear as two board variants) | Nvidia and AMD; short and long cards; different board powers |
| psu | 8 | 450 W to 1000 W |
| case | 10 | different supported form factors, GPU lengths, cooler heights, and derived `case_class` (`1`, `2`, `3`) |

Every CPU has `cpu_gaming` and `cpu_mt`, every GPU `gpu_gaming` and `gpu_compute` (synthetic values, clearly labelled), with the deliberate gaps below. Pooled across both shops each metric's reference set must contain **at least 20 distinct benchmark models (`benchmark_key`) with a benchmark score**, so the K-Means comparison runs. Mirror the real structure (Section 23.4): about 90% of products listed by both shops, prices differing by 0 to 5% (a few up to 10%), identical prices for a fifth of the pairs, a few products unique to one shop. Use the same vocabulary as Section 23.2. A separate test fixture with fewer than `MIN_PARTS_FOR_KMEANS` parts tests the skip path.

**Deliberate trap rows (needed by the tests):** one cooler with `cooler_height_mm` empty; one cooler with `supported_power_w` empty; one CPU with `processor_power_w` empty; one case with `drive_bays_3_5` empty; one case with `drive_bays_3_5 = 0` (verified none); one case with `drive_bays_2_5 = 0`; one GPU longer than the shortest case allows; one CPU without integrated graphics; one case that fits only a small form factor; one CPU with no `cpu_mt` score and one GPU with no `gpu_compute` score (every other part has all the metrics of its type). Plausible does not mean real: no sample value is ever described as real, and the SYNTHETIC DATA banner is always visible while `DATA_SOURCE = "sample"`.

### 22.6 Algorithm decisions

**Percentile (8.1), per metric.** `percentile_rank(score, ref) = 100 × (count(ref < score) + 0.5 × count(ref == score)) / len(ref)`. `ref` holds **one score per `benchmark_key`** (products that share a benchmark model are counted once). A part inside the reference set counts itself in `count(ref == score)`. If `len(ref) == 1` the percentile is 50. Never computed against the wider dataset.

**Band tiers (7.1).** `tier = 0 if percentile < TIER_BAND_EDGES[0]`, `1 if percentile < TIER_BAND_EDGES[1]`, else `2`. Note that `TIER_BAND_EDGES` are thresholds on `percentile_rank`, a rank-based percentile and not a position inside the score range, so the tiers hold roughly 33%, 34% and 33% of the benchmark models; ties and the tie rule can change those sizes. Tie rule at each boundary: any part just above the boundary whose score is within `TIER_TIE_TOLERANCE_PCT` percent (relative) of the highest-scoring part just below it moves down into the lower tier (compared with that one part only; no chaining). Store `tier_method = "percentile_bands"` on every row. The displayed tier label comes only from this table; K-Means labels are stored separately as `kmeans_tier` in the notebook output.

**Suitability in integers (11.3).** For each selected use `u`: take its weights; if no GPU is included, drop the GPU weight and renormalise; scale to `w_int,u = round(1000 × w / |U|)` where `|U|` is the number of selected uses, adding any rounding remainder to the first use's CPU weight so all integer weights sum to 1000. Per-part constants: `cpu = Σ_u round(w_cpu,u × min(cpu_pct_u / cpu_target_u, 1))`, where `cpu_pct_u` is the part's percentile on use `u`'s CPU metric; `gpu` likewise; `ram = round((Σ_u w_ram,u) × min(ram_gb / ram_target, 1))` with `ram_target = scoring.ram_target_for_request(req)` (which equals the base maximum from `targets_for(uses)`, raised to `GAMING_HIGH_RES_RAM_TARGET_GB = 32` when `"gaming"` is selected at `1440p`/`4K`, or at `1080p` with `budget_lkr ≥ GAMING_1080P_32GB_BUDGET_LKR`). Storage is not per-part because of the `min`: add an integer variable `storage_term` with `storage_term ≤ W_STORAGE` and `storage_term × (2 × storage_target) ≤ W_STORAGE × (2 × ssd_gb + hdd_gb)`, where `W_STORAGE = Σ_u w_storage,u` (the "2×" removes the 0.5 credit fraction when `HDD_CREDIT = 0.5`; in general use `HDD_CREDIT` scaled to an integer). `suitability = total / 1000`.

**Metrics and eligibility (8.1).** The metrics a request needs are the `cpu_metric` and `gpu_metric` of its selected uses (GPU metrics only when a GPU is included). A CPU or GPU is eligible for that request only if it has every needed metric (`measured`, `modelled`, validated `estimated`, or accepted `proxy`); otherwise it is excluded for that request only and counted in the Data coverage tab. `scoring.is_eligible` is the single place that decides this; the optimiser and the edit dropdowns both call it.

**CP-SAT encoding details (11.2).**
- R9: `PSU_HARD_MARGIN_PCT × (Σ cpu_power·x + Σ gpu_power·x + BASE_SYSTEM_W + HDD_EXTRA_W·x[hdd]) ≤ 100 × Σ psu_w·x` (integers only).
- R7: `100 × supported_w ≥ 100 × cpu_power` is "pass"; `100 × supported_w ≥ R7_WARNING_MIN_PCT × cpu_power` is "warning"; otherwise "fail" (forbidden pair), unless the CPU has a boxed cooler, then "warning".
- GPU floor: remove GPUs whose `gpu_gaming` percentile is below `GPU_PERCENTILE_FLOOR[resolution]` (applies only when Gaming is selected).
- Cooling headroom & thermal capacity:
  - Pairwise headroom ratio: create a boolean `y[cooler, cpu]` only for pairs that pass R5 and are not R7 "fail" (and not R12-forbidden), with `y ≤ x_cooler`, `y ≤ x_cpu`, `y ≥ x_cooler + x_cpu − 1`; term = `round(weight × min(supported_w / cpu_power, 1.3))` per pair (`weight` = `COOLING_HEADROOM_WEIGHT` for `best_performance`, `COOLING_HEADROOM_WEIGHT_BEST_VALUE` [`0`] for `best_value`).
  - **R12 hard constraint:** for each eligible CPU `u` with `req_w = required_min_cooler_w(u)` not `None`, let `has_tower` be whether the shop's eligible cooler list contains at least one cooler supporting `u.socket` (passing R7 and fitting at least one eligible case's `max_cooler_height_mm`) with `supported_power_w ≥ req_w`. If `has_tower`, forbid `x_cpu[u] + x_cooler[k] ≤ 1` for every cooler `k` with `supported_power_w < req_w`. If not `has_tower`, allow the pair and report R12 as `"warning"`.
  - **CPU-neutral cooler capacity bonus:** per-cooler term `round(cap_w × min(supported_w, COOLER_CAPACITY_CAP_W) / COOLER_CAPACITY_CAP_W) · x_cooler[k]`, where `cap_w` is `COOLER_CAPACITY_WEIGHT_BEST_PERF` (`30`) for `best_performance` and `COOLER_CAPACITY_WEIGHT_BEST_VALUE` (`0`) for `best_value`. Because it depends only on `supported_w` (not `1 / cpu_power`), it rewards stronger tower coolers when budget headroom exists without ever penalising high-wattage flagship CPUs.
- **R11 and motherboard platform balance:**
  - Hard constraint: for each eligible CPU `u` with `req_min = required_min_board_class(u) > 1`, let `has_higher` be whether the shop's eligible motherboard list contains at least one board matching `u.socket` with `board_class ≥ req_min` (also compatible with at least one eligible RAM and case in that shop). If `has_higher`, forbid `x_cpu[u] + x_mobo[m] ≤ 1` for every motherboard `m` with `board_class < req_min`. If not `has_higher`, allow the pair and report R11 as `"warning"`.
  - Objective term (`best_performance` only; `0` in `best_value` above R11 minimum): for each valid `(mobo m, cpu u)` pair matching `socket`, let `target = target_board_class(u, req.budget_lkr)` and `bc = int(m.specs["board_class"])`. Pair coefficient `c_mb = BOARD_CLASS_BONUS_BEST_PERF * (min(bc, target) - 1) - BOARD_CLASS_PENALTY * max(0, target - bc)`. Create boolean `y_mb[m, u]` with `y_mb ≤ x_mobo[m]`, `y_mb ≤ x_cpu[u]`, `y_mb ≥ x_mobo[m] + x_cpu[u] − 1` whenever `c_mb ≠ 0` and add `c_mb · y_mb` to secondary terms.
- **R13 and chassis balance:**
  - Hard constraint: define single-part predicates `cpu_needs_c2(u)`, `gpu_needs_c2(g)`, and `mobo_needs_c2(m)` matching `rules.required_min_case_class(...) == 2`. For each triggering part, check whether the shop's eligible case list contains at least one compatible case of `case_class ≥ 2` (matching form factor / GPU length / cooler height / storage-mode bays). If yes, forbid `x_part + x_case[c] ≤ 1` for every case `c` with `case_class < 2`. If not, allow the pair and report R13 as `"warning"`.
  - Objective term (`best_performance` only; `0` in `best_value` above R13 minimum): let `hi_build` be a boolean indicator `1` iff at least one selected CPU, GPU, or motherboard triggers `required_min_case_class == 2`, and let `has_cc[k] = Σ x_case[c for case_class == k]` for `k ∈ {1, 2, 3}`. Given `req.budget_lkr`: if `budget_lkr ≥ CASE_HIGH_BUDGET_LKR` then `target = 3` when `hi_build = 1` else `2`; if `CASE_MID_BUDGET_LKR ≤ budget_lkr < CASE_HIGH_BUDGET_LKR` then `target = 2` (constant); else `target = 2` when `hi_build = 1` else `1`. Coefficient for `(k, target)` is `CASE_CLASS_BONUS_BEST_PERF · (min(k, target) − 1) − CASE_CLASS_PENALTY · max(0, target − k)`, linearised with at most 3 boolean product variables `y_case[k] = hi_build ∧ has_cc[k]`.
- **Auto primary SSD floor & NVMe preference:** when `req.ssd_size_gb is None`, `optimizer.solve` attempts `auto_min = scoring.auto_min_primary_ssd_gb(req)` first (forbidding `x_ssd[i]` with `capacity_gb < auto_min`) and, if stock or budget cannot satisfy `auto_min`, steps down cleanly through descending available SSD capacities in that shop down to `MIN_PRIMARY_SSD_GB` (never applied in `min_feasible_price`, never overriding an explicit `req.ssd_size_gb`, and never causing infeasibility or dropping preferences). Secondary term adds `+nvme_bonus · x_ssd[i]` for `storage_type == "m2_nvme"` (`15` in `best_performance`, `0` in `best_value`).

**Styles.** Best Performance: maximise `suitability_int + secondary terms`. Best Value: first solve Best Performance for the same request to get `S*`; then require `suitability_int ≥ VALUE_FLOOR_PCT × S* / 100` and maximise `100 × suitability_int − VALUE_LAMBDA_PCT × price_int`, where `price_int = round(1000 × price / budget)`.

**Tie-break and determinism.** `random_seed = RANDOM_SEED`, one search worker, `max_deterministic_time = SOLVE_MAX_DETERMINISTIC_TIME` (`TEST_SOLVE_MAX_DETERMINISTIC_TIME` in the property tests); `SOLVE_TIME_LIMIT_S` is only a wall-clock safety cap. A solve that stops at a limit has status `feasible`, not `optimal`, is reported as such, and does not count as deterministic. After the best objective is found, fix it and minimise total price in a second solve. Two runs of the same request must return the same build.

**Preferences that cannot be met (11.1).** Try with all preferences (brands, SSD size, HDD size). If infeasible, relax one preference at a time in this order: HDD size, SSD size, GPU brand, CPU brand, and report each relaxed one in `dropped_preferences` and in the explanation. If still infeasible, return `infeasible` with `blocking` reasons.

**Soft locks (11.4) and auto-fix (11.5).** Objective gets `− LOCK_PENALTY × (number of locked slots whose part changed)`. The edited part in auto-fix is forced by `EDIT_PENALTY`. The storage mode is never relaxed. `SolveResult.changes` lists every replaced part with a reason built from the rule that forced the change.

**Budget list (11.7).** `min_feasible_price` minimises price under all hard constraints (including the GPU floor, brand filters and the storage mode) for each shop; take the lower. Budgets start at `min` rounded up to LKR 10,000 and then follow `BUDGET_STEPS` (a step size that grows with the budget) up to `BUDGET_MAX_LKR`. Compute both storage-mode minimums so the app can show what the HDD costs.

**Two-shop rule (12).** `rel_diff = |S_A − S_B| / max(S_A, S_B)`. If `rel_diff ≤ tolerance` choose the lower price; on equal price choose the higher suitability; on a full tie choose Shop A. Otherwise choose the higher suitability.

**Power (10).** `peak = cpu_power + gpu_board_power + BASE_SYSTEM_W + HDD_EXTRA_W (if hdd)`. Recommended PSU = smallest size in `STANDARD_PSU_SIZES_W` that is ≥ `PSU_RECOMMEND_MARGIN_PCT × peak / 100`. The hard rule R9 (1.2×) and the recommendation (1.3×) are different on purpose.

### 22.7 Dashboard layout and state

- **Top-level Mode Switch:** `Build Mode` selector (`Auto Build` [default] / `Manual Build`). Defaulting to `Auto Build` keeps the automated recommendation landing page and all existing `AppTest` smoke assertions unchanged.
- **Auto Build — Sidebar = input panel**, in this order: Uses, Gaming resolution (only if Gaming), Storage mode, Budget, CPU brand, GPU brand, Primary SSD size, HDD size (only in `SSD + HDD`), Build style, **Auto Build**.
- **Auto Build — Main area, top to bottom:** SYNTHETIC DATA banner (if sample data), shop name and storage-mode label, build list, buttons (**Fix my build**, **Show the other shop's build**, **Export**, and **Accept SSD-only fallback** when 11.7 applies), then tabs: Compatibility, Power, Balance, Shops, Charts, Explanations, **Data coverage**. Footer last.
- **Manual Build — Sidebar & Main area:**
  - Sidebar holds **Smart Compatibility Filter** toggle (default ON), optional **Use-Case** selector (`None` or any `USE_PROFILES` key, plus Gaming resolution if Gaming), and **Clear / Reset Manual Build** button.
  - Main area holds: (1) **Live Partial-Build Summary Bar** (`Estimated Total (LKR)`, `Draws About (W) + Suggested PSU (W)`, `Parts Chosen`); (2) Guided Unified Component Picker (`CPU → Motherboard → RAM → Air Cooler → GPU [optional] → SSD [optional] → HDD [optional] → PSU → Case`) in compact cards with collapsed per-slot `"Filter & sort"` expanders (Search, Price/Name Sort, 2–3 slot filters, `"Showing X of Y"` badge, preserving already-selected compatible parts), availability tags (`[Both Shops]`, `[Shop A only]`, `[Shop B only]`), spec summaries, and LKR price/range; (3) Live `R1`–`R13` compatibility status bar; (4) **Build & Compare Shops** side-by-side Shop A vs Shop B comparison showing Total LKR, exact savings, exact vs substituted counts, inline substitute dropdowns for any shop-unavailable slot, live Power & PSU Load Meter, `R1`–`R13` checklist, optional Suitability & Balance notes, and CSV/PDF export buttons for either shop's finalised build. Footer last.
- **Options come from the catalogues:** the brand, SSD-size and HDD-size boxes list only values that exist among eligible parts (the supplied shops stock no AMD GPU, so the GPU-brand box shows Any and Nvidia). `SSD + HDD` stays selectable; while no case has a verified 3.5" bay the result is the explained SSD-only fallback (11.7).
- **Data coverage tab:** per slot and shop, the number of products, the number eligible (all critical fields verified), and the number excluded with the missing field named (for example "33 GPUs excluded: length_mm and board_power_w missing").
- **Required-slot counter:** `n / N required selected`, where N = 8 when a GPU is required and 7 otherwise.
- **`st.session_state` keys:** Auto Build keys `request`, `recommendation`, `chosen_shop`, `builds` (shop id → Build), `locks` (set of slots), `storage_mode`, `fallback_offer`, `last_changes`, `data_source`, `sensitivity_active_sig`; plus Manual Build keys `build_mode` (`"auto"` default / `"manual"`), `manual_selections`, `manual_smart_filter`, `manual_use_case`, `manual_resolution`, `manual_shop_overrides`, `manual_comparison`, and per-slot filter keys `manual_search_<slot>`, `manual_sort_<slot>`, `manual_flt_<slot>_<field>`. The UI stores and displays; it never computes a rule, score or price.
- **React + Tailwind Frontend (`frontend/`, Phases 2–4):** Mirrors the same zero-business-logic rule over HTTP+JSON against `api/` via Vite dev proxy (`/api` and `/assets` -> `http://127.0.0.1:8000`). Uses a Modern Minimalist Light/Dark-Mix Blue design system (Dark Navy `#0F172A` sidebar with `#2563EB` active accent, Crisp Light `#F8FAFC`/`#FFFFFF` workspace, Emerald/Amber/Rose semantic states, `Plus Jakarta Sans` + `JetBrains Mono` typography), strict TypeScript contracts (`src/types/api.ts`), typed `fetch` client (`src/api/client.ts`), persistent App Shell (`Sidebar`, `TopHeader` with live backend status + `Data Coverage` & `Beginner Hardware Guide` drawers, `AcademicFooter` with mandatory price-date disclaimer and Section 19 dataset attributions). Phase 2 delivers the App Shell + typed client + live health/metadata/media verification; Phases 3 and 4 mount the full Auto Build and Manual Build screens.

### 22.8 Tests and the "zero violations" harness

- `tests/test_optimizer_property.py`: generate 60 requests from a fixed seed (all uses, three budgets per use at 1.0×, 1.5×, 2.5× the minimum, both storage modes, two styles, some brand preferences), solve for both sample shops using `TEST_SOLVE_MAX_DETERMINISTIC_TIME` (assert status `optimal`), and for every returned build assert: `rules.check_build` has no `fail` and no `unverified`; `total_price ≤ budget`; `storage_mode` matches the HDD presence; all parts share one shop. Count must be zero violations. Also run a small second harness with deliberately invalid hand-made builds and assert that each rule R1–R13 catches its own fault.
- Every test file prints or logs its real result; copy the pass/fail counts into `PROGRESS.md`.
- A step's tests must not be marked skipped or xfail to pass the gate.

### 22.9 `PROGRESS.md` and `DECISIONS.md`

`PROGRESS.md`: a table with columns `Step | Status (not started / in progress / done / blocked) | Date | Tests (passed/failed) | Real results (numbers) | Blockers / questions for the user`. Update it at the end of every step. At each checkpoint add a short "what the user should check" list.

`DECISIONS.md`: one line per choice the spec did not cover: `Date | Step | Decision | Why | Alternative considered`. Anything that changes a result (a threshold, a weight, a default) is flagged "needs user confirmation".

### 22.10 Resolved ambiguities

- **Required slots:** 8 when a GPU is required, 7 otherwise (the HDD is a conditional 9th/8th slot in `SSD + HDD` mode).
- **Cooler slot:** always required, even if the CPU includes a boxed cooler (Section 2). A boxed cooler only softens R7.
- **GPU floor** applies only when Gaming is selected. When only Video Editing requires a GPU, the floor is 0.
- **Integrated graphics unknown** (`None`) with no GPU in the build: R8 is `unverified` and the CPU is excluded from automatic builds.
- **Both shops infeasible:** show each shop's `blocking` reasons; do not show a build.
- **Estimated benchmark scores** (ML-3) may be used only when the evaluation shows acceptable error; they are labelled `estimated` and shown beside the percentile.
- **Currency:** whole LKR integers everywhere; no floats for prices.
- **`Model code` is never a key** and is not used for matching between shops (Section 23.4); `part_id` identifies a part.
- **Surveillance hard drives** (for example SkyHawk, Purple) are listed as HDDs by the shops. Keep them as `hdd` parts with a note; list this in `DECISIONS.md` so the user can exclude them.
- **Primary SSD size:** SSDs below `MIN_PRIMARY_SSD_GB` (for example 128 GB) are not eligible as the primary drive.
- **Gaming scores are not used for productivity uses.** Each use reads only the metrics named in `USE_PROFILES` (8.2).
- **RAM `module_count`** is optional and not critical; a missing value never excludes a part.
- **Raw data:** `data/raw/` is never edited and is listed in `.gitignore`.

---

## 23. Supplied shop files: profile and consequences (data reality check)

This section records what the two supplied files really contain. They are `PC_Shop_1_price.xlsx` (treated as **Shop A**) and `PC_Shop_2_price.xlsx` (treated as **Shop B**) **[ASSUMPTION: Shop 1 = A, Shop 2 = B]**, sheet "PC Shop Inventory", price date **2026-11-14** in both. Steps 2 and 3 must **reproduce these numbers** or explain the difference (a refreshed list will differ). Keep the original `.xlsx` files unchanged in `data/raw/`; convert copies to `shop_a_prices_raw.csv` and `shop_b_prices_raw.csv`.

### 23.1 Structure and counts

- 13 columns: `Category`, `Product name`, `Brand`, `Model code`, `Price`, `supported_sockets`, `cooler_height_mm`, `supported_power_W`, `supported_motherboard_form_factors`, `max_GPU_length_mm`, `max_cooler_height_mm`, `Warranty`, `Price date`.
- Rows: Shop A 287, Shop B 289. There is no stock column (matches Section 5.2).
- `Price` is text such as `31,000 LKR`. `Price date` mixes real dates and text in the same column (all equal to 2026-11-14). `Warranty` is present on every row.
- Only coolers and cases carry spec columns (all filled). Every other category has names, brands and prices only.

| Category | Shop A | Shop B | In both (same name) | Unique products |
|---|---|---|---|---|
| Processor | 39 | 39 | 36 | 42 |
| Cooler | 25 | 16 | 16 | 25 |
| Motherboards | 59 | 56 | 56 | 59 |
| Memory | 32 | 32 | 32 | 32 |
| Storage | 27 | 37 | 27 | 37 |
| Graphics Card | 28 | 33 | 28 | 33 |
| Power Supply | 42 | 40 | 40 | 42 |
| Casings | 35 | 36 | 34 | 37 |
| **Total** | **287** | **289** | **269** | **307** |

### 23.2 Mapping from the raw files to the project schema

| Raw column | Project field (22.2) | Conversion |
|---|---|---|
| `Category` | `slot` | Processor → `cpu`; Cooler → `cooler`; Motherboards → `motherboard`; Memory → `ram`; Graphics Card → `gpu`; Power Supply → `psu`; Casings → `case`; Storage → `ssd` or `hdd` by the parsed `storage_type` |
| `Product name` | `shop_product_name`, `name` | unchanged (normalised copy used for matching) |
| `Brand` | `brand` | unchanged |
| `Model code` | `model_code` | kept for reference only; **never a key** (23.4) |
| `Price` | `price_lkr` | remove `,` and ` LKR`; integer |
| `Price date` | `price_date` | convert both date and text forms to ISO `YYYY-MM-DD` |
| `Warranty` | `warranty` | kept as text; not used in scoring |
| `supported_sockets` | `supported_sockets` | `;`-separated list, kept as is |
| `cooler_height_mm`, `supported_power_W` | `cooler_height_mm`, `supported_power_w` | numeric (some heights have decimals, e.g. 156.2) |
| `supported_motherboard_form_factors` | `supported_form_factors` | `;`-separated list |
| `max_GPU_length_mm`, `max_cooler_height_mm` | `max_gpu_length_mm`, `max_cooler_height_mm` | numeric |

**Vocabulary to use everywhere (cooler and case columns already use it):** CPU and motherboard sockets `AM4`, `AM5`, `LGA1200`, `LGA1700`, `LGA1851`; form factors `ATX`, `EATX`, `Micro ATX`, `Mini ITX` (a motherboard's `form_factor` must use exactly these words); motherboard `board_class` integer `1` (Entry), `2` (Mainstream), `3` (High-End) and case `case_class` integer `1` (Entry/Compact), `2` (Mainstream Mid-Tower), `3` (Enthusiast/Full-Tower), with unknown strictly `None`/empty (never `0`); lists separated by `;`.

### 23.3 What the files give, what can be derived, what is missing

| Field | Source | Coverage (unique products) | Note |
|---|---|---|---|
| Cooler sockets, height, supported power | shop file | 25 / 25 | heights 110–165 mm; power 75–270 W |
| Case form factors, GPU length, cooler height | shop file | 37 / 37 | GPU length 250–460 mm; cooler height 155–190 mm |
| **Case `case_class`** | **derived strictly from physical specs (`derived_physical`, zero price/brand usage)** | **37 / 37** | `1` = Entry/Compact (`12`), `2` = Mainstream Mid-Tower (`18`), `3` = Enthusiast/Full-Tower (`7`); unknown critical spec (`supported_form_factors`, `max_gpu_length_mm`, or `max_cooler_height_mm`) → `None` (never `0`). Missing optional `drive_bays_3_5` does NOT invalidate `case_class` (preserves `SSD only` eligibility per Section 0 rule 9) |
| Storage type, capacity, drive form | parsed from name | 37 / 37 | 15 HDD, 14 `m2_nvme`, 8 `sata_ssd`; 128 GB to 10 TB |
| PSU rated wattage | parsed from name | 42 / 42 | 450 W to 1600 W |
| RAM generation and capacity | parsed from name | 32 / 32 | 25 DDR5, 7 DDR4; 8 to 96 GB; no laptop memory |
| RAM module count | name (kit notation) | 11 / 32 | **not critical**; no rule uses it |
| Motherboard socket | chipset lookup table | 59 / 59 | LGA1851 17, LGA1700 17, AM5 16, AM4 6, LGA1200 3 |
| **Motherboard `board_class`** | **socket + chipset lookup table (`derived_table`)** | **59 / 59** | `1` = Entry, `2` = Mainstream, `3` = High-End (see table below; unknown chipset → `None`, never `0`; preserves `spec_source = "manufacturer_manual"` when already manually verified) |
| Motherboard memory type | name token, else socket | 56 / 59 | 3 LGA1700 boards are ambiguous (ASUS PROART B760-CREATOR, MSI B760M GAMING PLUS WIFI, MSI PRO B760M-P): manual |
| Motherboard form factor | name hint only | 36 / 59 | 23 boards have no hint: manual (R3 critical) |

**Deterministic socket + chipset → `board_class` lookup table (official AMD/Intel chipset pages; `spec_source = "derived_table"`):**

| Socket | Class `1` (Entry) | Class `2` (Mainstream) | Class `3` (High-End) | Official Chipset Source URL |
|---|---|---|---|---|
| `AM5` | `A620`, `A620A` | `B650`, `B650E`, `B840`, `B850` | `X670`, `X670E`, `X870`, `X870E` | `https://www.amd.com/en/products/processors/chipsets/am5.html` |
| `AM4` | `A320`, `A520` | `B450`, `B550` | `X570` | `https://www.amd.com/en/products/processors/chipsets/am4.html` |
| `LGA1851` | `H810` | `B860` | `Z890` | `https://www.intel.com/content/www/us/en/products/platforms/details/arrow-lake-s.html` |
| `LGA1700` | `H610` | `B660`, `B760` | `Z690`, `Z790` | `https://www.intel.com/content/www/us/en/products/platforms/details/raptor-lake-s.html` |
| `LGA1200` | `H410`, `H510` | `B460`, `B560` | `Z490`, `Z590` | `https://www.intel.com/content/www/us/en/products/platforms/details/rocket-lake-s.html` |

*(Note: real Shop A and Shop B list `A620A` boards such as `ASROCK A620AM-HVS DDR5`, so `A620A` is explicitly mapped alongside `A620` to class `1`.)*

**Deterministic physical specification → `case_class` classification rules (zero price or brand inputs; `[ASSUMPTION]`):**

| `case_class` | Label | Deterministic Physical Rule (all 3 critical dimensions required; any `None` → `None`) | Real Distribution (37 unique / Shop A 35 / Shop B 36) | Sample Distribution (11 unique / Shop A 10 / Shop B 10) |
|---|---|---|---|---|
| `3` | Enthusiast / Full-Tower | `EATX` in `supported_form_factors` **AND** `max_gpu_length_mm ≥ 390` **AND** `max_cooler_height_mm ≥ 175` | `7` unique (`A: 7`, `B: 6`; all `3.5" ≥ 1`) | `2` unique (`A: 2`, `B: 1`; all `3.5" ≥ 1`) |
| `2` | Mainstream Mid-Tower | Else if `ATX` in `supported_form_factors` **AND** `max_gpu_length_mm ≥ 360` **AND** `max_cooler_height_mm ≥ 160` | `18` unique (`A: 18`, `B: 18`; all `3.5" ≥ 1`) | `5` unique (`A: 4`, `B: 5`; `3`/`4` with `3.5" ≥ 1`) |
| `1` | Entry / Compact | All other verified cases (Micro-ATX / Mini-ITX-only or compact ATX with GPU clearance `< 360 mm` or cooler clearance `< 160 mm`) | `12` unique (`A: 10`, `B: 12`; all `3.5" ≥ 1`) | `4` unique (`A: 4`, `B: 4`; `3`/`3` with `3.5" ≥ 1`) |
| CPU socket | CPU family table | 42 / 42 | 24 AMD, 18 Intel; AM4, AM5, LGA1200, LGA1700, LGA1851 |
| CPU cores, threads | name | AMD 23 / 24; Intel 0 / 18 | Intel names give cache and clock only: dataset or ARK |
| CPU integrated graphics | `F` suffix = none (7 products); otherwise spec source | partial | do not infer "has iGPU" from a missing suffix alone |
| CPU `processor_power_w`, boxed cooler | **not in files** | 0 / 42 | ARK / AMD pages (R7, R9 critical) |
| GPU chip (benchmark model) | parsed from name | 33 / 33 | **16 distinct chips**; see 23.4 |
| GPU board power, length, recommended PSU | **not in files** | 0 / 33 | chip-level power from the GPU dataset, length per product from the maker's page (R4, R9 critical) |
| Case drive bays (3.5" and 2.5") | **not in files** | 0 / 37 | maker's pages (R10) |

**Rules for derived values.** A value read directly from the shop file has `spec_source = shop_file`. A value parsed from an explicit token in the name (capacity, DDR type, wattage, storage type) has `parsed_name`; the regexes must be tested on the supplied files. A value looked up in a repository table (chipset → socket, CPU family → socket) has `derived_table` and each table row cites a source URL. A name hint for form factor (an `M` chipset suffix, "ITX") has `derived_name_hint`; spot-check at least 10 such boards against the makers' pages, and if any is wrong treat all name hints as manual entries. Everything else is `manual` or `dataset` with URL and date. **Never guess, never use 0.**

### 23.4 Matching and comparison facts

- **Two near-identical catalogues.** 269 of Shop A's 287 products appear in Shop B under the same normalised name. Only in A: 18 (9 coolers, 3 CPUs, 3 motherboards, 2 PSUs, 1 case). Only in B: 20 (10 storage, 5 GPUs, 3 CPUs, 2 cases).
- **`Model code` is not a key.** It is not unique (in each shop 5 RAM rows share 2 codes, across different brands), and the same product can have different codes in the two shops (Storage: 27 products match by name but only 17 by code; the code also contains a typo, "HHD"). Match shop to shop by **normalised product name**; identify parts by `part_id`.
- **Many products, few benchmark models.** The 33 GPU products are only **16 distinct chips** (RTX 5060 Ti ×6, RTX 3050 ×4, RTX 5050 ×4, RTX 5060 ×3, RTX 5070 Ti ×3, and others). Benchmarks, percentiles and tiers are per benchmark model, so the market reference set holds **one entry per `benchmark_key`** (a CPU model or a GPU chip), not one per product. Expected sizes before benchmark coverage is known: CPU 42, GPU 16.
- **Only Nvidia GPUs are stocked** (MSI, ASUS, Gigabyte, ZOTAC; 33 of 33). There is no AMD or Intel graphics card in either list.
- **Prices.** Of the 269 same-name pairs, 52 (19%) have identical prices, Shop A is cheaper in 108 and Shop B in 109. The absolute difference has median 2.0%, 90th percentile 3.3% and maximum 10.0% (coolers differ most). Neither shop is systematically cheaper; the shops differ mainly in **which parts they list**, plus small price noise.
- **Budget scale.** The cheapest part of each required slot sums to about LKR 121,000 (Shop B) and 124,500 (Shop A) without a GPU, as a lower bound before compatibility. GPU prices run from LKR 57,500 to 2,399,000 (median 185,000).

### 23.5 Consequences already built into the spec

1. Reference set and tiers use `benchmark_key` entries (7.1, 22.2, 22.6). With 16 GPU chips the K-Means comparison for GPUs is marginal (it needs at least `MIN_PARTS_FOR_KMEANS` = 15): report that honestly; the percentile bands stay primary.
2. The GPU-brand box lists only brands that exist in the loaded catalogues (3.1, 22.7).
3. Shop comparison (Sections 6 and 12) must handle many identical prices and report how often both shops produce the same build.
4. Cases have no verified bay data, so until it is entered `SSD + HDD` returns the explained SSD-only fallback (11.7) and SATA SSDs stay excluded (R10 `unverified`).
5. A **Data coverage** tab in the app shows, per slot, how many products are eligible and why the others are excluded (22.7).
6. The synthetic data (22.5) imitates this structure (about 90% shared products, prices within a few percent).
7. CPU and GPU scoring uses use-specific metrics (8.1, 8.2), so the benchmark audit in Step 2 covers four metrics, not one.

### 23.6 Expected effect of the gaps (before manual entry)

With the real files and no manual data, no CPU is eligible (no power value), no GPU is eligible (no length or power), 23 motherboards lack a verified form factor, and `SSD + HDD` is unavailable. The app must say so plainly through the Data coverage tab; it must not fill the gaps.

### 23.7 Manual-entry plan (what unlocks what)

Step 3 generates one template CSV per item type in `data/manual_entry/`: product id, shop(s), product name, blank value cells, `source_url`, `date_verified`. The user (or the agent, with the user's approval) fills them from manufacturer pages. Suggested order:

| Priority | Template | Rows (unique products) | Fields | Unlocks |
|---|---|---|---|---|
| 1 | CPUs | 42 | `processor_power_w`, `power_definition`, `boxed_cooler_included`, `integrated_graphics` where unclear, Intel cores and threads | R7, R9, every build |
| 2 | Motherboards | 23 (form factor) + 3 (memory type) | `form_factor`, `memory_type` | R2, R3 for all boards |
| 3 | GPUs | 33 products (16 chips) | `length_mm` per product, `board_power_w` per chip, `recommended_psu_w` | R4, R9, gaming and video builds |
| 4 | Cases | 37 | `drive_bays_3_5`, `drive_bays_2_5` | R10, `SSD + HDD`, SATA SSDs |

Parts with all critical fields verified become eligible automatically; the rest stay excluded. The app can therefore be run at any stage, and the Data coverage tab shows progress.