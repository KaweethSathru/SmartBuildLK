"""Unit, live real-catalogue, export, and Streamlit AppTest tests for Manual Build mode."""
from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src import config, data_loader, export, manual_builder, power, rules, scoring
from src.models import Build, Part, ShopId


@pytest.fixture(scope="module")
def real_cats() -> dict[ShopId, list[Part]]:
    return {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }


@pytest.fixture(scope="module")
def real_unified(real_cats: dict[ShopId, list[Part]]) -> dict[str, list[manual_builder.UnifiedPartOption]]:
    return manual_builder.build_unified_catalogue(real_cats)


def _find_opt(
    unified: dict[str, list[manual_builder.UnifiedPartOption]],
    slot: str,
    substr: str,
) -> manual_builder.UnifiedPartOption:
    substr_u = substr.upper()
    for opt in unified[slot]:
        if substr_u in opt.name.upper():
            return opt
    raise AssertionError(f"Could not find {slot!r} option containing {substr!r}")


# ---------------------------------------------------------------------------
# 1. Unified Real Catalogue Audit (307 = 269 both + 18 Shop A only + 20 Shop B only)
# ---------------------------------------------------------------------------
def test_real_unified_catalogue_counts_and_badges(
    real_cats: dict[ShopId, list[Part]],
    real_unified: dict[str, list[manual_builder.UnifiedPartOption]],
) -> None:
    from src import prices

    set_a = {(p.slot, prices.normalize_product_name(p.name)) for p in real_cats["shop_a"] if not p.reference_only}
    set_b = {(p.slot, prices.normalize_product_name(p.name)) for p in real_cats["shop_b"] if not p.reference_only}

    all_opts = [opt for slot_opts in real_unified.values() for opt in slot_opts]
    n_total = len(all_opts)
    n_both = sum(1 for o in all_opts if o.availability == "both")
    n_a_only = sum(1 for o in all_opts if o.availability == "shop_a")
    n_b_only = sum(1 for o in all_opts if o.availability == "shop_b")

    assert n_total == len(set_a | set_b)
    assert n_both == len(set_a & set_b)
    assert n_a_only == len(set_a - set_b)
    assert n_b_only == len(set_b - set_a)
    assert n_total >= 280 and n_both >= 240 and n_a_only >= 10 and n_b_only >= 10

    # Verify availability badge text matches availability field & centralised real shop display names
    a_badge = f"[{config.shop_display_name('shop_a', 'real')} only]"
    b_badge = f"[{config.shop_display_name('shop_b', 'real')} only]"
    assert a_badge == "[Gamestreet only]"
    assert b_badge == "[MSK Computers only]"
    for o in all_opts:
        if o.availability == "both":
            assert "[Both Shops]" in o.display_label
            assert set(o.parts_by_shop.keys()) == {"shop_a", "shop_b"}
        elif o.availability == "shop_a":
            assert a_badge in o.display_label
            assert set(o.parts_by_shop.keys()) == {"shop_a"}
        else:
            assert b_badge in o.display_label
            assert set(o.parts_by_shop.keys()) == {"shop_b"}


# ---------------------------------------------------------------------------
# 2. Storage Freedom (SSD only, HDD only with R10 warning tip, SSD + HDD, none)
# ---------------------------------------------------------------------------
def test_r10_allow_hdd_only_vs_autobuild_and_suitability(real_cats: dict[ShopId, list[Part]]) -> None:
    cat_a = real_cats["shop_a"]
    by_slot = {s: [p for p in cat_a if p.slot == s and not p.reference_only] for s in manual_builder.MANUAL_SLOT_ORDER}

    cpu = next(p for p in by_slot["cpu"] if p.specs.get("socket") == "AM5" and p.specs.get("integrated_graphics") is True)
    mobo = next(p for p in by_slot["motherboard"] if p.specs.get("socket") == "AM5" and (p.specs.get("board_class") or 0) >= 2)
    ram = next(p for p in by_slot["ram"] if p.specs.get("ddr_generation") == mobo.specs.get("memory_type"))
    cooler = next(
        p for p in by_slot["cooler"]
        if "AM5" in (p.specs.get("supported_sockets") or ())
        and (p.specs.get("supported_power_w") or 0) >= 220
    )
    ssd = next(p for p in by_slot["ssd"] if p.specs.get("storage_type") == "m2_nvme" and (p.specs.get("capacity_gb") or 0) >= 500)
    hdd = next(p for p in by_slot["hdd"] if (p.specs.get("capacity_gb") or 0) >= 1000)
    psu = next(p for p in by_slot["psu"] if (p.specs.get("rated_wattage_w") or 0) >= 650)
    case = next(
        p for p in by_slot["case"]
        if mobo.specs.get("form_factor") in (p.specs.get("supported_form_factors") or ())
        and (p.specs.get("case_class") or 0) >= 2
        and (p.specs.get("drive_bays_3_5") or 0) >= 1
        and float(p.specs.get("max_cooler_height_mm") or 0) >= float(cooler.specs.get("cooler_height_mm") or 0)
    )

    base = {"cpu": cpu, "motherboard": mobo, "ram": ram, "cooler": cooler, "psu": psu, "case": case}

    # HDD-only build: Auto Build (allow_hdd_only=False) -> R10 FAIL; Manual Build (allow_hdd_only=True) -> R10 WARNING tip
    hdd_only = Build(shop="shop_a", storage_mode="ssd_hdd", parts={**base, "hdd": hdd})
    r10_auto = next(r for r in rules.check_build(hdd_only, catalogue=cat_a, allow_hdd_only=False) if r.rule_id == "R10")
    r10_manual = next(r for r in rules.check_build(hdd_only, catalogue=cat_a, allow_hdd_only=True) if r.rule_id == "R10")
    assert r10_auto.status == "fail"
    assert r10_manual.status == "warning"
    assert "ssd" in r10_manual.reason.lower()

    # scoring.suitability accepts HDD-only build cleanly
    suit_hdd = scoring.suitability(hdd_only, ("general",))
    assert 0.0 < suit_hdd <= 1.0

    # Zero-storage build: fails both R10 (even with allow_hdd_only=True) and suitability
    no_storage = Build(shop="shop_a", storage_mode="ssd_only", parts=dict(base))
    r10_none = next(r for r in rules.check_build(no_storage, catalogue=cat_a, allow_hdd_only=True) if r.rule_id == "R10")
    assert r10_none.status == "fail"
    with pytest.raises(ValueError, match="storage drive"):
        scoring.suitability(no_storage, ("general",))

    # SSD-only and SSD+HDD both pass R10 under allow_hdd_only=True
    ssd_only = Build(shop="shop_a", storage_mode="ssd_only", parts={**base, "ssd": ssd})
    r10_ssd = next(r for r in rules.check_build(ssd_only, catalogue=cat_a, allow_hdd_only=True) if r.rule_id == "R10")
    assert r10_ssd.status == "pass"

    ssd_hdd = Build(shop="shop_a", storage_mode="ssd_hdd", parts={**base, "ssd": ssd, "hdd": hdd})
    r10_both = next(r for r in rules.check_build(ssd_hdd, catalogue=cat_a, allow_hdd_only=True) if r.rule_id == "R10")
    assert r10_both.status == "pass"


# ---------------------------------------------------------------------------
# 3. Smart Compatibility Filter ON vs Free Mode OFF
# ---------------------------------------------------------------------------
def test_smart_filter_on_vs_free_mode_off(
    real_cats: dict[ShopId, list[Part]],
    real_unified: dict[str, list[manual_builder.UnifiedPartOption]],
) -> None:
    cpu_7800x3d = _find_opt(real_unified, "cpu", "7800X3D")
    assert cpu_7800x3d.availability == "shop_a"

    # Non-iGPU CPUs (e.g. 7500F / 14400F) must NOT be hidden when GPU is still unselected
    cpu_opts_initial = manual_builder.filter_unified_options("cpu", {}, real_unified, real_cats, smart_filter=True)
    assert any("14400F" in o.name.upper() for o in cpu_opts_initial)

    # Smart Filter ON with 7800X3D selected: only AM5 Class-2+ motherboards & >= 220W AM5 coolers remain
    sel = {"cpu": cpu_7800x3d.key}
    mobos_smart = manual_builder.filter_unified_options("motherboard", sel, real_unified, real_cats, smart_filter=True)
    assert mobos_smart
    assert all(m.representative_part().specs.get("socket") == "AM5" for m in mobos_smart)
    assert all(int(m.representative_part().specs.get("board_class") or 0) >= 2 for m in mobos_smart)

    coolers_smart = manual_builder.filter_unified_options("cooler", sel, real_unified, real_cats, smart_filter=True)
    assert coolers_smart
    assert all(int(c.representative_part().specs.get("supported_power_w") or 0) >= 220 for c in coolers_smart)

    # Free Mode (OFF): returns ALL motherboards (including LGA1700 / AM4) and live check catches R1 + R2 fail
    mobos_free = manual_builder.filter_unified_options("motherboard", sel, real_unified, real_cats, smart_filter=False)
    assert len(mobos_free) == len(real_unified["motherboard"])
    assert len(mobos_free) > len(mobos_smart)

    intel_ddr4_mobo = next(
        m for m in real_unified["motherboard"]
        if m.representative_part().specs.get("socket") == "LGA1700"
        and m.representative_part().specs.get("memory_type") == "DDR4"
    )
    ddr5_ram = next(r for r in real_unified["ram"] if r.representative_part().specs.get("ddr_generation") == "DDR5")
    bad_sel = {"cpu": cpu_7800x3d.key, "motherboard": intel_ddr4_mobo.key, "ram": ddr5_ram.key}
    live = {r.rule_id: r for r in manual_builder.evaluate_partial_selection(bad_sel, real_unified, real_cats)}
    assert live["R1"].status == "fail"
    assert live["R2"].status == "fail"


# ---------------------------------------------------------------------------
# 4. Real-Catalogue Two-Shop Comparison, Substitution, Inline Swap & Export
# ---------------------------------------------------------------------------
def test_real_two_shop_comparison_substitutions_override_and_export(
    real_cats: dict[ShopId, list[Part]],
    real_unified: dict[str, list[manual_builder.UnifiedPartOption]],
) -> None:
    # Mix a Shop A-only CPU (7800X3D) + Shop A-only >= 220W AM5 cooler + Shop B-only HDD (Toshiba) + shared parts
    cpu_a_only = _find_opt(real_unified, "cpu", "7800X3D")
    cooler_a_only = next(
        o for o in real_unified["cooler"]
        if o.availability == "shop_a"
        and "AM5" in (o.representative_part().specs.get("supported_sockets") or ())
        and int(o.representative_part().specs.get("supported_power_w") or 0) >= 220
    )
    hdd_b_only = _find_opt(real_unified, "hdd", "TOSHIBA")
    assert cpu_a_only.availability == "shop_a"
    assert cooler_a_only.availability == "shop_a"
    assert hdd_b_only.availability == "shop_b"

    mobo = next(
        o for o in real_unified["motherboard"]
        if o.availability == "both"
        and o.representative_part().specs.get("socket") == "AM5"
        and int(o.representative_part().specs.get("board_class") or 0) >= 2
    )
    ram = next(
        o for o in real_unified["ram"]
        if o.availability == "both"
        and o.representative_part().specs.get("ddr_generation") == "DDR5"
        and int(o.representative_part().specs.get("capacity_gb") or 0) == 32
    )
    gpu = next(
        o for o in real_unified["gpu"]
        if o.availability == "both" and "5070" in o.name.upper()
    )
    ssd = next(
        o for o in real_unified["ssd"]
        if o.availability == "both"
        and o.representative_part().specs.get("storage_type") == "m2_nvme"
        and int(o.representative_part().specs.get("capacity_gb") or 0) >= 1000
    )
    psu = next(
        o for o in real_unified["psu"]
        if o.availability == "both" and int(o.representative_part().specs.get("rated_wattage_w") or 0) >= 850
    )
    case = next(
        o for o in real_unified["case"]
        if o.availability == "both"
        and int(o.representative_part().specs.get("case_class") or 0) >= 2
        and (o.representative_part().specs.get("drive_bays_3_5") or 0) >= 1
        and float(o.representative_part().specs.get("max_cooler_height_mm") or 0) >= 168
        and float(o.representative_part().specs.get("max_gpu_length_mm") or 0) >= float(gpu.representative_part().specs.get("length_mm") or 0)
        and mobo.representative_part().specs.get("form_factor") in (o.representative_part().specs.get("supported_form_factors") or ())
    )

    selections = {
        "cpu": cpu_a_only.key,
        "motherboard": mobo.key,
        "ram": ram.key,
        "cooler": cooler_a_only.key,
        "gpu": gpu.key,
        "ssd": ssd.key,
        "hdd": hdd_b_only.key,
        "psu": psu.key,
        "case": case.key,
    }

    ready, missing = manual_builder.selection_readiness(selections, real_unified)
    assert ready is True
    assert missing == []

    comp1 = manual_builder.compare_manual_build(
        selections, real_unified, real_cats, use_case="gaming", resolution="1440p",
    )
    comp2 = manual_builder.compare_manual_build(
        selections, real_unified, real_cats, use_case="gaming", resolution="1440p",
    )

    # Deterministic across repeated calls
    assert comp1.by_shop["shop_b"].slot_resolutions["cpu"].selected_part == comp2.by_shop["shop_b"].slot_resolutions["cpu"].selected_part

    comp_a = comp1.by_shop["shop_a"]
    comp_b = comp1.by_shop["shop_b"]
    assert comp_a.build is not None
    assert comp_b.build is not None

    # Strictly single-shop builds (never mix shops)
    assert all(p.shop == "shop_a" for p in comp_a.build.parts.values())
    assert all(p.shop == "shop_b" for p in comp_b.build.parts.values())

    # Exact vs substituted counts
    assert comp_a.exact_count == 8 and comp_a.substituted_count == 1 and comp_a.missing_count == 0
    assert comp_b.exact_count == 7 and comp_b.substituted_count == 2 and comp_b.missing_count == 0

    assert comp_a.slot_resolutions["cpu"].status == "exact"
    assert comp_a.slot_resolutions["hdd"].status == "substituted"
    assert comp_b.slot_resolutions["hdd"].status == "exact"
    assert comp_b.slot_resolutions["cpu"].status == "substituted"
    assert comp_b.slot_resolutions["cooler"].status == "substituted"

    # Substituted parts pass R1-R13 with zero fail/unverified
    assert all(r.status in ("pass", "warning") for r in comp_a.rules)
    assert all(r.status in ("pass", "warning") for r in comp_b.rules)

    # Power, suitability, and balance computed cleanly
    assert comp_a.peak_w is not None and comp_a.psu_load is not None
    assert comp_b.peak_w is not None and comp_b.psu_load is not None
    assert comp_a.suitability is not None and 0.0 < comp_a.suitability <= 1.0
    assert comp_b.balance is not None

    # Inline substitute override updates Shop B total and savings live
    b_cpu_alts = comp_b.slot_resolutions["cpu"].alternatives
    assert len(b_cpu_alts) >= 2
    alt_cpu = next(p for p in b_cpu_alts if p.price_lkr != comp_b.slot_resolutions["cpu"].selected_part.price_lkr)  # type: ignore[union-attr]
    comp_swapped = manual_builder.compare_manual_build(
        selections,
        real_unified,
        real_cats,
        overrides_by_shop={"shop_b": {"cpu": alt_cpu}},
        use_case="gaming",
        resolution="1440p",
    )
    assert comp_swapped.by_shop["shop_b"].slot_resolutions["cpu"].selected_part == alt_cpu
    expected_delta = alt_cpu.price_lkr - comp_b.slot_resolutions["cpu"].selected_part.price_lkr  # type: ignore[union-attr]
    assert comp_swapped.by_shop["shop_b"].total_price_lkr == comp_b.total_price_lkr + expected_delta
    assert comp_swapped.savings_lkr == abs(
        comp_swapped.by_shop["shop_a"].total_price_lkr - comp_swapped.by_shop["shop_b"].total_price_lkr
    )

    # Export CSV & PDF for Shop B (with substitutes) and verify mandatory footer + R1-R13 heading
    rec_b = manual_builder.to_recommendation(comp_swapped, "shop_b")
    csv_bytes = export.to_csv_bytes(rec_b)
    csv_rows = list(csv.DictReader(io.StringIO(csv_bytes.decode("utf-8"))))
    assert any(r["slot"] == "FOOTER" and "Availability is not checked." in r["part_name"] for r in csv_rows)
    assert any(r["slot"] == "cpu" and r["part_name"] == alt_cpu.name for r in csv_rows)

    pdf_bytes = export.to_pdf_bytes(rec_b)
    assert pdf_bytes.startswith(b"%PDF-")
    assert b"Compatibility Checks \\(R1-R13\\)" in pdf_bytes
    assert b"Availability is not checked." in pdf_bytes

    # Also verify HDD-only manual build exports cleanly to CSV & PDF
    hdd_only_sel = {k: v for k, v in selections.items() if k != "ssd"}
    comp_hdd = manual_builder.compare_manual_build(hdd_only_sel, real_unified, real_cats)
    assert comp_hdd.by_shop["shop_a"].suitability is None  # use_case=None
    rec_hdd = manual_builder.to_recommendation(comp_hdd, "shop_a")
    csv_hdd = export.to_csv_bytes(rec_hdd).decode("utf-8")
    assert "HDD only (Manual Build)" in csv_hdd
    pdf_hdd = export.to_pdf_bytes(rec_hdd)
    assert pdf_hdd.startswith(b"%PDF-")
    assert b"HDD only \\(Manual Build\\)" in pdf_hdd

    # Free Mode resilience: an unrelated R12 conflict (180W Noctua NH-D15 on 7800X3D)
    # must NOT prevent Shop A from substituting the Shop B-only HDD, while still flagging R12=fail
    nh_d15 = _find_opt(real_unified, "cooler", "NH-D15")
    free_mode_sel = {**selections, "cooler": nh_d15.key}
    comp_free = manual_builder.compare_manual_build(free_mode_sel, real_unified, real_cats)
    assert comp_free.by_shop["shop_a"].slot_resolutions["hdd"].status == "substituted"
    assert comp_free.by_shop["shop_a"].build is not None
    r12_a = next(r for r in comp_free.by_shop["shop_a"].rules if r.rule_id == "R12")
    assert r12_a.status == "fail"


# ---------------------------------------------------------------------------
# 5. Streamlit AppTest Smoke Test for Manual Build Mode
# ---------------------------------------------------------------------------
def test_streamlit_manual_build_mode_smoke() -> None:
    app_path = str(Path(__file__).resolve().parent.parent / "app" / "app.py")
    at = AppTest.from_file(app_path, default_timeout=45).run()
    assert not at.exception
    # Default landing mode MUST remain Auto Build
    assert at.session_state["build_mode"] == "auto"

    # Switch Build Mode radio to Manual Build
    mode_radios = [r for r in at.sidebar.radio if r.label == "Build Mode"]
    assert len(mode_radios) == 1
    mode_radios[0].set_value("manual").run()
    assert not at.exception
    assert at.session_state["build_mode"] == "manual"

    # Smart Compatibility Filter toggle defaults to True; mandatory footer is shown
    toggles = [t for t in at.sidebar.toggle if t.label == "Smart Compatibility Filter"]
    assert len(toggles) == 1
    assert toggles[0].value is True
    assert any("Availability is not checked." in m.value for m in at.markdown)

    # Verify unified component picker renders all 9 slots (CPU -> Case)
    main_sb_labels = [sb.label for sb in at.main.selectbox]
    assert any("CPU (Processor)" in lbl for lbl in main_sb_labels)
    assert any("Primary SSD" in lbl and "(Optional)" in lbl for lbl in main_sb_labels)
    assert any("Bulk HDD" in lbl and "(Optional)" in lbl for lbl in main_sb_labels)
    assert any("PC Case" in lbl for lbl in main_sb_labels)

    # Pre-populate a complete valid selection in session_state and click Build & Compare Shops
    cats = {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }
    unified = manual_builder.build_unified_catalogue(cats)
    cpu_opt = _find_opt(unified, "cpu", "7800X3D")
    mobo_opt = next(o for o in unified["motherboard"] if o.availability == "both" and o.representative_part().specs.get("socket") == "AM5" and int(o.representative_part().specs.get("board_class") or 0) >= 2)
    ram_opt = next(o for o in unified["ram"] if o.availability == "both" and o.representative_part().specs.get("ddr_generation") == "DDR5")
    cooler_opt = next(o for o in unified["cooler"] if o.availability == "both" and "AM5" in (o.representative_part().specs.get("supported_sockets") or ()) and int(o.representative_part().specs.get("supported_power_w") or 0) >= 220)
    ssd_opt = next(o for o in unified["ssd"] if o.availability == "both" and o.representative_part().specs.get("storage_type") == "m2_nvme" and int(o.representative_part().specs.get("capacity_gb") or 0) >= 500)
    psu_opt = next(o for o in unified["psu"] if o.availability == "both" and int(o.representative_part().specs.get("rated_wattage_w") or 0) >= 650)
    case_opt = next(
        o for o in unified["case"]
        if o.availability == "both"
        and int(o.representative_part().specs.get("case_class") or 0) >= 2
        and mobo_opt.representative_part().specs.get("form_factor") in (o.representative_part().specs.get("supported_form_factors") or ())
        and float(o.representative_part().specs.get("max_cooler_height_mm") or 0) >= float(cooler_opt.representative_part().specs.get("cooler_height_mm") or 0)
    )

    chosen = {
        "cpu": cpu_opt.key,
        "motherboard": mobo_opt.key,
        "ram": ram_opt.key,
        "cooler": cooler_opt.key,
        "ssd": ssd_opt.key,
        "psu": psu_opt.key,
        "case": case_opt.key,
    }
    at.session_state["manual_selections"] = chosen
    for slot, key in chosen.items():
        at.session_state[f"manual_pick_{slot}"] = key
    at.run()
    assert not at.exception

    compare_btns = [b for b in at.main.button if b.label == "Build & Compare Shops"]
    assert len(compare_btns) == 1
    compare_btns[0].click().run()
    assert not at.exception
    assert at.session_state["manual_comparison"] is not None
    # Shop B must render an inline substitute dropdown for the Shop A-only 7800X3D
    assert any("Substitute for CPU (Processor)" in sb.label for sb in at.main.selectbox)


# ---------------------------------------------------------------------------
# 6. Live Partial-Build Summary Bar (summarize_partial_selection & power.py reuse)
# ---------------------------------------------------------------------------
def test_summarize_partial_selection_incremental_power_and_gpu_psu_override(
    real_unified: dict[str, list[manual_builder.UnifiedPartOption]],
) -> None:
    # 0 parts chosen -> all zeros
    empty = manual_builder.summarize_partial_selection({}, real_unified)
    assert empty == manual_builder.PartialBuildSummary(0, 0, 0, 0, 0)
    assert power.recommended_psu_for_watts(0) == 0

    cpu_opt = _find_opt(real_unified, "cpu", "7800X3D")
    gpu_opt = _find_opt(real_unified, "gpu", "5090")
    hdd_opt = _find_opt(real_unified, "hdd", "TOSHIBA")

    cpu_w = int(cpu_opt.representative_part().specs["processor_power_w"])
    gpu_w = int(gpu_opt.representative_part().specs["board_power_w"])
    gpu_rec = int(gpu_opt.representative_part().specs["recommended_psu_w"])

    # Step 1: CPU only -> BASE_SYSTEM_W + cpu_w
    s1 = manual_builder.summarize_partial_selection({"cpu": cpu_opt.key}, real_unified)
    assert s1.parts_chosen_count == 1
    assert s1.estimated_total_min_lkr == cpu_opt.price_min_lkr
    assert s1.estimated_total_max_lkr == cpu_opt.price_max_lkr
    assert s1.estimated_power_w == config.BASE_SYSTEM_W + cpu_w
    assert s1.suggested_psu_w == power.recommended_psu_for_watts(s1.estimated_power_w)

    # Step 2: CPU + RTX 5090 -> honours both 130% margin and GPU recommended_psu_w
    s2 = manual_builder.summarize_partial_selection({"cpu": cpu_opt.key, "gpu": gpu_opt.key}, real_unified)
    assert s2.parts_chosen_count == 2
    assert s2.estimated_total_min_lkr == cpu_opt.price_min_lkr + gpu_opt.price_min_lkr
    assert s2.estimated_total_max_lkr == cpu_opt.price_max_lkr + gpu_opt.price_max_lkr
    assert s2.estimated_power_w == config.BASE_SYSTEM_W + cpu_w + gpu_w
    assert s2.suggested_psu_w == power.recommended_psu_for_watts(s2.estimated_power_w, gpu_recommended_psu_w=gpu_rec)
    assert s2.suggested_psu_w >= gpu_rec

    # Step 3: CPU + GPU + HDD -> adds HDD_EXTRA_W and matches power.estimate_peak_w exactly
    s3 = manual_builder.summarize_partial_selection(
        {"cpu": cpu_opt.key, "gpu": gpu_opt.key, "hdd": hdd_opt.key},
        real_unified,
    )
    assert s3.parts_chosen_count == 3
    assert s3.estimated_power_w == config.BASE_SYSTEM_W + cpu_w + gpu_w + config.HDD_EXTRA_W
    partial_build = Build(
        shop="shop_a",
        storage_mode="ssd_hdd",
        parts={
            "cpu": cpu_opt.representative_part(),
            "gpu": gpu_opt.representative_part(),
            "hdd": hdd_opt.representative_part(),
        },
    )
    assert s3.estimated_power_w == power.estimate_peak_w(partial_build)
    assert s3.suggested_psu_w >= power.recommended_psu_w(partial_build)

    # GPU-only partial selection where GPU recommended_psu_w exceeds 130% of (BASE + gpu_w)
    s_gpu_only = manual_builder.summarize_partial_selection({"gpu": gpu_opt.key}, real_unified)
    assert s_gpu_only.estimated_power_w == config.BASE_SYSTEM_W + gpu_w
    assert s_gpu_only.suggested_psu_w >= gpu_rec


# ---------------------------------------------------------------------------
# 7. Per-Slot Filter Options, Attribute/Search/Min-TDP Filters & Sorting
# ---------------------------------------------------------------------------
def test_slot_filter_options_search_filters_sorting_and_smart_filter_composition(
    real_cats: dict[ShopId, list[Part]],
    real_unified: dict[str, list[manual_builder.UnifiedPartOption]],
) -> None:
    # Verify filter keys exist for all 9 slots and cooler Min TDP buckets match real data
    for slot in manual_builder.MANUAL_SLOT_ORDER:
        fopts = manual_builder.get_slot_filter_options(real_unified[slot], slot)
        assert tuple(fopts.keys()) == manual_builder.SLOT_FILTER_KEYS[slot]
        assert fopts["brand"]  # every slot has brands

    cooler_fopts = manual_builder.get_slot_filter_options(real_unified["cooler"], "cooler")
    assert cooler_fopts["min_tdp_w"] == [180, 220, 250]

    # Cooler Min TDP >= 220 W excludes 200 W BOREAS E1-210 LITE; >= 250 W keeps only >= 250 W
    coolers_220 = manual_builder.apply_slot_filters_and_sort(
        real_unified["cooler"], "cooler", filters={"min_tdp_w": 220},
    )
    assert coolers_220
    assert all(int(o.representative_part().specs["supported_power_w"]) >= 220 for o in coolers_220)
    assert all("E1-210" not in o.name.upper() for o in coolers_220)

    coolers_250 = manual_builder.apply_slot_filters_and_sort(
        real_unified["cooler"], "cooler", filters={"min_tdp_w": 250},
    )
    assert coolers_250
    assert len(coolers_250) < len(coolers_220)
    assert all(int(o.representative_part().specs["supported_power_w"]) >= 250 for o in coolers_250)

    # Search (case-insensitive substring) + RAM DDR5 + 32 GB exact filter
    ram_32_ddr5 = manual_builder.apply_slot_filters_and_sort(
        real_unified["ram"], "ram", filters={"ddr_generation": "DDR5", "capacity_gb": 32},
    )
    assert ram_32_ddr5
    assert all(
        o.representative_part().specs["ddr_generation"] == "DDR5"
        and int(o.representative_part().specs["capacity_gb"]) == 32
        for o in ram_32_ddr5
    )

    ssd_nvme_1tb = manual_builder.apply_slot_filters_and_sort(
        real_unified["ssd"], "ssd", filters={"storage_type": "m2_nvme", "capacity_gb": 1000},
    )
    assert ssd_nvme_1tb
    assert all(
        o.representative_part().specs["storage_type"] == "m2_nvme"
        and int(o.representative_part().specs["capacity_gb"]) == 1000
        for o in ssd_nvme_1tb
    )

    gpu_16gb = manual_builder.apply_slot_filters_and_sort(
        real_unified["gpu"], "gpu", search_query="5070", filters={"vram_gb": 16},
    )
    assert gpu_16gb
    assert all("5070" in o.name.upper() and int(o.representative_part().specs["vram_gb"]) == 16 for o in gpu_16gb)

    cases_c3 = manual_builder.apply_slot_filters_and_sort(
        real_unified["case"], "case", filters={"case_class": 3},
    )
    assert len(cases_c3) == 7
    assert all(int(o.representative_part().specs["case_class"]) == 3 for o in cases_c3)

    # Sorting: price_asc, price_desc, name_asc
    asc = manual_builder.apply_slot_filters_and_sort(real_unified["cpu"], "cpu", sort_by="price_asc")
    desc = manual_builder.apply_slot_filters_and_sort(real_unified["cpu"], "cpu", sort_by="price_desc")
    by_name = manual_builder.apply_slot_filters_and_sort(real_unified["cpu"], "cpu", sort_by="name_asc")
    assert [o.price_min_lkr for o in asc] == sorted(o.price_min_lkr for o in asc)
    assert [o.price_min_lkr for o in desc] == sorted((o.price_min_lkr for o in desc), reverse=True)
    assert [o.name.lower() for o in by_name] == sorted(o.name.lower() for o in by_name)

    with pytest.raises(ValueError, match="Unknown sort_by"):
        manual_builder.apply_slot_filters_and_sort(real_unified["cpu"], "cpu", sort_by="invalid")  # type: ignore[arg-type]

    # Composition on top of Smart Compatibility Filter ON
    cpu_7800x3d = _find_opt(real_unified, "cpu", "7800X3D")
    compat_mobos = manual_builder.filter_unified_options(
        "motherboard", {"cpu": cpu_7800x3d.key}, real_unified, real_cats, smart_filter=True,
    )
    mobo_fopts = manual_builder.get_slot_filter_options(compat_mobos, "motherboard")
    assert mobo_fopts["socket"] == ["AM5"]
    assert "A620A" not in mobo_fopts["chipset"]  # excluded by R11 for 7800X3D
    b650_mobos = manual_builder.apply_slot_filters_and_sort(
        compat_mobos, "motherboard", filters={"chipset": "B650"},
    )
    assert b650_mobos
    assert all(o.representative_part().specs["chipset"] == "B650" for o in b650_mobos)


# ---------------------------------------------------------------------------
# 8. Streamlit AppTest: Live Summary Bar, Filter & Sort Expander & Selected-Part Preservation
# ---------------------------------------------------------------------------
def test_streamlit_manual_build_summary_bar_and_filters() -> None:
    app_path = str(Path(__file__).resolve().parent.parent / "app" / "app.py")
    at = AppTest.from_file(app_path, default_timeout=45).run()
    assert not at.exception

    # Switch to Manual Build
    mode_radio = next(r for r in at.sidebar.radio if r.label == "Build Mode")
    mode_radio.set_value("manual").run()
    assert not at.exception

    # Initial Live Partial-Build Summary Bar shows LKR 0 / 0 W / 0 selected
    metrics_by_lbl = {m.label: m for m in at.main.metric}
    assert metrics_by_lbl["Estimated Total (LKR)"].value == "LKR 0"
    assert metrics_by_lbl["Draws About (W)"].value == "0 W"
    assert metrics_by_lbl["Parts Chosen"].value == "0 selected"

    # Collapsed per-slot "Filter & sort" expanders rendered for all 9 slots
    filter_expanders = [e for e in at.main.expander if e.label.startswith("Filter & sort")]
    assert len(filter_expanders) == 9

    # Select 7800X3D CPU -> Live Summary Bar updates immediately on single pass
    cats = {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }
    unified = manual_builder.build_unified_catalogue(cats)
    cpu_7800x3d = _find_opt(unified, "cpu", "7800X3D")

    cpu_sb = next(sb for sb in at.main.selectbox if "CPU (Processor)" in sb.label)
    cpu_sb.set_value(cpu_7800x3d.key).run()
    assert not at.exception

    metrics_after_cpu = {m.label: m for m in at.main.metric}
    assert metrics_after_cpu["Parts Chosen"].value == "1 selected"
    assert metrics_after_cpu["Estimated Total (LKR)"].value == f"LKR {cpu_7800x3d.price_min_lkr:,}"
    expected_cpu_w = config.BASE_SYSTEM_W + int(cpu_7800x3d.representative_part().specs["processor_power_w"])
    assert metrics_after_cpu["Draws About (W)"].value == f"~{expected_cpu_w} W"

    # Type "INTEL" into CPU Search box while AMD 7800X3D is already selected:
    # Selected-part preservation MUST keep 7800X3D selected and show "(current selection kept visible)"
    cpu_search = next(ti for ti in at.main.text_input if ti.key == "manual_search_cpu")
    cpu_search.set_value("INTEL").run()
    assert not at.exception
    assert at.session_state["manual_selections"].get("cpu") == cpu_7800x3d.key
    assert any("current selection kept visible" in c.value for c in at.main.caption)

    # Reset Manual Build clears both selections AND per-slot filter state cleanly
    reset_btn = next(b for b in at.sidebar.button if b.label == "Reset Manual Build")
    reset_btn.click().run()
    assert not at.exception
    assert at.session_state["manual_selections"] == {}
    assert at.session_state.get("manual_search_cpu", "") == ""
    metrics_reset = {m.label: m for m in at.main.metric}
    assert metrics_reset["Parts Chosen"].value == "0 selected"
    assert metrics_reset["Estimated Total (LKR)"].value == "LKR 0"
