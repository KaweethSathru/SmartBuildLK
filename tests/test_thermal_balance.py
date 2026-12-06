"""Unit and live-catalogue integration tests for Rule R12 (Thermal balance) and cooler capacity objective."""
from __future__ import annotations

from src import config, data_loader, explain, optimizer, recommender, rules
from src.models import Build, Metric, Part, Request


def _make_part(
    slot: str,
    specs: dict,
    *,
    name: str = "Test Part",
    shop: str = "shop_a",
    price: int = 12000,
    metrics: dict | None = None,
    part_id: str | None = None,
) -> Part:
    return Part(
        part_id=part_id or f"{shop}:{slot}:9101",
        slot=slot,          # type: ignore[arg-type]
        shop=shop,          # type: ignore[arg-type]
        name=name,
        brand="Test",
        price_lkr=price,
        price_date="2026-11-14",
        specs=specs,
        metrics=metrics or {},
    )


def _base_build(cpu: Part, cooler: Part, shop: str = "shop_a") -> Build:
    sock = cpu.specs["socket"]
    return Build(
        shop=shop,  # type: ignore[arg-type]
        storage_mode="ssd_only",
        parts={
            "cpu": cpu,
            "cooler": cooler,
            "motherboard": _make_part(
                "motherboard",
                {"socket": sock, "chipset": "B650", "board_class": 2, "memory_type": "DDR5", "form_factor": "ATX"},
                shop=shop,
            ),
            "ram": _make_part("ram", {"ddr_generation": "DDR5", "capacity_gb": 16}, shop=shop),
            "ssd": _make_part("ssd", {"capacity_gb": 1000, "storage_type": "m2_nvme", "drive_form": "m2"}, shop=shop),
            "gpu": _make_part("gpu", {"gpu_model": "RTX 5060", "board_power_w": 145, "length_mm": 220.0, "recommended_psu_w": 550}, shop=shop),
            "psu": _make_part("psu", {"rated_wattage_w": 650}, shop=shop),
            "case": _make_part(
                "case",
                {"supported_form_factors": ("ATX", "Micro ATX"), "max_gpu_length_mm": 380, "max_cooler_height_mm": 170, "drive_bays_3_5": 2, "drive_bays_2_5": 2, "case_class": 2},
                shop=shop,
            ),
        },
    )


# ---------------------------------------------------------------------------
# 1. required_min_cooler_w classification
# ---------------------------------------------------------------------------
def test_required_min_cooler_w_classification() -> None:
    cpu_entry = _make_part("cpu", {"socket": "AM4", "processor_power_w": 65}, name="AMD RYZEN 5 5600G", metrics={"cpu_gaming": Metric("5600G", 3500.0, "measured", 10.0, 0)})
    cpu_i3_12100 = _make_part("cpu", {"socket": "LGA1700", "processor_power_w": 89}, name="INTEL CORE I3 12100", metrics={"cpu_gaming": Metric("12100", 3900.0, "measured", 15.0, 0)})
    cpu_7600x3d = _make_part("cpu", {"socket": "AM5", "processor_power_w": 65}, name="AMD RYZEN 5 7600X3D", metrics={"cpu_gaming": Metric("7600X3D", 8500.0, "measured", 85.0, 2)})
    cpu_7600x = _make_part("cpu", {"socket": "AM5", "processor_power_w": 105}, name="AMD RYZEN 5 7600X", metrics={"cpu_gaming": Metric("7600X", 6500.0, "measured", 55.0, 1)})
    cpu_14400 = _make_part("cpu", {"socket": "LGA1700", "processor_power_w": 148}, name="INTEL CORE I5 14400", metrics={"cpu_gaming": Metric("14400", 6000.0, "measured", 50.0, 1)})

    assert rules.required_min_cooler_w(cpu_entry) is None
    assert rules.required_min_cooler_w(cpu_i3_12100) is None
    assert rules.required_min_cooler_w(cpu_7600x3d) == config.COOLER_HIGH_CPU_MIN_W
    assert rules.required_min_cooler_w(cpu_7600x) == config.COOLER_HIGH_CPU_MIN_W
    assert rules.required_min_cooler_w(cpu_14400) == config.COOLER_HIGH_CPU_MIN_W


# ---------------------------------------------------------------------------
# 2. Rule R12: pass, fail, shop-constrained warning, unverified, compatible_parts
# ---------------------------------------------------------------------------
def test_r12_pass_fail_warning_unverified_and_compatible_parts() -> None:
    cpu_entry = _make_part("cpu", {"socket": "AM5", "processor_power_w": 65, "integrated_graphics": True}, name="AMD RYZEN 5 8500G", metrics={"cpu_gaming": Metric("8500G", 3800.0, "measured", 15.0, 0)})
    cpu_x3d = _make_part("cpu", {"socket": "AM5", "processor_power_w": 120, "integrated_graphics": True}, name="AMD RYZEN 7 9800X3D", metrics={"cpu_gaming": Metric("9800X3D", 9800.0, "measured", 98.0, 2)})

    cool_entry = _make_part("cooler", {"supported_sockets": ("AM5", "AM4"), "supported_power_w": 200, "cooler_height_mm": 133.0}, name="GAMDIAS BOREAS E1-210 LITE", part_id="shop_a:cooler:9101")
    cool_tower = _make_part("cooler", {"supported_sockets": ("AM5", "AM4"), "supported_power_w": 240, "cooler_height_mm": 152.0}, name="Thermaltake UX400 ARGB", part_id="shop_a:cooler:9102")
    cool_unverified = _make_part("cooler", {"supported_sockets": ("AM5", "AM4"), "supported_power_w": None, "cooler_height_mm": 150.0}, name="Unknown Cooler", part_id="shop_a:cooler:9103")

    # Entry CPU passes R12 even with 200W compact cooler
    assert {r.rule_id: r.status for r in rules.check_build(_base_build(cpu_entry, cool_entry))}["R12"] == "pass"

    # High-tier X3D CPU passes with 240W tower cooler
    assert {r.rule_id: r.status for r in rules.check_build(_base_build(cpu_x3d, cool_tower))}["R12"] == "pass"

    # Unverified when cooler supported_power_w is None
    assert {r.rule_id: r.status for r in rules.check_build(_base_build(cpu_x3d, cool_unverified))}["R12"] == "unverified"

    # Fail standalone (catalogue=None) and fail when shop has >= 220W tower cooler
    b_bad = _base_build(cpu_x3d, cool_entry)
    assert {r.rule_id: r.status for r in rules.check_build(b_bad)}["R12"] == "fail"
    assert {r.rule_id: r.status for r in rules.check_build(b_bad, catalogue=[cool_entry, cool_tower])}["R12"] == "fail"

    # Shop-constrained warning ONLY when shop has zero eligible >= 220W coolers for that CPU
    r12_warn = {r.rule_id: r for r in rules.check_build(b_bad, catalogue=[cool_entry])}["R12"]
    assert r12_warn.status == "warning"
    assert "no eligible >= 220 w" in r12_warn.reason.lower()

    # compatible_parts excludes compact 200W cooler when 240W tower exists, allows it with warning when none exists
    assert [p.part_id for p in rules.compatible_parts("cooler", b_bad, [cool_entry, cool_tower])] == [cool_tower.part_id]
    assert [p.part_id for p in rules.compatible_parts("cooler", b_bad, [cool_entry])] == [cool_entry.part_id]


# ---------------------------------------------------------------------------
# 3. Live real-catalogue optimiser integration tests
# ---------------------------------------------------------------------------
def test_real_7600x3d_at_525k_never_picks_boreas_e1_210_lite() -> None:
    """LKR 525,000 Best Performance with AMD RYZEN 5 7600X3D must pick >= 220W tower cooler (not E1-210 LITE)."""
    cat_b = data_loader.load_catalogue("shop_b", "real")
    cpu_7600x3d = next(p for p in cat_b if p.slot == "cpu" and "7600X3D" in p.name)
    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=525000, style="best_performance")

    res = optimizer.solve(req, cat_b, locks={"cpu": cpu_7600x3d}, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res.status == "optimal" and res.build is not None
    cooler = res.build.parts["cooler"]
    assert "E1-210 LITE" not in cooler.name.upper()
    assert int(cooler.specs["supported_power_w"]) >= config.COOLER_HIGH_CPU_MIN_W
    assert {r.rule_id: r.status for r in rules.check_build(res.build, catalogue=cat_b)}["R12"] == "pass"

    # Determinism check
    res2 = optimizer.solve(req, cat_b, locks={"cpu": cpu_7600x3d}, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res2.build is not None
    assert {s: p.part_id for s, p in res.build.parts.items()} == {s: p.part_id for s, p in res2.build.parts.items()}


def test_real_9800x3d_at_875k_selects_high_capacity_tower_cooler() -> None:
    """LKR 875k (X3D + 32GB) and LKR 1,000k (9800X3D + 32GB) Best Performance select a 240-270W tower cooler."""
    cats = {s: data_loader.load_catalogue(s, "real") for s in config.SHOP_IDS}
    for budget, expected_cpu_token in ((875000, "X3D"), (1000000, "9800X3D")):
        req = Request(uses=("gaming",), resolution="1440p", budget_lkr=budget, style="best_performance")
        rec = recommender.recommend(req, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
        assert rec.chosen_shop is not None
        build = rec.results_by_shop[rec.chosen_shop].build
        assert build is not None
        cooler = build.parts["cooler"]
        assert expected_cpu_token in build.parts["cpu"].name
        assert int(cooler.specs["supported_power_w"]) >= 240
        assert {r.rule_id: r.status for r in rec.rules_by_shop[rec.chosen_shop]}["R12"] == "pass"

        lines = explain.explain(rec)
        assert any("Thermal balance:" in ln and "R12" in ln for ln in lines)


def test_real_best_value_entry_cpu_allows_entry_cooler_and_high_budget_does_not_overpay() -> None:
    """best_value allows entry coolers for <=65W non-X/non-K CPUs and stays at cheapest >=220W cooler on high budgets."""
    cats = {s: data_loader.load_catalogue(s, "real") for s in config.SHOP_IDS}
    cat_a = cats["shop_a"]

    for cname in ("5600G", "I3 10100"):
        cpu = next(p for p in cat_a if p.slot == "cpu" and cname in p.name)
        assert rules.required_min_cooler_w(cpu) is None
        res_low = optimizer.solve(
            Request(uses=("office",), resolution=None, budget_lkr=180000, style="best_value"),
            cat_a,
            locks={"cpu": cpu},
            max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
        )
        assert res_low.status == "optimal" and res_low.build is not None
        # Entry cooler (<= 200W, LKR 5,000-5,500) selected without overpaying
        assert int(res_low.build.parts["cooler"].specs["supported_power_w"]) <= 200
        assert res_low.build.parts["cooler"].price_lkr <= 6000

    # High-budget Gaming best_value obeys R12 (>= 220W) at lowest cost (does not pay LKR 24,500 for 270W dual-tower)
    rec_bv = recommender.recommend(
        Request(uses=("gaming",), resolution="1440p", budget_lkr=875000, style="best_value"),
        cats,
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    assert rec_bv.chosen_shop is not None
    b_bv = rec_bv.results_by_shop[rec_bv.chosen_shop].build
    assert b_bv is not None
    k_bv = b_bv.parts["cooler"]
    assert int(k_bv.specs["supported_power_w"]) >= config.COOLER_HIGH_CPU_MIN_W
    assert k_bv.price_lkr <= 12000
    assert any("Best Value" in ln and "Thermal balance:" in ln for ln in explain.explain(rec_bv))


def test_shop_constrained_r12_fallback_in_optimizer_and_explain() -> None:
    """When a shop stocks zero >=220W coolers, optimizer relaxes R12 and emits explicit R12 warning."""
    cat_b = data_loader.load_catalogue("shop_b", "real")
    cpu_7600x3d = next(p for p in cat_b if p.slot == "cpu" and "7600X3D" in p.name)
    only_small_coolers = [
        p for p in cat_b
        if not (p.slot == "cooler" and int(p.specs.get("supported_power_w") or 0) >= config.COOLER_HIGH_CPU_MIN_W)
    ]
    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=525000, style="best_performance")
    res = optimizer.solve(req, only_small_coolers, locks={"cpu": cpu_7600x3d}, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res.status == "optimal" and res.build is not None
    assert int(res.build.parts["cooler"].specs["supported_power_w"]) < config.COOLER_HIGH_CPU_MIN_W
    r12 = {r.rule_id: r for r in rules.check_build(res.build, catalogue=only_small_coolers)}["R12"]
    assert r12.status == "warning"
    note = explain.thermal_balance_note(res.build, req, r12_result=r12)
    assert "warning" in note.lower() and "fallback" in note.lower()
