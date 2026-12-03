"""Tests for src/explain.py (Step 11: all Section 13 templates & strict numeric grounding)."""
from __future__ import annotations

import pytest

from src import config, data_loader, explain, recommender
from src.models import Build, Metric, Part, Recommendation, Request, SolveResult


@pytest.fixture(scope="module")
def sample_cats():
    return {
        "shop_a": data_loader.load_catalogue("shop_a", "sample"),
        "shop_b": data_loader.load_catalogue("shop_b", "sample"),
    }


def _joined(lines: list[str]) -> str:
    return "\n".join(lines)


def test_explain_gaming_ssd_only_numeric_consistency(sample_cats) -> None:
    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=450000, storage_mode="ssd_only")
    rec = recommender.recommend(req, sample_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec.chosen_shop is not None
    build = rec.results_by_shop[rec.chosen_shop].build
    assert build is not None

    lines = explain.explain(rec)
    text = _joined(lines)

    # 1. Exact GPU budget share & price
    gpu = build.parts["gpu"]
    expected_gpu_share = int(round(100.0 * gpu.price_lkr / req.budget_lkr))
    assert f"The graphics card gets {expected_gpu_share}% of your budget" in text
    assert f"LKR {gpu.price_lkr:,}" in text
    assert "gaming at 1080p" in text

    # 2. Exact cooler fit numbers (F16)
    cooler, cpu, case = build.parts["cooler"], build.parts["cpu"], build.parts["case"]
    assert f"The {cooler.name} supports {cpu.specs['socket']} and handles up to {int(cooler.specs['supported_power_w'])} W" in text
    assert f"the {cpu.name} draws up to {int(cpu.specs['processor_power_w'])} W" in text
    h_str = str(int(cooler.specs["cooler_height_mm"])) if float(cooler.specs["cooler_height_mm"]).is_integer() else f"{float(cooler.specs['cooler_height_mm']):.1f}"
    assert f"It is {h_str} mm tall and the case allows {int(case.specs['max_cooler_height_mm'])} mm." in text

    # 3. Exact SSD-only storage sentence (F15)
    ssd = build.parts["ssd"]
    kind = "NVMe" if ssd.specs["storage_type"] == "m2_nvme" else "SATA"
    assert f"You chose SSD only, so the build uses a {int(ssd.specs['capacity_gb'])} GB {kind} SSD and no hard disk." in text

    # 4. Exact performance balance percentiles & scores
    cpu_m = cpu.metrics["cpu_gaming"]
    gpu_m = gpu.metrics["gpu_gaming"]
    assert f"{int(round(gpu_m.percentile))}" in text and f"{int(round(cpu_m.percentile))}" in text
    assert "Tiers and percentiles compare parts sold by these two shops, not every part ever made." in text


def test_explain_video_editing_ssd_hdd_numbers_and_metrics(sample_cats) -> None:
    req = Request(uses=("video_editing",), resolution=None, budget_lkr=550000, storage_mode="ssd_hdd")
    rec = recommender.recommend(req, sample_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec.chosen_shop is not None
    build = rec.results_by_shop[rec.chosen_shop].build
    assert build is not None and "hdd" in build.parts

    lines = explain.explain(rec)
    text = _joined(lines)

    # Storage Mixed template with exact SSD GB, HDD GB, and HDD LKR price
    ssd, hdd = build.parts["ssd"], build.parts["hdd"]
    assert f"You chose SSD + HDD. The {int(ssd.specs['capacity_gb'])} GB" in text
    assert f"and the {int(hdd.specs['capacity_gb'])} GB HDD adds cheap extra space for large files, for LKR {hdd.price_lkr:,}." in text

    # Metric-used template explicitly distinguishes multi-core rendering from gaming
    assert "multi-core rendering score (Blender)" in text
    assert "not by gaming performance" in text
    # Advisory note for video editing balance
    assert "advisory only for video editing" in text

    # Shop price difference exact number
    p_a = rec.results_by_shop["shop_a"].build.total_price()  # type: ignore[union-attr]
    p_b = rec.results_by_shop["shop_b"].build.total_price()  # type: ignore[union-attr]
    if p_a != p_b:
        assert f"LKR {abs(p_a - p_b):,} cheaper" in text


def test_explain_office_saturation_and_no_gpu(sample_cats) -> None:
    req = Request(uses=("office",), resolution=None, budget_lkr=250000, storage_mode="ssd_only")
    rec = recommender.recommend(req, sample_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec.chosen_shop is not None
    build = rec.results_by_shop[rec.chosen_shop].build
    assert build is not None and "gpu" not in build.parts

    lines = explain.explain(rec)
    text = _joined(lines)

    cpu_pct = build.parts["cpu"].metrics["cpu_mt"].percentile
    assert cpu_pct is not None and cpu_pct >= config.USE_PROFILES["office"]["cpu_target_pct"]
    assert "For office work a processor above the 40th percentile of what these shops sell is already enough" in text
    assert "not by gaming performance" in text


def test_explain_ssd_only_fallback_and_infeasible(sample_cats) -> None:
    # Build a Recommendation carrying an SSD-only fallback SolveResult
    no_35 = {
        shop: [
            p for p in cat
            if not (p.slot == "case" and p.specs.get("drive_bays_3_5") is not None and int(p.specs["drive_bays_3_5"]) >= 1)
        ]
        for shop, cat in sample_cats.items()
    }
    req_mixed = Request(uses=("office",), resolution=None, budget_lkr=250000, storage_mode="ssd_hdd")
    # Infeasible recommendation explains blocking reasons
    rec_inf = recommender.recommend(req_mixed, no_35, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    inf_text = _joined(explain.explain(rec_inf))
    assert "Neither shop could form a valid build" in inf_text
    assert "3.5-inch" in inf_text

    # Fallback recommendation explains why HDD could not be added
    fb = recommender.ssd_only_fallback(req_mixed, no_35, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert fb is not None and fb.build is not None
    rec_fb = Recommendation(
        request=req_mixed,
        results_by_shop={fb.build.shop: fb},
        chosen_shop=fb.build.shop,
        choice_reason="SSD-only fallback shown.",
    )
    fb_text = _joined(explain.explain(rec_fb))
    assert "An HDD could not be added because" in fb_text
    assert "This is an SSD-only build" in fb_text


def test_explain_labels_proxy_and_estimated_scores() -> None:
    cpu = Part(
        part_id="shop_a:cpu:0001", slot="cpu", shop="shop_a", name="Proxy CPU", brand="AMD",
        price_lkr=40000, price_date="2026-11-14",
        specs={"socket": "AM5", "processor_power_w": 65, "integrated_graphics": True},
        metrics={"cpu_mt": Metric("Proxy CPU", 50.0, "proxy", 55.0, 1)},
    )
    gpu = Part(
        part_id="shop_a:gpu:0001", slot="gpu", shop="shop_a", name="Est GPU", brand="ASUS",
        price_lkr=120000, price_date="2026-11-14",
        specs={"gpu_model": "Est GPU", "board_power_w": 150, "length_mm": 240},
        metrics={"gpu_compute": Metric("Est GPU", 2500.0, "estimated", 60.0, 1)},
    )
    cooler = Part("shop_a:cooler:1", "cooler", "shop_a", "Cooler", "DC", 5000, "2026-11-14",
                  {"supported_sockets": ("AM5",), "supported_power_w": 150, "cooler_height_mm": 150.0})
    mobo = Part("shop_a:motherboard:1", "motherboard", "shop_a", "Board", "MSI", 30000, "2026-11-14",
                {"socket": "AM5", "memory_type": "DDR5", "form_factor": "ATX"})
    ram = Part("shop_a:ram:1", "ram", "shop_a", "RAM", "K", 20000, "2026-11-14", {"ddr_generation": "DDR5", "capacity_gb": 32})
    ssd = Part("shop_a:ssd:1", "ssd", "shop_a", "SSD", "S", 20000, "2026-11-14", {"capacity_gb": 1000, "storage_type": "m2_nvme", "drive_form": "m2"})
    psu = Part("shop_a:psu:1", "psu", "shop_a", "PSU", "C", 18000, "2026-11-14", {"rated_wattage_w": 650})
    case = Part("shop_a:case:1", "case", "shop_a", "Case", "N", 20000, "2026-11-14",
                {"supported_form_factors": ("ATX",), "max_gpu_length_mm": 350, "max_cooler_height_mm": 165, "drive_bays_3_5": 2, "drive_bays_2_5": 2})
    b = Build("shop_a", "ssd_only", {"cpu": cpu, "gpu": gpu, "cooler": cooler, "motherboard": mobo, "ram": ram, "ssd": ssd, "psu": psu, "case": case})
    req = Request(uses=("video_editing",), resolution=None, budget_lkr=300000, storage_mode="ssd_only")
    rec = Recommendation(
        request=req,
        results_by_shop={"shop_a": SolveResult("optimal", b, 0.72)},
        chosen_shop="shop_a",
        choice_reason="Only Sample Shop A formed a build.",
    )
    text = _joined(explain.explain(rec))
    assert "[proxy score]" in text
    assert "[estimated score]" in text


def test_part_help_texts_covers_all_slots_and_beginner_topics() -> None:
    help_map = explain.part_help_texts()
    expected_keys = {
        "cpu", "cooler", "motherboard", "ram", "ssd", "hdd", "gpu", "psu", "case",
        "ssd_vs_hdd", "what_cooler_does",
    }
    assert expected_keys <= set(help_map)
    assert all(isinstance(v, str) and len(v) > 25 for v in help_map.values())
