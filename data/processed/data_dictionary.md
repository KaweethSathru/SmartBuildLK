# SmartBuildLK — Data Dictionary

Single reference for field definitions, units, missing-value rules, vocabulary, and provenance across `catalogue_shop_a.csv`, `catalogue_shop_b.csv`, `market_reference_set.csv`, and interim/manual-entry tables (Sections 5.1, 5.6, 5.7, 22.2, and 23).

---

## 1. Core Conventions & Missing-Value Rules

- **Schema format:** One wide CSV table per shop (`catalogue_shop_a.csv`, `catalogue_shop_b.csv`), one row per purchasable product, `snake_case` column names with units in the name.
- **Missing values:** Unknown = **empty cell** in CSV (`None` in Python). **Never** use `0`, `-1`, or `""` to represent an unknown value.
  - A verified `0` (e.g., `drive_bays_3_5 = 0` meaning the manufacturer confirms zero 3.5" bays) is stored as `0` and parsed as `int(0)`, strictly distinct from empty/`None` (unknown).
  - Any part with an unknown critical rule field is flagged `unverified` by `rules.py` and excluded from automatic recommendations.
- **Booleans:** `true` or `false` in CSV (empty if unknown); parsed as Python `bool` or `None`.
- **Lists:** `;`-separated strings in CSV (e.g., `AM4;AM5;LGA1700`), parsed as `tuple[str, ...]` or `None`.
- **Units:** Power in **W**, physical dimensions in **mm**, storage & memory capacity in **GB** (1 TB = 1000 GB), clock speeds in **GHz**, memory speed in **MHz**, prices in whole-integer **LKR** (no floats), dates in ISO **`YYYY-MM-DD`**.
- **Keys:** `part_id` (`<shop>:<slot>:<4-digit-index>`) is the unique part key. `model_code` is retained for reference only and is **never** a key or join field (Section 23.4). Shop-to-shop matching uses the normalised `shop_product_name`.
- **Vocabulary (Section 23.2):**
  - Sockets: `AM4`, `AM5`, `LGA1200`, `LGA1700`, `LGA1851`
  - Form factors: `ATX`, `EATX`, `Micro ATX`, `Mini ITX`
  - Memory types: `DDR4`, `DDR5`
  - Storage types: `m2_nvme`, `sata_ssd`, `hdd`
  - Drive forms: `m2`, `2.5in`, `3.5in`
  - GPU vendors: `nvidia`, `amd`
  - Metric types: `measured`, `modelled`, `estimated`, `proxy`
  - Power definitions: `max_turbo`, `ppt`, `tdp`

---

## 2. Special Definitions & Provenance Rules

### `processor_power_w` & `power_definition` (Section 5.6)
`processor_power_w` records the CPU's **maximum sustained power** (what the air cooler and PSU must handle under sustained full load):
- **Intel:** *Maximum Turbo Power* (`power_definition = max_turbo`). Never use Intel's low Processor Base Power (e.g., 65 W / 125 W) as peak power.
- **AMD:** *PPT* (Package Power Tracking) when published (`power_definition = ppt`), otherwise TDP (`power_definition = tdp`).

### `spec_source` Values (Section 23.3)
- `shop_file`: read directly from the supplied shop Excel file (coolers and case dimensions).
- `parsed_name`: parsed from an explicit token in the product name (storage type/capacity, PSU wattage, RAM DDR/capacity/speed/kit, GPU chip/VRAM, AMD CPU cores/threads, Intel/AMD `F`-suffix `integrated_graphics = false`).
- `derived_table`: looked up in a documented repository table with a cited manufacturer URL (motherboard chipset → socket, fixed socket → DDR type, CPU family → socket).
- `derived_name_hint`: motherboard form factor inferred from chipset `M` suffix (`Micro ATX`) or `ITX` token (`Mini ITX`); must be spot-checked against manufacturer pages (≥10 boards).
- `manual`: entered by hand from a manufacturer specification page with `source_url` and `date_verified`.
- `dataset`: verified match from an audited public dataset (`docyx/pc-part-dataset` or `Jr23xd23/gpu-database`).
- `synthetic`: fictional development data in `data/sample/` only.

### Benchmark Provenance & Approved Sibling Mapping
- **`cpu_gaming`**: FPSHQ Open Data `gaming_score` (`fpshq-cpu-rating-2026.10.10.csv`), labelled `"FPSHQ score"`, `measured`. Used for Gaming only.
- **`cpu_mt`**: Blender Open Data Cycles CPU `Median Score` (`Blender - Open Data_cpu.csv`, samples/min, CC0), `measured`. Used for Video Editing, Programming, Office, Education, and General Use.
  - **Approved Intel non-F → F/KF sibling mapping (Step 2 decision):** Five Intel CPUs with identical CPU compute silicon (same cores, threads, clocks, cache; differing only in iGPU) are mapped to their F/KF Blender entry so `cpu_mt` reaches 36/42 (85.7% ≥ 80% gate): `Core i3-10100 → 10100F`, `Core i5-10400 → 10400F`, `Core i5-14400 → 14400F`, `Core Ultra 5 225 → 225F`, `Core Ultra 5 245K → 245KF`. The remaining 6 unmatched CPUs remain `None` pending Step 6 fallback evaluation (ML-3 regression / `threads × boost_clock_ghz` proxy).
- **`gpu_gaming`**: FPSHQ Open Data `bench_score` (`fpshq-gpu-rating-2026.10.13.csv`, 0–10,000), `modelled`. Used for Gaming, Education, General Use.
- **`gpu_compute`**: Blender Open Data Cycles GPU `Median Score` (`Blender - Open Data_gpu.csv`, samples/min, CC0), `measured`. Used for Video Editing and Programming.
- **Surveillance HDDs (Section 22.10):** 7 surveillance drives (Seagate SkyHawk, Western Digital Purple) are retained as `hdd` parts with a note in `DECISIONS.md` so the user may exclude them if desired.

---

## 3. Catalogue Column Reference (Section 22.2)

### Common Columns (all slots)
| Column | Type | Description |
|---|---|---|
| `part_id` | str | Unique ID across both shops (`shop_a:cpu:0001`) |
| `slot` | str | `cpu`, `cooler`, `motherboard`, `ram`, `ssd`, `hdd`, `gpu`, `psu`, `case` |
| `shop` | str | `shop_a` or `shop_b` |
| `shop_product_name` | str | Product name exactly as listed by the shop |
| `name` | str | Display name (matches `shop_product_name`) |
| `brand` | str | Manufacturer / board brand |
| `model_code` | str | Shop model code (reference only; never a key) |
| `warranty` | str | Warranty text as listed (not used in scoring) |
| `price_lkr` | int | Whole-number LKR price (> 0) |
| `price_date` | str | ISO date (`YYYY-MM-DD`) of the shop price snapshot |
| `match_status` | str | `verified`, `parsed`, `derived`, or `partial` |
| `match_method` | str | How the record was populated (`shop_file`, `parsed_name`, `derived_table`, `manual`, `synthetic`) |
| `match_confidence` | int | Confidence score (0–100) |
| `spec_source` | str | Provenance tag (see Section 2 above) |
| `source_url` | str | Manufacturer or source URL (empty if from shop file / name) |
| `date_verified` | str | ISO date (`YYYY-MM-DD`) verified |

### Metric Columns (`cpu` and `gpu` rows only)
For each metric `m` in `{cpu_gaming, cpu_mt, gpu_gaming, gpu_compute}`:
- `<m>_key` (str): benchmark model key (CPU model or GPU chip; multiple board variants share one key)
- `<m>_score` (float): raw benchmark score
- `<m>_type` (str): `measured` | `modelled` | `estimated` | `proxy`
- `<m>_pct` (float): 0–100 percentile within that metric's market reference set (populated in Steps 4–5)
- `<m>_tier` (int): 0 = lowest tier (populated in Step 5)
- `tier_method` (str): `percentile_bands` (default, populated in Step 5)

### Slot-Specific Specification Columns
| Slot | Columns (units & types) | Critical for Rules / Optimiser? |
|---|---|---|
| `cpu` | `socket` (str), `generation` (str), `release_year` (int), `cores` (int), `threads` (int), `base_clock_ghz` (float), `boost_clock_ghz` (float), `cache_mb` (int), `processor_power_w` (int), `power_definition` (str), `integrated_graphics` (bool), `boxed_cooler_included` (bool) | Critical: `socket` (R1/R5), `processor_power_w` (R7/R9), `integrated_graphics` (R8 when no GPU) |
| `cooler` | `supported_sockets` (`;`-list), `supported_power_w` (int), `cooler_height_mm` (float) | Critical: all three (R5, R6, R7) |
| `motherboard` | `socket` (str), `chipset` (str), `memory_type` (`DDR4`\|`DDR5`), `form_factor` (str) | Critical: `socket` (R1), `memory_type` (R2), `form_factor` (R3) |
| `ram` | `ddr_generation` (`DDR4`\|`DDR5`), `capacity_gb` (int), `module_count` (int, optional), `speed_mhz` (int) | Critical: `ddr_generation` (R2), `capacity_gb` (scoring); `module_count` is NOT critical (22.10) |
| `ssd` / `hdd` | `capacity_gb` (int), `storage_type` (`m2_nvme`\|`sata_ssd`\|`hdd`), `drive_form` (`m2`\|`2.5in`\|`3.5in`) | Critical: all three (R10, scoring; primary SSD must be ≥ 250 GB) |
| `gpu` | `gpu_model` (str), `gpu_vendor` (`nvidia`\|`amd`), `release_year` (int), `vram_gb` (int), `board_power_w` (int), `length_mm` (int), `recommended_psu_w` (int, optional) | Critical: `gpu_model`, `board_power_w` (R9), `length_mm` (R4) |
| `psu` | `rated_wattage_w` (int) | Critical: `rated_wattage_w` (R9) |
| `case` | `supported_form_factors` (`;`-list), `max_gpu_length_mm` (int), `max_cooler_height_mm` (int), `drive_bays_3_5` (int), `drive_bays_2_5` (int) | Critical: form factors (R3), max GPU length (R4), max cooler height (R6); `drive_bays_3_5` critical for `ssd_hdd` (R10); `drive_bays_2_5` critical for `sata_ssd` (R10) |
