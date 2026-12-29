"""Offline evaluation of Model B on the original MSK Computers (Shop B) listing names.

The project catalogues use standardised names: Shop B products were mapped by hand to the
Shop A name. The two git-ignored ``*-OG.xlsx`` files keep the names as the shop listed them.
Row N of an original file and row N of the aligned Shop B catalogue are the same product, so
each (original name, aligned name) pair is a human-made ground-truth label.

Tasks
    B1  original Shop B name -> the same product in the Shop A catalogue of that snapshot
    B2  original Shop B CPU/GPU name -> its FPSHQ / Blender benchmark record

Protocol
    1. Row, category and price alignment is checked first; any mismatch stops the run.
    2. The saved Model B is scored as published (it was trained on these same products).
    3. Retraining is scored on November with 5-fold CV grouped by product. The threshold is
       chosen inside each training fold. B1 and B2 queries of one product share a fold.
    4. Models fitted on all of November are tested on December, seen and unseen items apart.

Read-only with respect to the project: writes only ``reports/real_name_matching_summary.*``
and temporary files. Run from the project root:  python reports/real_name_matching_eval.py
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import joblib
import numpy as np
import pandas as pd
from scipy.stats import binomtest
from sklearn.metrics import average_precision_score

from src import config, match_model as mm, matching, prices
from src.evaluation import _wilson_ci

SHEET = "PC Shop Inventory"
SNAPSHOTS: dict[str, dict[str, Any]] = {
    "november": {
        "id": "2026-11-14_1", "date": "2026-11-14", "rows": 289,
        "original": config.RAW_DIR / "PC_Shop_2_price-OG.xlsx",
    },
    "december": {
        "id": "2026-12-16_1", "date": "2026-12-16", "rows": 279,
        "original": config.RAW_DIR / "Shop_B_12-16-OG.xlsx",
    },
}
OUT_STEM = ROOT / "reports" / "real_name_matching_summary"

TRAIN_SETS = ("aligned", "original", "aligned+original")
CLASSIFIERS = ("logistic", "hist_gb")
MARGIN_GRID = (0.0, 0.01, 0.02, 0.05, 0.10, 0.20)
CV_SEEDS = tuple(range(config.RANDOM_SEED, config.RANDOM_SEED + 5))
BENCH_COLUMNS = {  # pool -> (slot, catalogue metric prefix)
    "fpshq_cpu": ("cpu", "cpu_gaming"), "blender_cpu": ("cpu", "cpu_mt"),
    "fpshq_gpu": ("gpu", "gpu_gaming"), "blender_gpu": ("gpu", "gpu_compute"),
}
norm = prices.normalize_product_name


class AlignmentError(RuntimeError):
    """The original and aligned files do not describe the same rows."""


# ---------------------------------------------------------------------------
# Loading and alignment
# ---------------------------------------------------------------------------
def slot_of(category: str, name: str) -> str:
    return matching.parse_storage(name)["slot"] if category == "Storage" else matching._CATEGORY_TO_SLOT[category]


def find_alignment_mismatches(original: pd.DataFrame, catalogue: pd.DataFrame, price_date: str) -> list[str]:
    """Compare row count, slot, brand, model code, price and date row by row."""
    if len(original) != len(catalogue):
        return [f"row count: original {len(original)} != aligned {len(catalogue)}"]
    problems: list[str] = []
    for i, (o, c) in enumerate(zip(original.to_dict("records"), catalogue.to_dict("records"))):
        model_o = "" if pd.isna(o["Model code"]) else str(o["Model code"]).strip()
        model_c = "" if pd.isna(c["model_code"]) else str(c["model_code"]).strip()
        checks = {
            "category": (slot_of(str(o["Category"]).strip(), str(o["Product name"])), c["slot"]),
            "brand": (str(o["Brand"]).strip(), str(c["brand"]).strip()),
            "model_code": (model_o, model_c),
            "price": (prices.parse_price_lkr(o["Price"]), int(c["price_lkr"])),
            "date": (prices.normalize_price_date(o["Price date"]), str(c["price_date"])),
            "expected_date": (prices.normalize_price_date(o["Price date"]), price_date),
        }
        problems += [
            f"Excel row {i + 2} ({o['Product name']}): {field} {a!r} != {b!r}"
            for field, (a, b) in checks.items() if a != b
        ]
    return problems


def load_snapshot(key: str) -> dict[str, Any]:
    spec = SNAPSHOTS[key]
    proc = config.SNAPSHOTS_DIR / spec["id"] / "processed"
    original = pd.read_excel(spec["original"], sheet_name=SHEET)
    shop_b = pd.read_csv(proc / "catalogue_shop_b.csv")
    shop_a = pd.read_csv(proc / "catalogue_shop_a.csv")
    problems = find_alignment_mismatches(original, shop_b, spec["date"])
    if len(original) != spec["rows"]:
        problems.insert(0, f"expected {spec['rows']} rows, found {len(original)}")
    if problems:
        raise AlignmentError(f"{key}: {len(problems)} mismatches\n" + "\n".join(problems))

    products = pd.DataFrame({
        "part_id": shop_b["part_id"], "slot": shop_b["slot"], "brand": shop_b["brand"],
        "name": original["Product name"].astype(str).str.strip(),
        "group": shop_b["shop_product_name"].map(norm),
    })
    a_names = set(shop_a["shop_product_name"].map(norm))
    products["in_shop_a"] = products["group"].isin(a_names)
    products["exact"] = products["name"].map(norm).isin(a_names)
    products["renamed"] = products["name"].map(norm) != products["group"]
    return {"products": products, "shop_a": shop_a, "shop_b": shop_b}


# ---------------------------------------------------------------------------
# Queries and labelled candidate pairs
# ---------------------------------------------------------------------------
def benchmark_pools(bench: dict[str, Any]) -> dict[str, pd.DataFrame]:
    """The same four candidate pools that ``match_model.build_training_pairs`` uses."""
    pools = {}
    for tag, (slot, _) in BENCH_COLUMNS.items():
        names = [entry[1] if slot == "cpu" else entry[0] for entry in bench[tag]]
        pools[tag] = pd.DataFrame({
            "id": [f"{tag}:{i:04d}" for i in range(len(names))], "name": names, "slot": slot,
            "brand": [mm._infer_cpu_brand(n) if slot == "cpu" else "" for n in names],
        })
    return pools


def benchmark_truth(row: pd.Series, tag: str, bench: dict[str, Any]) -> Optional[str]:
    """Verified benchmark record of a catalogue row, or None when it has no real record."""
    slot, metric = BENCH_COLUMNS[tag]
    if row[f"{metric}_type"] not in ("measured", "modelled"):
        return None
    key = str(row[f"{metric}_key"])
    if slot == "cpu":
        return key
    hit = matching._find_gpu_bench(key, bench[tag])
    return hit[0] if hit else None


def build_pairs(snap: dict[str, Any], bench: dict[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (queries, labelled candidate pairs) for B1 and B2."""
    products = snap["products"]
    pools = benchmark_pools(bench)
    queries, pairs = [], []

    b1 = products.rename(columns={"part_id": "query_id"}).assign(task="B1", pool="shop_a")
    b1["query_id"] = "B1:" + b1["query_id"]
    b1["truth"] = b1["group"].where(b1["in_shop_a"])
    queries.append(b1)
    records = snap["shop_a"][["part_id", "shop_product_name", "slot", "brand"]]
    pairs.append(mm.generate_candidate_pairs(b1[["query_id", "name", "slot", "brand"]], records, "B1"))

    for tag, (slot, _) in BENCH_COLUMNS.items():
        idx = products.index[products["slot"] == slot]
        q = products.loc[idx].rename(columns={"part_id": "query_id"}).assign(task="B2", pool=tag)
        q["query_id"] = f"B2:{tag}:" + q["query_id"]
        truths = [benchmark_truth(snap["shop_b"].loc[i], tag, bench) for i in idx]
        q["truth"] = [norm(t) if t else None for t in truths]
        queries.append(q)
        pairs.append(mm.generate_candidate_pairs(q[["query_id", "name", "slot", "brand"]], pools[tag], "B2"))

    all_q = pd.concat(queries, ignore_index=True)
    all_q["truth"] = [t if isinstance(t, str) else None for t in all_q["truth"]]
    all_p = pd.concat(pairs, ignore_index=True)
    info = all_q.set_index("query_id")
    truth = all_p["query_id"].map(info["truth"])
    all_p["label"] = (all_p["candidate_name"].map(norm) == truth).astype(int)
    all_p["group"] = all_p["query_id"].map(info["group"])
    all_p["exact"] = all_p["query_id"].map(info["exact"]).astype(bool)
    return all_q, all_p


def load_aligned_training_pairs() -> pd.DataFrame:
    """The frozen pairs the saved Model B was trained on, tagged by product."""
    path = config.SNAPSHOTS_DIR / SNAPSHOTS["november"]["id"] / "interim" / "match_training_pairs.csv"
    df = pd.read_csv(path)
    df["group"] = df["query_name"].map(norm)
    df["exact"] = df["task"] == "B1"  # every aligned B1 pair is an exact copy
    return df


# ---------------------------------------------------------------------------
# Systems under test
# ---------------------------------------------------------------------------
class FuzzyScorer:
    """Project fuzzy baseline (``token_set_ratio``), with ``token_sort_ratio`` only breaking ties."""

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        s = (0.999 * X["token_set_ratio"].to_numpy(float) + 0.001 * X["token_sort_ratio"].to_numpy(float)) / 100.0
        return np.column_stack([1.0 - s, s])


def with_features(pairs: pd.DataFrame) -> pd.DataFrame:
    """Attach ``match_model.pair_features`` once so repeated CV fits do not recompute them."""
    feats = mm.pair_features(pairs).add_prefix("f_")
    return pd.concat([pairs.reset_index(drop=True), feats], axis=1)


def features(pairs: pd.DataFrame) -> pd.DataFrame:
    return pairs[[f"f_{c}" for c in mm.ALL_FEATURE_COLUMNS]].set_axis(list(mm.ALL_FEATURE_COLUMNS), axis=1)


def fit(classifier: str, pairs: pd.DataFrame) -> Any:
    if classifier == "fuzzy":
        return FuzzyScorer()
    model = mm._make_classifier(classifier)
    model.fit(features(pairs), pairs["label"].to_numpy(int))
    return model


def decide(pairs: pd.DataFrame, model: Any, threshold: Optional[float], margin: float = config.MATCH_MARGIN_P) -> pd.DataFrame:
    """Run ``match_model.predict_decisions`` with a temporary model bundle."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "bundle.joblib"
        joblib.dump({
            "pipeline": model, "auto_accept_enabled": threshold is not None, "auto_accept_threshold": threshold,
            "reject_threshold": config.MATCH_REJECT_P, "margin_threshold": margin,
        }, path)
        return mm.predict_decisions(pairs, str(path))


def oof_scores(classifier: str, pairs: pd.DataFrame) -> np.ndarray:
    """Out-of-fold scores inside a training set, grouped by product."""
    scores = np.zeros(len(pairs))
    for tr, te in mm.iter_query_group_splits(pairs["group"].to_numpy(), n_splits=5):
        model = fit(classifier, pairs.iloc[tr])
        scores[te] = model.predict_proba(features(pairs.iloc[te]))[:, 1]
    return scores


def tune_rule(pairs: pd.DataFrame, scores: np.ndarray) -> tuple[Optional[float], float]:
    """Pick (threshold, margin) with most correct links at query precision >= target.

    Ties go to the stricter rule. Returns ``(None, margin)`` if nothing reaches the target.
    """
    work = pairs[["query_id", "query_name", "candidate_name", "label"]].assign(s=np.round(scores, 6))
    work = work.sort_values(["query_id", "s"], ascending=[True, False], kind="stable")
    top = work.groupby("query_id").head(1).set_index("query_id")
    second = work.groupby("query_id")["s"].apply(lambda v: v.iloc[1] if len(v) > 1 else 0.0)
    gap = (top["s"] - second.reindex(top.index)).round(6)
    clean = np.array([mm.hard_veto(q, c) is None for q, c in zip(top["query_name"], top["candidate_name"])])
    best: tuple[int, float, float] | None = None
    for margin in MARGIN_GRID:
        for t in sorted(set(top["s"])):
            if t < mm.AUTO_ACCEPT_THRESHOLD_FLOOR:
                continue
            accepted = (top["s"] >= t) & (gap >= margin) & clean
            n, good = int(accepted.sum()), int(top.loc[accepted, "label"].sum())
            if n and good / n >= config.MATCH_TARGET_PRECISION and (best is None or (good, t, margin) > best):
                best = (good, float(t), float(margin))
    return (best[1], best[2]) if best else (None, config.MATCH_MARGIN_P)


def calibrated_rules(classifier: str, pairs: pd.DataFrame) -> dict[str, dict[str, tuple[Optional[float], float]]]:
    """Decision rules per task: the project's own rule, and one tuned per task on real names.

    B1 is tuned only on listings without an exact Shop A name, because the pipeline links
    exact names before any matcher runs. Aligned pairs contain no renamed B1 listing, so a
    training set without original names gets the project rule only.
    """
    scores = oof_scores(classifier, pairs)
    t, _, _ = mm.select_auto_accept_threshold(pairs["label"].to_numpy(int), scores)
    rules: dict[str, dict[str, tuple[Optional[float], float]]] = {
        "project": {task: (t, config.MATCH_MARGIN_P) for task in ("B1", "B2")},
    }
    real = (pairs["source"] == "original").to_numpy()
    if real.any():
        needs_matcher = ~pairs["exact"].to_numpy(bool)
        masks = {"B1": real & (pairs["task"] == "B1").to_numpy() & needs_matcher,
                 "B2": real & (pairs["task"] == "B2").to_numpy()}
        rules["tuned"] = {task: tune_rule(pairs[m], scores[m]) for task, m in masks.items()}
    return rules


def training_rows(kind: str, original: pd.DataFrame, aligned: pd.DataFrame) -> pd.DataFrame:
    parts = {"original": [original], "aligned": [aligned], "aligned+original": [aligned, original]}[kind]
    return pd.concat(parts, ignore_index=True)


def score_split(name: str, train: pd.DataFrame, test: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Fit one classifier on ``train`` and decide ``test`` under both rules."""
    classifier = name.split("/")[0]
    rules = calibrated_rules(classifier, train)
    model = fit(classifier, train)
    out = {}
    for rule, per_task in rules.items():
        frames = [decide(test[test["task"] == task], model, *per_task[task])
                  for task in ("B1", "B2") if (test["task"] == task).any()]
        out[f"{name}/{rule}"] = pd.concat(frames, ignore_index=True)
        out[f"{name}/{rule}"].attrs["rules"] = {k: list(v) for k, v in per_task.items()}
    return out


def system_names() -> list[tuple[str, str]]:
    return [("fuzzy", "original")] + [(f"{c}/{s}", s) for s in TRAIN_SETS for c in CLASSIFIERS]


def run_parallel(batches: dict[Any, list[tuple[str, pd.DataFrame, pd.DataFrame]]]) -> dict[Any, dict[str, pd.DataFrame]]:
    """Score independent (system, train, test) jobs in worker processes; join them per batch and system."""
    workers = max(1, min(8, (os.cpu_count() or 2) - 2))
    flat = [(tag, job) for tag, jobs in batches.items() for job in jobs]
    results = joblib.Parallel(n_jobs=workers)(joblib.delayed(score_split)(*job) for _, job in flat)
    collected: dict[Any, dict[str, list[pd.DataFrame]]] = {tag: {} for tag in batches}
    for (tag, _), result in zip(flat, results):
        for key, frame in result.items():
            collected[tag].setdefault(key, []).append(frame)
    out: dict[Any, dict[str, pd.DataFrame]] = {}
    for tag, systems in collected.items():
        out[tag] = {key: pd.concat(frames, ignore_index=True) for key, frames in systems.items()}
        for key, frames in systems.items():
            if len(frames) == 1:
                out[tag][key].attrs["rules"] = frames[0].attrs["rules"]
    return out


def held_out_jobs(
    original: pd.DataFrame, aligned: pd.DataFrame, test: pd.DataFrame, systems: list[tuple[str, str]], seed: int,
) -> list[tuple[str, pd.DataFrame, pd.DataFrame]]:
    """Five folds by product: no product in a test fold appears in its training rows."""
    jobs = []
    for tr, te in mm.iter_query_group_splits(original["group"].to_numpy(), n_splits=5, seed=seed):
        held_out = set(original.iloc[te]["group"])
        kept_aligned = aligned[~aligned["group"].isin(held_out)]
        for name, kind in systems:
            train = training_rows(kind, original.iloc[tr], kept_aligned)
            assert held_out.isdisjoint(train["group"])
            jobs.append((name, train, test[test["group"].isin(held_out)]))
    return jobs


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def summarise(decisions: pd.DataFrame, queries: pd.DataFrame) -> dict[str, Any]:
    """Query-level results. ``linkable`` = a true record exists; the rest must not be linked."""
    ids = set(queries["query_id"])
    d = decisions[decisions["query_id"].isin(ids)]
    linkable = set(queries.loc[queries["truth"].notna(), "query_id"])
    top = d[d["rank"] == 1]
    link, other = top[top["query_id"].isin(linkable)], top[~top["query_id"].isin(linkable)]
    accepted = top["decision"] == "auto_accept"
    good, n_acc = int(top.loc[accepted, "label"].sum()), int(accepted.sum())
    y = d["label"].to_numpy(int)
    ranked = top[top["veto_reason"] == ""].sort_values("p", ascending=False)
    worst_error = ranked.loc[ranked["label"] == 0, "p"].max() if (ranked["label"] == 0).any() else -1.0
    return {
        "queries": len(ids), "linkable": len(linkable), "no_true_match": len(ids - linkable),
        "in_top_k": int(d[d["query_id"].isin(linkable)].groupby("query_id")["label"].max().sum()) if linkable else 0,
        "top1_correct": int(link["label"].sum()),
        "auto_correct": good, "auto_wrong": n_acc - good,
        "auto_wrong_no_match_items": int((other["decision"] == "auto_accept").sum()),
        "auto_precision": _wilson_ci(good, n_acc) if n_acc else None,
        # Threshold-free: correct links scored above the highest-scored wrong link (hindsight, not a usable rule).
        "correct_above_first_error": int(((ranked["label"] == 1) & (ranked["p"] > worst_error)).sum()),
        "sent_to_review": int((link["decision"] == "review").sum()),
        "wrongly_rejected": int((link["decision"] == "reject").sum()),
        "pr_auc": round(float(average_precision_score(y, d["p"])), 4) if 0 < y.sum() < len(y) else None,
    }


def subsets(queries: pd.DataFrame, task: str, seen: Optional[set[str]] = None) -> dict[str, pd.DataFrame]:
    q = queries[queries["task"] == task]
    if task == "B1":
        out = {"all": q, "exact_name": q[q["exact"]], "not_exact": q[~q["exact"]]}
    else:
        out = {"all": q, "cpu": q[q["slot"] == "cpu"], "gpu": q[q["slot"] == "gpu"], "renamed": q[q["renamed"]]}
    if seen is not None:
        out["seen_in_november"] = q[q["group"].isin(seen)]
        out["new_in_december"] = q[~q["group"].isin(seen)]
    return out


def report_block(results: dict[str, pd.DataFrame], queries: pd.DataFrame, seen: Optional[set[str]] = None) -> dict[str, Any]:
    return {
        task: {sub: {name: summarise(d, q) for name, d in results.items()}
               for sub, q in subsets(queries, task, seen).items()}
        for task in ("B1", "B2")
    }


def paired_test(a: pd.DataFrame, b: pd.DataFrame, queries: pd.DataFrame) -> dict[str, Any]:
    """Exact McNemar test on 'linked correctly without review', same linkable queries."""
    ids = queries.loc[queries["truth"].notna(), "query_id"]

    def ok(d: pd.DataFrame) -> pd.Series:
        t = d[d["rank"] == 1].set_index("query_id")
        return ((t["decision"] == "auto_accept") & (t["label"] == 1)).reindex(ids)

    x, y = ok(a), ok(b)
    only_a, only_b = int((x & ~y).sum()), int((~x & y).sum())
    n = only_a + only_b
    return {"n": len(ids), "only_first": only_a, "only_second": only_b,
            "p_value": float(f"{binomtest(only_a, n).pvalue:.2g}") if n else 1.0}


def error_list(d: pd.DataFrame, queries: pd.DataFrame) -> list[dict[str, Any]]:
    """Every query that was not handled correctly without a human."""
    t = d[d["rank"] == 1].merge(queries[["query_id", "truth"]], on="query_id")
    linkable = t["truth"].notna()
    bad = (linkable & ~((t["decision"] == "auto_accept") & (t["label"] == 1))) | (~linkable & (t["decision"] == "auto_accept"))
    return [{
        "query_id": r.query_id, "listing": r.query_name, "top_candidate": r.candidate_name,
        "top_is_correct": bool(r.label), "p": float(r.p), "veto": r.veto_reason, "decision": r.decision,
    } for r in t[bad].itertuples()]


def exact_name_counts(products: pd.DataFrame) -> dict[str, Any]:
    by_slot = products.groupby("slot").agg(products=("name", "size"), linkable=("in_shop_a", "sum"), exact=("exact", "sum"))
    wrong = products[products["exact"] & products["renamed"]]
    n, k = int(products["in_shop_a"].sum()), int(products["exact"].sum())
    return {
        "products": len(products), "linkable": n, "linked_by_exact_name": k, "wrong_links": len(wrong),
        "share": _wilson_ci(k, n), "renamed_in_alignment": int(products["renamed"].sum()),
        "by_slot": {s: {c: int(v) for c, v in r.items()} for s, r in by_slot.to_dict("index").items()},
    }


def rule_based_b2(queries: pd.DataFrame, bench: dict[str, Any]) -> dict[str, Any]:
    """The production rule-based benchmark matcher applied to the original names."""
    out: dict[str, dict[str, int]] = {}
    for tag, (slot, metric) in BENCH_COLUMNS.items():
        res = {"linkable": 0, "correct": 0, "wrong": 0}
        for r in queries[queries["pool"] == tag].itertuples():
            if slot == "cpu":
                hit = matching.match_cpu_benchmarks(matching.extract_cpu_model_name(r.name), bench).get(f"{metric}_key")
            else:
                chip = matching.parse_gpu(r.name)["gpu_model"]
                found = matching._find_gpu_bench(chip, bench[tag]) if chip else None
                hit = found[0] if found else None
            res["linkable"] += isinstance(r.truth, str)
            res["correct"] += bool(hit) and norm(hit) == r.truth
            res["wrong"] += bool(hit) and norm(hit) != r.truth
        out[tag] = res
    return out


# ---------------------------------------------------------------------------
# Main run
# ---------------------------------------------------------------------------
def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run() -> tuple[dict[str, Any], dict[str, Any]]:
    snaps = {k: load_snapshot(k) for k in SNAPSHOTS}  # raises AlignmentError before any scoring
    bench = matching._load_benchmark_tables()
    data = {k: build_pairs(s, bench) for k, s in snaps.items()}
    aligned = with_features(load_aligned_training_pairs().assign(source="aligned"))
    nov_q, nov_p = data["november"][0], with_features(data["november"][1].assign(source="original"))
    dec_q, dec_p = data["december"][0], with_features(data["december"][1].assign(source="original"))
    saved_path = config.SNAPSHOTS_DIR / SNAPSHOTS["november"]["id"] / "models" / f"match_model_{SNAPSHOTS['november']['id']}.joblib"

    first = run_parallel({
        "nov": held_out_jobs(nov_p, aligned, nov_p, system_names(), config.RANDOM_SEED),
        # December: fitted once on all of November.
        "dec": [(name, training_rows(kind, nov_p, aligned), dec_p) for name, kind in system_names()],
    })
    nov, dec = first["nov"], first["dec"]
    dec["saved_model_b"] = mm.predict_decisions(dec_p, str(saved_path))
    nov["saved_model_b"] = mm.predict_decisions(nov_p, str(saved_path))

    # Winner by the project's own criterion (match_model.train): auto-accept enabled, then PR-AUC, then top-1.
    def cv_key(name: str) -> tuple[int, float, int]:
        d = nov[f"{name}/project"]
        s = summarise(d, nov_q)
        return (int((d["decision"] == "auto_accept").any()), s["pr_auc"], s["top1_correct"])

    ranking = {n: cv_key(n) for n, kind in system_names() if n != "fuzzy" and kind != "aligned"}
    winner = max(ranking, key=ranking.get)

    finalists = [("fuzzy", "original"), (winner, dict(system_names())[winner])]

    # Second look at the finalists: December items held out by product, and other fold assignments.
    seen = set(snaps["november"]["products"]["group"])
    second = run_parallel(
        {"dec_held": held_out_jobs(nov_p, aligned, dec_p, finalists, config.RANDOM_SEED)}
        | {seed: held_out_jobs(nov_p, aligned, nov_p, finalists, seed) for seed in CV_SEEDS[1:]})
    dec_held = second["dec_held"]
    stability: dict[str, dict[str, list[int]]] = {}
    for seed in CV_SEEDS:
        res = nov if seed == config.RANDOM_SEED else second[seed]
        for task, sub in (("B1", "not_exact"), ("B2", "all")):
            q = subsets(nov_q, task)[sub]
            for key in ("fuzzy/project", "fuzzy/tuned", f"{winner}/project", f"{winner}/tuned"):
                s = summarise(res[key], q)
                cell = stability.setdefault(f"{task}/{sub}/{key}", {"auto_correct": [], "auto_wrong": []})
                cell["auto_correct"].append(s["auto_correct"])
                cell["auto_wrong"].append(s["auto_wrong"])

    tests = {}
    for task, sub in (("B1", "not_exact"), ("B2", "all")):
        q = subsets(nov_q, task)[sub]
        for first, second in (("fuzzy/tuned", "saved_model_b"), ("fuzzy/tuned", f"{winner}/project"),
                              ("fuzzy/tuned", f"{winner}/tuned"), (f"{winner}/project", "saved_model_b")):
            tests[f"{task}/{sub}: {first} vs {second}"] = paired_test(nov[first], nov[second], q)

    new = sorted(set(snaps["december"]["products"]["group"]) - seen)
    summary = {
        "inputs_sha256": {k: _sha256(s["original"]) for k, s in SNAPSHOTS.items()} | {"saved_model_b": _sha256(saved_path)},
        "alignment": {k: {"rows": len(s["products"]), "mismatches": 0} for k, s in snaps.items()},
        "exact_name": {k: exact_name_counts(s["products"]) for k, s in snaps.items()},
        "december_products_new_since_november": new,
        "december_products_with_changed_listing_name": int(sum(
            n not in set(snaps["november"]["products"]["name"].map(norm))
            for n in snaps["december"]["products"].query("group in @seen")["name"].map(norm))),
        "retrained_winner": winner, "retrained_ranking": {k: list(v) for k, v in ranking.items()},
        "december_rules": {k: v.attrs.get("rules") for k, v in dec.items() if v.attrs.get("rules")},
        "november": report_block(nov, nov_q),
        "december": report_block(dec, dec_q, seen),
        "december_seen_products_held_out": report_block(dec_held, dec_q[dec_q["group"].isin(seen)]),
        "rule_based_b2": {k: rule_based_b2(d[0], bench) for k, d in data.items()},
        "paired_tests_november": tests,
        "cv_seed_stability": {"seeds": list(CV_SEEDS), "results": stability},
        "errors_november": {
            k: error_list(nov[k], nov_q) for k in ("saved_model_b", "fuzzy/tuned", f"{winner}/project", f"{winner}/tuned")},
    }
    return summary, {"nov": nov, "dec": dec, "nov_q": nov_q, "dec_q": dec_q}


# ---------------------------------------------------------------------------
# Markdown report (built only from the saved JSON)
# ---------------------------------------------------------------------------
def render_markdown(r: dict[str, Any]) -> str:
    winner = r["retrained_winner"]
    rows = [
        ("Fuzzy, project rule", "fuzzy/project"), ("Fuzzy, tuned rule", "fuzzy/tuned"),
        ("Saved Model B (as published)", "saved_model_b"),
        ("Saved recipe, product held out", "hist_gb/aligned/project"),
        ("Retrained, project rule", f"{winner}/project"), ("Retrained, tuned rule", f"{winner}/tuned"),
    ]
    head = ("| Method | True record ranked first | Correct automatic links | Wrong automatic links "
            "| Sent to review | Wrongly rejected | PR-AUC |\n|---|---|---|---|---|---|---|")

    def table(period: str, task: str, sub: str) -> str:
        block, lines = r[period][task][sub], [head]
        for label, key in rows:
            m = block.get(key)
            # The "held out" row only exists for November; the December fit used every November product.
            if m is None or (period == "december" and key == "hist_gb/aligned/project"):
                continue
            n = m["linkable"]
            lines.append(f"| {label} | {m['top1_correct']}/{n} | {m['auto_correct']}/{n} | {m['auto_wrong']} "
                         f"| {m['sent_to_review']} | {m['wrongly_rejected']} | {m['pr_auc']:.3f} |")
        return "\n".join(lines)

    ex_n, ex_d = r["exact_name"]["november"], r["exact_name"]["december"]
    slots = "\n".join(
        f"| {s} | {v['products']} | {v['linkable']} | {v['exact']} | {ex_d['by_slot'][s]['linkable']} | {ex_d['by_slot'][s]['exact']} |"
        for s, v in ex_n["by_slot"].items())
    b1, b2 = r["november"]["B1"]["not_exact"], r["november"]["B2"]["all"]
    saved, fuzzy, new = b1["saved_model_b"], b1["fuzzy/tuned"], b1[f"{winner}/project"]
    st = r["cv_seed_stability"]["results"]

    def span(key: str, field: str) -> str:
        lo, hi = min(st[key][field]), max(st[key][field])
        return str(lo) if lo == hi else f"{lo} to {hi}"

    def test(task: str, pair: str) -> dict[str, Any]:
        return r["paired_tests_november"][f"{task}: {pair}"]

    t1 = test("B1/not_exact", "fuzzy/tuned vs saved_model_b")
    t2 = test("B1/not_exact", f"fuzzy/tuned vs {winner}/project")
    t3 = test("B1/not_exact", f"{winner}/project vs saved_model_b")
    rb = {k: [sum(v[f] for v in r["rule_based_b2"][k].values()) for f in ("correct", "linkable", "wrong")] for k in r["rule_based_b2"]}
    new_b1 = r["december"]["B1"]["new_in_december"]
    new_b2 = r["december"]["B2"]["new_in_december"]
    wrong = "\n".join(
        f"| {label} | {e['query_id'][:2]} | {e['listing']} | {e['top_candidate']} |"
        for label, key in (("Fuzzy, tuned", "fuzzy/tuned"), ("Saved Model B", "saved_model_b"), ("Retrained", f"{winner}/project"))
        for e in r["errors_november"][key] if e["decision"] == "auto_accept")
    return f"""# Product matching on real shop listing names

This evaluation tests product matching on the names MSK Computers (Shop B) published, before those names were standardised to match Shop A.

## Result

**Shop-to-shop linking (B1).** Exact names link {ex_n['linked_by_exact_name']} of {ex_n['linkable']} shared products in November ({ex_n['share']['pct']:.1f}%). On the other {saved['linkable']}:

- The saved Model B links {saved['auto_correct']} correctly with {saved['auto_wrong']} wrong links, but rejects {saved['wrongly_rejected']} products that do have a match.
- A tuned fuzzy score links more ({fuzzy['auto_correct']}) but makes {fuzzy['auto_wrong']} wrong links.
- Model B retrained on original names links {new['auto_correct']} with {new['auto_wrong']} wrong links, on products it had not seen in training.

**Benchmark linking (B2).** The saved Model B links {b2['saved_model_b']['auto_correct']} of {b2['saved_model_b']['linkable']} and clearly beats fuzzy matching ({b2['fuzzy/tuned']['auto_correct']}). Retraining does not help ({b2[f'{winner}/project']['auto_correct']}).

**December adds almost no new evidence.** Only one December product is new, and every other listing name is unchanged from November.

## Data and labels

| Snapshot | Rows | Row, category, brand, model code, price or date mismatches | Names changed by the standardisation |
|---|---|---|---|
| November (`2026-11-14_1`) | {r['alignment']['november']['rows']} | {r['alignment']['november']['mismatches']} | {ex_n['renamed_in_alignment']} |
| December (`2026-12-16_1`) | {r['alignment']['december']['rows']} | {r['alignment']['december']['mismatches']} | {ex_d['renamed_in_alignment']} |

- **B1 labels are human-made:** row N of the original file and row N of the standardised catalogue are the same product.
- **B2 labels are not independent:** they are the catalogue's benchmark links, which the project's rule-based matcher made from the standardised names.
- Items with no true match stay in the test ({saved['no_true_match']} in B1, {b2['saved_model_b']['no_true_match']} in B2), so false links can be counted.

## Exact-name matching

It links **{ex_n['linked_by_exact_name']}/{ex_n['linkable']} = {ex_n['share']['pct']:.1f}%** of shared products in November (95% CI {ex_n['share']['ci_low_pct']:.1f}% to {ex_n['share']['ci_high_pct']:.1f}%) and **{ex_d['linked_by_exact_name']}/{ex_d['linkable']} = {ex_d['share']['pct']:.1f}%** in December ({ex_d['share']['ci_low_pct']:.1f}% to {ex_d['share']['ci_high_pct']:.1f}%), with {ex_n['wrong_links'] + ex_d['wrong_links']} wrong links. The published overlap of {ex_n['linkable']} and {ex_d['linkable']} products therefore depends on the manual standardisation.

| Slot | Nov products | Nov shared | Nov exact | Dec shared | Dec exact |
|---|---|---|---|---|---|
{slots}

## B1: listings without an exact Shop A name (November)

{saved['linkable']} products have a Shop A match and {saved['no_true_match']} do not. The pipeline uses a matcher only for listings like these.

{table('november', 'B1', 'not_exact')}

- **Fuzzy against the saved model:** fuzzy alone was right on {t1['only_first']} products and the saved model alone on {t1['only_second']} (exact McNemar p = {t1['p_value']:g}). Fuzzy finds more links but is less safe.
- **Retrained against the saved model:** {t3['only_first']} against {t3['only_second']} (p = {t3['p_value']:g}).
- **Retrained against fuzzy:** {t2['only_second']} against {t2['only_first']} (p = {t2['p_value']:g}), not conclusive on correct links alone.
- **Over five fold assignments:** the retrained model made {span(f'B1/not_exact/{winner}/project', 'auto_correct')} correct and {span(f'B1/not_exact/{winner}/project', 'auto_wrong')} wrong links; tuned fuzzy made {span('B1/not_exact/fuzzy/tuned', 'auto_correct')} correct and {span('B1/not_exact/fuzzy/tuned', 'auto_wrong')} wrong.
- **Why the saved model fails:** all of its B1 training pairs were exact copies, so it never saw a renamed listing.

## B2: benchmark links (November)

{table('november', 'B2', 'all')}

The rule-based matcher that production uses for B2 finds {rb['november'][0]}/{rb['november'][1]} from the original names with {rb['november'][2]} wrong (December: {rb['december'][0]}/{rb['december'][1]}). It also created the labels, so this shows only that the original names do not break it.

## December

Models were fitted on all of November and then applied to December.

**Products already seen in November, B1** (all listings, including exact names):

{table('december', 'B1', 'seen_in_november')}

The retrained model's perfect score is memory: it trained on these same products and names. With each product held out of training, it links {r['december_seen_products_held_out']['B1']['not_exact'][f'{winner}/project']['auto_correct']}/{r['december_seen_products_held_out']['B1']['not_exact'][f'{winner}/project']['linkable']} of the non-exact listings, against {r['december_seen_products_held_out']['B1']['not_exact']['fuzzy/tuned']['auto_correct']} for tuned fuzzy ({r['december_seen_products_held_out']['B1']['not_exact']['fuzzy/tuned']['auto_wrong']} wrong).

**Products already seen in November, B2:**

{table('december', 'B2', 'seen_in_november')}

**New in December:** one product, the AMD Ryzen 7 9700X. Shop A does not sell it, so the right B1 answer is no link; the saved model, tuned fuzzy and the retrained model made {new_b1['saved_model_b']['auto_wrong']}, {new_b1['fuzzy/tuned']['auto_wrong']} and {new_b1[f'{winner}/project']['auto_wrong']} wrong links. They found {new_b2['saved_model_b']['auto_correct']}, {new_b2['fuzzy/tuned']['auto_correct']} and {new_b2[f'{winner}/project']['auto_correct']} of its {new_b2['saved_model_b']['linkable']} benchmark records. One product cannot support a claim about new items.

## Wrong automatic links (November)

| Method | Task | Listing | Linked to |
|---|---|---|---|
{wrong}

None of these products has a true match in the pool searched. The hard veto does not compare model numbers, so it does not stop a link such as 7600X3D to 7500X3D.

## Method

- **Project rule:** the lowest score of at least 0.50 that reaches 98% precision on training pairs, a lead of at least 0.20 over the second candidate, and no hard veto.
- **Tuned rule:** score and lead chosen to give the most correct links at 98% precision on training listings, plus the hard veto. This is mainly for fuzzy matching, whose scores sit too close together for a 0.20 lead.
- **November:** 5-fold cross-validation grouped by product. A held-out product is removed from both the original and the standardised training pairs, and thresholds are set inside each training fold.
- **Saved recipe, product held out:** the saved model trained on these same products. This row repeats its training data and classifier without them.
- **Retrained model:** `{winner}` (classifier / training names), the best of four by the project's own criterion, PR-AUC. Training on standardised and original names together is almost equal. All variants are in the JSON file.

## Limits

- All renamed listings come from one shop and one manual standardisation. Many changes repeat, such as adding "Power Supply", so results for another shop could be lower.
- The retrained model was chosen from four variants on the same November folds, which can make its result slightly optimistic.
- Zero wrong links among {saved['no_true_match']} unmatched listings is weak evidence of safety.
- No production model, catalogue or snapshot was changed.

Reproduce: `python reports/real_name_matching_eval.py` (needs the two git-ignored original files in `data/raw/`). Add `--render` to rebuild this page from the JSON.
"""


def main(argv: Optional[list[str]] = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    json_path, md_path = OUT_STEM.with_suffix(".json"), OUT_STEM.with_suffix(".md")
    if "--render" not in args:
        try:
            result, _ = run()
        except AlignmentError as exc:
            sys.exit(f"STOPPED before scoring. {exc}")
        json_path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    md_path.write_text(render_markdown(json.loads(json_path.read_text(encoding="utf-8"))), encoding="utf-8", newline="\n")
    print(f"Wrote {json_path.name} and {md_path.name}")


if __name__ == "__main__":
    # Run through the importable module so worker processes can unpickle FuzzyScorer.
    import real_name_matching_eval

    real_name_matching_eval.main()
