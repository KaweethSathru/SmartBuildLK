"""Tests for Step 22A — offline evaluation harness, sensitivity, ablations, and A.4 audit sheets."""
from __future__ import annotations

import copy
from pathlib import Path

import pandas as pd
import pytest

from src import config, data_loader, evaluation, optimizer, recommender


def test_resolve_benchmark_requests_real_12_by_2_and_feasible() -> None:
    cats = {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }
    entries = evaluation.resolve_benchmark_requests(
        cats,
        styles=("best_performance", "best_value"),
        snap_to_budget_list=True,
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    assert len(entries) == 24
    scenarios = {e["scenario_id"] for e in entries}
    assert len(scenarios) == 12

    for e in entries:
        assert e["budget_lkr"] >= e["min_feasible_lkr"]
        assert e["storage_mode"] == "ssd_only"
        assert e["style"] in ("best_performance", "best_value")

    # Verify representative requests solve cleanly across both styles
    for scenario_id in ("gaming_1080p_1.5x", "office_3.0x"):
        for style in ("best_performance", "best_value"):
            entry = next(e for e in entries if e["scenario_id"] == scenario_id and e["style"] == style)
            rec = recommender.recommend(
                entry["request"], cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME
            )
            assert rec.chosen_shop in ("shop_a", "shop_b")
            assert rec.results_by_shop[rec.chosen_shop].build is not None


def test_perturb_use_weights_renormalises_and_rejects_zero_weight() -> None:
    gaming_w = config.USE_PROFILES["gaming"]["weights"]
    for delta in (-0.20, -0.10, 0.10, 0.20):
        pw = evaluation.perturb_use_weights(gaming_w, "gpu", delta)
        assert sum(pw.values()) == pytest.approx(1.0, abs=1e-9)
        assert all(v >= 0.0 for v in pw.values())
        if delta > 0:
            assert pw["gpu"] > gaming_w["gpu"]
        else:
            assert pw["gpu"] < gaming_w["gpu"]

    with pytest.raises(ValueError):
        evaluation.perturb_use_weights(config.USE_PROFILES["office"]["weights"], "gpu", 0.10)


def test_weight_sensitivity_restores_config_and_handles_kendall_tau(tmp_path: Path) -> None:
    cats = {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }
    original_profiles = copy.deepcopy(config.USE_PROFILES)
    all_entries = evaluation.resolve_benchmark_requests(
        cats, styles=("best_performance",), max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME
    )
    subset = [e for e in all_entries if e["scenario_id"] in ("office_1.5x", "gaming_1080p_1.5x")]

    # 1. Without expert_builds.csv -> pending_step_20
    res = evaluation.run_weight_sensitivity(
        cats,
        benchmark_entries=subset,
        perturbations=(-0.10, 0.10),
        expert_builds_path=tmp_path / "missing_expert_builds.csv",
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    assert config.USE_PROFILES == original_profiles, "USE_PROFILES was not restored after weight sensitivity!"
    assert res["overall"]["kendall_tau_status"] == "pending_step_20"
    assert res["overall"]["mean_kendall_tau"] is None
    assert res["kendall_tau_df"] is None
    # office has 3 non-zero weights (3*2=6), gaming has 4 (4*2=8) -> 14 perturbed solves
    assert res["overall"]["total_perturbed_solves"] == 14
    assert {"use", "component", "pct_changed", "mean_abs_suit_change"}.issubset(res["by_use_weight_df"].columns)

    # 2. With a tiny synthetic expert_builds.csv fixture -> computes Kendall tau cleanly
    rec_office = recommender.recommend(subset[0]["request"], cats, max_deterministic_time=5)
    rec_gaming = recommender.recommend(subset[1]["request"], cats, max_deterministic_time=5)
    b1 = rec_office.results_by_shop["shop_a"].build
    b2 = rec_office.results_by_shop["shop_b"].build
    assert b1 is not None and b2 is not None
    eb_path = tmp_path / "expert_builds.csv"
    pd.DataFrame(
        [
            {
                "build_id": "B1",
                "scenario_id": "office_s1",
                "use": "office",
                "budget_lkr": subset[0]["budget_lkr"],
                "shop": "shop_a",
                "part_ids": ";".join(p.part_id for p in b1.parts.values()),
            },
            {
                "build_id": "B2",
                "scenario_id": "office_s1",
                "use": "office",
                "budget_lkr": subset[0]["budget_lkr"],
                "shop": "shop_b",
                "part_ids": ";".join(p.part_id for p in b2.parts.values()),
            },
        ]
    ).to_csv(eb_path, index=False)
    res_kt = evaluation.run_weight_sensitivity(
        cats,
        benchmark_entries=[subset[0]],
        perturbations=(-0.10, 0.10),
        expert_builds_path=eb_path,
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    assert res_kt["overall"]["kendall_tau_status"] == "computed"
    assert res_kt["overall"]["mean_kendall_tau"] is not None
    assert -1.0 <= res_kt["overall"]["mean_kendall_tau"] <= 1.0
    assert config.USE_PROFILES == original_profiles
    assert rec_gaming.chosen_shop in ("shop_a", "shop_b")


def test_ablation_study_disabled_rules_and_config_restoration() -> None:
    """Snapshot-1 ablation regression: verifies disabled_rules, config restoration, and Model A penalty impact."""
    s1_dir = config.active_processed_dir(config.DEFAULT_SNAPSHOT_ID)
    cats = {
        "shop_a": data_loader.load_catalogue_from_path(s1_dir / "catalogue_shop_a.csv"),
        "shop_b": data_loader.load_catalogue_from_path(s1_dir / "catalogue_shop_b.csv"),
    }
    all_entries = evaluation.resolve_benchmark_requests(
        cats,
        styles=("best_performance", "best_value"),
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    subset = [e for e in all_entries if e["scenario_id"] == "gaming_1080p_3.0x"]

    snap_cfg = (
        config.FAIR_PRICE_IN_OPTIMIZER,
        config.GAMING_HIGH_RES_RAM_TARGET_GB,
        config.SSD_500GB_BUDGET_LKR,
        config.NVME_PRIMARY_BONUS_BEST_PERF,
        config.BOARD_CLASS_BONUS_BEST_PERF,
        config.CASE_CLASS_BONUS_BEST_PERF,
        config.COOLING_HEADROOM_WEIGHT,
        config.COOLER_CAPACITY_WEIGHT_BEST_PERF,
    )

    ab = evaluation.run_ablation_study(
        cats,
        benchmark_entries=subset,
        ablation_ids=(
            "no_R11",
            "no_R12",
            "no_R13",
            "no_nvme_preference",
            "no_dynamic_gaming_ram",
            "no_auto_primary_ssd",
            "enable_fair_price_penalty",
        ),
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )

    # All config constants cleanly restored
    assert (
        config.FAIR_PRICE_IN_OPTIMIZER,
        config.GAMING_HIGH_RES_RAM_TARGET_GB,
        config.SSD_500GB_BUDGET_LKR,
        config.NVME_PRIMARY_BONUS_BEST_PERF,
        config.BOARD_CLASS_BONUS_BEST_PERF,
        config.CASE_CLASS_BONUS_BEST_PERF,
        config.COOLING_HEADROOM_WEIGHT,
        config.COOLER_CAPACITY_WEIGHT_BEST_PERF,
    ) == snap_cfg

    sdf = ab["summary_df"].set_index("ablation_id")
    assert len(sdf) == 7
    fp_row = sdf.loc["enable_fair_price_penalty"]
    assert int(fp_row["n_total"]) == 1
    assert int(fp_row["builds_changed"]) == 1
    assert float(fp_row["mean_suitability_delta"]) == pytest.approx(0.0, abs=1e-6)
    assert int(fp_row["overpriced_after"]) < int(fp_row["overpriced_before"])


def test_generate_audit_sheets_deterministic_and_preserves_filled_rows(tmp_path: Path) -> None:
    d1 = tmp_path / "run1"
    d2 = tmp_path / "run2"
    s1 = evaluation.generate_audit_sheets(out_dir=d1, seed=config.RANDOM_SEED)
    s2 = evaluation.generate_audit_sheets(out_dir=d2, seed=config.RANDOM_SEED)

    assert s1["matching"]["sample_n"] == config.MATCH_AUDIT_SAMPLE_N == 60
    assert s1["manual_entry"]["sample_n"] == 28
    assert s1["mobo_name_hints"]["sample_n"] == 15
    assert s1["matching"]["by_slot"] == s2["matching"]["by_slot"]
    assert len(s1["matching"]["by_slot"]) == 9  # all 9 slots stratified

    for fname in ("audit_matching_60.csv", "audit_manual_entry_20pct.csv", "audit_mobo_name_hints.csv"):
        assert (d1 / fname).read_bytes() == (d2 / fname).read_bytes(), f"{fname} not deterministic!"

    # Verify human verification columns are strictly blank
    m_df = pd.read_csv(d1 / "audit_matching_60.csv", dtype=str).fillna("")
    for col in ("auditor_match_correct", "auditor_error_type", "auditor_notes", "audit_date"):
        assert (m_df[col] == "").all()

    me_df = pd.read_csv(d1 / "audit_manual_entry_20pct.csv", dtype=str).fillna("")
    for col in ("auditor_all_fields_correct", "auditor_error_fields", "auditor_notes", "audit_date"):
        assert (me_df[col] == "").all()
    assert set(me_df["source_file"]) == set(evaluation.SPEC_MANUAL_ENTRY_FILES)

    nh_df = pd.read_csv(d1 / "audit_mobo_name_hints.csv", dtype=str).fillna("")
    assert (nh_df["derived_form_factor"].str.strip() != "").all()
    for col in ("verified_form_factor", "source_url", "matches_hint", "audit_date"):
        assert (nh_df[col] == "").all()

    # Filling one human verification cell prevents overwrite when overwrite_filled=False
    m_df.loc[0, "auditor_match_correct"] = "yes"
    m_df.to_csv(d1 / "audit_matching_60.csv", index=False)
    s3 = evaluation.generate_audit_sheets(out_dir=d1, seed=config.RANDOM_SEED, overwrite_filled=False)
    assert s3["matching"]["written"] is False
    reloaded = pd.read_csv(d1 / "audit_matching_60.csv", dtype=str).fillna("")
    assert reloaded.loc[0, "auditor_match_correct"] == "yes"


def test_real_evaluation_audit_sheets_exist_and_unmodified() -> None:
    for fname, expected_n in (
        ("audit_matching_60.csv", 60),
        ("audit_manual_entry_20pct.csv", 28),
        ("audit_mobo_name_hints.csv", 15),
    ):
        p = config.EVALUATION_DIR / fname
        assert p.is_file(), f"Missing generated audit sheet: {p}"
        df = pd.read_csv(p, dtype=str).fillna("")
        assert len(df) == expected_n


def test_summarize_human_audits_real_completed_sheets_immutable() -> None:
    """Section A.4 completed human-audit CSVs (n=103) have 0 blanks, valid URLs, and stay immutable."""
    import json

    files = (
        config.EVALUATION_DIR / "audit_matching_60.csv",
        config.EVALUATION_DIR / "audit_manual_entry_20pct.csv",
        config.EVALUATION_DIR / "audit_mobo_name_hints.csv",
    )
    before_bytes = {p: p.read_bytes() for p in files}

    summary = evaluation.summarize_human_audits()

    # Strictly read-only over immutable audit evidence CSVs
    for p, raw in before_bytes.items():
        assert p.read_bytes() == raw, f"summarize_human_audits modified immutable file {p.name}!"

    assert summary["overall"]["total_audited_n"] == 103
    assert summary["overall"]["total_blank_auditor_cells"] == 0
    assert summary["overall"]["all_complete"] is True

    m = summary["matching"]
    assert m["n"] == 60 and m["blank_auditor_cells"] == 0
    assert m["strict"]["correct"] == 58 and m["strict"]["pct"] == 96.67
    assert m["strict"]["ci_low_pct"] == 88.64 and m["strict"]["ci_high_pct"] == 99.08
    assert m["material"]["correct"] == 59 and m["material"]["pct"] == 98.33
    assert m["material"]["ci_low_pct"] == 91.14 and m["material"]["ci_high_pct"] == 99.71
    assert {e["audit_id"] for e in m["errors"]} == {"M016", "M020"}

    me = summary["manual_entry"]
    assert me["n"] == 28 and me["blank_auditor_cells"] == 0
    assert me["all_fields"]["correct"] == 25 and me["all_fields"]["pct"] == 89.29
    assert me["all_fields"]["ci_low_pct"] == 72.80 and me["all_fields"]["ci_high_pct"] == 96.29
    assert me["hardware_specs_only"]["correct"] == 28 and me["hardware_specs_only"]["pct"] == 100.0
    assert me["hardware_specs_only"]["ci_low_pct"] == 87.94 and me["hardware_specs_only"]["ci_high_pct"] == 100.0
    assert {e["audit_id"] for e in me["errors"]} == {"ME001", "ME002", "ME006"}

    # Errors found after the audit (ME008, ME023) lower the figures to report; the originals are kept beside them
    rv = me["revised_after_review"]
    assert rv["hardware_specs_only"]["correct"] == 26 and rv["hardware_specs_only"]["pct"] == 92.86
    assert rv["hardware_specs_only"]["ci_low_pct"] == 77.35 and rv["hardware_specs_only"]["ci_high_pct"] == 98.02
    assert rv["all_fields"]["correct"] == 23 and rv["all_fields"]["pct"] == 82.14
    assert rv["all_fields"]["ci_low_pct"] == 64.41 and rv["all_fields"]["ci_high_pct"] == 92.12
    assert [c["audit_id"] for c in rv["errors_missed_by_audit"]] == ["ME008", "ME023"]

    nh = summary["mobo_name_hints"]
    assert nh["n"] == 15 and nh["blank_auditor_cells"] == 0
    assert nh["valid_source_urls_count"] == 15
    assert nh["invalid_source_urls"] == []
    assert nh["accuracy"]["correct"] == 15 and nh["accuracy"]["pct"] == 100.0
    assert nh["accuracy"]["ci_low_pct"] == 79.61 and nh["accuracy"]["ci_high_pct"] == 100.0
    assert nh["derived_form_factors"] == {"Micro ATX": 15}
    assert nh["verified_form_factors"] == {"Micro ATX": 15}

    # Verify saved summary artifacts under reports/ match disk
    json_path = config.REPORTS_DIR / "data_quality_audit_summary.json"
    md_path = config.REPORTS_DIR / "data_quality_audit_summary.md"
    assert json_path.is_file() and md_path.is_file()
    saved = json.loads(json_path.read_text(encoding="utf-8"))
    assert saved == summary
    md_text = md_path.read_text(encoding="utf-8")
    assert "58 / 60" in md_text and "59 / 60" in md_text and "28 / 28" in md_text and "15 / 15" in md_text
    assert "26 / 28" in md_text and "23 / 28" in md_text


# ---------------------------------------------------------------------------
# Step 22B — Second Price Snapshot Study (Section 26.6b: 2026-11-14_1 vs 2026-12-16_1)
# ---------------------------------------------------------------------------
def test_evaluate_model_a_temporal_real_snapshots() -> None:
    """Model A S1->S2 out-of-time evaluation captures unseen 9700X accuracy, GPU drift, and RAM gate shift."""
    res = evaluation.evaluate_model_a_temporal("2026-11-14_1", "2026-12-16_1")
    assert res["old_passing_slots"] == ["cpu", "ram", "gpu"]
    assert res["new_passing_slots"] == ["cpu", "gpu"]

    tdf = res["temporal_summary_df"]
    assert {"deployed_s1_to_s2", "oof_s1_to_s2"} == set(tdf["evaluation_mode"])

    # Unseen brand-new SKU (AMD Ryzen 7 9700X) predicted cleanly inside 80% conformal interval
    assert len(res["new_sku_rows"]) == 1
    r97 = res["new_sku_rows"][0]
    assert "9700X" in r97["name"].upper()
    assert r97["actual_s2_lkr"] == 84000
    assert r97["ape_pct"] < 10.0
    assert r97["in_80_interval"] is True

    # GPU price surge caused systematic upward bias & dropped S1-OOF 80% coverage below 70%
    gpu_oof = tdf[(tdf["slot"] == "gpu") & (tdf["evaluation_mode"] == "oof_s1_to_s2")].iloc[0]
    assert float(gpu_oof["mean_bias_pct"]) > 5.0
    assert float(gpu_oof["coverage_80_pct"]) < 70.0

    # Retraining on Snapshot 2 restored GPU CV MAPE (<10%) and withheld RAM (>15.0% gate)
    gdf = res["gate_comparison_df"].set_index("slot")
    assert len(gdf) == 9
    assert bool(gdf.loc["gpu", "new_gate_passed"]) is True
    assert float(gdf.loc["gpu", "new_cv_mape"]) < 10.0
    assert bool(gdf.loc["ram", "old_gate_passed"]) is True
    assert bool(gdf.loc["ram", "new_gate_passed"]) is False
    assert float(gdf.loc["ram", "new_cv_mape"]) > config.PRICE_MODEL_MAX_MAPE


def test_compare_snapshots_real_32day_window() -> None:
    """compare_snapshots reproduces turnover, Wilcoxon drift, cheaper-shop flips, tier shifts, Model B & ML-3."""
    res = evaluation.compare_snapshots(
        "2026-11-14_1",
        "2026-12-16_1",
        include_builds=False,
    )
    assert res["gap_days"] == 32
    assert res["meets_min_days"] is True
    assert res["turnover"]["shop_a"]["old_total"] == 287
    assert res["turnover"]["shop_a"]["new_total"] == 278
    assert res["turnover"]["shop_b"]["old_total"] == 289
    assert res["turnover"]["shop_b"]["new_total"] == 279
    assert res["turnover"]["unified"]["old_total"] == 307
    assert res["turnover"]["unified"]["new_total"] == 298
    assert res["turnover"]["unified"]["added"] == 1
    assert res["turnover"]["unified"]["removed"] == 10

    # Wilcoxon signed-rank on unified retained SKUs reports zero counts & rank-biserial r
    sdf = res["slot_drift_df"].set_index("slot")
    assert len(sdf) == 9
    assert int(sdf.loc["cooler", "zero_count"]) == int(sdf.loc["cooler", "n"])
    assert float(sdf.loc["gpu", "wilcoxon_p"]) < 0.001
    assert float(sdf.loc["gpu", "rank_biserial_r"]) > 0.9
    assert float(sdf.loc["ram", "wilcoxon_p"]) < 0.001

    # Cheaper-shop flip matrix sums to 259 shared SKUs
    cs = res["cross_shop"]
    assert cs["both_shared_n"] == 259
    assert int(cs["transition_df"].to_numpy().sum()) == 259
    assert cs["strict_flip_count"] == 21

    # Tier stability: 1 cpu_gaming tier shift (Core Ultra 9 285K), 0 GPU tier shifts
    tsdf = res["tier_stability_df"].set_index("metric")
    assert int(tsdf.loc["cpu_gaming", "tier_changed_count"]) == 1
    assert int(tsdf.loc["gpu_gaming", "tier_changed_count"]) == 0
    assert int(tsdf.loc["gpu_compute", "tier_changed_count"]) == 0

    # Model B audit: 556 exact carry-over + 1 rejected new product (9700X), 0 false auto-accepts
    mb = res["model_b_audit"]
    assert mb["available"] is True
    assert mb["total_rows"] == 557
    assert mb["exact_carry_over_count"] == 556
    assert mb["non_exact_count"] == 1
    assert mb["false_auto_accepts"] == 0

    # ML-3 gate stability across both snapshots
    assert res["ml3_comparison"]["cpu_mt"]["old"]["gate_passed"] is True
    assert res["ml3_comparison"]["cpu_mt"]["new"]["gate_passed"] is True
    assert res["ml3_comparison"]["gpu_compute"]["new"]["gate_passed"] is False


def test_notebook_07_executed_cleanly_and_figures_exist() -> None:
    """Notebook 07 (Section 26.6b) is executed with zero errors, saves fig_15 & fig_16, and avoids trend claims."""
    import json

    nb_path = config.PROJECT_ROOT / "notebooks" / "07_price_snapshot_comparison.ipynb"
    assert nb_path.is_file()
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
    assert len(code_cells) >= 4
    for idx, cell in enumerate(code_cells):
        assert cell.get("execution_count") is not None, f"Notebook 07 code cell {idx} was not executed"
        errors = [o for o in cell.get("outputs", []) if o.get("output_type") == "error"]
        assert not errors, f"Notebook 07 code cell {idx} had error: {errors}"

    assert (config.REPORTS_DIR / "fig_15_snapshot_price_drift.png").is_file()
    assert (config.REPORTS_DIR / "fig_16_snapshot_temporal_ml_and_builds.png").is_file()
    nb_text = nb_path.read_text(encoding="utf-8").lower()
    assert "two points are not a trend" in nb_text
