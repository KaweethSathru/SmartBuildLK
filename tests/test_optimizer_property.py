"""Property test harness (60 generated requests x 2 shops = 120 solves, ZERO violations)
and deliberately invalid hand-made build harness for R1-R10 (Section 22.8).
"""
from __future__ import annotations

import random

import pytest

from src import config, data_loader, optimizer, rules
from src.models import Build, Part, Request


def _generate_60_requests(cat_a: list[Part], cat_b: list[Part]) -> list[Request]:
    """Generate 60 diverse requests from RANDOM_SEED across all uses, budgets, modes, styles, brands."""
    rng = random.Random(config.RANDOM_SEED)
    use_sets: list[tuple[tuple[str, ...], str | None]] = [
        (("gaming",), "1080p"),
        (("gaming",), "1440p"),
        (("gaming",), "4K"),
        (("video_editing",), None),
        (("programming",), None),
        (("office",), None),
        (("education",), None),
        (("general",), None),
        (("gaming", "video_editing"), "1080p"),
        (("programming", "office"), None),
    ]
    modes = ("ssd_only", "ssd_hdd")
    styles = ("best_performance", "best_value", "upgrade_friendly")
    budget_mults = (1.0, 1.5, 2.5)
    cpu_brands = ("any", "any", "intel", "amd")
    gpu_brands = ("any", "any", "nvidia", "amd")

    # 10 use_sets x 2 storage_modes x 3 budget multipliers = 60 requests
    requests: list[Request] = []
    for uses, res in use_sets:
        for mode in modes:
            # Find the higher minimum feasible price across both shops (so 1.0x is feasible in both shops)
            probe = Request(uses=uses, resolution=res, budget_lkr=config.BUDGET_MAX_LKR, storage_mode=mode)  # type: ignore[arg-type]
            min_a = optimizer.min_feasible_price(probe, cat_a, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
            min_b = optimizer.min_feasible_price(probe, cat_b, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
            assert min_a is not None and min_b is not None, f"Probe infeasible for {uses}/{mode}"
            base_min = max(min_a, min_b)

            for mult in budget_mults:
                style = styles[len(requests) % len(styles)]
                cpu_b = rng.choice(cpu_brands)
                gpu_b = rng.choice(gpu_brands) if ("gaming" in uses or "video_editing" in uses) else "any"
                budget = int(round(base_min * mult))
                requests.append(
                    Request(
                        uses=uses,
                        resolution=res,            # type: ignore[arg-type]
                        budget_lkr=budget,
                        cpu_brand=cpu_b,           # type: ignore[arg-type]
                        gpu_brand=gpu_b,           # type: ignore[arg-type]
                        storage_mode=mode,         # type: ignore[arg-type]
                        style=style,               # type: ignore[arg-type]
                    )
                )
    assert len(requests) == 60
    return requests


def test_property_60_requests_both_shops_zero_violations() -> None:
    """Section 22.8 zero-violations harness: 60 requests x 2 sample shops = 120 CP-SAT solves."""
    cat_a = data_loader.load_catalogue("shop_a", "sample")
    cat_b = data_loader.load_catalogue("shop_b", "sample")
    requests = _generate_60_requests(cat_a, cat_b)

    total_solves = 0
    rule_violations = 0
    budget_violations = 0
    storage_violations = 0
    shop_violations = 0

    for req_idx, req in enumerate(requests):
        for shop, cat in (("shop_a", cat_a), ("shop_b", cat_b)):
            res = optimizer.solve(
                req,
                cat,
                max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
            )
            total_solves += 1
            assert res.status == "optimal", f"req #{req_idx} ({req}) on {shop}: status={res.status}, blocking={res.blocking}"
            assert res.build is not None and res.suitability is not None

            build = res.build
            # 1. Zero rule violations (no fail, no unverified)
            checks = rules.check_build(build)
            bad = [r for r in checks if r.status in ("fail", "unverified")]
            if bad:
                rule_violations += len(bad)

            # 2. Zero budget violations
            if build.total_price() > req.budget_lkr:
                budget_violations += 1

            # 3. Zero storage-mode violations
            has_hdd = "hdd" in build.parts
            if build.storage_mode != req.storage_mode or has_hdd != (req.storage_mode == "ssd_hdd"):
                storage_violations += 1

            # 4. Zero mixed-shop violations
            if build.shop != shop or any(p.shop != shop for p in build.parts.values()):
                shop_violations += 1

    print(
        f"[Property Harness] solves={total_solves} (60 reqs x 2 shops) | "
        f"rule_violations={rule_violations} | budget_violations={budget_violations} | "
        f"storage_violations={storage_violations} | shop_violations={shop_violations}"
    )
    assert total_solves == 120
    assert rule_violations == 0
    assert budget_violations == 0
    assert storage_violations == 0
    assert shop_violations == 0


def test_invalid_handmade_builds_caught_by_each_rule_r1_to_r10() -> None:
    """Section 22.8 second harness: each rule R1-R10 catches its own deliberately injected fault."""
    cat_a = data_loader.load_catalogue("shop_a", "sample")
    by_name = {p.name: p for p in cat_a}

    good_parts = {
        "cpu": by_name["SYN AMD Ryzen S5 7600"],                    # AM5, 88W, iGPU=True
        "cooler": by_name["SYN DeepCool AK-S400"],                  # AM5, 220W, 155mm
        "motherboard": by_name["SYN MSI B650 GAMING PLUS-S"],       # AM5, DDR5, ATX
        "ram": by_name["SYN G.Skill Flare-S 32GB (2x16GB) DDR5 6000"],
        "ssd": by_name["SYN Kingston NV-S 1TB M.2 NVMe SSD"],
        "gpu": by_name["SYN MSI GeForce SX 4060 Ventus 2X 8GB"],    # 199mm, 115W, rec 550W
        "psu": by_name["SYN Corsair RM-S 650W Gold"],
        "case": by_name["SYN NZXT H5-S Flow"],                      # ATX, 365mm GPU, 165mm cooler, 1x3.5, 2x2.5
    }

    faults: list[tuple[str, Build]] = [
        ("R1", Build("shop_a", "ssd_only", {**good_parts, "motherboard": by_name["SYN MSI B550 TOMAHAWK-S"]})),
        ("R2", Build("shop_a", "ssd_only", {**good_parts, "ram": by_name["SYN Kingston Fury-S 8GB DDR4 3200"]})),
        ("R3", Build("shop_a", "ssd_only", {**good_parts, "case": by_name["SYN Cooler Master NR-S200 Mini"]})),
        ("R4", Build("shop_a", "ssd_only", {**good_parts, "gpu": by_name["SYN ASUS GeForce SX 5080 TUF Gaming 16GB"], "case": by_name["SYN Cooler Master NR-S200 Mini"]})),
        ("R5", Build("shop_a", "ssd_only", {**good_parts, "cooler": by_name["SYN Noctua NH-SL9 Low Profile"]})),
        ("R6", Build("shop_a", "ssd_only", {**good_parts, "cooler": by_name["SYN Cooler Master Hyper S212"], "case": by_name["SYN Cooler Master NR-S200 Mini"]})),
        ("R7", Build("shop_a", "ssd_only", {**good_parts, "cpu": by_name["SYN Intel Core S9 14900K"], "cooler": by_name["SYN DeepCool AK-S200 Basic"]})),
        ("R8", Build("shop_a", "ssd_only", {k: v for k, v in {**good_parts, "cpu": by_name["SYN AMD Ryzen S5 7500F"]}.items() if k != "gpu"})),
        ("R9", Build("shop_a", "ssd_only", {**good_parts, "gpu": by_name["SYN MSI GeForce SX 5090 Suprim 32GB"], "psu": by_name["SYN Antec Atom-S 450W"]})),
        ("R10", Build("shop_a", "ssd_only", {**good_parts, "hdd": by_name["SYN Seagate Barracuda-S 2TB 3.5in HDD"]})),
        ("R11", Build("shop_a", "ssd_only", {**good_parts, "motherboard": by_name["SYN ASUS PRIME A620M-S"]})),
        ("R12", Build("shop_a", "ssd_only", {**good_parts, "cpu": by_name["SYN AMD Ryzen S7 7800X3D"], "cooler": by_name["SYN ID-Cooling SE-S214"]})),
        ("R13", Build("shop_a", "ssd_only", {**good_parts, "cpu": by_name["SYN AMD Ryzen S7 7800X3D"], "case": by_name["SYN Antec NX-S410"]})),
    ]

    for expected_rule, bad_build in faults:
        res_map = {r.rule_id: r.status for r in rules.check_build(bad_build)}
        assert res_map[expected_rule] == "fail", f"Expected {expected_rule} to fail, got {res_map[expected_rule]}"
