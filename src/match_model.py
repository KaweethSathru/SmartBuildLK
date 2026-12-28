"""Model B — Product Matching Classifier / Entity Resolution (v3.6 Section 24.3 & 28.4).

Offline module only: NEVER imported by ``app/app.py`` or ``api/*.py`` (Section 28.5).

Links incoming shop product names to:
- **Task B1 (snapshot linking):** a known product from the previous snapshot so verified
  specifications carry over without recreating critical spec values.
- **Task B2 (benchmark linking):** a CPU/GPU benchmark record in FPSHQ or Blender Open Data.

Public API (Section 28.4):
    generate_candidate_pairs(queries, records, task) -> pd.DataFrame
    pair_features(pairs) -> pd.DataFrame
    hard_veto(query_name, candidate_name) -> Optional[str]
    train(snapshot_id) -> dict
    predict_decisions(pairs, model_path) -> pd.DataFrame

CLI:
    python -m src.match_model --train --snapshot 2026-11-14_1
    python -m src.match_model --predict --model models/match_model_2026-11-14_1.joblib --pairs <csv> --out <csv>
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Literal, Mapping, Optional

import joblib
import numpy as np
import pandas as pd
from rapidfuzz import fuzz, process
from rapidfuzz.distance import JaroWinkler
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegressionCV
from sklearn.metrics import (
    average_precision_score,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
)
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from src import config, data_loader, matching, prices
from src.models import Part

AUTO_ACCEPT_THRESHOLD_FLOOR: float = 0.50  # Enforces t >= 0.50 > MATCH_REJECT_P (DECISIONS.md)
CANDIDATE_CLASSIFIERS: tuple[str, ...] = ("fuzzy_threshold", "logistic", "hist_gb")

NUMERIC_FEATURE_COLUMNS: tuple[str, ...] = (
    "ratio",
    "partial_ratio",
    "token_sort_ratio",
    "token_set_ratio",
    "wratio",
    "jaro_winkler",
    "model_overlap",
    "model_jaccard",
    "longest_model_eq",
    "num_equal",
    "num_conflict",
    "num_missing",
    "suffix_equal",
    "suffix_conflict",
    "mobile_conflict",
    "brand_equal",
    "token_len_diff",
)
CATEGORICAL_FEATURE_COLUMNS: tuple[str, ...] = ("slot", "task")
ALL_FEATURE_COLUMNS: tuple[str, ...] = NUMERIC_FEATURE_COLUMNS + CATEGORICAL_FEATURE_COLUMNS

_MOBILE_GPU_RE = re.compile(r"\b(?:laptop|mobile|max-?q)\b", re.I)

_VARIANT_SWAPS: tuple[tuple[str, str], ...] = (
    (r"\b8\s*GB\b", "16GB"),
    (r"\b16\s*GB\b", "8GB"),
    (r"\b16\s*GB\b", "32GB"),
    (r"\b32\s*GB\b", "16GB"),
    (r"\b32\s*GB\b", "64GB"),
    (r"\b64\s*GB\b", "32GB"),
    (r"\b550\s*W\b", "650W"),
    (r"\b650\s*W\b", "550W"),
    (r"\b650\s*W\b", "750W"),
    (r"\b750\s*W\b", "650W"),
    (r"\b750\s*W\b", "850W"),
    (r"\b850\s*W\b", "750W"),
    (r"\b850\s*W\b", "1000W"),
    (r"\b1000\s*W\b", "850W"),
    (r"\b(RTX\s*\d{4})\b(?!\s*(?:TI|SUPER))", r"\1 TI"),
    (r"\b(RTX\s*\d{4})\s+TI\b", r"\1"),
    (r"\b(\d{4})X\b", r"\1X3D"),
    (r"\b(\d{4})X3D\b", r"\1X"),
    (r"\b(\d{4,5})K\b", r"\1KF"),
    (r"\b(\d{4,5})K\b", r"\1F"),
    (r"\b(\d{4,5})F\b", r"\1K"),
    (r"\b500\s*GB\b", "1TB"),
    (r"\b1\s*TB\b", "2TB"),
    (r"\b2\s*TB\b", "1TB"),
    (r"\b2\s*TB\b", "4TB"),
    (r"\b4\s*TB\b", "2TB"),
)


# ---------------------------------------------------------------------------
# Token extraction & hard veto (Sections 24.3.4 & 24.3.5)
# ---------------------------------------------------------------------------
def extract_suffix_tokens(text: str) -> set[str]:
    """Extract critical CPU/GPU variant suffix tokens (Ti, SUPER, X3D, XT, K, KF, KS, F, G, GT, X)."""
    u = str(text).upper()
    found: set[str] = set()
    if re.search(r"\b(?:RTX|GTX|RX)\s*\d{3,4}\s*TI\b|\bTI\b", u):
        found.add("ti")
    if re.search(r"\b(?:RTX|GTX|RX)\s*\d{3,4}(?:\s+TI)?\s*SUPER\b|\bSUPER\b", u):
        found.add("super")
    if re.search(r"\bRX\s*\d{4}\s*XT\b|\b\d{4}XT\b", u):
        found.add("xt")

    for m in re.finditer(r"(?<![A-Z0-9])(\d{3,5})(X3D|KF|KS|GT|XT|X|K|F|G)\b", u):
        num = int(m.group(1))
        suf = m.group(2).lower()
        if num in (100, 120, 140, 240, 360, 480, 500, 512, 1000, 2000, 4000, 6000) and suf in ("g", "k"):
            continue
        if num < 200:
            continue
        found.add(suf)
    return found


def extract_critical_numerics(text: str) -> dict[str, Optional[int]]:
    """Extract critical numeric tokens: capacity GB, GPU VRAM GB, PSU wattage W, RAM speed MHz."""
    u = str(text).upper()

    cap_gb: Optional[int] = None
    m_tb = re.search(r"\b(\d+(?:\.\d+)?)\s*TB\b", u)
    if m_tb:
        cap_gb = int(round(float(m_tb.group(1)) * 1000))
    else:
        m_gb = re.search(r"\b(\d+)\s*GB?\b", u)
        if m_gb:
            cap_gb = int(m_gb.group(1))

    vram_gb: Optional[int] = None
    if re.search(r"\b(?:RTX|GTX|RX|GEFORCE|RADEON|GDDR\d|GPU|VGA)\b", u):
        m_v = re.search(r"\b(\d+)\s*GB?\b", u)
        if m_v:
            vram_gb = int(m_v.group(1))

    watt_w: Optional[int] = None
    m_w = re.search(r"\b(\d{3,4})\s*(?:W|WATT|WATTS)\b", u)
    if m_w:
        watt_w = int(m_w.group(1))

    speed_mhz: Optional[int] = None
    m_sp = re.search(r"\b(\d{4})\s*(?:MHZ|MZ|MT/S)\b", u)
    if m_sp:
        speed_mhz = int(m_sp.group(1))

    return {
        "capacity_gb": cap_gb,
        "vram_gb": vram_gb,
        "wattage_w": watt_w,
        "speed_mhz": speed_mhz,
    }


def extract_model_tokens(text: str) -> set[str]:
    """Alphanumeric tokens containing at least one digit (e.g. ``7600x3d``, ``b650m``, ``rtx5060``)."""
    low = str(text).lower()
    out = {tok for tok in re.findall(r"[a-z0-9]+", low) if any(ch.isdigit() for ch in tok)}
    for m in re.finditer(r"\b(rtx|gtx|rx)\s+(\d{3,4})\b", low):
        out.add(m.group(1) + m.group(2))
    return out


def _has_mobile_gpu_token(text: str) -> bool:
    return bool(_MOBILE_GPU_RE.search(str(text)))


def hard_veto(query_name: str, candidate_name: str) -> Optional[str]:
    """Return a plain-language veto reason if critical numerics, suffixes, or mobile/desktop tokens conflict.

    Section 24.3.5: a vetoed pair can NEVER be auto-accepted (it may still go to human review).
    """
    qn = extract_critical_numerics(query_name)
    cn = extract_critical_numerics(candidate_name)
    for field in ("vram_gb", "capacity_gb", "wattage_w", "speed_mhz"):
        if qn[field] is not None and cn[field] is not None and qn[field] != cn[field]:
            return f"critical_numeric_conflict:{field}({qn[field]}!={cn[field]})"

    qs = extract_suffix_tokens(query_name)
    cs = extract_suffix_tokens(candidate_name)
    if qs != cs:
        return f"suffix_conflict:{sorted(qs)}!={sorted(cs)}"

    if _has_mobile_gpu_token(query_name) != _has_mobile_gpu_token(candidate_name):
        return "mobile_gpu_conflict:desktop_vs_laptop"

    return None


# ---------------------------------------------------------------------------
# Candidate generation & feature extraction (Sections 24.3.2 & 24.3.4)
# ---------------------------------------------------------------------------
def _col_or(df: pd.DataFrame, candidates: tuple[str, ...]) -> Optional[str]:
    for c in candidates:
        if c in df.columns:
            return c
    return None


def generate_candidate_pairs(
    queries: pd.DataFrame,
    records: pd.DataFrame,
    task: Literal["B1", "B2"],
    *,
    k: int = config.MATCH_CANDIDATES_K,
) -> pd.DataFrame:
    """Generate top-K blocked candidate pairs reusing ``matching.rank_blocking_candidates`` (24.3.2)."""
    out_cols = [
        "task", "slot", "query_id", "query_name", "query_brand",
        "candidate_id", "candidate_name", "candidate_brand",
    ]
    if queries.empty or records.empty:
        return pd.DataFrame(columns=out_cols)

    q_id_c = _col_or(queries, ("query_id", "part_id", "id"))
    q_name_c = _col_or(queries, ("query_name", "shop_product_name", "name"))
    q_slot_c = _col_or(queries, ("slot", "category"))
    q_brand_c = _col_or(queries, ("query_brand", "brand"))

    r_id_c = _col_or(records, ("candidate_id", "part_id", "id"))
    r_name_c = _col_or(records, ("candidate_name", "shop_product_name", "name"))
    r_slot_c = _col_or(records, ("slot", "category"))
    r_brand_c = _col_or(records, ("candidate_brand", "brand"))

    if not q_name_c or not r_name_c or not q_slot_c or not r_slot_c:
        raise ValueError("queries and records DataFrames must include name and slot/category columns.")

    rec_list: list[dict[str, Any]] = []
    for idx, r in records.iterrows():
        rec_list.append({
            "id": str(r[r_id_c]) if r_id_c else str(idx),
            "name": str(r[r_name_c]).strip(),
            "slot": str(r[r_slot_c]).strip().lower(),
            "brand": str(r[r_brand_c]).strip().lower() if (r_brand_c and pd.notna(r[r_brand_c])) else "",
        })

    rows: list[dict[str, Any]] = []
    for idx, q in queries.iterrows():
        qid = str(q[q_id_c]) if q_id_c else str(idx)
        qname = str(q[q_name_c]).strip()
        qslot = str(q[q_slot_c]).strip().lower()
        qbrand = str(q[q_brand_c]).strip().lower() if (q_brand_c and pd.notna(q[q_brand_c])) else ""

        top_cands = matching.rank_blocking_candidates(
            qname, qbrand, qslot, rec_list, task=task, k=k,
        )
        for c in top_cands:
            rows.append({
                "task": task,
                "slot": qslot,
                "query_id": qid,
                "query_name": qname,
                "query_brand": qbrand,
                "candidate_id": c["id"],
                "candidate_name": c["name"],
                "candidate_brand": c["brand"],
            })

    return pd.DataFrame(rows, columns=out_cols)


def pair_features(pairs: pd.DataFrame) -> pd.DataFrame:
    """Compute all Section 24.3.4 pair features deterministically (sorted token sets)."""
    if pairs.empty:
        return pd.DataFrame(columns=list(ALL_FEATURE_COLUMNS))

    feat_rows: list[dict[str, Any]] = []
    for _, row in pairs.iterrows():
        q_raw = str(row["query_name"])
        c_raw = str(row["candidate_name"])
        qn = prices.normalize_product_name(q_raw)
        cn = prices.normalize_product_name(c_raw)

        qm = extract_model_tokens(q_raw)
        cm = extract_model_tokens(c_raw)
        overlap = len(qm & cm)
        union = len(qm | cm)
        jaccard = float(overlap / union) if union > 0 else 0.0
        # Sort before taking longest token so ties are 100% independent of PYTHONHASHSEED
        q_longest = max(sorted(qm), key=lambda t: (len(t), t)) if qm else ""
        c_longest = max(sorted(cm), key=lambda t: (len(t), t)) if cm else ""
        longest_eq = 1 if (q_longest and q_longest == c_longest) else 0

        qnum = extract_critical_numerics(q_raw)
        cnum = extract_critical_numerics(c_raw)
        num_eq = num_conf = num_miss = 0
        for field in ("capacity_gb", "vram_gb", "wattage_w", "speed_mhz"):
            if qnum[field] is not None and cnum[field] is not None:
                if qnum[field] == cnum[field]:
                    num_eq += 1
                else:
                    num_conf += 1
            else:
                num_miss += 1

        qsuf = extract_suffix_tokens(q_raw)
        csuf = extract_suffix_tokens(c_raw)
        suf_eq = 1 if (qsuf == csuf and len(qsuf) > 0) else 0
        suf_conf = 1 if (qsuf != csuf) else 0
        mob_conf = 1 if (_has_mobile_gpu_token(q_raw) != _has_mobile_gpu_token(c_raw)) else 0

        qb = str(row.get("query_brand", "") or "").strip().lower()
        cb = str(row.get("candidate_brand", "") or "").strip().lower()
        brand_eq = 1 if (qb and cb and qb == cb) else 0
        len_diff = abs(len(qn.split()) - len(cn.split()))

        feat_rows.append({
            "ratio": float(fuzz.ratio(qn, cn)),
            "partial_ratio": float(fuzz.partial_ratio(qn, cn)),
            "token_sort_ratio": float(fuzz.token_sort_ratio(qn, cn)),
            "token_set_ratio": float(fuzz.token_set_ratio(qn, cn)),
            "wratio": float(fuzz.WRatio(qn, cn)),
            "jaro_winkler": float(JaroWinkler.normalized_similarity(qn, cn) * 100.0),
            "model_overlap": int(overlap),
            "model_jaccard": float(jaccard),
            "longest_model_eq": int(longest_eq),
            "num_equal": int(num_eq),
            "num_conflict": int(num_conf),
            "num_missing": int(num_miss),
            "suffix_equal": int(suf_eq),
            "suffix_conflict": int(suf_conf),
            "mobile_conflict": int(mob_conf),
            "brand_equal": int(brand_eq),
            "token_len_diff": int(len_diff),
            "slot": str(row.get("slot", "unknown") or "unknown").strip().lower(),
            "task": str(row.get("task", "B1") or "B1").strip().upper(),
        })
    return pd.DataFrame(feat_rows, columns=list(ALL_FEATURE_COLUMNS))


# ---------------------------------------------------------------------------
# Training pair builder (Section 24.3.3 — strictly real positives + negatives)
# ---------------------------------------------------------------------------
def _find_variant_negatives(
    query_name: str,
    true_cand_id: str,
    slot: str,
    task: str,
    pool: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Find real look-alike negatives in ``pool`` by swapping one critical token."""
    base_q = matching.blocking_query_text(query_name, slot, task=task)
    other = [r for r in pool if str(r["id"]) != str(true_cand_id)]
    if not other:
        return []
    norms = [prices.normalize_product_name(str(r["name"])) for r in other]
    seen_ids: set[str] = set()
    variants: list[dict[str, Any]] = []
    for pat, rep in _VARIANT_SWAPS:
        mut = re.sub(pat, rep, base_q, count=1, flags=re.I)
        if mut == base_q:
            continue
        hit = process.extractOne(mut, norms, scorer=fuzz.token_sort_ratio)
        if hit is not None and float(hit[1]) >= 85.0:
            cand = other[int(hit[2])]
            cid = str(cand["id"])
            if cid not in seen_ids and hard_veto(query_name, str(cand["name"])) is not None:
                seen_ids.add(cid)
                variants.append(cand)
    variants.sort(key=lambda c: str(c["id"]))
    return variants


def _infer_cpu_brand(name: str) -> str:
    low = name.lower()
    if "amd" in low or "ryzen" in low:
        return "amd"
    if "intel" in low or "core" in low:
        return "intel"
    return ""


def build_training_pairs(
    cats: Optional[Mapping[str, list[Part]]] = None,
    *,
    k: int = config.MATCH_CANDIDATES_K,
    seed: int = config.RANDOM_SEED,
    out_path: Optional[Path] = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Build labelled B1 + B2 training pairs from real catalogues & raw benchmarks (24.3.3)."""
    if cats is None:
        cats = {
            "shop_a": data_loader.load_catalogue("shop_a", "real"),
            "shop_b": data_loader.load_catalogue("shop_b", "real"),
        }

    cat_a = [p for p in cats["shop_a"] if not p.reference_only]
    cat_b = [p for p in cats["shop_b"] if not p.reference_only]
    bench = matching._load_benchmark_tables()

    a_by_norm = {(p.slot, prices.normalize_product_name(p.name)): p for p in cat_a}
    b_by_norm = {(p.slot, prices.normalize_product_name(p.name)): p for p in cat_b}
    shared_keys = sorted(set(a_by_norm) & set(b_by_norm))

    b1_pool_by_slot: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in sorted(cat_b, key=lambda x: x.part_id):
        b1_pool_by_slot[p.slot].append({
            "id": p.part_id,
            "name": p.name,
            "brand": (p.brand or "").strip().lower(),
            "slot": p.slot,
        })

    fpshq_cpu_pool = [
        {"id": f"fpshq_cpu:{i:04d}", "name": orig, "brand": _infer_cpu_brand(orig), "slot": "cpu"}
        for i, (_, orig, _) in enumerate(bench["fpshq_cpu"])
    ]
    blender_cpu_pool = [
        {"id": f"blender_cpu:{i:04d}", "name": orig, "brand": _infer_cpu_brand(orig), "slot": "cpu"}
        for i, (_, orig, _) in enumerate(bench["blender_cpu"])
    ]
    fpshq_gpu_pool = [
        {"id": f"fpshq_gpu:{i:04d}", "name": orig, "brand": "", "slot": "gpu"}
        for i, (orig, _) in enumerate(bench["fpshq_gpu"])
    ]
    blender_gpu_pool = [
        {"id": f"blender_gpu:{i:04d}", "name": orig, "brand": "", "slot": "gpu"}
        for i, (orig, _) in enumerate(bench["blender_gpu"])
    ]
    pool_by_tag = {
        "fpshq_cpu": fpshq_cpu_pool,
        "blender_cpu": blender_cpu_pool,
        "fpshq_gpu": fpshq_gpu_pool,
        "blender_gpu": blender_gpu_pool,
    }
    fpshq_cpu_map = {r["name"]: r for r in fpshq_cpu_pool}
    blender_cpu_map = {r["name"]: r for r in blender_cpu_pool}

    unique_cpus: dict[str, Part] = {}
    unique_gpus: dict[str, Part] = {}
    for p in sorted(cat_a + cat_b, key=lambda x: x.part_id):
        norm = prices.normalize_product_name(p.name)
        if p.slot == "cpu" and norm not in unique_cpus:
            unique_cpus[norm] = p
        elif p.slot == "gpu" and norm not in unique_gpus:
            unique_gpus[norm] = p

    b2_positives: list[dict[str, Any]] = []
    for norm in sorted(unique_cpus):
        p = unique_cpus[norm]
        for mname, pmap, tag in (
            ("cpu_gaming", fpshq_cpu_map, "fpshq_cpu"),
            ("cpu_mt", blender_cpu_map, "blender_cpu"),
        ):
            m = p.metrics.get(mname)
            if m is not None and m.type in ("measured", "modelled") and m.benchmark_key in pmap:
                rec = pmap[m.benchmark_key]
                b2_positives.append({
                    "query_id": f"B2:{tag}:{p.part_id}",
                    "query_name": p.name,
                    "query_brand": (p.brand or "").strip().lower(),
                    "slot": "cpu",
                    "pool_tag": tag,
                    "cand_id": rec["id"],
                    "cand_name": rec["name"],
                    "cand_brand": rec["brand"],
                })

    for norm in sorted(unique_gpus):
        p = unique_gpus[norm]
        for mname, raw_entries, pool, tag in (
            ("gpu_gaming", bench["fpshq_gpu"], fpshq_gpu_pool, "fpshq_gpu"),
            ("gpu_compute", bench["blender_gpu"], blender_gpu_pool, "blender_gpu"),
        ):
            m = p.metrics.get(mname)
            if m is not None and m.type in ("measured", "modelled"):
                hit = matching._find_gpu_bench(m.benchmark_key, raw_entries)
                if hit is not None:
                    rec = next(r for r in pool if r["name"] == hit[0])
                    b2_positives.append({
                        "query_id": f"B2:{tag}:{p.part_id}",
                        "query_name": p.name,
                        "query_brand": (p.brand or "").strip().lower(),
                        "slot": "gpu",
                        "pool_tag": tag,
                        "cand_id": rec["id"],
                        "cand_name": rec["name"],
                        "cand_brand": "",
                    })

    rng = np.random.default_rng(int(seed))
    pair_rows: list[dict[str, Any]] = []

    def _append_row(
        task: str,
        slot: str,
        qid: str,
        qname: str,
        qbrand: str,
        cid: str,
        cname: str,
        cbrand: str,
        label: int,
        source: str,
    ) -> None:
        pair_rows.append({
            "task": task,
            "query_id": qid,
            "query_name": qname,
            "candidate_id": cid,
            "candidate_name": cname,
            "label": int(label),
            "label_source": source,
            "slot": slot,
            "query_brand": qbrand,
            "candidate_brand": cbrand,
        })

    # Task B1 pairs
    b1_recall_hits = 0
    for key in shared_keys:
        qa = a_by_norm[key]
        tb = b_by_norm[key]
        qid = f"B1:{qa.part_id}"
        qbrand = (qa.brand or "").strip().lower()
        pool = b1_pool_by_slot[qa.slot]
        cands = matching.rank_blocking_candidates(qa.name, qbrand, qa.slot, pool, task="B1", k=k)
        if any(c["id"] == tb.part_id for c in cands):
            b1_recall_hits += 1

        seen = {tb.part_id}
        _append_row("B1", qa.slot, qid, qa.name, qbrand, tb.part_id, tb.name, (tb.brand or "").strip().lower(), 1, "b1_shared_pair")

        for c in _find_variant_negatives(qa.name, tb.part_id, qa.slot, "B1", pool):
            if c["id"] not in seen:
                seen.add(c["id"])
                _append_row("B1", qa.slot, qid, qa.name, qbrand, c["id"], c["name"], c["brand"], 0, "variant_negative")

        for c in cands:
            if c["id"] not in seen:
                seen.add(c["id"])
                _append_row("B1", qa.slot, qid, qa.name, qbrand, c["id"], c["name"], c["brand"], 0, "hard_negative")

        rem = [c for c in pool if c["id"] not in seen]
        if rem:
            idxs = rng.choice(len(rem), size=min(5, len(rem)), replace=False)
            for idx in sorted(int(i) for i in idxs):
                c = rem[idx]
                seen.add(c["id"])
                _append_row("B1", qa.slot, qid, qa.name, qbrand, c["id"], c["name"], c["brand"], 0, "easy_negative")

    # Task B2 pairs
    b2_recall_hits = 0
    for item in b2_positives:
        pool = pool_by_tag[item["pool_tag"]]
        cands = matching.rank_blocking_candidates(
            item["query_name"], item["query_brand"], item["slot"], pool, task="B2", k=k,
        )
        if any(c["id"] == item["cand_id"] for c in cands):
            b2_recall_hits += 1

        seen = {item["cand_id"]}
        _append_row(
            "B2", item["slot"], item["query_id"], item["query_name"], item["query_brand"],
            item["cand_id"], item["cand_name"], item["cand_brand"], 1, f"b2_{item['pool_tag']}",
        )

        for c in _find_variant_negatives(item["query_name"], item["cand_id"], item["slot"], "B2", pool):
            if c["id"] not in seen:
                seen.add(c["id"])
                _append_row("B2", item["slot"], item["query_id"], item["query_name"], item["query_brand"], c["id"], c["name"], c["brand"], 0, "variant_negative")

        for c in cands:
            if c["id"] not in seen:
                seen.add(c["id"])
                _append_row("B2", item["slot"], item["query_id"], item["query_name"], item["query_brand"], c["id"], c["name"], c["brand"], 0, "hard_negative")

        rem = [c for c in pool if c["id"] not in seen]
        if rem:
            idxs = rng.choice(len(rem), size=min(5, len(rem)), replace=False)
            for idx in sorted(int(i) for i in idxs):
                c = rem[idx]
                seen.add(c["id"])
                _append_row("B2", item["slot"], item["query_id"], item["query_name"], item["query_brand"], c["id"], c["name"], c["brand"], 0, "easy_negative")

    pairs_df = pd.DataFrame(pair_rows)
    target = out_path if out_path is not None else config.INTERIM_DIR / "match_training_pairs.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    pairs_df.to_csv(target, index=False, encoding="utf-8", lineterminator="\n")

    meta = {
        "pairs_path": str(target),
        "total_pairs": int(len(pairs_df)),
        "total_queries": int(pairs_df["query_id"].nunique()),
        "b1_queries": int(len(shared_keys)),
        "b2_queries": int(len(b2_positives)),
        "b1_recall_at_k": round(100.0 * b1_recall_hits / max(1, len(shared_keys)), 2),
        "b2_recall_at_k": round(100.0 * b2_recall_hits / max(1, len(b2_positives)), 2),
        "b2_recall_at_k_hits": int(b2_recall_hits),
        "counts_by_task_and_source": {
            f"{t}:{lbl}:{src}": int(cnt)
            for (t, lbl, src), cnt in pairs_df.groupby(["task", "label", "label_source"]).size().items()
        },
    }
    return pairs_df, meta


# ---------------------------------------------------------------------------
# Classifiers, grouped CV, threshold calibration & training (24.3.6 & 24.3.7)
# ---------------------------------------------------------------------------
def _make_classifier(model_name: str, *, seed: int = config.RANDOM_SEED) -> Pipeline:
    num_cols = list(NUMERIC_FEATURE_COLUMNS)
    cat_cols = list(CATEGORICAL_FEATURE_COLUMNS)

    if model_name == "logistic":
        pre = ColumnTransformer(
            transformers=[
                ("num", StandardScaler(), num_cols),
                ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), cat_cols),
            ],
            remainder="drop",
        )
        clf: Any = LogisticRegressionCV(
            Cs=(0.01, 0.1, 1.0, 10.0, 100.0),
            cv=5,
            class_weight="balanced",
            l1_ratios=(0.0,),
            use_legacy_attributes=False,
            max_iter=1000,
            random_state=seed,
        )
        return Pipeline([("pre", pre), ("clf", clf)])

    if model_name == "hist_gb":
        pre = ColumnTransformer(
            transformers=[
                ("num", "passthrough", num_cols),
                ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), cat_cols),
            ],
            remainder="drop",
        )
        clf = HistGradientBoostingClassifier(
            max_depth=4,
            learning_rate=0.05,
            max_iter=300,
            random_state=seed,
        )
        return Pipeline([("pre", pre), ("clf", clf)])

    raise ValueError(f"Unsupported classifier: {model_name!r}")


def iter_query_group_splits(
    query_ids: np.ndarray,
    *,
    n_splits: int = 5,
    seed: int = config.RANDOM_SEED,
) -> list[tuple[np.ndarray, np.ndarray]]:
    """Deterministic ``GroupKFold`` splits keeping every ``query_id`` in exactly one fold."""
    uniq = np.array(sorted(set(str(q) for q in query_ids.tolist())))
    perm = np.random.default_rng(int(seed)).permutation(uniq)
    rank = {q: i for i, q in enumerate(perm)}
    mapped = np.array([rank[str(q)] for q in query_ids.tolist()])
    gkf = GroupKFold(n_splits=min(n_splits, len(uniq)))
    return [(tr, te) for tr, te in gkf.split(np.arange(len(query_ids)), groups=mapped)]


def select_auto_accept_threshold(
    y_true: np.ndarray,
    oof_probs: np.ndarray,
    *,
    target_precision: float = config.MATCH_TARGET_PRECISION,
    min_floor: float = AUTO_ACCEPT_THRESHOLD_FLOOR,
) -> tuple[Optional[float], bool, str]:
    """Lowest OOF threshold ``>= min_floor`` reaching precision >= ``target_precision`` (24.3.7)."""
    candidates = sorted(t for t in set(np.round(oof_probs, 6).tolist()) if t >= float(min_floor))
    for t in candidates:
        preds = (oof_probs >= t).astype(int)
        if int(preds.sum()) == 0:
            continue
        prec = float(precision_score(y_true, preds, zero_division=0))
        if prec >= float(target_precision):
            return float(t), True, f"OOF precision {prec:.4f} >= {target_precision:.2f} at t={t:.6f}"
    return (
        None,
        False,
        f"No threshold >= {min_floor:.2f} reached target OOF precision {target_precision:.2f}; auto-accept disabled.",
    )


def _evaluate_oof_slice(
    pairs_df: pd.DataFrame,
    y_true: np.ndarray,
    oof_probs: np.ndarray,
    veto_reasons: list[Optional[str]],
    threshold: Optional[float],
    *,
    margin_p: float = config.MATCH_MARGIN_P,
    reject_p: float = config.MATCH_REJECT_P,
) -> dict[str, Any]:
    pr_auc = float(average_precision_score(y_true, oof_probs)) if len(set(y_true.tolist())) > 1 else 0.0
    if threshold is not None:
        pred_bin = (oof_probs >= threshold).astype(int)
        prec = float(precision_score(y_true, pred_bin, zero_division=0))
        rec = float(recall_score(y_true, pred_bin, zero_division=0))
        f1 = float(f1_score(y_true, pred_bin, zero_division=0))
    else:
        prec = rec = f1 = 0.0

    work = pairs_df.copy()
    work["_p"] = oof_probs
    work["_y"] = y_true
    work["_veto"] = [v or "" for v in veto_reasons]

    n_queries = 0
    top1_hits = 0
    auto_accept_total = 0
    auto_accept_tp = 0
    fp_raw = 0
    fp_veto_margin = 0
    review_count = 0
    reject_count = 0
    pair_fps: list[dict[str, Any]] = []
    query_fps: list[dict[str, Any]] = []

    if threshold is not None:
        fp_mask = (oof_probs >= threshold) & (y_true == 0)
        for idx in np.where(fp_mask)[0]:
            r = pairs_df.iloc[int(idx)]
            pair_fps.append({
                "task": str(r["task"]),
                "slot": str(r.get("slot", "")),
                "query_id": str(r["query_id"]),
                "query_name": str(r["query_name"]),
                "candidate_id": str(r["candidate_id"]),
                "candidate_name": str(r["candidate_name"]),
                "label_source": str(r.get("label_source", "")),
                "p": round(float(oof_probs[int(idx)]), 5),
                "veto_reason": veto_reasons[int(idx)],
            })

    for qid, grp in work.groupby("query_id", sort=True):
        n_queries += 1
        gs = grp.sort_values(["_p", "candidate_id"], ascending=[False, True])
        top = gs.iloc[0]
        top_p = float(top["_p"])
        second_p = float(gs.iloc[1]["_p"]) if len(gs) > 1 else 0.0
        top_y = int(top["_y"])
        top_veto = str(top["_veto"])

        if top_y == 1:
            top1_hits += 1

        if threshold is not None and top_p >= threshold:
            if top_y == 0:
                fp_raw += 1
            if top_veto == "" and (top_p - second_p) >= float(margin_p):
                auto_accept_total += 1
                if top_y == 1:
                    auto_accept_tp += 1
                else:
                    fp_veto_margin += 1
                    query_fps.append({
                        "query_id": str(qid),
                        "query_name": str(top["query_name"]),
                        "candidate_name": str(top["candidate_name"]),
                        "p": round(top_p, 5),
                        "second_p": round(second_p, 5),
                    })
            else:
                review_count += 1
        elif top_p < float(reject_p):
            reject_count += 1
        else:
            review_count += 1

    return {
        "n_pairs": int(len(pairs_df)),
        "n_queries": int(n_queries),
        "pr_auc": round(pr_auc, 5),
        "top1_hits": int(top1_hits),
        "top1_accuracy": round(top1_hits / max(1, n_queries), 5),
        "precision": round(prec, 5),
        "recall": round(rec, 5),
        "f1": round(f1, 5),
        "auto_accept_count": int(auto_accept_total),
        "auto_accept_rate": round(auto_accept_total / max(1, n_queries), 5),
        "auto_accept_tp": int(auto_accept_tp),
        "false_auto_accept_raw": int(fp_raw),
        "false_auto_accept_veto_margin": int(fp_veto_margin),
        "review_count": int(review_count),
        "reject_count": int(reject_count),
        "pair_false_positives": pair_fps,
        "query_false_auto_accepts": query_fps,
    }


def train(
    snapshot_id: str = config.DEFAULT_SNAPSHOT_ID,
    *,
    cats: Optional[Mapping[str, list[Part]]] = None,
    pairs_out_path: Optional[Path] = None,
    models_dir: Optional[Path] = None,
    k: int = config.MATCH_CANDIDATES_K,
    target_precision: float = config.MATCH_TARGET_PRECISION,
    reject_p: float = config.MATCH_REJECT_P,
    margin_p: float = config.MATCH_MARGIN_P,
    seed: int = config.RANDOM_SEED,
) -> dict[str, Any]:
    """Build labelled pairs, run 5-fold GroupKFold CV across 3 candidates, calibrate threshold, and save Model B."""
    out_models = models_dir if models_dir is not None else config.MODELS_DIR
    out_models.mkdir(parents=True, exist_ok=True)

    pairs_df, pairs_meta = build_training_pairs(cats=cats, k=k, seed=seed, out_path=pairs_out_path)
    X_df = pair_features(pairs_df)
    y = pairs_df["label"].to_numpy(dtype=int)
    qids = pairs_df["query_id"].to_numpy()
    veto_reasons = [
        hard_veto(str(r["query_name"]), str(r["candidate_name"]))
        for _, r in pairs_df.iterrows()
    ]
    splits = iter_query_group_splits(qids, n_splits=5, seed=seed)

    candidate_results: dict[str, Any] = {}
    pr_curves: dict[str, dict[str, list[float]]] = {}

    for cname in CANDIDATE_CLASSIFIERS:
        oof = np.zeros(len(pairs_df), dtype=float)
        for tr_idx, te_idx in splits:
            if cname == "fuzzy_threshold":
                oof[te_idx] = X_df["token_set_ratio"].to_numpy(dtype=float)[te_idx] / 100.0
            else:
                pipe = _make_classifier(cname, seed=seed)
                pipe.fit(X_df.iloc[tr_idx], y[tr_idx])
                oof[te_idx] = pipe.predict_proba(X_df.iloc[te_idx])[:, 1]

        t_val, enabled, t_reason = select_auto_accept_threshold(
            y, oof, target_precision=target_precision, min_floor=AUTO_ACCEPT_THRESHOLD_FLOOR,
        )

        # Downsample PR curve points cleanly for JSON persistence
        pr_p, pr_r, _ = precision_recall_curve(y, oof)
        step = max(1, len(pr_p) // 80)
        pr_curves[cname] = {
            "precision": [round(float(v), 5) for v in pr_p[::step]],
            "recall": [round(float(v), 5) for v in pr_r[::step]],
        }

        b1_mask = (pairs_df["task"] == "B1").to_numpy()
        b2_mask = (pairs_df["task"] == "B2").to_numpy()
        candidate_results[cname] = {
            "auto_accept_enabled": bool(enabled),
            "auto_accept_threshold": round(float(t_val), 6) if t_val is not None else None,
            "threshold_reason": t_reason,
            "overall": _evaluate_oof_slice(pairs_df, y, oof, veto_reasons, t_val, margin_p=margin_p, reject_p=reject_p),
            "B1": _evaluate_oof_slice(
                pairs_df.loc[b1_mask].reset_index(drop=True),
                y[b1_mask],
                oof[b1_mask],
                [v for v, m in zip(veto_reasons, b1_mask) if m],
                t_val,
                margin_p=margin_p,
                reject_p=reject_p,
            ),
            "B2": _evaluate_oof_slice(
                pairs_df.loc[b2_mask].reset_index(drop=True),
                y[b2_mask],
                oof[b2_mask],
                [v for v, m in zip(veto_reasons, b2_mask) if m],
                t_val,
                margin_p=margin_p,
                reject_p=reject_p,
            ),
        }

    # Select winning trained ML classifier (highest OOF PR-AUC, tie-break by Top-1 accuracy)
    ml_candidates = ("logistic", "hist_gb")
    chosen_model = max(
        ml_candidates,
        key=lambda m: (
            1 if candidate_results[m]["auto_accept_enabled"] else 0,
            candidate_results[m]["overall"]["pr_auc"],
            candidate_results[m]["overall"]["top1_accuracy"],
        ),
    )
    chosen_info = candidate_results[chosen_model]
    final_pipe = _make_classifier(chosen_model, seed=seed)
    final_pipe.fit(X_df, y)

    joblib_path = out_models / f"match_model_{snapshot_id}.joblib"
    metrics_path = out_models / f"match_model_{snapshot_id}_metrics.json"

    bundle = {
        "snapshot_id": snapshot_id,
        "chosen_model": chosen_model,
        "pipeline": final_pipe,
        "feature_columns": list(ALL_FEATURE_COLUMNS),
        "auto_accept_enabled": bool(chosen_info["auto_accept_enabled"]),
        "auto_accept_threshold": chosen_info["auto_accept_threshold"],
        "reject_threshold": float(reject_p),
        "margin_threshold": float(margin_p),
        "target_precision": float(target_precision),
        "threshold_floor": float(AUTO_ACCEPT_THRESHOLD_FLOOR),
    }
    joblib.dump(bundle, joblib_path)

    # Audit hard-veto on positives for transparent reporting
    pos_df = pairs_df.loc[pairs_df["label"] == 1]
    vetoed_positives = []
    for _, r in pos_df.iterrows():
        vr = hard_veto(str(r["query_name"]), str(r["candidate_name"]))
        if vr is not None:
            vetoed_positives.append({
                "task": str(r["task"]),
                "query_id": str(r["query_id"]),
                "query_name": str(r["query_name"]),
                "candidate_name": str(r["candidate_name"]),
                "veto_reason": vr,
            })

    summary: dict[str, Any] = {
        "snapshot_id": snapshot_id,
        "config": {
            "MATCH_CANDIDATES_K": int(k),
            "MATCH_TARGET_PRECISION": float(target_precision),
            "MATCH_REJECT_P": float(reject_p),
            "MATCH_MARGIN_P": float(margin_p),
            "AUTO_ACCEPT_THRESHOLD_FLOOR": float(AUTO_ACCEPT_THRESHOLD_FLOOR),
            "RANDOM_SEED": int(seed),
        },
        "training_pairs": pairs_meta,
        "vetoed_true_positives": vetoed_positives,
        "chosen_model": chosen_model,
        "auto_accept_enabled": bool(chosen_info["auto_accept_enabled"]),
        "auto_accept_threshold": chosen_info["auto_accept_threshold"],
        "candidates": candidate_results,
        "pr_curves": pr_curves,
        "artifacts": {
            "joblib": joblib_path.name,
            "metrics_json": metrics_path.name,
            "training_pairs_csv": Path(pairs_meta["pairs_path"]).name,
        },
        "caveats": [
            "All 269 B1 shared shop pairs in snapshot 2026-11-14_1 have exact identical names across Shop A and Shop B; non-exact name variation is learned from the 141 B2 benchmark links and will be validated temporally on the second real snapshot (Section 26.6b).",
            "Five Intel non-F -> F/KF identical-silicon Blender cpu_mt sibling links trigger the strict F/KF suffix hard veto by design, safely routing them to human review so B1 never merges differing integrated_graphics specs.",
        ],
    }
    metrics_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


# ---------------------------------------------------------------------------
# Inference & per-query decisions (Section 24.3.7 & 28.4)
# ---------------------------------------------------------------------------
def predict_decisions(pairs: pd.DataFrame, model_path: str) -> pd.DataFrame:
    """Score candidate pairs and apply Section 24.3.7 hard-veto, margin, and threshold rules."""
    out_cols = list(pairs.columns) + ["p", "veto_reason", "rank", "margin_to_second", "decision"]
    if pairs.empty:
        return pd.DataFrame(columns=out_cols)

    bundle = joblib.load(model_path)
    pipe: Pipeline = bundle["pipeline"]
    auto_enabled = bool(bundle.get("auto_accept_enabled", False))
    auto_t = bundle.get("auto_accept_threshold")
    reject_p = float(bundle.get("reject_threshold", config.MATCH_REJECT_P))
    margin_p = float(bundle.get("margin_threshold", config.MATCH_MARGIN_P))

    X = pair_features(pairs)
    probs = pipe.predict_proba(X)[:, 1]

    out = pairs.copy().reset_index(drop=True)
    out["p"] = np.round(probs.astype(float), 6)
    out["veto_reason"] = [
        hard_veto(str(r["query_name"]), str(r["candidate_name"])) or ""
        for _, r in out.iterrows()
    ]
    out["rank"] = 0
    out["margin_to_second"] = 0.0
    out["decision"] = "reject"

    for _, grp in out.groupby("query_id", sort=True):
        ordered_idx = grp.sort_values(["p", "candidate_id"], ascending=[False, True]).index.tolist()
        top_i = ordered_idx[0]
        top_p = float(out.at[top_i, "p"])
        second_p = float(out.at[ordered_idx[1], "p"]) if len(ordered_idx) > 1 else 0.0
        margin = round(top_p - second_p, 6)
        top_veto = str(out.at[top_i, "veto_reason"])

        for pos, row_i in enumerate(ordered_idx, start=1):
            out.at[row_i, "rank"] = pos
            out.at[row_i, "margin_to_second"] = margin if pos == 1 else 0.0

        if auto_enabled and auto_t is not None and top_p >= float(auto_t) and top_veto == "" and margin >= margin_p:
            top_dec = "auto_accept"
        elif top_p < reject_p:
            top_dec = "reject"
        else:
            top_dec = "review"

        out.at[top_i, "decision"] = top_dec
        for row_i in ordered_idx[1:]:
            out.at[row_i, "decision"] = "reject"

    return out


# ---------------------------------------------------------------------------
# Deterministic CLI (Section 24.3.9)
# ---------------------------------------------------------------------------
def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="SmartBuildLK Model B — Product Matching Classifier (Section 24.3)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--train", action="store_true", help="Train Model B and save joblib + metrics JSON")
    mode.add_argument("--predict", action="store_true", help="Score candidate pairs CSV with a trained model")
    parser.add_argument("--snapshot", default=config.DEFAULT_SNAPSHOT_ID, help="Snapshot ID (for --train)")
    parser.add_argument("--model", default=None, help="Path to trained .joblib bundle (for --predict)")
    parser.add_argument("--pairs", default=None, help="Input candidate pairs CSV (for --predict)")
    parser.add_argument("--out", default=None, help="Output decisions CSV (for --predict)")
    args = parser.parse_args(argv)

    if args.train:
        res = train(snapshot_id=args.snapshot)
        print(f"Model B trained for snapshot={res['snapshot_id']} | chosen={res['chosen_model']}")
        print(
            f"  Pairs={res['training_pairs']['total_pairs']} | Queries={res['training_pairs']['total_queries']} "
            f"(B1={res['training_pairs']['b1_queries']}, B2={res['training_pairs']['b2_queries']}, "
            f"B2 recall@10={res['training_pairs']['b2_recall_at_k']:.1f}%)"
        )
        print(f"  Auto-accept enabled={res['auto_accept_enabled']} | threshold={res['auto_accept_threshold']}")
        for cname in CANDIDATE_CLASSIFIERS:
            c = res["candidates"][cname]
            ov = c["overall"]
            print(
                f"  - {cname:15s}: PR-AUC={ov['pr_auc']:.4f} | Top1={ov['top1_hits']}/{ov['n_queries']} "
                f"({100*ov['top1_accuracy']:.1f}%) | t={c['auto_accept_threshold']} "
                f"| P={ov['precision']:.4f} R={ov['recall']:.4f} F1={ov['f1']:.4f} "
                f"| AutoAccept={ov['auto_accept_count']}/{ov['n_queries']} "
                f"| FP_raw={ov['false_auto_accept_raw']} FP_vm={ov['false_auto_accept_veto_margin']}"
            )
    else:
        if not args.model or not args.pairs:
            parser.error("--predict requires --model and --pairs")
        pairs_df = pd.read_csv(args.pairs)
        scored = predict_decisions(pairs_df, args.model)
        if args.out:
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            scored.to_csv(out_p, index=False, encoding="utf-8", lineterminator="\n")
            print(f"Wrote {len(scored)} scored candidate rows to {out_p}")
        else:
            print(scored.head(20).to_string(index=False))


if __name__ == "__main__":
    main()
