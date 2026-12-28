"""Use-specific metrics, eligibility, suitability scoring, and balance indicator
(Sections 8.1-8.4, 22.3, 22.6, 22.10).

Pure functions only — no I/O, no UI.
Public API (Section 22.3):
    gpu_required(req: Request) -> bool
    weights_for(use: str, gpu_included: bool) -> dict[str, float]
    metrics_needed(req: Request) -> frozenset[str]
    is_eligible(part: Part, req: Request) -> bool
    targets_for(uses: tuple[str, ...]) -> tuple[int, int]
    ram_target_for_request(req: Request) -> int
    ram_credit(capacity_gb: float, target_gb: float) -> float
    auto_min_primary_ssd_gb(req: Request) -> int
    suitability(build: Build, uses: tuple[str, ...], req: Optional[Request] = None) -> float
    balance_indicator(cpu_pct: float, gpu_pct: float) -> tuple[Literal["balanced","gpu_limits","cpu_limits"], int]
"""
from __future__ import annotations

import re
from typing import Literal, Optional

from src import config, rules
from src.models import Build, Part, Request

_HIGH_TIER_CPU_RE = re.compile(r"X3D|\bRYZEN\s+9\b|\bCORE\s+I9\b|\bCORE\s+ULTRA\s+9\b", re.I)


def is_high_tier_cpu(cpu: Part) -> bool:
    """Return True if ``cpu`` is High tier (tier 2 on any metric, or X3D / Ryzen 9 / Core i9 / Core Ultra 9)."""
    for m_obj in cpu.metrics.values():
        if m_obj.tier == 2:
            return True
    return bool(_HIGH_TIER_CPU_RE.search(cpu.name))


def target_board_class(cpu: Part, budget_lkr: int) -> int:
    """Return target motherboard ``board_class`` (1, 2, or 3) for ``cpu`` at ``budget_lkr`` (Section 11.3 & 22.6)."""
    if is_high_tier_cpu(cpu) and int(budget_lkr) >= config.BOARD_HIGH_BUDGET_LKR:
        return 3
    if rules.required_min_board_class(cpu) == 2:
        return 2
    return 1


def target_case_class(
    cpu: Optional[Part],
    gpu: Optional[Part],
    budget_lkr: int,
    motherboard: Optional[Part] = None,
) -> int:
    """Return target case ``case_class`` (1, 2, or 3) for a build at ``budget_lkr`` (Sections 11.3 & 22.6)."""
    req_min = rules.required_min_case_class(cpu=cpu, gpu=gpu, motherboard=motherboard)
    if int(budget_lkr) >= config.CASE_HIGH_BUDGET_LKR and req_min >= 2:
        return 3
    if int(budget_lkr) >= config.CASE_MID_BUDGET_LKR or req_min >= 2:
        return 2
    return 1


def _validate_use(use: str) -> dict:
    if use not in config.USE_PROFILES:
        raise ValueError(f"Unknown use {use!r}; expected one of {list(config.USE_PROFILES)}")
    return config.USE_PROFILES[use]


def gpu_required(req: Request) -> bool:
    """Decide whether a dedicated GPU is included for ``req`` (Section 8.3).

    True if Gaming or Video Editing is selected, OR if the user chose a specific GPU brand.
    """
    if any(u in config.GPU_REQUIRED_USES for u in req.uses):
        return True
    return req.gpu_brand != "any"


def weights_for(use: str, gpu_included: bool) -> dict[str, float]:
    """Return component weights for one use; drop GPU weight and renormalise if no GPU (Section 8.2)."""
    profile = _validate_use(use)
    raw = dict(profile["weights"])
    if gpu_included:
        return raw
    rem = {k: v for k, v in raw.items() if k != "gpu"}
    total = sum(rem.values())
    if total <= 0:
        raise ValueError(f"Non-positive remaining weights for use {use!r}")
    return {k: v / total for k, v in rem.items()}


def metrics_needed(req: Request) -> frozenset[str]:
    """Return all CPU/GPU benchmark metrics required by ``req`` (Section 8.1 & 22.6)."""
    need_gpu = gpu_required(req)
    needed: set[str] = set()
    for use in req.uses:
        profile = _validate_use(use)
        cpu_m = profile["cpu_metric"]
        if cpu_m is not None:
            needed.add(cpu_m)
        if need_gpu:
            gpu_m = profile["gpu_metric"]
            if gpu_m is not None:
                needed.add(gpu_m)
    return frozenset(needed)


def _has_needed_metrics(part: Part, needed: frozenset[str]) -> bool:
    for m_name in needed:
        if config.METRICS[m_name]["category"] != part.slot:
            continue
        m_obj = part.metrics.get(m_name)
        if m_obj is None:
            return False
        if m_obj.score is None or m_obj.percentile is None:
            return False
        if m_obj.type not in config.METRIC_TYPES:
            return False
    return True


def is_eligible(part: Part, req: Request) -> bool:
    """Single eligibility check shared by the optimiser and edit dropdowns (Section 22.6).

    Verifies ``not reference_only``, all critical rule fields are non-None, storage-mode
    and GPU-floor rules hold, and every needed benchmark metric for ``req`` is present.
    """
    if part.reference_only:
        return False

    sp = part.specs
    need_gpu = gpu_required(req)
    needed_metrics = metrics_needed(req)

    if part.slot == "cpu":
        if sp.get("socket") is None or sp.get("processor_power_w") is None:
            return False
        if not need_gpu and sp.get("integrated_graphics") is not True:
            return False
        return _has_needed_metrics(part, needed_metrics)

    if part.slot == "cooler":
        return (
            sp.get("supported_sockets") is not None
            and sp.get("supported_power_w") is not None
            and sp.get("cooler_height_mm") is not None
        )

    if part.slot == "motherboard":
        return (
            sp.get("socket") is not None
            and sp.get("board_class") is not None
            and sp.get("memory_type") is not None
            and sp.get("form_factor") is not None
        )

    if part.slot == "ram":
        return (
            sp.get("ddr_generation") is not None
            and sp.get("capacity_gb") is not None
            and int(sp["capacity_gb"]) > 0
        )

    if part.slot == "ssd":
        cap = sp.get("capacity_gb")
        stype = sp.get("storage_type")
        return (
            cap is not None
            and int(cap) >= config.MIN_PRIMARY_SSD_GB
            and stype in ("m2_nvme", "sata_ssd")
            and sp.get("drive_form") is not None
        )

    if part.slot == "hdd":
        if req.storage_mode != "ssd_hdd":
            return False
        cap = sp.get("capacity_gb")
        return (
            cap is not None
            and int(cap) > 0
            and sp.get("storage_type") == "hdd"
            and sp.get("drive_form") is not None
        )

    if part.slot == "gpu":
        if not need_gpu:
            return False
        if sp.get("gpu_model") is None or sp.get("board_power_w") is None or sp.get("length_mm") is None:
            return False
        if not _has_needed_metrics(part, needed_metrics):
            return False
        # Section 8.3 & 22.10: resolution GPU floor applies ONLY when Gaming is selected
        if "gaming" in req.uses and req.resolution is not None:
            floor = config.GPU_PERCENTILE_FLOOR[req.resolution]
            gpu_gaming_m = part.metrics.get("gpu_gaming")
            if gpu_gaming_m is None or gpu_gaming_m.percentile is None or gpu_gaming_m.percentile < floor:
                return False
        return True

    if part.slot == "psu":
        w = sp.get("rated_wattage_w")
        return w is not None and int(w) > 0

    if part.slot == "case":
        if (
            sp.get("supported_form_factors") is None
            or sp.get("max_gpu_length_mm") is None
            or sp.get("max_cooler_height_mm") is None
            or sp.get("case_class") is None
        ):
            return False
        if req.storage_mode == "ssd_hdd":
            bays_35 = sp.get("drive_bays_3_5")
            if bays_35 is None or int(bays_35) < 1:
                return False
        return True

    return False


def targets_for(uses: tuple[str, ...]) -> tuple[int, int]:
    """Return base ``(max_ram_target_gb, max_storage_target_gb)`` across ``uses`` (Section 8.2)."""
    if not uses:
        raise ValueError("uses must not be empty")
    ram_target = max(int(_validate_use(u)["ram_target_gb"]) for u in uses)
    storage_target = max(int(_validate_use(u)["storage_target_gb"]) for u in uses)
    return ram_target, storage_target


def ram_target_for_request(req: Request) -> int:
    """Return the RAM target (GB) for ``req`` (Sections 8.2 & 22.6).

    Starts from ``targets_for(req.uses)[0]`` and raises to ``GAMING_HIGH_RES_RAM_TARGET_GB`` (32 GB)
    when ``"gaming"`` is selected. The target never depends on ``budget_lkr``: a target that moves with
    the budget would make the same build score lower for a buyer with more money.
    """
    target, _ = targets_for(req.uses)
    if "gaming" in req.uses:
        target = max(target, config.GAMING_HIGH_RES_RAM_TARGET_GB)
    return target


def ram_credit(capacity_gb: float, target_gb: float) -> float:
    """Return RAM credit in ``[0.0, 1.0]`` for ``capacity_gb`` against ``target_gb``.

    Reads ``config.RAM_CREDIT_CURVES[target_gb]``: straight lines between the listed points, and no
    extra credit above the target. Shared by ``suitability`` and the optimiser so both score alike.
    """
    points = config.RAM_CREDIT_CURVES[int(target_gb)]
    gb = float(capacity_gb)
    if gb <= points[0][0]:
        return points[0][1]
    for (gb_lo, credit_lo), (gb_hi, credit_hi) in zip(points, points[1:]):
        if gb <= gb_hi:
            return credit_lo + (credit_hi - credit_lo) * (gb - gb_lo) / (gb_hi - gb_lo)
    return points[-1][1]


def auto_min_primary_ssd_gb(req: Request) -> int:
    """Return the budget-aware preferred primary SSD capacity (GB) when ``req.ssd_size_gb is None`` (Sections 11.2 & 22.6).

    ``best_performance`` uses it to choose between builds of equal suitability; it never lowers suitability.
    Never overrides an explicit ``req.ssd_size_gb`` and never replaces the universal
    ``MIN_PRIMARY_SSD_GB`` (250 GB) eligibility floor used by ``min_feasible_price`` / R10.
    """
    if req.ssd_size_gb is not None:
        return int(req.ssd_size_gb)
    budget = int(req.budget_lkr)
    if budget >= config.SSD_2TB_BUDGET_LKR:
        return 2000
    if budget >= config.SSD_1TB_BUDGET_LKR:
        return 1000
    if budget >= config.SSD_500GB_BUDGET_LKR:
        return 500
    return config.MIN_PRIMARY_SSD_GB


def suitability(build: Build, uses: tuple[str, ...], req: Optional[Request] = None) -> float:
    """Compute build suitability score in ``[0.0, 1.0]`` averaged over ``uses`` (Section 8.2)."""
    if not uses:
        raise ValueError("uses must not be empty")

    cpu = build.parts.get("cpu")
    ram = build.parts.get("ram")
    ssd = build.parts.get("ssd")
    gpu = build.parts.get("gpu")
    hdd = build.parts.get("hdd") if (build.storage_mode == "ssd_hdd" or ssd is None) else None

    if cpu is None or ram is None or (ssd is None and hdd is None):
        raise ValueError("Build must contain cpu, ram, and at least one storage drive (ssd or hdd) to compute suitability.")

    ram_gb = float(ram.specs["capacity_gb"])
    ssd_gb = float(ssd.specs["capacity_gb"]) if ssd is not None else 0.0
    hdd_gb = float(hdd.specs["capacity_gb"]) if hdd is not None else 0.0

    base_ram_target, storage_target = targets_for(uses)
    ram_target = ram_target_for_request(req) if req is not None else base_ram_target
    ram_suit = ram_credit(ram_gb, ram_target)
    storage_suit = min((ssd_gb + config.HDD_CREDIT * hdd_gb) / storage_target, 1.0)
    gpu_included = gpu is not None

    per_use_scores: list[float] = []
    for use in uses:
        profile = _validate_use(use)
        w = weights_for(use, gpu_included=gpu_included)

        cpu_m_name = profile["cpu_metric"]
        cpu_m = cpu.metrics.get(cpu_m_name)
        if cpu_m is None or cpu_m.percentile is None:
            raise ValueError(f"CPU '{cpu.name}' is missing percentile for metric '{cpu_m_name}'.")
        cpu_term = min(float(cpu_m.percentile) / float(profile["cpu_target_pct"]), 1.0)

        gpu_term = 0.0
        if gpu_included and w.get("gpu", 0.0) > 0.0 and profile["gpu_metric"] is not None:
            gpu_m_name = profile["gpu_metric"]
            gpu_m = gpu.metrics.get(gpu_m_name)  # type: ignore[union-attr]
            if gpu_m is None or gpu_m.percentile is None:
                raise ValueError(f"GPU '{gpu.name}' is missing percentile for metric '{gpu_m_name}'.")  # type: ignore[union-attr]
            gpu_term = min(float(gpu_m.percentile) / float(profile["gpu_target_pct"]), 1.0)

        s_use = (
            w["cpu"] * cpu_term
            + w.get("gpu", 0.0) * gpu_term
            + w["ram"] * ram_suit
            + w["storage"] * storage_suit
        )
        per_use_scores.append(s_use)

    return float(sum(per_use_scores) / len(per_use_scores))


def balance_indicator(
    cpu_pct: float,
    gpu_pct: float,
) -> tuple[Literal["balanced", "gpu_limits", "cpu_limits"], int]:
    """Transparent percentile-gap balance heuristic (Section 8.4).

    ``gap = round(gpu_pct - cpu_pct)``:
    - ``gap <= -BALANCE_PCT_GAP`` (-30) -> ``("gpu_limits", gap)``
    - ``gap >= +BALANCE_PCT_GAP`` (+30) -> ``("cpu_limits", gap)``
    - otherwise -> ``("balanced", gap)``
    """
    gap = int(round(float(gpu_pct) - float(cpu_pct)))
    if gap <= -config.BALANCE_PCT_GAP:
        return "gpu_limits", gap
    if gap >= config.BALANCE_PCT_GAP:
        return "cpu_limits", gap
    return "balanced", gap
