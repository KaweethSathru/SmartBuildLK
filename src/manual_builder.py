"""Pure-Python backend for Manual Build (Custom PC Builder) mode (Sections 3.4, 22.3).

Pure functions only — no I/O, no UI, no OR-Tools / ML training dependencies.
Keeps ``app/app.py`` strictly presentation-only (Section 0 rule 5).

Public API (Section 22.3):
    MANUAL_SLOT_ORDER
    COOLER_MIN_TDP_BUCKETS
    SLOT_FILTER_KEYS
    UnifiedPartOption
    PartialBuildSummary
    ShopSlotResolution
    ManualShopComparison
    ManualComparisonResult
    build_unified_catalogue(cats) -> dict[str, list[UnifiedPartOption]]
    summarize_partial_selection(selection, unified) -> PartialBuildSummary
    get_slot_filter_options(options, slot) -> dict[str, list[Any]]
    apply_slot_filters_and_sort(options, slot, *, search_query="", filters=None, sort_by="price_asc") -> list[UnifiedPartOption]
    filter_unified_options(slot, selections, unified, cats, *, smart_filter=True) -> list[UnifiedPartOption]
    evaluate_partial_selection(selections, unified, cats) -> list[RuleResult]
    rank_substitutes(slot, target_part, shop_build_parts, shop, shop_catalogue, *, allow_hdd_only=True) -> list[Part]
    compare_manual_build(selections, unified, cats, *, overrides_by_shop=None, use_case=None, resolution=None) -> ManualComparisonResult
    to_recommendation(comp, shop) -> Recommendation
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Mapping, Optional

from src import config, explain, power, prices, rules, scoring
from src.models import (
    Build,
    Part,
    Recommendation,
    Request,
    RuleResult,
    ShopId,
    Slot,
    SolveResult,
    StorageMode,
)

MANUAL_SLOT_ORDER: tuple[str, ...] = (
    "cpu",
    "motherboard",
    "ram",
    "cooler",
    "gpu",
    "ssd",
    "hdd",
    "psu",
    "case",
)

MANUAL_REQUIRED_NON_STORAGE_SLOTS: tuple[str, ...] = (
    "cpu",
    "motherboard",
    "ram",
    "cooler",
    "psu",
    "case",
)

AvailabilityTag = Literal["both", "shop_a", "shop_b"]
SlotResolutionStatus = Literal["exact", "substituted", "missing"]
SortOption = Literal["price_asc", "price_desc", "name_asc"]

COOLER_MIN_TDP_BUCKETS: tuple[int, ...] = (180, 220, 250)

SLOT_FILTER_KEYS: dict[str, tuple[str, ...]] = {
    "cpu": ("brand", "socket"),
    "motherboard": ("brand", "socket", "chipset"),
    "ram": ("brand", "ddr_generation", "capacity_gb"),
    "cooler": ("brand", "min_tdp_w"),
    "gpu": ("brand", "gpu_vendor", "vram_gb"),
    "ssd": ("brand", "capacity_gb", "storage_type"),
    "hdd": ("brand", "capacity_gb"),
    "psu": ("brand", "rated_wattage_w"),
    "case": ("brand", "case_class"),
}

_INT_FILTER_KEYS: frozenset[str] = frozenset({
    "capacity_gb",
    "vram_gb",
    "rated_wattage_w",
    "case_class",
    "min_tdp_w",
})


@dataclass(frozen=True)
class PartialBuildSummary:
    """Live incremental summary for a partial manual selection (Section 3.4 & 22.3)."""

    parts_chosen_count: int
    estimated_total_min_lkr: int
    estimated_total_max_lkr: int
    estimated_power_w: int
    suggested_psu_w: int


@dataclass(frozen=True)
class UnifiedPartOption:
    """One deduplicated part option across Shop A and Shop B for the manual picker."""

    key: str                                   # "{slot}:{normalized_name}"
    slot: Slot
    name: str                                  # canonical display name
    brand: str
    spec_summary: str
    availability: AvailabilityTag
    parts_by_shop: Mapping[ShopId, Part]
    price_min_lkr: int
    price_max_lkr: int
    display_label: str

    def representative_part(self) -> Part:
        """Return a deterministic canonical Part (Shop A if stocked, else Shop B)."""
        if "shop_a" in self.parts_by_shop:
            return self.parts_by_shop["shop_a"]
        return next(iter(self.parts_by_shop.values()))


@dataclass(frozen=True)
class ShopSlotResolution:
    """Resolution outcome for one selected slot inside one shop's comparison column."""

    slot: Slot
    requested_key: str
    requested_name: str
    status: SlotResolutionStatus
    selected_part: Optional[Part]
    auto_substitute: Optional[Part]
    alternatives: tuple[Part, ...]
    reason: str


@dataclass(frozen=True)
class ManualShopComparison:
    """Complete single-shop evaluation for a manual build (never mixes shops)."""

    shop: ShopId
    build: Optional[Build]
    slot_resolutions: Mapping[str, ShopSlotResolution]
    exact_count: int
    substituted_count: int
    missing_count: int
    total_price_lkr: int
    rules: tuple[RuleResult, ...]
    peak_w: Optional[int]
    psu_load: Optional[tuple[float, Literal["green", "amber", "red", "fail"]]]
    recommended_psu_w: Optional[int]
    suitability: Optional[float]
    balance: Optional[tuple[Literal["balanced", "gpu_limits", "cpu_limits"], int]]
    notes: tuple[str, ...]
    price_date: str


@dataclass(frozen=True)
class ManualComparisonResult:
    """Side-by-side two-shop comparison for a manual build."""

    selections: Mapping[str, str]
    use_case: Optional[str]
    resolution: Optional[Literal["1080p", "1440p", "4K"]]
    by_shop: Mapping[ShopId, ManualShopComparison]
    cheaper_shop: Optional[ShopId]
    savings_lkr: int
    summary_reason: str


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------
def _shop_label(shop: ShopId, data_source: Optional[str] = None) -> str:
    return config.shop_display_name(shop, data_source)


def _fmt_size_gb(gb: int) -> str:
    if gb >= 1000 and gb % 1000 == 0:
        return f"{gb // 1000} TB"
    return f"{gb} GB"


def _spec_summary(part: Part) -> str:
    """Build a concise human-readable verified spec summary for dropdown display."""
    sp = part.specs
    bits: list[str] = []
    if part.slot == "cpu":
        if sp.get("socket"):
            bits.append(str(sp["socket"]))
        if sp.get("processor_power_w") is not None:
            bits.append(f"{int(sp['processor_power_w'])}W")
        if sp.get("integrated_graphics") is True:
            bits.append("iGPU")
        elif sp.get("integrated_graphics") is False:
            bits.append("No iGPU")
    elif part.slot == "motherboard":
        if sp.get("socket"):
            bits.append(str(sp["socket"]))
        if sp.get("chipset"):
            bits.append(str(sp["chipset"]))
        if sp.get("memory_type"):
            bits.append(str(sp["memory_type"]))
        if sp.get("form_factor"):
            bits.append(str(sp["form_factor"]))
        if sp.get("board_class") is not None:
            bc = int(sp["board_class"])
            bits.append(f"Class {bc}")
    elif part.slot == "ram":
        if sp.get("ddr_generation"):
            bits.append(str(sp["ddr_generation"]))
        if sp.get("capacity_gb") is not None:
            bits.append(f"{int(sp['capacity_gb'])} GB")
        if sp.get("speed_mhz") is not None:
            bits.append(f"{int(sp['speed_mhz'])} MHz")
    elif part.slot == "cooler":
        if sp.get("supported_power_w") is not None:
            bits.append(f"{int(sp['supported_power_w'])}W")
        if sp.get("cooler_height_mm") is not None:
            h = float(sp["cooler_height_mm"])
            bits.append(f"{int(h) if h.is_integer() else h:.1f}mm" if not h.is_integer() else f"{int(h)}mm")
    elif part.slot == "gpu":
        if sp.get("vram_gb") is not None:
            bits.append(f"{int(sp['vram_gb'])} GB VRAM")
        if sp.get("board_power_w") is not None:
            bits.append(f"{int(sp['board_power_w'])}W")
        if sp.get("length_mm") is not None:
            ln = float(sp["length_mm"])
            bits.append(f"{int(ln)}mm" if ln.is_integer() else f"{ln:.1f}mm")
    elif part.slot == "ssd":
        if sp.get("capacity_gb") is not None:
            bits.append(_fmt_size_gb(int(sp["capacity_gb"])))
        stype = sp.get("storage_type")
        if stype == "m2_nvme":
            bits.append("M.2 NVMe")
        elif stype == "sata_ssd":
            bits.append("2.5\" SATA")
    elif part.slot == "hdd":
        if sp.get("capacity_gb") is not None:
            bits.append(_fmt_size_gb(int(sp["capacity_gb"])))
        bits.append("3.5\" HDD")
    elif part.slot == "psu":
        if sp.get("rated_wattage_w") is not None:
            bits.append(f"{int(sp['rated_wattage_w'])}W")
    elif part.slot == "case":
        if sp.get("case_class") is not None:
            bits.append(f"Class {int(sp['case_class'])}")
        ffs = sp.get("supported_form_factors")
        if isinstance(ffs, (tuple, list)) and ffs:
            bits.append("/".join(str(x) for x in ffs[:2]))
        if sp.get("max_gpu_length_mm") is not None:
            bits.append(f"GPU<={int(float(sp['max_gpu_length_mm']))}mm")
        if sp.get("max_cooler_height_mm") is not None:
            bits.append(f"Clr<={int(float(sp['max_cooler_height_mm']))}mm")
    return ", ".join(bits)


def _availability_badge(avail: AvailabilityTag, data_source: Optional[str] = None) -> str:
    if avail == "both":
        return "[Both Shops]"
    if avail == "shop_a":
        return f"[{config.shop_display_name('shop_a', data_source)} only]"
    return f"[{config.shop_display_name('shop_b', data_source)} only]"


def _has_critical_specs_for_manual(part: Part) -> bool:
    """Return True iff ``part`` has verified critical rule fields for its slot."""
    if part.reference_only:
        return False
    sp = part.specs
    if part.slot == "cpu":
        return sp.get("socket") is not None and sp.get("processor_power_w") is not None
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
        return (
            cap is not None
            and int(cap) >= config.MIN_PRIMARY_SSD_GB
            and sp.get("storage_type") in ("m2_nvme", "sata_ssd")
            and sp.get("drive_form") is not None
        )
    if part.slot == "hdd":
        cap = sp.get("capacity_gb")
        return (
            cap is not None
            and int(cap) > 0
            and sp.get("storage_type") == "hdd"
            and sp.get("drive_form") is not None
        )
    if part.slot == "gpu":
        return (
            sp.get("gpu_model") is not None
            and sp.get("board_power_w") is not None
            and sp.get("length_mm") is not None
        )
    if part.slot == "psu":
        w = sp.get("rated_wattage_w")
        return w is not None and int(w) > 0
    if part.slot == "case":
        return (
            sp.get("supported_form_factors") is not None
            and sp.get("max_gpu_length_mm") is not None
            and sp.get("max_cooler_height_mm") is not None
            and sp.get("case_class") is not None
        )
    return False


def _clean_selections(selections: Mapping[str, Optional[str]]) -> dict[str, str]:
    """Strip empty / None entries and keep valid slot keys."""
    out: dict[str, str] = {}
    for slot in MANUAL_SLOT_ORDER:
        val = selections.get(slot)
        if val is not None and str(val).strip() != "":
            out[slot] = str(val).strip()
    return out


def _index_unified(unified: Mapping[str, list[UnifiedPartOption]]) -> dict[str, UnifiedPartOption]:
    idx: dict[str, UnifiedPartOption] = {}
    for opts in unified.values():
        for opt in opts:
            idx[opt.key] = opt
    return idx


def _effective_storage_mode(parts: Mapping[str, Part]) -> StorageMode:
    return "ssd_hdd" if "hdd" in parts else "ssd_only"


def _active_rule_ids(
    parts: Mapping[str, Part],
    *,
    enforce_r8_without_gpu: bool,
) -> set[str]:
    """Return rule IDs whose participating slots are present in ``parts``."""
    active: set[str] = set()
    has_cpu = "cpu" in parts
    has_mobo = "motherboard" in parts
    has_ram = "ram" in parts
    has_cooler = "cooler" in parts
    has_gpu = "gpu" in parts
    has_ssd = "ssd" in parts
    has_hdd = "hdd" in parts
    has_psu = "psu" in parts
    has_case = "case" in parts

    if has_cpu and has_mobo:
        active.update({"R1", "R11"})
    if has_ram and has_mobo:
        active.add("R2")
    if has_mobo and has_case:
        active.add("R3")
    if has_gpu and has_case:
        active.add("R4")
    if has_cpu and has_cooler:
        active.update({"R5", "R7", "R12"})
    if has_cooler and has_case:
        active.add("R6")
    if has_cpu and (has_gpu or enforce_r8_without_gpu):
        active.add("R8")
    if has_cpu and has_psu:
        active.add("R9")
    if has_ssd or has_hdd:
        # Check SSD size/type immediately; check case drive bays once case is also present
        if has_case or has_ssd:
            active.add("R10")
    if has_case and (has_cpu or has_gpu or has_mobo):
        active.add("R13")
    return active


_RULES_INVOLVING_SLOT: dict[str, frozenset[str]] = {
    "cpu": frozenset({"R1", "R5", "R7", "R8", "R9", "R11", "R12", "R13"}),
    "motherboard": frozenset({"R1", "R2", "R3", "R11", "R13"}),
    "ram": frozenset({"R2"}),
    "cooler": frozenset({"R5", "R6", "R7", "R12"}),
    "gpu": frozenset({"R4", "R8", "R9", "R13"}),
    "ssd": frozenset({"R10"}),
    "hdd": frozenset({"R9", "R10"}),
    "psu": frozenset({"R9"}),
    "case": frozenset({"R3", "R4", "R6", "R10", "R13"}),
}


def _candidate_passes_partial_rules(
    slot: str,
    candidate: Part,
    other_parts: Mapping[str, Part],
    *,
    shop: ShopId,
    catalogue: Optional[list[Part]],
    allow_hdd_only: bool,
    enforce_r8_without_gpu: bool,
) -> bool:
    """Return True iff adding ``candidate`` passes all active rules involving ``slot``."""
    if not _has_critical_specs_for_manual(candidate):
        return False

    cand_parts = dict(other_parts)
    cand_parts[slot] = candidate
    build = Build(
        shop=shop,
        storage_mode=_effective_storage_mode(cand_parts),
        parts=cand_parts,
    )
    results = rules.check_build(build, catalogue=catalogue, allow_hdd_only=allow_hdd_only)
    active = _active_rule_ids(cand_parts, enforce_r8_without_gpu=enforce_r8_without_gpu)
    relevant = active & _RULES_INVOLVING_SLOT.get(slot, frozenset())

    for rr in results:
        if rr.rule_id not in relevant:
            continue
        # R10 when case is not yet chosen: ignore "case is missing" unverified for SATA SSD / HDD
        if rr.rule_id == "R10" and "case" not in cand_parts and rr.status == "unverified" and "case is missing" in rr.reason.lower():
            continue
        if rr.status not in ("pass", "warning"):
            return False
    return True


def _mean_metric_pct_gap(cand: Part, target: Part, metric_names: tuple[str, ...]) -> float:
    """Mean absolute percentile gap across shared CPU/GPU metrics (fallback if none)."""
    diffs: list[float] = []
    for m_name in metric_names:
        cm = cand.metrics.get(m_name)
        tm = target.metrics.get(m_name)
        if cm is not None and tm is not None and cm.percentile is not None and tm.percentile is not None:
            diffs.append(abs(float(cm.percentile) - float(tm.percentile)))
    if diffs:
        return sum(diffs) / len(diffs)
    # Fallback when one part lacks a benchmark percentile
    if cand.slot == "cpu":
        cw = float(cand.specs.get("processor_power_w") or 0)
        tw = float(target.specs.get("processor_power_w") or 0)
        return 100.0 + abs(cw - tw)
    if cand.slot == "gpu":
        cv = float(cand.specs.get("vram_gb") or 0)
        tv = float(target.specs.get("vram_gb") or 0)
        return 100.0 + abs(cv - tv)
    return 100.0


def _substitute_rank_key(slot: str, cand: Part, target: Part) -> tuple:
    """Deterministic slot-specific similarity ranking key (lower is closer)."""
    price_diff = abs(int(cand.price_lkr) - int(target.price_lkr))
    csp = cand.specs
    tsp = target.specs

    if slot == "cpu":
        same_sock = 0 if csp.get("socket") == tsp.get("socket") else 1
        perf_dist = round(_mean_metric_pct_gap(cand, target, ("cpu_gaming", "cpu_mt")), 4)
        same_igpu = 0 if csp.get("integrated_graphics") == tsp.get("integrated_graphics") else 1
        return (same_sock, perf_dist, same_igpu, price_diff, cand.part_id)

    if slot == "gpu":
        perf_dist = round(_mean_metric_pct_gap(cand, target, ("gpu_gaming", "gpu_compute")), 4)
        same_vendor = 0 if csp.get("gpu_vendor") == tsp.get("gpu_vendor") else 1
        vram_diff = abs(int(csp.get("vram_gb") or 0) - int(tsp.get("vram_gb") or 0))
        return (perf_dist, same_vendor, vram_diff, price_diff, cand.part_id)

    if slot == "motherboard":
        same_sock = 0 if csp.get("socket") == tsp.get("socket") else 1
        same_ddr = 0 if csp.get("memory_type") == tsp.get("memory_type") else 1
        bc_diff = abs(int(csp.get("board_class") or 0) - int(tsp.get("board_class") or 0))
        same_ff = 0 if csp.get("form_factor") == tsp.get("form_factor") else 1
        same_chip = 0 if csp.get("chipset") == tsp.get("chipset") else 1
        return (same_sock, same_ddr, bc_diff, same_ff, same_chip, price_diff, cand.part_id)

    if slot == "ram":
        same_ddr = 0 if csp.get("ddr_generation") == tsp.get("ddr_generation") else 1
        cap_diff = abs(int(csp.get("capacity_gb") or 0) - int(tsp.get("capacity_gb") or 0))
        spd_diff = abs(int(csp.get("speed_mhz") or 0) - int(tsp.get("speed_mhz") or 0))
        return (same_ddr, cap_diff, spd_diff, price_diff, cand.part_id)

    if slot == "cooler":
        t_w = int(tsp.get("supported_power_w") or 0)
        c_w = int(csp.get("supported_power_w") or 0)
        w_diff = abs(c_w - t_w)
        below_target = 0 if c_w >= t_w else 1
        h_diff = round(
            abs(float(csp.get("cooler_height_mm") or 0.0) - float(tsp.get("cooler_height_mm") or 0.0)),
            2,
        )
        return (w_diff, below_target, h_diff, price_diff, cand.part_id)

    if slot == "ssd":
        same_type = 0 if csp.get("storage_type") == tsp.get("storage_type") else 1
        cap_diff = abs(int(csp.get("capacity_gb") or 0) - int(tsp.get("capacity_gb") or 0))
        return (same_type, cap_diff, price_diff, cand.part_id)

    if slot == "hdd":
        cap_diff = abs(int(csp.get("capacity_gb") or 0) - int(tsp.get("capacity_gb") or 0))
        return (cap_diff, price_diff, cand.part_id)

    if slot == "psu":
        t_w = int(tsp.get("rated_wattage_w") or 0)
        c_w = int(csp.get("rated_wattage_w") or 0)
        w_diff = abs(c_w - t_w)
        below_target = 0 if c_w >= t_w else 1
        return (w_diff, below_target, price_diff, cand.part_id)

    if slot == "case":
        cc_diff = abs(int(csp.get("case_class") or 0) - int(tsp.get("case_class") or 0))
        clr_diff = round(
            abs(float(csp.get("max_gpu_length_mm") or 0.0) - float(tsp.get("max_gpu_length_mm") or 0.0))
            + abs(float(csp.get("max_cooler_height_mm") or 0.0) - float(tsp.get("max_cooler_height_mm") or 0.0)),
            2,
        )
        return (cc_diff, clr_diff, price_diff, cand.part_id)

    return (price_diff, cand.part_id)


def _compute_balance_for_use(
    build: Build,
    use_case: Optional[str],
) -> Optional[tuple[Literal["balanced", "gpu_limits", "cpu_limits"], int]]:
    """Compute CPU-GPU balance indicator when use_case is Gaming or Video Editing with a GPU."""
    if use_case not in ("gaming", "video_editing"):
        return None
    cpu = build.parts.get("cpu")
    gpu = build.parts.get("gpu")
    if cpu is None or gpu is None:
        return None
    if use_case == "gaming":
        cm = cpu.metrics.get("cpu_gaming")
        gm = gpu.metrics.get("gpu_gaming")
    else:
        cm = cpu.metrics.get("cpu_mt")
        gm = gpu.metrics.get("gpu_compute")
    if cm is None or gm is None or cm.percentile is None or gm.percentile is None:
        return None
    return scoring.balance_indicator(cm.percentile, gm.percentile)


# ---------------------------------------------------------------------------
# Public API (Section 22.3)
# ---------------------------------------------------------------------------
def build_unified_catalogue(
    cats: Mapping[ShopId, list[Part]],
    *,
    data_source: Optional[str] = None,
) -> dict[str, list[UnifiedPartOption]]:
    """Merge Shop A and Shop B parts into a deduplicated per-slot unified catalogue.

    Parts are matched across shops using ``prices.normalize_product_name`` (Section 23.4),
    ignoring ``reference_only`` entries.
    """
    grouped: dict[str, dict[ShopId, Part]] = {}
    slot_for_key: dict[str, Slot] = {}

    for shop in ("shop_a", "shop_b"):
        shop_id: ShopId = shop  # type: ignore[assignment]
        for part in cats.get(shop_id, []):
            if part.reference_only:
                continue
            norm = prices.normalize_product_name(part.name)
            key = f"{part.slot}:{norm}"
            if key not in grouped:
                grouped[key] = {}
                slot_for_key[key] = part.slot
            # Preserve first occurrence per shop deterministically
            if shop_id not in grouped[key]:
                grouped[key][shop_id] = part

    by_slot: dict[str, list[UnifiedPartOption]] = {s: [] for s in MANUAL_SLOT_ORDER}
    for key, parts_map in grouped.items():
        slot = slot_for_key[key]
        rep = parts_map["shop_a"] if "shop_a" in parts_map else next(iter(parts_map.values()))
        has_a = "shop_a" in parts_map
        has_b = "shop_b" in parts_map
        avail: AvailabilityTag = "both" if (has_a and has_b) else ("shop_a" if has_a else "shop_b")
        p_vals = [int(p.price_lkr) for p in parts_map.values()]
        p_min, p_max = min(p_vals), max(p_vals)
        price_txt = f"LKR {p_min:,}" if p_min == p_max else f"LKR {p_min:,} - {p_max:,}"
        spec_txt = _spec_summary(rep)
        badge = _availability_badge(avail, data_source=data_source)
        label = f"{rep.name} ({spec_txt}) — {price_txt} {badge}" if spec_txt else f"{rep.name} — {price_txt} {badge}"

        by_slot.setdefault(slot, []).append(
            UnifiedPartOption(
                key=key,
                slot=slot,
                name=rep.name,
                brand=rep.brand,
                spec_summary=spec_txt,
                availability=avail,
                parts_by_shop=dict(parts_map),
                price_min_lkr=p_min,
                price_max_lkr=p_max,
                display_label=label,
            )
        )

    for slot in by_slot:
        by_slot[slot].sort(key=lambda o: (o.price_min_lkr, o.name.lower(), o.key))
    return by_slot


def selection_readiness(
    selections: Mapping[str, Optional[str]],
    unified: Mapping[str, list[UnifiedPartOption]],
) -> tuple[bool, list[str]]:
    """Return ``(is_ready, missing_messages)`` checking all mandatory manual slots."""
    clean = _clean_selections(selections)
    idx = _index_unified(unified)
    missing: list[str] = []
    for slot in MANUAL_REQUIRED_NON_STORAGE_SLOTS:
        if slot not in clean or clean[slot] not in idx:
            missing.append(f"Select a {slot.upper()}.")
    has_ssd = "ssd" in clean and clean["ssd"] in idx
    has_hdd = "hdd" in clean and clean["hdd"] in idx
    if not has_ssd and not has_hdd:
        missing.append("Select at least one storage drive (SSD or HDD).")
    return (len(missing) == 0), missing


def summarize_partial_selection(
    selection: Mapping[str, Optional[str]],
    unified: Mapping[str, list[UnifiedPartOption]],
) -> PartialBuildSummary:
    """Compute live totals, incremental wattage, and suggested PSU for a partial manual build.

    Reuses ``config.BASE_SYSTEM_W``, ``config.HDD_EXTRA_W``, and
    ``power.recommended_psu_for_watts`` so power & PSU sizing stay 100% aligned with ``src/power.py``.
    Returns all zeros when 0 parts are selected.
    """
    clean = _clean_selections(selection)
    idx = _index_unified(unified)

    chosen_opts: dict[str, UnifiedPartOption] = {}
    for slot, key in clean.items():
        opt = idx.get(key)
        if opt is not None:
            chosen_opts[slot] = opt

    if not chosen_opts:
        return PartialBuildSummary(
            parts_chosen_count=0,
            estimated_total_min_lkr=0,
            estimated_total_max_lkr=0,
            estimated_power_w=0,
            suggested_psu_w=0,
        )

    total_min = int(sum(int(opt.price_min_lkr) for opt in chosen_opts.values()))
    total_max = int(sum(int(opt.price_max_lkr) for opt in chosen_opts.values()))

    est_w = int(config.BASE_SYSTEM_W)
    cpu_opt = chosen_opts.get("cpu")
    if cpu_opt is not None:
        cpu_w = cpu_opt.representative_part().specs.get("processor_power_w")
        if cpu_w is not None:
            est_w += int(cpu_w)

    gpu_rec_psu: Optional[int] = None
    gpu_opt = chosen_opts.get("gpu")
    if gpu_opt is not None:
        gpu_sp = gpu_opt.representative_part().specs
        gpu_w = gpu_sp.get("board_power_w")
        if gpu_w is not None:
            est_w += int(gpu_w)
        raw_rec = gpu_sp.get("recommended_psu_w")
        if raw_rec is not None and int(raw_rec) > 0:
            gpu_rec_psu = int(raw_rec)

    if "hdd" in chosen_opts:
        est_w += int(config.HDD_EXTRA_W)

    suggested_psu = power.recommended_psu_for_watts(est_w, gpu_recommended_psu_w=gpu_rec_psu)
    return PartialBuildSummary(
        parts_chosen_count=len(chosen_opts),
        estimated_total_min_lkr=total_min,
        estimated_total_max_lkr=total_max,
        estimated_power_w=est_w,
        suggested_psu_w=suggested_psu,
    )


def get_slot_filter_options(
    options: list[UnifiedPartOption],
    slot: str,
) -> dict[str, list[Any]]:
    """Return sorted distinct filter choices available for ``slot`` within ``options``."""
    keys = SLOT_FILTER_KEYS.get(slot, ("brand",))
    result: dict[str, list[Any]] = {}

    for fkey in keys:
        if fkey == "brand":
            brands = {o.brand.strip() for o in options if o.brand and o.brand.strip()}
            result[fkey] = sorted(brands, key=lambda b: b.lower())
        elif fkey == "min_tdp_w":
            avail_buckets = [
                w
                for w in COOLER_MIN_TDP_BUCKETS
                if any(
                    o.representative_part().specs.get("supported_power_w") is not None
                    and int(o.representative_part().specs["supported_power_w"]) >= w
                    for o in options
                )
            ]
            result[fkey] = avail_buckets
        elif fkey in _INT_FILTER_KEYS:
            vals = {
                int(o.representative_part().specs[fkey])
                for o in options
                if o.representative_part().specs.get(fkey) is not None
            }
            result[fkey] = sorted(vals)
        else:
            vals_str = {
                str(o.representative_part().specs[fkey]).strip()
                for o in options
                if o.representative_part().specs.get(fkey) is not None
                and str(o.representative_part().specs[fkey]).strip() != ""
            }
            result[fkey] = sorted(vals_str, key=lambda s: s.lower())

    return result


def apply_slot_filters_and_sort(
    options: list[UnifiedPartOption],
    slot: str,
    *,
    search_query: str = "",
    filters: Optional[Mapping[str, Any]] = None,
    sort_by: SortOption = "price_asc",
) -> list[UnifiedPartOption]:
    """Apply substring search, per-slot attribute filters, and deterministic sorting to ``options``."""
    if sort_by not in ("price_asc", "price_desc", "name_asc"):
        raise ValueError(f"Unknown sort_by {sort_by!r}; expected 'price_asc', 'price_desc', or 'name_asc'.")

    q = search_query.strip().lower()
    active_filters: dict[str, Any] = {}
    allowed_keys = set(SLOT_FILTER_KEYS.get(slot, ("brand",)))
    for k, v in (filters or {}).items():
        if k not in allowed_keys:
            continue
        if v is None:
            continue
        if isinstance(v, str) and v.strip().lower() in ("", "any"):
            continue
        active_filters[k] = v

    filtered: list[UnifiedPartOption] = []
    for opt in options:
        if q and q not in f"{opt.name} {opt.brand}".lower():
            continue

        sp = opt.representative_part().specs
        matched = True
        for fkey, fval in active_filters.items():
            if fkey == "brand":
                if opt.brand.strip().lower() != str(fval).strip().lower():
                    matched = False
                    break
            elif fkey == "min_tdp_w":
                supp_w = sp.get("supported_power_w")
                if supp_w is None or int(supp_w) < int(fval):
                    matched = False
                    break
            elif fkey in _INT_FILTER_KEYS:
                cur_val = sp.get(fkey)
                if cur_val is None or int(cur_val) != int(fval):
                    matched = False
                    break
            else:
                cur_val = sp.get(fkey)
                if cur_val is None or str(cur_val).strip().lower() != str(fval).strip().lower():
                    matched = False
                    break

        if matched:
            filtered.append(opt)

    if sort_by == "price_asc":
        filtered.sort(key=lambda o: (o.price_min_lkr, o.name.lower(), o.key))
    elif sort_by == "price_desc":
        filtered.sort(key=lambda o: (-o.price_min_lkr, o.name.lower(), o.key))
    else:  # name_asc
        filtered.sort(key=lambda o: (o.name.lower(), o.price_min_lkr, o.key))
    return filtered


def filter_unified_options(
    slot: str,
    selections: Mapping[str, Optional[str]],
    unified: Mapping[str, list[UnifiedPartOption]],
    cats: Mapping[ShopId, list[Part]],
    *,
    smart_filter: bool = True,
) -> list[UnifiedPartOption]:
    """Return selectable ``UnifiedPartOption`` list for ``slot``.

    - ``smart_filter=False`` (Free Mode): returns every unified option for ``slot``.
    - ``smart_filter=True`` (default): filters to verified options compatible with all
      currently selected *other* slots using ``src/rules.py`` (``R1``-``R13`` with
      ``allow_hdd_only=True``). Does not hide non-iGPU CPUs merely because GPU is not
      yet chosen.
    """
    all_opts = list(unified.get(slot, []))
    if not smart_filter:
        return all_opts

    clean = _clean_selections(selections)
    idx = _index_unified(unified)
    other_parts: dict[str, Part] = {}
    for s, key in clean.items():
        if s == slot:
            continue
        opt = idx.get(key)
        if opt is not None:
            other_parts[s] = opt.representative_part()

    # Use pooled representative parts for shop-constrained fallback checks (R11-R13)
    pooled_cat: list[Part] = []
    for shop in ("shop_a", "shop_b"):
        shop_id: ShopId = shop  # type: ignore[assignment]
        pooled_cat.extend(cats.get(shop_id, []))

    filtered: list[UnifiedPartOption] = []
    for opt in all_opts:
        cand = opt.representative_part()
        # Only pass shop catalogue matching cand.shop so R11-R13 shop checks align
        shop_cat = cats.get(cand.shop, pooled_cat)
        if _candidate_passes_partial_rules(
            slot,
            cand,
            other_parts,
            shop=cand.shop,
            catalogue=shop_cat,
            allow_hdd_only=True,
            enforce_r8_without_gpu=False,
        ):
            filtered.append(opt)
    return filtered


def evaluate_partial_selection(
    selections: Mapping[str, Optional[str]],
    unified: Mapping[str, list[UnifiedPartOption]],
    cats: Mapping[ShopId, list[Part]],
) -> list[RuleResult]:
    """Run live ``R1``-``R13`` compatibility checks on the current unified manual picks.

    Evaluates rules with ``allow_hdd_only=True``. Rules whose slots are not yet picked
    return ``unverified`` with a clear message so the UI can distinguish pending slots
    from active failures.
    """
    clean = _clean_selections(selections)
    idx = _index_unified(unified)
    parts: dict[str, Part] = {}
    for s, key in clean.items():
        opt = idx.get(key)
        if opt is not None:
            parts[s] = opt.representative_part()

    build = Build(
        shop="shop_a",
        storage_mode=_effective_storage_mode(parts),
        parts=parts,
    )
    return rules.check_build(build, catalogue=None, allow_hdd_only=True)


def rank_substitutes(
    slot: str,
    target_part: Part,
    shop_build_parts: Mapping[str, Part],
    shop: ShopId,
    shop_catalogue: list[Part],
    *,
    allow_hdd_only: bool = True,
    gpu_requested: Optional[bool] = None,
) -> list[Part]:
    """Return all compatible same-shop substitutes for ``slot``, ranked best-first.

    Filters to non-``reference_only`` parts stocked in ``shop`` that pass all active
    ``R1``-``R13`` rules with ``shop_build_parts`` (no ``fail``, no ``unverified``),
    then sorts deterministically by slot-specific performance/spec proximity and closest
    LKR price.
    """
    other_parts = {k: v for k, v in shop_build_parts.items() if k != slot}
    enforce_r8 = (gpu_requested is False) if gpu_requested is not None else ("gpu" not in other_parts and slot != "gpu")

    compatible: list[Part] = []
    for cand in shop_catalogue:
        if cand.reference_only or cand.shop != shop or cand.slot != slot:
            continue
        if _candidate_passes_partial_rules(
            slot,
            cand,
            other_parts,
            shop=shop,
            catalogue=shop_catalogue,
            allow_hdd_only=allow_hdd_only,
            enforce_r8_without_gpu=enforce_r8,
        ):
            compatible.append(cand)

    compatible.sort(key=lambda c: _substitute_rank_key(slot, c, target_part))
    return compatible


def _resolve_for_one_shop(
    shop: ShopId,
    clean_selections: Mapping[str, str],
    idx: Mapping[str, UnifiedPartOption],
    shop_catalogue: list[Part],
    *,
    overrides: Mapping[str, Part],
    use_case: Optional[str],
    resolution: Optional[Literal["1080p", "1440p", "4K"]],
) -> ManualShopComparison:
    """Resolve all selected manual slots strictly within ``shop`` (never mixing shops)."""
    selected_slots = [s for s in MANUAL_SLOT_ORDER if s in clean_selections and clean_selections[s] in idx]
    gpu_requested = "gpu" in selected_slots
    price_date = next((p.price_date for p in shop_catalogue if not p.reference_only and p.price_date), "unknown date")

    resolved_parts: dict[str, Part] = {}
    missing_slots: list[str] = []

    # Pass 1: exact matches stocked in this shop
    for slot in selected_slots:
        opt = idx[clean_selections[slot]]
        if shop in opt.parts_by_shop:
            resolved_parts[slot] = opt.parts_by_shop[shop]
        else:
            missing_slots.append(slot)

    # Pass 2: resolve unavailable slots in deterministic dependency order
    auto_subs: dict[str, Optional[Part]] = {}
    for slot in missing_slots:
        opt = idx[clean_selections[slot]]
        target_part = opt.representative_part()
        ranked = rank_substitutes(
            slot,
            target_part,
            resolved_parts,
            shop,
            shop_catalogue,
            allow_hdd_only=True,
            gpu_requested=gpu_requested,
        )
        top_auto = ranked[0] if ranked else None
        auto_subs[slot] = top_auto

        override_part = overrides.get(slot)
        if (
            override_part is not None
            and override_part.shop == shop
            and override_part.slot == slot
            and not override_part.reference_only
        ):
            resolved_parts[slot] = override_part
        elif top_auto is not None:
            resolved_parts[slot] = top_auto

    # Pass 3: compute final per-slot resolutions & full inline alternative lists against final build
    slot_resolutions: dict[str, ShopSlotResolution] = {}
    exact_count = 0
    substituted_count = 0
    missing_count = 0
    shop_lbl = _shop_label(shop)

    for slot in selected_slots:
        opt = idx[clean_selections[slot]]
        target_part = opt.representative_part()
        slot_typed: Slot = slot  # type: ignore[assignment]
        if shop in opt.parts_by_shop:
            exact_part = opt.parts_by_shop[shop]
            exact_count += 1
            slot_resolutions[slot] = ShopSlotResolution(
                slot=slot_typed,
                requested_key=opt.key,
                requested_name=opt.name,
                status="exact",
                selected_part=exact_part,
                auto_substitute=None,
                alternatives=(),
                reason=f"Exact match stocked in {shop_lbl}.",
            )
        else:
            alts = rank_substitutes(
                slot,
                target_part,
                resolved_parts,
                shop,
                shop_catalogue,
                allow_hdd_only=True,
                gpu_requested=gpu_requested,
            )
            chosen = resolved_parts.get(slot)
            if chosen is not None and all(a.part_id != chosen.part_id for a in alts):
                alts = [chosen] + alts
            if chosen is not None:
                substituted_count += 1
                is_user_override = (slot in overrides and overrides[slot].part_id == chosen.part_id)
                how = "user-selected substitute" if is_user_override else "auto-recommended closest compatible substitute"
                slot_resolutions[slot] = ShopSlotResolution(
                    slot=slot_typed,
                    requested_key=opt.key,
                    requested_name=opt.name,
                    status="substituted",
                    selected_part=chosen,
                    auto_substitute=auto_subs.get(slot),
                    alternatives=tuple(alts),
                    reason=f"Not available in {shop_lbl} — using {how}: {chosen.name} (LKR {chosen.price_lkr:,}).",
                )
            else:
                missing_count += 1
                slot_resolutions[slot] = ShopSlotResolution(
                    slot=slot_typed,
                    requested_key=opt.key,
                    requested_name=opt.name,
                    status="missing",
                    selected_part=None,
                    auto_substitute=None,
                    alternatives=tuple(alts),
                    reason=f"Not available in {shop_lbl} and no compatible substitute is stocked.",
                )

    has_all_required = (
        all(s in resolved_parts for s in MANUAL_REQUIRED_NON_STORAGE_SLOTS)
        and ("ssd" in resolved_parts or "hdd" in resolved_parts)
        and missing_count == 0
    )

    build: Optional[Build] = None
    if has_all_required:
        build = Build(
            shop=shop,
            storage_mode=_effective_storage_mode(resolved_parts),
            parts=dict(resolved_parts),
        )
        rule_results = tuple(rules.check_build(build, catalogue=shop_catalogue, allow_hdd_only=True))
    else:
        partial_b = Build(
            shop=shop,
            storage_mode=_effective_storage_mode(resolved_parts),
            parts=dict(resolved_parts),
        )
        rule_results = tuple(rules.check_build(partial_b, catalogue=shop_catalogue, allow_hdd_only=True))

    total_lkr = int(sum(int(p.price_lkr) for p in resolved_parts.values()))

    peak_w: Optional[int] = None
    psu_load_val: Optional[tuple[float, Literal["green", "amber", "red", "fail"]]] = None
    rec_psu: Optional[int] = None
    eval_build = build or Build(
        shop=shop,
        storage_mode=_effective_storage_mode(resolved_parts),
        parts=dict(resolved_parts),
    )
    try:
        peak_w = power.estimate_peak_w(eval_build)
        rec_psu = power.recommended_psu_w(eval_build)
        if "psu" in eval_build.parts:
            psu_load_val = power.psu_load(eval_build)
    except ValueError:
        pass

    suit_val: Optional[float] = None
    bal_val: Optional[tuple[Literal["balanced", "gpu_limits", "cpu_limits"], int]] = None
    notes: list[str] = []

    if build is not None:
        ref_uses = (use_case,) if use_case in config.USE_PROFILES else ("general",)
        ref_res = resolution if use_case == "gaming" else None
        ref_req = Request(
            uses=ref_uses,
            resolution=ref_res,
            budget_lkr=max(1, total_lkr),
            storage_mode=build.storage_mode,
        )
        if use_case in config.USE_PROFILES:
            try:
                suit_val = scoring.suitability(build, (use_case,), req=ref_req)
            except ValueError:
                suit_val = None
            bal_val = _compute_balance_for_use(build, use_case)

        rule_map = {r.rule_id: r for r in rule_results}
        for note in (
            explain.platform_balance_note(build, ref_req, r11_result=rule_map.get("R11")),
            explain.thermal_balance_note(build, ref_req, r7_result=rule_map.get("R7"), r12_result=rule_map.get("R12")),
            explain.chassis_balance_note(build, ref_req, r13_result=rule_map.get("R13")),
        ):
            if note:
                notes.append(note)
        if "ssd" not in build.parts and "hdd" in build.parts:
            notes.append(
                "Storage tip: HDD-only manual build selected; adding an M.2 NVMe or SATA SSD "
                "for the operating system will noticeably improve boot and app loading speed."
            )

    return ManualShopComparison(
        shop=shop,
        build=build,
        slot_resolutions=slot_resolutions,
        exact_count=exact_count,
        substituted_count=substituted_count,
        missing_count=missing_count,
        total_price_lkr=total_lkr,
        rules=rule_results,
        peak_w=peak_w,
        psu_load=psu_load_val,
        recommended_psu_w=rec_psu,
        suitability=suit_val,
        balance=bal_val,
        notes=tuple(notes),
        price_date=price_date,
    )


def compare_manual_build(
    selections: Mapping[str, Optional[str]],
    unified: Mapping[str, list[UnifiedPartOption]],
    cats: Mapping[ShopId, list[Part]],
    *,
    overrides_by_shop: Optional[Mapping[ShopId, Mapping[str, Part]]] = None,
    use_case: Optional[str] = None,
    resolution: Optional[Literal["1080p", "1440p", "4K"]] = None,
) -> ManualComparisonResult:
    """Resolve and compare a manual build across Shop A and Shop B side by side.

    Each shop column is strictly single-shop (never mixes shops). Unavailable parts in
    a shop are auto-substituted with the closest compatible stocked alternative and
    paired with all compatible alternatives for inline swapping.
    """
    clean = _clean_selections(selections)
    idx = _index_unified(unified)
    ov = overrides_by_shop or {}

    by_shop: dict[ShopId, ManualShopComparison] = {}
    for shop in ("shop_a", "shop_b"):
        shop_id: ShopId = shop  # type: ignore[assignment]
        by_shop[shop_id] = _resolve_for_one_shop(
            shop_id,
            clean,
            idx,
            cats.get(shop_id, []),
            overrides=ov.get(shop_id, {}),
            use_case=use_case,
            resolution=resolution,
        )

    comp_a = by_shop["shop_a"]
    comp_b = by_shop["shop_b"]
    a_ok = comp_a.build is not None
    b_ok = comp_b.build is not None
    lbl_a = _shop_label("shop_a")
    lbl_b = _shop_label("shop_b")

    cheaper_shop: Optional[ShopId] = None
    savings_lkr = 0
    if a_ok and b_ok:
        if comp_a.total_price_lkr < comp_b.total_price_lkr:
            cheaper_shop = "shop_a"
            savings_lkr = comp_b.total_price_lkr - comp_a.total_price_lkr
            summary = (
                f"{lbl_a} is LKR {savings_lkr:,} cheaper (LKR {comp_a.total_price_lkr:,} vs "
                f"LKR {comp_b.total_price_lkr:,}; exact matches: {lbl_a} {comp_a.exact_count}, "
                f"{lbl_b} {comp_b.exact_count})."
            )
        elif comp_b.total_price_lkr < comp_a.total_price_lkr:
            cheaper_shop = "shop_b"
            savings_lkr = comp_a.total_price_lkr - comp_b.total_price_lkr
            summary = (
                f"{lbl_b} is LKR {savings_lkr:,} cheaper (LKR {comp_b.total_price_lkr:,} vs "
                f"LKR {comp_a.total_price_lkr:,}; exact matches: {lbl_a} {comp_a.exact_count}, "
                f"{lbl_b} {comp_b.exact_count})."
            )
        else:
            summary = (
                f"Both {lbl_a} and {lbl_b} total exactly LKR {comp_a.total_price_lkr:,} "
                f"(exact matches: {lbl_a} {comp_a.exact_count}, {lbl_b} {comp_b.exact_count})."
            )
    elif a_ok:
        cheaper_shop = "shop_a"
        summary = (
            f"Only {lbl_a} can complete this build (LKR {comp_a.total_price_lkr:,}); "
            f"{lbl_b} has {comp_b.missing_count} slot(s) with no compatible substitute."
        )
    elif b_ok:
        cheaper_shop = "shop_b"
        summary = (
            f"Only {lbl_b} can complete this build (LKR {comp_b.total_price_lkr:,}); "
            f"{lbl_a} has {comp_a.missing_count} slot(s) with no compatible substitute."
        )
    else:
        summary = "Neither shop could complete all selected slots; review missing or unselected parts."

    return ManualComparisonResult(
        selections=clean,
        use_case=use_case,
        resolution=resolution if use_case == "gaming" else None,
        by_shop=by_shop,
        cheaper_shop=cheaper_shop,
        savings_lkr=savings_lkr,
        summary_reason=summary,
    )


def to_recommendation(comp: ManualComparisonResult, shop: ShopId) -> Recommendation:
    """Convert one finalised single-shop manual build into a ``Recommendation`` for CSV/PDF export."""
    shop_comp = comp.by_shop.get(shop)
    if shop_comp is None or shop_comp.build is None:
        raise ValueError(f"Cannot export Manual Build for {shop}: shop build is incomplete.")

    uses_tuple = (comp.use_case,) if comp.use_case in config.USE_PROFILES else ("general",)
    res_val = comp.resolution if comp.use_case == "gaming" else None
    req = Request(
        uses=uses_tuple,
        resolution=res_val,
        budget_lkr=max(1, shop_comp.total_price_lkr),
        storage_mode=shop_comp.build.storage_mode,
        style="best_performance",
    )

    results_by_shop: dict[ShopId, SolveResult] = {}
    rules_by_shop: dict[ShopId, tuple[RuleResult, ...]] = {}
    peak_w_by_shop: dict[ShopId, int] = {}
    psu_load_by_shop: dict[ShopId, tuple[float, Literal["green", "amber", "red", "fail"]]] = {}
    recommended_psu_w_by_shop: dict[ShopId, int] = {}
    balance_by_shop: dict[ShopId, tuple[Literal["balanced", "gpu_limits", "cpu_limits"], int]] = {}
    price_dates: dict[ShopId, str] = {}

    for s_id, s_comp in comp.by_shop.items():
        sub_notes = tuple(
            sr.reason for sr in s_comp.slot_resolutions.values() if sr.status == "substituted"
        )
        if s_comp.build is not None:
            results_by_shop[s_id] = SolveResult(
                status="optimal",
                build=s_comp.build,
                suitability=s_comp.suitability,
                changes=sub_notes,
            )
        else:
            results_by_shop[s_id] = SolveResult(
                status="infeasible",
                build=None,
                suitability=None,
                blocking=(f"{_shop_label(s_id)} could not resolve all selected slots.",),
            )
        rules_by_shop[s_id] = s_comp.rules
        if s_comp.peak_w is not None:
            peak_w_by_shop[s_id] = s_comp.peak_w
        if s_comp.psu_load is not None:
            psu_load_by_shop[s_id] = s_comp.psu_load
        if s_comp.recommended_psu_w is not None:
            recommended_psu_w_by_shop[s_id] = s_comp.recommended_psu_w
        if s_comp.balance is not None:
            balance_by_shop[s_id] = s_comp.balance
        price_dates[s_id] = s_comp.price_date

    shop_lbl = _shop_label(shop)
    choice_reason = (
        f"Manual Build ({shop_lbl}): LKR {shop_comp.total_price_lkr:,} "
        f"({shop_comp.exact_count} exact match(es), {shop_comp.substituted_count} substitute(s)). "
        f"{comp.summary_reason}"
    )

    return Recommendation(
        request=req,
        results_by_shop=results_by_shop,
        chosen_shop=shop,
        choice_reason=choice_reason,
        rules_by_shop=rules_by_shop,
        peak_w_by_shop=peak_w_by_shop,
        psu_load_by_shop=psu_load_by_shop,
        recommended_psu_w_by_shop=recommended_psu_w_by_shop,
        balance_by_shop=balance_by_shop,
        price_dates=price_dates,
    )
