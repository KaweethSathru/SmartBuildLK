"""Tests for src/models.py: exact Section 22.1 contract."""
from __future__ import annotations

import dataclasses
import typing

import pytest

from src import models
from src.models import (
    REQUIRED_SLOTS, Build, FairPrice, Metric, Part, Recommendation, Request, RuleResult, SolveResult,
)


def _part(slot: str, price: int, shop: str = "shop_a", idx: int = 1) -> Part:
    return Part(part_id=f"{shop}:{slot}:{idx:04d}", slot=slot, shop=shop, name=f"SYN {slot}",
                brand="SYN", price_lkr=price, price_date="2026-11-14", specs={})


def test_type_aliases_exact() -> None:
    assert typing.get_args(models.Slot) == (
        "cpu", "cooler", "motherboard", "ram", "ssd", "hdd", "gpu", "psu", "case")
    assert typing.get_args(models.StorageMode) == ("ssd_only", "ssd_hdd")
    assert typing.get_args(models.Style) == ("best_performance", "best_value")
    assert typing.get_args(models.Status) == ("pass", "warning", "fail", "unverified")
    assert typing.get_args(models.ShopId) == ("shop_a", "shop_b")


def test_required_slots() -> None:
    assert REQUIRED_SLOTS == ("cpu", "cooler", "motherboard", "ram", "ssd", "psu", "case")
    assert "gpu" not in REQUIRED_SLOTS and "hdd" not in REQUIRED_SLOTS


@pytest.mark.parametrize("cls, fields", [
    (Metric, ["benchmark_key", "score", "type", "percentile", "tier", "est_low", "est_high", "est_model"]),
    (FairPrice, ["fair_price_lkr", "low_lkr", "high_lkr", "gap_pct", "label", "model_id"]),
    (Part, ["part_id", "slot", "shop", "name", "brand", "price_lkr", "price_date", "specs",
            "metrics", "reference_only", "fair_price"]),
    (Request, ["uses", "resolution", "budget_lkr", "cpu_brand", "gpu_brand", "storage_mode",
               "ssd_size_gb", "hdd_size_gb", "style"]),
    (Build, ["shop", "storage_mode", "parts", "locked"]),
    (RuleResult, ["rule_id", "status", "reason"]),
    (SolveResult, ["status", "build", "suitability", "blocking", "dropped_preferences", "changes"]),
    (Recommendation, ["request", "results_by_shop", "chosen_shop", "choice_reason", "rules_by_shop",
                      "peak_w_by_shop", "psu_load_by_shop", "recommended_psu_w_by_shop",
                      "balance_by_shop", "price_dates"]),
])
def test_dataclass_fields_and_frozen(cls: type, fields: list[str]) -> None:
    assert dataclasses.is_dataclass(cls)
    assert [f.name for f in dataclasses.fields(cls)] == fields
    assert cls.__dataclass_params__.frozen is True


def test_frozen_assignment_raises() -> None:
    p = _part("cpu", 1000)
    with pytest.raises(dataclasses.FrozenInstanceError):
        p.price_lkr = 5  # type: ignore[misc]


def test_part_defaults() -> None:
    p = _part("cpu", 1000)
    assert p.metrics == {} and p.reference_only is False
    q = _part("cpu", 1000, idx=2)
    assert p.metrics is not q.metrics          # default_factory, not a shared dict


def test_metric_values() -> None:
    m = Metric(benchmark_key="SYN chip", score=123.4, type="measured", percentile=50.0, tier=1)
    assert (m.benchmark_key, m.score, m.type, m.percentile, m.tier) == ("SYN chip", 123.4, "measured", 50.0, 1)


def test_request_defaults() -> None:
    r = Request(uses=("office",), resolution=None, budget_lkr=200000)
    assert r.cpu_brand == "any" and r.gpu_brand == "any"
    assert r.storage_mode == "ssd_only" and r.style == "best_performance"
    assert r.ssd_size_gb is None and r.hdd_size_gb is None


def test_build_total_price_sums_all_parts() -> None:
    prices = {"cpu": 72000, "cooler": 4500, "motherboard": 32000, "ram": 16500, "ssd": 13000,
              "psu": 14500, "case": 17000}
    b = Build(shop="shop_a", storage_mode="ssd_only",
              parts={s: _part(s, p, idx=i) for i, (s, p) in enumerate(prices.items(), 1)})
    total = b.total_price()
    assert total == sum(prices.values()) == 169500
    assert isinstance(total, int)
    assert b.locked == frozenset()


def test_build_total_price_with_gpu_and_hdd() -> None:
    parts = {"cpu": _part("cpu", 100000), "gpu": _part("gpu", 115000), "hdd": _part("hdd", 19500)}
    b = Build(shop="shop_b", storage_mode="ssd_hdd", parts=parts, locked=frozenset({"cpu"}))
    assert b.total_price() == 234500
    assert b.locked == frozenset({"cpu"})


def test_build_total_price_empty_is_zero() -> None:
    assert Build(shop="shop_a", storage_mode="ssd_only", parts={}).total_price() == 0


def test_solve_result_and_recommendation_defaults() -> None:
    s = SolveResult(status="infeasible", build=None, suitability=None)
    assert s.blocking == () and s.dropped_preferences == () and s.changes == ()
    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=300000)
    rec = Recommendation(request=req, results_by_shop={"shop_a": s}, chosen_shop=None, choice_reason="none")
    for name in ("rules_by_shop", "peak_w_by_shop", "psu_load_by_shop", "recommended_psu_w_by_shop",
                 "balance_by_shop", "price_dates"):
        assert getattr(rec, name) == {}
    rr = RuleResult(rule_id="R10", status="unverified", reason="bay count missing")
    assert rr.rule_id == "R10" and rr.status == "unverified"
