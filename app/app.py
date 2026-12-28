"""SmartBuildLK Streamlit dashboard (UI only — zero business rules; Sections 3, 14, 22.3, 22.7).

Allowed service calls (Section 22.3): ``data_loader``, ``recommender``, ``manual_builder``,
``analytics``, ``media``, ``rules``, ``power``, ``scoring``, ``explain``, and ``export``.
This file stores and displays state; it never computes compatibility rules, scores, or
optimisation logic.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Literal, Optional

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import (  # noqa: E402
    analytics,
    config,
    data_loader,
    explain,
    export,
    manual_builder,
    media,
    power,
    recommender,
    rules,
    scoring,
)
from src.models import REQUIRED_SLOTS, Build, Part, Recommendation, Request, ShopId  # noqa: E402

# ---------------------------------------------------------------------------
# Display helpers (formatting only — no business rules)
# ---------------------------------------------------------------------------
STYLE_LABELS: dict[str, str] = {
    "best_performance": "Best Performance",
    "best_value": "Best Value",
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
    return config.shop_display_name(shop, source)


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
            if m.type == "estimated":
                rng_txt = (
                    f" (est. {m.est_low:.1f}\u2013{m.est_high:.1f})"
                    if m.est_low is not None and m.est_high is not None
                    else ""
                )
                chunks.append(
                    f"{m_name}: {m.score:.1f}{rng_txt} [Estimated by ML] ({pct_s}, {t_lbl} — percentile bands)"
                )
            else:
                chunks.append(f"{m_name}: {m.score:.1f} ({pct_s}, {t_lbl} — percentile bands)")
    return " | ".join(chunks) if chunks else "—"


@st.cache_data(show_spinner=False)
def _load_catalogues(source: str, snapshot_id: str = "") -> dict[ShopId, list[Part]]:
    _ = snapshot_id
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
    snapshot_id: str = "",
) -> tuple[list[int], dict[str, Optional[int]]]:
    cats = _load_catalogues(source, snapshot_id)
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
    snapshot_id: str = "",
) -> list[dict]:
    cats = _load_catalogues(source, snapshot_id)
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


@st.cache_data(show_spinner=False)
def _cached_unified_catalogue(source: str, snapshot_id: str = "") -> dict[str, list[manual_builder.UnifiedPartOption]]:
    cats = _load_catalogues(source, snapshot_id)
    return manual_builder.build_unified_catalogue(cats, data_source=source)


@st.cache_data(show_spinner=False)
def _load_image_manifest() -> dict[str, str]:
    return media.load_image_manifest()


@st.cache_data(show_spinner=False)
def _cached_value_frontier(source: str, metric: str, snapshot_id: str = "") -> pd.DataFrame:
    cats = _load_catalogues(source, snapshot_id)
    pooled = [p for lst in cats.values() for p in lst if not p.reference_only]
    return analytics.compute_value_frontier(pooled, metric, data_source=source)


@st.cache_data(show_spinner=False)
def _cached_sensitivity_curve(
    source: str,
    uses: tuple[str, ...],
    resolution: Optional[str],
    budget_lkr: int,
    cpu_brand: str,
    gpu_brand: str,
    storage_mode: str,
    ssd_size_gb: Optional[int],
    hdd_size_gb: Optional[int],
    style: str,
    snapshot_id: str = "",
) -> pd.DataFrame:
    cats = _load_catalogues(source, snapshot_id)
    req_probe = Request(
        uses=uses,
        resolution=resolution,          # type: ignore[arg-type]
        budget_lkr=budget_lkr,
        cpu_brand=cpu_brand,            # type: ignore[arg-type]
        gpu_brand=gpu_brand,            # type: ignore[arg-type]
        storage_mode=storage_mode,      # type: ignore[arg-type]
        ssd_size_gb=ssd_size_gb,
        hdd_size_gb=hdd_size_gb if storage_mode == "ssd_hdd" else None,
        style=style,                    # type: ignore[arg-type]
    )
    return analytics.compute_budget_sensitivity_curve(
        req_probe,
        cats,
        max_points=config.SENSITIVITY_CURVE_DEFAULT_POINTS,
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
        data_source=source,
    )


def _init_session_state() -> None:
    """Initialise all required Section 22.7 ``st.session_state`` keys."""
    defaults = {
        "build_mode": "auto",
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
        # Manual Build mode state (isolated from Auto Build)
        "manual_selections": {},
        "manual_smart_filter": True,
        "manual_use_case": None,
        "manual_resolution": "1080p",
        "manual_shop_overrides": {"shop_a": {}, "shop_b": {}},
        "manual_compared": False,
        "manual_comparison": None,
        # On-demand analytics state
        "sensitivity_active_sig": None,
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
active_snapshot: str = config.active_snapshot_id() if source == "real" else "sample"
cats = _load_catalogues(source, active_snapshot)

st.set_page_config(page_title=config.app_header(source), layout="wide")
st.title(config.app_header(source))

if source == "sample":
    st.warning(config.SYNTHETIC_BANNER_TEXT)

# ---------------------------------------------------------------------------
# Top-Level Build Mode Selector (Auto Build default | Manual Build)
# ---------------------------------------------------------------------------
MODE_LABELS: dict[str, str] = {
    "auto": "Auto Build",
    "manual": "Manual Build",
}
SORT_LABELS: dict[str, str] = {
    "price_asc": "Price: Low to High",
    "price_desc": "Price: High to Low",
    "name_asc": "Name: A-Z",
}
FILTER_LABELS: dict[str, str] = {
    "brand": "Brand",
    "socket": "Socket",
    "chipset": "Chipset",
    "ddr_generation": "DDR Type",
    "capacity_gb": "Capacity",
    "min_tdp_w": "Min TDP",
    "gpu_vendor": "Vendor",
    "vram_gb": "VRAM",
    "storage_type": "Type",
    "rated_wattage_w": "Wattage",
    "case_class": "Case Class",
}
SLOT_PLURALS: dict[str, str] = {
    "cpu": "CPUs",
    "motherboard": "motherboards",
    "ram": "RAM kits",
    "cooler": "air coolers",
    "gpu": "GPUs",
    "ssd": "SSDs",
    "hdd": "HDDs",
    "psu": "PSUs",
    "case": "cases",
}


FAIR_PRICE_BADGE: dict[str, str] = {
    "good_deal": "Good deal",
    "fair": "Fair price",
    "overpriced": "Above expected",
}


def _fmt_fair_price_tag(part: Part) -> str:
    """Compact presentation tag reading strictly from ``Part.fair_price`` (no ML imports)."""
    fp = part.fair_price
    if fp is None:
        return ""
    lbl = FAIR_PRICE_BADGE.get(fp.label, fp.label)
    return f" • `{lbl}` *(exp. LKR {fp.low_lkr:,}–{fp.high_lkr:,})*"


def _fmt_filter_val(fkey: str, val: object) -> str:
    if val is None:
        return "Any"
    if fkey == "capacity_gb":
        return _fmt_size_gb(int(val))  # type: ignore[arg-type]
    if fkey == "vram_gb":
        return f"{int(val)} GB"  # type: ignore[arg-type]
    if fkey == "rated_wattage_w":
        return f"{int(val)} W"  # type: ignore[arg-type]
    if fkey == "min_tdp_w":
        return f">= {int(val)} W"  # type: ignore[arg-type]
    if fkey == "case_class":
        cc = int(val)  # type: ignore[arg-type]
        return f"Class {cc} ({config.CASE_CLASS_LABELS.get(cc, '')})"
    if fkey == "storage_type":
        return "M.2 NVMe" if val == "m2_nvme" else '2.5" SATA SSD'
    if fkey == "gpu_vendor":
        s = str(val).lower()
        return "AMD" if s == "amd" else s.title()
    return str(val)


def _clear_slot_filter_state(slot: str) -> None:
    """Clear search, sort, and attribute filter session keys for one manual slot."""
    st.session_state.pop(f"manual_search_{slot}", None)
    st.session_state.pop(f"manual_sort_{slot}", None)
    for fkey in manual_builder.SLOT_FILTER_KEYS.get(slot, ()):
        st.session_state.pop(f"manual_flt_{slot}_{fkey}", None)

with st.sidebar:
    mode_options = ["auto", "manual"]
    cur_mode = st.session_state.build_mode if st.session_state.build_mode in mode_options else "auto"
    build_mode = st.radio(
        "Build Mode",
        options=mode_options,
        index=mode_options.index(cur_mode),
        format_func=lambda m: MODE_LABELS[m],
        horizontal=True,
    )
    st.session_state.build_mode = build_mode
    st.divider()


def _plot_pareto_frontier(df: pd.DataFrame, metric: str, category_label: str) -> go.Figure:
    """Build a Plotly Pareto Efficiency Frontier & Value-Outlier figure for one metric."""
    color_map = {
        "Undervalued Gem": "#16A34A",
        "Fair Value": "#2563EB",
        "Overpriced Outlier": "#DC2626",
    }
    fig = go.Figure()
    for lbl in ("Undervalued Gem", "Fair Value", "Overpriced Outlier"):
        sub = df[df["value_label"] == lbl]
        if sub.empty:
            continue
        fig.add_trace(
            go.Scatter(
                x=sub["price_lkr"],
                y=sub["score"],
                mode="markers",
                name=lbl,
                marker=dict(
                    color=color_map[lbl],
                    size=[11 if p else 8 for p in sub["is_pareto"]],
                    symbol=["diamond" if p else "circle" for p in sub["is_pareto"]],
                    line=dict(width=1, color="#0F172A"),
                ),
                customdata=sub[["name", "shop_display", "tier_label", "z_score", "is_pareto"]].to_numpy(),
                hovertemplate=(
                    "<b>%{customdata[0]}</b><br>"
                    "Lowest shop: %{customdata[1]}<br>"
                    "Price: LKR %{x:,}<br>"
                    "Score: %{y:.1f} (Tier: %{customdata[2]})<br>"
                    "Residual z: %{customdata[3]:+.2f} | Pareto: %{customdata[4]}<extra></extra>"
                ),
            )
        )
    pareto_df = df[df["is_pareto"]].sort_values("price_lkr")
    if len(pareto_df) >= 2:
        fig.add_trace(
            go.Scatter(
                x=pareto_df["price_lkr"],
                y=pareto_df["score"],
                mode="lines",
                name="Pareto Frontier (Best Score / LKR)",
                line=dict(color="#0F766E", width=2.5, shape="hv"),
            )
        )
    trend_df = df.sort_values("price_lkr")
    if len(trend_df) >= 3:
        fig.add_trace(
            go.Scatter(
                x=trend_df["price_lkr"],
                y=trend_df["trend_score"],
                mode="lines",
                name="Log-Linear Trend",
                line=dict(color="#64748B", width=1.6, dash="dash"),
            )
        )
    fig.update_layout(
        title=f"{category_label} Pareto Frontier & Value Outliers — {metric} (n={len(df)})",
        xaxis_title="Lowest Shop Price (LKR)",
        yaxis_title=f"{config.METRICS[metric]['label']} ({metric})",
        legend=dict(orientation="h", yanchor="bottom", y=-0.28, xanchor="left", x=0),
        margin=dict(t=50, b=85, l=55, r=20),
    )
    return fig


def _render_manual_build(cats: dict[ShopId, list[Part]], source: str) -> None:
    """Render the Manual Build (Custom PC Builder) sidebar and main dashboard (Section 3.4)."""
    unified = _cached_unified_catalogue(source, active_snapshot)
    img_manifest = _load_image_manifest()
    shop_a_lbl = _shop_label("shop_a", source)
    shop_b_lbl = _shop_label("shop_b", source)

    with st.sidebar:
        st.header("Manual Build Settings")
        smart_filter = st.toggle(
            "Smart Compatibility Filter",
            value=bool(st.session_state.manual_smart_filter),
            help="ON: hide parts incompatible with your current picks. OFF: pick freely with live R1-R13 warnings/errors.",
        )
        st.session_state.manual_smart_filter = smart_filter
        if smart_filter:
            st.caption("Smart Filter ON: dropdowns show verified compatible parts.")
        else:
            st.caption("Free Mode (Filter OFF): all catalogue parts are selectable; live R1-R13 checks flag any issues.")

        use_opts: list[Optional[str]] = [None] + list(config.USE_PROFILES.keys())
        cur_use = st.session_state.manual_use_case
        use_case = st.selectbox(
            "Optional Use Case (for Suitability & Balance)",
            options=use_opts,
            index=use_opts.index(cur_use) if cur_use in use_opts else 0,
            format_func=lambda u: "None (Compatibility & Price Only)" if u is None else config.USE_PROFILES[u]["label"],
        )
        st.session_state.manual_use_case = use_case

        manual_resolution: Optional[Literal["1080p", "1440p", "4K"]] = None
        if use_case == "gaming":
            res_opts = list(config.GAMING_RESOLUTIONS)
            cur_res = st.session_state.manual_resolution
            manual_resolution = st.selectbox(
                "Gaming resolution",
                options=res_opts,
                index=res_opts.index(cur_res) if cur_res in res_opts else 0,
                key="manual_gaming_resolution",
            )  # type: ignore[assignment]
            st.session_state.manual_resolution = manual_resolution

        if st.button("Reset Manual Build", width="stretch"):
            st.session_state.manual_selections = {}
            st.session_state.manual_shop_overrides = {"shop_a": {}, "shop_b": {}}
            st.session_state.manual_compared = False
            st.session_state.manual_comparison = None
            for slot in manual_builder.MANUAL_SLOT_ORDER:
                st.session_state.pop(f"manual_pick_{slot}", None)
                _clear_slot_filter_state(slot)
            st.rerun()

    st.subheader("Manual Build — Custom PC Builder")
    st.caption(
        "Pick parts freely from the unified two-shop catalogue (no Storage Mode toggle — choose SSD only, HDD only, or SSD + HDD). "
        f"Then compare {shop_a_lbl} vs {shop_b_lbl} side by side with automatic compatible substitutes for shop-exclusive parts."
    )

    # Placeholder at the top for the Live Partial-Build Summary Bar (populated right after pickers for instant single-pass updates)
    summary_bar_slot = st.container()

    # 1. Guided unified part pickers in compact bordered cards (Section 3.4 order)
    selections: dict[str, str] = dict(st.session_state.manual_selections)
    prev_selections = dict(selections)

    pick_cols = st.columns(2)
    optional_placeholders = {
        "gpu": "None (Use CPU Integrated Graphics)",
        "ssd": "None",
        "hdd": "None",
    }

    for idx_i, slot in enumerate(manual_builder.MANUAL_SLOT_ORDER):
        col = pick_cols[idx_i % 2]
        compat_opts = manual_builder.filter_unified_options(
            slot,
            selections,
            unified,
            cats,
            smart_filter=smart_filter,
        )
        compat_map = {o.key: o for o in compat_opts}
        placeholder = optional_placeholders.get(slot, f"— Select {SLOT_LABELS[slot]} —")

        cur_key = selections.get(slot)
        if cur_key not in compat_map:
            cur_key = None
            selections.pop(slot, None)

        filter_choices = manual_builder.get_slot_filter_options(compat_opts, slot)
        fkeys = manual_builder.SLOT_FILTER_KEYS.get(slot, ("brand",))

        # Sanitise stale per-slot filter values if Smart Filter narrowed options
        for fkey in fkeys:
            fk_state = f"manual_flt_{slot}_{fkey}"
            if fk_state in st.session_state and st.session_state[fk_state] is not None:
                if st.session_state[fk_state] not in filter_choices.get(fkey, []):
                    st.session_state[fk_state] = None

        # Count active filters from current widget state for the expander label
        pre_search = str(st.session_state.get(f"manual_search_{slot}", "") or "")
        pre_active = (1 if pre_search.strip() else 0) + sum(
            1 for fkey in fkeys if st.session_state.get(f"manual_flt_{slot}_{fkey}") is not None
        )
        exp_label = f"Filter & sort ({pre_active} active)" if pre_active > 0 else "Filter & sort"
        slot_title = f"{idx_i + 1}. {SLOT_LABELS[slot]}" + (" (Optional)" if slot in optional_placeholders else "")

        with col.container(border=True):
            header_slot = st.container()

            with st.expander(exp_label, expanded=False):
                fc1, fc2 = st.columns([1.4, 1.0])
                search_q = fc1.text_input(
                    "Search",
                    placeholder="Search name or brand...",
                    key=f"manual_search_{slot}",
                )
                sort_by = fc2.selectbox(
                    "Sort",
                    options=list(SORT_LABELS.keys()),
                    format_func=lambda s: SORT_LABELS[s],
                    key=f"manual_sort_{slot}",
                )

                active_flts: dict[str, object] = {}
                if fkeys:
                    f_cols = st.columns(len(fkeys))
                    for fc, fkey in zip(f_cols, fkeys):
                        f_opts: list[object] = [None] + list(filter_choices.get(fkey, []))
                        f_val = fc.selectbox(
                            FILTER_LABELS.get(fkey, fkey),
                            options=f_opts,
                            format_func=lambda v, fk=fkey: _fmt_filter_val(fk, v),
                            key=f"manual_flt_{slot}_{fkey}",
                        )
                        if f_val is not None:
                            active_flts[fkey] = f_val

                cur_active_cnt = (1 if search_q.strip() else 0) + len(active_flts)
                if cur_active_cnt > 0 or sort_by != "price_asc":
                    if st.button("Clear", key=f"manual_clear_flt_{slot}"):
                        _clear_slot_filter_state(slot)
                        st.rerun()

            shown_opts = manual_builder.apply_slot_filters_and_sort(
                compat_opts,
                slot,
                search_query=search_q,
                filters=active_flts,
                sort_by=sort_by,  # type: ignore[arg-type]
            )
            pinned_current = (
                cur_key is not None
                and cur_key in compat_map
                and all(o.key != cur_key for o in shown_opts)
            )
            dropdown_opts = ([compat_map[cur_key]] + shown_opts) if pinned_current else shown_opts
            opt_map = {o.key: o for o in dropdown_opts}
            option_keys: list[Optional[str]] = [None] + list(opt_map.keys())

            with header_slot:
                h_img, h_left, h_right = st.columns([0.45, 1.35, 1.0])
                active_name = compat_map[cur_key].name if (cur_key is not None and cur_key in compat_map) else ""
                img_src, _ = media.resolve_part_image(slot, active_name, img_manifest)
                h_img.image(img_src, width=40)
                h_left.markdown(f"**{slot_title}**")
                count_txt = f"Showing {len(shown_opts)} of {len(compat_opts)} {SLOT_PLURALS[slot]}"
                if pinned_current:
                    count_txt += " (current selection kept visible)"
                h_right.caption(count_txt)

            wkey = f"manual_pick_{slot}"
            if wkey in st.session_state and st.session_state[wkey] not in option_keys:
                st.session_state[wkey] = cur_key if cur_key in option_keys else None

            chosen_key = st.selectbox(
                slot_title,
                options=option_keys,
                index=option_keys.index(cur_key) if cur_key in option_keys else 0,
                format_func=lambda k, m=opt_map, ph=placeholder: ph if k is None else m[k].display_label,
                key=wkey,
                label_visibility="collapsed",
            )
            if chosen_key is None:
                selections.pop(slot, None)
            else:
                selections[slot] = chosen_key

    # Sync updated selections and clear stale overrides for any changed slot
    if selections != prev_selections:
        for slot in manual_builder.MANUAL_SLOT_ORDER:
            if selections.get(slot) != prev_selections.get(slot):
                for s_id in ("shop_a", "shop_b"):
                    st.session_state.manual_shop_overrides.setdefault(s_id, {}).pop(slot, None)
        st.session_state.manual_selections = selections

    # Populate Live Partial-Build Summary Bar at the top (single-pass live update)
    partial_summary = manual_builder.summarize_partial_selection(selections, unified)
    is_ready, missing_msgs = manual_builder.selection_readiness(selections, unified)
    with summary_bar_slot:
        with st.container(border=True):
            sb1, sb2, sb3 = st.columns(3)
            if partial_summary.parts_chosen_count == 0:
                est_total_txt = "LKR 0"
                est_total_delta = "Pick parts below to estimate"
                power_txt = "0 W"
                psu_delta = "Suggested PSU: —"
            else:
                if partial_summary.estimated_total_min_lkr == partial_summary.estimated_total_max_lkr:
                    est_total_txt = f"LKR {partial_summary.estimated_total_min_lkr:,}"
                    est_total_delta = "Exact unified estimate"
                else:
                    est_total_txt = (
                        f"LKR {partial_summary.estimated_total_min_lkr:,} - "
                        f"{partial_summary.estimated_total_max_lkr:,}"
                    )
                    est_total_delta = f"Across {shop_a_lbl} & {shop_b_lbl}"
                power_txt = f"~{partial_summary.estimated_power_w} W"
                psu_delta = f"Suggested PSU: {partial_summary.suggested_psu_w} W+"

            sb1.metric("Estimated Total (LKR)", est_total_txt, delta=est_total_delta)
            sb2.metric("Draws About (W)", power_txt, delta=psu_delta)
            sb3.metric(
                "Parts Chosen",
                f"{partial_summary.parts_chosen_count} selected",
                delta="Ready to compare" if is_ready else f"{len(missing_msgs)} required step(s) left",
            )
            st.caption(power.POWER_DISCLAIMER)

    # 2. Live partial compatibility feedback (R1-R13)
    live_rules = manual_builder.evaluate_partial_selection(selections, unified, cats)
    n_pass = sum(1 for r in live_rules if r.status == "pass")
    n_warn = sum(1 for r in live_rules if r.status == "warning")
    n_fail = sum(1 for r in live_rules if r.status == "fail")
    n_pend = sum(1 for r in live_rules if r.status == "unverified")

    st.divider()
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Live Checks Passing", str(n_pass))
    m2.metric("Warnings", str(n_warn))
    m3.metric("Failing", str(n_fail))
    m4.metric("Pending / Unselected", str(n_pend))

    with st.expander("Live Compatibility Checks (R1-R13)", expanded=(n_fail > 0 or n_warn > 0)):
        live_rows = [
            {"Rule": r.rule_id, "Status": STATUS_ICON[r.status], "Reason": r.reason}
            for r in live_rules
        ]
        st.dataframe(pd.DataFrame(live_rows), width="stretch", hide_index=True)

    # 3. Readiness check & "Build & Compare Shops" trigger
    if not is_ready:
        st.info("Complete required slots to compare shops: " + " | ".join(missing_msgs))

    compare_clicked = st.button(
        "Build & Compare Shops",
        type="primary",
        disabled=not is_ready,
        width="stretch",
    )
    if compare_clicked:
        st.session_state.manual_compared = True

    if is_ready and st.session_state.manual_compared:
        comp = manual_builder.compare_manual_build(
            selections,
            unified,
            cats,
            overrides_by_shop=st.session_state.manual_shop_overrides,
            use_case=use_case,
            resolution=manual_resolution,
        )
        st.session_state.manual_comparison = comp

        st.divider()
        st.subheader("Two-Shop Comparison (Single-Shop Builds — Never Mixing Shops)")
        if comp.cheaper_shop is not None:
            st.success(comp.summary_reason)
        else:
            st.info(comp.summary_reason)

        comp_a = comp.by_shop["shop_a"]
        comp_b = comp.by_shop["shop_b"]
        s1, s2, s3, s4 = st.columns(4)
        s1.metric(
            f"{_shop_label('shop_a', source)} Total",
            f"LKR {comp_a.total_price_lkr:,}" if comp_a.build else "Incomplete",
            delta=f"{comp_a.exact_count} exact / {comp_a.substituted_count} sub",
        )
        s2.metric(
            f"{_shop_label('shop_b', source)} Total",
            f"LKR {comp_b.total_price_lkr:,}" if comp_b.build else "Incomplete",
            delta=f"{comp_b.exact_count} exact / {comp_b.substituted_count} sub",
        )
        cheaper_txt = _shop_label(comp.cheaper_shop, source) if comp.cheaper_shop else "Tie"
        s3.metric(
            "Savings",
            f"LKR {comp.savings_lkr:,}",
            delta=f"Cheaper: {cheaper_txt}" if comp.savings_lkr > 0 else "Equal price",
        )
        s4.metric(
            "Selected Slots",
            f"{len(comp.selections)} parts",
            delta="HDD only" if ("ssd" not in comp.selections and "hdd" in comp.selections) else ("SSD + HDD" if "hdd" in comp.selections else "SSD only"),
        )

        # Side-by-side Shop A & Shop B columns
        col_a, col_b = st.columns(2)
        for col_shop, shop_id in ((col_a, "shop_a"), (col_b, "shop_b")):
            shop_typed: ShopId = shop_id  # type: ignore[assignment]
            sc = comp.by_shop[shop_typed]
            shop_lbl = _shop_label(shop_typed, source)
            with col_shop:
                cheaper_badge = " (Cheaper)" if comp.cheaper_shop == shop_typed and comp.savings_lkr > 0 else ""
                st.markdown(f"### {shop_lbl}{cheaper_badge}")
                st.caption(
                    f"Exact matches: **{sc.exact_count}** | Substituted: **{sc.substituted_count}** | "
                    f"Missing: **{sc.missing_count}** | Prices as of `{sc.price_date}`"
                )
                if sc.suitability is not None:
                    st.metric("Optional Suitability Score", f"{sc.suitability:.3f}")

                # Slot list with thumbnails and inline substitute dropdowns
                for slot in manual_builder.MANUAL_SLOT_ORDER:
                    sr = sc.slot_resolutions.get(slot)
                    if sr is None:
                        continue
                    if sr.status == "exact" and sr.selected_part is not None:
                        img_src, _ = media.resolve_part_image(slot, sr.selected_part.name, img_manifest)
                        r_img, r_txt = st.columns([0.16, 0.84])
                        r_img.image(img_src, width=36)
                        r_txt.markdown(
                            f"**{SLOT_LABELS[slot]}:** {sr.selected_part.name} — "
                            f"`LKR {sr.selected_part.price_lkr:,}` *(Exact match)*"
                            f"{_fmt_fair_price_tag(sr.selected_part)}"
                        )
                    elif sr.status == "substituted" and sr.selected_part is not None:
                        img_src, _ = media.resolve_part_image(slot, sr.selected_part.name, img_manifest)
                        r_img, r_txt = st.columns([0.16, 0.84])
                        r_img.image(img_src, width=36)
                        r_txt.warning(
                            f"**{SLOT_LABELS[slot]}:** *{sr.requested_name}* is **Not available in {shop_lbl}**."
                        )
                        alt_map = {p.part_id: p for p in sr.alternatives}
                        alt_ids = list(alt_map.keys())
                        cur_pid = sr.selected_part.part_id
                        new_pid = st.selectbox(
                            f"Substitute for {SLOT_LABELS[slot]} ({shop_lbl})",
                            options=alt_ids,
                            index=alt_ids.index(cur_pid) if cur_pid in alt_ids else 0,
                            format_func=lambda pid, m=alt_map: f"{m[pid].name} (LKR {m[pid].price_lkr:,})",
                            key=f"manual_sub_{shop_typed}_{slot}_{sr.requested_key}",
                        )
                        if new_pid != cur_pid:
                            st.session_state.manual_shop_overrides.setdefault(shop_typed, {})[slot] = alt_map[new_pid]
                            st.rerun()
                    else:
                        st.error(f"**{SLOT_LABELS[slot]}:** {sr.reason}")

                st.markdown(f"**Total ({shop_lbl}):** `LKR {sc.total_price_lkr:,}`")
                if any(
                    sr.selected_part is not None and sr.selected_part.fair_price is not None
                    for sr in sc.slot_resolutions.values()
                ):
                    st.caption(explain.fair_price_disclaimer(sc.price_date))

                # Live Power & PSU Load Meter
                if sc.peak_w is not None and sc.psu_load is not None and sc.recommended_psu_w is not None:
                    load_pct, band = sc.psu_load
                    psu_w = sc.build.parts["psu"].specs.get("rated_wattage_w", 0) if sc.build and "psu" in sc.build.parts else 0
                    p_c1, p_c2, p_c3 = st.columns(3)
                    p_c1.metric("Peak Power", f"{sc.peak_w} W")
                    p_c2.metric("PSU Load", f"{load_pct:.1f}%", delta=LOAD_COLOUR[band])
                    p_c3.metric("Rec. PSU (1.3x)", f"{sc.recommended_psu_w} W", delta=f"Picked: {psu_w} W")
                    st.caption(power.POWER_DISCLAIMER)

                # Compatibility checklist (R1-R13)
                fail_cnt = sum(1 for r in sc.rules if r.status == "fail")
                warn_cnt = sum(1 for r in sc.rules if r.status == "warning")
                with st.expander(
                    f"{shop_lbl} Compatibility Checklist R1-R13 ({fail_cnt} fail, {warn_cnt} warning)",
                    expanded=(fail_cnt > 0),
                ):
                    r_rows = [
                        {"Rule": r.rule_id, "Status": STATUS_ICON[r.status], "Reason": r.reason}
                        for r in sc.rules
                    ]
                    st.dataframe(pd.DataFrame(r_rows), width="stretch", hide_index=True)

                # Balance insights
                if sc.balance is not None or sc.notes:
                    with st.expander(f"{shop_lbl} Balance & Hardware Notes", expanded=False):
                        if sc.balance is not None:
                            bal_lbl, gap = sc.balance
                            bal_msg = {
                                "balanced": "Balanced processor and graphics card",
                                "gpu_limits": "Graphics card limits the build",
                                "cpu_limits": "Processor limits the build",
                            }[bal_lbl]
                            st.write(f"**CPU-GPU Balance:** {bal_msg} (GPU - CPU gap: {gap:+d} percentile pts)")
                        for note in sc.notes:
                            st.markdown(f"- {note}")

                # CSV / PDF export buttons for this shop's finalised manual build
                if sc.build is not None:
                    shop_rec = manual_builder.to_recommendation(comp, shop_typed)
                    e1, e2 = st.columns(2)
                    e1.download_button(
                        f"Export {shop_lbl} CSV",
                        data=export.to_csv_bytes(shop_rec),
                        file_name=f"smartbuildlk_manual_{shop_typed}.csv",
                        mime="text/csv",
                        width="stretch",
                        key=f"manual_csv_{shop_typed}",
                    )
                    e2.download_button(
                        f"Export {shop_lbl} PDF",
                        data=export.to_pdf_bytes(shop_rec),
                        file_name=f"smartbuildlk_manual_{shop_typed}.pdf",
                        mime="application/pdf",
                        width="stretch",
                        key=f"manual_pdf_{shop_typed}",
                    )

    # Mandatory Footer & Attributions (Sections 3.3, 14, 19, 22.7)
    st.divider()
    date_a = next((p.price_date for p in cats.get("shop_a", []) if not p.reference_only and p.price_date), "N/A")
    date_b = next((p.price_date for p in cats.get("shop_b", []) if not p.reference_only and p.price_date), "N/A")
    st.markdown(
        f"**Prices as of {date_a}, from {_shop_label('shop_a', source)} | "
        f"Prices as of {date_b}, from {_shop_label('shop_b', source)}. Availability is not checked.**"
    )
    for attr_line in export.dataset_attributions():
        st.caption(attr_line)


if st.session_state.build_mode == "manual":
    _render_manual_build(cats, source)
    st.stop()

# ---------------------------------------------------------------------------
# Sidebar — Input Panel (Auto Build; exact Section 22.7 order; selection widgets only)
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
        source, selected_uses, resolution, storage_mode, "any", "any", None, None, active_snapshot,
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
    img_manifest = _load_image_manifest()
    edited_now: dict[str, Part] = {}

    for slot in display_slots:
        part = active_build.parts[slot]
        share_pct = round(100.0 * part.price_lkr / max(1, active_req.budget_lkr), 1)
        compat = rules.compatible_parts(slot, active_build, shop_cat)
        if all(p.part_id != part.part_id for p in compat):
            compat = [part] + compat
        compat_map = {p.part_id: p for p in compat}
        compat_ids = list(compat_map.keys())

        img_src, _ = media.resolve_part_image(slot, part.name, img_manifest)
        col_img, col_slot, col_part, col_price, col_edit, col_lock = st.columns([0.45, 1.35, 2.8, 1.25, 2.55, 0.75])
        col_img.image(img_src, width=40)
        col_slot.markdown(f"**{SLOT_LABELS[slot]}**")
        metric_txt = _fmt_metric_summary(part, active_req.uses)
        if metric_txt != "—":
            col_part.markdown(f"{part.name}  \n<small>{metric_txt}</small>", unsafe_allow_html=True)
        else:
            col_part.write(part.name)
        fp_tag = _fmt_fair_price_tag(part)
        col_price.markdown(f"LKR {part.price_lkr:,}  \n({share_pct:.1f}% budget){fp_tag}")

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

    if any(p.fair_price is not None for p in active_build.parts.values()):
        st.caption(explain.fair_price_disclaimer(rec.price_dates.get(active_shop, "unknown date")))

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

    # Chart 2 & 3: Pareto Efficiency Frontier & Value-for-Money Outliers (CPU & GPU strictly separate; Section 6)
    st.subheader("Pareto Efficiency Frontier & Value Outliers")
    st.caption(
        f"Lowest stocked LKR price per unique product across {_shop_label('shop_a', source)} and "
        f"{_shop_label('shop_b', source)}. Outliers use ±{config.VALUE_OUTLIER_Z_THRESHOLD:.1f}σ log-linear residuals "
        "(CPU and GPU scores are plotted strictly on separate scales)."
    )
    c_left, c_right = st.columns(2)
    cpu_metric_plot = config.USE_PROFILES[active_req.uses[0]]["cpu_metric"]
    cpu_frontier_df = _cached_value_frontier(source, cpu_metric_plot, active_snapshot)
    if not cpu_frontier_df.empty:
        c_left.plotly_chart(_plot_pareto_frontier(cpu_frontier_df, cpu_metric_plot, "CPU"), width="stretch")

    gpu_metric_plot = config.USE_PROFILES[active_req.uses[0]]["gpu_metric"] or "gpu_gaming"
    gpu_frontier_df = _cached_value_frontier(source, gpu_metric_plot, active_snapshot)
    if not gpu_frontier_df.empty:
        c_right.plotly_chart(_plot_pareto_frontier(gpu_frontier_df, gpu_metric_plot, "GPU"), width="stretch")

    # Compact "Top Undervalued Gems" table
    gems_cols = st.columns(2)
    for col_g, fdf, g_title in (
        (gems_cols[0], cpu_frontier_df, f"Top Undervalued CPU Gems ({cpu_metric_plot})"),
        (gems_cols[1], gpu_frontier_df, f"Top Undervalued GPU Gems ({gpu_metric_plot})"),
    ):
        gems = fdf[fdf["value_label"] == "Undervalued Gem"].sort_values("z_score", ascending=False).head(5)
        with col_g:
            st.markdown(f"**{g_title}**")
            if gems.empty:
                st.caption("No parts exceeded the +1.0σ outlier threshold for this metric.")
            else:
                st.dataframe(
                    gems[["name", "shop_display", "price_lkr", "score", "z_score", "is_pareto"]].rename(
                        columns={
                            "name": "Product",
                            "shop_display": "Cheapest Shop",
                            "price_lkr": "Price (LKR)",
                            "score": "Score",
                            "z_score": "Value z",
                            "is_pareto": "Pareto",
                        }
                    ),
                    width="stretch",
                    hide_index=True,
                )

    st.divider()

    # Chart 4: Paired Shop Price Comparison
    a_map = {p.name: p.price_lkr for p in cats.get("shop_a", []) if not p.reference_only}
    b_map = {p.name: p.price_lkr for p in cats.get("shop_b", []) if not p.reference_only}
    shared_names = sorted(set(a_map) & set(b_map))
    if shared_names:
        lbl_a = _shop_label("shop_a", source)
        lbl_b = _shop_label("shop_b", source)
        col_a_price = f"{lbl_a} (LKR)"
        col_b_price = f"{lbl_b} (LKR)"
        cmp_df = pd.DataFrame([
            {
                "Product": n,
                col_a_price: a_map[n],
                col_b_price: b_map[n],
                f"Diff ({lbl_b} - {lbl_a}, LKR)": b_map[n] - a_map[n],
            }
            for n in shared_names
        ])
        fig_cmp = px.scatter(
            cmp_df, x=col_a_price, y=col_b_price, hover_name="Product",
            title=f"Paired Shop Prices (n={len(cmp_df)} matched products; snapshot comparison only)",
        )
        st.plotly_chart(fig_cmp, width="stretch")

    st.divider()

    # Chart 5: On-Demand Live Budget Sensitivity & Diminishing Returns ("Sweet Spot") Curve
    st.subheader("Live Budget Sensitivity & Diminishing Returns Curve")
    st.caption(
        "Solves your exact active request across representative budgets to reveal hardware tier jumps and "
        "the Kneedle 'Sweet Spot' where diminishing returns set in."
    )
    req_sig = (
        source, active_req.uses, active_req.resolution, active_req.budget_lkr,
        active_req.cpu_brand, active_req.gpu_brand, active_req.storage_mode,
        active_req.ssd_size_gb, active_req.hdd_size_gb, active_req.style, active_snapshot,
    )
    if st.button("Run Budget Sensitivity Analysis", key="run_sensitivity_btn"):
        st.session_state.sensitivity_active_sig = req_sig

    if st.session_state.sensitivity_active_sig == req_sig:
        sens_df = _cached_sensitivity_curve(*req_sig)
        if not sens_df.empty:
            sweet = analytics.detect_budget_sweet_spot(sens_df)
            if sweet is not None:
                st.success(sweet["summary"])

            fig_sens = go.Figure()
            fig_sens.add_trace(
                go.Scatter(
                    x=sens_df["budget_lkr"],
                    y=sens_df["suitability_pct"],
                    mode="lines+markers",
                    name="Best Single-Shop Suitability (%)",
                    line=dict(color="#2563EB", width=2.5),
                    marker=dict(size=8),
                    customdata=sens_df[["chosen_shop_display", "total_price_lkr", "key_upgrade"]].to_numpy(),
                    hovertemplate=(
                        "<b>Budget: LKR %{x:,}</b><br>"
                        "Suitability: %{y:.1f}%<br>"
                        "Shop: %{customdata[0]} (Total: LKR %{customdata[1]:,})<br>"
                        "Key change: %{customdata[2]}<extra></extra>"
                    ),
                )
            )
            if sweet is not None:
                fig_sens.add_trace(
                    go.Scatter(
                        x=[sweet["budget_lkr"]],
                        y=[sweet["suitability_pct"]],
                        mode="markers+text",
                        name="Sweet Spot (Kneedle Elbow)",
                        marker=dict(color="#16A34A", size=14, symbol="star"),
                        text=["Sweet Spot"],
                        textposition="top center",
                    )
                )
            fig_sens.add_vline(
                x=active_req.budget_lkr,
                line_dash="dot",
                line_color="#EA580C",
                annotation_text=f"Current: LKR {active_req.budget_lkr:,}",
                annotation_position="top right",
            )
            fig_sens.update_layout(
                title=f"Budget Sensitivity & Diminishing Returns (n={len(sens_df)} budgets, {config.STORAGE_MODE_LABELS[active_req.storage_mode]})",
                xaxis_title="Budget (LKR)",
                yaxis_title="Suitability (%)",
                margin=dict(t=55, b=45, l=55, r=25),
            )
            st.plotly_chart(fig_sens, width="stretch")

            st.dataframe(
                sens_df[[
                    "budget_lkr", "total_price_lkr", "chosen_shop_display",
                    "suitability_pct", "marginal_gain_per_100k", "key_upgrade",
                ]].rename(
                    columns={
                        "budget_lkr": "Budget (LKR)",
                        "total_price_lkr": "Build Total (LKR)",
                        "chosen_shop_display": "Chosen Shop",
                        "suitability_pct": "Suitability (%)",
                        "marginal_gain_per_100k": "Gain / 100k LKR",
                        "key_upgrade": "Key Hardware Upgrade",
                    }
                ),
                width="stretch",
                hide_index=True,
            )
        else:
            st.info("Not enough feasible budget points to compute a sensitivity curve for this request.")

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

    st.subheader("Benchmark Provenance Coverage (Per Shop & Metric)")
    metric_cov_rows = recommender.metric_coverage_summary(cats, data_source=source)
    st.dataframe(pd.DataFrame(metric_cov_rows), width="stretch", hide_index=True)

    ml3_gates = recommender.ml3_gate_summary()
    if ml3_gates:
        st.subheader("ML-3 Benchmark Estimation Gate Status")
        st.dataframe(pd.DataFrame(ml3_gates), width="stretch", hide_index=True)

    price_gates = recommender.fair_price_gate_summary()
    if price_gates:
        st.subheader("Model A — Fair Price Model Acceptance Gates (Per Slot)")
        st.caption(
            explain.fair_price_disclaimer(
                rec.price_dates.get(active_shop, "unknown date") if active_shop else "unknown date"
            )
        )
        st.dataframe(pd.DataFrame(price_gates), width="stretch", hide_index=True)

# ---------------------------------------------------------------------------
# Mandatory Footer & Attributions (Sections 3.3, 14, 19, 22.7)
# ---------------------------------------------------------------------------
st.divider()
st.markdown(f"**{export.mandatory_footer(rec, active_shop)}**")
for attr_line in export.dataset_attributions():
    st.caption(attr_line)
