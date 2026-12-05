"""SmartBuildLK Streamlit dashboard (UI only — zero business rules; Sections 3, 14, 22.3, 22.7).

Allowed service calls (Section 22.3): ``data_loader``, ``recommender``, ``rules``,
``power``, ``scoring``, ``explain``, and ``export``. This file stores and displays state;
it never computes compatibility rules, scores, or optimisation logic.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Literal, Optional

import pandas as pd
import plotly.express as px
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import config, data_loader, explain, export, power, recommender, rules, scoring  # noqa: E402
from src.models import REQUIRED_SLOTS, Build, Part, Recommendation, Request, ShopId  # noqa: E402

# ---------------------------------------------------------------------------
# Display helpers (formatting only — no business rules)
# ---------------------------------------------------------------------------
STYLE_LABELS: dict[str, str] = {
    "best_performance": "Best Performance",
    "best_value": "Best Value",
    "upgrade_friendly": "Upgrade-Friendly",
}
TIER_NAMES: dict[int, str] = {0: "Entry", 1: "Mid", 2: "High"}
STATUS_ICON: dict[str, str] = {
    "pass": "PASS",
    "warning": "WARNING",
    "fail": "FAIL",
    "unverified": "UNVERIFIED",
}
LOAD_COLOUR: dict[str, str] = {
    "green": "Green (<60%)",
    "amber": "Amber (60-80%)",
    "red": "Red (>80%)",
    "fail": "FAIL (>100%)",
}
SLOT_LABELS: dict[str, str] = {
    "cpu": "CPU (Processor)",
    "cooler": "Air CPU Cooler",
    "motherboard": "Motherboard",
    "ram": "Memory (RAM)",
    "ssd": "Primary SSD",
    "hdd": "Bulk HDD",
    "gpu": "Graphics Card (GPU)",
    "psu": "Power Supply (PSU)",
    "case": "PC Case",
}


def _shop_label(shop: ShopId, source: str) -> str:
    return config.SHOP_DISPLAY_NAMES.get(source, {}).get(shop, shop)


def _fmt_size_gb(gb: int) -> str:
    if gb >= 1000 and gb % 1000 == 0:
        return f"{gb // 1000} TB"
    return f"{gb} GB"


def _fmt_metric_summary(part: Part, uses: tuple[str, ...]) -> str:
    if part.slot not in ("cpu", "gpu") or not part.metrics:
        return "—"
    chunks: list[str] = []
    seen: set[str] = set()
    for u in uses:
        prof = config.USE_PROFILES[u]
        m_name = prof["cpu_metric"] if part.slot == "cpu" else prof["gpu_metric"]
        if m_name and m_name not in seen and m_name in part.metrics:
            seen.add(m_name)
            m = part.metrics[m_name]
            t_lbl = TIER_NAMES.get(m.tier, f"Tier {m.tier}") if m.tier is not None else "n/a"
            pct_s = f"{m.percentile:.0f}th pct" if m.percentile is not None else "n/a"
            chunks.append(f"{m_name}: {m.score:.1f} ({pct_s}, {t_lbl} — percentile bands)")
    return " | ".join(chunks) if chunks else "—"


@st.cache_data(show_spinner=False)
def _load_catalogues(source: str) -> dict[ShopId, list[Part]]:
    cats: dict[ShopId, list[Part]] = {}
    for shop in ("shop_a", "shop_b"):
        shop_id: ShopId = shop  # type: ignore[assignment]
        try:
            cats[shop_id] = data_loader.load_catalogue(shop_id, source)  # type: ignore[arg-type]
        except FileNotFoundError:
            cats[shop_id] = []
    return cats


@st.cache_data(show_spinner=False)
def _cached_budgets_and_mins(
    source: str,
    uses: tuple[str, ...],
    resolution: Optional[str],
    storage_mode: str,
    cpu_brand: str,
    gpu_brand: str,
    ssd_size_gb: Optional[int],
    hdd_size_gb: Optional[int],
) -> tuple[list[int], dict[str, Optional[int]]]:
    cats = _load_catalogues(source)
    probe = Request(
        uses=uses,
        resolution=resolution,          # type: ignore[arg-type]
        budget_lkr=config.BUDGET_MAX_LKR,
        cpu_brand=cpu_brand,            # type: ignore[arg-type]
        gpu_brand=gpu_brand,            # type: ignore[arg-type]
        storage_mode=storage_mode,      # type: ignore[arg-type]
        ssd_size_gb=ssd_size_gb,
        hdd_size_gb=hdd_size_gb if storage_mode == "ssd_hdd" else None,
    )
    budgets = recommender.budget_list(probe, cats)
    mins = recommender.storage_mode_minimums(probe, cats)
    return budgets, mins  # type: ignore[return-value]


@st.cache_data(show_spinner=False)
def _cached_budget_curve(
    source: str,
    uses: tuple[str, ...],
    resolution: Optional[str],
    storage_mode: str,
    style: str,
    sample_budgets: tuple[int, ...],
) -> list[dict]:
    cats = _load_catalogues(source)
    pts: list[dict] = []
    for b in sample_budgets:
        r = Request(
            uses=uses,
            resolution=resolution,      # type: ignore[arg-type]
            budget_lkr=b,
            storage_mode=storage_mode,  # type: ignore[arg-type]
            style=style,                # type: ignore[arg-type]
        )
        rec_b = recommender.recommend(r, cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
        for s in ("shop_a", "shop_b"):
            s_id: ShopId = s  # type: ignore[assignment]
            sr = rec_b.results_by_shop.get(s_id)
            if sr is not None and sr.suitability is not None:
                pts.append({"Budget (LKR)": b, "Suitability": sr.suitability, "Shop": _shop_label(s_id, source)})
    return pts


def _init_session_state() -> None:
    """Initialise all required Section 22.7 ``st.session_state`` keys."""
    defaults = {
        "request": None,
        "recommendation": None,
        "chosen_shop": None,
        "builds": {},
        "locks": set(),
        "storage_mode": config.DEFAULT_STORAGE_MODE,
        "fallback_offer": None,
        "last_changes": (),
        "data_source": config.DATA_SOURCE,
        "what_if_rec": None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _run_autobuild(req: Request, cats: dict[ShopId, list[Part]]) -> None:
    rec = recommender.recommend(req, cats)
    st.session_state.request = req
    st.session_state.recommendation = rec
    st.session_state.chosen_shop = rec.chosen_shop
    st.session_state.builds = {
        shop: res.build
        for shop, res in rec.results_by_shop.items()
        if res.build is not None
    }
    st.session_state.locks = set()
    st.session_state.storage_mode = req.storage_mode
    st.session_state.last_changes = ()
    st.session_state.what_if_rec = None
    if rec.chosen_shop is None and req.storage_mode == "ssd_hdd":
        st.session_state.fallback_offer = recommender.ssd_only_fallback(req, cats)
    else:
        st.session_state.fallback_offer = None


# ---------------------------------------------------------------------------
# Page Setup & Initialisation
# ---------------------------------------------------------------------------
_init_session_state()
source: str = st.session_state.data_source
cats = _load_catalogues(source)

st.set_page_config(page_title=config.app_header(source), layout="wide")
st.title(config.app_header(source))

if source == "sample":
    st.warning(config.SYNTHETIC_BANNER_TEXT)

# ---------------------------------------------------------------------------
# Sidebar — Input Panel (exact Section 22.7 order; selection widgets only)
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("Build Requirements")

    # 1. Uses (multiselect; at least one)
    use_keys = list(config.USE_PROFILES.keys())
    selected_uses_list = st.multiselect(
        "Uses",
        options=use_keys,
        default=["gaming"],
        format_func=lambda k: config.USE_PROFILES[k]["label"],
    )
    if not selected_uses_list:
        st.error("Please select at least one use.")
        selected_uses_list = ["gaming"]
    selected_uses = tuple(selected_uses_list)

    # 2. Gaming resolution (shown ONLY if Gaming is selected)
    resolution: Optional[Literal["1080p", "1440p", "4K"]] = None
    if "gaming" in selected_uses:
        resolution = st.selectbox(
            "Gaming resolution",
            options=list(config.GAMING_RESOLUTIONS),
            index=0,
        )  # type: ignore[assignment]

    # 3. Storage mode (SSD only / SSD + HDD (Mixed))
    mode_keys: list[Literal["ssd_only", "ssd_hdd"]] = ["ssd_only", "ssd_hdd"]
    prev_mode = st.session_state.storage_mode
    storage_mode: Literal["ssd_only", "ssd_hdd"] = st.selectbox(
        "Storage mode",
        options=mode_keys,
        index=mode_keys.index(prev_mode) if prev_mode in mode_keys else 0,
        format_func=lambda m: config.STORAGE_MODE_LABELS[m],
    )  # type: ignore[assignment]
    if "video_editing" in selected_uses:
        st.caption("Tip: Video editing often needs a lot of storage; `SSD + HDD` adds cheap extra space.")

    # Inspect catalogue options dynamically for brand & storage dropdowns (Section 22.7)
    opt_probe = Request(
        uses=selected_uses,
        resolution=resolution,
        budget_lkr=config.BUDGET_MAX_LKR,
        storage_mode=storage_mode,
    )
    cat_opts = recommender.catalogue_options(opt_probe, cats)
    gpu_needed = bool(cat_opts["gpu_required"][0])

    # 4. Budget (LKR) — populated dynamically from recommender.budget_list
    budgets, mode_mins = _cached_budgets_and_mins(
        source, selected_uses, resolution, storage_mode, "any", "any", None, None,
    )
    min_ssd_str = f"LKR {mode_mins['ssd_only']:,}" if mode_mins["ssd_only"] is not None else "N/A"
    min_mix_str = f"LKR {mode_mins['ssd_hdd']:,}" if mode_mins["ssd_hdd"] is not None else "N/A"
    st.caption(f"Lowest valid build — SSD only: {min_ssd_str} | SSD + HDD: {min_mix_str}")

    if budgets:
        default_budget = next((b for b in budgets if b >= 450000), budgets[min(5, len(budgets) - 1)])
        budget_lkr = int(
            st.select_slider(
                "Budget (LKR)",
                options=budgets,
                value=default_budget,
                format_func=lambda x: f"LKR {x:,}",
            )
        )
    else:
        fallback_budgets = [150000, 250000, 400000, 600000, 1000000]
        budget_lkr = int(
            st.selectbox(
                "Budget (LKR)",
                options=fallback_budgets,
                index=2,
                format_func=lambda x: f"LKR {x:,}",
            )
        )

    # 5. CPU brand (filtered to eligible catalogue brands)
    cpu_brand_opts = ["any"] + cat_opts["cpu_brands"]
    cpu_brand = st.selectbox(
        "CPU brand",
        options=cpu_brand_opts,
        format_func=lambda b: "Any" if b == "any" else b.upper() if b == "amd" else b.title(),
    )

    # 6. GPU brand (filtered to eligible catalogue brands; disabled when no GPU required)
    gpu_brand_opts = ["any"] + cat_opts["gpu_brands"]
    gpu_brand = st.selectbox(
        "GPU brand",
        options=gpu_brand_opts,
        format_func=lambda b: "Any" if b == "any" else b.upper() if b == "amd" else b.title(),
        disabled=(not gpu_needed and not cat_opts["gpu_brands"]),
    )

    # 7. Primary SSD size
    ssd_size_opts: list[Optional[int]] = [None] + cat_opts["ssd_sizes"]
    ssd_size_gb = st.selectbox(
        "Primary SSD size",
        options=ssd_size_opts,
        format_func=lambda s: "Auto" if s is None else _fmt_size_gb(s),
    )

    # 8. HDD size — shown ONLY in SSD + HDD mode
    hdd_size_gb: Optional[int] = None
    if storage_mode == "ssd_hdd":
        hdd_size_opts: list[Optional[int]] = [None] + cat_opts["hdd_sizes"]
        hdd_size_gb = st.selectbox(
            "HDD size",
            options=hdd_size_opts,
            format_func=lambda s: "Auto" if s is None else _fmt_size_gb(s),
        )

    # 9. Build style
    style_keys = list(STYLE_LABELS.keys())
    style = st.selectbox(
        "Build style",
        options=style_keys,
        format_func=lambda s: STYLE_LABELS[s],
    )

    # 10. Auto Build button
    auto_build_clicked = st.button("Auto Build", type="primary", width="stretch")

current_req = Request(
    uses=selected_uses,
    resolution=resolution,
    budget_lkr=budget_lkr,
    cpu_brand=cpu_brand,            # type: ignore[arg-type]
    gpu_brand=gpu_brand,            # type: ignore[arg-type]
    storage_mode=storage_mode,
    ssd_size_gb=ssd_size_gb,
    hdd_size_gb=hdd_size_gb if storage_mode == "ssd_hdd" else None,
    style=style,                    # type: ignore[arg-type]
)

# Run Auto Build on first load, button click, or when Storage Mode changes (Section 3.2 step 5)
if (
    st.session_state.recommendation is None
    or auto_build_clicked
    or storage_mode != prev_mode
):
    _run_autobuild(current_req, cats)

# ---------------------------------------------------------------------------
# Main Area (exact Section 22.7 top-to-bottom layout)
# ---------------------------------------------------------------------------
rec: Recommendation = st.session_state.recommendation
active_shop: Optional[ShopId] = st.session_state.chosen_shop
active_req: Request = st.session_state.request or current_req
active_build: Optional[Build] = st.session_state.builds.get(active_shop) if active_shop else None

# SSD-only fallback offer when SSD + HDD was infeasible (Section 11.7)
if st.session_state.fallback_offer is not None and active_build is None:
    fb = st.session_state.fallback_offer
    st.warning(
        "Your selected **SSD + HDD (Mixed)** mode could not form a build. "
        "An **SSD only** fallback build is available (clearly labelled as SSD only, not Mixed)."
    )
    if st.button("Accept SSD-only fallback"):
        fb_req = Request(
            uses=active_req.uses,
            resolution=active_req.resolution,
            budget_lkr=active_req.budget_lkr,
            cpu_brand=active_req.cpu_brand,
            gpu_brand=active_req.gpu_brand,
            storage_mode="ssd_only",
            ssd_size_gb=active_req.ssd_size_gb,
            hdd_size_gb=None,
            style=active_req.style,
        )
        fb_rec = recommender.recommend(fb_req, cats)
        st.session_state.request = fb_req
        st.session_state.recommendation = fb_rec
        st.session_state.chosen_shop = fb_rec.chosen_shop
        st.session_state.builds = {s: r.build for s, r in fb_rec.results_by_shop.items() if r.build is not None}
        st.session_state.storage_mode = "ssd_only"
        st.session_state.fallback_offer = None
        st.session_state.last_changes = fb.changes
        st.rerun()

# Header metrics row
if active_shop is not None and active_build is not None:
    req_slots_n = 8 if scoring.gpu_required(active_req) else 7
    req_slots_set = set(REQUIRED_SLOTS) | ({"gpu"} if scoring.gpu_required(active_req) else set())
    selected_req_n = sum(1 for s in req_slots_set if s in active_build.parts)
    total_lkr = active_build.total_price()
    money_left = active_req.budget_lkr - total_lkr
    suit_val = rec.results_by_shop[active_shop].suitability

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Chosen Shop", _shop_label(active_shop, source))
    c2.metric("Storage Mode", config.STORAGE_MODE_LABELS[active_build.storage_mode])
    c3.metric("Required Slots", f"{selected_req_n} / {req_slots_n} required selected")
    c4.metric("Running Total", f"LKR {total_lkr:,}", delta=f"Left: LKR {money_left:,}")
    c5.metric("Suitability Score", f"{suit_val:.3f}" if suit_val is not None else "N/A")
    st.caption("Suitability score supports decisions only; it does not predict real application speed or FPS.")
else:
    st.error("No feasible build could be formed for the current requirements.")
    for s in ("shop_a", "shop_b"):
        res_s = rec.results_by_shop.get(s)  # type: ignore[arg-type]
        if res_s is not None and res_s.blocking:
            st.write(f"**{_shop_label(s, source)}:** {'; '.join(res_s.blocking)}")  # type: ignore[arg-type]

# Build parts table + compatible edit dropdowns + lock toggles
if active_shop is not None and active_build is not None:
    st.subheader(f"Build Parts — {_shop_label(active_shop, source)} ({config.STORAGE_MODE_LABELS[active_build.storage_mode]})")

    if st.session_state.last_changes:
        st.info("Recent Auto-Fix / Fallback Changes:\n" + "\n".join(f"- {ch}" for ch in st.session_state.last_changes))

    # Display slot order: HDD row ONLY in ssd_hdd mode (Section 14 & 22.7)
    display_slots = [
        s for s in export.SLOT_DISPLAY_ORDER
        if (s != "hdd" or active_build.storage_mode == "ssd_hdd") and s in active_build.parts
    ]

    shop_cat = cats[active_shop]
    edited_now: dict[str, Part] = {}

    for slot in display_slots:
        part = active_build.parts[slot]
        share_pct = round(100.0 * part.price_lkr / max(1, active_req.budget_lkr), 1)
        compat = rules.compatible_parts(slot, active_build, shop_cat)
        if all(p.part_id != part.part_id for p in compat):
            compat = [part] + compat
        compat_map = {p.part_id: p for p in compat}
        compat_ids = list(compat_map.keys())

        col_slot, col_part, col_price, col_edit, col_lock = st.columns([1.4, 3.0, 1.3, 2.7, 0.8])
        col_slot.markdown(f"**{SLOT_LABELS[slot]}**")
        metric_txt = _fmt_metric_summary(part, active_req.uses)
        if metric_txt != "—":
            col_part.markdown(f"{part.name}  \n<small>{metric_txt}</small>", unsafe_allow_html=True)
        else:
            col_part.write(part.name)
        col_price.markdown(f"LKR {part.price_lkr:,}  \n({share_pct:.1f}% budget)")

        chosen_pid = col_edit.selectbox(
            f"Change {slot}",
            options=compat_ids,
            index=compat_ids.index(part.part_id),
            format_func=lambda pid, m=compat_map: f"{m[pid].name} (LKR {m[pid].price_lkr:,})",
            key=f"edit_{active_shop}_{active_build.storage_mode}_{slot}",
            label_visibility="collapsed",
        )
        if chosen_pid != part.part_id:
            edited_now[slot] = compat_map[chosen_pid]

        is_locked = col_lock.checkbox(
            "Lock",
            value=(slot in st.session_state.locks),
            key=f"lock_{active_shop}_{slot}",
        )
        if is_locked:
            st.session_state.locks.add(slot)
        else:
            st.session_state.locks.discard(slot)

    # Apply manual edit immediately and recompute totals/checks via recommender
    if edited_now:
        new_parts = {**active_build.parts, **edited_now}
        updated = Build(
            shop=active_build.shop,
            storage_mode=active_build.storage_mode,
            parts=new_parts,
            locked=frozenset(st.session_state.locks),
        )
        st.session_state.builds[active_shop] = updated
        st.session_state.recommendation = recommender.update_recommendation_build(
            rec, active_shop, updated, catalogue=shop_cat,
        )
        st.rerun()

    # Action buttons row (Section 14 & 22.7)
    st.divider()
    b1, b2, b3, b4, b5 = st.columns(5)
    other_shop: ShopId = "shop_b" if active_shop == "shop_a" else "shop_a"

    if b1.button("Fix my build", width="stretch"):
        locked_build = Build(
            shop=active_build.shop,
            storage_mode=active_build.storage_mode,
            parts=active_build.parts,
            locked=frozenset(st.session_state.locks),
        )
        fixed = recommender.fix_build(locked_build, {}, active_req, shop_cat)
        if fixed.build is not None:
            st.session_state.builds[active_shop] = fixed.build
            st.session_state.recommendation = recommender.update_recommendation_build(
                rec, active_shop, fixed.build, changes=fixed.changes, catalogue=shop_cat,
            )
            st.session_state.last_changes = fixed.changes or ("Build is already compatible; no parts needed replacing.",)
            st.rerun()
        else:
            st.error(f"Auto-fix could not find a feasible build: {'; '.join(fixed.blocking)}")

    if b2.button(
        f"Show {_shop_label(other_shop, source)}'s build",
        disabled=(other_shop not in st.session_state.builds),
        width="stretch",
    ):
        st.session_state.chosen_shop = other_shop
        st.session_state.recommendation = Recommendation(
            request=rec.request,
            results_by_shop=rec.results_by_shop,
            chosen_shop=other_shop,
            choice_reason=rec.choice_reason,
            rules_by_shop=rec.rules_by_shop,
            peak_w_by_shop=rec.peak_w_by_shop,
            psu_load_by_shop=rec.psu_load_by_shop,
            recommended_psu_w_by_shop=rec.recommended_psu_w_by_shop,
            balance_by_shop=rec.balance_by_shop,
            price_dates=rec.price_dates,
        )
        st.rerun()

    if b3.button("What if? (+1 step)", width="stretch"):
        st.session_state.what_if_rec = recommender.what_if(active_req, cats)

    b4.download_button(
        "Export CSV",
        data=export.to_csv_bytes(rec),
        file_name=f"smartbuildlk_{active_shop}_{active_build.storage_mode}.csv",
        mime="text/csv",
        width="stretch",
    )
    b5.download_button(
        "Export PDF",
        data=export.to_pdf_bytes(rec),
        file_name=f"smartbuildlk_{active_shop}_{active_build.storage_mode}.pdf",
        mime="application/pdf",
        width="stretch",
    )

    if st.session_state.what_if_rec is not None:
        wi: Recommendation = st.session_state.what_if_rec
        if wi.chosen_shop is not None and wi.results_by_shop[wi.chosen_shop].build is not None:
            wi_res = wi.results_by_shop[wi.chosen_shop]
            wi_b = wi_res.build
            assert wi_b is not None
            cur_s = rec.results_by_shop[active_shop].suitability or 0.0
            new_s = wi_res.suitability or 0.0
            st.info(
                f"**What-if at LKR {wi.request.budget_lkr:,}** ({_shop_label(wi.chosen_shop, source)}): "
                f"Total LKR {wi_b.total_price():,}, Suitability {new_s:.3f} (change {new_s - cur_s:+.3f})."
            )

# ---------------------------------------------------------------------------
# Tabs (exact Section 22.7 set)
# ---------------------------------------------------------------------------
tab_compat, tab_power, tab_bal, tab_shops, tab_charts, tab_explain, tab_cov = st.tabs([
    "Compatibility", "Power", "Balance", "Shops", "Charts", "Explanations", "Data coverage",
])

with tab_compat:
    if active_shop is not None and active_shop in rec.rules_by_shop:
        rows = [
            {"Rule": r.rule_id, "Status": STATUS_ICON[r.status], "Reason": r.reason}
            for r in rec.rules_by_shop[active_shop]
        ]
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    else:
        st.info("No active build to check.")

with tab_power:
    if active_shop is not None and active_shop in rec.peak_w_by_shop and active_build is not None:
        peak_w = rec.peak_w_by_shop[active_shop]
        load_pct, band = rec.psu_load_by_shop[active_shop]
        rec_psu = rec.recommended_psu_w_by_shop[active_shop]
        psu_w = active_build.parts["psu"].specs.get("rated_wattage_w", 0)
        p1, p2, p3, p4 = st.columns(4)
        p1.metric("Estimated Peak Power", f"{peak_w} W")
        p2.metric("Selected PSU", f"{psu_w} W")
        p3.metric("PSU Load", f"{load_pct:.1f}%", delta=LOAD_COLOUR[band])
        p4.metric("Recommended PSU (1.3x)", f"{rec_psu} W")
        st.caption(power.POWER_DISCLAIMER)
    else:
        st.info("No active build for power estimation.")

with tab_bal:
    if active_shop is not None and active_shop in rec.balance_by_shop and active_build is not None:
        bal_lbl, gap = rec.balance_by_shop[active_shop]
        msg = {
            "balanced": "Balanced processor and graphics card",
            "gpu_limits": "Graphics card limits the build",
            "cpu_limits": "Processor limits the build",
        }[bal_lbl]
        st.metric("Performance Balance", msg, delta=f"GPU - CPU gap: {gap:+d} percentile pts")
        cpu_m_key = "cpu_gaming" if "gaming" in active_req.uses else "cpu_mt"
        gpu_m_key = "gpu_gaming" if "gaming" in active_req.uses else "gpu_compute"
        cm = active_build.parts["cpu"].metrics[cpu_m_key]
        gm = active_build.parts["gpu"].metrics[gpu_m_key]
        st.write(
            f"- **CPU ({active_build.parts['cpu'].name}):** {cm.percentile:.1f}th percentile "
            f"(raw `{cpu_m_key}` score: {cm.score:.1f})"
        )
        st.write(
            f"- **GPU ({active_build.parts['gpu'].name}):** {gm.percentile:.1f}th percentile "
            f"(raw `{gpu_m_key}` score: {gm.score:.1f})"
        )
        if "gaming" not in active_req.uses and "video_editing" in active_req.uses:
            st.caption("Advisory only for video editing (some workloads depend more on the CPU than the GPU).")
    else:
        st.info("Performance balance applies to Gaming and Video Editing builds with a dedicated GPU.")

    if active_shop is not None and active_build is not None:
        r11_res = next(
            (r for r in rec.rules_by_shop.get(active_shop, ()) if r.rule_id == "R11"),
            None,
        )
        pb_text = explain.platform_balance_note(active_build, active_req, r11_result=r11_res)
        if pb_text:
            st.divider()
            st.subheader("Platform Balance (CPU vs Motherboard Class)")
            if r11_res is not None and r11_res.status == "warning":
                st.warning(pb_text)
            elif r11_res is not None and r11_res.status == "fail":
                st.error(pb_text)
            else:
                st.success(pb_text)

        r7_res = next(
            (r for r in rec.rules_by_shop.get(active_shop, ()) if r.rule_id == "R7"),
            None,
        )
        r12_res = next(
            (r for r in rec.rules_by_shop.get(active_shop, ()) if r.rule_id == "R12"),
            None,
        )
        tb_text = explain.thermal_balance_note(active_build, active_req, r7_result=r7_res, r12_result=r12_res)
        if tb_text:
            st.divider()
            st.subheader("Thermal Balance (CPU vs Air Cooler)")
            if (r12_res is not None and r12_res.status == "warning") or (r7_res is not None and r7_res.status == "warning"):
                st.warning(tb_text)
            elif (r12_res is not None and r12_res.status == "fail") or (r7_res is not None and r7_res.status == "fail"):
                st.error(tb_text)
            else:
                st.success(tb_text)

        r13_res = next(
            (r for r in rec.rules_by_shop.get(active_shop, ()) if r.rule_id == "R13"),
            None,
        )
        cb_text = explain.chassis_balance_note(active_build, active_req, r13_result=r13_res)
        if cb_text:
            st.divider()
            st.subheader("Chassis Balance (Build Tier vs Case Class)")
            if r13_res is not None and r13_res.status == "warning":
                st.warning(cb_text)
            elif r13_res is not None and r13_res.status == "fail":
                st.error(cb_text)
            else:
                st.success(cb_text)

with tab_shops:
    st.write(f"**Two-shop decision:** {rec.choice_reason}")
    shop_rows = []
    for s in ("shop_a", "shop_b"):
        s_id: ShopId = s  # type: ignore[assignment]
        r_s = rec.results_by_shop.get(s_id)
        b_s = st.session_state.builds.get(s_id) or (r_s.build if r_s else None)
        shop_rows.append({
            "Shop": _shop_label(s_id, source),
            "Status": r_s.status if r_s else "missing",
            "Total (LKR)": f"LKR {b_s.total_price():,}" if b_s else "—",
            "Suitability": f"{r_s.suitability:.3f}" if (r_s and r_s.suitability is not None) else "—",
            "Price Date": rec.price_dates.get(s_id, "—"),
            "Notes": "; ".join(r_s.blocking) if (r_s and r_s.blocking) else ("Chosen" if s_id == active_shop else "Alternative"),
        })
    st.dataframe(pd.DataFrame(shop_rows), width="stretch", hide_index=True)

with tab_charts:
    if active_build is not None:
        split_df = pd.DataFrame([
            {"Slot": SLOT_LABELS[s], "Price (LKR)": p.price_lkr}
            for s, p in active_build.parts.items()
        ])
        fig_split = px.bar(
            split_df, x="Slot", y="Price (LKR)",
            title=f"Budget Split — {_shop_label(active_shop, source)} (n={len(split_df)} parts)",  # type: ignore[arg-type]
        )
        st.plotly_chart(fig_split, width="stretch")

    c_left, c_right = st.columns(2)
    pooled_parts = [p for lst in cats.values() for p in lst if not p.reference_only]
    cpu_metric_plot = config.USE_PROFILES[active_req.uses[0]]["cpu_metric"]
    cpu_pts = [
        {
            "Name": p.name, "Shop": _shop_label(p.shop, source), "Price (LKR)": p.price_lkr,
            "Score": p.metrics[cpu_metric_plot].score,
            "Tier": TIER_NAMES.get(p.metrics[cpu_metric_plot].tier, "n/a") if p.metrics[cpu_metric_plot].tier is not None else "n/a",
        }
        for p in pooled_parts
        if p.slot == "cpu" and cpu_metric_plot in p.metrics and p.price_lkr is not None
    ]
    if cpu_pts:
        fig_cpu = px.scatter(
            pd.DataFrame(cpu_pts), x="Price (LKR)", y="Score", color="Tier", hover_name="Name",
            title=f"CPU Price vs {cpu_metric_plot} (n={len(cpu_pts)}, percentile bands)",
        )
        c_left.plotly_chart(fig_cpu, width="stretch")

    gpu_metric_plot = config.USE_PROFILES[active_req.uses[0]]["gpu_metric"] or "gpu_gaming"
    gpu_pts = [
        {
            "Name": p.name, "Shop": _shop_label(p.shop, source), "Price (LKR)": p.price_lkr,
            "Score": p.metrics[gpu_metric_plot].score,
            "Tier": TIER_NAMES.get(p.metrics[gpu_metric_plot].tier, "n/a") if p.metrics[gpu_metric_plot].tier is not None else "n/a",
        }
        for p in pooled_parts
        if p.slot == "gpu" and gpu_metric_plot in p.metrics and p.price_lkr is not None
    ]
    if gpu_pts:
        fig_gpu = px.scatter(
            pd.DataFrame(gpu_pts), x="Price (LKR)", y="Score", color="Tier", hover_name="Name",
            title=f"GPU Price vs {gpu_metric_plot} (n={len(gpu_pts)}, percentile bands)",
        )
        c_right.plotly_chart(fig_gpu, width="stretch")

    a_map = {p.name: p.price_lkr for p in cats.get("shop_a", []) if not p.reference_only}
    b_map = {p.name: p.price_lkr for p in cats.get("shop_b", []) if not p.reference_only}
    shared_names = sorted(set(a_map) & set(b_map))
    if shared_names:
        cmp_df = pd.DataFrame([
            {
                "Product": n,
                "Shop A (LKR)": a_map[n],
                "Shop B (LKR)": b_map[n],
                "Diff (B - A, LKR)": b_map[n] - a_map[n],
            }
            for n in shared_names
        ])
        fig_cmp = px.scatter(
            cmp_df, x="Shop A (LKR)", y="Shop B (LKR)", hover_name="Product",
            title=f"Paired Shop Prices (n={len(cmp_df)} matched products; snapshot comparison only)",
        )
        st.plotly_chart(fig_cmp, width="stretch")

    # Chart 5: Budget vs Suitability curve (Section 14)
    if budgets:
        idxs = sorted({0, min(2, len(budgets) - 1), min(6, len(budgets) - 1), min(12, len(budgets) - 1), min(20, len(budgets) - 1)})
        sample_b = tuple(budgets[i] for i in idxs)
        curve_pts = _cached_budget_curve(
            source, active_req.uses, active_req.resolution, active_req.storage_mode, active_req.style, sample_b,
        )
        if curve_pts:
            fig_curve = px.line(
                pd.DataFrame(curve_pts), x="Budget (LKR)", y="Suitability", color="Shop", markers=True,
                title=f"Budget vs Suitability Curve ({len(sample_b)} budget steps, {config.STORAGE_MODE_LABELS[active_req.storage_mode]})",
            )
            st.plotly_chart(fig_curve, width="stretch")

with tab_explain:
    st.subheader("Why These Parts Were Chosen")
    for bullet in explain.explain(rec):
        st.markdown(f"- {bullet}")
    with st.expander("Beginner Help Guide (Parts, SSD vs HDD, What Does the Cooler Do?)"):
        for topic, text in explain.part_help_texts().items():
            st.markdown(f"**{topic.replace('_', ' ').upper()}:** {text}")

with tab_cov:
    st.subheader("Catalogue Data Coverage (Per Shop & Slot)")
    cov_rows = recommender.data_coverage_summary(cats, active_req)
    st.dataframe(pd.DataFrame(cov_rows), width="stretch", hide_index=True)

# ---------------------------------------------------------------------------
# Mandatory Footer & Attributions (Sections 3.3, 14, 19, 22.7)
# ---------------------------------------------------------------------------
st.divider()
st.markdown(f"**{export.mandatory_footer(rec, active_shop)}**")
for attr_line in export.dataset_attributions():
    st.caption(attr_line)
