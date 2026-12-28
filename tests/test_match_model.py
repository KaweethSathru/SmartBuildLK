"""Tests for Step 16 — Model B Product Matching Classifier (v3.6 Section 24.3.10)."""
from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

from src import config, data_loader, match_model, matching


def test_group_kfold_keeps_every_query_id_in_one_fold() -> None:
    """GroupKFold never splits candidates of the same query_id across train and test."""
    pairs_path = config.INTERIM_DIR / "match_training_pairs.csv"
    assert pairs_path.is_file(), "match_training_pairs.csv missing; run src.match_model --train first"
    pairs_df = pd.read_csv(pairs_path)
    qids = pairs_df["query_id"].to_numpy()
    splits = match_model.iter_query_group_splits(qids, n_splits=5, seed=config.RANDOM_SEED)
    assert len(splits) == 5

    seen_test_rows: list[int] = []
    for tr_idx, te_idx in splits:
        tr_q = set(qids[tr_idx].tolist())
        te_q = set(qids[te_idx].tolist())
        assert tr_q.isdisjoint(te_q), "query_id leaked across train/test fold!"
        seen_test_rows.extend(te_idx.tolist())
    assert sorted(seen_test_rows) == list(range(len(pairs_df)))


def test_hard_veto_blocks_vram_suffix_wattage_and_mobile_conflicts() -> None:
    """Hard veto blocks RTX 5060 Ti 8GB vs 16GB, suffix mismatches, wattage diffs, and laptop GPUs."""
    # Exact Section 24.3.10 requirement: 8GB vs 16GB is vetoed and never auto-accepted
    v_vram = match_model.hard_veto(
        "ASUS DUAL GEFORCE RTX 5060 TI 8GB GDDR7",
        "ASUS DUAL GEFORCE RTX 5060 TI 16GB GDDR7",
    )
    assert v_vram is not None and "vram_gb" in v_vram

    assert match_model.hard_veto("ASUS DUAL GEFORCE RTX 5060 8GB", "ASUS DUAL GEFORCE RTX 5060 TI 8GB") is not None
    assert match_model.hard_veto("AMD RYZEN 5 7600X", "AMD RYZEN 5 7600X3D") is not None
    assert match_model.hard_veto("CORSAIR CX650 650W BRONZE", "CORSAIR CX750 750W BRONZE") is not None
    assert match_model.hard_veto("INTEL CORE I5 14400", "Intel Core i5-14400F") is not None
    assert match_model.hard_veto(
        "ZOTAC GAMING GeForce RTX 5070 Ti 16GB",
        "NVIDIA GeForce RTX 5070 Ti Laptop GPU",
    ) == "mobile_gpu_conflict:desktop_vs_laptop"

    # True clean match has no veto
    assert match_model.hard_veto(
        "AMD RYZEN 7 9800X3D (UP TO 5.2 GHZ 8-CORES 16-TREADS) 96M CACHE",
        "AMD Ryzen 7 9800X3D 8-Core Processor",
    ) is None

    # End-to-end predict_decisions: RTX 5060 Ti 8GB vs 16GB is NEVER auto-accepted
    model_path = config.MODELS_DIR / f"match_model_{config.DEFAULT_SNAPSHOT_ID}.joblib"
    assert model_path.is_file()
    conflict_pairs = pd.DataFrame([
        {
            "task": "B1",
            "slot": "gpu",
            "query_id": "q_vram_test",
            "query_name": "ASUS DUAL GEFORCE RTX 5060 TI 8GB GDDR7",
            "query_brand": "asus",
            "candidate_id": "shop_a:gpu:0001",
            "candidate_name": "ASUS DUAL GEFORCE RTX 5060 TI 16GB GDDR7",
            "candidate_brand": "asus",
        },
        {
            "task": "B1",
            "slot": "gpu",
            "query_id": "q_vram_test",
            "query_name": "ASUS DUAL GEFORCE RTX 5060 TI 8GB GDDR7",
            "query_brand": "asus",
            "candidate_id": "shop_a:gpu:0002",
            "candidate_name": "MSI GEFORCE RTX 5090 32GB",
            "candidate_brand": "msi",
        },
    ])
    decisions = match_model.predict_decisions(conflict_pairs, str(model_path))
    assert not (decisions["decision"] == "auto_accept").any()
    assert decisions.loc[decisions["candidate_id"] == "shop_a:gpu:0001", "veto_reason"].iloc[0] != ""


def test_threshold_selection_reaches_target_precision_or_disables_auto_accept(tmp_path: Path) -> None:
    """OOF threshold achieves >= 0.98 precision (with >= 0.50 floor) or cleanly disables auto-accept."""
    metrics_path = config.MODELS_DIR / f"match_model_{config.DEFAULT_SNAPSHOT_ID}_metrics.json"
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    chosen = metrics["chosen_model"]
    assert chosen == "hist_gb"
    assert metrics["auto_accept_enabled"] is True
    assert metrics["auto_accept_threshold"] >= match_model.AUTO_ACCEPT_THRESHOLD_FLOOR
    assert metrics["candidates"][chosen]["overall"]["precision"] >= config.MATCH_TARGET_PRECISION
    assert metrics["candidates"][chosen]["overall"]["false_auto_accept_veto_margin"] == 0

    # Synthetic unachievable precision fixture -> auto-accept disabled
    y_noisy = np.array([1, 0, 0, 1, 0, 0, 0, 1, 0, 0])
    p_noisy = np.array([0.85, 0.92, 0.88, 0.80, 0.86, 0.30, 0.25, 0.60, 0.70, 0.10])
    t_val, enabled, reason = match_model.select_auto_accept_threshold(
        y_noisy, p_noisy, target_precision=0.98, min_floor=0.50,
    )
    assert t_val is None and enabled is False
    assert "disabled" in reason.lower()

    # Disabled model bundle must NEVER emit auto_accept
    real_bundle = joblib.load(config.MODELS_DIR / f"match_model_{config.DEFAULT_SNAPSHOT_ID}.joblib")
    disabled_bundle = dict(real_bundle)
    disabled_bundle["auto_accept_enabled"] = False
    disabled_bundle["auto_accept_threshold"] = None
    disabled_path = tmp_path / "disabled_match_model.joblib"
    joblib.dump(disabled_bundle, disabled_path)

    exact_pair = pd.DataFrame([{
        "task": "B1",
        "slot": "cpu",
        "query_id": "q_exact",
        "query_name": "AMD RYZEN 7 9800X3D (UP TO 5.2 GHZ 8-CORES 16-TREADS ) 96M CACHE",
        "query_brand": "amd",
        "candidate_id": "shop_a:cpu:0001",
        "candidate_name": "AMD RYZEN 7 9800X3D (UP TO 5.2 GHZ 8-CORES 16-TREADS ) 96M CACHE",
        "candidate_brand": "amd",
    }])
    dec = match_model.predict_decisions(exact_pair, str(disabled_path))
    assert dec["decision"].iloc[0] == "review"


def test_b1_carry_over_copies_only_verified_specs_and_keeps_new_price_and_date() -> None:
    """Auto-accepted B1 matches inherit verified specs while preserving new price/date/shop."""
    model_path = config.MODELS_DIR / f"match_model_{config.DEFAULT_SNAPSHOT_ID}.joblib"
    known_df = pd.read_csv(config.CATALOGUE_FILES["real"]["shop_a"], dtype=str).fillna("")
    # Pick a verified real CPU and blank out one optional spec (base_clock_ghz) to verify no invention
    cpu_rows = known_df[known_df["slot"] == "cpu"].copy().reset_index(drop=True)
    target_known = cpu_rows[cpu_rows["shop_product_name"].str.contains("9800X3D", case=False)].iloc[0]
    known_subset = cpu_rows.copy()
    known_subset.loc[known_subset["part_id"] == target_known["part_id"], "base_clock_ghz"] = ""

    new_queries = pd.DataFrame([{
        "part_id": "shop_b:cpu:9999",
        "slot": "cpu",
        "shop": "shop_b",
        "shop_product_name": target_known["shop_product_name"],
        "name": target_known["shop_product_name"],
        "brand": target_known["brand"],
        "price_lkr": 215000,
        "price_date": "2026-12-19",
        "socket": "",
        "cores": "",
        "threads": "",
        "processor_power_w": "",
        "base_clock_ghz": "",
        "spec_source": "",
    }])

    decisions, carried = matching.match_with_model(
        new_queries, known_subset, model_path, task="B1",
    )
    assert not decisions.empty
    top = decisions.sort_values("rank").iloc[0]
    assert top["decision"] == "auto_accept"
    assert len(carried) == 1

    row = carried.iloc[0]
    # Price, price_date, shop come strictly from the new list
    assert int(row["price_lkr"]) == 215000
    assert row["price_date"] == "2026-12-19"
    assert row["shop"] == "shop_b"
    # Verified specs & provenance carried over without inventing missing values
    assert row["socket"] == target_known["socket"]
    assert str(row["processor_power_w"]) == str(target_known["processor_power_w"])
    assert row["spec_source"] == target_known["spec_source"]
    assert row["match_method"] == "ml_classifier"
    assert int(row["match_confidence"]) == int(round(100.0 * float(top["p"])))
    assert row["base_clock_ghz"] == ""  # Never invented!


def test_training_and_predictions_are_deterministic_across_two_runs(tmp_path: Path) -> None:
    """Two independent train + predict runs produce identical training pairs, metrics, and decisions."""
    cats = {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }
    dir1 = tmp_path / "run1"
    dir2 = tmp_path / "run2"
    p1 = dir1 / "match_training_pairs.csv"
    p2 = dir2 / "match_training_pairs.csv"

    res1 = match_model.train(snapshot_id="det_check", cats=cats, pairs_out_path=p1, models_dir=dir1)
    res2 = match_model.train(snapshot_id="det_check", cats=cats, pairs_out_path=p2, models_dir=dir2)

    assert p1.read_bytes() == p2.read_bytes(), "match_training_pairs.csv is non-deterministic!"
    m1 = json.loads((dir1 / "match_model_det_check_metrics.json").read_text(encoding="utf-8"))
    m2 = json.loads((dir2 / "match_model_det_check_metrics.json").read_text(encoding="utf-8"))
    assert m1["training_pairs"].pop("pairs_path") == str(p1)
    assert m2["training_pairs"].pop("pairs_path") == str(p2)
    assert m1 == m2, "metrics JSON is non-deterministic!"
    assert res1["auto_accept_threshold"] == res2["auto_accept_threshold"]

    sample_pairs = pd.read_csv(p1).head(60)
    d1 = match_model.predict_decisions(sample_pairs, str(dir1 / "match_model_det_check.joblib"))
    d2 = match_model.predict_decisions(sample_pairs, str(dir2 / "match_model_det_check.joblib"))
    pd.testing.assert_frame_equal(d1, d2)


def test_saved_model_b_artifacts_and_schema() -> None:
    """Verify snapshot 2026-11-14_1 artifacts exist with exact Section 24.3.3 training pairs schema."""
    pairs_path = config.INTERIM_DIR / "match_training_pairs.csv"
    joblib_path = config.MODELS_DIR / f"match_model_{config.DEFAULT_SNAPSHOT_ID}.joblib"
    metrics_path = config.MODELS_DIR / f"match_model_{config.DEFAULT_SNAPSHOT_ID}_metrics.json"

    assert pairs_path.is_file()
    assert joblib_path.is_file()
    assert metrics_path.is_file()

    df = pd.read_csv(pairs_path)
    for col in ("task", "query_id", "query_name", "candidate_id", "candidate_name", "label", "label_source"):
        assert col in df.columns
    assert int(df["query_id"].nunique()) == 410
    assert int((df["label"] == 1).sum()) == 410
