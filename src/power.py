"""Power estimation, PSU load bands, and recommended PSU wattage (Sections 10, 22.3, 22.6).

Pure functions only — no I/O, no UI.
Public API (Section 22.3):
    estimate_peak_w(build: Build) -> int
    psu_load(build: Build) -> tuple[float, Literal["green", "amber", "red", "fail"]]
    recommended_psu_for_watts(peak_w: int, gpu_recommended_psu_w: Optional[int] = None) -> int
    recommended_psu_w(build: Build) -> int
"""
from __future__ import annotations

import math
from typing import Literal, Optional

from src import config
from src.models import Build

POWER_DISCLAIMER: str = (
    "This is an estimate; short power spikes and PSU quality are not captured."
)


def estimate_peak_w(build: Build) -> int:
    """Estimate peak system power draw in watts (Section 10 & 22.6).

    Formula:
        ``cpu_power + gpu_board_power (0 if no GPU) + BASE_SYSTEM_W (50)
        + (HDD_EXTRA_W (10) if "hdd" in build.parts else 0)``

    Raises ``ValueError`` if CPU is missing or a present CPU/GPU lacks verified power.
    """
    cpu = build.parts.get("cpu")
    if cpu is None:
        raise ValueError("Cannot estimate peak power: build has no CPU.")
    cpu_w = cpu.specs.get("processor_power_w")
    if cpu_w is None:
        raise ValueError(f"Cannot estimate peak power: CPU '{cpu.name}' has unknown processor_power_w.")

    gpu_w = 0
    gpu = build.parts.get("gpu")
    if gpu is not None:
        raw_gpu_w = gpu.specs.get("board_power_w")
        if raw_gpu_w is None:
            raise ValueError(f"Cannot estimate peak power: GPU '{gpu.name}' has unknown board_power_w.")
        gpu_w = int(raw_gpu_w)

    hdd_w = config.HDD_EXTRA_W if "hdd" in build.parts else 0
    return int(cpu_w) + gpu_w + config.BASE_SYSTEM_W + hdd_w


def psu_load(build: Build) -> tuple[float, Literal["green", "amber", "red", "fail"]]:
    """Return ``(load_pct, band)`` for the build's PSU (Section 10).

    Bands:
    - ``green``: ``< PSU_LOAD_GREEN_MAX_PCT`` (60%)
    - ``amber``: ``60% .. PSU_LOAD_AMBER_MAX_PCT`` (80%)
    - ``red``: ``> 80% .. 100%``
    - ``fail``: ``> 100%``
    """
    psu = build.parts.get("psu")
    if psu is None:
        raise ValueError("Cannot compute PSU load: build has no PSU.")
    psu_w = psu.specs.get("rated_wattage_w")
    if psu_w is None or int(psu_w) <= 0:
        raise ValueError(f"Cannot compute PSU load: PSU '{psu.name}' has unknown rated_wattage_w.")

    peak_w = estimate_peak_w(build)
    exact_pct = 100.0 * peak_w / int(psu_w)

    if exact_pct < config.PSU_LOAD_GREEN_MAX_PCT:
        band: Literal["green", "amber", "red", "fail"] = "green"
    elif exact_pct <= config.PSU_LOAD_AMBER_MAX_PCT:
        band = "amber"
    elif exact_pct <= 100.0:
        band = "red"
    else:
        band = "fail"
    return round(exact_pct, 2), band


def recommended_psu_for_watts(
    peak_w: int,
    gpu_recommended_psu_w: Optional[int] = None,
) -> int:
    """Smallest standard PSU size covering ``PSU_RECOMMEND_MARGIN_PCT`` (130%) of ``peak_w``
    and ``gpu_recommended_psu_w`` when provided (Section 10 & 22.3).

    Returns ``0`` when ``peak_w <= 0`` and ``gpu_recommended_psu_w`` is ``None``.
    """
    gpu_floor = int(gpu_recommended_psu_w) if gpu_recommended_psu_w is not None and int(gpu_recommended_psu_w) > 0 else 0
    if int(peak_w) <= 0 and gpu_floor <= 0:
        return 0
    target_100 = max(
        config.PSU_RECOMMEND_MARGIN_PCT * max(0, int(peak_w)),
        100 * gpu_floor,
    )
    for size in config.STANDARD_PSU_SIZES_W:
        if 100 * size >= target_100:
            return int(size)
    # Above largest standard size: round up to next 50 W increment
    needed = math.ceil(target_100 / 100.0)
    return int(math.ceil(needed / 50.0) * 50)


def recommended_psu_w(build: Build) -> int:
    """Smallest standard PSU size >= ``PSU_RECOMMEND_MARGIN_PCT`` (130%) of peak power (Section 10 & 22.6)."""
    return recommended_psu_for_watts(estimate_peak_w(build))
