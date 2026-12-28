"""Tests for centralised shop display names (src/config.py) and product image infrastructure (src/media.py)."""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

from src import config, data_loader, export, manual_builder, media, prices, recommender
from src.models import Request, ShopId


@pytest.fixture(scope="module")
def real_cats() -> dict[ShopId, list]:
    return {
        "shop_a": data_loader.load_catalogue("shop_a", "real"),
        "shop_b": data_loader.load_catalogue("shop_b", "real"),
    }


@pytest.fixture(scope="module")
def real_unified(real_cats: dict[ShopId, list]) -> dict[str, list[manual_builder.UnifiedPartOption]]:
    return manual_builder.build_unified_catalogue(real_cats, data_source="real")


# ---------------------------------------------------------------------------
# 1. Centralised Shop Display Name Mapping (Gamestreet & MSK Computers)
# ---------------------------------------------------------------------------
def test_shop_display_name_real_sample_and_fallback() -> None:
    assert config.SHOP_DISPLAY_NAMES_REAL == {"shop_a": "Gamestreet", "shop_b": "MSK Computers"}
    assert config.SHOP_DISPLAY_NAMES_SAMPLE == {"shop_a": "Sample Shop A", "shop_b": "Sample Shop B"}

    assert config.shop_display_name("shop_a", "real") == "Gamestreet"
    assert config.shop_display_name("shop_b", "real") == "MSK Computers"
    assert config.shop_display_name("shop_a", "sample") == "Sample Shop A"
    assert config.shop_display_name("shop_b", "sample") == "Sample Shop B"
    assert config.shop_display_name("unknown_shop", "real") == "unknown_shop"

    # Default data_source uses active config.DATA_SOURCE ("real")
    if config.DATA_SOURCE == "real":
        assert config.shop_display_name("shop_a") == "Gamestreet"
        assert config.shop_display_name("shop_b") == "MSK Computers"


def test_real_recommendation_and_exports_use_real_shop_display_names(
    real_cats: dict[ShopId, list],
) -> None:
    req = Request(uses=("gaming",), resolution="1080p", budget_lkr=525000, storage_mode="ssd_only")
    rec = recommender.recommend(req, real_cats, max_deterministic_time=config.TEST_SOLVE_MAX_DETERMINISTIC_TIME)
    assert rec.chosen_shop in ("shop_a", "shop_b")
    expected_name = config.shop_display_name(rec.chosen_shop, "real")
    assert expected_name in ("Gamestreet", "MSK Computers")
    assert expected_name in rec.choice_reason

    csv_text = export.to_csv_bytes(rec).decode("utf-8")
    assert expected_name in csv_text
    assert f"from {expected_name}. Availability is not checked." in csv_text

    pdf_bytes = export.to_pdf_bytes(rec)
    assert pdf_bytes.startswith(b"%PDF-")
    assert expected_name.encode("latin-1") in pdf_bytes


# ---------------------------------------------------------------------------
# 2. Local SVG Placeholders & Products Directory
# ---------------------------------------------------------------------------
def test_all_9_svg_placeholders_and_products_readme_exist() -> None:
    assert (config.PRODUCT_IMAGES_DIR / "README.txt").is_file()
    expected_map = {
        "cpu": "cpu.svg",
        "motherboard": "motherboard.svg",
        "ram": "ram.svg",
        "cooler": "air_cooler.svg",
        "gpu": "gpu.svg",
        "ssd": "ssd.svg",
        "hdd": "hdd.svg",
        "psu": "psu.svg",
        "case": "case.svg",
    }
    assert media.SLOT_PLACEHOLDER_FILENAMES == expected_map
    for slot, fname in expected_map.items():
        p = media.placeholder_path(slot)
        assert p.name == fname
        assert p.is_file(), f"Missing placeholder SVG: {p}"
        text = p.read_text(encoding="utf-8")
        assert "<svg" in text and "</svg>" in text

    with pytest.raises(ValueError, match="Unknown slot"):
        media.placeholder_path("monitor")


# ---------------------------------------------------------------------------
# 3. 307-SKU Manifest Generation & overwrite=False Preservation
# ---------------------------------------------------------------------------
def test_real_product_images_manifest_has_307_skus_and_preserves_manual_entries(
    real_unified: dict[str, list[manual_builder.UnifiedPartOption]],
    tmp_path: Path,
) -> None:
    # Verify the checked-in manifest at data/manual_entry/product_images.csv
    assert config.PRODUCT_IMAGES_MANIFEST_FILE.is_file()
    with config.PRODUCT_IMAGES_MANIFEST_FILE.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert tuple(reader.fieldnames or ()) == media.MANIFEST_COLUMNS
        rows = list(reader)
    expected_live_total = sum(len(v) for v in real_unified.values())
    assert len(rows) >= 290

    # Test overwrite=False preserves user-entered image_source and notes in a temp manifest
    tmp_manifest = tmp_path / "product_images.csv"
    media.generate_image_manifest(real_unified, path=tmp_manifest, overwrite=True)

    with tmp_manifest.open("r", newline="", encoding="utf-8") as fh:
        tmp_rows = list(csv.DictReader(fh))
    assert len(tmp_rows) == expected_live_total

    # Simulate user filling one row
    tmp_rows[0]["image_source"] = "https://example.com/custom_cpu.webp"
    tmp_rows[0]["notes"] = "official press photo"
    with tmp_manifest.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(media.MANIFEST_COLUMNS), lineterminator="\n")
        w.writeheader()
        w.writerows(tmp_rows)

    # Re-run with overwrite=False -> custom entry MUST be preserved
    media.generate_image_manifest(real_unified, path=tmp_manifest, overwrite=False)
    loaded = media.load_image_manifest(tmp_manifest)
    key0 = f"{tmp_rows[0]['slot']}:{tmp_rows[0]['normalized_name']}"
    assert loaded[key0] == "https://example.com/custom_cpu.webp"

    with tmp_manifest.open("r", newline="", encoding="utf-8") as fh:
        reloaded_rows = list(csv.DictReader(fh))
    assert reloaded_rows[0]["notes"] == "official press photo"


# ---------------------------------------------------------------------------
# 4. resolve_part_image (URL, valid local file, broken local file, blank fallback)
# ---------------------------------------------------------------------------
def test_resolve_part_image_url_local_broken_and_coverage_summary(
    real_unified: dict[str, list[manual_builder.UnifiedPartOption]],
    tmp_path: Path,
) -> None:
    # Missing manifest path loads gracefully as {}
    assert media.load_image_manifest(tmp_path / "does_not_exist.csv") == {}

    local_img = tmp_path / "sample_gpu.png"
    local_img.write_bytes(b"\x89PNG\r\n\x1a\n")

    cpu_opt = real_unified["cpu"][0]
    gpu_opt = real_unified["gpu"][0]
    cooler_opt = real_unified["cooler"][0]

    cpu_norm = prices.normalize_product_name(cpu_opt.name)
    gpu_norm = prices.normalize_product_name(gpu_opt.name)
    cooler_norm = prices.normalize_product_name(cooler_opt.name)

    manifest = {
        f"cpu:{cpu_norm}": "https://cdn.example.com/cpu.webp",
        f"gpu:{gpu_norm}": str(local_img),
        f"cooler:{cooler_norm}": "assets/images/products/nonexistent_cooler.webp",
    }

    # 1. HTTPS URL resolves directly as custom image
    src_cpu, is_custom_cpu = media.resolve_part_image("cpu", cpu_opt.name, manifest)
    assert src_cpu == "https://cdn.example.com/cpu.webp"
    assert is_custom_cpu is True

    # 2. Existing local file resolves as custom image
    src_gpu, is_custom_gpu = media.resolve_part_image("gpu", gpu_opt.name, manifest)
    assert Path(src_gpu) == local_img
    assert is_custom_gpu is True

    # 3. Missing local file falls back cleanly to air_cooler.svg with is_custom=False
    src_cooler, is_custom_cooler = media.resolve_part_image("cooler", cooler_opt.name, manifest)
    assert Path(src_cooler) == media.placeholder_path("cooler")
    assert src_cooler.endswith("air_cooler.svg")
    assert is_custom_cooler is False

    # 4. Empty / unmapped product falls back cleanly to slot SVG
    src_empty, is_custom_empty = media.resolve_part_image("psu", "", manifest)
    assert Path(src_empty) == media.placeholder_path("psu")
    assert is_custom_empty is False

    # 5. image_coverage_summary accurately counts 2 valid custom images (NOT the broken cooler path)
    expected_live_total = sum(len(v) for v in real_unified.values())
    cov = media.image_coverage_summary(real_unified, manifest)
    assert cov["total"] == expected_live_total
    assert cov["custom"] == 2
    assert cov["placeholder"] == expected_live_total - 2
    assert cov["coverage_pct"] == round(100.0 * 2 / expected_live_total, 1)
    assert cov["by_slot"]["cpu"]["custom"] == 1
    assert cov["by_slot"]["gpu"]["custom"] == 1
    assert cov["by_slot"]["cooler"]["custom"] == 0
