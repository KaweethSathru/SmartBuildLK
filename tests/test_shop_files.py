"""Tests for Step 3: parsers, lookup tables, prices, and real processed catalogues (Section 23)."""
from __future__ import annotations

import csv
from pathlib import Path

import pandas as pd
import pytest

from src import config, data_loader, matching, prices
from src.models import Part

REAL_A = config.CATALOGUE_FILES["real"]["shop_a"]
REAL_B = config.CATALOGUE_FILES["real"]["shop_b"]


@pytest.fixture(scope="module")
def unique_real() -> pd.DataFrame:
    cat_a = pd.read_csv(REAL_A, dtype=str).fillna("")
    cat_b = pd.read_csv(REAL_B, dtype=str).fillna("")
    both = pd.concat([cat_a, cat_b], ignore_index=True)
    both["_norm"] = both["shop_product_name"].map(prices.normalize_product_name)
    return both.drop_duplicates(subset=["_norm"]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Unit tests for prices.py and matching.py parsers
# ---------------------------------------------------------------------------
def test_price_and_date_parsers() -> None:
    assert prices.parse_price_lkr("31,000 LKR") == 31000
    assert prices.parse_price_lkr("2,399,000 LKR") == 2399000
    assert prices.parse_price_lkr(45000) == 45000
    with pytest.raises(ValueError):
        prices.parse_price_lkr("0 LKR")
    with pytest.raises(ValueError):
        prices.parse_price_lkr(None)

    assert prices.normalize_price_date("2026-11-14") == "2026-11-14"
    assert prices.normalize_price_date(pd.Timestamp("2026-11-14")) == "2026-11-14"


def test_storage_psu_ram_parsers_unit() -> None:
    s1 = matching.parse_storage("SAMSUNG 990 PRO PCIE 4.0 NVME SSD 1TB")
    assert (s1["slot"], s1["storage_type"], s1["drive_form"], s1["capacity_gb"]) == ("ssd", "m2_nvme", "m2", 1000)
    s2 = matching.parse_storage('LEXAR NQ100 2TB 2.5" SATA SSD')
    assert (s2["slot"], s2["storage_type"], s2["drive_form"], s2["capacity_gb"]) == ("ssd", "sata_ssd", "2.5in", 2000)
    s3 = matching.parse_storage("Seagate SkyHawk 4TB Surveillance Internal Hard Drive")
    assert (s3["slot"], s3["storage_type"], s3["drive_form"], s3["capacity_gb"], s3["is_surveillance_hdd"]) == ("hdd", "hdd", "3.5in", 4000, True)

    assert matching.parse_psu("Corsair AX1600i 1600 WATT 80 Plus Titanium")["rated_wattage_w"] == 1600
    assert matching.parse_psu("Thermaltake Smart BX3 550w 80 Plus Bronze")["rated_wattage_w"] == 550

    r1 = matching.parse_ram("ADDLINK SPIDER S5 16GB 6000MZ DDR5")
    assert (r1["ddr_generation"], r1["capacity_gb"], r1["speed_mhz"], r1["module_count"]) == ("DDR5", 16, 6000, None)
    r2 = matching.parse_ram("TEAM T-CREATE EXPERT 48GB (24X2) DDR5 6000MHZ")
    assert (r2["ddr_generation"], r2["capacity_gb"], r2["speed_mhz"], r2["module_count"]) == ("DDR5", 48, 6000, 2)


def test_motherboard_cpu_gpu_parsers_unit() -> None:
    mb1 = matching.parse_motherboard("ASUS PRIME B760M-K D4")
    assert (mb1["chipset"], mb1["socket"], mb1["memory_type"], mb1["form_factor"]) == ("B760", "LGA1700", "DDR4", "Micro ATX")
    mb2 = matching.parse_motherboard("ASUS PROART B760-CREATOR")
    assert (mb2["socket"], mb2["memory_type"], mb2["form_factor"]) == ("LGA1700", None, None)

    c1 = matching.parse_cpu("AMD RYZEN 7 9800X3D (UP TO 5.2 GHZ 8-CORES 16-TREADS ) 96M CACHE")
    assert (c1["socket"], c1["cores"], c1["threads"], c1["boost_clock_ghz"], c1["integrated_graphics"]) == ("AM5", 8, 16, 5.2, None)
    c2 = matching.parse_cpu("INTEL CORE I5 12400F (18M CACHE, UP TO 4.40 GHZ)")
    assert (c2["socket"], c2["cores"], c2["integrated_graphics"]) == ("LGA1700", None, False)

    g1 = matching.parse_gpu("ASUS DUAL GEFORCE RTX 5060 TI 16GB GDDR7")
    assert (g1["gpu_model"], g1["gpu_vendor"], g1["vram_gb"]) == ("GeForce RTX 5060 Ti", "nvidia", 16)


# ---------------------------------------------------------------------------
# Section 23.3 coverage reproduction on supplied files
# ---------------------------------------------------------------------------
def test_section_23_3_coverage_reproduced(unique_real: pd.DataFrame) -> None:
    u = unique_real

    cool = u[u["slot"] == "cooler"]
    assert len(cool) == 25
    assert (cool["supported_sockets"] != "").sum() == 25
    assert (cool["cooler_height_mm"] != "").sum() == 25
    assert (cool["supported_power_w"] != "").sum() == 25

    cases = u[u["slot"] == "case"]
    assert len(cases) == 37
    assert (cases["supported_form_factors"] != "").sum() == 37
    assert (cases["max_gpu_length_mm"] != "").sum() == 37
    assert (cases["max_cooler_height_mm"] != "").sum() == 37
    # All 37 cases verified from manufacturer pages via data/manual_entry/04_cases_manual_entry.csv
    assert (cases["drive_bays_3_5"] != "").sum() == 37
    assert (cases["drive_bays_2_5"] != "").sum() == 37

    storage = u[u["slot"].isin(["ssd", "hdd"])]
    assert len(storage) == 37
    assert storage["storage_type"].value_counts().to_dict() == {"hdd": 15, "m2_nvme": 14, "sata_ssd": 8}
    assert (storage["capacity_gb"] != "").sum() == 37
    caps = storage["capacity_gb"].astype(int)
    assert caps.min() == 128 and caps.max() == 10000

    psu = u[u["slot"] == "psu"]
    assert len(psu) == 42 and (psu["rated_wattage_w"] != "").sum() == 42
    watts = psu["rated_wattage_w"].astype(int)
    assert watts.min() == 450 and watts.max() == 1600

    ram = u[u["slot"] == "ram"]
    assert len(ram) == 32
    assert ram["ddr_generation"].value_counts().to_dict() == {"DDR5": 25, "DDR4": 7}
    assert (ram["capacity_gb"] != "").sum() == 32

    mb = u[u["slot"] == "motherboard"]
    assert len(mb) == 59
    assert mb["socket"].value_counts().to_dict() == {"LGA1851": 17, "LGA1700": 17, "AM5": 16, "AM4": 6, "LGA1200": 3}
    # All 25 manual-entry motherboards verified -> 59/59 memory_type, form_factor & board_class
    assert (mb["memory_type"] != "").sum() == 59
    assert (mb["form_factor"] != "").sum() == 59
    assert (mb["board_class"].isin(["1", "2", "3"])).sum() == 59

    cpu = u[u["slot"] == "cpu"]
    assert len(cpu) == 42
    assert (cpu["socket"] != "").sum() == 42
    assert (cpu["cores"] != "").sum() == 42
    assert (cpu["threads"] != "").sum() == 42
    assert (cpu["processor_power_w"] != "").sum() == 42
    assert (cpu["boxed_cooler_included"].isin(["true", "false"])).all()
    assert (cpu["integrated_graphics"].isin(["true", "false"])).all()
    assert (cpu["cpu_gaming_score"] != "").sum() == 39
    assert (cpu["cpu_mt_type"] == "measured").sum() == 36  # 31 exact + 5 approved Intel F/KF siblings
    assert (cpu["cpu_mt_type"] == "estimated").sum() == 6  # Step 15 ML-3 live estimates
    assert (cpu["cpu_mt_score"] != "").sum() == 42

    gpu = u[u["slot"] == "gpu"]
    assert len(gpu) == 33
    assert gpu["gpu_model"].nunique() == 16
    assert (gpu["gpu_vendor"] == "nvidia").all()
    assert (gpu["vram_gb"] != "").sum() == 33
    assert (gpu["board_power_w"] != "").sum() == 33
    assert (gpu["length_mm"] != "").sum() == 33
    assert (gpu["recommended_psu_w"] != "").sum() == 33
    assert (gpu["gpu_gaming_score"] != "").sum() == 33
    assert (gpu["gpu_compute_score"] != "").sum() == 33


# ---------------------------------------------------------------------------
# Processed catalogues schema, manual-entry merge, tiers, and load_catalogue("real")
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("shop, path, expected_rows", [
    ("shop_a", REAL_A, 287),
    ("shop_b", REAL_B, 289),
])
def test_processed_catalogue_schema_and_load_real(shop: str, path: Path, expected_rows: int) -> None:
    assert path.is_file()
    with path.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        rows = list(reader)
    assert tuple(header) == config.CATALOGUE_COLUMNS
    assert len(rows) == expected_rows

    # No unknown critical field holds 0 or -1
    df = pd.read_csv(path, dtype=str).fillna("")
    for col in ("processor_power_w", "board_power_w", "length_mm", "drive_bays_3_5", "drive_bays_2_5",
                "cooler_height_mm", "supported_power_w", "rated_wattage_w"):
        assert not (df[col].isin(["0", "-1"])).any(), f"{shop} {col} has forbidden 0/-1"

    # Manual-entry verified slots carry spec_source="manufacturer_manual", match_status="verified", source_url & date_verified
    for slot_name in ("cpu", "gpu", "case"):
        sub = df[df["slot"] == slot_name]
        assert (sub["spec_source"] == "manufacturer_manual").all(), f"{shop} {slot_name}"
        assert (sub["match_status"] == "verified").all(), f"{shop} {slot_name}"
        assert (sub["source_url"] != "").all(), f"{shop} {slot_name}"
        assert (sub["date_verified"] == "2026-12-03").all(), f"{shop} {slot_name}"

    # Percentiles, tiers, and tier_method are populated on matched CPUs/GPUs
    for m, meta in config.METRICS.items():
        has_score = df[f"{m}_score"] != ""
        assert has_score.any()
        assert (df.loc[has_score, f"{m}_pct"] != "").all()
        assert (df.loc[has_score, f"{m}_tier"].isin(["0", "1", "2"])).all()
    has_any_metric = df[[f"{m}_score" for m in config.METRICS]].ne("").any(axis=1)
    assert (df.loc[has_any_metric, "tier_method"] == config.TIER_METHOD).all()

    # Frozen Step 3 CSV parses cleanly, AND live active snapshot loads cleanly via load_catalogue("real")
    parts = data_loader.load_catalogue_from_path(path)
    assert len(parts) == expected_rows
    live_parts = data_loader.load_catalogue(shop, "real")  # type: ignore[arg-type]
    assert len(live_parts) >= 250
    for subset in (parts, live_parts):
        assert all(isinstance(p, Part) and p.shop == shop for p in subset)
        assert all(isinstance(p.specs["processor_power_w"], int) and p.specs["processor_power_w"] > 0 for p in subset if p.slot == "cpu")
        assert all(isinstance(p.specs["length_mm"], float) and isinstance(p.specs["board_power_w"], int) for p in subset if p.slot == "gpu")
        assert all(isinstance(p.specs["drive_bays_3_5"], int) and isinstance(p.specs["drive_bays_2_5"], int) for p in subset if p.slot == "case")


def test_step3_artifacts_and_price_comparison() -> None:
    assert (config.INTERIM_DIR / "shop_a_prices_raw.csv").is_file()
    assert (config.INTERIM_DIR / "shop_b_prices_raw.csv").is_file()
    assert (config.INTERIM_DIR / "match_review_sheet.csv").is_file()
    assert (config.PROCESSED_DIR / "data_dictionary.md").is_file()
    assert (config.PROJECT_ROOT / "notebooks" / "02_cleaning_and_matching.ipynb").is_file()

    # Manual-entry files (Section 23.7 priority order; >= baseline rows as later snapshots append verified SKUs)
    tpl_expected = {
        "01_cpus_manual_entry.csv": 42,
        "02_motherboards_manual_entry.csv": 25,
        "03_gpus_manual_entry.csv": 33,
        "04_cases_manual_entry.csv": 37,
    }
    for fname, n_rows in tpl_expected.items():
        p = config.MANUAL_ENTRY_DIR / fname
        assert p.is_file(), fname
        df_t = pd.read_csv(p, dtype=str).fillna("")
        assert len(df_t) >= n_rows, f"{fname}: got {len(df_t)}, expected >= {n_rows}"
        assert {"part_id", "shops", "product_name", "source_url", "date_verified"} <= set(df_t.columns)
        assert (df_t["source_url"] != "").all(), f"{fname} missing source_url"
        assert df_t["date_verified"].str.match(r"^\d{4}-\d{2}-\d{2}$").all(), f"{fname} invalid date_verified"
        assert (df_t.iloc[:n_rows]["date_verified"] == "2026-12-03").all(), f"{fname} altered baseline date_verified"

    # Price comparison reproduces Section 23.4
    pc = pd.read_csv(config.INTERIM_DIR / "shop_price_comparison.csv")
    both = pc[pc["in_both"]]
    assert len(both) == 269
    assert (both["cheaper_shop"] == "identical").sum() == 52
    assert (both["cheaper_shop"] == "shop_a").sum() == 108
    assert (both["cheaper_shop"] == "shop_b").sum() == 109
    assert int(both["price_flag"].sum()) == 2
    assert config.DATA_SOURCE == "real"
