"""Unit and live-catalogue integration tests for motherboard board_class and Rule R11 (Platform balance)."""
from __future__ import annotations

import pytest

from src import config, data_loader, explain, matching, optimizer, recommender, rules, scoring
from src.models import Build, Metric, Part, Request, RuleResult


def _make_part(
    slot: str,
    specs: dict,
    *,
    name: str = "Test Part",
    shop: str = "shop_a",
    price: int = 30000,
    metrics: dict | None = None,
    part_id: str | None = None,
) -> Part:
    return Part(
        part_id=part_id or f"{shop}:{slot}:9001",
        slot=slot,          # type: ignore[arg-type]
        shop=shop,          # type: ignore[arg-type]
        name=name,
        brand="Test",
        price_lkr=price,
        price_date="2026-11-14",
        specs=specs,
        metrics=metrics or {},
    )


def _base_build(cpu: Part, mobo: Part, shop: str = "shop_a") -> Build:
    sock = cpu.specs["socket"]
    ddr = mobo.specs.get("memory_type") or "DDR5"
    ff = mobo.specs.get("form_factor") or "ATX"
    return Build(
        shop=shop,  # type: ignore[arg-type]
        storage_mode="ssd_only",
        parts={
            "cpu": cpu,
            "cooler": _make_part("cooler", {"supported_sockets": (sock,), "supported_power_w": 220, "cooler_height_mm": 155.0}, shop=shop),
            "motherboard": mobo,
            "ram": _make_part("ram", {"ddr_generation": ddr, "capacity_gb": 16}, shop=shop),
            "ssd": _make_part("ssd", {"capacity_gb": 1000, "storage_type": "m2_nvme", "drive_form": "m2"}, shop=shop),
            "gpu": _make_part("gpu", {"gpu_model": "RTX 5060", "board_power_w": 145, "length_mm": 220.0, "recommended_psu_w": 550}, shop=shop),
            "psu": _make_part("psu", {"rated_wattage_w": 650}, shop=shop),
            "case": _make_part(
                "case",
                {"supported_form_factors": (ff, "ATX", "Micro ATX"), "max_gpu_length_mm": 380, "max_cooler_height_mm": 170, "drive_bays_3_5": 2, "drive_bays_2_5": 2, "case_class": 2},
                shop=shop,
            ),
        },
    )


# ---------------------------------------------------------------------------
# 1. Chipset -> board_class derived table & eligibility
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("socket, chipset, expected_class", [
    ("AM5", "A620", 1),
    ("AM5", "A620A", 1),
    ("AM5", "B650", 2),
    ("AM5", "B650E", 2),
    ("AM5", "B840", 2),
    ("AM5", "B850", 2),
    ("AM5", "X670", 3),
    ("AM5", "X670E", 3),
    ("AM5", "X870", 3),
    ("AM5", "X870E", 3),
    ("AM4", "A320", 1),
    ("AM4", "A520", 1),
    ("AM4", "B450", 2),
    ("AM4", "B550", 2),
    ("AM4", "X570", 3),
    ("LGA1851", "H810", 1),
    ("LGA1851", "B860", 2),
    ("LGA1851", "Z890", 3),
    ("LGA1700", "H610", 1),
    ("LGA1700", "B660", 2),
    ("LGA1700", "B760", 2),
    ("LGA1700", "Z690", 3),
    ("LGA1700", "Z790", 3),
    ("LGA1200", "H410", 1),
    ("LGA1200", "H510", 1),
    ("LGA1200", "B460", 2),
    ("LGA1200", "B560", 2),
    ("LGA1200", "Z490", 3),
    ("LGA1200", "Z590", 3),
    ("AM5", "UNKNOWN999", None),
    (None, "B650", None),
])
def test_chipset_board_class_lookup_table(socket, chipset, expected_class) -> None:
    bc, url = matching.lookup_board_class(socket, chipset)
    assert bc == expected_class
    if expected_class is not None:
        assert url is not None and url.startswith("https://")
    else:
        assert url is None


def test_unknown_board_class_excluded_from_eligibility() -> None:
    mb_unknown = _make_part(
        "motherboard",
        {"socket": "AM5", "chipset": None, "board_class": None, "memory_type": "DDR5", "form_factor": "ATX"},
    )
    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=500000)
    assert scoring.is_eligible(mb_unknown, req) is False


# ---------------------------------------------------------------------------
# 2. Rule R11: pass, fail, shop-constrained warning, unverified, compatible_parts
# ---------------------------------------------------------------------------
def test_r11_pass_fail_warning_and_unverified() -> None:
    # Entry CPU (<=65W, tier 0, no X/K/X3D) -> required_min_board_class = 1
    cpu_entry = _make_part(
        "cpu",
        {"socket": "AM4", "processor_power_w": 65, "integrated_graphics": True, "boxed_cooler_included": True},
        name="AMD RYZEN 5 5600G",
        metrics={"cpu_gaming": Metric("5600G", 3500.0, "measured", 10.0, 0)},
    )
    mb_a520 = _make_part(
        "motherboard",
        {"socket": "AM4", "chipset": "A520", "board_class": 1, "memory_type": "DDR4", "form_factor": "Micro ATX"},
        name="ASUS PRIME A520M-K",
        part_id="shop_a:motherboard:9001",
    )
    assert rules.required_min_board_class(cpu_entry) == 1
    r11_entry = {r.rule_id: r for r in rules.check_build(_base_build(cpu_entry, mb_a520))}["R11"]
    assert r11_entry.status == "pass"

    # Mid/High X3D CPU -> required_min_board_class = 2
    cpu_x3d = _make_part(
        "cpu",
        {"socket": "AM5", "processor_power_w": 65, "integrated_graphics": True, "boxed_cooler_included": False},
        name="AMD RYZEN 5 7600X3D",
        metrics={"cpu_gaming": Metric("7600X3D", 8500.0, "measured", 85.0, 2)},
    )
    mb_a620a = _make_part(
        "motherboard",
        {"socket": "AM5", "chipset": "A620A", "board_class": 1, "memory_type": "DDR5", "form_factor": "Micro ATX"},
        name="ASROCK A620AM-HVS DDR5",
        part_id="shop_a:motherboard:9002",
    )
    mb_b650 = _make_part(
        "motherboard",
        {"socket": "AM5", "chipset": "B650", "board_class": 2, "memory_type": "DDR5", "form_factor": "Micro ATX"},
        name="MSI PRO B650M-P",
        part_id="shop_a:motherboard:9003",
    )
    mb_unverified = _make_part(
        "motherboard",
        {"socket": "AM5", "chipset": None, "board_class": None, "memory_type": "DDR5", "form_factor": "ATX"},
        name="UNKNOWN AM5 BOARD",
        part_id="shop_a:motherboard:9004",
    )

    assert rules.required_min_board_class(cpu_x3d) == 2
    assert scoring.target_board_class(cpu_x3d, 525000) == 2
    assert scoring.target_board_class(cpu_x3d, 700000) == 3

    # pass with class 2
    assert {r.rule_id: r for r in rules.check_build(_base_build(cpu_x3d, mb_b650))}["R11"].status == "pass"

    # unverified when board_class is None
    assert {r.rule_id: r for r in rules.check_build(_base_build(cpu_x3d, mb_unverified))}["R11"].status == "unverified"

    # fail standalone (catalogue=None)
    b_bad = _base_build(cpu_x3d, mb_a620a)
    assert {r.rule_id: r for r in rules.check_build(b_bad)}["R11"].status == "fail"

    # fail when shop catalogue DOES stock a class-2 AM5 board
    assert {r.rule_id: r for r in rules.check_build(b_bad, catalogue=[mb_a620a, mb_b650])}["R11"].status == "fail"

    # warning (shop-constrained fallback) when shop catalogue has ONLY class-1 AM5 boards
    r11_warn = {r.rule_id: r for r in rules.check_build(b_bad, catalogue=[mb_a620a])}["R11"]
    assert r11_warn.status == "warning"
    assert "no eligible class 2+" in r11_warn.reason.lower()

    # compatible_parts excludes class-1 board when class-2 exists, but allows it (with warning) when no class-2 exists
    compat_with_b650 = rules.compatible_parts("motherboard", b_bad, [mb_a620a, mb_b650])
    assert [p.part_id for p in compat_with_b650] == [mb_b650.part_id]
    compat_only_a620 = rules.compatible_parts("motherboard", b_bad, [mb_a620a])
    assert [p.part_id for p in compat_only_a620] == [mb_a620a.part_id]


# ---------------------------------------------------------------------------
# 3. Live real-catalogue optimiser integration tests
# ---------------------------------------------------------------------------
def test_real_7600x3d_at_525k_never_picks_class_1_board() -> None:
    """LKR 525,000 Best Performance with AMD RYZEN 5 7600X3D must pick class >= 2 (not A620A)."""
    cat_b = data_loader.load_catalogue("shop_b", "real")
    cpu_7600x3d = next(p for p in cat_b if p.slot == "cpu" and "7600X3D" in p.name)
    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=525000, style="best_performance")

    res = optimizer.solve(req, cat_b, locks={"cpu": cpu_7600x3d}, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res.status == "optimal" and res.build is not None
    assert res.build.parts["cpu"].part_id == cpu_7600x3d.part_id
    mb = res.build.parts["motherboard"]
    assert mb.specs["board_class"] >= 2, f"Expected class >= 2 for 7600X3D at 525k, got {mb.name} (class {mb.specs['board_class']})"
    assert {r.rule_id: r.status for r in rules.check_build(res.build, catalogue=cat_b)}["R11"] == "pass"

    # Also verify determinism on real data
    res2 = optimizer.solve(req, cat_b, locks={"cpu": cpu_7600x3d}, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res2.build is not None
    assert {s: p.part_id for s, p in res.build.parts.items()} == {s: p.part_id for s, p in res2.build.parts.items()}


def test_real_700k_plus_high_tier_cpu_prefers_class_3_board() -> None:
    """LKR 700,000+ Best Performance with High-tier CPU upgrades to class-3 motherboard when budget permits."""
    cats = {s: data_loader.load_catalogue(s, "real") for s in config.SHOP_IDS}
    req = Request(uses=("gaming",), resolution="1440p", budget_lkr=875000, style="best_performance")
    rec = recommender.recommend(req, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec.chosen_shop is not None
    build = rec.results_by_shop[rec.chosen_shop].build
    assert build is not None
    cpu = build.parts["cpu"]
    mb = build.parts["motherboard"]
    assert scoring.is_high_tier_cpu(cpu)
    assert mb.specs["board_class"] == 3, f"Expected class 3 for High-tier {cpu.name} at 875k, got {mb.name} (class {mb.specs['board_class']})"

    # Platform balance note appears cleanly in explanations
    lines = explain.explain(rec)
    assert any("Platform balance:" in ln and "class 3" in ln for ln in lines)


def test_real_best_value_uses_class_1_for_class_1_cpu_and_does_not_overpay() -> None:
    """best_value returns class-1 board for class-1 CPU and does not overpay above R11 minimum on high budgets."""
    cats = {s: data_loader.load_catalogue(s, "real") for s in config.SHOP_IDS}

    # 1. Class-1 CPU (Ryzen 5 5600G, 65W, tier 0) in best_value picks class-1 A520 board
    cat_a = cats["shop_a"]
    cpu_5600g = next(p for p in cat_a if p.slot == "cpu" and "5600G" in p.name)
    assert rules.required_min_board_class(cpu_5600g) == 1
    req_low = Request(uses=("office",), resolution=None, budget_lkr=180000, style="best_value")
    res_low = optimizer.solve(req_low, cat_a, locks={"cpu": cpu_5600g}, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res_low.status == "optimal" and res_low.build is not None
    assert res_low.build.parts["motherboard"].specs["board_class"] == 1

    # 2. High-budget Gaming best_value stays at class-2 (R11 min) instead of overpaying for class-3 X870E
    req_hi_bv = Request(uses=("gaming",), resolution="1440p", budget_lkr=875000, style="best_value")
    rec_bv = recommender.recommend(req_hi_bv, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec_bv.chosen_shop is not None
    b_bv = rec_bv.results_by_shop[rec_bv.chosen_shop].build
    assert b_bv is not None
    assert b_bv.parts["motherboard"].specs["board_class"] == 2
    lines = explain.explain(rec_bv)
    assert any("Best Value" in ln and "class 2" in ln for ln in lines)


def test_shop_constrained_r11_fallback_in_optimizer_and_explain() -> None:
    """If a shop stocks ONLY class-1 boards for a CPU's socket, optimizer relaxes R11 and emits explicit warning."""
    cat_b = data_loader.load_catalogue("shop_b", "real")
    cpu_7600x3d = next(p for p in cat_b if p.slot == "cpu" and "7600X3D" in p.name)
    # Remove all AM5 class-2/class-3 motherboards from shop_b copy
    only_a620_cat = [
        p for p in cat_b
        if not (p.slot == "motherboard" and p.specs.get("socket") == "AM5" and int(p.specs.get("board_class") or 0) >= 2)
    ]
    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=525000, style="best_performance")
    res = optimizer.solve(req, only_a620_cat, locks={"cpu": cpu_7600x3d}, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res.status == "optimal" and res.build is not None
    assert res.build.parts["motherboard"].specs["board_class"] == 1
    r11 = {r.rule_id: r for r in rules.check_build(res.build, catalogue=only_a620_cat)}["R11"]
    assert r11.status == "warning"
    note = explain.platform_balance_note(res.build, req, r11_result=r11)
    assert "warning" in note.lower() and "fallback" in note.lower()
