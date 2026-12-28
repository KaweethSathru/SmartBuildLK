"""Core dataclasses and type aliases (Section 22.1, binding).

Missing values: unknown = ``None`` (CSV: empty cell). Nothing is ever replaced by 0.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Mapping, Optional

Slot = Literal["cpu", "cooler", "motherboard", "ram", "ssd", "hdd", "gpu", "psu", "case"]
StorageMode = Literal["ssd_only", "ssd_hdd"]          # UI labels: "SSD only", "SSD + HDD (Mixed)"
Style = Literal["best_performance", "best_value"]
Status = Literal["pass", "warning", "fail", "unverified"]
ShopId = Literal["shop_a", "shop_b"]

REQUIRED_SLOTS = ("cpu", "cooler", "motherboard", "ram", "ssd", "psu", "case")   # gpu and hdd are conditional


@dataclass(frozen=True)
class Metric:
    """One benchmark metric value of a CPU or GPU part."""

    benchmark_key: str                # benchmark model (CPU model or GPU chip); several products may share one
    score: float
    type: Literal["measured", "modelled", "estimated", "proxy"]
    percentile: float                 # 0-100 within that metric's market reference set
    tier: int                         # 0 = lowest
    est_low: Optional[float] = None   # v3.6 ML-3 split-conformal lower bound (None unless estimated)
    est_high: Optional[float] = None  # v3.6 ML-3 split-conformal upper bound (None unless estimated)
    est_model: Optional[str] = None   # v3.6 ML-3 model family name (None unless estimated)


@dataclass(frozen=True)
class FairPrice:
    """Out-of-fold hedonic fair-price estimate for one shop part (v3.6 Section 24.2 & 28.3)."""

    fair_price_lkr: int
    low_lkr: int
    high_lkr: int
    gap_pct: float
    label: Literal["good_deal", "fair", "overpriced"]
    model_id: str


@dataclass(frozen=True)
class Part:
    """One purchasable (or reference-only) part from one shop's catalogue."""

    part_id: str                      # unique across both shops, e.g. "shop_a:cpu:0007"
    slot: Slot                        # primary storage is "ssd", bulk storage is "hdd"
    shop: ShopId
    name: str                         # shop_product_name as listed
    brand: str
    price_lkr: int                    # whole LKR, never None for a purchasable part
    price_date: str                   # ISO date of the shop list
    specs: Mapping[str, Any]          # keys exactly as in 22.2; unknown = None (never 0, "", -1)
    metrics: Mapping[str, Metric] = field(default_factory=dict)   # key = metric name (22.4 METRICS); cpu and gpu parts only
    reference_only: bool = False          # True = in reference set but not purchasable
    fair_price: Optional[FairPrice] = None  # v3.6 Model A OOF fair price (None if slot gate failed)


@dataclass(frozen=True)
class Request:
    """A user's selections (Section 3.1)."""

    uses: tuple[str, ...]             # keys of USE_PROFILES in config.py
    resolution: Optional[Literal["1080p", "1440p", "4K"]]   # only when "gaming" in uses
    budget_lkr: int
    cpu_brand: Literal["any", "intel", "amd"] = "any"
    gpu_brand: Literal["any", "nvidia", "amd"] = "any"
    storage_mode: StorageMode = "ssd_only"
    ssd_size_gb: Optional[int] = None     # None = auto
    hdd_size_gb: Optional[int] = None     # None = auto; ignored in ssd_only
    style: Style = "best_performance"


@dataclass(frozen=True)
class Build:
    """A complete or partial build from one shop."""

    shop: ShopId
    storage_mode: StorageMode
    parts: Mapping[str, Part]             # key = slot; "gpu" absent if not required; "hdd" present only in ssd_hdd
    locked: frozenset[str] = frozenset()  # slots the user locked

    def total_price(self) -> int:
        """Sum of the whole-LKR prices of all parts in the build (0 for an empty build)."""
        return int(sum(int(part.price_lkr) for part in self.parts.values()))


@dataclass(frozen=True)
class RuleResult:
    """Outcome of one compatibility rule (Section 9)."""

    rule_id: Literal["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R12", "R13"]
    status: Status
    reason: str                           # plain language; every number comes from the build


@dataclass(frozen=True)
class SolveResult:
    """Optimiser output for one shop (Section 11)."""

    status: Literal["optimal", "feasible", "infeasible"]
    build: Optional[Build]
    suitability: Optional[float]          # 0-1
    blocking: tuple[str, ...] = ()        # plain-language reasons when infeasible
    dropped_preferences: tuple[str, ...] = ()   # e.g. "cpu_brand", "ssd_size" if relaxed (22.6)
    changes: tuple[str, ...] = ()         # auto-fix: one reason per replaced part


@dataclass(frozen=True)
class Recommendation:
    """Two-shop recommendation (Section 12)."""

    request: Request
    results_by_shop: Mapping[ShopId, SolveResult]
    chosen_shop: Optional[ShopId]
    choice_reason: str
    rules_by_shop: Mapping[ShopId, tuple[RuleResult, ...]] = field(default_factory=dict)
    peak_w_by_shop: Mapping[ShopId, int] = field(default_factory=dict)
    psu_load_by_shop: Mapping[ShopId, tuple[float, Literal["green", "amber", "red", "fail"]]] = field(default_factory=dict)
    recommended_psu_w_by_shop: Mapping[ShopId, int] = field(default_factory=dict)
    balance_by_shop: Mapping[ShopId, tuple[Literal["balanced", "gpu_limits", "cpu_limits"], int]] = field(default_factory=dict)
    price_dates: Mapping[ShopId, str] = field(default_factory=dict)
