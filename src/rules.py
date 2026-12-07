"""Pure compatibility rule checks R1-R13 and edit-dropdown filtering (Sections 9, 11.6, 22.3, 22.6, 22.10).

Pure functions only — no I/O, no UI.
Public API (Section 22.3):
    required_min_board_class(cpu: Part) -> int
    required_min_cooler_w(cpu: Part) -> Optional[int]
    required_min_case_class(cpu: Optional[Part] = None, gpu: Optional[Part] = None,
                            motherboard: Optional[Part] = None) -> int
    check_build(build: Build, catalogue: list[Part] | None = None, *,
                allow_hdd_only: bool = False) -> list[RuleResult]
    compatible_parts(slot: str, build: Build, catalogue: list[Part], *,
                     allow_hdd_only: bool = False) -> list[Part]
"""
from __future__ import annotations

import re
from typing import Any, Optional

from src import config, power
from src.models import Build, Part, RuleResult

_UNLOCKED_OR_X3D_RE = re.compile(r"\b\d{3,5}(?:X3D|XT|X|KF|KS|K)\b", re.I)
_HIGH_TIER_CPU_RE = re.compile(r"X3D|\bRYZEN\s+9\b|\bCORE\s+I9\b|\bCORE\s+ULTRA\s+9\b", re.I)


def required_min_board_class(cpu: Part) -> int:
    """Return minimum motherboard ``board_class`` (1 or 2) required for ``cpu`` (Section 9 R11).

    Returns ``2`` (Mainstream) if the CPU has Mid (tier 1) or High (tier 2) tier on any
    available metric, OR has an X3D / unlocked X / XT / K / KF / KS desktop suffix,
    OR has ``processor_power_w > 65``; otherwise returns ``1`` (Entry).
    """
    for m_obj in cpu.metrics.values():
        if m_obj.tier in (1, 2):
            return 2
    if _UNLOCKED_OR_X3D_RE.search(cpu.name):
        return 2
    pw = cpu.specs.get("processor_power_w")
    if pw is not None and int(pw) > 65:
        return 2
    return 1


def required_min_cooler_w(cpu: Part) -> Optional[int]:
    """Return minimum air-cooler ``supported_power_w`` for ``cpu`` under Rule R12, or ``None``.

    Returns ``config.COOLER_HIGH_CPU_MIN_W`` (220 W) if ``cpu`` is High-tier (tier 2 on any
    metric or X3D / Ryzen 9 / Core i9 / Core Ultra 9), OR has an unlocked X/XT/K/KF/KS/X3D
    suffix, OR has ``processor_power_w >= config.COOLER_HIGH_CPU_POWER_W`` (105 W).
    Otherwise returns ``None`` (governed solely by R7).
    """
    for m_obj in cpu.metrics.values():
        if m_obj.tier == 2:
            return config.COOLER_HIGH_CPU_MIN_W
    if _HIGH_TIER_CPU_RE.search(cpu.name) or _UNLOCKED_OR_X3D_RE.search(cpu.name):
        return config.COOLER_HIGH_CPU_MIN_W
    pw = cpu.specs.get("processor_power_w")
    if pw is not None and int(pw) >= config.COOLER_HIGH_CPU_POWER_W:
        return config.COOLER_HIGH_CPU_MIN_W
    return None


def required_min_case_class(
    cpu: Optional[Part] = None,
    gpu: Optional[Part] = None,
    motherboard: Optional[Part] = None,
) -> int:
    """Return minimum case ``case_class`` (1 or 2) required under Rule R13 (Section 9).

    Returns ``2`` (Mainstream Mid-Tower) if:
    - ``cpu`` is High-tier (tier 2 on any metric, or X3D / Ryzen 9 / Core i9 / Core Ultra 9); OR
    - ``gpu`` is High-tier (tier 2 on any metric) or has ``board_power_w >= CASE_HIGH_GPU_POWER_W`` (250 W); OR
    - ``motherboard`` has ``board_class == 3`` or ``form_factor == "EATX"``.
    Otherwise returns ``1`` (Entry / Compact).
    """
    if cpu is not None:
        for m_obj in cpu.metrics.values():
            if m_obj.tier == 2:
                return 2
        if _HIGH_TIER_CPU_RE.search(cpu.name):
            return 2
    if gpu is not None:
        for m_obj in gpu.metrics.values():
            if m_obj.tier == 2:
                return 2
        bp = gpu.specs.get("board_power_w")
        if bp is not None and int(bp) >= config.CASE_HIGH_GPU_POWER_W:
            return 2
    if motherboard is not None:
        bc = motherboard.specs.get("board_class")
        if bc is not None and int(bc) >= 3:
            return 2
        if motherboard.specs.get("form_factor") == "EATX":
            return 2
    return 1


def _as_items(value: Any) -> tuple[str, ...] | None:
    """Normalise a ``;``-separated list string or sequence spec value into a tuple."""
    if value is None:
        return None
    if isinstance(value, str):
        items = tuple(tok.strip() for tok in value.split(config.LIST_SEPARATOR) if tok.strip())
        return items if items else None
    items = tuple(str(v).strip() for v in value if str(v).strip())
    return items if items else None


def _check_r1(build: Build) -> RuleResult:
    """R1: CPU socket = motherboard socket."""
    cpu = build.parts.get("cpu")
    mobo = build.parts.get("motherboard")
    if cpu is None or mobo is None:
        return RuleResult("R1", "unverified", "Cannot check CPU/motherboard socket: CPU or motherboard is missing.")
    cpu_sock = cpu.specs.get("socket")
    mobo_sock = mobo.specs.get("socket")
    if cpu_sock is None or mobo_sock is None:
        return RuleResult("R1", "unverified", "CPU or motherboard socket is unknown.")
    if cpu_sock == mobo_sock:
        return RuleResult("R1", "pass", f"CPU socket ({cpu_sock}) matches motherboard socket ({mobo_sock}).")
    return RuleResult("R1", "fail", f"CPU socket ({cpu_sock}) does not match motherboard socket ({mobo_sock}).")


def _check_r2(build: Build) -> RuleResult:
    """R2: RAM DDR generation matches motherboard memory_type."""
    ram = build.parts.get("ram")
    mobo = build.parts.get("motherboard")
    if ram is None or mobo is None:
        return RuleResult("R2", "unverified", "Cannot check RAM type: RAM or motherboard is missing.")
    ram_ddr = ram.specs.get("ddr_generation")
    mobo_ddr = mobo.specs.get("memory_type")
    if ram_ddr is None or mobo_ddr is None:
        return RuleResult("R2", "unverified", "RAM DDR generation or motherboard memory type is unknown.")
    if ram_ddr == mobo_ddr:
        return RuleResult("R2", "pass", f"RAM type ({ram_ddr}) matches motherboard memory type ({mobo_ddr}).")
    return RuleResult("R2", "fail", f"RAM type ({ram_ddr}) does not match motherboard memory type ({mobo_ddr}).")


def _check_r3(build: Build) -> RuleResult:
    """R3: Motherboard form factor supported by case."""
    mobo = build.parts.get("motherboard")
    case = build.parts.get("case")
    if mobo is None or case is None:
        return RuleResult("R3", "unverified", "Cannot check motherboard fit: motherboard or case is missing.")
    ff = mobo.specs.get("form_factor")
    supported = _as_items(case.specs.get("supported_form_factors"))
    if ff is None or supported is None:
        return RuleResult("R3", "unverified", "Motherboard form factor or case supported form factors are unknown.")
    if ff in supported:
        return RuleResult("R3", "pass", f"Case supports motherboard form factor {ff}.")
    return RuleResult(
        "R3", "fail",
        f"Motherboard form factor ({ff}) is not supported by case (supports: {', '.join(supported)}).",
    )


def _check_r4(build: Build) -> RuleResult:
    """R4: GPU length <= case max_gpu_length_mm (pass if no GPU)."""
    gpu = build.parts.get("gpu")
    if gpu is None:
        return RuleResult("R4", "pass", "No dedicated graphics card in build; GPU length check not needed.")
    case = build.parts.get("case")
    if case is None:
        return RuleResult("R4", "unverified", "Cannot check GPU length: case is missing.")
    gpu_len = gpu.specs.get("length_mm")
    max_len = case.specs.get("max_gpu_length_mm")
    if gpu_len is None or max_len is None:
        return RuleResult("R4", "unverified", "GPU length or case maximum GPU length is unknown.")
    if float(gpu_len) <= float(max_len):
        return RuleResult("R4", "pass", f"GPU length ({gpu_len} mm) fits within case clearance ({max_len} mm).")
    return RuleResult("R4", "fail", f"GPU length ({gpu_len} mm) exceeds case maximum ({max_len} mm).")


def _check_r5(build: Build) -> RuleResult:
    """R5: Air cooler supports the CPU socket."""
    cpu = build.parts.get("cpu")
    cooler = build.parts.get("cooler")
    if cpu is None or cooler is None:
        return RuleResult("R5", "unverified", "Cannot check cooler socket: CPU or cooler is missing.")
    cpu_sock = cpu.specs.get("socket")
    supported = _as_items(cooler.specs.get("supported_sockets"))
    if cpu_sock is None or supported is None:
        return RuleResult("R5", "unverified", "CPU socket or cooler supported sockets are unknown.")
    if cpu_sock in supported:
        return RuleResult("R5", "pass", f"Air cooler supports CPU socket {cpu_sock}.")
    return RuleResult(
        "R5", "fail",
        f"Air cooler does not support CPU socket {cpu_sock} (supports: {', '.join(supported)}).",
    )


def _check_r6(build: Build) -> RuleResult:
    """R6: Air cooler height <= case max_cooler_height_mm."""
    cooler = build.parts.get("cooler")
    case = build.parts.get("case")
    if cooler is None or case is None:
        return RuleResult("R6", "unverified", "Cannot check cooler height: cooler or case is missing.")
    cool_h = cooler.specs.get("cooler_height_mm")
    max_h = case.specs.get("max_cooler_height_mm")
    if cool_h is None or max_h is None:
        return RuleResult("R6", "unverified", "Air cooler height or case maximum cooler height is unknown.")
    if float(cool_h) <= float(max_h):
        return RuleResult("R6", "pass", f"Air cooler height ({cool_h} mm) fits within case limit ({max_h} mm).")
    return RuleResult("R6", "fail", f"Air cooler height ({cool_h} mm) exceeds case limit ({max_h} mm).")


def _check_r7(build: Build) -> RuleResult:
    """R7: Air cooler supported_power_w vs CPU processor_power_w (Section 9 & 22.6)."""
    cpu = build.parts.get("cpu")
    cooler = build.parts.get("cooler")
    if cpu is None or cooler is None:
        return RuleResult("R7", "unverified", "Cannot check cooling capacity: CPU or cooler is missing.")
    cpu_w = cpu.specs.get("processor_power_w")
    supp_w = cooler.specs.get("supported_power_w")
    if cpu_w is None or supp_w is None:
        return RuleResult("R7", "unverified", "CPU maximum sustained power or cooler supported power is unknown.")

    cpu_w_i = int(cpu_w)
    supp_w_i = int(supp_w)
    ratio_pct = round(100.0 * supp_w_i / cpu_w_i, 1) if cpu_w_i > 0 else 100.0

    if 100 * supp_w_i >= 100 * cpu_w_i:
        return RuleResult("R7", "pass", f"Air cooler ({supp_w_i} W) meets or exceeds CPU power ({cpu_w_i} W).")
    if 100 * supp_w_i >= config.R7_WARNING_MIN_PCT * cpu_w_i:
        return RuleResult(
            "R7", "warning",
            f"Air cooler ({supp_w_i} W) is {ratio_pct}% of CPU maximum power ({cpu_w_i} W); marginal cooling headroom.",
        )
    if cpu.specs.get("boxed_cooler_included") is True:
        return RuleResult(
            "R7", "warning",
            f"Air cooler ({supp_w_i} W) is below {config.R7_WARNING_MIN_PCT}% of CPU power ({cpu_w_i} W), "
            f"softened to warning because this CPU includes a boxed cooler.",
        )
    return RuleResult(
        "R7", "fail",
        f"Air cooler ({supp_w_i} W, {ratio_pct}%) is below {config.R7_WARNING_MIN_PCT}% of CPU power ({cpu_w_i} W).",
    )


def _check_r8(build: Build) -> RuleResult:
    """R8: CPU without integrated graphics must have a dedicated GPU (Section 9 & 22.10)."""
    if "gpu" in build.parts:
        return RuleResult("R8", "pass", "Build includes a dedicated graphics card.")
    cpu = build.parts.get("cpu")
    if cpu is None:
        return RuleResult("R8", "unverified", "Cannot check graphics support: CPU is missing.")
    igpu = cpu.specs.get("integrated_graphics")
    if igpu is None:
        return RuleResult("R8", "unverified", "No dedicated GPU and CPU integrated graphics status is unknown.")
    if igpu is True:
        return RuleResult("R8", "pass", "No dedicated GPU; CPU has verified integrated graphics.")
    return RuleResult("R8", "fail", "CPU has no integrated graphics and no dedicated graphics card is selected.")


def _check_r9(build: Build) -> RuleResult:
    """R9: PSU wattage >= 1.2x peak power AND >= GPU recommended_psu_w when known (Section 9 & 22.6)."""
    psu = build.parts.get("psu")
    cpu = build.parts.get("cpu")
    gpu = build.parts.get("gpu")
    if psu is None or cpu is None:
        return RuleResult("R9", "unverified", "Cannot check PSU capacity: PSU or CPU is missing.")
    psu_w = psu.specs.get("rated_wattage_w")
    if psu_w is None or cpu.specs.get("processor_power_w") is None:
        return RuleResult("R9", "unverified", "PSU wattage or CPU power is unknown.")
    if gpu is not None and gpu.specs.get("board_power_w") is None:
        return RuleResult("R9", "unverified", "GPU board power is unknown.")

    psu_w_i = int(psu_w)
    peak_w = power.estimate_peak_w(build)
    min_margin_w = (config.PSU_HARD_MARGIN_PCT * peak_w + 99) // 100  # ceiling of 1.2 * peak_w

    if 100 * psu_w_i < config.PSU_HARD_MARGIN_PCT * peak_w:
        return RuleResult(
            "R9", "fail",
            f"PSU ({psu_w_i} W) is below {config.PSU_HARD_MARGIN_PCT}% of estimated peak power "
            f"({peak_w} W peak -> requires >= {min_margin_w} W).",
        )
    if gpu is not None and gpu.specs.get("recommended_psu_w") is not None:
        rec_gpu_psu = int(gpu.specs["recommended_psu_w"])
        if psu_w_i < rec_gpu_psu:
            return RuleResult(
                "R9", "fail",
                f"PSU ({psu_w_i} W) is below GPU recommended PSU ({rec_gpu_psu} W).",
            )
    return RuleResult(
        "R9", "pass",
        f"PSU ({psu_w_i} W) meets {config.PSU_HARD_MARGIN_PCT}% headroom for {peak_w} W estimated peak power.",
    )


def _check_r10(build: Build, *, allow_hdd_only: bool = False) -> RuleResult:
    """R10: Drive bays and storage-mode consistency (Section 9 & 22.10).

    When ``allow_hdd_only=True`` (Manual Build mode), at least one storage drive
    (SSD or HDD) is required: HDD-only builds verify ``drive_bays_3_5 >= 1`` and
    emit a non-blocking ``warning`` tip suggesting an SSD. Auto Build always uses
    the default ``allow_hdd_only=False`` where a primary SSD is mandatory.
    """
    ssd = build.parts.get("ssd")
    hdd = build.parts.get("hdd")
    case = build.parts.get("case")

    if allow_hdd_only:
        if ssd is None and hdd is None:
            return RuleResult("R10", "fail", "At least one storage drive (SSD or HDD) is required.")
    else:
        # 1. Storage-mode hard violation: SSD only with HDD present
        if build.storage_mode == "ssd_only" and hdd is not None:
            return RuleResult("R10", "fail", "SSD only mode was selected but the build contains an HDD.")

        # 2. Primary SSD always required (no HDD-only builds; must be >= MIN_PRIMARY_SSD_GB)
        if ssd is None:
            return RuleResult("R10", "fail", "No primary SSD selected; an HDD alone cannot satisfy primary storage.")

    ssd_type: Optional[str] = None
    ssd_cap: Optional[Any] = None
    if ssd is not None:
        ssd_type = ssd.specs.get("storage_type")
        if ssd_type == "hdd":
            return RuleResult("R10", "fail", "Primary storage slot contains an HDD instead of an SSD.")
        ssd_cap = ssd.specs.get("capacity_gb")
        if ssd_cap is None:
            return RuleResult("R10", "unverified", "Primary SSD capacity is unknown.")
        if int(ssd_cap) < config.MIN_PRIMARY_SSD_GB:
            return RuleResult(
                "R10", "fail",
                f"Primary SSD capacity ({ssd_cap} GB) is below minimum {config.MIN_PRIMARY_SSD_GB} GB.",
            )
        if ssd_type is None:
            return RuleResult("R10", "unverified", "Primary SSD storage type (NVMe vs SATA) is unknown.")

    # 3. Sum drive-bay requirements over selected drives
    need_25 = 1 if (ssd is not None and ssd_type == "sata_ssd") else 0
    need_35 = 1 if hdd is not None else 0

    if (need_25 > 0 or need_35 > 0) and case is None:
        return RuleResult("R10", "unverified", "Cannot verify case drive bays: case is missing.")

    if need_25 > 0:
        bays_25 = case.specs.get("drive_bays_2_5")  # type: ignore[union-attr]
        if bays_25 is None:
            return RuleResult("R10", "unverified", "SATA SSD requires a 2.5-inch bay, but case 2.5-inch bay count is unknown.")
        if int(bays_25) < need_25:
            return RuleResult("R10", "fail", f"SATA SSD needs {need_25} x 2.5-inch bay, but case has {bays_25}.")

    if need_35 > 0:
        bays_35 = case.specs.get("drive_bays_3_5")  # type: ignore[union-attr]
        if bays_35 is None:
            return RuleResult("R10", "unverified", "HDD requires a 3.5-inch bay, but case 3.5-inch bay count is unknown.")
        if int(bays_35) < need_35:
            return RuleResult("R10", "fail", f"HDD needs {need_35} x 3.5-inch bay, but case has {bays_35}.")

    # Manual Build HDD-only non-blocking informational tip
    if allow_hdd_only and ssd is None and hdd is not None:
        hdd_gb = hdd.specs.get("capacity_gb")
        bays_35_cnt = case.specs.get("drive_bays_3_5")  # type: ignore[union-attr]
        return RuleResult(
            "R10", "warning",
            f"HDD-only storage ({hdd_gb} GB HDD) fits this case's 3.5-inch bay(s) ({bays_35_cnt} available); "
            "adding an SSD is strongly recommended for faster OS boot and app loading.",
        )

    # 4. Storage-mode warning (Auto Build only): SSD + HDD selected but no HDD present
    if not allow_hdd_only and build.storage_mode == "ssd_hdd" and hdd is None:
        if case is not None and case.specs.get("drive_bays_3_5") is None:
            reason = "SSD + HDD mode selected, but no HDD is present (this case has no verified 3.5-inch bay)."
        elif case is not None and int(case.specs["drive_bays_3_5"]) == 0:
            reason = "SSD + HDD mode selected, but no HDD is present (this case has 0 3.5-inch bays)."
        else:
            reason = "SSD + HDD mode selected, but no HDD is currently in the build."
        return RuleResult("R10", "warning", reason)

    if need_35 > 0:
        return RuleResult(
            "R10", "pass",
            f"Storage mode SSD + HDD satisfied: {ssd_cap} GB {ssd_type} primary SSD + {hdd.specs.get('capacity_gb')} GB HDD fit case bays.",  # type: ignore[union-attr]
        )
    bay_note = "no drive bay required (M.2 NVMe)" if need_25 == 0 else f"fits 2.5-inch bay (case has {case.specs['drive_bays_2_5']})"  # type: ignore[index]
    return RuleResult("R10", "pass", f"Storage mode SSD only satisfied: {ssd_cap} GB {ssd_type} ({bay_note}).")


def _shop_has_eligible_board_class(
    cpu: Part,
    shop: str,
    catalogue: list[Part],
    min_class: int,
) -> bool:
    """Return True if ``catalogue`` has >=1 eligible compatible motherboard of class >= ``min_class`` for ``cpu``."""
    cpu_sock = cpu.specs.get("socket")
    if cpu_sock is None:
        return False

    shop_parts = [p for p in catalogue if not p.reference_only and p.shop == shop]
    rams = [p for p in shop_parts if p.slot == "ram" and p.specs.get("ddr_generation") is not None]
    cases = [p for p in shop_parts if p.slot == "case" and _as_items(p.specs.get("supported_form_factors")) is not None]
    avail_ddrs = {r.specs["ddr_generation"] for r in rams}
    avail_ffs = {ff for c in cases for ff in (_as_items(c.specs.get("supported_form_factors")) or ())}

    for m in shop_parts:
        if m.slot != "motherboard":
            continue
        if m.specs.get("socket") != cpu_sock:
            continue
        bc = m.specs.get("board_class")
        if bc is None or int(bc) < min_class:
            continue
        mem = m.specs.get("memory_type")
        ff = m.specs.get("form_factor")
        if rams and (mem is None or mem not in avail_ddrs):
            continue
        if cases and (ff is None or ff not in avail_ffs):
            continue
        return True
    return False


def _check_r11(build: Build, catalogue: Optional[list[Part]] = None) -> RuleResult:
    """R11: Platform balance — motherboard ``board_class`` vs CPU requirement (Section 9 & 22.6)."""
    cpu = build.parts.get("cpu")
    mobo = build.parts.get("motherboard")
    if cpu is None or mobo is None:
        return RuleResult("R11", "unverified", "Cannot check platform balance: CPU or motherboard is missing.")
    bc_raw = mobo.specs.get("board_class")
    if bc_raw is None:
        return RuleResult("R11", "unverified", "Motherboard class (board_class) is unknown because its chipset is unmapped.")

    bc = int(bc_raw)
    bc_label = config.BOARD_CLASS_LABELS.get(bc, f"Class {bc}")
    chipset = mobo.specs.get("chipset") or "unknown chipset"
    req_min = required_min_board_class(cpu)
    req_label = config.BOARD_CLASS_LABELS.get(req_min, f"Class {req_min}")

    if bc >= req_min:
        return RuleResult(
            "R11", "pass",
            f"Motherboard {mobo.name} ({chipset}, class {bc} — {bc_label}) meets the minimum class {req_min} "
            f"({req_label}) requirement for {cpu.name}.",
        )

    # Below required minimum: warning ONLY if shop catalogue is supplied and stocks zero eligible class >= req_min boards
    if catalogue is not None and not _shop_has_eligible_board_class(cpu, build.shop, catalogue, req_min):
        shop_lbl = config.shop_display_name(build.shop)
        cpu_sock = cpu.specs.get("socket") or "this socket"
        return RuleResult(
            "R11", "warning",
            f"Platform balance warning: {cpu.name} recommends at least a class {req_min} ({req_label}) motherboard, "
            f"but {shop_lbl} has no eligible class {req_min}+ {cpu_sock} motherboard in stock; "
            f"using class {bc} ({bc_label}, {chipset}) fallback.",
        )

    return RuleResult(
        "R11", "fail",
        f"Platform balance fail: {cpu.name} requires at least a class {req_min} ({req_label}) motherboard, "
        f"but {mobo.name} ({chipset}) is class {bc} ({bc_label}).",
    )


def _shop_has_qualifying_cooler(
    cpu: Part,
    shop: str,
    catalogue: list[Part],
    min_w: int,
) -> bool:
    """Return True if ``catalogue`` has >=1 eligible compatible air cooler with ``supported_power_w >= min_w``."""
    cpu_sock = cpu.specs.get("socket")
    if cpu_sock is None:
        return False
    cpu_w = cpu.specs.get("processor_power_w")
    boxed = cpu.specs.get("boxed_cooler_included") is True

    shop_parts = [p for p in catalogue if not p.reference_only and p.shop == shop]
    cases = [p for p in shop_parts if p.slot == "case" and p.specs.get("max_cooler_height_mm") is not None]
    max_case_h = max((float(c.specs["max_cooler_height_mm"]) for c in cases), default=None)

    for k in shop_parts:
        if k.slot != "cooler":
            continue
        supp_socks = _as_items(k.specs.get("supported_sockets"))
        supp_w = k.specs.get("supported_power_w")
        cool_h = k.specs.get("cooler_height_mm")
        if supp_socks is None or cpu_sock not in supp_socks or supp_w is None:
            continue
        supp_w_i = int(supp_w)
        if supp_w_i < min_w:
            continue
        if cpu_w is not None and not boxed and 100 * supp_w_i < config.R7_WARNING_MIN_PCT * int(cpu_w):
            continue
        if max_case_h is not None and (cool_h is None or float(cool_h) > max_case_h):
            continue
        return True
    return False


def _check_r12(build: Build, catalogue: Optional[list[Part]] = None) -> RuleResult:
    """R12: Thermal balance — minimum tower-cooler rating for High-tier / X3D / unlocked / >=105W CPUs."""
    cpu = build.parts.get("cpu")
    cooler = build.parts.get("cooler")
    if cpu is None or cooler is None:
        return RuleResult("R12", "unverified", "Cannot check thermal balance: CPU or air cooler is missing.")
    supp_w = cooler.specs.get("supported_power_w")
    if supp_w is None:
        return RuleResult("R12", "unverified", "Air cooler supported power is unknown; thermal balance cannot be verified.")

    supp_w_i = int(supp_w)
    req_w = required_min_cooler_w(cpu)
    if req_w is None:
        return RuleResult(
            "R12", "pass",
            f"No extra tower-cooler minimum beyond R7 for {cpu.name}; {cooler.name} ({supp_w_i} W) passes thermal balance.",
        )

    if supp_w_i >= req_w:
        return RuleResult(
            "R12", "pass",
            f"{cooler.name} ({supp_w_i} W) meets the >= {req_w} W performance tower-cooler requirement for {cpu.name}.",
        )

    if catalogue is not None and not _shop_has_qualifying_cooler(cpu, build.shop, catalogue, req_w):
        shop_lbl = config.shop_display_name(build.shop)
        cpu_sock = cpu.specs.get("socket") or "this socket"
        return RuleResult(
            "R12", "warning",
            f"Thermal balance warning: {cpu.name} recommends at least a {req_w} W performance tower cooler, "
            f"but {shop_lbl} has no eligible >= {req_w} W {cpu_sock} cooler in stock; "
            f"using {cooler.name} ({supp_w_i} W) fallback.",
        )

    return RuleResult(
        "R12", "fail",
        f"Thermal balance fail: {cpu.name} requires at least a {req_w} W performance tower cooler, "
        f"but {cooler.name} is rated at {supp_w_i} W.",
    )


def _shop_has_qualifying_case_class(
    build: Build,
    catalogue: list[Part],
    min_class: int,
) -> bool:
    """Return True if ``catalogue`` has >=1 eligible compatible case with ``case_class >= min_class``."""
    mobo = build.parts.get("motherboard")
    gpu = build.parts.get("gpu")
    cooler = build.parts.get("cooler")
    ssd = build.parts.get("ssd")

    mobo_ff = mobo.specs.get("form_factor") if mobo is not None else None
    gpu_len = gpu.specs.get("length_mm") if gpu is not None else None
    cool_h = cooler.specs.get("cooler_height_mm") if cooler is not None else None
    need_25 = ssd is not None and ssd.specs.get("storage_type") == "sata_ssd"
    need_35 = build.storage_mode == "ssd_hdd" or "hdd" in build.parts

    for c in catalogue:
        if c.reference_only or c.shop != build.shop or c.slot != "case":
            continue
        cc = c.specs.get("case_class")
        if cc is None or int(cc) < min_class:
            continue
        ffs = _as_items(c.specs.get("supported_form_factors"))
        max_g = c.specs.get("max_gpu_length_mm")
        max_c = c.specs.get("max_cooler_height_mm")
        if ffs is None or max_g is None or max_c is None:
            continue
        if mobo_ff is not None and mobo_ff not in ffs:
            continue
        if gpu_len is not None and float(gpu_len) > float(max_g):
            continue
        if cool_h is not None and float(cool_h) > float(max_c):
            continue
        if need_25:
            b25 = c.specs.get("drive_bays_2_5")
            if b25 is None or int(b25) < 1:
                continue
        if need_35:
            b35 = c.specs.get("drive_bays_3_5")
            if b35 is None or int(b35) < 1:
                continue
        return True
    return False


def _check_r13(build: Build, catalogue: Optional[list[Part]] = None) -> RuleResult:
    """R13: Chassis balance — case ``case_class`` vs build tier/power requirement (Section 9 & 22.6)."""
    case = build.parts.get("case")
    if case is None:
        return RuleResult("R13", "unverified", "Cannot check chassis balance: case is missing.")
    cc_raw = case.specs.get("case_class")
    if cc_raw is None:
        return RuleResult(
            "R13", "unverified",
            "Case class (case_class) is unknown because critical physical dimensions are missing.",
        )

    cc = int(cc_raw)
    cc_label = config.CASE_CLASS_LABELS.get(cc, f"Class {cc}")
    cpu = build.parts.get("cpu")
    gpu = build.parts.get("gpu")
    mobo = build.parts.get("motherboard")
    req_min = required_min_case_class(cpu=cpu, gpu=gpu, motherboard=mobo)
    req_label = config.CASE_CLASS_LABELS.get(req_min, f"Class {req_min}")

    if cc >= req_min:
        return RuleResult(
            "R13", "pass",
            f"Case {case.name} (class {cc} — {cc_label}) meets the minimum class {req_min} ({req_label}) chassis requirement.",
        )

    if catalogue is not None and not _shop_has_qualifying_case_class(build, catalogue, req_min):
        shop_lbl = config.shop_display_name(build.shop)
        return RuleResult(
            "R13", "warning",
            f"Chassis balance warning: this build recommends at least a class {req_min} ({req_label}) case, "
            f"but {shop_lbl} has no eligible compatible class {req_min}+ case in stock; "
            f"using {case.name} (class {cc} — {cc_label}) fallback.",
        )

    return RuleResult(
        "R13", "fail",
        f"Chassis balance fail: this build requires at least a class {req_min} ({req_label}) case, "
        f"but {case.name} is class {cc} ({cc_label}).",
    )


def check_build(
    build: Build,
    catalogue: Optional[list[Part]] = None,
    *,
    allow_hdd_only: bool = False,
) -> list[RuleResult]:
    """Run all compatibility checks R1-R13 in order (Section 22.3)."""
    return [
        _check_r1(build),
        _check_r2(build),
        _check_r3(build),
        _check_r4(build),
        _check_r5(build),
        _check_r6(build),
        _check_r7(build),
        _check_r8(build),
        _check_r9(build),
        _check_r10(build, allow_hdd_only=allow_hdd_only),
        _check_r11(build, catalogue=catalogue),
        _check_r12(build, catalogue=catalogue),
        _check_r13(build, catalogue=catalogue),
    ]


def compatible_parts(
    slot: str,
    build: Build,
    catalogue: list[Part],
    *,
    allow_hdd_only: bool = False,
) -> list[Part]:
    """Return same-shop parts for ``slot`` compatible with the other parts in ``build`` (Section 11.6).

    In Auto Build (``allow_hdd_only=False``), never adds or removes the ``hdd`` slot: in ``ssd_only``
    mode ``compatible_parts("hdd", ...)`` always returns ``[]``. Excludes any candidate that triggers
    a ``fail`` or ``unverified`` rule.
    """
    if not allow_hdd_only and slot == "hdd" and build.storage_mode == "ssd_only":
        return []

    compatible: list[Part] = []
    for part in catalogue:
        if part.reference_only or part.shop != build.shop or part.slot != slot:
            continue
        # Section 11.6: require verified 3.5" bay when HDD is active
        need_35_for_case = (
            ("hdd" in build.parts)
            if allow_hdd_only
            else (build.storage_mode == "ssd_hdd")
        )
        if slot == "case" and need_35_for_case:
            bays_35 = part.specs.get("drive_bays_3_5")
            if bays_35 is None or int(bays_35) < 1:
                continue

        candidate_parts = dict(build.parts)
        candidate_parts[slot] = part
        cand_mode = (
            ("ssd_hdd" if "hdd" in candidate_parts else "ssd_only")
            if allow_hdd_only
            else build.storage_mode
        )
        candidate_build = Build(
            shop=build.shop,
            storage_mode=cand_mode,  # type: ignore[arg-type]
            parts=candidate_parts,
            locked=build.locked,
        )
        results = check_build(candidate_build, catalogue=catalogue, allow_hdd_only=allow_hdd_only)
        if all(r.status in ("pass", "warning") for r in results):
            compatible.append(part)
    return compatible
