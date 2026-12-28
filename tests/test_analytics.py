"""Unit & real-catalogue integration tests for src/analytics.py (Pareto frontier, value outliers, budget sensitivity)."""
from __future__ import annotations

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from src import analytics, config, data_loader
from src.models import Metric, Part, Request, ShopId


@pytest.fixture(scope="module")
def real_cats() -> dict[ShopId, list[Part]]:
    return {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }


@pytest.fixture(scope="module")
def real_pooled(real_cats: dict[ShopId, list[Part]]) -> list[Part]:
    return [p for lst in real_cats.values() for p in lst if not p.reference_only]


# ---------------------------------------------------------------------------
# 1. Pareto Efficiency Frontier & Value-for-Money Anomaly Detection
# ---------------------------------------------------------------------------
def test_compute_value_frontier_pareto_non_dominance_and_real_outlier_split(
    real_pooled: list[Part],
) -> None:
    from src import prices

    for metric in ("cpu_gaming", "cpu_mt", "gpu_gaming", "gpu_compute"):
        cat = config.METRICS[metric]["category"]
        expected_n = len(
            {
                prices.normalize_product_name(p.name)
                for p in real_pooled
                if p.slot == cat and p.price_lkr > 0 and metric in p.metrics and p.metrics[metric].score is not None
            }
        )
        assert expected_n >= 25
        df = analytics.compute_value_frontier(real_pooled, metric, data_source="real")
        assert len(df) == expected_n
        assert list(df.columns) == list(analytics.FRONTIER_COLUMNS)

        # No missing/zero prices, and real shop display names used
        assert (df["price_lkr"] > 0).all()
        assert set(df["shop_display"]).issubset({"Gamestreet", "MSK Computers"})

        # Exact Pareto non-dominance invariant:
        # Every Pareto part has NO strictly dominating part (cheaper-or-equal & strictly higher score,
        # or strictly cheaper & higher-or-equal score), AND Pareto scores are strictly increasing with price.
        pareto_df = df[df["is_pareto"]].sort_values("price_lkr")
        assert len(pareto_df) >= 5
        scores = pareto_df["score"].tolist()
        assert all(scores[i] > scores[i - 1] for i in range(1, len(scores)))

        for _, row in pareto_df.iterrows():
            dominated = df[
                ((df["price_lkr"] <= row["price_lkr"]) & (df["score"] > row["score"]))
                | ((df["price_lkr"] < row["price_lkr"]) & (df["score"] >= row["score"]))
            ]
            assert dominated.empty, f"Pareto part {row['name']} is dominated!"

        # +-1.0 sigma log-linear value classification produces all three categories cleanly
        counts = df["value_label"].value_counts().to_dict()
        assert counts.get("Undervalued Gem", 0) >= 2
        assert counts.get("Fair Value", 0) >= 15
        assert counts.get("Overpriced Outlier", 0) >= 2


def test_compute_value_frontier_never_mixes_cpu_gpu_or_plots_zero_prices() -> None:
    cpu_ok = Part(
        part_id="shop_a:cpu:1", slot="cpu", shop="shop_a", name="CPU A", brand="AMD",
        price_lkr=50000, price_date="2026-11-14", specs={},
        metrics={"cpu_gaming": Metric("CPU A", 70.0, "measured", 50.0, 1)},
    )
    cpu_zero_price = Part(
        part_id="shop_a:cpu:2", slot="cpu", shop="shop_a", name="CPU Zero", brand="AMD",
        price_lkr=0, price_date="2026-11-14", specs={},
        metrics={"cpu_gaming": Metric("CPU Zero", 99.0, "measured", 99.0, 2)},
    )
    gpu_other_slot = Part(
        part_id="shop_a:gpu:1", slot="gpu", shop="shop_a", name="GPU X", brand="ASUS",
        price_lkr=90000, price_date="2026-11-14", specs={},
        metrics={"cpu_gaming": Metric("GPU X", 9999.0, "modelled", 99.0, 2)},  # bogus cross-slot metric
    )

    df = analytics.compute_value_frontier([cpu_ok, cpu_zero_price, gpu_other_slot], "cpu_gaming")
    assert len(df) == 1
    assert df.iloc[0]["name"] == "CPU A"
    assert df.iloc[0]["is_pareto"]

    with pytest.raises(ValueError, match="Unknown metric"):
        analytics.compute_value_frontier([cpu_ok], "invalid_metric")


# ---------------------------------------------------------------------------
# 2. Live Budget Sensitivity Curve & Kneedle Sweet-Spot Detector
# ---------------------------------------------------------------------------
def test_budget_sensitivity_curve_and_kneedle_sweet_spot_on_real_catalogue(
    real_cats: dict[ShopId, list[Part]],
) -> None:
    req = Request(
        uses=("gaming",),
        resolution="1440p",
        budget_lkr=700000,
        storage_mode="ssd_only",
        style="best_performance",
    )
    curve_df = analytics.compute_budget_sensitivity_curve(
        req, real_cats, max_points=7, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME, data_source="real",
    )
    assert len(curve_df) >= 5
    assert list(curve_df.columns) == list(analytics.SENSITIVITY_COLUMNS)
    assert 700000 in set(curve_df["budget_lkr"])
    assert (curve_df["total_price_lkr"] <= curve_df["budget_lkr"]).all()
    assert set(curve_df["chosen_shop_display"]).issubset({"Gamestreet", "MSK Computers"})
    # First point has None marginal gain; subsequent points are finite floats
    assert pd.isna(curve_df.iloc[0]["marginal_gain_per_100k"])
    assert curve_df["marginal_gain_per_100k"].iloc[1:].notna().all()

    sweet = analytics.detect_budget_sweet_spot(curve_df)
    assert sweet is not None
    assert int(curve_df["budget_lkr"].min()) < sweet["budget_lkr"] < int(curve_df["budget_lkr"].max())
    assert sweet["knee_score"] > 0.01
    assert "Sweet Spot" in sweet["summary"]


def test_detect_budget_sweet_spot_handles_concave_vs_linear_and_short_curves() -> None:
    # Synthetic strongly concave curve -> elbow right at budget 500k
    concave = pd.DataFrame([
        {"budget_lkr": 200000, "total_price_lkr": 195000, "suitability": 0.20, "suitability_pct": 20.0, "chosen_shop_display": "Gamestreet"},
        {"budget_lkr": 350000, "total_price_lkr": 340000, "suitability": 0.65, "suitability_pct": 65.0, "chosen_shop_display": "Gamestreet"},
        {"budget_lkr": 500000, "total_price_lkr": 490000, "suitability": 0.90, "suitability_pct": 90.0, "chosen_shop_display": "MSK Computers"},
        {"budget_lkr": 800000, "total_price_lkr": 780000, "suitability": 0.96, "suitability_pct": 96.0, "chosen_shop_display": "MSK Computers"},
        {"budget_lkr": 1200000, "total_price_lkr": 1150000, "suitability": 1.00, "suitability_pct": 100.0, "chosen_shop_display": "Gamestreet"},
    ])
    sweet = analytics.detect_budget_sweet_spot(concave)
    assert sweet is not None
    assert sweet["budget_lkr"] == 500000

    # Strictly linear curve -> no meaningful elbow (None)
    linear = pd.DataFrame([
        {"budget_lkr": 200000, "total_price_lkr": 200000, "suitability": 0.2, "suitability_pct": 20.0, "chosen_shop_display": "Gamestreet"},
        {"budget_lkr": 400000, "total_price_lkr": 400000, "suitability": 0.4, "suitability_pct": 40.0, "chosen_shop_display": "Gamestreet"},
        {"budget_lkr": 600000, "total_price_lkr": 600000, "suitability": 0.6, "suitability_pct": 60.0, "chosen_shop_display": "Gamestreet"},
    ])
    assert analytics.detect_budget_sweet_spot(linear) is None
    assert analytics.detect_budget_sweet_spot(linear.iloc[:2]) is None


# ---------------------------------------------------------------------------
# 3. Streamlit AppTest Smoke Check: Auto Build -> Charts (Pareto + Sensitivity)
# ---------------------------------------------------------------------------
def test_streamlit_autobuild_charts_pareto_and_sensitivity_smoke() -> None:
    app_path = str(config.PROJECT_ROOT / "app" / "app.py")
    at = AppTest.from_file(app_path, default_timeout=60).run()
    assert not at.exception

    # Only 2 top-level build modes remain: Auto Build & Manual Build
    mode_radio = next(r for r in at.sidebar.radio if r.label == "Build Mode")
    assert list(mode_radio.options) == ["Auto Build", "Manual Build"]
    assert at.session_state["build_mode"] == "auto"

    # Pareto section & on-demand Budget Sensitivity button present in Auto Build -> Charts
    subheaders = [sh.value for sh in at.main.subheader]
    assert any("Pareto Efficiency Frontier" in s for s in subheaders)
    assert any("Live Budget Sensitivity" in s for s in subheaders)

    sens_btns = [b for b in at.main.button if b.label == "Run Budget Sensitivity Analysis"]
    assert len(sens_btns) == 1
    sens_btns[0].click().run(timeout=60)
    assert not at.exception
    assert at.session_state["sensitivity_active_sig"] is not None
