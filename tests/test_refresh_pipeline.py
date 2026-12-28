"""Tests for Step 18 — Admin Data Refresh 13-stage pipeline, migration, and pure job store (Section 25.13)."""
from __future__ import annotations

import ast
import csv
import json
import shutil
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from src import config, data_loader, evaluation, matching, recommender, refresh_jobs, refresh_pipeline

_SLOT_TO_RAW_CAT = {
    "cpu": "Processor",
    "cooler": "Cooler",
    "motherboard": "Motherboards",
    "ram": "Memory",
    "ssd": "Storage",
    "hdd": "Storage",
    "gpu": "Graphics Card",
    "psu": "Power Supply",
    "case": "Casings",
}


def build_synthetic_xlsx_from_active(
    out_dir: Path,
    *,
    price_date: str = "2026-12-20",
    price_bump_lkr: int = 1000,
    include_new_unverified_cpu: bool = True,
    include_warnings: bool = True,
) -> tuple[Path, Path]:
    """Build a SYNTHETIC-labelled 13-column Excel pair matching Section 23.1 from the active snapshot."""
    out_dir.mkdir(parents=True, exist_ok=True)
    proc_dir = config.PROCESSED_DIR
    paths: dict[str, Path] = {}

    for shop in ("shop_a", "shop_b"):
        df = pd.read_csv(proc_dir / f"catalogue_{shop}.csv", dtype=str).fillna("")
        rows: list[dict[str, Any]] = []
        for idx, r in df.iterrows():
            slot = r["slot"]
            price_i = int(float(r["price_lkr"])) + price_bump_lkr
            # Optional >35% price jump on first RAM row in shop_a to trigger warning
            if include_warnings and shop == "shop_a" and slot == "ram" and idx == df[df["slot"] == "ram"].index[0]:
                price_i = int(round(int(float(r["price_lkr"])) * 1.45))
            rows.append({
                "Category": _SLOT_TO_RAW_CAT[slot],
                "Product name": r["shop_product_name"],
                "Brand": r["brand"],
                "Model code": f"SYNTHETIC-{r['model_code'] or idx}",
                "Price": f"{price_i:,} LKR",
                "supported_sockets": r["supported_sockets"] if slot == "cooler" else "",
                "cooler_height_mm": r["cooler_height_mm"] if slot == "cooler" else "",
                "supported_power_W": r["supported_power_w"] if slot == "cooler" else "",
                "supported_motherboard_form_factors": r["supported_form_factors"] if slot == "case" else "",
                "max_GPU_length_mm": r["max_gpu_length_mm"] if slot == "case" else "",
                "max_cooler_height_mm": r["max_cooler_height_mm"] if slot == "case" else "",
                "Warranty": "SYNTHETIC TEST 1Y",
                "Price date": price_date,
            })

        if include_new_unverified_cpu and shop == "shop_a":
            rows.append({
                "Category": "Processor",
                "Product name": "SYNTHETIC AMD RYZEN 9 9999X TEST ONLY",
                "Brand": "AMD",
                "Model code": "SYNTHETIC-NEW-CPU",
                "Price": "250,000 LKR",
                "supported_sockets": "",
                "cooler_height_mm": "",
                "supported_power_W": "",
                "supported_motherboard_form_factors": "",
                "max_GPU_length_mm": "",
                "max_cooler_height_mm": "",
                "Warranty": "SYNTHETIC TEST 1Y",
                "Price date": price_date,
            })

        if include_warnings and shop == "shop_b" and rows:
            # Duplicate row to trigger in-shop duplicate warning
            rows.append(dict(rows[0]))

        p = out_dir / f"SYNTHETIC_{shop}.xlsx"
        with pd.ExcelWriter(p, engine="openpyxl") as writer:
            pd.DataFrame(rows, columns=list(refresh_pipeline.REQUIRED_RAW_COLUMNS)).to_excel(
                writer, sheet_name=config.RAW_SHOP_SHEET, index=False,
            )
        paths[shop] = p

    return paths["shop_a"], paths["shop_b"]


def _isolate_snapshots(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    snaps = tmp_path / "snapshots"
    monkeypatch.setattr(config, "SNAPSHOTS_DIR", snaps)
    monkeypatch.setattr(config, "ACTIVE_SNAPSHOT_FILE", snaps / "active.json")
    monkeypatch.setattr(config, "SNAPSHOT_HISTORY_FILE", snaps / "history.csv")
    return snaps


def migrate_with_stub_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Migrate the initial snapshot with a stand-in gate, for tests that are not about the gate itself."""
    def _stub_gate(snapshot_id: str, sdir: Path) -> dict[str, Any]:
        report = {"snapshot_id": snapshot_id, "passed": True, "violations_count": 0,
                  "checked_files": refresh_jobs.gate_checksums(sdir)}
        refresh_jobs._atomic_write_json(sdir / "reports" / "harness_report.json", report)
        return report

    with monkeypatch.context() as m:
        m.setattr(refresh_pipeline, "_stage_harness", _stub_gate)
        refresh_pipeline.migrate_initial_snapshot()


def test_migration_runs_the_real_publish_gate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Migration records a genuine 24-request gate result, not an assumed pass."""
    _isolate_snapshots(monkeypatch, tmp_path)
    refresh_pipeline.migrate_initial_snapshot()
    report = refresh_jobs.read_report(config.DEFAULT_SNAPSHOT_ID, "harness_report.json")
    assert report["passed"] is True and report["total_requests"] == 24 and report["total_solves"] == 48
    assert refresh_jobs.gate_is_current(refresh_jobs.snapshot_dir(config.DEFAULT_SNAPSHOT_ID))


def test_migration_does_not_go_live_when_the_gate_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _isolate_snapshots(monkeypatch, tmp_path)
    monkeypatch.setattr(refresh_pipeline, "_stage_harness", lambda sid, sdir: {"passed": False, "violations_count": 3})
    with pytest.raises(refresh_pipeline.StageBlockedError, match="3 violation"):
        refresh_pipeline.migrate_initial_snapshot()
    assert not config.ACTIVE_SNAPSHOT_FILE.exists()


def test_failed_rebuild_or_changed_files_block_publish(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A gate pass counts only for the exact files it checked, and is dropped as soon as a new job starts."""
    _isolate_snapshots(monkeypatch, tmp_path)
    migrate_with_stub_gate(monkeypatch)
    sid = "2026-12-20_1"
    sdir = refresh_jobs.snapshot_dir(sid)
    shutil.copytree(refresh_jobs.snapshot_dir(config.DEFAULT_SNAPSHOT_ID), sdir)
    gate_file = sdir / "reports" / "harness_report.json"
    gate_passed = lambda: next(s for s in refresh_jobs.list_snapshots()["snapshots"] if s["snapshot_id"] == sid)["gate_passed"]  # noqa: E731
    assert refresh_jobs.gate_is_current(sdir) and gate_passed()

    # 1. A staged catalogue changes after the gate ran -> publish refused and the UI flag is off
    cat_file = sdir / "processed" / "catalogue_shop_a.csv"
    original = cat_file.read_bytes()
    cat_file.write_bytes(original + b"\n")
    assert not gate_passed()
    with pytest.raises(refresh_jobs.JobConflictError, match="changed after the publish gate"):
        refresh_jobs.publish(sid)
    cat_file.write_bytes(original)
    assert gate_passed()

    # 2. A report without checksums cannot be used to publish
    report = json.loads(gate_file.read_text(encoding="utf-8"))
    refresh_jobs._atomic_write_json(gate_file, {k: v for k, v in report.items() if k != "checked_files"})
    with pytest.raises(refresh_jobs.JobConflictError):
        refresh_jobs.publish(sid)
    refresh_jobs._atomic_write_json(gate_file, report)

    # 3. A rebuild that dies at once still cancels the earlier pass
    class _DeadWorker:
        pid = 999_999_999

        def __init__(self, *_a: Any, **_k: Any) -> None: ...

        def wait(self) -> int:
            return 1

    monkeypatch.setattr(refresh_jobs.subprocess, "Popen", _DeadWorker)
    refresh_jobs.start_job(sid, refresh_jobs.REBUILD_STAGES, wait=True)
    assert not gate_file.exists() and not gate_passed()
    with pytest.raises(refresh_jobs.JobConflictError, match="has not passed"):
        refresh_jobs.publish(sid)
    assert config.active_snapshot_id() == config.DEFAULT_SNAPSHOT_ID


def test_initial_migration_matches_pre_migration_12_benchmark_builds_byte_identical() -> None:
    """Migrated snapshot 2026-11-14_1 produces identical builds on all 12 REFRESH_BENCHMARK_REQUESTS."""
    assert config.ACTIVE_SNAPSHOT_FILE.is_file()
    assert (config.SNAPSHOTS_DIR / config.active_snapshot_id() / "processed").is_dir()
    s1_proc = config.SNAPSHOTS_DIR / config.DEFAULT_SNAPSHOT_ID / "processed"
    assert (s1_proc / "catalogue_shop_a.csv").is_file()

    pre_cats = {
        "shop_a": data_loader.load_catalogue_from_path(config.PROCESSED_DIR / "catalogue_shop_a.csv"),
        "shop_b": data_loader.load_catalogue_from_path(config.PROCESSED_DIR / "catalogue_shop_b.csv"),
    }
    post_cats = {
        "shop_a": data_loader.load_catalogue_from_path(s1_proc / "catalogue_shop_a.csv"),
        "shop_b": data_loader.load_catalogue_from_path(s1_proc / "catalogue_shop_b.csv"),
    }

    entries = evaluation.resolve_benchmark_requests(
        pre_cats,
        styles=("best_performance",),
        snap_to_budget_list=True,
        max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME,
    )
    assert len(entries) == 12

    for entry in entries:
        req = entry["request"]
        r_pre = recommender.recommend(req, pre_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
        r_post = recommender.recommend(req, post_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
        assert r_pre.chosen_shop == r_post.chosen_shop
        assert r_pre.chosen_shop is not None
        b_pre = r_pre.results_by_shop[r_pre.chosen_shop].build
        b_post = r_post.results_by_shop[r_post.chosen_shop].build
        assert b_pre is not None and b_post is not None
        assert {k: v.part_id for k, v in b_pre.parts.items()} == {k: v.part_id for k, v in b_post.parts.items()}
        assert b_pre.total_price() == b_post.total_price()
        assert r_pre.results_by_shop[r_pre.chosen_shop].suitability == r_post.results_by_shop[r_post.chosen_shop].suitability


def test_validate_catches_every_blocking_error_and_warning(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Every Section 25.5 blocking error halts Stage 2; warnings are captured without blocking."""
    _isolate_snapshots(monkeypatch, tmp_path)
    migrate_with_stub_gate(monkeypatch)

    valid_row = {
        "Category": "Memory",
        "Product name": "SYNTHETIC DDR5 16GB 6000MHZ",
        "Brand": "CORSAIR",
        "Model code": "SYN-1",
        "Price": "25,000 LKR",
        "supported_sockets": "",
        "cooler_height_mm": "",
        "supported_power_W": "",
        "supported_motherboard_form_factors": "",
        "max_GPU_length_mm": "",
        "max_cooler_height_mm": "",
        "Warranty": "1Y",
        "Price date": "2026-12-20",
    }

    def _write_xlsx(path: Path, df: pd.DataFrame, sheet: str = config.RAW_SHOP_SHEET) -> None:
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            df.to_excel(writer, sheet_name=sheet, index=False)

    good_b = tmp_path / "good_b.xlsx"
    _write_xlsx(good_b, pd.DataFrame([valid_row]))

    # Case 1: missing sheet
    bad_sheet = tmp_path / "bad_sheet.xlsx"
    _write_xlsx(bad_sheet, pd.DataFrame([valid_row]), sheet="Wrong Sheet")
    refresh_pipeline.run_stage("2026-12-20_1", "upload", shop_a_source=bad_sheet, shop_b_source=good_b)
    with pytest.raises(refresh_pipeline.StageBlockedError):
        refresh_pipeline.run_stage("2026-12-20_1", "validate")
    rep1 = refresh_jobs.read_report("2026-12-20_1", "validation_report.json")
    assert rep1["valid"] is False
    assert any(e["check"] == "sheet_exists" for e in rep1["blocking_errors"])

    # Case 2: missing required column
    bad_col = tmp_path / "bad_col.xlsx"
    _write_xlsx(bad_col, pd.DataFrame([valid_row]).drop(columns=["Warranty"]))
    refresh_pipeline.run_stage("2026-12-20_2", "upload", shop_a_source=bad_col, shop_b_source=good_b)
    with pytest.raises(refresh_pipeline.StageBlockedError):
        refresh_pipeline.run_stage("2026-12-20_2", "validate")
    rep2 = refresh_jobs.read_report("2026-12-20_2", "validation_report.json")
    assert any(e["check"] == "required_columns" for e in rep2["blocking_errors"])

    # Case 3: bad price, multiple dates, and unknown category in one file
    r_bad_price = {**valid_row, "Price": "FREE", "Product name": "SYN-A"}
    r_bad_cat = {**valid_row, "Category": "Monitor", "Price date": "2026-12-21", "Product name": "SYN-B"}
    bad_rows = tmp_path / "bad_rows.xlsx"
    _write_xlsx(bad_rows, pd.DataFrame([valid_row, r_bad_price, r_bad_cat]))
    refresh_pipeline.run_stage("2026-12-20_3", "upload", shop_a_source=bad_rows, shop_b_source=good_b)
    with pytest.raises(refresh_pipeline.StageBlockedError):
        refresh_pipeline.run_stage("2026-12-20_3", "validate")
    rep3 = refresh_jobs.read_report("2026-12-20_3", "validation_report.json")
    checks = {e["check"] for e in rep3["blocking_errors"]}
    assert {"positive_int_price", "known_category", "single_price_date"} <= checks

    # Case 4: non-blocking warnings (older price date, duplicate name, category count drop > 20%)
    old_row = {**valid_row, "Price date": "2026-10-01"}
    warn_a = tmp_path / "warn_a.xlsx"
    _write_xlsx(warn_a, pd.DataFrame([old_row, old_row]))
    refresh_pipeline.run_stage("2026-10-01_1", "upload", shop_a_source=warn_a, shop_b_source=good_b)
    rep4 = refresh_pipeline.run_stage("2026-10-01_1", "validate")
    assert rep4["valid"] is True
    w_checks = {w["check"] for w in rep4["warnings"]}
    assert {"older_price_date", "duplicate_product_name", "category_count_change"} <= w_checks


def test_full_13_stage_synthetic_pipeline_idempotency_carryover_publish_and_rollback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """Run all 13 stages end-to-end on a SYNTHETIC fixture pair; check idempotency, gate, publish & rollback."""
    _isolate_snapshots(monkeypatch, tmp_path)
    migrate_with_stub_gate(monkeypatch)

    syn_a, syn_b = build_synthetic_xlsx_from_active(
        tmp_path / "inputs",
        price_date="2026-12-20",
        price_bump_lkr=1500,
        include_new_unverified_cpu=True,
        include_warnings=True,
    )
    sid = "2026-12-20_1"

    # Stages 1–4
    refresh_pipeline.run_stages(sid, refresh_jobs.UPLOAD_AUTO_STAGES, shop_a_source=syn_a, shop_b_source=syn_b)
    sdir = refresh_jobs.snapshot_dir(sid)
    clean_a_bytes_1 = (sdir / "interim" / "shop_a_prices_clean.csv").read_bytes()
    links_bytes_1 = (sdir / "interim" / "link_decisions.csv").read_bytes()

    # Idempotency: re-running clean & link gives byte-identical outputs
    refresh_pipeline.run_stage(sid, "clean")
    refresh_pipeline.run_stage(sid, "link")
    assert (sdir / "interim" / "shop_a_prices_clean.csv").read_bytes() == clean_a_bytes_1
    assert (sdir / "interim" / "link_decisions.csv").read_bytes() == links_bytes_1

    # Queue contains the new unverified SYNTHETIC CPU
    queue = refresh_jobs.get_manual_entry_queue(sid)
    assert any("9999X" in item["product_name"] for item in queue["items"])

    # Stages 5–13 (leaving the new CPU unverified -> it stays excluded cleanly)
    refresh_pipeline.run_stage(sid, "review")
    refresh_pipeline.run_stages(sid, refresh_jobs.REBUILD_STAGES)

    # Verify carry-over of verified specs + fresh price_date + exclusion of incomplete CPU
    staged_a = data_loader.load_catalogue_from_path(sdir / "processed" / "catalogue_shop_a.csv")
    new_cpu = next(p for p in staged_a if "9999X" in p.name)
    assert new_cpu.price_date == "2026-12-20"
    assert new_cpu.specs["processor_power_w"] is None  # incomplete -> stays None, never 0

    existing_cpu = next(p for p in staged_a if p.slot == "cpu" and "9999X" not in p.name)
    assert existing_cpu.price_date == "2026-12-20"
    assert existing_cpu.specs["processor_power_w"] is not None  # verified spec carried over!

    # Stage 12 publish gate passed; Stage 13 diff report complete
    harness = refresh_jobs.read_report(sid, "harness_report.json")
    assert harness["passed"] is True
    assert harness["violations_count"] == 0
    assert harness["total_requests"] == 24

    diff = refresh_jobs.read_report(sid, "diff_report.json")
    assert diff["compared_against"] == config.DEFAULT_SNAPSHOT_ID
    assert len(diff["benchmark_build_diffs"]) == 12
    assert diff["sku_changes"]["shop_a"]["added"] >= 1

    # Gate failure blocks publish
    bad_harness = {**harness, "passed": False, "violations_count": 1}
    refresh_jobs._atomic_write_json(sdir / "reports" / "harness_report.json", bad_harness)
    with pytest.raises(refresh_jobs.JobConflictError):
        refresh_jobs.publish(sid)
    assert config.active_snapshot_id() == config.DEFAULT_SNAPSHOT_ID

    # Restore gate pass -> atomic publish succeeds and updates active.json + history.csv
    refresh_jobs._atomic_write_json(sdir / "reports" / "harness_report.json", harness)
    pub = refresh_jobs.publish(sid, note="Synthetic publish test")
    assert pub["snapshot_id"] == sid
    assert pub["previous"] == config.DEFAULT_SNAPSHOT_ID
    assert config.active_snapshot_id() == sid

    # Atomic rollback restores 2026-11-14_1 and logs rollback in history.csv
    rolled = refresh_jobs.rollback(note="Synthetic rollback test")
    assert rolled == config.DEFAULT_SNAPSHOT_ID
    assert config.active_snapshot_id() == config.DEFAULT_SNAPSHOT_ID
    hist = refresh_jobs.read_history()
    actions = [h["action"] for h in hist]
    assert "publish" in actions and "rollback" in actions


def test_manual_entry_validation_and_snapshot_id_append_preserves_existing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """Section 25.7 validation enforces bounds/vocabulary, appends snapshot_id, and preserves verified rows."""
    _isolate_snapshots(monkeypatch, tmp_path)
    migrate_with_stub_gate(monkeypatch)
    sdir = refresh_jobs.snapshot_dir("2026-12-20_1")
    (sdir / "interim").mkdir(parents=True, exist_ok=True)
    refresh_jobs._atomic_write_json(sdir / "interim" / "manual_entry_queue.json", [])

    # Copy real manual_entry CSVs into tmp_path/manual_entry
    me_dir = tmp_path / "manual_entry"
    shutil.copytree(config.MANUAL_ENTRY_DIR, me_dir)

    # Invalid ranges / missing URL rejected with structured field_errors
    with pytest.raises(refresh_jobs.ValidationInputError) as exc_info:
        refresh_jobs.save_manual_entries(
            "2026-12-20_1",
            [{
                "slot": "cpu",
                "product_name": "SYNTHETIC BAD CPU",
                "source_url": "not-a-url",
                "date_verified": "bad-date",
                "fields": {"processor_power_w": 9999, "socket": "INVALID_SOCK"},
            }],
            manual_dir=me_dir,
        )
    err_fields = {e["field"] for e in exc_info.value.field_errors}
    assert {"source_url", "date_verified", "processor_power_w", "socket"} <= err_fields

    # Valid new entry appends with snapshot_id; existing verified CPU is NOT overwritten
    existing_cpu_df = pd.read_csv(me_dir / "01_cpus_manual_entry.csv", dtype=str).fillna("")
    first_existing_name = existing_cpu_df.iloc[0]["product_name"]
    res = refresh_jobs.save_manual_entries(
        "2026-12-20_1",
        [
            {
                "slot": "cpu",
                "product_name": first_existing_name,
                "source_url": "https://example.com/should-skip",
                "date_verified": "2026-12-20",
                "fields": {"processor_power_w": 99, "socket": "AM5"},
            },
            {
                "slot": "cpu",
                "product_name": "SYNTHETIC RYZEN 9 9999X",
                "part_id": "shop_a:cpu:0099",
                "shops": "shop_a",
                "source_url": "https://www.amd.com/en/products/processors/desktops/ryzen.html",
                "date_verified": "2026-12-20",
                "fields": {
                    "socket": "AM5",
                    "cores": 16,
                    "threads": 32,
                    "processor_power_w": 170,
                    "power_definition": "ppt",
                    "boxed_cooler_included": False,
                    "integrated_graphics": True,
                },
            },
        ],
        manual_dir=me_dir,
    )
    assert res["appended"] == 1
    assert res["skipped_existing_verified"] == 1

    # Verify snapshot_id column exists and matching.load_manual_entry_overrides reads cleanly
    with (me_dir / "01_cpus_manual_entry.csv").open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert "snapshot_id" in (reader.fieldnames or [])
        rows = list(reader)
    assert rows[-1]["snapshot_id"] == "2026-12-20_1"
    overrides = matching.load_manual_entry_overrides(manual_dir=me_dir)
    assert ("cpu", "synthetic ryzen 9 9999x") in overrides
    assert overrides[("cpu", "synthetic ryzen 9 9999x")]["processor_power_w"] == 170


def test_refresh_jobs_ast_purity_zero_ml_or_pipeline_imports() -> None:
    """src/refresh_jobs.py must never import sklearn, scipy, ortools, pandas, rapidfuzz, or refresh_pipeline."""
    path = config.PROJECT_ROOT / "src" / "refresh_jobs.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    forbidden = {
        "sklearn", "scipy", "ortools", "pandas", "rapidfuzz", "openpyxl",
        "refresh_pipeline", "ml3_regression", "ml3_apply", "price_model",
        "match_model", "weight_learning", "expert_study", "evaluation", "optimizer",
    }
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.update(node.module.split("."))
            for alias in node.names:
                imported.add(alias.name)
    overlap = imported & forbidden
    assert not overlap, f"src/refresh_jobs.py imports forbidden modules: {sorted(overlap)}"
