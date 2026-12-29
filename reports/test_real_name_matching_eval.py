"""Tests for the offline real-listing-name evaluation. Run: pytest reports/test_real_name_matching_eval.py"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

import real_name_matching_eval as ev

needs_originals = pytest.mark.skipif(
    not all(s["original"].is_file() for s in ev.SNAPSHOTS.values()),
    reason="git-ignored original shop files are not on this machine",
)


def _frames() -> tuple[pd.DataFrame, pd.DataFrame]:
    original = pd.DataFrame({
        "Category": ["Processor", "Storage"], "Product name": ["AMD RYZEN 5 5600", "WD Blue 4TB HDD"],
        "Brand": ["AMD", "WESTERN DIGITAL"], "Model code": ["RYZEN 5 5600", None],
        "Price": ["42,500 LKR", "30,000 LKR"], "Price date": ["2026-11-14", pd.Timestamp("2026-11-14")],
    })
    catalogue = pd.DataFrame({
        "slot": ["cpu", "hdd"], "brand": ["AMD", "WESTERN DIGITAL"], "model_code": ["RYZEN 5 5600", None],
        "price_lkr": [42500, 30000], "price_date": ["2026-11-14"] * 2,
    })
    return original, catalogue


def test_alignment_accepts_mixed_date_types_and_reports_each_mismatch() -> None:
    original, catalogue = _frames()
    assert ev.find_alignment_mismatches(original, catalogue, "2026-11-14") == []

    catalogue.loc[1, "price_lkr"] = 31000
    problems = ev.find_alignment_mismatches(original, catalogue, "2026-11-14")
    assert len(problems) == 1 and "Excel row 3" in problems[0] and "price" in problems[0]

    swapped = catalogue.iloc[::-1].reset_index(drop=True)
    assert any("category" in p for p in ev.find_alignment_mismatches(original, swapped, "2026-11-14"))
    assert "row count" in ev.find_alignment_mismatches(original, catalogue.head(1), "2026-11-14")[0]


def _pairs(rows: list[tuple[str, str, int]]) -> pd.DataFrame:
    return pd.DataFrame([{
        "query_id": q, "query_name": q, "candidate_id": f"{q}:{i}", "candidate_name": c, "label": y,
    } for i, (q, c, y) in enumerate(rows)])


def test_tune_rule_is_strict_and_never_counts_vetoed_links() -> None:
    pairs = _pairs([("alpha", "alpha one", 1), ("beta", "beta one", 1), ("gamma", "wrong", 0)])
    assert ev.tune_rule(pairs, np.array([0.95, 0.90, 0.80])) == (0.90, 0.20)
    assert ev.tune_rule(pairs, np.array([0.80, 0.70, 0.95]))[0] is None  # the wrong link scores highest
    vetoed = _pairs([("PSU 550W", "PSU 650W", 1)])
    assert ev.tune_rule(vetoed, np.array([0.99]))[0] is None


def test_summary_separates_unmatched_items_from_linkable_ones() -> None:
    decisions = pd.DataFrame({
        "query_id": ["a", "b", "c", "d"], "rank": 1, "label": [1, 1, 0, 0], "p": [0.9, 0.1, 0.8, 0.1],
        "decision": ["auto_accept", "reject", "auto_accept", "reject"], "veto_reason": "",
    })
    queries = pd.DataFrame({"query_id": list("abcd"), "truth": ["x", "y", None, None]})
    s = ev.summarise(decisions, queries)
    assert (s["linkable"], s["no_true_match"], s["top1_correct"]) == (2, 2, 2)
    assert (s["auto_correct"], s["auto_wrong"], s["auto_wrong_no_match_items"]) == (1, 1, 1)
    assert (s["wrongly_rejected"], s["correct_above_first_error"]) == (1, 1)


def test_held_out_products_never_appear_in_training_rows() -> None:
    original = pd.DataFrame({"group": [f"p{i}" for i in range(20) for _ in range(3)], "source": "original"})
    aligned = pd.DataFrame({"group": [f"p{i}" for i in range(25) for _ in range(2)], "source": "aligned"})
    jobs = ev.held_out_jobs(original, aligned, original, [("hist_gb/aligned+original", "aligned+original")], 42)
    assert sum(len(test) for _, _, test in jobs) == len(original)
    for _, train, test in jobs:
        assert set(train["group"]).isdisjoint(test["group"])
        assert {f"p{i}" for i in range(20, 25)} <= set(train["group"])


@needs_originals
def test_real_files_align_and_only_one_december_product_is_new() -> None:
    snaps = {k: ev.load_snapshot(k)["products"] for k in ev.SNAPSHOTS}
    assert {k: len(v) for k, v in snaps.items()} == {"november": 289, "december": 279}
    assert {k: (int(v["exact"].sum()), int(v["in_shop_a"].sum())) for k, v in snaps.items()} == {
        "november": (151, 269), "december": (142, 259)}
    assert len(set(snaps["december"]["group"]) - set(snaps["november"]["group"])) == 1


def test_saved_report_matches_saved_metrics() -> None:
    metrics = json.loads(ev.OUT_STEM.with_suffix(".json").read_text(encoding="utf-8"))
    assert ev.OUT_STEM.with_suffix(".md").read_text(encoding="utf-8") == ev.render_markdown(metrics)
