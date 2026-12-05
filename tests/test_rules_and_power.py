"""Comprehensive tests for src/rules.py (R1-R10, compatible_parts) and src/power.py (Step 7)."""
from __future__ import annotations

from typing import Any

import pytest

from src import config, data_loader, power, rules
from src.models import Build, Part


def _part(slot: str, specs: dict[str, Any], shop: str = "shop_a", name: str = "", price: int = 10000) -> Part:
    return Part(
        part_id=f"{shop}:{slot}:0001",
        slot=slot,              # type: ignore[arg-type]
        shop=shop,              # type: ignore[arg-type]
        name=name or f"Test {slot}",
        brand="TestBrand",
        price_lkr=price,
        price_date="2026-11-14",
        specs=specs,
    )


def _valid_build(
    *,
    with_gpu: bool = True,
    storage_mode: str = "ssd_only",
    with_hdd: bool = False,
    overrides: dict[str, dict[str, Any]] | None = None,
) -> Build:
    spec_map: dict[str, dict[str, Any]] = {
        "cpu": {"socket": "AM5", "processor_power_w": 100, "integrated_graphics": True, "boxed_cooler_included": False},
        "cooler": {"supported_sockets": ("AM4", "AM5", "LGA1700"), "supported_power_w": 150, "cooler_height_mm": 155.0},
        "motherboard": {"socket": "AM5", "chipset": "B650", "board_class": 2, "memory_type": "DDR5", "form_factor": "ATX"},
        "ram": {"ddr_generation": "DDR5", "capacity_gb": 32},
        "ssd": {"capacity_gb": 1000, "storage_type": "m2_nvme", "drive_form": "m2"},
        "psu": {"rated_wattage_w": 650},
        "case": {
            "supported_form_factors": ("ATX", "Micro ATX", "Mini ITX"),
            "max_gpu_length_mm": 360,
            "max_cooler_height_mm": 170,
            "drive_bays_3_5": 2,
            "drive_bays_2_5": 2,
            "case_class": 2,
        },
    }
    if with_gpu:
        spec_map["gpu"] = {"gpu_model": "Test GPU", "board_power_w": 200, "length_mm": 280, "recommended_psu_w": 550}
    if with_hdd:
        spec_map["hdd"] = {"capacity_gb": 2000, "storage_type": "hdd", "drive_form": "3.5in"}

    if overrides:
        for slot, upd in overrides.items():
            if slot not in spec_map:
                spec_map[slot] = dict(upd)
            else:
                spec_map[slot] = {**spec_map[slot], **upd}

    parts = {s: _part(s, sp) for s, sp in spec_map.items()}
    return Build(shop="shop_a", storage_mode=storage_mode, parts=parts)  # type: ignore[arg-type]


def _rule_map(build: Build) -> dict[str, tuple[str, str]]:
    res = rules.check_build(build)
    assert [r.rule_id for r in res] == [f"R{i}" for i in range(1, 14)]
    return {r.rule_id: (r.status, r.reason) for r in res}


# ---------------------------------------------------------------------------
# Baseline valid build: all R1..R10 pass
# ---------------------------------------------------------------------------
def test_valid_build_passes_all_rules() -> None:
    rm = _rule_map(_valid_build(with_gpu=True, storage_mode="ssd_only", with_hdd=False))
    assert all(status == "pass" for status, _ in rm.values()), rm

    rm_mixed = _rule_map(_valid_build(with_gpu=True, storage_mode="ssd_hdd", with_hdd=True))
    assert all(status == "pass" for status, _ in rm_mixed.values()), rm_mixed


# ---------------------------------------------------------------------------
# R1, R2, R3, R4: pass / fail / unverified
# ---------------------------------------------------------------------------
def test_r1_cpu_mobo_socket() -> None:
    assert _rule_map(_valid_build(overrides={"motherboard": {"socket": "LGA1700"}}))["R1"][0] == "fail"
    assert _rule_map(_valid_build(overrides={"cpu": {"socket": None}}))["R1"][0] == "unverified"


def test_r2_ram_ddr_generation() -> None:
    assert _rule_map(_valid_build(overrides={"ram": {"ddr_generation": "DDR4"}}))["R2"][0] == "fail"
    assert _rule_map(_valid_build(overrides={"motherboard": {"memory_type": None}}))["R2"][0] == "unverified"


def test_r3_mobo_form_factor() -> None:
    assert _rule_map(_valid_build(overrides={"case": {"supported_form_factors": ("Mini ITX",)}}))["R3"][0] == "fail"
    assert _rule_map(_valid_build(overrides={"motherboard": {"form_factor": None}}))["R3"][0] == "unverified"


def test_r4_gpu_length() -> None:
    assert _rule_map(_valid_build(with_gpu=False))["R4"][0] == "pass"
    assert _rule_map(_valid_build(overrides={"gpu": {"length_mm": 380}}))["R4"][0] == "fail"
    assert _rule_map(_valid_build(overrides={"gpu": {"length_mm": None}}))["R4"][0] == "unverified"


# ---------------------------------------------------------------------------
# Air cooler tests (Section 16 table: R5, R6, R7)
# ---------------------------------------------------------------------------
def test_r5_r6_cooler_socket_and_height() -> None:
    # R5 socket mismatch & unverified
    assert _rule_map(_valid_build(overrides={"cooler": {"supported_sockets": ("LGA1700",)}}))["R5"][0] == "fail"
    assert _rule_map(_valid_build(overrides={"cooler": {"supported_sockets": None}}))["R5"][0] == "unverified"
    # R6 height too tall & unverified
    assert _rule_map(_valid_build(overrides={"cooler": {"cooler_height_mm": 175.0}}))["R6"][0] == "fail"
    assert _rule_map(_valid_build(overrides={"cooler": {"cooler_height_mm": None}}))["R6"][0] == "unverified"


def test_r7_cooler_power_thresholds_and_boxed_cooler() -> None:
    # >= 100% -> pass
    assert _rule_map(_valid_build(overrides={"cpu": {"processor_power_w": 100}, "cooler": {"supported_power_w": 100}}))["R7"][0] == "pass"
    # 80%..99% -> warning
    assert _rule_map(_valid_build(overrides={"cpu": {"processor_power_w": 100}, "cooler": {"supported_power_w": 85}}))["R7"][0] == "warning"
    assert _rule_map(_valid_build(overrides={"cpu": {"processor_power_w": 100}, "cooler": {"supported_power_w": 80}}))["R7"][0] == "warning"
    # < 80% without boxed cooler -> fail
    assert _rule_map(_valid_build(overrides={"cpu": {"processor_power_w": 100, "boxed_cooler_included": False}, "cooler": {"supported_power_w": 75}}))["R7"][0] == "fail"
    # < 80% WITH boxed cooler -> softened to warning
    r7_boxed = _rule_map(_valid_build(overrides={"cpu": {"processor_power_w": 100, "boxed_cooler_included": True}, "cooler": {"supported_power_w": 75}}))["R7"]
    assert r7_boxed[0] == "warning" and "boxed" in r7_boxed[1].lower()
    # Missing cooler or CPU power -> unverified
    assert _rule_map(_valid_build(overrides={"cooler": {"supported_power_w": None}}))["R7"][0] == "unverified"
    assert _rule_map(_valid_build(overrides={"cpu": {"processor_power_w": None}}))["R7"][0] == "unverified"


# ---------------------------------------------------------------------------
# R8 (integrated graphics) and R9 (PSU wattage)
# ---------------------------------------------------------------------------
def test_r8_integrated_graphics() -> None:
    assert _rule_map(_valid_build(with_gpu=False, overrides={"cpu": {"integrated_graphics": True}}))["R8"][0] == "pass"
    assert _rule_map(_valid_build(with_gpu=False, overrides={"cpu": {"integrated_graphics": False}}))["R8"][0] == "fail"
    assert _rule_map(_valid_build(with_gpu=False, overrides={"cpu": {"integrated_graphics": None}}))["R8"][0] == "unverified"
    assert _rule_map(_valid_build(with_gpu=True, overrides={"cpu": {"integrated_graphics": False}}))["R8"][0] == "pass"


def test_r9_psu_margin_and_gpu_recommended() -> None:
    # Peak = 100 + 200 + 50 = 350 W -> 1.2x = 420 W; GPU rec = 550 W
    assert _rule_map(_valid_build(overrides={"psu": {"rated_wattage_w": 550}}))["R9"][0] == "pass"
    # Meets 1.2x (450 >= 420) but below GPU recommended (450 < 550) -> fail
    assert _rule_map(_valid_build(overrides={"psu": {"rated_wattage_w": 450}}))["R9"][0] == "fail"
    # Below 1.2x margin (no GPU rec PSU) -> fail
    assert _rule_map(_valid_build(overrides={"gpu": {"recommended_psu_w": None}, "psu": {"rated_wattage_w": 400}}))["R9"][0] == "fail"
    # Missing PSU or CPU/GPU power -> unverified
    assert _rule_map(_valid_build(overrides={"psu": {"rated_wattage_w": None}}))["R9"][0] == "unverified"
    assert _rule_map(_valid_build(overrides={"gpu": {"board_power_w": None}}))["R9"][0] == "unverified"


# ---------------------------------------------------------------------------
# R10 Storage mode and drive bays (Section 16 table)
# ---------------------------------------------------------------------------
def test_r10_storage_mode_and_drive_bays() -> None:
    # SSD only with HDD present -> fail
    assert _rule_map(_valid_build(storage_mode="ssd_only", with_hdd=True))["R10"][0] == "fail"
    # SSD + HDD without HDD present -> warning (never silently labelled pass)
    assert _rule_map(_valid_build(storage_mode="ssd_hdd", with_hdd=False))["R10"][0] == "warning"
    # HDD with case having 0 verified 3.5" bays -> fail
    assert _rule_map(_valid_build(storage_mode="ssd_hdd", with_hdd=True, overrides={"case": {"drive_bays_3_5": 0}}))["R10"][0] == "fail"
    # HDD with case having unknown (None) 3.5" bays -> unverified
    assert _rule_map(_valid_build(storage_mode="ssd_hdd", with_hdd=True, overrides={"case": {"drive_bays_3_5": None}}))["R10"][0] == "unverified"
    # SATA SSD with case having 0 verified 2.5" bays -> fail
    assert _rule_map(_valid_build(overrides={"ssd": {"storage_type": "sata_ssd", "drive_form": "2.5in"}, "case": {"drive_bays_2_5": 0}}))["R10"][0] == "fail"
    # SATA SSD with case having unknown (None) 2.5" bays -> unverified
    assert _rule_map(_valid_build(overrides={"ssd": {"storage_type": "sata_ssd", "drive_form": "2.5in"}, "case": {"drive_bays_2_5": None}}))["R10"][0] == "unverified"
    # M.2 NVMe needs 0 bays (passes even when both 2.5" and 3.5" bays are 0 or None!)
    assert _rule_map(_valid_build(overrides={"case": {"drive_bays_3_5": None, "drive_bays_2_5": 0}}))["R10"][0] == "pass"
    # Primary SSD < MIN_PRIMARY_SSD_GB (250) -> fail
    assert _rule_map(_valid_build(overrides={"ssd": {"capacity_gb": 128}}))["R10"][0] == "fail"
    # HDD-only (no primary SSD) -> fail
    b_no_ssd = _valid_build(storage_mode="ssd_hdd", with_hdd=True)
    parts_no_ssd = {k: v for k, v in b_no_ssd.parts.items() if k != "ssd"}
    assert _rule_map(Build(shop="shop_a", storage_mode="ssd_hdd", parts=parts_no_ssd))["R10"][0] == "fail"


# ---------------------------------------------------------------------------
# compatible_parts (Section 11.6) on real sample catalogue
# ---------------------------------------------------------------------------
def test_compatible_parts_dropdown_filtering_on_sample_catalogue() -> None:
    cat_a = data_loader.load_catalogue("shop_a", "sample")
    by_name = {p.name: p for p in cat_a}

    base_parts = {
        "cpu": by_name["SYN AMD Ryzen S5 7600"],              # AM5, 88W
        "cooler": by_name["SYN DeepCool AK-S400"],            # AM5, 220W, 155mm
        "motherboard": by_name["SYN MSI B650 GAMING PLUS-S"], # AM5, DDR5, ATX
        "ram": by_name["SYN G.Skill Flare-S 32GB (2x16GB) DDR5 6000"],
        "ssd": by_name["SYN Kingston NV-S 1TB M.2 NVMe SSD"],
        "gpu": by_name["SYN MSI GeForce SX 4060 Ventus 2X 8GB"],
        "psu": by_name["SYN Corsair RM-S 650W Gold"],
        "case": by_name["SYN NZXT H5-S Flow"],                # ATX, 365mm GPU, 165mm cooler, 1x3.5, 2x2.5
    }
    b_ssd = Build(shop="shop_a", storage_mode="ssd_only", parts=base_parts)

    # In ssd_only mode, HDD dropdown is always empty
    assert rules.compatible_parts("hdd", b_ssd, cat_a) == []

    # Cooler dropdown excludes trap coolers (missing height/power) and LGA-only low-profile cooler
    compat_coolers = {p.name for p in rules.compatible_parts("cooler", b_ssd, cat_a)}
    assert "SYN be quiet Pure Rock S2" not in compat_coolers     # height None
    assert "SYN Arctic Freezer S36" not in compat_coolers        # power None
    assert "SYN Noctua NH-SL9 Low Profile" not in compat_coolers # LGA only (fails R5)
    assert "SYN DeepCool AK-S400" in compat_coolers

    # In ssd_hdd mode, case dropdown excludes unknown 3.5" bay (Fractal) and 0-bay (Antec) and Mini-ITX-only (NR-S200)
    b_mixed = Build(
        shop="shop_a",
        storage_mode="ssd_hdd",
        parts={**base_parts, "hdd": by_name["SYN Seagate Barracuda-S 2TB 3.5in HDD"]},
    )
    compat_cases = {p.name for p in rules.compatible_parts("case", b_mixed, cat_a)}
    assert "SYN Fractal Pop-S Air" not in compat_cases           # drive_bays_3_5 is None
    assert "SYN Antec NX-S410" not in compat_cases               # drive_bays_3_5 == 0
    assert "SYN Cooler Master NR-S200 Mini" not in compat_cases  # Mini ITX only (fails R3)
    assert "SYN NZXT H5-S Flow" in compat_cases

    # Primary SSD dropdown never includes HDDs, and excludes SATA SSDs when case has 0 x 2.5" bays
    b_zero_25 = Build(
        shop="shop_a",
        storage_mode="ssd_only",
        parts={**base_parts, "case": by_name["SYN DeepCool CH-S560"]},  # drive_bays_2_5 == 0
    )
    compat_ssds = rules.compatible_parts("ssd", b_zero_25, cat_a)
    assert compat_ssds and all(p.specs["storage_type"] == "m2_nvme" for p in compat_ssds)


# ---------------------------------------------------------------------------
# Power estimation (Section 10)
# ---------------------------------------------------------------------------
def test_power_estimate_base_allowance_and_hdd_extra() -> None:
    b_no_gpu = _valid_build(with_gpu=False, storage_mode="ssd_only", with_hdd=False)
    # 100 (CPU) + 0 (GPU) + 50 (BASE_SYSTEM_W) = 150 W
    assert power.estimate_peak_w(b_no_gpu) == 100 + config.BASE_SYSTEM_W == 150

    b_gpu = _valid_build(with_gpu=True, storage_mode="ssd_only", with_hdd=False)
    # 100 + 200 + 50 = 350 W
    assert power.estimate_peak_w(b_gpu) == 350

    b_gpu_hdd = _valid_build(with_gpu=True, storage_mode="ssd_hdd", with_hdd=True)
    # 100 + 200 + 50 + 10 = 360 W
    assert power.estimate_peak_w(b_gpu_hdd) == 350 + config.HDD_EXTRA_W == 360

    with pytest.raises(ValueError, match="processor_power_w"):
        power.estimate_peak_w(_valid_build(overrides={"cpu": {"processor_power_w": None}}))
    with pytest.raises(ValueError, match="board_power_w"):
        power.estimate_peak_w(_valid_build(overrides={"gpu": {"board_power_w": None}}))


def test_psu_load_bands_and_recommended_psu_w() -> None:
    # Peak = 350 W
    # Green (< 60%): 350 / 650 = 53.85%
    pct, band = power.psu_load(_valid_build(overrides={"psu": {"rated_wattage_w": 650}}))
    assert pct == pytest.approx(53.85, abs=0.01) and band == "green"

    # Amber (60..80%): 350 / 500 = 70.0%
    pct, band = power.psu_load(_valid_build(overrides={"psu": {"rated_wattage_w": 500}}))
    assert pct == pytest.approx(70.0) and band == "amber"

    # Red (> 80..100%): 350 / 400 = 87.5%
    pct, band = power.psu_load(_valid_build(overrides={"psu": {"rated_wattage_w": 400}}))
    assert pct == pytest.approx(87.5) and band == "red"

    # Fail (> 100%): 350 / 300 = 116.67%
    pct, band = power.psu_load(_valid_build(overrides={"psu": {"rated_wattage_w": 300}}))
    assert pct > 100.0 and band == "fail"

    # Recommended PSU = smallest standard size >= 1.3 * peak
    # 350 * 1.3 = 455 W -> next standard size = 550 W
    assert power.recommended_psu_w(_valid_build()) == 550
    # 150 * 1.3 = 195 W -> smallest standard size = 450 W
    assert power.recommended_psu_w(_valid_build(with_gpu=False)) == 450
    # 250 (CPU) + 575 (GPU) + 50 + 10 = 885 W -> 885 * 1.3 = 1150.5 W -> 1200 W
    b_heavy = _valid_build(
        storage_mode="ssd_hdd",
        with_hdd=True,
        overrides={"cpu": {"processor_power_w": 250}, "gpu": {"board_power_w": 575}},
    )
    assert power.estimate_peak_w(b_heavy) == 885
    assert power.recommended_psu_w(b_heavy) == 1200
