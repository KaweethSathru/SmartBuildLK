# SYNTHETIC DATA — development sample (Section 5.8 / 22.5)

Everything in this folder is **SYNTHETIC DATA**: two fictional shops ("Sample Shop A",
"Sample Shop B"), invented product names (all start with `SYN`), invented LKR prices,
invented specifications and invented benchmark scores. **No value here is real** and none
may be described as real.

Files (exact catalogue columns of Section 22.2):
- `SYNTHETIC_DATA_catalogue_shop_a.csv` - Sample Shop A, price date 2026-11-14
- `SYNTHETIC_DATA_catalogue_shop_b.csv` - Sample Shop B, price date 2026-11-16
- `SYNTHETIC_DATA_small_fixture_catalogue.csv` - fewer than MIN_PARTS_FOR_KMEANS benchmark
  models, used to test the K-Means skip path

Regenerate (deterministic): `python -m src.sample_data`

`*_pct`, `*_tier` and `tier_method` are intentionally empty: they are computed from the market
reference set in Steps 4-5, exactly as for real data.

Deliberate trap rows (present in both shops): cooler without `cooler_height_mm`
(`SYN be quiet Pure Rock S2`); cooler without `supported_power_w` (`SYN Arctic Freezer S36`);
CPU without `processor_power_w` (`SYN Intel Core S5 13400F`); case with empty `drive_bays_3_5`
(`SYN Fractal Pop-S Air`); case with `drive_bays_3_5 = 0` (`SYN Antec NX-S410`); case with
`drive_bays_2_5 = 0` (`SYN DeepCool CH-S560`); Mini ITX-only case with the shortest GPU
clearance (`SYN Cooler Master NR-S200 Mini`, GPUs longer than 250 mm do not fit); CPUs without
integrated graphics (`integrated_graphics = false`); CPU with no `cpu_mt` score
(`SYN AMD Ryzen S7 9700X`); GPU with no `gpu_compute` score (`SYN Radeon SX 9060 XT 16GB` chip).
