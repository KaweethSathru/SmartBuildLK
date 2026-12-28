"""FastAPI TestClient integration tests and AST purity checks for the thin API bridge (Phase 1)."""
from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from src import config

PROJECT_ROOT = Path(__file__).resolve().parent.parent
API_DIR = PROJECT_ROOT / "api"


@pytest.fixture(scope="module")
def client():
    """Shared FastAPI TestClient booted on real catalogues via lifespan."""
    with TestClient(create_app(data_source="real")) as c:
        yield c


# ---------------------------------------------------------------------------
# 1. Health, Metadata & Static Assets
# ---------------------------------------------------------------------------
def test_health_endpoint_real_shops(client: TestClient) -> None:
    from src import data_loader, manual_builder

    cats_live = {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }
    unified_live = manual_builder.build_unified_catalogue(cats_live)
    expected_unified = sum(len(v) for v in unified_live.values())

    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["data_source"] == "real"
    assert body["snapshot_id"] == config.active_snapshot_id()
    assert body["shop_display_names"] == {
        "shop_a": "Gamestreet",
        "shop_b": "MSK Computers",
    }
    assert body["catalogue_counts"]["shop_a"] == len(cats_live["shop_a"])
    assert body["catalogue_counts"]["shop_b"] == len(cats_live["shop_b"])
    assert body["catalogue_counts"]["unified_unique"] == expected_unified
    assert body["image_coverage"]["total"] == expected_unified


def test_meta_options_endpoint(client: TestClient) -> None:
    resp = client.get("/api/meta/options", params={"uses": ["gaming"], "resolution": "1440p", "storage_mode": "ssd_only"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["data_source"] == "real"
    assert [s["key"] for s in body["styles"]] == ["best_performance", "best_value"]
    assert body["resolutions"] == ["1080p", "1440p", "4K"]
    assert body["catalogue_options"]["gpu_required"] is True
    assert "amd" in body["catalogue_options"]["cpu_brands"]
    assert "intel" in body["catalogue_options"]["cpu_brands"]
    assert body["shop_display_names"]["shop_a"] == "Gamestreet"
    assert body["shop_display_names"]["shop_b"] == "MSK Computers"
    assert len(body["help_texts"]) >= 8
    assert len(body["coverage"]) == 18  # 2 shops x 9 slots
    assert len(body["attributions"]) >= 4


def test_static_placeholder_svg_assets(client: TestClient) -> None:
    for fname in ("gpu.svg", "air_cooler.svg", "cpu.svg", "case.svg"):
        resp = client.get(f"/assets/images/placeholders/{fname}")
        assert resp.status_code == 200
        assert "<svg" in resp.text


def test_cors_allows_vite_dev_origin(client: TestClient) -> None:
    resp = client.options(
        "/api/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"


# ---------------------------------------------------------------------------
# 2. Auto Build Lifecycle (Budget List, Recommend, Compatible, Edit, Fix, What-If)
# ---------------------------------------------------------------------------
def test_auto_build_full_lifecycle(client: TestClient) -> None:
    req_payload: dict[str, Any] = {
        "uses": ["gaming"],
        "resolution": "1440p",
        "budget_lkr": 700000,
        "cpu_brand": "any",
        "gpu_brand": "any",
        "storage_mode": "ssd_only",
        "style": "best_performance",
    }

    # 1. Budget list & storage mode minimums
    bl_resp = client.post("/api/auto/budget-list", json=req_payload)
    assert bl_resp.status_code == 200
    bl_data = bl_resp.json()
    assert len(bl_data["budget_list"]) >= 10
    assert bl_data["storage_mode_minimums"]["ssd_only"] is not None
    assert bl_data["storage_mode_minimums"]["ssd_hdd"] is not None

    # 2. Recommend
    rec_resp = client.post("/api/auto/recommend", json=req_payload)
    assert rec_resp.status_code == 200
    rec = rec_resp.json()
    chosen_shop = rec["chosen_shop"]
    assert chosen_shop in ("shop_a", "shop_b")
    assert rec["chosen_shop_display"] in ("Gamestreet", "MSK Computers")
    assert "Availability is not checked." in rec["mandatory_footer"]
    assert len(rec["explanations"]) >= 4

    shop_res = rec["results_by_shop"][chosen_shop]
    build = shop_res["build"]
    assert build is not None
    assert build["total_price_lkr"] <= 700000
    assert len(shop_res["rules"]) == 13
    assert [r["rule_id"] for r in shop_res["rules"]] == [f"R{i}" for i in range(1, 14)]
    assert shop_res["peak_w"] > 0
    assert shop_res["recommended_psu_w"] >= 450
    assert shop_res["platform_balance_note"]
    assert shop_res["thermal_balance_note"]
    assert shop_res["chassis_balance_note"]
    for part in build["parts"]:
        assert part["image_url"].startswith(("/assets/images/", "http://", "https://"))

    part_ids_by_slot = {p["slot"]: p["part_id"] for p in build["parts"]}

    # 3. Compatible parts for PSU in active shop
    comp_resp = client.post(
        "/api/auto/compatible-parts",
        json={
            "shop": chosen_shop,
            "storage_mode": "ssd_only",
            "slot": "psu",
            "part_ids_by_slot": part_ids_by_slot,
        },
    )
    assert comp_resp.status_code == 200
    comp_data = comp_resp.json()
    assert comp_data["count"] >= 1
    assert all(p["shop"] == chosen_shop for p in comp_data["parts"])

    # Pick an alternate compatible PSU if available
    alt_psu = next((p for p in comp_data["parts"] if p["part_id"] != part_ids_by_slot["psu"]), comp_data["parts"][0])
    edited_ids = dict(part_ids_by_slot)
    edited_ids["psu"] = alt_psu["part_id"]

    # 4. Edit build (valid single-shop edit)
    edit_resp = client.post(
        "/api/auto/edit-build",
        json={
            "request": req_payload,
            "shop": chosen_shop,
            "storage_mode": "ssd_only",
            "part_ids_by_slot": edited_ids,
            "locked_slots": ["psu"],
        },
    )
    assert edit_resp.status_code == 200
    edit_data = edit_resp.json()
    assert edit_data["results_by_shop"][chosen_shop]["build"]["parts_by_slot"]["psu"]["part_id"] == alt_psu["part_id"]
    assert "psu" in edit_data["results_by_shop"][chosen_shop]["build"]["locked_slots"]

    # 4b. Single-shop violation on edit-build must return HTTP 400
    other_shop = "shop_b" if chosen_shop == "shop_a" else "shop_a"
    other_build = rec["results_by_shop"][other_shop]["build"]
    assert other_build is not None
    cross_shop_ids = dict(part_ids_by_slot)
    cross_shop_ids["psu"] = other_build["parts_by_slot"]["psu"]["part_id"]
    bad_edit = client.post(
        "/api/auto/edit-build",
        json={
            "request": req_payload,
            "shop": chosen_shop,
            "storage_mode": "ssd_only",
            "part_ids_by_slot": cross_shop_ids,
        },
    )
    assert bad_edit.status_code == 400
    assert "Single-shop rule violation" in bad_edit.json()["detail"]

    # 5. Fix build
    fix_resp = client.post(
        "/api/auto/fix-build",
        json={
            "request": req_payload,
            "shop": chosen_shop,
            "storage_mode": "ssd_only",
            "part_ids_by_slot": part_ids_by_slot,
            "edited_part_ids": {"psu": alt_psu["part_id"]},
            "locked_slots": ["cpu"],
        },
    )
    assert fix_resp.status_code == 200
    fix_data = fix_resp.json()
    assert fix_data["solve_result"]["build"] is not None
    assert fix_data["recommendation"] is not None

    # 6. What-if next budget step
    wi_resp = client.post("/api/auto/what-if", json=req_payload)
    assert wi_resp.status_code == 200
    wi_data = wi_resp.json()
    assert wi_data["request"]["budget_lkr"] > 700000
    assert wi_data["chosen_shop"] in ("shop_a", "shop_b")


# ---------------------------------------------------------------------------
# 3. Manual Build (307-SKU Unified Catalogue, Live Evaluate, Compare & Override)
# ---------------------------------------------------------------------------
def test_manual_catalogue_evaluate_and_compare_real(client: TestClient) -> None:
    from src import data_loader, manual_builder

    cats_live = {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }
    unified_live = manual_builder.build_unified_catalogue(cats_live)
    all_live = [opt for opts in unified_live.values() for opt in opts]
    expected_counts = {
        "both": sum(1 for o in all_live if o.availability == "both"),
        "shop_a": sum(1 for o in all_live if o.availability == "shop_a"),
        "shop_b": sum(1 for o in all_live if o.availability == "shop_b"),
    }

    cat_resp = client.get("/api/manual/catalogue")
    assert cat_resp.status_code == 200
    cat = cat_resp.json()
    assert cat["total_unique_skus"] == len(all_live)
    assert cat["availability_counts"] == expected_counts
    assert cat["slot_order"] == ["cpu", "motherboard", "ram", "cooler", "gpu", "ssd", "hdd", "psu", "case"]

    # Find shop-exclusive parts on real data:
    # - 7800X3D [Gamestreet only]
    # - TOSHIBA 1TB HDD [MSK Computers only]
    cpu_7800x3d = next(o for o in cat["by_slot"]["cpu"] if "7800X3D" in o["name"].upper())
    assert cpu_7800x3d["availability"] == "shop_a"
    assert cpu_7800x3d["availability_label"] == "Gamestreet only"

    toshiba_hdd = next(o for o in cat["by_slot"]["hdd"] if o["availability"] == "shop_b")
    assert toshiba_hdd["availability_label"] == "MSK Computers only"

    # Incremental live evaluate with CPU selected + search filter that excludes selected CPU
    eval_resp = client.post(
        "/api/manual/evaluate",
        json={
            "selections": {"cpu": cpu_7800x3d["key"]},
            "smart_filter": True,
            "slot": "cpu",
            "search_query": "INTEL",
            "sort_by": "price_desc",
        },
    )
    assert eval_resp.status_code == 200
    ev = eval_resp.json()
    assert ev["summary"]["parts_chosen_count"] == 1
    assert ev["summary"]["estimated_power_w"] > 0
    assert ev["summary"]["suggested_psu_w"] >= 450
    assert ev["is_ready"] is False
    # Pinned-current preservation: 7800X3D stays pinned first even though search="INTEL"
    assert ev["slots"]["cpu"]["pinned_current"] is True
    assert ev["slots"]["cpu"]["options"][0]["key"] == cpu_7800x3d["key"]

    # Build a complete compatible selection dynamically using smart_filter=True
    selections: dict[str, str] = {"cpu": cpu_7800x3d["key"]}
    for next_slot in ("motherboard", "ram", "cooler", "gpu", "ssd", "psu", "case"):
        step = client.post(
            "/api/manual/evaluate",
            json={"selections": selections, "smart_filter": True, "slot": next_slot},
        )
        assert step.status_code == 200
        opts = step.json()["slots"][next_slot]["options"]
        assert len(opts) >= 1, f"Expected compatible options for {next_slot}"
        selections[next_slot] = opts[0]["key"]
    selections["hdd"] = toshiba_hdd["key"]

    # Compare across Gamestreet & MSK Computers
    cmp_resp = client.post(
        "/api/manual/compare",
        json={
            "selections": selections,
            "use_case": "gaming",
            "resolution": "1440p",
        },
    )
    assert cmp_resp.status_code == 200
    cmp_data = cmp_resp.json()
    assert cmp_data["cheaper_shop"] in ("shop_a", "shop_b")
    assert cmp_data["cheaper_shop_display"] in ("Gamestreet", "MSK Computers")

    # Gamestreet has exact 7800X3D and substitutes the MSK-only HDD
    ga_res = {r["slot"]: r for r in cmp_data["by_shop"]["shop_a"]["slot_resolutions"]}
    assert ga_res["cpu"]["status"] == "exact"
    assert ga_res["hdd"]["status"] == "substituted"
    assert len(ga_res["hdd"]["alternatives"]) >= 1

    # MSK Computers substitutes the Gamestreet-only 7800X3D and has exact Toshiba HDD
    msk_res = {r["slot"]: r for r in cmp_data["by_shop"]["shop_b"]["slot_resolutions"]}
    assert msk_res["cpu"]["status"] == "substituted"
    assert msk_res["hdd"]["status"] == "exact"
    assert len(msk_res["cpu"]["alternatives"]) >= 2

    # Swap MSK CPU substitute inline to a different alternative and check live price update
    cur_sub_id = msk_res["cpu"]["selected_part"]["part_id"]
    alt_sub = next(a for a in msk_res["cpu"]["alternatives"] if a["part_id"] != cur_sub_id)
    cmp_swap = client.post(
        "/api/manual/compare",
        json={
            "selections": selections,
            "overrides_by_shop": {"shop_b": {"cpu": alt_sub["part_id"]}},
            "use_case": "gaming",
            "resolution": "1440p",
        },
    )
    assert cmp_swap.status_code == 200
    swapped = cmp_swap.json()
    msk_after = {r["slot"]: r for r in swapped["by_shop"]["shop_b"]["slot_resolutions"]}
    assert msk_after["cpu"]["selected_part"]["part_id"] == alt_sub["part_id"]
    expected_delta = alt_sub["price_lkr"] - msk_res["cpu"]["selected_part"]["price_lkr"]
    assert swapped["by_shop"]["shop_b"]["total_price_lkr"] == (
        cmp_data["by_shop"]["shop_b"]["total_price_lkr"] + expected_delta
    )

    # Cross-shop override must return HTTP 400
    bad_override = client.post(
        "/api/manual/compare",
        json={
            "selections": selections,
            "overrides_by_shop": {"shop_b": {"cpu": ga_res["cpu"]["selected_part"]["part_id"]}},
        },
    )
    assert bad_override.status_code == 400


# ---------------------------------------------------------------------------
# 4. Analytics (Pareto Frontier, Budget Sensitivity & Shop Prices)
# ---------------------------------------------------------------------------
def test_analytics_endpoints_real(client: TestClient) -> None:
    from src import data_loader, prices

    cat_a = data_loader.load_catalogue("shop_a", "real")
    cat_b = data_loader.load_catalogue("shop_b", "real")
    pooled = [p for p in (*cat_a, *cat_b) if not p.reference_only]
    exp_cpu_n = len({prices.normalize_product_name(p.name) for p in pooled if p.slot == "cpu" and p.price_lkr > 0 and "cpu_gaming" in p.metrics})
    exp_gpu_n = len({prices.normalize_product_name(p.name) for p in pooled if p.slot == "gpu" and p.price_lkr > 0 and "gpu_gaming" in p.metrics})
    exp_paired_n = len(
        {(p.slot, prices.normalize_product_name(p.name)) for p in cat_a if not p.reference_only}
        & {(p.slot, prices.normalize_product_name(p.name)) for p in cat_b if not p.reference_only}
    )

    # Pareto CPU gaming
    p_cpu = client.get("/api/analytics/pareto", params={"metric": "cpu_gaming"})
    assert p_cpu.status_code == 200
    d_cpu = p_cpu.json()
    assert d_cpu["metric"] == "cpu_gaming"
    assert d_cpu["category"] == "cpu"
    assert d_cpu["count"] == exp_cpu_n
    assert any(r["is_pareto"] for r in d_cpu["rows"])

    # Pareto GPU gaming
    p_gpu = client.get("/api/analytics/pareto", params={"metric": "gpu_gaming"})
    assert p_gpu.status_code == 200
    assert p_gpu.json()["count"] == exp_gpu_n

    # Invalid metric -> 400
    p_bad = client.get("/api/analytics/pareto", params={"metric": "nonexistent_metric"})
    assert p_bad.status_code == 400

    # Budget sensitivity curve + Kneedle sweet spot
    sens = client.post(
        "/api/analytics/budget-sensitivity",
        json={
            "request": {
                "uses": ["gaming"],
                "resolution": "1440p",
                "budget_lkr": 700000,
                "storage_mode": "ssd_only",
                "style": "best_performance",
            },
            "max_points": 6,
        },
    )
    assert sens.status_code == 200
    s_data = sens.json()
    assert len(s_data["points"]) >= 3
    assert s_data["sweet_spot"] is not None
    assert "budget_lkr" in s_data["sweet_spot"]

    # Shop prices comparison (paired active real SKUs)
    sp = client.get("/api/analytics/shop-prices")
    assert sp.status_code == 200
    sp_data = sp.json()
    assert sp_data["shop_a_display"] == "Gamestreet"
    assert sp_data["shop_b_display"] == "MSK Computers"
    assert sp_data["count"] == exp_paired_n


# ---------------------------------------------------------------------------
# 5. CSV & ReportLab PDF Exports (Both Auto Build and Manual Build)
# ---------------------------------------------------------------------------
def test_exports_auto_and_manual_csv_and_pdf(client: TestClient) -> None:
    # Auto Build export
    req_payload = {
        "uses": ["gaming"],
        "resolution": "1440p",
        "budget_lkr": 700000,
        "storage_mode": "ssd_only",
        "style": "best_performance",
    }
    rec = client.post("/api/auto/recommend", json=req_payload).json()
    shop = rec["chosen_shop"]
    part_ids = {p["slot"]: p["part_id"] for p in rec["results_by_shop"][shop]["build"]["parts"]}

    auto_export_payload = {
        "mode": "auto",
        "shop": shop,
        "auto_state": {
            "request": req_payload,
            "shop": shop,
            "storage_mode": "ssd_only",
            "part_ids_by_slot": part_ids,
        },
    }
    csv_auto = client.post("/api/export/csv", json=auto_export_payload)
    assert csv_auto.status_code == 200
    assert "text/csv" in csv_auto.headers["content-type"]
    assert "Availability is not checked." in csv_auto.text
    assert config.shop_display_name(shop, "real") in csv_auto.text

    pdf_auto = client.post("/api/export/pdf", json=auto_export_payload)
    assert pdf_auto.status_code == 200
    assert pdf_auto.headers["content-type"] == "application/pdf"
    assert pdf_auto.content.startswith(b"%PDF-")

    # Manual Build export
    cat = client.get("/api/manual/catalogue").json()
    selections: dict[str, str] = {}
    for slot in ("cpu", "motherboard", "ram", "cooler", "gpu", "ssd", "psu", "case"):
        ev = client.post(
            "/api/manual/evaluate",
            json={"selections": selections, "smart_filter": True, "slot": slot},
        ).json()
        selections[slot] = ev["slots"][slot]["options"][0]["key"]

    manual_export_payload = {
        "mode": "manual",
        "shop": "shop_a",
        "manual_state": {
            "selections": selections,
            "use_case": "gaming",
            "resolution": "1440p",
        },
    }
    csv_manual = client.post("/api/export/csv", json=manual_export_payload)
    assert csv_manual.status_code == 200
    assert "Availability is not checked." in csv_manual.text
    assert "Gamestreet" in csv_manual.text

    pdf_manual = client.post("/api/export/pdf", json=manual_export_payload)
    assert pdf_manual.status_code == 200
    assert pdf_manual.content.startswith(b"%PDF-")


# ---------------------------------------------------------------------------
# 6. AST Purity Gate — api/*.py Must Contain Zero Business Rules or ML Imports
# ---------------------------------------------------------------------------
def test_api_modules_have_zero_forbidden_imports_or_business_rules() -> None:
    forbidden_roots = {
        "ortools",
        "sklearn",
        "scipy",
        "rapidfuzz",
    }
    forbidden_src_modules = {
        "optimizer",
        "tiers",
        "reference_set",
        "matching",
        "ml3_regression",
        "ml3_apply",
        "price_model",
        "match_model",
        "weight_learning",
        "expert_study",
        "refresh_pipeline",
        "evaluation",
    }
    forbidden_fn_names = {
        "check_build",
        "estimate_peak_w",
        "suitability",
        "solve",
        "choose_shop",
    }

    py_files = sorted(API_DIR.glob("*.py"))
    assert len(py_files) >= 3

    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in forbidden_roots, f"Forbidden import {alias.name} in {path.name}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                root = mod.split(".")[0]
                assert root not in forbidden_roots, f"Forbidden import from {mod} in {path.name}"
                if mod == "src":
                    for alias in node.names:
                        assert alias.name not in forbidden_src_modules, (
                            f"Forbidden src module '{alias.name}' imported in {path.name}"
                        )
                elif mod.startswith("src."):
                    sub = mod.split(".")[1]
                    assert sub not in forbidden_src_modules, (
                        f"Forbidden src module '{mod}' imported in {path.name}"
                    )
            elif isinstance(node, ast.FunctionDef):
                assert node.name not in forbidden_fn_names, (
                    f"Forbidden business-rule function '{node.name}' defined in {path.name}"
                )
