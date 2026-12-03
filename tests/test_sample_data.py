"""Tests for the SYNTHETIC DATA sample catalogues (Sections 5.8, 22.2, 22.5)."""
from __future__ import annotations

import csv
import re
from collections import Counter
from pathlib import Path

import pytest

from src import config, sample_data

SHOPS = ("shop_a", "shop_b")
SAMPLE_FILES = config.CATALOGUE_FILES["sample"]

# Section 22.5: per-shop counts, and (shared, unique) where the spec fixes them
EXPECTED_COUNTS = {"cpu": 22, "cooler": 10, "motherboard": 14, "ram": 8, "ssd": 10, "hdd": 5,
                   "gpu": 24, "psu": 8, "case": 10}
EXPECTED_SHARED_UNIQUE = {"cpu": (20, 2), "gpu": (22, 2)}


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


@pytest.fixture(scope="module")
def cats() -> dict[str, list[dict[str, str]]]:
    return {shop: _read(SAMPLE_FILES[shop]) for shop in SHOPS}


def _slot(rows: list[dict[str, str]], slot: str) -> list[dict[str, str]]:
    return [r for r in rows if r["slot"] == slot]


def _num(v: str) -> float:
    return float(v)


# ---------------------------------------------------------------- labelling / format
def test_files_exist_and_are_labelled_synthetic() -> None:
    for shop in SHOPS:
        assert SAMPLE_FILES[shop].exists()
    assert config.SAMPLE_SMALL_FIXTURE_FILE.exists()
    files = [p for p in config.SAMPLE_DIR.iterdir() if p.is_file()]
    assert files, "data/sample is empty"
    for p in files:
        assert "SYNTHETIC_DATA" in p.name, f"{p.name} is not labelled SYNTHETIC DATA"


def test_generator_is_deterministic(tmp_path: Path) -> None:
    paths_1 = sample_data.generate(out_dir=tmp_path / "run1")
    paths_2 = sample_data.generate(out_dir=tmp_path / "run2")
    for key in ("shop_a", "shop_b", "small_fixture"):
        assert paths_1[key].read_bytes() == paths_2[key].read_bytes(), f"{key} non-deterministic"


def test_exact_catalogue_columns(cats) -> None:
    for shop in SHOPS:
        with SAMPLE_FILES[shop].open(newline="", encoding="utf-8") as fh:
            header = next(csv.reader(fh))
        assert tuple(header) == config.CATALOGUE_COLUMNS


def test_every_product_name_marked_synthetic(cats) -> None:
    for rows in cats.values():
        for r in rows:
            assert r["name"].startswith("SYN ") and r["shop_product_name"] == r["name"]
            assert r["spec_source"] == "synthetic" and r["match_method"] == "synthetic"


def test_counts_per_shop(cats) -> None:
    for shop, rows in cats.items():
        counts = Counter(r["slot"] for r in rows)
        assert dict(counts) == EXPECTED_COUNTS, f"{shop}: {dict(counts)}"


def test_shared_and_unique_products(cats) -> None:
    names = {shop: {r["slot"]: set() for r in rows} for shop, rows in cats.items()}
    for shop, rows in cats.items():
        for r in rows:
            names[shop].setdefault(r["slot"], set()).add(r["name"])
    total_shared = total_a = 0
    for slot in EXPECTED_COUNTS:
        a, b = names["shop_a"][slot], names["shop_b"][slot]
        shared = len(a & b)
        if slot in EXPECTED_SHARED_UNIQUE:
            assert (shared, len(a - b)) == EXPECTED_SHARED_UNIQUE[slot]
            assert len(b - a) == EXPECTED_SHARED_UNIQUE[slot][1]
        total_shared += shared
        total_a += len(a)
    ratio = total_shared / total_a
    assert 0.85 <= ratio <= 0.95, f"shared ratio {ratio:.3f}"      # "about 90%"
    assert any(names["shop_a"][s] - names["shop_b"][s] for s in EXPECTED_COUNTS)
    assert any(names["shop_b"][s] - names["shop_a"][s] for s in EXPECTED_COUNTS)


def test_price_differences_mirror_real_structure(cats) -> None:
    a = {r["name"]: int(r["price_lkr"]) for r in cats["shop_a"]}
    b = {r["name"]: int(r["price_lkr"]) for r in cats["shop_b"]}
    shared = sorted(set(a) & set(b))
    diffs = [abs(b[n] - a[n]) / a[n] * 100 for n in shared]
    identical = sum(d == 0 for d in diffs) / len(diffs)
    assert 0.15 <= identical <= 0.25, f"identical share {identical:.3f}"     # about a fifth
    assert max(diffs) <= 10.0
    assert sum(d <= 5.0 for d in diffs) / len(diffs) >= 0.9                    # mostly 0-5%
    assert 1 <= sum(d > 5.0 for d in diffs) <= 6                               # a few up to 10%


def test_ids_prices_dates(cats) -> None:
    all_ids = []
    for shop, rows in cats.items():
        dates = {r["price_date"] for r in rows}
        assert len(dates) == 1 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", dates.pop())
        for r in rows:
            assert r["shop"] == shop
            assert re.fullmatch(rf"{shop}:{r['slot']}:\d{{4}}", r["part_id"])
            assert re.fullmatch(r"[1-9]\d*", r["price_lkr"]), r["price_lkr"]   # whole positive LKR
            all_ids.append(r["part_id"])
    assert len(all_ids) == len(set(all_ids))


def test_not_applicable_columns_empty_and_unknown_never_zero(cats) -> None:
    common = set(config.CATALOGUE_COMMON_COLUMNS) - {"source_url"}
    metric_cols = set(config.CATALOGUE_METRIC_COLUMNS)
    zero_allowed = {"drive_bays_3_5", "drive_bays_2_5"} | {f"{m}_tier" for m in config.METRICS}
    for rows in cats.values():
        for r in rows:
            applicable = set(config.CATALOGUE_SLOT_COLUMNS[r["slot"]])
            for col, val in r.items():
                if col in common:
                    assert val != "", f"{r['part_id']} {col} empty"
                elif col in metric_cols:
                    if r["slot"] not in ("cpu", "gpu"):
                        assert val == "", f"{r['part_id']} {col} should be empty"
                    elif col != "tier_method" and not col.startswith(r["slot"] + "_"):
                        assert val == "", f"{r['part_id']} {col} should be empty"
                elif col not in applicable:
                    assert val == "", f"{r['part_id']} {col} should be empty for {r['slot']}"
                assert val != "-1", f"{r['part_id']} {col} = -1"
                if val == "0":
                    assert col in zero_allowed, f"{r['part_id']} {col} = 0"


def test_vocabulary(cats) -> None:
    for rows in cats.values():
        for r in rows:
            if r["socket"]:
                assert r["socket"] in config.SOCKETS
            if r["supported_sockets"]:
                assert set(r["supported_sockets"].split(";")) <= set(config.SOCKETS)
            if r["form_factor"]:
                assert r["form_factor"] in config.FORM_FACTORS
            if r["supported_form_factors"]:
                assert set(r["supported_form_factors"].split(";")) <= set(config.FORM_FACTORS)
            for col in ("integrated_graphics", "boxed_cooler_included"):
                assert r[col] in ("", "true", "false")


# ---------------------------------------------------------------- per-slot content
def test_cpu_content(cats) -> None:
    for rows in cats.values():
        cpus = _slot(rows, "cpu")
        assert len({r["socket"] for r in cpus}) >= 3
        assert {r["brand"] for r in cpus} == {"AMD", "Intel"}
        assert {r["integrated_graphics"] for r in cpus} == {"true", "false"}
        assert any(r["boxed_cooler_included"] == "true" for r in cpus)
        for r in cpus:
            assert r["power_definition"] in ("", *config.POWER_DEFINITIONS)
            assert int(r["threads"]) >= int(r["cores"]) > 0


def test_cooler_content(cats) -> None:
    for rows in cats.values():
        coolers = _slot(rows, "cooler")
        heights = {r["cooler_height_mm"] for r in coolers if r["cooler_height_mm"]}
        powers = [_num(r["supported_power_w"]) for r in coolers if r["supported_power_w"]]
        assert len(heights) >= 5 and len({r["supported_sockets"] for r in coolers}) >= 3
        assert min(powers) <= 100 and max(powers) >= 250


def test_motherboard_content(cats) -> None:
    for rows in cats.values():
        boards = _slot(rows, "motherboard")
        assert {r["socket"] for r in _slot(rows, "cpu")} <= {r["socket"] for r in boards}
        assert {r["memory_type"] for r in boards} == {"DDR4", "DDR5"}
        assert len({r["form_factor"] for r in boards}) >= 2


def test_ram_content(cats) -> None:
    for rows in cats.values():
        ram = _slot(rows, "ram")
        assert {r["ddr_generation"] for r in ram} == {"DDR4", "DDR5"}
        assert {8, 16, 32, 64} <= {int(r["capacity_gb"]) for r in ram}


def test_storage_content(cats) -> None:
    for rows in cats.values():
        ssd = _slot(rows, "ssd")
        types = Counter(r["storage_type"] for r in ssd)
        assert types == {"m2_nvme": 6, "sata_ssd": 4}
        caps = [int(r["capacity_gb"]) for r in ssd]
        assert min(caps) == 250 and max(caps) == 2000
        for r in ssd:
            assert r["drive_form"] == {"m2_nvme": "m2", "sata_ssd": "2.5in"}[r["storage_type"]]
        hdd = _slot(rows, "hdd")
        assert {int(r["capacity_gb"]) for r in hdd} == {1000, 2000, 4000}
        assert all(r["storage_type"] == "hdd" and r["drive_form"] == "3.5in" for r in hdd)


def test_gpu_content(cats) -> None:
    for rows in cats.values():
        gpus = _slot(rows, "gpu")
        assert {r["gpu_vendor"] for r in gpus} == {"nvidia", "amd"}
        chips = Counter(r["gpu_model"] for r in gpus)
        assert len(chips) >= 20
        assert sum(c >= 2 for c in chips.values()) >= 2            # a few chips as two board variants
        lengths = [int(r["length_mm"]) for r in gpus]
        assert min(lengths) < 210 and max(lengths) > 330            # short and long cards
        assert len({r["board_power_w"] for r in gpus}) >= 10
        for r in gpus:                                               # chip key = benchmark key
            assert r["gpu_gaming_key"] == r["gpu_model"]


def test_psu_and_case_content(cats) -> None:
    for rows in cats.values():
        watts = [int(r["rated_wattage_w"]) for r in _slot(rows, "psu")]
        assert min(watts) == 450 and max(watts) == 1000
        cases = _slot(rows, "case")
        assert len({r["supported_form_factors"] for r in cases}) >= 3
        assert len({r["max_gpu_length_mm"] for r in cases}) >= 5
        assert len({r["max_cooler_height_mm"] for r in cases}) >= 5


# ---------------------------------------------------------------- metrics
def test_metrics_present_except_the_two_traps(cats) -> None:
    for rows in cats.values():
        for r in rows:
            if r["slot"] not in ("cpu", "gpu"):
                continue
            own = [m for m in config.METRICS if m.startswith(r["slot"] + "_")]
            missing = [m for m in own if not r[f"{m}_score"]]
            for m in own:
                if r[f"{m}_score"]:
                    assert r[f"{m}_key"] and r[f"{m}_type"] in config.METRIC_TYPES
                else:
                    assert r[f"{m}_key"] == "" and r[f"{m}_type"] == ""
            if missing:
                assert (r["slot"], missing) in (("cpu", ["cpu_mt"]), ("gpu", ["gpu_compute"])), r["part_id"]


def test_pooled_reference_sets_have_at_least_20_benchmark_models(cats) -> None:
    rows = cats["shop_a"] + cats["shop_b"]
    for m in config.METRICS:
        keys = {r[f"{m}_key"] for r in rows if r[f"{m}_score"]}
        assert len(keys) >= 20, f"{m}: {len(keys)} distinct benchmark models"
        assert len(keys) >= config.MIN_PARTS_FOR_KMEANS


def test_shared_benchmark_keys_have_one_score(cats) -> None:
    rows = cats["shop_a"] + cats["shop_b"]
    for m in config.METRICS:
        by_key: dict[str, set[str]] = {}
        for r in rows:
            if r[f"{m}_score"]:
                by_key.setdefault(r[f"{m}_key"], set()).add(r[f"{m}_score"])
        assert all(len(v) == 1 for v in by_key.values()), m


# ---------------------------------------------------------------- trap rows (both shops)
def test_trap_rows_present_in_each_shop(cats) -> None:
    for shop, rows in cats.items():
        coolers, cpus, cases, gpus = (_slot(rows, s) for s in ("cooler", "cpu", "case", "gpu"))
        assert sum(r["cooler_height_mm"] == "" for r in coolers) == 1, shop
        assert sum(r["supported_power_w"] == "" for r in coolers) == 1, shop
        assert sum(r["processor_power_w"] == "" for r in cpus) == 1, shop
        assert sum(r["drive_bays_3_5"] == "" for r in cases) == 1, shop
        assert sum(r["drive_bays_3_5"] == "0" for r in cases) == 1, shop
        assert sum(r["drive_bays_2_5"] == "0" for r in cases) == 1, shop
        assert all(r["drive_bays_2_5"] != "" for r in cases), shop
        shortest = min(int(r["max_gpu_length_mm"]) for r in cases)
        assert any(int(r["length_mm"]) > shortest for r in gpus), shop
        longest_case = max(int(r["max_gpu_length_mm"]) for r in cases)
        assert all(int(r["length_mm"]) <= longest_case for r in gpus), shop
        assert any(r["integrated_graphics"] == "false" for r in cpus), shop
        assert any(r["supported_form_factors"] == "Mini ITX" for r in cases), shop
        assert sum(r["cpu_mt_score"] == "" for r in cpus) == 1, shop
        assert sum(r["gpu_compute_score"] == "" for r in gpus) == 1, shop


def test_other_critical_fields_known(cats) -> None:
    """Apart from the deliberate traps, no critical field is unknown."""
    trap_cols = {"cooler_height_mm", "supported_power_w", "processor_power_w", "power_definition",
                 "drive_bays_3_5"}
    for rows in cats.values():
        for r in rows:
            for col in config.CATALOGUE_SLOT_COLUMNS[r["slot"]]:
                if col not in trap_cols:
                    assert r[col] != "", f"{r['part_id']} {col} unknown"


# ---------------------------------------------------------------- small fixture and app header
def test_small_fixture_below_kmeans_minimum() -> None:
    rows = _read(config.SAMPLE_SMALL_FIXTURE_FILE)
    assert rows and tuple(rows[0].keys()) == config.CATALOGUE_COLUMNS
    for m in config.METRICS:
        keys = {r[f"{m}_key"] for r in rows if r[f"{m}_score"]}
        assert 0 < len(keys) < config.MIN_PARTS_FOR_KMEANS, m


def test_app_header_and_banner_say_synthetic_data(monkeypatch) -> None:
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(config, "DATA_SOURCE", "sample")
    at = AppTest.from_file(str(config.PROJECT_ROOT / "app" / "app.py")).run(timeout=60)
    assert not at.exception
    assert "SYNTHETIC DATA" in at.title[0].value
    assert any("SYNTHETIC DATA" in w.value for w in at.warning)
