"""Unit and live real-catalogue tests for budget-aware Auto primary SSD scaling and NVMe preference."""
from __future__ import annotations

from src import config, data_loader, explain, optimizer, recommender, scoring
from src.models import Request


# ---------------------------------------------------------------------------
# 1. Unit tests for scoring.auto_min_primary_ssd_gb
# ---------------------------------------------------------------------------
def test_auto_min_primary_ssd_gb_tiers_and_explicit_override() -> None:
    assert scoring.auto_min_primary_ssd_gb(Request(("gaming",), "1080p", 250000, storage_mode="ssd_hdd")) == 250
    assert scoring.auto_min_primary_ssd_gb(Request(("gaming",), "1080p", 349999, storage_mode="ssd_hdd")) == 250
    assert scoring.auto_min_primary_ssd_gb(Request(("gaming",), "1080p", 350000, storage_mode="ssd_hdd")) == 500
    assert scoring.auto_min_primary_ssd_gb(Request(("gaming",), "1080p", 649999, storage_mode="ssd_only")) == 500
    assert scoring.auto_min_primary_ssd_gb(Request(("gaming",), "1440p", 650000, storage_mode="ssd_hdd")) == 1000
    assert scoring.auto_min_primary_ssd_gb(Request(("office",), None, 1199999, storage_mode="ssd_only")) == 1000
    assert scoring.auto_min_primary_ssd_gb(Request(("gaming",), "4K", 1200000, storage_mode="ssd_hdd")) == 2000
    assert scoring.auto_min_primary_ssd_gb(Request(("gaming",), "4K", 3000000, storage_mode="ssd_hdd")) == 2000
    # Explicit user choice always overrides
    assert scoring.auto_min_primary_ssd_gb(Request(("gaming",), "4K", 2000000, storage_mode="ssd_hdd", ssd_size_gb=256)) == 256
    assert scoring.auto_min_primary_ssd_gb(Request(("office",), None, 250000, storage_mode="ssd_only", ssd_size_gb=1000)) == 1000


# ---------------------------------------------------------------------------
# 2. Live real-catalogue ssd_hdd scaling and NVMe preference tests
# ---------------------------------------------------------------------------
def test_real_ssd_hdd_scales_256gb_512gb_1tb_nvme_2tb_nvme_and_keeps_5090() -> None:
    """Snapshot-1 regression: ssd_hdd builds scale 256GB -> 512GB -> 1TB NVMe -> 2TB NVMe without downgrading RTX 5090."""
    s1_dir = config.active_processed_dir(config.DEFAULT_SNAPSHOT_ID)
    cats = {
        "shop_a": data_loader.load_catalogue_from_path(s1_dir / "catalogue_shop_a.csv"),
        "shop_b": data_loader.load_catalogue_from_path(s1_dir / "catalogue_shop_b.csv"),
    }

    # ~LKR 240k-260k on Shop A: still allows 256 GB SSD + HDD
    req_low = Request(("gaming",), "1080p", 250000, storage_mode="ssd_hdd", style="best_performance")
    res_low_a = optimizer.solve(req_low, cats["shop_a"], max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res_low_a.status == "optimal" and res_low_a.build is not None
    assert res_low_a.build.parts["ssd"].specs["capacity_gb"] == 256
    assert "hdd" in res_low_a.build.parts

    # ~LKR 500k: >= 500 GB SSD + HDD
    req_500 = Request(("gaming",), "1080p", 500000, storage_mode="ssd_hdd", style="best_performance")
    rec_500 = recommender.recommend(req_500, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec_500.chosen_shop is not None
    b_500 = rec_500.results_by_shop[rec_500.chosen_shop].build
    assert b_500 is not None and "hdd" in b_500.parts
    assert int(b_500.parts["ssd"].specs["capacity_gb"]) >= 500

    # LKR 875k: 1 TB (1000 GB) M.2 NVMe SSD + HDD
    for bud in (875000,):
        req_1tb = Request(("gaming",), "1440p", bud, storage_mode="ssd_hdd", style="best_performance")
        rec_1tb = recommender.recommend(req_1tb, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
        assert rec_1tb.chosen_shop is not None
        b_1tb = rec_1tb.results_by_shop[rec_1tb.chosen_shop].build
        assert b_1tb is not None and "hdd" in b_1tb.parts
        ssd_1tb = b_1tb.parts["ssd"]
        assert int(ssd_1tb.specs["capacity_gb"]) >= 1000
        assert ssd_1tb.specs["storage_type"] == "m2_nvme"
        text = "\n".join(explain.explain(rec_1tb))
        assert "Auto primary SSD sizing" in text and "1000 GB" in text and f"LKR {ssd_1tb.price_lkr:,}" in text

    # LKR 1,000k: a 512 GB SSD + 2 TB HDD frees enough for an RTX 5070 Ti. SSD size is a tie-break,
    # so it must not cost performance: forcing 1 TB scores lower on the same budget.
    req_1m = Request(("gaming",), "1440p", 1000000, storage_mode="ssd_hdd", style="best_performance")
    req_1m_1tb = Request(("gaming",), "1440p", 1000000, storage_mode="ssd_hdd", ssd_size_gb=1000, style="best_performance")
    rec_1m = recommender.recommend(req_1m, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    rec_1m_1tb = recommender.recommend(req_1m_1tb, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec_1m.chosen_shop is not None and rec_1m_1tb.chosen_shop is not None
    res_1m = rec_1m.results_by_shop[rec_1m.chosen_shop]
    assert res_1m.build is not None
    assert int(res_1m.build.parts["ssd"].specs["capacity_gb"]) >= 500
    assert res_1m.suitability > rec_1m_1tb.results_by_shop[rec_1m_1tb.chosen_shop].suitability
    assert "would have lowered overall suitability" in "\n".join(explain.explain(rec_1m))

    # LKR 1,500k and 2,000k: 2 TB (2000 GB) M.2 NVMe SSD + HDD
    for bud in (1500000, 2000000):
        req_2tb = Request(("gaming",), "4K", bud, storage_mode="ssd_hdd", style="best_performance")
        rec_2tb = recommender.recommend(req_2tb, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
        assert rec_2tb.chosen_shop is not None
        b_2tb = rec_2tb.results_by_shop[rec_2tb.chosen_shop].build
        assert b_2tb is not None and "hdd" in b_2tb.parts
        ssd_2tb = b_2tb.parts["ssd"]
        assert int(ssd_2tb.specs["capacity_gb"]) >= 2000
        assert ssd_2tb.specs["storage_type"] == "m2_nvme"

    # LKR 3,000k: >= 2 TB SSD + HDD AND keeps RTX 5090 + 9800X3D (soft NVMe bonus never downgrades GPU/CPU)
    req_3m = Request(("gaming",), "4K", 3000000, storage_mode="ssd_hdd", style="best_performance")
    rec_3m = recommender.recommend(req_3m, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec_3m.chosen_shop is not None
    b_3m = rec_3m.results_by_shop[rec_3m.chosen_shop].build
    assert b_3m is not None and "hdd" in b_3m.parts
    assert int(b_3m.parts["ssd"].specs["capacity_gb"]) >= 2000
    assert "5090" in b_3m.parts["gpu"].name.upper()
    assert "9800X3D" in b_3m.parts["cpu"].name.upper()

    # Determinism check on LKR 1,500k ssd_hdd
    req_det = Request(("gaming",), "4K", 1500000, storage_mode="ssd_hdd", style="best_performance")
    r1 = recommender.recommend(req_det, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    r2 = recommender.recommend(req_det, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert r1.chosen_shop == r2.chosen_shop
    assert {s: p.part_id for s, p in r1.results_by_shop[r1.chosen_shop].build.parts.items()} == {  # type: ignore[union-attr]
        s: p.part_id for s, p in r2.results_by_shop[r2.chosen_shop].build.parts.items()  # type: ignore[union-attr]
    }


def test_explicit_ssd_size_gb_override_at_1m() -> None:
    """Explicit ssd_size_gb = 256 always overrides Auto scaling even at LKR 1,000,000."""
    cats = {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }
    req = Request(("gaming",), "1440p", 1000000, storage_mode="ssd_hdd", ssd_size_gb=256, style="best_performance")
    rec = recommender.recommend(req, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec.chosen_shop is not None
    b = rec.results_by_shop[rec.chosen_shop].build
    assert b is not None
    assert b.parts["ssd"].specs["capacity_gb"] == 256
    assert rec.results_by_shop[rec.chosen_shop].dropped_preferences == ()
    text = "\n".join(explain.explain(rec))
    assert "Auto primary SSD sizing" not in text


def test_graceful_shop_stepdown_and_min_feasible_price_unchanged() -> None:
    """Shop lacking >= 2 TB SSD steps down cleanly without infeasibility; min_feasible_price ignores budget."""
    cat_b = data_loader.load_catalogue("shop_b", "real")

    # 1. min_feasible_price is independent of req.budget_lkr (never inflated by auto_min_primary_ssd_gb)
    p_low = optimizer.min_feasible_price(
        Request(("gaming",), "1080p", 250000, storage_mode="ssd_hdd"),
        cat_b,
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    p_hi = optimizer.min_feasible_price(
        Request(("gaming",), "1080p", 3000000, storage_mode="ssd_hdd"),
        cat_b,
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    assert p_low is not None and p_low == p_hi

    # 2. Shop with only <= 512 GB SSDs at LKR 1,500,000 (auto_min = 2000 GB) steps down cleanly to 512 GB
    small_ssd_cat = [p for p in cat_b if p.slot != "ssd" or int(p.specs["capacity_gb"]) <= 512]
    req_15m = Request(("gaming",), "4K", 1500000, storage_mode="ssd_hdd", style="best_performance")
    res = optimizer.solve(req_15m, small_ssd_cat, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert res.status == "optimal" and res.build is not None
    assert res.build.parts["ssd"].specs["capacity_gb"] == 512
    assert res.dropped_preferences == ()

    # Explain clearly reports the step-down
    rec_step = recommender.recommend(
        req_15m,
        {"shop_a": [], "shop_b": small_ssd_cat},
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    text = "\n".join(explain.explain(rec_step))
    assert "targeted 2000 GB but stepped down to a 512 GB" in text
