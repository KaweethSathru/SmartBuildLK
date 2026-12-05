"""Unit and live-catalogue integration tests for derived case_class and Rule R13 (Chassis balance)."""
from __future__ import annotations

import inspect

from src import config, data_loader, explain, matching, optimizer, recommender, rules, scoring
from src.models import Build, Metric, Part, Request


def _make_part(
    slot: str,
    specs: dict,
    *,
    name: str = "Test Part",
    shop: str = "shop_a",
    price: int = 20000,
    metrics: dict | None = None,
    part_id: str | None = None,
) -> Part:
    return Part(
        part_id=part_id or f"{shop}:{slot}:9201",
        slot=slot,          # type: ignore[arg-type]
        shop=shop,          # type: ignore[arg-type]
        name=name,
        brand="Test",
        price_lkr=price,
        price_date="2026-11-14",
        specs=specs,
        metrics=metrics or {},
    )


def _base_build(cpu: Part, case: Part, gpu: Part | None = None, mobo: Part | None = None, shop: str = "shop_a") -> Build:
    sock = cpu.specs["socket"]
    mb = mobo or _make_part(
        "motherboard",
        {"socket": sock, "chipset": "B650", "board_class": 2, "memory_type": "DDR5", "form_factor": "Micro ATX"},
        shop=shop,
    )
    parts: dict[str, Part] = {
        "cpu": cpu,
        "cooler": _make_part("cooler", {"supported_sockets": (sock,), "supported_power_w": 240, "cooler_height_mm": 152.0}, shop=shop),
        "motherboard": mb,
        "ram": _make_part("ram", {"ddr_generation": mb.specs["memory_type"], "capacity_gb": 16}, shop=shop),
        "ssd": _make_part("ssd", {"capacity_gb": 1000, "storage_type": "m2_nvme", "drive_form": "m2"}, shop=shop),
        "psu": _make_part("psu", {"rated_wattage_w": 750}, shop=shop),
        "case": case,
    }
    if gpu is not None:
        parts["gpu"] = gpu
    return Build(shop=shop, storage_mode="ssd_only", parts=parts)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 1. derive_case_class: strictly physical specs, zero price/brand leakage
# ---------------------------------------------------------------------------
def test_derive_case_class_physical_only_and_real_sample_coverage() -> None:
    # Signature check: derive_case_class accepts ONLY physical dimension specs (never price or brand)
    sig_params = list(inspect.signature(matching.derive_case_class).parameters)
    assert sig_params == ["supported_form_factors", "max_gpu_length_mm", "max_cooler_height_mm"]

    # Boundary & missing-value checks (unknown -> None, never 0)
    assert matching.derive_case_class("EATX;ATX;Micro ATX;Mini ITX", 390, 175) == 3
    assert matching.derive_case_class("EATX;ATX;Micro ATX;Mini ITX", 420, 170) == 2   # cooler < 175 -> Class 2
    assert matching.derive_case_class("EATX;ATX;Micro ATX;Mini ITX", 389, 180) == 2   # gpu < 390 -> Class 2
    assert matching.derive_case_class("ATX;Micro ATX;Mini ITX", 450, 190) == 2        # no EATX -> Class 2
    assert matching.derive_case_class("ATX;Micro ATX;Mini ITX", 360, 160) == 2
    assert matching.derive_case_class("ATX;Micro ATX;Mini ITX", 359, 170) == 1        # gpu < 360 -> Class 1
    assert matching.derive_case_class("ATX;Micro ATX;Mini ITX", 400, 159) == 1        # cooler < 160 -> Class 1
    assert matching.derive_case_class("Micro ATX;Mini ITX", 400, 180) == 1            # no ATX -> Class 1
    assert matching.derive_case_class(None, 400, 170) is None
    assert matching.derive_case_class("ATX;Micro ATX", None, 170) is None
    assert matching.derive_case_class("ATX;Micro ATX", 400, None) is None

    # All 37 unique real cases and 11 unique sample cases have verified non-None case_class matching derive_case_class
    real_a = [p for p in data_loader.load_catalogue("shop_a", "real") if p.slot == "case"]
    real_b = [p for p in data_loader.load_catalogue("shop_b", "real") if p.slot == "case"]
    real_unique = {p.name: p for p in real_a + real_b}
    assert len(real_unique) == 37
    real_counts = {1: 0, 2: 0, 3: 0}
    for p in real_unique.values():
        derived = matching.derive_case_class(
            p.specs["supported_form_factors"],
            p.specs["max_gpu_length_mm"],
            p.specs["max_cooler_height_mm"],
        )
        assert p.specs["case_class"] == derived
        assert derived in (1, 2, 3)
        real_counts[derived] += 1
    assert real_counts == {1: 12, 2: 18, 3: 7}

    samp_a = [p for p in data_loader.load_catalogue("shop_a", "sample") if p.slot == "case"]
    samp_b = [p for p in data_loader.load_catalogue("shop_b", "sample") if p.slot == "case"]
    samp_unique = {p.name: p for p in samp_a + samp_b}
    assert len(samp_unique) == 11
    samp_counts = {1: 0, 2: 0, 3: 0}
    for p in samp_unique.values():
        derived = matching.derive_case_class(
            p.specs["supported_form_factors"],
            p.specs["max_gpu_length_mm"],
            p.specs["max_cooler_height_mm"],
        )
        assert p.specs["case_class"] == derived
        assert derived in (1, 2, 3)
        samp_counts[derived] += 1
    assert samp_counts == {1: 4, 2: 5, 3: 2}
    # Both sample shops stock Class-3 cases, and Fractal Pop-S Air (drive_bays_3_5=None) still has case_class=2
    assert any(p.specs["case_class"] == 3 for p in samp_a)
    assert any(p.specs["case_class"] == 3 for p in samp_b)
    fractal = next(p for p in samp_a if "Fractal Pop-S Air" in p.name)
    assert fractal.specs["drive_bays_3_5"] is None and fractal.specs["case_class"] == 2


# ---------------------------------------------------------------------------
# 2. required_min_case_class, target_case_class, and Rule R13 outcomes
# ---------------------------------------------------------------------------
def test_r13_pass_fail_warning_unverified_and_compatible_parts() -> None:
    cpu_entry = _make_part("cpu", {"socket": "AM5", "processor_power_w": 65, "integrated_graphics": True}, name="AMD RYZEN 5 8500G", metrics={"cpu_gaming": Metric("8500G", 3800.0, "measured", 15.0, 0)})
    cpu_hi = _make_part("cpu", {"socket": "AM5", "processor_power_w": 120, "integrated_graphics": True}, name="AMD RYZEN 7 9800X3D", metrics={"cpu_gaming": Metric("9800X3D", 9800.0, "measured", 98.0, 2)})
    gpu_mid = _make_part("gpu", {"gpu_model": "RTX 5060", "board_power_w": 145, "length_mm": 220.0, "recommended_psu_w": 550}, name="RTX 5060", metrics={"gpu_gaming": Metric("RTX 5060", 6000.0, "modelled", 55.0, 1)})
    gpu_hi_pwr = _make_part("gpu", {"gpu_model": "RTX 5070", "board_power_w": 250, "length_mm": 236.0, "recommended_psu_w": 650}, name="RTX 5070", metrics={"gpu_gaming": Metric("RTX 5070", 8500.0, "modelled", 85.0, 2)})
    mb_c2 = _make_part("motherboard", {"socket": "AM5", "chipset": "B650", "board_class": 2, "memory_type": "DDR5", "form_factor": "Micro ATX"})
    mb_c3 = _make_part("motherboard", {"socket": "AM5", "chipset": "X870E", "board_class": 3, "memory_type": "DDR5", "form_factor": "ATX"})

    # Classification checks
    assert rules.required_min_case_class(cpu=cpu_entry, gpu=gpu_mid, motherboard=mb_c2) == 1
    assert rules.required_min_case_class(cpu=cpu_hi, gpu=gpu_mid, motherboard=mb_c2) == 2
    assert rules.required_min_case_class(cpu=cpu_entry, gpu=gpu_hi_pwr, motherboard=mb_c2) == 2
    assert rules.required_min_case_class(cpu=cpu_entry, gpu=gpu_mid, motherboard=mb_c3) == 2

    # target_case_class checks
    assert scoring.target_case_class(cpu_entry, gpu_mid, 200000, mb_c2) == 1
    assert scoring.target_case_class(cpu_entry, gpu_mid, 450000, mb_c2) == 2
    assert scoring.target_case_class(cpu_entry, gpu_mid, 800000, mb_c2) == 2
    assert scoring.target_case_class(cpu_hi, gpu_mid, 525000, mb_c2) == 2
    assert scoring.target_case_class(cpu_hi, gpu_mid, 700000, mb_c2) == 3

    case_c1 = _make_part(
        "case",
        {"supported_form_factors": ("Micro ATX", "Mini ITX"), "max_gpu_length_mm": 320, "max_cooler_height_mm": 165, "drive_bays_3_5": 1, "drive_bays_2_5": 2, "case_class": 1},
        name="Entry Micro Case", part_id="shop_a:case:9201",
    )
    case_c2 = _make_part(
        "case",
        {"supported_form_factors": ("ATX", "Micro ATX", "Mini ITX"), "max_gpu_length_mm": 400, "max_cooler_height_mm": 165, "drive_bays_3_5": 2, "drive_bays_2_5": 2, "case_class": 2},
        name="Mainstream Mid-Tower", part_id="shop_a:case:9202",
    )
    case_unv = _make_part(
        "case",
        {"supported_form_factors": ("ATX", "Micro ATX"), "max_gpu_length_mm": 400, "max_cooler_height_mm": 165, "drive_bays_3_5": 2, "drive_bays_2_5": 2, "case_class": None},
        name="Unverified Case", part_id="shop_a:case:9203",
    )

    # Entry build + Class-1 case -> pass
    assert {r.rule_id: r.status for r in rules.check_build(_base_build(cpu_entry, case_c1, gpu_mid, mb_c2))}["R13"] == "pass"

    # High-tier build + Class-2 case -> pass
    assert {r.rule_id: r.status for r in rules.check_build(_base_build(cpu_hi, case_c2, gpu_mid, mb_c2))}["R13"] == "pass"

    # Unverified when case_class is None (and ineligible in scoring.is_eligible)
    assert {r.rule_id: r.status for r in rules.check_build(_base_build(cpu_hi, case_unv, gpu_mid, mb_c2))}["R13"] == "unverified"
    assert scoring.is_eligible(case_unv, Request(("gaming",), "1080p", 500000)) is False

    # High-tier build + Class-1 case -> fail standalone and fail when Class-2+ exists in shop
    b_bad = _base_build(cpu_hi, case_c1, gpu_mid, mb_c2)
    assert {r.rule_id: r.status for r in rules.check_build(b_bad)}["R13"] == "fail"
    assert {r.rule_id: r.status for r in rules.check_build(b_bad, catalogue=[case_c1, case_c2])}["R13"] == "fail"

    # Shop-constrained warning ONLY when shop stocks zero eligible compatible Class-2+ cases
    r13_warn = {r.rule_id: r for r in rules.check_build(b_bad, catalogue=[case_c1])}["R13"]
    assert r13_warn.status == "warning"
    assert "no eligible compatible class 2+ case" in r13_warn.reason.lower()

    # compatible_parts filters out Class-1 when Class-2 exists, allows it with warning when none exists
    assert [p.part_id for p in rules.compatible_parts("case", b_bad, [case_c1, case_c2])] == [case_c2.part_id]
    assert [p.part_id for p in rules.compatible_parts("case", b_bad, [case_c1])] == [case_c1.part_id]


# ---------------------------------------------------------------------------
# 3. Live real-catalogue optimiser integration tests
# ---------------------------------------------------------------------------
def test_real_875k_and_1m_best_perf_select_class3_enthusiast_chassis() -> None:
    """LKR 875,000 and LKR 1,000,000 Best Performance builds must pick a Class-3 enthusiast case (GT501+)."""
    cats = {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }
    for budget in (875000, 1000000):
        req = Request(uses=("gaming",), resolution="1440p", budget_lkr=budget, style="best_performance")
        rec = recommender.recommend(req, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
        assert rec.chosen_shop is not None
        build = rec.results_by_shop[rec.chosen_shop].build
        assert build is not None
        case = build.parts["case"]
        assert case.specs["case_class"] == 3, f"Expected class-3 case at LKR {budget:,}, got {case.name}"
        assert "EATX" in case.specs["supported_form_factors"]
        assert int(case.specs["max_cooler_height_mm"]) >= config.CASE_CLASS_3_MIN_COOLER_MM
        assert all(r.status in ("pass", "warning") for r in rec.rules_by_shop[rec.chosen_shop])
        # Determinism check
        rec2 = recommender.recommend(req, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
        assert rec2.chosen_shop == rec.chosen_shop
        assert {s: p.part_id for s, p in rec2.results_by_shop[rec2.chosen_shop].build.parts.items()} == {  # type: ignore[union-attr]
            s: p.part_id for s, p in build.parts.items()
        }


def test_real_525k_7600x3d_selects_class2_mid_tower() -> None:
    """LKR 525,000 Best Performance with 7600X3D must pick a Class-2 mid-tower (never a Class-1 micro-tower)."""
    cat_b = data_loader.load_catalogue("shop_b", "real")
    cpu_7600x3d = next(p for p in cat_b if p.slot == "cpu" and "7600X3D" in p.name)
    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=525000, style="best_performance")

    res = optimizer.solve(req, cat_b, locks={"cpu": cpu_7600x3d}, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res.status == "optimal" and res.build is not None
    case = res.build.parts["case"]
    assert int(case.specs["case_class"]) >= 2
    assert "ATX" in case.specs["supported_form_factors"]
    rule_map = {r.rule_id: r.status for r in rules.check_build(res.build, catalogue=cat_b)}
    assert rule_map["R13"] == "pass"


def test_real_budget_office_uses_class1_and_best_value_never_overpays() -> None:
    """LKR 180k Office / best_value uses affordable Class-1 case; LKR 875k best_value stops at Class-2 R13 floor."""
    cats = {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }
    req_off = Request(uses=("office",), resolution=None, budget_lkr=180000, style="best_value")
    rec_off = recommender.recommend(req_off, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec_off.chosen_shop is not None
    b_off = rec_off.results_by_shop[rec_off.chosen_shop].build
    assert b_off is not None
    assert b_off.parts["case"].specs["case_class"] == 1
    assert b_off.total_price() <= 180000

    req_bv = Request(uses=("gaming",), resolution="1440p", budget_lkr=875000, style="best_value")
    rec_bv = recommender.recommend(req_bv, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec_bv.chosen_shop is not None
    b_bv = rec_bv.results_by_shop[rec_bv.chosen_shop].build
    assert b_bv is not None
    assert b_bv.parts["case"].specs["case_class"] == 2
    note = explain.chassis_balance_note(b_bv, req_bv)
    assert "Best Value" in note and "class 2" in note.lower()


def test_shop_constrained_r13_fallback_in_optimizer_and_explain() -> None:
    """When a shop stocks ONLY Class-1 cases, optimiser still solves and surfaces an explicit R13 warning."""
    cat_b = data_loader.load_catalogue("shop_b", "real")
    c1_only_cat = [p for p in cat_b if p.slot != "case" or p.specs.get("case_class") == 1]
    cpu_7600x3d = next(p for p in c1_only_cat if p.slot == "cpu" and "7600X3D" in p.name)
    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=525000, style="best_performance")

    res = optimizer.solve(req, c1_only_cat, locks={"cpu": cpu_7600x3d}, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res.status == "optimal" and res.build is not None
    assert res.build.parts["case"].specs["case_class"] == 1

    rule_map = {r.rule_id: r for r in rules.check_build(res.build, catalogue=c1_only_cat)}
    assert rule_map["R13"].status == "warning"
    note = explain.chassis_balance_note(res.build, req, r13_result=rule_map["R13"])
    assert "warning" in note.lower() and "class 2+" in note.lower()
