"""Product image manifest loader, resolver, and SVG fallback helpers (Sections 4.1, 14, 22.3).

Strictly presentation/media helper — completely decoupled from hardware specs,
catalogues (``catalogue_shop_*.csv``), ML tiers/regression, and CP-SAT optimisation.

Public API (Section 22.3):
    SLOT_PLACEHOLDER_FILENAMES
    placeholder_path(slot: str) -> Path
    load_image_manifest(path: Optional[Path] = None) -> dict[str, str]
    resolve_part_image(slot: Slot, product_name: str, manifest: Optional[Mapping[str, str]] = None) -> tuple[str, bool]
    generate_image_manifest(unified, path=None, *, overwrite=False) -> Path
    image_coverage_summary(unified, manifest=None) -> dict[str, Any]
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Mapping, Optional

from src import config, prices

MANIFEST_COLUMNS: tuple[str, ...] = (
    "slot",
    "normalized_name",
    "display_name",
    "image_source",
    "notes",
)

SLOT_PLACEHOLDER_FILENAMES: dict[str, str] = {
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

_SLOT_ORDER: tuple[str, ...] = (
    "cpu",
    "motherboard",
    "ram",
    "cooler",
    "gpu",
    "ssd",
    "hdd",
    "psu",
    "case",
)


def placeholder_path(slot: str) -> Path:
    """Return the local SVG placeholder path for ``slot``."""
    fname = SLOT_PLACEHOLDER_FILENAMES.get(slot)
    if fname is None:
        raise ValueError(f"Unknown slot {slot!r}; expected one of {sorted(SLOT_PLACEHOLDER_FILENAMES)}")
    return config.PLACEHOLDER_IMAGES_DIR / fname


def load_image_manifest(path: Optional[Path] = None) -> dict[str, str]:
    """Load non-empty ``image_source`` entries from ``product_images.csv``.

    Returns a dict keyed by ``"{slot}:{normalized_name}"`` (lowercased/normalised).
    Returns ``{}`` gracefully if the manifest file does not exist (Section 0 rule 6).
    """
    target = Path(path) if path is not None else config.PRODUCT_IMAGES_MANIFEST_FILE
    if not target.is_file():
        return {}

    manifest: dict[str, str] = {}
    with target.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            slot = (row.get("slot") or "").strip().lower()
            norm = (row.get("normalized_name") or "").strip().lower()
            src = (row.get("image_source") or "").strip()
            if not src:
                continue
            if slot and norm:
                manifest[f"{slot}:{norm}"] = src
            elif norm:
                manifest[norm] = src
    return manifest


def _is_http_url(value: str) -> bool:
    low = value.lower()
    return low.startswith("http://") or low.startswith("https://")


def resolve_part_image(
    slot: str,
    product_name: str,
    manifest: Optional[Mapping[str, str]] = None,
) -> tuple[str, bool]:
    """Resolve an image path or URL for ``(slot, product_name)``.

    Returns ``(path_or_url, is_custom_image)``:
    - Looks up ``prices.normalize_product_name(product_name)`` in ``manifest``
      (checking ``"{slot}:{norm}"`` first, then bare ``norm``).
    - If ``manifest is None``, loads the default manifest from disk (if present).
    - Accepts ``http://`` / ``https://`` URLs directly.
    - Verifies local paths exist on disk (resolved relative to ``config.PROJECT_ROOT``
      when relative).
    - Falls back cleanly to ``assets/images/placeholders/<slot>.svg`` with
      ``is_custom_image = False`` whenever no valid custom image is configured.
    """
    active_manifest: Mapping[str, str] = load_image_manifest() if manifest is None else manifest
    norm = prices.normalize_product_name(product_name)
    raw_src = (
        active_manifest.get(f"{slot}:{norm}")
        or active_manifest.get(norm)
        or ""
    ).strip()

    if raw_src:
        if _is_http_url(raw_src):
            return raw_src, True
        candidate = Path(raw_src)
        if not candidate.is_absolute():
            candidate = config.PROJECT_ROOT / candidate
        if candidate.is_file():
            return str(candidate), True

    return str(placeholder_path(slot)), False


def generate_image_manifest(
    unified: Mapping[str, list[Any]],
    path: Optional[Path] = None,
    *,
    overwrite: bool = False,
) -> Path:
    """Create or refresh ``data/manual_entry/product_images.csv`` for all unique SKUs.

    When ``overwrite=False`` (default) and the manifest already exists, any previously
    entered ``image_source`` and ``notes`` values are preserved while new SKUs are added.
    """
    target = Path(path) if path is not None else config.PRODUCT_IMAGES_MANIFEST_FILE
    target.parent.mkdir(parents=True, exist_ok=True)

    existing: dict[tuple[str, str], tuple[str, str]] = {}
    if not overwrite and target.is_file():
        with target.open("r", newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                s = (row.get("slot") or "").strip().lower()
                n = (row.get("normalized_name") or "").strip().lower()
                if s and n:
                    existing[(s, n)] = (
                        (row.get("image_source") or "").strip(),
                        (row.get("notes") or "").strip(),
                    )

    rows: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    ordered_slots = [s for s in _SLOT_ORDER if s in unified] + [s for s in unified if s not in _SLOT_ORDER]

    for slot in ordered_slots:
        opts = sorted(unified.get(slot, []), key=lambda o: (o.name.lower(), o.key))
        for opt in opts:
            norm = prices.normalize_product_name(opt.name)
            pair = (slot, norm)
            if pair in seen:
                continue
            seen.add(pair)
            prev_src, prev_notes = existing.get(pair, ("", ""))
            rows.append({
                "slot": slot,
                "normalized_name": norm,
                "display_name": opt.name,
                "image_source": prev_src,
                "notes": prev_notes,
            })

    with target.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(MANIFEST_COLUMNS), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    return target


def image_coverage_summary(
    unified: Mapping[str, list[Any]],
    manifest: Optional[Mapping[str, str]] = None,
) -> dict[str, Any]:
    """Summarize how many unique products have custom images vs local SVG placeholders."""
    active_manifest: Mapping[str, str] = load_image_manifest() if manifest is None else manifest
    by_slot: dict[str, dict[str, int]] = {}
    total_all = 0
    custom_all = 0

    for slot in _SLOT_ORDER:
        opts = unified.get(slot, [])
        slot_total = len(opts)
        slot_custom = 0
        for opt in opts:
            _, is_custom = resolve_part_image(slot, opt.name, active_manifest)
            if is_custom:
                slot_custom += 1
        by_slot[slot] = {
            "total": slot_total,
            "custom": slot_custom,
            "placeholder": slot_total - slot_custom,
        }
        total_all += slot_total
        custom_all += slot_custom

    pct = round(100.0 * custom_all / total_all, 1) if total_all > 0 else 0.0
    return {
        "total": total_all,
        "custom": custom_all,
        "placeholder": total_all - custom_all,
        "coverage_pct": pct,
        "by_slot": by_slot,
    }
