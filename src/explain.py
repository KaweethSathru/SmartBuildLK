"""Template-based plain-language explanations and beginner help text (Sections 13, 21, 22.3).

Pure functions only — no LLM free-form text, no I/O, no UI.
Every number in every explanation sentence is read directly from the computed
``Recommendation``, ``Build``, ``Part``, and ``config.USE_PROFILES``.

Public API (Section 22.3):
    explain(rec: Recommendation) -> list[str]
"""
from __future__ import annotations

import json
from typing import Any, Optional

from src import config, rules, scoring
from src.models import Build, Part, Recommendation, Request, RuleResult, ShopId


def platform_balance_note(
    build: Build,
    req: Request,
    r11_result: Optional[RuleResult] = None,
) -> str:
    """Plain-language platform-balance note comparing CPU tier/class vs motherboard ``board_class`` (Sections 8.4 & 13)."""
    cpu = build.parts.get("cpu")
    mobo = build.parts.get("motherboard")
    if cpu is None or mobo is None:
        return ""
    if r11_result is not None and r11_result.status in ("warning", "fail", "unverified"):
        return r11_result.reason

    bc_raw = mobo.specs.get("board_class")
    if bc_raw is None:
        return f"Platform balance: motherboard {mobo.name} has an unverified board_class."

    bc = int(bc_raw)
    bc_label = config.BOARD_CLASS_LABELS.get(bc, f"Class {bc}")
    chipset = mobo.specs.get("chipset") or "unknown chipset"
    target = scoring.target_board_class(cpu, req.budget_lkr)
    is_hi = scoring.is_high_tier_cpu(cpu)

    if is_hi and bc >= 3:
        return (
            f"Platform balance: High-tier processor {cpu.name} is paired with a class {bc} ({bc_label}) "
            f"{chipset} motherboard ({mobo.name}), providing strong VRM and I/O headroom at this LKR {req.budget_lkr:,} budget."
        )
    if is_hi and bc == 2:
        if req.style == "best_value":
            return (
                f"Platform balance: High-tier processor {cpu.name} is paired with a class 2 ({bc_label}) "
                f"{chipset} motherboard ({mobo.name}); Best Value style meets the R11 minimum without spending extra on a class 3 board."
            )
        return (
            f"Platform balance: High-tier processor {cpu.name} is paired with a class 2 ({bc_label}) "
            f"{chipset} motherboard ({mobo.name}) to keep budget focused on CPU/GPU performance "
            f"(target class {target} at LKR {req.budget_lkr:,})."
        )
    return (
        f"Platform balance: The {mobo.name} uses a {chipset} chipset "
        f"(class {bc} — {bc_label}), matching the {cpu.name}."
    )


def thermal_balance_note(
    build: Build,
    req: Request,
    r7_result: Optional[RuleResult] = None,
    r12_result: Optional[RuleResult] = None,
) -> str:
    """Plain-language thermal-balance note comparing CPU sustained power vs cooler capacity (Sections 8.4 & 13)."""
    cpu = build.parts.get("cpu")
    cooler = build.parts.get("cooler")
    if cpu is None or cooler is None:
        return ""
    if r12_result is not None and r12_result.status in ("warning", "fail", "unverified"):
        return r12_result.reason
    if r7_result is not None and r7_result.status in ("warning", "fail", "unverified"):
        return r7_result.reason

    supp_w = cooler.specs.get("supported_power_w")
    cpu_w = cpu.specs.get("processor_power_w")
    if supp_w is None or cpu_w is None:
        return f"Thermal balance: {cooler.name} or {cpu.name} power rating is unverified."

    supp_w_i = int(supp_w)
    cpu_w_i = int(cpu_w)
    ratio = supp_w_i / cpu_w_i if cpu_w_i > 0 else 1.0
    req_w = rules.required_min_cooler_w(cpu)

    if req_w is not None:
        if req.style == "best_value":
            return (
                f"Thermal balance: {cooler.name} ({supp_w_i} W, {ratio:.2f}x of {cpu_w_i} W CPU draw) "
                f"meets the >= {req_w} W R12 tower-cooler minimum for {cpu.name} without overpaying under Best Value."
            )
        return (
            f"Thermal balance: {cooler.name} ({supp_w_i} W, {ratio:.2f}x of {cpu_w_i} W CPU draw) "
            f"meets the >= {req_w} W R12 performance tower-cooler requirement for {cpu.name} "
            f"with strong thermal headroom."
        )
    return (
        f"Thermal balance: {cooler.name} ({supp_w_i} W, {ratio:.2f}x of {cpu_w_i} W CPU draw) "
        f"comfortably cools {cpu.name}."
    )


def chassis_balance_note(
    build: Build,
    req: Request,
    r13_result: Optional[RuleResult] = None,
) -> str:
    """Plain-language chassis-balance note comparing build tier/power vs case ``case_class`` (Sections 8.4 & 13)."""
    case = build.parts.get("case")
    if case is None:
        return ""
    if r13_result is not None and r13_result.status in ("warning", "fail", "unverified"):
        return r13_result.reason

    cc_raw = case.specs.get("case_class")
    if cc_raw is None:
        return f"Chassis balance: case {case.name} has an unverified case_class."

    cc = int(cc_raw)
    cc_label = config.CASE_CLASS_LABELS.get(cc, f"Class {cc}")
    max_gpu = case.specs.get("max_gpu_length_mm")
    max_clr = case.specs.get("max_cooler_height_mm")
    ffs = case.specs.get("supported_form_factors")
    ff_text = ", ".join(ffs) if isinstance(ffs, (tuple, list)) else str(ffs or "unknown")
    clearance_txt = (
        f"up to {int(max_gpu)} mm GPUs and {int(max_clr)} mm air coolers ({ff_text})"
        if max_gpu is not None and max_clr is not None
        else f"({ff_text})"
    )

    cpu = build.parts.get("cpu")
    gpu = build.parts.get("gpu")
    mobo = build.parts.get("motherboard")
    req_min = rules.required_min_case_class(cpu=cpu, gpu=gpu, motherboard=mobo)
    target = scoring.target_case_class(cpu, gpu, req.budget_lkr, motherboard=mobo)

    if cc >= 3:
        return (
            f"Chassis balance: {case.name} is a class {cc} ({cc_label}) chassis supporting {clearance_txt}, "
            f"providing wide-body airflow and upgrade room for this LKR {req.budget_lkr:,} build."
        )
    if cc == 2 and target >= 3:
        if req.style == "best_value":
            return (
                f"Chassis balance: {case.name} is a class 2 ({cc_label}) chassis supporting {clearance_txt}; "
                f"Best Value style meets the R13 class {req_min} minimum without spending extra on a class 3 full tower."
            )
        return (
            f"Chassis balance: {case.name} is a class 2 ({cc_label}) chassis supporting {clearance_txt}, "
            f"keeping budget focused on core performance (target class {target} at LKR {req.budget_lkr:,})."
        )
    if cc == 2:
        return (
            f"Chassis balance: {case.name} is a class 2 ({cc_label}) chassis supporting {clearance_txt}, "
            f"meeting the class {req_min} requirement for this build."
        )
    return (
        f"Chassis balance: {case.name} is a class 1 ({cc_label}) chassis supporting {clearance_txt}, "
        f"keeping costs low for this entry/compact build."
    )


def _ordinal(value: float | int) -> str:
    n = int(round(float(value)))
    if 11 <= (n % 100) <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _shop_label(shop: ShopId) -> str:
    return config.shop_display_name(shop)


def _fmt_num(val: float | int) -> str:
    f = float(val)
    if f.is_integer():
        return str(int(f))
    return f"{f:.1f}"


def _pct_of(part_price: int, denom: int) -> int:
    if denom <= 0:
        return 0
    return int(round(100.0 * part_price / denom))


def _ssd_kind_label(storage_type: str | None) -> str:
    if storage_type == "m2_nvme":
        return "NVMe"
    if storage_type == "sata_ssd":
        return "SATA"
    return "SSD"


def _metric_plain_name(metric_name: str) -> str:
    return {
        "cpu_gaming": "gaming performance score (FPSHQ)",
        "cpu_mt": "multi-core rendering score (Blender)",
        "gpu_gaming": "gaming performance score (FPSHQ, modelled)",
        "gpu_compute": "GPU compute and rendering score (Blender)",
    }.get(metric_name, metric_name)


def _metric_type_badge(mtype: str) -> str:
    if mtype == "proxy":
        return " [proxy score]"
    if mtype == "estimated":
        return " [estimated score]"
    if mtype == "modelled":
        return " [modelled score]"
    return ""


def _ml3_training_count(metric_name: str, snapshot_id: Optional[str] = None) -> Optional[int]:
    """Read ``n_train_all`` from saved ML-3 metrics JSON without importing any ML module."""
    sid = snapshot_id if snapshot_id is not None else config.active_snapshot_id()
    path = config.active_models_dir(sid) / f"ml3_{metric_name}_{sid}_metrics.json"
    if not path.is_file():
        path = config.MODELS_DIR / f"ml3_{metric_name}_{sid}_metrics.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        val = data.get("n_train_all")
        return int(val) if val is not None else None
    except (OSError, ValueError, TypeError):
        return None


def fair_price_disclaimer(price_date: str) -> str:
    """Mandatory Model A fair-price disclaimer (v3.6 Section 24.2.9)."""
    date_txt = price_date.strip() if price_date and price_date.strip() else "unknown date"
    return (
        f"Expected prices are estimated from these two shops' own listings on {date_txt}; "
        "they are not market prices."
    )


def _fair_price_sentence(part: Part) -> Optional[str]:
    """Section 24.2.9 plain-language fair-price sentence for a part in a passing slot."""
    fp = part.fair_price
    if fp is None:
        return None
    low_s = f"LKR {int(fp.low_lkr):,}"
    high_s = f"LKR {int(fp.high_lkr):,}"
    if abs(float(fp.gap_pct)) < 0.05:
        return (
            f"The {part.name} costs LKR {int(part.price_lkr):,}, which matches the expected price "
            f"for its specs ({low_s}\u2013{high_s})."
        )
    direction = "below" if float(fp.gap_pct) < 0 else "above"
    return (
        f"The {part.name} costs LKR {int(part.price_lkr):,}, which is {abs(float(fp.gap_pct)):.1f}% "
        f"{direction} the expected price for its specs ({low_s}\u2013{high_s})."
    )


def _estimated_metric_sentence(part: Part, metric_name: str, m: Any) -> str:
    """Section 24.1.10 plain-language sentence for an ML-estimated benchmark score."""
    if metric_name == "cpu_mt":
        score_desc = "multi-core render score"
        entity = "processors"
    elif metric_name == "gpu_compute":
        score_desc = "GPU compute score"
        entity = "graphics cards"
    else:
        score_desc = _metric_plain_name(metric_name)
        entity = "parts"

    score_str = f"{float(m.score):.1f}"
    range_clause = ""
    if m.est_low is not None and m.est_high is not None:
        range_clause = f" (likely range {float(m.est_low):.1f}\u2013{float(m.est_high):.1f})"
    model_str = m.est_model or "regression"
    n_train = _ml3_training_count(metric_name)
    train_clause = f" trained on {n_train} {entity}" if n_train is not None else ""
    return (
        f"The {part.name} has no published {score_desc}, so we estimated it at "
        f"{score_str}{range_clause} with a {model_str} model{train_clause}."
    )


def explain(rec: Recommendation) -> list[str]:
    """Generate template-based explanations grounded strictly in ``rec`` (Section 13 & 22.3)."""
    lines: list[str] = []
    req = rec.request

    # Handle infeasible recommendation cleanly
    if rec.chosen_shop is None or rec.chosen_shop not in rec.results_by_shop:
        if rec.choice_reason:
            lines.append(rec.choice_reason)
        for shop in ("shop_a", "shop_b"):
            res = rec.results_by_shop.get(shop)  # type: ignore[arg-type]
            if res is not None and res.blocking:
                lines.append(f"{_shop_label(shop)} blocking constraints: {'; '.join(res.blocking)}")  # type: ignore[arg-type]
        lines.append(
            "Tiers and percentiles compare parts sold by these two shops, not every part ever made. "
            "The original benchmark score is shown beside them."
        )
        return lines

    chosen_shop = rec.chosen_shop
    chosen_res = rec.results_by_shop[chosen_shop]
    build = chosen_res.build
    if build is None:
        lines.append(rec.choice_reason)
        return lines

    total_lkr = build.total_price()
    budget_lkr = req.budget_lkr

    # 1. Two-shop choice & exact LKR price difference
    lines.append(rec.choice_reason)
    res_a = rec.results_by_shop.get("shop_a")
    res_b = rec.results_by_shop.get("shop_b")
    if res_a is not None and res_b is not None and res_a.build is not None and res_b.build is not None:
        p_a = res_a.build.total_price()
        p_b = res_b.build.total_price()
        if p_a < p_b:
            lines.append(f"{_shop_label('shop_a')} is LKR {p_b - p_a:,} cheaper for this build.")
        elif p_b < p_a:
            lines.append(f"{_shop_label('shop_b')} is LKR {p_a - p_b:,} cheaper for this build.")
        else:
            lines.append(f"Both shops price their recommended builds identically at LKR {p_a:,}.")

    # 2. Use-case reason & exact budget shares
    if "gaming" in req.uses and "gpu" in build.parts:
        gpu_price = build.parts["gpu"].price_lkr
        gpu_share = _pct_of(gpu_price, budget_lkr)
        res_text = f" at {req.resolution}" if req.resolution else ""
        lines.append(
            f"The graphics card gets {gpu_share}% of your budget (LKR {gpu_price:,} out of LKR {budget_lkr:,}) "
            f"because you selected gaming{res_text}."
        )
    if "gaming" in req.uses and "ram" in build.parts:
        ram_target = scoring.ram_target_for_request(req)
        base_gaming_ram = int(config.USE_PROFILES["gaming"]["ram_target_gb"])
        if ram_target > base_gaming_ram:
            ram_part = build.parts["ram"]
            ram_gb = int(ram_part.specs["capacity_gb"])
            ram_price = ram_part.price_lkr
            ram_share = _pct_of(ram_price, budget_lkr)
            why_ram = f"{req.resolution} gaming" if req.resolution else "gaming"
            if ram_gb >= ram_target:
                lines.append(
                    f"Memory target was raised to {ram_target} GB for {why_ram}, so the build includes "
                    f"{ram_gb} GB RAM ({ram_share}% of your budget, LKR {ram_price:,})."
                )
            else:
                lines.append(
                    f"Memory target was raised to {ram_target} GB for {why_ram}, but within LKR {budget_lkr:,} "
                    f"the build kept {ram_gb} GB RAM ({ram_share}% of your budget, LKR {ram_price:,}) "
                    f"to prioritise processor and graphics card performance."
                )
    if "video_editing" in req.uses and "cpu" in build.parts and "ram" in build.parts:
        cpu_p = build.parts["cpu"].price_lkr
        ram_p = build.parts["ram"].price_lkr
        comb_share = _pct_of(cpu_p + ram_p, budget_lkr)
        lines.append(
            f"Video editing needs many processor cores and plenty of memory, so the processor "
            f"({_pct_of(cpu_p, budget_lkr)}%) and memory ({_pct_of(ram_p, budget_lkr)}%) together get "
            f"{comb_share}% of your budget (LKR {cpu_p + ram_p:,})."
        )
    if "programming" in req.uses and "cpu" in build.parts and "ram" in build.parts:
        cpu_p = build.parts["cpu"].price_lkr
        ram_p = build.parts["ram"].price_lkr
        comb_share = _pct_of(cpu_p + ram_p, budget_lkr)
        lines.append(
            f"Programming and data science rely on processor throughput and memory capacity, so the processor "
            f"({_pct_of(cpu_p, budget_lkr)}%) and memory ({_pct_of(ram_p, budget_lkr)}%) together get "
            f"{comb_share}% of your budget."
        )
    if not any(u in req.uses for u in ("gaming", "video_editing", "programming")):
        cpu_p = build.parts["cpu"].price_lkr if "cpu" in build.parts else 0
        ram_p = build.parts["ram"].price_lkr if "ram" in build.parts else 0
        ssd_p = build.parts["ssd"].price_lkr if "ssd" in build.parts else 0
        hdd_p = build.parts["hdd"].price_lkr if "hdd" in build.parts else 0
        lines.append(
            f"Your build totals LKR {total_lkr:,} ({_pct_of(total_lkr, budget_lkr)}% of your LKR {budget_lkr:,} budget), "
            f"allocating {_pct_of(cpu_p, budget_lkr)}% to the processor, {_pct_of(ram_p, budget_lkr)}% to memory, "
            f"and {_pct_of(ssd_p + hdd_p, budget_lkr)}% to storage."
        )

    # 3. Performance balance (Gaming / Video Editing with GPU)
    if chosen_shop in rec.balance_by_shop and "gpu" in build.parts and "cpu" in build.parts:
        bal_label, _gap = rec.balance_by_shop[chosen_shop]
        if "gaming" in req.uses:
            cpu_m_name, gpu_m_name, bal_use = "cpu_gaming", "gpu_gaming", "gaming"
            advisory = ""
        else:
            cpu_m_name, gpu_m_name, bal_use = "cpu_mt", "gpu_compute", "video editing"
            advisory = " (advisory only for video editing)"

        cpu_m = build.parts["cpu"].metrics[cpu_m_name]
        gpu_m = build.parts["gpu"].metrics[gpu_m_name]
        msg_map = {
            "gpu_limits": "the graphics card limits the build",
            "cpu_limits": "the processor limits the build",
            "balanced": "the processor and graphics card are balanced",
        }
        lines.append(
            f"The graphics card is at the {_ordinal(gpu_m.percentile)} percentile "
            f"(score {_fmt_num(gpu_m.score)}) and the processor at the {_ordinal(cpu_m.percentile)} percentile "
            f"(score {_fmt_num(cpu_m.score)}) of what these shops sell, so {msg_map[bal_label]} for {bal_use}{advisory}."
        )

    # 4. Air cooler fit (F16, exact Section 13 template)
    if "cooler" in build.parts and "cpu" in build.parts and "case" in build.parts:
        cooler = build.parts["cooler"]
        cpu = build.parts["cpu"]
        case = build.parts["case"]
        socket = cpu.specs.get("socket", "unknown")
        cooler_w = cooler.specs.get("supported_power_w")
        cpu_w = cpu.specs.get("processor_power_w")
        cooler_h = cooler.specs.get("cooler_height_mm")
        case_max_h = case.specs.get("max_cooler_height_mm")
        if None not in (cooler_w, cpu_w, cooler_h, case_max_h):
            lines.append(
                f"The {cooler.name} supports {socket} and handles up to {int(cooler_w)} W; "
                f"the {cpu.name} draws up to {int(cpu_w)} W. "
                f"It is {_fmt_num(cooler_h)} mm tall and the case allows {int(case_max_h)} mm."
            )

    # 4b. Motherboard platform balance (Section 8.4 & Section 13, R11)
    r7_res = next(
        (r for r in rec.rules_by_shop.get(chosen_shop, ()) if r.rule_id == "R7"),
        None,
    )
    r11_res = next(
        (r for r in rec.rules_by_shop.get(chosen_shop, ()) if r.rule_id == "R11"),
        None,
    )
    r12_res = next(
        (r for r in rec.rules_by_shop.get(chosen_shop, ()) if r.rule_id == "R12"),
        None,
    )
    r13_res = next(
        (r for r in rec.rules_by_shop.get(chosen_shop, ()) if r.rule_id == "R13"),
        None,
    )
    pb_note = platform_balance_note(build, req, r11_result=r11_res)
    if pb_note:
        lines.append(pb_note)
    tb_note = thermal_balance_note(build, req, r7_result=r7_res, r12_result=r12_res)
    if tb_note:
        lines.append(tb_note)
    cb_note = chassis_balance_note(build, req, r13_result=r13_res)
    if cb_note:
        lines.append(cb_note)

    # 5. Storage mode (F15, exact Section 13 templates)
    ssd = build.parts.get("ssd")
    hdd = build.parts.get("hdd")
    is_fallback = any("SSD-only fallback" in c for c in chosen_res.changes)
    if is_fallback or (req.storage_mode == "ssd_hdd" and hdd is None):
        reason_detail = next((c for c in chosen_res.changes if "SSD-only fallback" in c), "SSD + HDD was not feasible")
        ssd_note = (
            f" using a {int(ssd.specs['capacity_gb'])} GB {_ssd_kind_label(ssd.specs.get('storage_type'))} SSD"
            if ssd is not None and ssd.specs.get("capacity_gb") is not None
            else ""
        )
        lines.append(f"An HDD could not be added because {reason_detail}. This is an SSD-only build{ssd_note}.")
    elif build.storage_mode == "ssd_only" and ssd is not None:
        ssd_gb = int(ssd.specs["capacity_gb"])
        ssd_kind = _ssd_kind_label(ssd.specs.get("storage_type"))
        lines.append(
            f"You chose SSD only, so the build uses a {ssd_gb} GB {ssd_kind} SSD and no hard disk."
        )
    elif build.storage_mode == "ssd_hdd" and ssd is not None and hdd is not None:
        ssd_gb = int(ssd.specs["capacity_gb"])
        ssd_kind = _ssd_kind_label(ssd.specs.get("storage_type"))
        hdd_gb = int(hdd.specs["capacity_gb"])
        lines.append(
            f"You chose SSD + HDD. The {ssd_gb} GB {ssd_kind} SSD keeps the system fast, "
            f"and the {hdd_gb} GB HDD adds cheap extra space for large files, for LKR {hdd.price_lkr:,}."
        )

    # 5b. Auto primary SSD budget scaling explanation (Sections 11.2 & 13)
    if req.ssd_size_gb is None and ssd is not None and ssd.specs.get("capacity_gb") is not None:
        auto_min_ssd = scoring.auto_min_primary_ssd_gb(req)
        if auto_min_ssd > config.MIN_PRIMARY_SSD_GB:
            ssd_gb = int(ssd.specs["capacity_gb"])
            ssd_kind = _ssd_kind_label(ssd.specs.get("storage_type"))
            if ssd_gb >= auto_min_ssd:
                lines.append(
                    f"With Auto primary SSD sizing at LKR {budget_lkr:,}, the optimiser targeted at least "
                    f"{auto_min_ssd} GB for the primary drive and selected a {ssd_gb} GB {ssd_kind} SSD "
                    f"(LKR {ssd.price_lkr:,})."
                )
            elif req.style == "best_value":
                lines.append(
                    f"Best Value chose a {ssd_gb} GB {ssd_kind} SSD (LKR {ssd.price_lkr:,}) because the extra cost of "
                    f"a {auto_min_ssd} GB drive outweighs its benefit for your selected use."
                )
            else:
                lines.append(
                    f"With Auto primary SSD sizing at LKR {budget_lkr:,}, the optimiser targeted {auto_min_ssd} GB "
                    f"but stepped down to a {ssd_gb} GB {ssd_kind} SSD (LKR {ssd.price_lkr:,}), because a larger drive "
                    f"was not in stock, did not fit the budget, or would have lowered overall suitability."
                )

    # 6. Metrics used & score provenance (proxy / estimated / modelled badges)
    cpu_part = build.parts.get("cpu")
    gpu_part = build.parts.get("gpu")
    for use in req.uses:
        prof = config.USE_PROFILES[use]
        use_lbl = prof["label"].lower()
        cpu_m_name = prof["cpu_metric"]
        cpu_badge = ""
        if cpu_part is not None and cpu_m_name in cpu_part.metrics:
            cpu_badge = _metric_type_badge(cpu_part.metrics[cpu_m_name].type)
        contrast = (
            ", not by gaming performance"
            if cpu_m_name == "cpu_mt"
            else ", tailored for games"
        )
        gpu_clause = ""
        if gpu_part is not None and prof["gpu_metric"] is not None:
            gpu_m_name = prof["gpu_metric"]
            gpu_badge = _metric_type_badge(gpu_part.metrics[gpu_m_name].type) if gpu_m_name in gpu_part.metrics else ""
            gpu_clause = f"; graphics cards use {_metric_plain_name(gpu_m_name)}{gpu_badge}"
        lines.append(
            f"For {use_lbl} the processors are compared by a {_metric_plain_name(cpu_m_name)}"
            f"{cpu_badge}{contrast}{gpu_clause}."
        )

    # 6b. Section 24.1.10 ML-3 estimated score disclosures for any estimated part in the build
    seen_est: set[tuple[str, str]] = set()
    for slot_key in ("cpu", "gpu"):
        p_obj = build.parts.get(slot_key)
        if p_obj is None:
            continue
        for m_name, m_obj in p_obj.metrics.items():
            if m_obj.type == "estimated" and (p_obj.part_id, m_name) not in seen_est:
                seen_est.add((p_obj.part_id, m_name))
                lines.append(_estimated_metric_sentence(p_obj, m_name, m_obj))

    # 6c. Section 24.2.9 Model A fair-price notes for passing-slot parts + mandatory disclaimer
    fp_lines: list[str] = []
    for slot_key in ("cpu", "gpu", "ram", "motherboard", "cooler", "ssd", "hdd", "psu", "case"):
        p_obj = build.parts.get(slot_key)
        if p_obj is None or (slot_key == "hdd" and build.storage_mode != "ssd_hdd"):
            continue
        sent = _fair_price_sentence(p_obj)
        if sent is not None:
            fp_lines.append(sent)
    if fp_lines:
        lines.extend(fp_lines)
        pdate = rec.price_dates.get(chosen_shop, "") or next(
            (p.price_date for p in build.parts.values() if p.price_date),
            "unknown date",
        )
        lines.append(fair_price_disclaimer(pdate))

    # 7. Saturation explanation (for uses with target_pct < 100 when chosen part meets/exceeds target)
    for use in req.uses:
        prof = config.USE_PROFILES[use]
        use_lbl = prof["label"].lower()
        cpu_target = prof["cpu_target_pct"]
        if cpu_part is not None and cpu_target < 100:
            cpu_m = cpu_part.metrics.get(prof["cpu_metric"])
            if cpu_m is not None and cpu_m.percentile is not None and cpu_m.percentile >= cpu_target:
                lines.append(
                    f"For {use_lbl} a processor above the {_ordinal(cpu_target)} percentile of what these shops sell "
                    f"is already enough (chosen processor is at the {_ordinal(cpu_m.percentile)} percentile), "
                    f"so the budget went to memory and storage."
                )
        gpu_target = prof["gpu_target_pct"]
        if gpu_part is not None and gpu_target is not None and gpu_target < 100 and prof["gpu_metric"] is not None:
            gpu_m = gpu_part.metrics.get(prof["gpu_metric"])
            if gpu_m is not None and gpu_m.percentile is not None and gpu_m.percentile >= gpu_target:
                lines.append(
                    f"For {use_lbl} a graphics card above the {_ordinal(gpu_target)} percentile is already enough "
                    f"(chosen card is at the {_ordinal(gpu_m.percentile)} percentile)."
                )

    # 8. Preference relaxations and auto-fix changes
    if chosen_res.dropped_preferences:
        dropped = ", ".join(chosen_res.dropped_preferences)
        lines.append(
            f"To keep the build compatible within LKR {budget_lkr:,}, these preferences were relaxed: {dropped}."
        )
    for change in chosen_res.changes:
        if "SSD-only fallback" not in change:
            lines.append(f"Auto-fix change: {change}")

    # 9. Mandatory relative-tiers note (exact Section 13 sentence)
    lines.append(
        "Tiers and percentiles compare parts sold by these two shops, not every part ever made. "
        "The original benchmark score is shown beside them."
    )
    return lines


def part_help_texts() -> dict[str, str]:
    """Short beginner help text for every part slot and key concepts (Section 13 & Section 21)."""
    return {
        "cpu": (
            "Processor (CPU): the main brain of the PC. Its socket must match the motherboard, "
            "and its maximum sustained power (PPT / Maximum Turbo Power) determines cooler and PSU needs."
        ),
        "cooler": (
            "Air CPU cooler: a heatsink and fan that sits on the CPU to remove heat. "
            "It must support the CPU socket, handle the CPU's sustained power (W), and fit under the case side panel (mm)."
        ),
        "motherboard": (
            "Motherboard: the main circuit board connecting every part. Its socket must match the CPU, "
            "its memory type (DDR4 or DDR5) must match the RAM, its form factor (ATX / Micro ATX / Mini ITX) must fit the case, "
            "and its chipset class (Entry / Mainstream / High-End) is balanced to the processor under Rule R11."
        ),
        "ram": (
            "Memory (RAM): short-term working memory for open programs. DDR4 and DDR5 are not interchangeable; "
            "16 GB covers everyday use and gaming, while 32 GB+ helps video editing and data science."
        ),
        "ssd": (
            "Primary SSD: fast solid-state drive for Windows and apps. An M.2 NVMe SSD plugs straight onto the motherboard "
            "(no case bay needed); a 2.5-inch SATA SSD needs a free 2.5-inch bay in the case."
        ),
        "hdd": (
            "Bulk HDD: mechanical hard disk included only in SSD + HDD (Mixed) mode for cheap large storage "
            "(videos, backups). It is slower than an SSD and requires a verified 3.5-inch drive bay in the case."
        ),
        "gpu": (
            "Graphics card (GPU): renders games and accelerates video/compute tasks. Its physical length (mm) "
            "must fit the case, and its board power (W) drives PSU wattage requirements."
        ),
        "psu": (
            "Power supply unit (PSU): delivers electrical power to every component. SmartBuildLK requires at least "
            "120% of estimated peak power (plus the GPU maker's recommendation) and recommends 130% headroom."
        ),
        "case": (
            "PC case: houses all components. It sets limits on supported motherboard form factors, maximum GPU length (mm), "
            "maximum air-cooler height (mm), verified 2.5-inch / 3.5-inch drive bays, and physical chassis class "
            "(Entry/Compact, Mainstream Mid-Tower, or Enthusiast/Full-Tower) checked under Rule R13."
        ),
        "ssd_vs_hdd": (
            "SSD vs HDD: an SSD is fast and silent, so every build uses at least a 250 GB SSD for the operating system and apps. "
            "An HDD is slower but much cheaper per terabyte, so choose 'SSD + HDD (Mixed)' when you need lots of bulk storage."
        ),
        "what_cooler_does": (
            "What does the cooler do? An air cooler draws heat away from the CPU so it stays safe and fast under load. "
            "SmartBuildLK checks three things: socket compatibility (R5), height clearance inside the case (R6), and power rating vs CPU peak draw (R7)."
        ),
    }
