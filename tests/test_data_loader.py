"""Tests for src/data_loader.py (Step 2: catalogue loading, None handling, raw shop counts)."""
from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

import pytest

from src import config, data_loader
from src.models import Metric, Part


def _by_name(parts: list[Part], name: str) -> Part:
    matches = [p for p in parts if p.name == name]
    assert len(matches) == 1, f"Expected 1 part named {name!r}, found {len(matches)}"
    return matches[0]


# ---------------------------------------------------------------------------
# Sample catalogue loading
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("shop", ["shop_a", "shop_b"])
def test_load_sample_catalogue_counts_and_types(shop: str) -> None:
    parts = data_loader.load_catalogue(shop, "sample")  # type: ignore[arg-type]
    assert len(parts) == 111
    assert all(isinstance(p, Part) for p in parts)
    assert all(p.shop == shop for p in parts)
    assert all(isinstance(p.price_lkr, int) and p.price_lkr > 0 for p in parts)
    assert all(p.reference_only is False for p in parts)

    counts = Counter(p.slot for p in parts)
    assert dict(counts) == {
        "cpu": 22, "cooler": 10, "motherboard": 14, "ram": 8,
        "ssd": 10, "hdd": 5, "gpu": 24, "psu": 8, "case": 10,
    }


def test_spec_type_parsing_on_sample_parts() -> None:
    parts = data_loader.load_catalogue("shop_a", "sample")

    cpu = _by_name(parts, "SYN AMD Ryzen S5 7600")
    assert cpu.specs["socket"] == "AM5"
    assert isinstance(cpu.specs["cores"], int) and cpu.specs["cores"] == 6
    assert isinstance(cpu.specs["threads"], int) and cpu.specs["threads"] == 12
    assert isinstance(cpu.specs["base_clock_ghz"], float)
    assert isinstance(cpu.specs["boost_clock_ghz"], float)
    assert isinstance(cpu.specs["processor_power_w"], int) and cpu.specs["processor_power_w"] == 88
    assert cpu.specs["integrated_graphics"] is True
    assert cpu.specs["boxed_cooler_included"] is True

    cooler = _by_name(parts, "SYN Cooler Master Hyper S212")
    assert isinstance(cooler.specs["supported_sockets"], tuple)
    assert "AM5" in cooler.specs["supported_sockets"]
    assert isinstance(cooler.specs["cooler_height_mm"], float)
    assert cooler.specs["cooler_height_mm"] == pytest.approx(158.8)
    assert isinstance(cooler.specs["supported_power_w"], int)

    case = _by_name(parts, "SYN NZXT H5-S Flow")
    assert case.specs["supported_form_factors"] == ("ATX", "Micro ATX", "Mini ITX")
    assert case.specs["drive_bays_3_5"] == 1
    assert case.specs["drive_bays_2_5"] == 2


def test_trap_rows_parse_missing_as_none_and_verified_zero_as_int() -> None:
    parts = data_loader.load_catalogue("shop_a", "sample")

    # Missing cooler height -> None
    cooler_no_h = _by_name(parts, "SYN be quiet Pure Rock S2")
    assert cooler_no_h.specs["cooler_height_mm"] is None
    assert cooler_no_h.specs["supported_power_w"] == 150

    # Missing cooler supported power -> None
    cooler_no_w = _by_name(parts, "SYN Arctic Freezer S36")
    assert cooler_no_w.specs["supported_power_w"] is None
    assert cooler_no_w.specs["cooler_height_mm"] == pytest.approx(159.0)

    # Missing CPU processor_power_w -> None
    cpu_no_w = _by_name(parts, "SYN Intel Core S5 13400F")
    assert cpu_no_w.specs["processor_power_w"] is None
    assert cpu_no_w.specs["power_definition"] is None
    assert cpu_no_w.specs["integrated_graphics"] is False

    # Case with unknown 3.5" bays -> None (never 0)
    case_unknown = _by_name(parts, "SYN Fractal Pop-S Air")
    assert case_unknown.specs["drive_bays_3_5"] is None
    assert case_unknown.specs["drive_bays_2_5"] == 2

    # Case with verified 0 3.5" bays -> int 0 (not None)
    case_zero_35 = _by_name(parts, "SYN Antec NX-S410")
    assert case_zero_35.specs["drive_bays_3_5"] == 0
    assert case_zero_35.specs["drive_bays_3_5"] is not None

    # Case with verified 0 2.5" bays -> int 0 (not None)
    case_zero_25 = _by_name(parts, "SYN DeepCool CH-S560")
    assert case_zero_25.specs["drive_bays_2_5"] == 0
    assert case_zero_25.specs["drive_bays_2_5"] is not None


def test_metrics_parsing_and_missing_metric_traps(tmp_path: Path) -> None:
    parts = data_loader.load_catalogue("shop_a", "sample")

    # Non-CPU/GPU slots have empty metrics
    for p in parts:
        if p.slot not in ("cpu", "gpu"):
            assert p.metrics == {}

    # Normal CPU has both cpu_gaming and cpu_mt; populated pct/tier are typed float/int
    cpu_ok = _by_name(parts, "SYN AMD Ryzen S5 7600")
    assert set(cpu_ok.metrics) == {"cpu_gaming", "cpu_mt"}
    m = cpu_ok.metrics["cpu_gaming"]
    assert isinstance(m, Metric)
    assert m.benchmark_key == "SYN AMD Ryzen S5 7600"
    assert isinstance(m.score, float) and m.score > 0
    assert m.type == "measured"
    assert isinstance(m.percentile, float) and 0.0 <= m.percentile <= 100.0
    assert isinstance(m.tier, int) and m.tier in (0, 1, 2)

    # Real catalogue also has populated percentile/tier after Step 5 & manual-entry refresh
    real_cpus = [p for p in data_loader.load_catalogue("shop_a", "real") if p.slot == "cpu" and "cpu_gaming" in p.metrics]
    assert real_cpus and isinstance(real_cpus[0].metrics["cpu_gaming"].percentile, float)
    assert isinstance(real_cpus[0].metrics["cpu_gaming"].tier, int)

    # Uncomputed pct/tier in a pre-tier CSV must still parse strictly as None (never 0 or -1)
    pre_tier_csv = tmp_path / "pre_tier.csv"
    with config.CATALOGUE_FILES["real"]["shop_a"].open("r", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        if r["slot"] == "cpu":
            r["cpu_gaming_pct"] = ""
            r["cpu_gaming_tier"] = ""
    with pre_tier_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(config.CATALOGUE_COLUMNS), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    pre_cpus = [p for p in data_loader.load_catalogue_from_path(pre_tier_csv) if p.slot == "cpu" and "cpu_gaming" in p.metrics]
    assert pre_cpus and pre_cpus[0].metrics["cpu_gaming"].percentile is None
    assert pre_cpus[0].metrics["cpu_gaming"].tier is None

    # Trap CPU missing cpu_mt
    cpu_no_mt = _by_name(parts, "SYN AMD Ryzen S7 9700X")
    assert set(cpu_no_mt.metrics) == {"cpu_gaming"}

    # Trap GPU missing gpu_compute
    gpu_no_comp = [p for p in parts if p.slot == "gpu" and p.specs["gpu_model"] == "SYN Radeon SX 9060 XT 16GB"]
    assert len(gpu_no_comp) == 1
    assert set(gpu_no_comp[0].metrics) == {"gpu_gaming"}
    assert gpu_no_comp[0].metrics["gpu_gaming"].type == "modelled"


def test_populated_percentile_and_tier_are_parsed_typed(tmp_path: Path) -> None:
    src_csv = config.CATALOGUE_FILES["sample"]["shop_a"]
    dst_csv = tmp_path / "with_tiers.csv"
    with src_csv.open("r", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    first_cpu = next(r for r in rows if r["slot"] == "cpu")
    first_cpu["cpu_gaming_pct"] = "62.5"
    first_cpu["cpu_gaming_tier"] = "1"
    with dst_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(config.CATALOGUE_COLUMNS), lineterminator="\n")
        w.writeheader()
        w.writerows([first_cpu])

    loaded = data_loader.load_catalogue_from_path(dst_csv)
    assert len(loaded) == 1
    m = loaded[0].metrics["cpu_gaming"]
    assert m.percentile == pytest.approx(62.5)
    assert m.tier == 1 and isinstance(m.tier, int)


def test_load_catalogue_error_handling(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unknown shop"):
        data_loader.load_catalogue("shop_c", "sample")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Unknown source"):
        data_loader.load_catalogue("shop_a", "invalid")  # type: ignore[arg-type]
    with pytest.raises(FileNotFoundError):
        data_loader.load_catalogue_from_path(tmp_path / "does_not_exist.csv")

    bad_cols = tmp_path / "bad_cols.csv"
    bad_cols.write_text("part_id,slot\nshop_a:cpu:0001,cpu\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing required columns"):
        data_loader.load_catalogue_from_path(bad_cols)


# ---------------------------------------------------------------------------
# Raw shop Excel files: Section 23.1 exact count reproduction
# ---------------------------------------------------------------------------
EXPECTED_23_1 = {
    "Processor": (39, 39, 36, 42),
    "Cooler": (25, 16, 16, 25),
    "Motherboards": (59, 56, 56, 59),
    "Memory": (32, 32, 32, 32),
    "Storage": (27, 37, 27, 37),
    "Graphics Card": (28, 33, 28, 33),
    "Power Supply": (42, 40, 40, 42),
    "Casings": (35, 36, 34, 37),
    "Total": (287, 289, 269, 307),
}


def test_raw_shop_excel_reproduces_section_23_1_counts() -> None:
    df_a = data_loader.load_raw_shop_excel("shop_a")
    df_b = data_loader.load_raw_shop_excel("shop_b")
    assert len(df_a) == 287
    assert len(df_b) == 289
    assert df_a.shape[1] == 13 and df_b.shape[1] == 13

    summary = data_loader.summarize_raw_shops(df_a, df_b).set_index("Category")
    for cat, expected in EXPECTED_23_1.items():
        actual = (
            int(summary.loc[cat, "Shop A"]),
            int(summary.loc[cat, "Shop B"]),
            int(summary.loc[cat, "In both (same name)"]),
            int(summary.loc[cat, "Unique products"]),
        )
        assert actual == expected, f"{cat}: got {actual}, expected {expected}"


def test_audit_artifacts_exist() -> None:
    assert (config.PROJECT_ROOT / "notebooks" / "01_dataset_audit.ipynb").is_file()
    assert (config.REPORTS_DIR / "source_register.csv").is_file()
