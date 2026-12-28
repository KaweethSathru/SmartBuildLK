"""Property test: for the same request, a bigger budget never lowers suitability."""
from __future__ import annotations

import pytest

from src import config, data_loader, optimizer
from src.models import Request

# Just below and exactly on every budget at which a preference used to change the score
THRESHOLDS_LKR = (350_000, 400_000, 450_000, 650_000, 700_000, 1_200_000)
BUDGETS_LKR = tuple(b for t in THRESHOLDS_LKR for b in (t - 1, t))

SCENARIOS = [
    (("gaming",), "1080p", "ssd_only"),
    (("gaming",), "1440p", "ssd_only"),
    (("gaming",), "4K", "ssd_only"),
    (("gaming",), "1440p", "ssd_hdd"),
    (("video_editing",), None, "ssd_only"),
    (("programming",), None, "ssd_only"),
    (("office",), None, "ssd_only"),
    (("education",), None, "ssd_only"),
    (("general",), None, "ssd_only"),
]


@pytest.mark.parametrize("uses,resolution,storage_mode", SCENARIOS, ids=lambda v: "+".join(v) if isinstance(v, tuple) else str(v))
def test_bigger_budget_never_lowers_suitability(uses, resolution, storage_mode) -> None:
    for shop in config.SHOP_IDS:
        cat = data_loader.load_catalogue(shop, "real")
        for style in ("best_performance", "best_value"):
            previous, solved = -1.0, 0
            for budget in BUDGETS_LKR:
                req = Request(uses, resolution, budget, storage_mode=storage_mode, style=style)
                res = optimizer.solve(req, cat, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
                if res.build is None:
                    assert solved == 0, f"{shop} {style}: feasible below LKR {budget:,} but not at it"
                    continue
                solved += 1
                assert res.status == "optimal"
                # 1e-5 covers rounding to whole suitability sub-units (1e-6 per component)
                assert res.suitability >= previous - 1e-5, f"{shop} {style} LKR {budget:,}: {previous} -> {res.suitability}"
                previous = res.suitability
            assert solved >= 8


def test_edited_part_at_largest_budget_keeps_exact_arithmetic() -> None:
    """Best Value multiplies every score by the budget; the largest awkward budget must still solve optimally."""
    cat = data_loader.load_catalogue("shop_b", "real")
    cpu = next(p for p in cat if p.slot == "cpu" and "7600X3D" in p.name)
    req = Request(("gaming",), "1440p", config.BUDGET_MAX_LKR - 1, style="best_value")
    res = optimizer.solve(req, cat, edited={"cpu": cpu}, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res.status == "optimal" and res.build is not None
    assert res.build.parts["cpu"].part_id == cpu.part_id
