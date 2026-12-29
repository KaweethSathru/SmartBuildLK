"""Out-of-sample coverage of the ML-3 and Model A 80% intervals.

Read-only with respect to the project: writes only ``reports/interval_coverage_summary.json``.
Run from the project root:  python reports/interval_coverage_eval.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import joblib

from src import config, evaluation, ml3_apply, price_model

SNAPSHOTS = ("2026-11-14_1", "2026-12-16_1")
OUT = ROOT / "reports" / "interval_coverage_summary.json"


def _metrics(name: str, sid: str) -> dict[str, Any]:
    path = config.SNAPSHOTS_DIR / sid / "models" / f"{name}_{sid}_metrics.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _month_later() -> list[dict[str, Any]]:
    df = evaluation.evaluate_model_a_temporal(*SNAPSHOTS)["temporal_summary_df"]
    df = df[df["evaluation_mode"] == "oof_s1_to_s2"]
    return df[["slot", "chosen_model", "n", "in_interval_count", "coverage_80_pct"]].to_dict("records")


def run() -> dict[str, Any]:
    # Main ML-3 check (test 2024+), plus two earlier cut-offs as a stability check.
    calls = [
        (("ml3", metric, year), ml3_apply.out_of_sample_coverage, (metric,), {"test_from_year": year})
        for metric in ml3_apply.SUPPORTED_ML3_METRICS
        for year in (config.ML3_NEWGEN_YEAR, config.ML3_NEWGEN_YEAR - 1, config.ML3_NEWGEN_YEAR - 2)
    ]
    calls.append((("month_later",), _month_later, (), {}))

    published: dict[tuple[str, str], dict[str, Any]] = {}
    for sid in SNAPSHOTS:
        cats = evaluation._load_snapshot_catalogues(sid)
        metrics = _metrics("price_model", sid)
        for slot in metrics["passing_slots"]:
            published[(sid, slot)] = metrics["slots"][slot]
            table = price_model.build_training_table(cats, slot)
            chosen = metrics["slots"][slot]["chosen_model"]
            for variant, model, repeats in (("live_model", chosen, 5), ("model_rechosen", None, 1)):
                jobs = price_model.nested_coverage_jobs(table, slot, model_name=model, outer_repeats=repeats)
                calls += [((variant, sid, slot, repeats, model), price_model._nested_fold, job, {}) for job in jobs]

    workers = max(1, min(10, (os.cpu_count() or 2) - 2))
    # Random forest and model re-selection folds are slowest, so start them first.
    calls.sort(key=lambda c: 0 if c[0][0] in ("model_rechosen", "month_later") or "random_forest" in c[0] else 1)
    results = joblib.Parallel(n_jobs=workers, batch_size=1)(joblib.delayed(f)(*a, **k) for _, f, a, k in calls)

    ml3: dict[str, Any] = {m: {"published_in_sample": _metrics(f"ml3_{m}", SNAPSHOTS[-1])["interval"],
                               "gate_passed": _metrics(f"ml3_{m}", SNAPSHOTS[-1])["gate"]["passed"],
                               "out_of_sample": {}} for m in ml3_apply.SUPPORTED_ML3_METRICS}
    folds: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    later: list[dict[str, Any]] = []
    for (key, *_), res in zip(calls, results):
        if key[0] == "ml3":
            ml3[key[1]]["out_of_sample"][f"test_from_{key[2]}"] = res
        elif key[0] == "month_later":
            later = res
        else:
            folds.setdefault(key, []).append(res)

    model_a: dict[str, Any] = {sid: {} for sid in SNAPSHOTS}
    for (sid, slot), info in published.items():
        model_a[sid][slot] = {"published_in_sample": info["interval"], "chosen_model": info["chosen_model"]}
    for (variant, sid, slot, repeats, model), rows in folds.items():
        model_a[sid][slot][variant] = price_model.summarise_nested_coverage(
            rows, outer_repeats=repeats, model_name=model)
    return {"ml3": ml3, "model_a_nested_cv": model_a, "model_a_november_intervals_on_december_prices": later}


if __name__ == "__main__":
    summary = run()
    OUT.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {OUT.name}")
