"""Single-shop PC build optimiser using OR-Tools CP-SAT (Sections 11, 22.3, 22.6).

Pure optimisation logic — no I/O, no UI.
Public API (Section 22.3):
    solve(req: Request, catalogue: list[Part], locks: dict[str, Part] | None = None,
          edited: dict[str, Part] | None = None) -> SolveResult
    min_feasible_price(req: Request, catalogue: list[Part]) -> Optional[int]
"""
from __future__ import annotations

import math
from typing import Any, Optional

from ortools.sat.python import cp_model

from src import config, rules, scoring
from src.models import REQUIRED_SLOTS, Build, Part, Request, ShopId, SolveResult

# Exact preference relaxation order (Section 22.6)
PREFERENCE_RELAXATION_ORDER: tuple[str, ...] = ("hdd_size", "ssd_size", "gpu_brand", "cpu_brand")


def _as_items(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(tok.strip() for tok in value.split(config.LIST_SEPARATOR) if tok.strip())
    return tuple(str(v).strip() for v in value if str(v).strip())


def _infer_shop(catalogue: list[Part]) -> Optional[ShopId]:
    shops = {p.shop for p in catalogue if not p.reference_only}
    if not shops:
        return None
    if len(shops) > 1:
        raise ValueError(f"Optimiser must run on a single shop catalogue, got shops: {sorted(shops)}")
    return next(iter(shops))


def _active_slots(req: Request) -> tuple[str, ...]:
    slots = list(REQUIRED_SLOTS)
    if scoring.gpu_required(req):
        slots.append("gpu")
    if req.storage_mode == "ssd_hdd":
        slots.append("hdd")
    return tuple(slots)


def _active_preferences(req: Request) -> list[str]:
    """Return user preferences set on ``req`` in exact Section 22.6 relaxation order."""
    prefs: list[str] = []
    if req.storage_mode == "ssd_hdd" and req.hdd_size_gb is not None:
        prefs.append("hdd_size")
    if req.ssd_size_gb is not None:
        prefs.append("ssd_size")
    if scoring.gpu_required(req) and req.gpu_brand != "any":
        prefs.append("gpu_brand")
    if req.cpu_brand != "any":
        prefs.append("cpu_brand")
    return prefs


def _eligible_by_slot(
    req: Request,
    catalogue: list[Part],
    shop: ShopId,
    slots: tuple[str, ...],
    dropped_prefs: frozenset[str] = frozenset(),
    force_include: Optional[dict[str, Part]] = None,
) -> dict[str, list[Part]]:
    """Filter eligible parts per slot, applying non-dropped preferences deterministically."""
    by_slot: dict[str, list[Part]] = {s: [] for s in slots}
    for part in catalogue:
        if part.reference_only or part.shop != shop or part.slot not in by_slot:
            continue
        if not scoring.is_eligible(part, req):
            continue

        # Apply active preferences (unless relaxed or part is explicitly edited)
        is_forced = force_include is not None and force_include.get(part.slot) == part
        if not is_forced:
            if part.slot == "cpu" and req.cpu_brand != "any" and "cpu_brand" not in dropped_prefs:
                if part.brand.lower() != req.cpu_brand.lower():
                    continue
            if part.slot == "gpu" and req.gpu_brand != "any" and "gpu_brand" not in dropped_prefs:
                if str(part.specs.get("gpu_vendor", "")).lower() != req.gpu_brand.lower():
                    continue
            if part.slot == "ssd" and req.ssd_size_gb is not None and "ssd_size" not in dropped_prefs:
                if int(part.specs["capacity_gb"]) != int(req.ssd_size_gb):
                    continue
            if part.slot == "hdd" and req.hdd_size_gb is not None and "hdd_size" not in dropped_prefs:
                if int(part.specs["capacity_gb"]) != int(req.hdd_size_gb):
                    continue

        by_slot[part.slot].append(part)

    for s in slots:
        by_slot[s].sort(key=lambda p: p.part_id)
    return by_slot


def _integer_weights(uses: tuple[str, ...], gpu_included: bool) -> dict[str, dict[str, int]]:
    """Scale per-use weights to integers summing to ``SUITABILITY_SCALE`` (1000) (Section 22.6)."""
    n_uses = len(uses)
    w_int: dict[str, dict[str, int]] = {}
    total = 0
    for u in uses:
        w = scoring.weights_for(u, gpu_included=gpu_included)
        w_int[u] = {k: int(round(config.SUITABILITY_SCALE * v / n_uses)) for k, v in w.items()}
        total += sum(w_int[u].values())
    remainder = config.SUITABILITY_SCALE - total
    w_int[uses[0]]["cpu"] += remainder
    return w_int


def _is_r7_fail(cooler: Part, cpu: Part) -> bool:
    cpu_w = int(cpu.specs["processor_power_w"])
    supp_w = int(cooler.specs["supported_power_w"])
    if 100 * supp_w >= config.R7_WARNING_MIN_PCT * cpu_w:
        return False
    return cpu.specs.get("boxed_cooler_included") is not True


def _build_base_model(
    req: Request,
    eligible: dict[str, list[Part]],
    slots: tuple[str, ...],
    enforce_budget: bool = True,
) -> tuple[cp_model.CpModel, dict[str, list[cp_model.IntVar]], cp_model.LinearExpr]:
    """Create CP-SAT model with boolean part variables and hard rules R1-R13 (+ optional budget)."""
    model = cp_model.CpModel()
    x: dict[str, list[cp_model.IntVar]] = {}
    for slot in slots:
        x[slot] = [model.NewBoolVar(f"x_{slot}_{i}") for i in range(len(eligible[slot]))]
        model.AddExactlyOne(x[slot])

    total_price = sum(
        part.price_lkr * x[slot][i]
        for slot in slots
        for i, part in enumerate(eligible[slot])
    )
    if enforce_budget:
        model.Add(total_price <= int(req.budget_lkr))

    cpus, coolers, mobos = eligible["cpu"], eligible["cooler"], eligible["motherboard"]
    rams, ssds, psus, cases = eligible["ram"], eligible["ssd"], eligible["psu"], eligible["case"]

    # R1: CPU socket == motherboard socket
    sockets = sorted({c.specs["socket"] for c in cpus} | {m.specs["socket"] for m in mobos})
    for sock in sockets:
        cpu_sum = sum(x["cpu"][i] for i, c in enumerate(cpus) if c.specs["socket"] == sock)
        mobo_sum = sum(x["motherboard"][j] for j, m in enumerate(mobos) if m.specs["socket"] == sock)
        model.Add(cpu_sum == mobo_sum)

    # R2: RAM DDR generation == motherboard memory_type
    ddrs = sorted({r.specs["ddr_generation"] for r in rams} | {m.specs["memory_type"] for m in mobos})
    for ddr in ddrs:
        ram_sum = sum(x["ram"][i] for i, r in enumerate(rams) if r.specs["ddr_generation"] == ddr)
        mobo_sum = sum(x["motherboard"][j] for j, m in enumerate(mobos) if m.specs["memory_type"] == ddr)
        model.Add(ram_sum == mobo_sum)

    # R3: Motherboard form_factor in case supported_form_factors
    for mi, mobo in enumerate(mobos):
        ff = mobo.specs["form_factor"]
        for ci, case in enumerate(cases):
            if ff not in _as_items(case.specs.get("supported_form_factors")):
                model.Add(x["motherboard"][mi] + x["case"][ci] <= 1)

    # R4: GPU length <= case max_gpu_length_mm
    if "gpu" in slots:
        gpus = eligible["gpu"]
        for gi, gpu in enumerate(gpus):
            g_len = float(gpu.specs["length_mm"])
            for ci, case in enumerate(cases):
                if g_len > float(case.specs["max_gpu_length_mm"]):
                    model.Add(x["gpu"][gi] + x["case"][ci] <= 1)

    # R5 & R7: Cooler socket support and thermal power fail pairs
    for ki, cooler in enumerate(coolers):
        supp_socks = _as_items(cooler.specs.get("supported_sockets"))
        for ui, cpu in enumerate(cpus):
            if cpu.specs["socket"] not in supp_socks or _is_r7_fail(cooler, cpu):
                model.Add(x["cooler"][ki] + x["cpu"][ui] <= 1)

    # R6: Cooler height <= case max_cooler_height_mm
    for ki, cooler in enumerate(coolers):
        c_h = float(cooler.specs["cooler_height_mm"])
        for ci, case in enumerate(cases):
            if c_h > float(case.specs["max_cooler_height_mm"]):
                model.Add(x["cooler"][ki] + x["case"][ci] <= 1)

    # R9: PSU wattage >= PSU_HARD_MARGIN_PCT% of peak power AND >= GPU recommended_psu_w
    hdd_extra = config.HDD_EXTRA_W if "hdd" in slots else 0
    cpu_power_expr = sum(int(c.specs["processor_power_w"]) * x["cpu"][i] for i, c in enumerate(cpus))
    gpu_power_expr = (
        sum(int(g.specs["board_power_w"]) * x["gpu"][i] for i, g in enumerate(eligible["gpu"]))
        if "gpu" in slots
        else 0
    )
    peak_expr = cpu_power_expr + gpu_power_expr + config.BASE_SYSTEM_W + hdd_extra
    psu_w_expr = sum(int(p.specs["rated_wattage_w"]) * x["psu"][i] for i, p in enumerate(psus))
    model.Add(config.PSU_HARD_MARGIN_PCT * peak_expr <= 100 * psu_w_expr)

    if "gpu" in slots:
        for gi, gpu in enumerate(eligible["gpu"]):
            rec_psu = gpu.specs.get("recommended_psu_w")
            if rec_psu is not None:
                for pi, psu in enumerate(psus):
                    if int(psu.specs["rated_wattage_w"]) < int(rec_psu):
                        model.Add(x["gpu"][gi] + x["psu"][pi] <= 1)

    # R10: Drive bays (SATA SSD needs >=1 2.5" bay; HDD needs >=1 3.5" bay)
    for si, ssd in enumerate(ssds):
        if ssd.specs.get("storage_type") == "sata_ssd":
            for ci, case in enumerate(cases):
                b25 = case.specs.get("drive_bays_2_5")
                if b25 is None or int(b25) < 1:
                    model.Add(x["ssd"][si] + x["case"][ci] <= 1)
    if "hdd" in slots:
        for hi, _hdd in enumerate(eligible["hdd"]):
            for ci, case in enumerate(cases):
                b35 = case.specs.get("drive_bays_3_5")
                if b35 is None or int(b35) < 1:
                    model.Add(x["hdd"][hi] + x["case"][ci] <= 1)

    # R11: Platform balance — enforce board_class >= required_min_board_class(cpu)
    # whenever this shop stocks >=1 eligible compatible motherboard of class >= req_min for that CPU
    avail_ddrs = {r.specs["ddr_generation"] for r in rams}
    avail_ffs = {ff for c in cases for ff in _as_items(c.specs.get("supported_form_factors"))}
    for ui, cpu in enumerate(cpus):
        req_min = rules.required_min_board_class(cpu)
        if req_min <= 1:
            continue
        cpu_sock = cpu.specs["socket"]
        has_higher = any(
            m.specs["socket"] == cpu_sock
            and int(m.specs["board_class"]) >= req_min
            and m.specs["memory_type"] in avail_ddrs
            and m.specs["form_factor"] in avail_ffs
            for m in mobos
        )
        if has_higher:
            for mi, mobo in enumerate(mobos):
                if mobo.specs["socket"] == cpu_sock and int(mobo.specs["board_class"]) < req_min:
                    model.Add(x["cpu"][ui] + x["motherboard"][mi] <= 1)

    # R12: Thermal balance — enforce supported_power_w >= required_min_cooler_w(cpu)
    # whenever this shop stocks >=1 eligible compatible cooler meeting the requirement
    max_case_cooler_h = max((float(c.specs["max_cooler_height_mm"]) for c in cases), default=None)
    for ui, cpu in enumerate(cpus):
        req_w = rules.required_min_cooler_w(cpu)
        if req_w is None:
            continue
        cpu_sock = cpu.specs["socket"]
        has_tower = any(
            cpu_sock in _as_items(k.specs.get("supported_sockets"))
            and not _is_r7_fail(k, cpu)
            and int(k.specs["supported_power_w"]) >= req_w
            and (max_case_cooler_h is None or float(k.specs["cooler_height_mm"]) <= max_case_cooler_h)
            for k in coolers
        )
        if has_tower:
            for ki, cooler in enumerate(coolers):
                if int(cooler.specs["supported_power_w"]) < req_w:
                    model.Add(x["cpu"][ui] + x["cooler"][ki] <= 1)

    # R13: Chassis balance — enforce case_class >= 2 for High-tier CPUs, High-tier / >=250W GPUs,
    # and Class-3 / EATX motherboards whenever this shop stocks >=1 eligible compatible Class-2+ case
    has_nvme = any(s.specs.get("storage_type") == "m2_nvme" for s in ssds)
    min_cooler_h = min((float(k.specs["cooler_height_mm"]) for k in coolers), default=None)
    c2_cases = [
        c for c in cases
        if int(c.specs["case_class"]) >= 2
        and (has_nvme or (c.specs.get("drive_bays_2_5") is not None and int(c.specs["drive_bays_2_5"]) >= 1))
        and (min_cooler_h is None or float(c.specs["max_cooler_height_mm"]) >= min_cooler_h)
    ]
    c1_case_indices = [ci for ci, c in enumerate(cases) if int(c.specs["case_class"]) < 2]
    if c2_cases and c1_case_indices:
        for ui, cpu in enumerate(cpus):
            if rules.required_min_case_class(cpu=cpu) < 2:
                continue
            cpu_ffs = {m.specs["form_factor"] for m in mobos if m.specs["socket"] == cpu.specs["socket"]}
            has_c2 = (
                any(bool(cpu_ffs & set(_as_items(c.specs.get("supported_form_factors")))) for c in c2_cases)
                if cpu_ffs
                else True
            )
            if has_c2:
                for ci in c1_case_indices:
                    model.Add(x["cpu"][ui] + x["case"][ci] <= 1)
        if "gpu" in slots:
            for gi, gpu in enumerate(eligible["gpu"]):
                if rules.required_min_case_class(gpu=gpu) < 2:
                    continue
                g_len = float(gpu.specs["length_mm"])
                if any(g_len <= float(c.specs["max_gpu_length_mm"]) for c in c2_cases):
                    for ci in c1_case_indices:
                        model.Add(x["gpu"][gi] + x["case"][ci] <= 1)
        for mi, mobo in enumerate(mobos):
            if rules.required_min_case_class(motherboard=mobo) < 2:
                continue
            m_ff = mobo.specs["form_factor"]
            if any(m_ff in _as_items(c.specs.get("supported_form_factors")) for c in c2_cases):
                for ci in c1_case_indices:
                    model.Add(x["motherboard"][mi] + x["case"][ci] <= 1)

    return model, x, total_price


def _add_suitability_and_secondary(
    model: cp_model.CpModel,
    x: dict[str, list[cp_model.IntVar]],
    eligible: dict[str, list[Part]],
    slots: tuple[str, ...],
    req: Request,
    locks: Optional[dict[str, Part]],
    edited: Optional[dict[str, Part]],
) -> tuple[
    cp_model.LinearExpr,
    cp_model.LinearExpr,
    cp_model.LinearExpr,
    cp_model.LinearExpr,
    cp_model.LinearExpr,
    cp_model.LinearExpr,
]:
    """Build integer suitability (0..1000), cooling, board-class, case-class, upgrade terms, and lock/edit penalties."""
    gpu_included = "gpu" in slots
    w_int = _integer_weights(req.uses, gpu_included=gpu_included)
    _, storage_target = scoring.targets_for(req.uses)
    ram_target = scoring.ram_target_for_request(req)

    # CPU suitability integer term
    cpu_terms = []
    for i, cpu in enumerate(eligible["cpu"]):
        c_val = 0
        for u in req.uses:
            prof = config.USE_PROFILES[u]
            pct = float(cpu.metrics[prof["cpu_metric"]].percentile)
            c_val += int(round(w_int[u]["cpu"] * min(pct / float(prof["cpu_target_pct"]), 1.0)))
        cpu_terms.append(c_val * x["cpu"][i])
    cpu_suit = sum(cpu_terms)

    # GPU suitability integer term
    gpu_suit: Any = 0
    if gpu_included:
        gpu_terms = []
        for i, gpu in enumerate(eligible["gpu"]):
            g_val = 0
            for u in req.uses:
                prof = config.USE_PROFILES[u]
                if prof["gpu_metric"] is not None and w_int[u].get("gpu", 0) > 0:
                    pct = float(gpu.metrics[prof["gpu_metric"]].percentile)
                    g_val += int(round(w_int[u]["gpu"] * min(pct / float(prof["gpu_target_pct"]), 1.0)))
            gpu_terms.append(g_val * x["gpu"][i])
        gpu_suit = sum(gpu_terms)

    # RAM suitability integer term
    w_ram = sum(w_int[u]["ram"] for u in req.uses)
    ram_suit = sum(
        int(round(w_ram * min(float(r.specs["capacity_gb"]) / float(ram_target), 1.0))) * x["ram"][i]
        for i, r in enumerate(eligible["ram"])
    )

    # Storage suitability integer variable (Section 22.6 exact linearisation)
    w_storage = sum(w_int[u]["storage"] for u in req.uses)
    hdd_num = int(round(config.HDD_CREDIT * 100))
    hdd_den = 100
    g = math.gcd(hdd_num, hdd_den)
    hdd_num //= g
    hdd_den //= g

    ssd_gb_expr = sum(int(s.specs["capacity_gb"]) * x["ssd"][i] for i, s in enumerate(eligible["ssd"]))
    hdd_gb_expr = (
        sum(int(h.specs["capacity_gb"]) * x["hdd"][i] for i, h in enumerate(eligible["hdd"]))
        if "hdd" in slots
        else 0
    )
    storage_term = model.NewIntVar(0, w_storage, "storage_term")
    model.Add(storage_term * (hdd_den * storage_target) <= w_storage * (hdd_den * ssd_gb_expr + hdd_num * hdd_gb_expr))

    suitability_int = cpu_suit + gpu_suit + ram_suit + storage_term

    # Cooling headroom pairwise boolean variables y[cooler, cpu] + CPU-neutral capacity bonus (Section 22.6)
    if req.style == "best_value":
        cool_weight = config.COOLING_HEADROOM_WEIGHT_BEST_VALUE
        cap_weight = config.COOLER_CAPACITY_WEIGHT_BEST_VALUE
    elif req.style == "upgrade_friendly":
        cool_weight = config.COOLING_HEADROOM_WEIGHT_UPGRADE
        cap_weight = config.COOLER_CAPACITY_WEIGHT_UPGRADE
    else:
        cool_weight = config.COOLING_HEADROOM_WEIGHT
        cap_weight = config.COOLER_CAPACITY_WEIGHT_BEST_PERF

    cooling_terms = []
    if cool_weight > 0:
        for ki, cooler in enumerate(eligible["cooler"]):
            supp_socks = _as_items(cooler.specs.get("supported_sockets"))
            supp_w = float(cooler.specs["supported_power_w"])
            for ui, cpu in enumerate(eligible["cpu"]):
                if cpu.specs["socket"] not in supp_socks or _is_r7_fail(cooler, cpu):
                    continue
                cpu_w = float(cpu.specs["processor_power_w"])
                ratio = min(supp_w / cpu_w, config.COOLING_HEADROOM_CAP)
                coeff = int(round(cool_weight * ratio))
                if coeff <= 0:
                    continue
                y = model.NewBoolVar(f"y_cool_{ki}_{ui}")
                model.Add(y <= x["cooler"][ki])
                model.Add(y <= x["cpu"][ui])
                model.Add(y >= x["cooler"][ki] + x["cpu"][ui] - 1)
                cooling_terms.append(coeff * y)

    if cap_weight > 0:
        cap_max = float(config.COOLER_CAPACITY_CAP_W)
        for ki, cooler in enumerate(eligible["cooler"]):
            supp_w = float(cooler.specs["supported_power_w"])
            cap_coeff = int(round(cap_weight * min(supp_w, cap_max) / cap_max))
            if cap_coeff > 0:
                cooling_terms.append(cap_coeff * x["cooler"][ki])

    cooling_term = sum(cooling_terms) if cooling_terms else 0

    # Motherboard platform-balance pairwise term y_mb[mobo, cpu] (Sections 11.3 & 22.6)
    # best_value uses bonus=0 and penalty=0 above R11 minimum so it never overpays
    board_term: Any = 0
    if req.style in ("best_performance", "upgrade_friendly"):
        bonus_w = (
            config.BOARD_CLASS_BONUS_UPGRADE
            if req.style == "upgrade_friendly"
            else config.BOARD_CLASS_BONUS_BEST_PERF
        )
        board_terms = []
        for mi, mobo in enumerate(eligible["motherboard"]):
            bc = int(mobo.specs["board_class"])
            m_sock = mobo.specs["socket"]
            for ui, cpu in enumerate(eligible["cpu"]):
                if cpu.specs["socket"] != m_sock:
                    continue
                target = scoring.target_board_class(cpu, req.budget_lkr)
                coeff = bonus_w * (min(bc, target) - 1) - config.BOARD_CLASS_PENALTY * max(0, target - bc)
                if coeff == 0:
                    continue
                y_mb = model.NewBoolVar(f"y_mb_{mi}_{ui}")
                model.Add(y_mb <= x["motherboard"][mi])
                model.Add(y_mb <= x["cpu"][ui])
                model.Add(y_mb >= x["motherboard"][mi] + x["cpu"][ui] - 1)
                board_terms.append(coeff * y_mb)
        board_term = sum(board_terms) if board_terms else 0

    # Chassis-balance case_class term (Sections 11.3 & 22.6)
    # best_value uses bonus=0 and penalty=0 above R13 minimum so it never overpays
    case_term: Any = 0
    if req.style in ("best_performance", "upgrade_friendly"):
        c_bonus_w = (
            config.CASE_CLASS_BONUS_UPGRADE
            if req.style == "upgrade_friendly"
            else config.CASE_CLASS_BONUS_BEST_PERF
        )
        c_pen = config.CASE_CLASS_PENALTY

        def _cc_coeff(cc: int, target: int) -> int:
            return c_bonus_w * (min(cc, target) - 1) - c_pen * max(0, target - cc)

        budget_i = int(req.budget_lkr)
        if config.CASE_MID_BUDGET_LKR <= budget_i < config.CASE_HIGH_BUDGET_LKR:
            # Target is identically 2 across all builds in this mid-budget band
            c_terms = [
                _cc_coeff(int(c.specs["case_class"]), 2) * x["case"][ci]
                for ci, c in enumerate(eligible["case"])
                if _cc_coeff(int(c.specs["case_class"]), 2) != 0
            ]
            case_term = sum(c_terms) if c_terms else 0
        else:
            t_lo, t_hi = (2, 3) if budget_i >= config.CASE_HIGH_BUDGET_LKR else (1, 2)
            trig_vars: list[cp_model.IntVar] = [
                x["cpu"][ui]
                for ui, u in enumerate(eligible["cpu"])
                if rules.required_min_case_class(cpu=u) >= 2
            ]
            if "gpu" in slots:
                trig_vars.extend(
                    x["gpu"][gi]
                    for gi, g in enumerate(eligible["gpu"])
                    if rules.required_min_case_class(gpu=g) >= 2
                )
            trig_vars.extend(
                x["motherboard"][mi]
                for mi, m in enumerate(eligible["motherboard"])
                if rules.required_min_case_class(motherboard=m) >= 2
            )

            if not trig_vars:
                c_terms = [
                    _cc_coeff(int(c.specs["case_class"]), t_lo) * x["case"][ci]
                    for ci, c in enumerate(eligible["case"])
                    if _cc_coeff(int(c.specs["case_class"]), t_lo) != 0
                ]
                case_term = sum(c_terms) if c_terms else 0
            else:
                hi_build = model.NewBoolVar("hi_build_case")
                model.AddMaxEquality(hi_build, trig_vars)
                c_terms = []
                for k in (1, 2, 3):
                    k_vars = [
                        x["case"][ci]
                        for ci, c in enumerate(eligible["case"])
                        if int(c.specs["case_class"]) == k
                    ]
                    if not k_vars:
                        continue
                    has_k = sum(k_vars)
                    c_lo = _cc_coeff(k, t_lo)
                    c_hi = _cc_coeff(k, t_hi)
                    if c_lo != 0:
                        c_terms.append(c_lo * has_k)
                    delta = c_hi - c_lo
                    if delta != 0:
                        y_ck = model.NewBoolVar(f"y_case_c{k}")
                        model.Add(y_ck <= hi_build)
                        model.Add(y_ck <= has_k)
                        model.Add(y_ck >= hi_build + has_k - 1)
                        c_terms.append(delta * y_ck)
                case_term = sum(c_terms) if c_terms else 0

    # Upgrade-Friendly secondary terms (PSU headroom + current sockets + modest RAM headroom)
    upgrade_term: Any = 0
    if req.style == "upgrade_friendly":
        psu_bonus = sum(
            int(round(config.UPGRADE_PSU_WEIGHT * min(int(p.specs["rated_wattage_w"]), config.UPGRADE_PSU_CAP_W) / config.UPGRADE_PSU_CAP_W))
            * x["psu"][i]
            for i, p in enumerate(eligible["psu"])
        )
        sock_bonus = sum(
            config.UPGRADE_SOCKET_WEIGHT * x["cpu"][i]
            for i, c in enumerate(eligible["cpu"])
            if c.specs.get("socket") in config.CURRENT_SOCKETS
        )
        ram_bonus = (
            sum(
                int(round(config.UPGRADE_RAM_WEIGHT * min(int(r.specs["capacity_gb"]), config.UPGRADE_RAM_CAP_GB) / config.UPGRADE_RAM_CAP_GB))
                * x["ram"][i]
                for i, r in enumerate(eligible["ram"])
            )
            if config.UPGRADE_RAM_WEIGHT > 0
            else 0
        )
        upgrade_term = psu_bonus + sock_bonus + ram_bonus

    # Soft primary M.2 NVMe preference (Sections 11.3 & 22.6; 0 in best_value)
    if req.style == "best_value":
        nvme_bonus = config.NVME_PRIMARY_BONUS_BEST_VALUE
    elif req.style == "upgrade_friendly":
        nvme_bonus = config.NVME_PRIMARY_BONUS_UPGRADE
    else:
        nvme_bonus = config.NVME_PRIMARY_BONUS_BEST_PERF
    if nvme_bonus > 0:
        nvme_terms = [
            nvme_bonus * x["ssd"][i]
            for i, s in enumerate(eligible["ssd"])
            if s.specs.get("storage_type") == "m2_nvme"
        ]
        if nvme_terms:
            case_term = case_term + sum(nvme_terms)

    # Soft locks & auto-fix edit penalties (Section 11.4, 11.5, 22.6)
    penalty_terms = []
    edited_slots = set(edited.keys()) if edited else set()
    if locks:
        for slot, lpart in locks.items():
            if slot not in slots or slot in edited_slots:
                continue
            idx = next((i for i, p in enumerate(eligible[slot]) if p.part_id == lpart.part_id), None)
            if idx is not None:
                penalty_terms.append(-config.LOCK_PENALTY * (1 - x[slot][idx]))
            else:
                penalty_terms.append(-config.LOCK_PENALTY)
    if edited:
        for slot, epart in edited.items():
            if slot not in slots:
                continue
            idx = next((i for i, p in enumerate(eligible[slot]) if p.part_id == epart.part_id), None)
            if idx is not None:
                penalty_terms.append(-config.EDIT_PENALTY * (1 - x[slot][idx]))
            else:
                penalty_terms.append(-config.EDIT_PENALTY)
    penalty_term = sum(penalty_terms) if penalty_terms else 0

    return suitability_int, cooling_term, board_term, case_term, upgrade_term, penalty_term


def _configure_solver(max_deterministic_time: float) -> cp_model.CpSolver:
    solver = cp_model.CpSolver()
    solver.parameters.random_seed = config.RANDOM_SEED
    solver.parameters.num_search_workers = 1
    solver.parameters.max_deterministic_time = float(max_deterministic_time)
    solver.parameters.max_time_in_seconds = float(config.SOLVE_TIME_LIMIT_S)
    return solver


def _extract_build(
    solver: cp_model.CpSolver,
    x: dict[str, list[cp_model.IntVar]],
    eligible: dict[str, list[Part]],
    slots: tuple[str, ...],
    shop: ShopId,
    req: Request,
    locks: Optional[dict[str, Part]],
) -> Build:
    chosen: dict[str, Part] = {}
    for slot in slots:
        for i, var in enumerate(x[slot]):
            if solver.Value(var) == 1:
                chosen[slot] = eligible[slot][i]
                break
    locked_slots = frozenset(locks.keys()) if locks else frozenset()
    return Build(shop=shop, storage_mode=req.storage_mode, parts=chosen, locked=locked_slots)


def _explain_changes(
    new_build: Build,
    locks: Optional[dict[str, Part]],
    edited: Optional[dict[str, Part]],
) -> tuple[str, ...]:
    """List every replaced locked/edited part with a plain-language reason (Section 11.5 / 22.6)."""
    if not locks and not edited:
        return ()
    previous: dict[str, Part] = {}
    if locks:
        previous.update(locks)
    if edited:
        previous.update(edited)

    changes: list[str] = []
    for slot in sorted(previous):
        if slot not in new_build.parts:
            continue
        old_part = previous[slot]
        new_part = new_build.parts[slot]
        if old_part.part_id == new_part.part_id:
            continue
        # Test placing the old part back into new_build to identify the blocking rule(s)
        probe_parts = dict(new_build.parts)
        probe_parts[slot] = old_part
        probe_build = Build(shop=new_build.shop, storage_mode=new_build.storage_mode, parts=probe_parts)
        bad_rules = [r for r in rules.check_build(probe_build) if r.status in ("fail", "unverified")]
        if bad_rules:
            reasons = "; ".join(f"{r.rule_id}: {r.reason}" for r in bad_rules)
            changes.append(f"{slot} changed from '{old_part.name}' to '{new_part.name}' because {reasons}")
        else:
            changes.append(
                f"{slot} changed from '{old_part.name}' to '{new_part.name}' to satisfy budget or build constraints."
            )
    return tuple(changes)


def _solve_once(
    req: Request,
    eligible: dict[str, list[Part]],
    slots: tuple[str, ...],
    shop: ShopId,
    locks: Optional[dict[str, Part]],
    edited: Optional[dict[str, Part]],
    max_deterministic_time: float,
    suitability_floor_int: Optional[int] = None,
    override_style: Optional[str] = None,
) -> Optional[tuple[str, Build, int]]:
    """Run Stage 1 (maximise objective) + Stage 2 (tie-break: minimise total price)."""
    if any(len(eligible[s]) == 0 for s in slots):
        return None

    style = override_style if override_style is not None else req.style
    eff_req = Request(
        uses=req.uses, resolution=req.resolution, budget_lkr=req.budget_lkr,
        cpu_brand=req.cpu_brand, gpu_brand=req.gpu_brand, storage_mode=req.storage_mode,
        ssd_size_gb=req.ssd_size_gb, hdd_size_gb=req.hdd_size_gb, style=style,  # type: ignore[arg-type]
    )

    model, x, total_price = _build_base_model(eff_req, eligible, slots, enforce_budget=True)
    suitability_int, cooling_term, board_term, case_term, upgrade_term, penalty_term = _add_suitability_and_secondary(
        model, x, eligible, slots, eff_req, locks, edited,
    )

    if suitability_floor_int is not None:
        model.Add(suitability_int >= int(suitability_floor_int))

    if style == "best_value":
        # Section 22.6: maximise 100 * suitability_int - VALUE_LAMBDA_PCT * price_int (+ scaled secondary/penalties)
        # price_int = round(1000 * total_price / budget)
        budget = max(1, int(req.budget_lkr))
        price_int = model.NewIntVar(0, 1000, "price_int")
        model.Add(2 * budget * price_int >= 2000 * total_price - budget)
        model.Add(2 * budget * price_int <= 2000 * total_price + budget)
        obj_expr = (
            100 * suitability_int
            - config.VALUE_LAMBDA_PCT * price_int
            + 100 * cooling_term
            + 100 * board_term
            + 100 * case_term
            + 100 * penalty_term
        )
    elif style == "upgrade_friendly":
        obj_expr = suitability_int + cooling_term + board_term + case_term + upgrade_term + penalty_term
    else:
        obj_expr = suitability_int + cooling_term + board_term + case_term + penalty_term

    model.Maximize(obj_expr)
    solver = _configure_solver(max_deterministic_time)
    status1 = solver.Solve(model)
    if status1 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None

    best_obj = int(round(solver.ObjectiveValue()))
    if status1 == cp_model.FEASIBLE:
        build = _extract_build(solver, x, eligible, slots, shop, req, locks)
        s_val = int(round(solver.Value(suitability_int)))
        return "feasible", build, s_val

    # Stage 2: fix best objective and minimise total price for deterministic cheapest tie-break
    model.Add(obj_expr >= best_obj)
    model.Minimize(total_price)
    solver2 = _configure_solver(max_deterministic_time)
    status2 = solver2.Solve(model)
    if status2 == cp_model.OPTIMAL:
        build = _extract_build(solver2, x, eligible, slots, shop, req, locks)
        s_val = int(round(solver2.Value(suitability_int)))
        return "optimal", build, s_val
    if status2 == cp_model.FEASIBLE:
        build = _extract_build(solver2, x, eligible, slots, shop, req, locks)
        s_val = int(round(solver2.Value(suitability_int)))
        return "feasible", build, s_val

    # Fallback to Stage 1 optimal solution if Stage 2 unexpectedly fails to find a point
    build = _extract_build(solver, x, eligible, slots, shop, req, locks)
    s_val = int(round(solver.Value(suitability_int)))
    return "optimal", build, s_val


def _diagnose_infeasible(
    req: Request,
    catalogue: list[Part],
    shop: ShopId,
    slots: tuple[str, ...],
    max_deterministic_time: float,
) -> tuple[str, ...]:
    """Produce plain-language blocking reasons explaining why no feasible build exists."""
    reasons: list[str] = []
    shop_label = config.SHOP_DISPLAY_NAMES.get(config.DATA_SOURCE, {}).get(shop, shop)
    all_relaxed = frozenset(PREFERENCE_RELAXATION_ORDER)
    eligible = _eligible_by_slot(req, catalogue, shop, slots, dropped_prefs=all_relaxed)

    empty_slots = [s for s in slots if len(eligible[s]) == 0]
    for s in empty_slots:
        slot_parts = [p for p in catalogue if not p.reference_only and p.shop == shop and p.slot == s]
        if s == "hdd" and req.storage_mode == "ssd_hdd":
            reasons.append(f"{shop_label} lists no eligible HDD, so SSD + HDD mode is not possible here.")
        elif s == "case" and req.storage_mode == "ssd_hdd":
            cases_with_35 = [p for p in slot_parts if p.specs.get("drive_bays_3_5") is not None and int(p.specs["drive_bays_3_5"]) >= 1]
            if not cases_with_35:
                reasons.append(f"No case in {shop_label} has a verified 3.5-inch drive bay, so SSD + HDD mode is not possible here.")
            else:
                reasons.append(f"No eligible case in {shop_label} has complete critical dimensions for SSD + HDD mode.")
        elif s == "gpu" and "gaming" in req.uses and req.resolution is not None and slot_parts:
            floor = config.GPU_PERCENTILE_FLOOR[req.resolution]
            reasons.append(
                f"No eligible GPU in {shop_label} meets the {req.resolution} gaming floor ({floor}th percentile) "
                f"and required metrics/specs."
            )
        else:
            reasons.append(
                f"No eligible '{s}' parts in {shop_label} ({len(slot_parts)} listed; missing critical specs or required benchmark metrics)."
            )

    if empty_slots:
        return tuple(reasons)

    # All slots have eligible parts: check minimum feasible price ignoring budget
    relaxed_req = Request(
        uses=req.uses, resolution=req.resolution, budget_lkr=req.budget_lkr,
        cpu_brand="any", gpu_brand="any" if not any(u in config.GPU_REQUIRED_USES for u in req.uses) and req.gpu_brand == "any" else req.gpu_brand,
        storage_mode=req.storage_mode, ssd_size_gb=None, hdd_size_gb=None, style=req.style,
    )
    min_p = _min_feasible_price_for_eligible(relaxed_req, eligible, slots, max_deterministic_time)
    if min_p is not None and min_p > req.budget_lkr:
        mode_lbl = config.STORAGE_MODE_LABELS[req.storage_mode]
        reasons.append(
            f"Budget LKR {req.budget_lkr:,} is below the cheapest compatible {mode_lbl} build in {shop_label} "
            f"(minimum LKR {min_p:,})."
        )
    else:
        reasons.append(
            f"No compatible combination of parts satisfies all hardware rules (R1-R13) in {shop_label} for this request."
        )
    return tuple(reasons)


def _min_feasible_price_for_eligible(
    req: Request,
    eligible: dict[str, list[Part]],
    slots: tuple[str, ...],
    max_deterministic_time: float,
) -> Optional[int]:
    if any(len(eligible[s]) == 0 for s in slots):
        return None
    model, _x, total_price = _build_base_model(req, eligible, slots, enforce_budget=False)
    model.Minimize(total_price)
    solver = _configure_solver(max_deterministic_time)
    status = solver.Solve(model)
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return int(round(solver.ObjectiveValue()))
    return None


def min_feasible_price(
    req: Request,
    catalogue: list[Part],
    *,
    max_deterministic_time: float = config.SOLVE_MAX_DETERMINISTIC_TIME,
) -> Optional[int]:
    """Minimum price (whole LKR) of a compatible build under all hard constraints and filters (Section 22.3 / 22.6)."""
    shop = _infer_shop(catalogue)
    if shop is None:
        return None
    slots = _active_slots(req)
    eligible = _eligible_by_slot(req, catalogue, shop, slots, dropped_prefs=frozenset())
    return _min_feasible_price_for_eligible(req, eligible, slots, max_deterministic_time)


def solve(
    req: Request,
    catalogue: list[Part],
    locks: dict[str, Part] | None = None,
    edited: dict[str, Part] | None = None,
    *,
    max_deterministic_time: float = config.SOLVE_MAX_DETERMINISTIC_TIME,
) -> SolveResult:
    """Solve single-shop PC build optimisation with preference relaxation, styles, locks, and auto-fix."""
    shop = _infer_shop(catalogue)
    if shop is None:
        return SolveResult(
            status="infeasible",
            build=None,
            suitability=None,
            blocking=("Shop catalogue is empty; no build can be formed.",),
        )

    slots = _active_slots(req)
    active_prefs = _active_preferences(req)

    # Try with 0 dropped preferences, then drop one at a time in exact Section 22.6 order
    for n_drop in range(len(active_prefs) + 1):
        dropped_tuple = tuple(active_prefs[:n_drop])
        dropped_set = frozenset(dropped_tuple)
        eligible = _eligible_by_slot(req, catalogue, shop, slots, dropped_prefs=dropped_set, force_include=edited)

        if any(len(eligible[s]) == 0 for s in slots):
            continue

        # Budget-aware Auto primary SSD capacity floor with graceful descending step-down
        # (never applied when user selected an explicit ssd_size_gb or edited the ssd slot)
        ssd_floors: list[int] = [config.MIN_PRIMARY_SSD_GB]
        if req.ssd_size_gb is None and (edited is None or "ssd" not in edited):
            auto_min = scoring.auto_min_primary_ssd_gb(req)
            if locks and "ssd" in locks and locks["ssd"].specs.get("capacity_gb") is not None:
                auto_min = min(auto_min, int(locks["ssd"].specs["capacity_gb"]))
            if auto_min > config.MIN_PRIMARY_SSD_GB:
                avail_caps = sorted({int(s.specs["capacity_gb"]) for s in eligible["ssd"]}, reverse=True)
                ssd_floors = []
                if any(c >= auto_min for c in avail_caps):
                    ssd_floors.append(auto_min)
                ssd_floors.extend(c for c in avail_caps if c < auto_min)
                if not ssd_floors:
                    ssd_floors = [config.MIN_PRIMARY_SSD_GB]

        solved_tuple: Optional[tuple[str, Build]] = None
        for floor_gb in ssd_floors:
            cand_ssds = [s for s in eligible["ssd"] if int(s.specs["capacity_gb"]) >= floor_gb]
            if not cand_ssds:
                continue
            elig_step = {**eligible, "ssd": cand_ssds}
            if req.style == "best_value":
                # Step A: solve Best Performance to obtain S*
                bp = _solve_once(
                    req, elig_step, slots, shop, locks, edited,
                    max_deterministic_time=max_deterministic_time,
                    override_style="best_performance",
                )
                if bp is None:
                    continue
                bp_status, _bp_build, s_star = bp
                floor_int = (config.VALUE_FLOOR_PCT * s_star + 99) // 100  # ceiling of 60% * S*
                bv = _solve_once(
                    req, elig_step, slots, shop, locks, edited,
                    max_deterministic_time=max_deterministic_time,
                    suitability_floor_int=floor_int,
                    override_style="best_value",
                )
                if bv is None:
                    continue
                bv_status, build, _s_val = bv
                final_status = "optimal" if (bp_status == "optimal" and bv_status == "optimal") else "feasible"
                solved_tuple = (final_status, build)
                break
            else:
                res = _solve_once(
                    req, elig_step, slots, shop, locks, edited,
                    max_deterministic_time=max_deterministic_time,
                )
                if res is None:
                    continue
                final_status, build, _s_val = res
                solved_tuple = (final_status, build)
                break

        if solved_tuple is None:
            continue

        final_status, build = solved_tuple
        exact_suit = scoring.suitability(build, req.uses, req=req)
        changes = _explain_changes(build, locks, edited)
        return SolveResult(
            status=final_status,  # type: ignore[arg-type]
            build=build,
            suitability=round(exact_suit, 6),
            blocking=(),
            dropped_preferences=dropped_tuple,
            changes=changes,
        )

    blocking = _diagnose_infeasible(req, catalogue, shop, slots, max_deterministic_time)
    return SolveResult(
        status="infeasible",
        build=None,
        suitability=None,
        blocking=blocking,
    )
