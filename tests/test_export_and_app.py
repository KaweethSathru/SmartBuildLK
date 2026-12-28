"""Tests for src/export.py (CSV & PDF) and app/app.py (Streamlit AppTest & AST purity) (Step 12 / Checkpoint 4)."""
from __future__ import annotations

import ast
import csv
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src import config, data_loader, export, recommender
from src.models import Request


@pytest.fixture(scope="module")
def sample_cats():
    return {
        "shop_a": data_loader.load_catalogue("shop_a", "sample"),
        "shop_b": data_loader.load_catalogue("shop_b", "sample"),
    }


# ---------------------------------------------------------------------------
# CSV & ReportLab PDF export tests (Section 15 & 19)
# ---------------------------------------------------------------------------
def test_export_csv_ssd_only_vs_ssd_hdd_and_footer(sample_cats, tmp_path: Path) -> None:
    req_ssd = Request(uses=("gaming",), resolution="1080p", budget_lkr=450000, storage_mode="ssd_only")
    rec_ssd = recommender.recommend(req_ssd, sample_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    csv_ssd = tmp_path / "build_ssd.csv"
    export.to_csv(rec_ssd, str(csv_ssd))
    assert csv_ssd.is_file()

    with csv_ssd.open("r", newline="", encoding="utf-8") as fh:
        rows_ssd = list(csv.DictReader(fh))
    part_slots_ssd = [r["slot"] for r in rows_ssd if r["slot"] not in ("SUMMARY", "FOOTER")]
    assert "hdd" not in part_slots_ssd
    assert "ssd" in part_slots_ssd and "gpu" in part_slots_ssd
    footer_rows = [r["part_name"] for r in rows_ssd if r["slot"] == "FOOTER"]
    assert len(footer_rows) == 1
    assert "Prices as of " in footer_rows[0] and "Availability is not checked." in footer_rows[0]

    # Mixed mode includes HDD row
    req_mix = Request(uses=("video_editing",), resolution=None, budget_lkr=550000, storage_mode="ssd_hdd")
    rec_mix = recommender.recommend(req_mix, sample_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    csv_mix = tmp_path / "build_mix.csv"
    export.to_csv(rec_mix, str(csv_mix))

    with csv_mix.open("r", newline="", encoding="utf-8") as fh:
        rows_mix = list(csv.DictReader(fh))
    part_slots_mix = [r["slot"] for r in rows_mix if r["slot"] not in ("SUMMARY", "FOOTER")]
    assert "hdd" in part_slots_mix and "ssd" in part_slots_mix
    summary_map = {r["part_name"]: r["shop"] for r in rows_mix if r["slot"] == "SUMMARY"}
    assert summary_map["storage_mode"] == "SSD + HDD (Mixed)"


def test_export_pdf_valid_with_footer_and_attributions(sample_cats, tmp_path: Path, monkeypatch) -> None:
    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=500000, storage_mode="ssd_hdd")
    rec = recommender.recommend(req, sample_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    pdf_path = tmp_path / "build.pdf"
    export.to_pdf(rec, str(pdf_path))

    raw = pdf_path.read_bytes()
    assert raw.startswith(b"%PDF-")
    assert len(raw) > 2000
    text_latin = raw.decode("latin-1", errors="ignore")
    assert "Prices as of " in text_latin
    assert "Availability is not checked." in text_latin
    assert "TechFuelHQ" in text_latin
    assert "CC BY 4.0" in text_latin
    assert "SmartBuildLK" in text_latin

    # When DATA_SOURCE == "sample", the exported PDF header must include SYNTHETIC DATA
    monkeypatch.setattr(config, "DATA_SOURCE", "sample")
    pdf_sample = tmp_path / "build_sample.pdf"
    export.to_pdf(rec, str(pdf_sample))
    assert "SYNTHETIC DATA" in pdf_sample.read_bytes().decode("latin-1", errors="ignore")


# ---------------------------------------------------------------------------
# Streamlit AppTest smoke & storage-mode interaction tests (Section 14 & 22.7)
# ---------------------------------------------------------------------------
def test_streamlit_app_smoke_banner_footer_and_storage_mode_toggle() -> None:
    app_path = str(config.PROJECT_ROOT / "app" / "app.py")
    at = AppTest.from_file(app_path).run(timeout=60)
    assert not at.exception, f"App raised exception on load: {at.exception}"

    # 1. Active real-data header (no SYNTHETIC DATA warning banner when DATA_SOURCE == "real")
    assert at.title[0].value == config.app_header(config.DATA_SOURCE)
    if config.DATA_SOURCE == "sample":
        assert "SYNTHETIC DATA" in at.title[0].value
        assert any("SYNTHETIC DATA" in w.value for w in at.warning)
    else:
        assert "SYNTHETIC DATA" not in at.title[0].value
        assert not any("SYNTHETIC DATA" in w.value for w in at.warning)

    # 2. All Section 22.7 session_state keys exist
    for key in (
        "request", "recommendation", "chosen_shop", "builds",
        "locks", "storage_mode", "fallback_offer", "last_changes", "data_source",
    ):
        assert key in at.session_state, f"Missing session_state key: {key}"

    # 3. Default SSD only: HDD size box absent in sidebar, Bulk HDD row & edit box absent in main area
    sidebar_sb_labels = [sb.label for sb in at.sidebar.selectbox]
    assert "HDD size" not in sidebar_sb_labels
    main_sb_labels_ssd = [sb.label for sb in at.main.selectbox]
    assert "Change hdd" not in main_sb_labels_ssd
    main_md_ssd = "\n".join(m.value for m in at.markdown)
    assert "**Bulk HDD**" not in main_md_ssd

    # 4. Mandatory footer rendered on the page
    assert "Prices as of " in main_md_ssd and "Availability is not checked." in main_md_ssd

    # 5. Switch Storage mode to ssd_hdd -> HDD size box & Bulk HDD row appear!
    mode_sb = next(sb for sb in at.sidebar.selectbox if sb.label == "Storage mode")
    mode_sb.select("ssd_hdd").run(timeout=60)
    assert not at.exception, f"App raised exception after switching to ssd_hdd: {at.exception}"

    sidebar_sb_labels_mix = [sb.label for sb in at.sidebar.selectbox]
    assert "HDD size" in sidebar_sb_labels_mix
    main_sb_labels_mix = [sb.label for sb in at.main.selectbox]
    assert "Change hdd" in main_sb_labels_mix
    main_md_mix = "\n".join(m.value for m in at.markdown)
    assert "**Bulk HDD**" in main_md_mix
    assert "Availability is not checked." in main_md_mix


# ---------------------------------------------------------------------------
# AST purity check: app/app.py must contain NO business rules or forbidden imports
# ---------------------------------------------------------------------------
def test_app_py_has_no_forbidden_imports_or_business_rules() -> None:
    src_path = config.PROJECT_ROOT / "app" / "app.py"
    tree = ast.parse(src_path.read_text(encoding="utf-8"))

    forbidden_modules = {
        "ortools", "sklearn", "scipy", "rapidfuzz", "optimizer", "tiers",
        "reference_set", "matching", "ml3_regression", "ml3_apply",
        "price_model", "match_model", "weight_learning", "expert_study", "refresh_pipeline", "evaluation",
    }
    imported_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported_names.update(node.module.split("."))
            for alias in node.names:
                imported_names.add(alias.name)

    overlap = imported_names & forbidden_modules
    assert not overlap, f"app/app.py imports forbidden modules: {sorted(overlap)}"
    # Ensure no CP-SAT / rule / suitability calculation functions are defined in app.py
    defined_funcs = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert defined_funcs.isdisjoint({"check_build", "estimate_peak_w", "suitability", "solve", "choose_shop"})
