"""Comprehensive tests for src/scoring.py (Step 8: use-specific metrics, eligibility, suitability, balance)."""
from __future__ import annotations

import pytest

from src import config, data_loader, scoring
from src.models import Build, Metric, Part, Request


def _metric(key: str, score: float, pct: float, tier: int = 1, mtype: str = "measured") -> Metric:
    return Metric(benchmark_key=key, score=score, type=mtype, percentile=pct, tier=tier)  # type: ignore[arg-type]


def _make_build(
    *,
    cpu_gaming_pct: float = 70.0,
    cpu_mt_pct: float = 60.0,
    gpu_gaming_pct: float | None = 80.0,
    gpu_compute_pct: float | None = 50.0,
    ram_gb: int = 16,
    ssd_gb: int = 500,
    hdd_gb: int | None = None,
    storage_mode: str = "ssd_only",
) -> Build:
    cpu = Part(
        part_id="shop_a:cpu:0001", slot="cpu", shop="shop_a", name="CPU", brand="AMD",
        price_lkr=50000, price_date="2026-11-14",
        specs={"socket": "AM5", "processor_power_w": 88, "integrated_graphics": True},
        metrics={
            "cpu_gaming": _metric("CPU", 70.0, cpu_gaming_pct),
            "cpu_mt": _metric("CPU", 600.0, cpu_mt_pct),
        },
    )
    ram = Part(
        part_id="shop_a:ram:0001", slot="ram", shop="shop_a", name="RAM", brand="Kingston",
        price_lkr=15000, price_date="2026-11-14",
        specs={"ddr_generation": "DDR5", "capacity_gb": ram_gb},
    )
    ssd = Part(
        part_id="shop_a:ssd:0001", slot="ssd", shop="shop_a", name="SSD", brand="Samsung",
        price_lkr=18000, price_date="2026-11-14",
        specs={"capacity_gb": ssd_gb, "storage_type": "m2_nvme", "drive_form": "m2"},
    )
    parts: dict[str, Part] = {"cpu": cpu, "ram": ram, "ssd": ssd}
    if gpu_gaming_pct is not None or gpu_compute_pct is not None:
        gm: dict[str, Metric] = {}
        if gpu_gaming_pct is not None:
            gm["gpu_gaming"] = _metric("GPU", 5000.0, gpu_gaming_pct, mtype="modelled")
        if gpu_compute_pct is not None:
            gm["gpu_compute"] = _metric("GPU", 4000.0, gpu_compute_pct, mtype="measured")
        parts["gpu"] = Part(
            part_id="shop_a:gpu:0001", slot="gpu", shop="shop_a", name="GPU", brand="ASUS",
            price_lkr=120000, price_date="2026-11-14",
            specs={"gpu_model": "GPU", "board_power_w": 180, "length_mm": 250},
            metrics=gm,
        )
    if hdd_gb is not None:
        parts["hdd"] = Part(
            part_id="shop_a:hdd:0001", slot="hdd", shop="shop_a", name="HDD", brand="Seagate",
            price_lkr=15000, price_date="2026-11-14",
            specs={"capacity_gb": hdd_gb, "storage_type": "hdd", "drive_form": "3.5in"},
        )
    return Build(shop="shop_a", storage_mode=storage_mode, parts=parts)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# gpu_required (Section 8.3)
# ---------------------------------------------------------------------------
def test_gpu_required_rules() -> None:
    assert scoring.gpu_required(Request(uses=("gaming",), resolution="1080p", budget_lkr=300000)) is True
    assert scoring.gpu_required(Request(uses=("video_editing",), resolution=None, budget_lkr=300000)) is True
    for light_use in ("programming", "office", "education", "general"):
        assert scoring.gpu_required(Request(uses=(light_use,), resolution=None, budget_lkr=200000)) is False
        assert scoring.gpu_required(Request(uses=(light_use,), resolution=None, budget_lkr=200000, gpu_brand="nvidia")) is True


# ---------------------------------------------------------------------------
# weights_for (Section 8.2)
# ---------------------------------------------------------------------------
def test_weights_for_with_and_without_gpu() -> None:
    for use in config.USE_PROFILES:
        w_gpu = scoring.weights_for(use, gpu_included=True)
        assert sum(w_gpu.values()) == pytest.approx(1.0)
        w_no = scoring.weights_for(use, gpu_included=False)
        assert "gpu" not in w_no
        assert sum(w_no.values()) == pytest.approx(1.0)

    # General use without GPU: raw (0.35, 0.20, 0.25, 0.20) -> remaining sum 0.80
    w_gen = scoring.weights_for("general", gpu_included=False)
    assert w_gen["cpu"] == pytest.approx(0.35 / 0.80)
    assert w_gen["ram"] == pytest.approx(0.25 / 0.80)
    assert w_gen["storage"] == pytest.approx(0.20 / 0.80)


# ---------------------------------------------------------------------------
# metrics_needed & is_eligible (Section 8.1, 8.3, 22.6)
# ---------------------------------------------------------------------------
def test_metrics_needed_per_use_and_combined() -> None:
    assert scoring.metrics_needed(Request(uses=("gaming",), resolution="1080p", budget_lkr=300000)) == frozenset({"cpu_gaming", "gpu_gaming"})
    assert scoring.metrics_needed(Request(uses=("video_editing",), resolution=None, budget_lkr=300000)) == frozenset({"cpu_mt", "gpu_compute"})
    assert scoring.metrics_needed(Request(uses=("office",), resolution=None, budget_lkr=200000)) == frozenset({"cpu_mt"})
    assert scoring.metrics_needed(Request(uses=("programming",), resolution=None, budget_lkr=250000)) == frozenset({"cpu_mt"})
    assert scoring.metrics_needed(Request(uses=("programming",), resolution=None, budget_lkr=250000, gpu_brand="nvidia")) == frozenset({"cpu_mt", "gpu_compute"})
    # Gaming + Video Editing needs ALL four metrics
    assert scoring.metrics_needed(Request(uses=("gaming", "video_editing"), resolution="1440p", budget_lkr=500000)) == frozenset({"cpu_gaming", "cpu_mt", "gpu_gaming", "gpu_compute"})


def test_is_eligible_missing_metric_excluded_for_that_request_only() -> None:
    cat_a = data_loader.load_catalogue("shop_a", "sample")
    by_name = {p.name: p for p in cat_a}

    # Trap CPU SYN AMD Ryzen S7 9700X has cpu_gaming ONLY (missing cpu_mt)
    cpu_no_mt = by_name["SYN AMD Ryzen S7 9700X"]
    req_gaming = Request(uses=("gaming",), resolution="1080p", budget_lkr=400000)
    req_video = Request(uses=("video_editing",), resolution=None, budget_lkr=400000)
    req_both = Request(uses=("gaming", "video_editing"), resolution="1080p", budget_lkr=500000)

    assert scoring.is_eligible(cpu_no_mt, req_gaming) is True
    assert scoring.is_eligible(cpu_no_mt, req_video) is False
    assert scoring.is_eligible(cpu_no_mt, req_both) is False

    # Trap GPU SYN Sapphire Radeon SX 9060 XT Pulse 16GB has gpu_gaming ONLY (missing gpu_compute)
    gpu_no_comp = next(p for p in cat_a if p.slot == "gpu" and p.specs["gpu_model"] == "SYN Radeon SX 9060 XT 16GB")
    assert scoring.is_eligible(gpu_no_comp, req_gaming) is True
    assert scoring.is_eligible(gpu_no_comp, req_video) is False
    assert scoring.is_eligible(gpu_no_comp, req_both) is False


def test_is_eligible_traps_resolution_floor_and_storage_mode() -> None:
    cat_a = data_loader.load_catalogue("shop_a", "sample")
    by_name = {p.name: p for p in cat_a}

    req_office = Request(uses=("office",), resolution=None, budget_lkr=200000, storage_mode="ssd_only")
    req_4k = Request(uses=("gaming",), resolution="4K", budget_lkr=600000, storage_mode="ssd_hdd")

    # CPU without processor_power_w is never eligible
    assert scoring.is_eligible(by_name["SYN Intel Core S5 13400F"], req_4k) is False
    # CPU without integrated graphics is ineligible for Office (no GPU), eligible for Gaming (has GPU)
    cpu_no_igpu = by_name["SYN AMD Ryzen S5 7500F"]
    assert scoring.is_eligible(cpu_no_igpu, req_office) is False
    assert scoring.is_eligible(cpu_no_igpu, req_4k) is True

    # Trap coolers missing height / power are never eligible
    assert scoring.is_eligible(by_name["SYN be quiet Pure Rock S2"], req_4k) is False
    assert scoring.is_eligible(by_name["SYN Arctic Freezer S36"], req_4k) is False

    # Case with drive_bays_3_5 = None (Fractal) or 0 (Antec): eligible for ssd_only, ineligible for ssd_hdd
    for cname in ("SYN Fractal Pop-S Air", "SYN Antec NX-S410"):
        assert scoring.is_eligible(by_name[cname], req_office) is True
        assert scoring.is_eligible(by_name[cname], req_4k) is False

    # HDD ineligible in ssd_only, eligible in ssd_hdd
    hdd = by_name["SYN Seagate Barracuda-S 2TB 3.5in HDD"]
    assert scoring.is_eligible(hdd, req_office) is False
    assert scoring.is_eligible(hdd, req_4k) is True

    # Resolution floor (4K >= 60th pct on gpu_gaming) filters low-tier GPUs; Video Editing has floor 0
    low_gpu = next(p for p in cat_a if p.slot == "gpu" and p.metrics["gpu_gaming"].percentile < 40)
    assert scoring.is_eligible(low_gpu, req_4k) is False
    assert scoring.is_eligible(low_gpu, Request(uses=("gaming",), resolution="1080p", budget_lkr=400000)) is True
    assert scoring.is_eligible(low_gpu, Request(uses=("video_editing",), resolution=None, budget_lkr=400000)) is True


# ---------------------------------------------------------------------------
# targets_for & suitability (Section 8.2)
# ---------------------------------------------------------------------------
def test_targets_for_takes_maxima() -> None:
    assert scoring.targets_for(("office",)) == (16, 500)
    assert scoring.targets_for(("gaming", "programming")) == (32, 1000)
    assert scoring.targets_for(("office", "video_editing")) == (32, 2000)


def test_suitability_office_cpu_saturation_and_no_gpu_renormalisation() -> None:
    # Office: wCPU=0.40, wGPU=0.00, wRAM=0.30, wStorage=0.30; cpu_target_pct=40, RAM=16, Storage=500
    b_at_40 = _make_build(cpu_mt_pct=40.0, gpu_gaming_pct=None, gpu_compute_pct=None, ram_gb=16, ssd_gb=500)
    b_at_95 = _make_build(cpu_mt_pct=95.0, gpu_gaming_pct=None, gpu_compute_pct=None, ram_gb=16, ssd_gb=500)
    b_at_20 = _make_build(cpu_mt_pct=20.0, gpu_gaming_pct=None, gpu_compute_pct=None, ram_gb=16, ssd_gb=500)

    # Saturation: 40th percentile and 95th percentile both score 1.000 for Office!
    assert scoring.suitability(b_at_40, ("office",)) == pytest.approx(1.0)
    assert scoring.suitability(b_at_95, ("office",)) == pytest.approx(1.0)
    # Below 40th percentile: 0.40*(20/40) + 0.30*1 + 0.30*1 = 0.80
    assert scoring.suitability(b_at_20, ("office",)) == pytest.approx(0.80)


def test_suitability_storage_with_and_without_hdd_credit() -> None:
    # Video editing storage target = 2000 GB; HDD_CREDIT = 0.5
    # 500 GB SSD only -> storage_suit = 500 / 2000 = 0.25
    b_ssd = _make_build(cpu_mt_pct=100.0, gpu_compute_pct=100.0, ram_gb=32, ssd_gb=500, storage_mode="ssd_only")
    # 500 GB SSD + 2000 GB HDD -> effective = 500 + 0.5*2000 = 1500 -> storage_suit = 1500 / 2000 = 0.75
    b_mixed = _make_build(cpu_mt_pct=100.0, gpu_compute_pct=100.0, ram_gb=32, ssd_gb=500, hdd_gb=2000, storage_mode="ssd_hdd")

    s_ssd = scoring.suitability(b_ssd, ("video_editing",))
    s_mixed = scoring.suitability(b_mixed, ("video_editing",))
    # Video editing wStorage = 0.15; delta = 0.15 * (0.75 - 0.25) = 0.075
    assert s_ssd == pytest.approx(0.35 + 0.30 + 0.20 + 0.15 * 0.25)
    assert s_mixed == pytest.approx(0.35 + 0.30 + 0.20 + 0.15 * 0.75)
    assert s_mixed - s_ssd == pytest.approx(0.075)


def test_suitability_averaged_over_multiple_uses_with_distinct_metrics() -> None:
    # Gaming uses (cpu_gaming=80, gpu_gaming=60); Video Editing uses (cpu_mt=40, gpu_compute=100)
    # Combined targets: RAM = max(16, 32) = 32 GB, Storage = max(1000, 2000) = 2000 GB
    # 16 GB against a 32 GB target earns 0.65 credit (RAM_CREDIT_CURVES)
    b = _make_build(cpu_gaming_pct=80.0, cpu_mt_pct=40.0, gpu_gaming_pct=60.0, gpu_compute_pct=100.0, ram_gb=16, ssd_gb=1000)
    expected_gaming = 0.30 * 0.80 + 0.50 * 0.60 + 0.10 * 0.65 + 0.10 * (1000 / 2000)
    expected_video = 0.35 * 0.40 + 0.30 * 1.00 + 0.20 * 0.65 + 0.15 * (1000 / 2000)
    assert scoring.suitability(b, ("gaming", "video_editing")) == pytest.approx((expected_gaming + expected_video) / 2.0)


# ---------------------------------------------------------------------------
# balance_indicator (Section 8.4 & Section 16)
# ---------------------------------------------------------------------------
def test_balance_indicator_thresholds_and_no_tier_boundary_flip() -> None:
    # gap = gpu_pct - cpu_pct; BALANCE_PCT_GAP = 30
    assert scoring.balance_indicator(cpu_pct=72.0, gpu_pct=35.0) == ("gpu_limits", -37)
    assert scoring.balance_indicator(cpu_pct=70.0, gpu_pct=40.0) == ("gpu_limits", -30)   # exact boundary
    assert scoring.balance_indicator(cpu_pct=70.0, gpu_pct=41.0) == ("balanced", -29)
    assert scoring.balance_indicator(cpu_pct=50.0, gpu_pct=50.0) == ("balanced", 0)
    assert scoring.balance_indicator(cpu_pct=41.0, gpu_pct=70.0) == ("balanced", 29)
    assert scoring.balance_indicator(cpu_pct=40.0, gpu_pct=70.0) == ("cpu_limits", 30)    # exact boundary
    assert scoring.balance_indicator(cpu_pct=25.0, gpu_pct=80.0) == ("cpu_limits", 55)

    # Crossing tier boundary 67 (e.g. 66 vs 68) does NOT flip the message when gap stays within +-29
    assert scoring.balance_indicator(cpu_pct=66.0, gpu_pct=68.0)[0] == "balanced"
    assert scoring.balance_indicator(cpu_pct=68.0, gpu_pct=66.0)[0] == "balanced"
