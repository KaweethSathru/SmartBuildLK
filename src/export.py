"""CSV and ReportLab PDF export for SmartBuildLK recommendations (Sections 15, 19, 22.3).

Public API (Section 22.3):
    to_csv(rec: Recommendation, path: str) -> None
    to_pdf(rec: Recommendation, path: str) -> None
"""
from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from src import config, explain, power
from src.models import Build, Recommendation, ShopId

SLOT_DISPLAY_ORDER: tuple[str, ...] = (
    "cpu", "cooler", "motherboard", "ram", "ssd", "hdd", "gpu", "psu", "case",
)


def _shop_display(shop: ShopId) -> str:
    return config.shop_display_name(shop)


def mandatory_footer(rec: Recommendation, shop: Optional[ShopId] = None) -> str:
    """Exact Section 3.3 / 14 / 15 mandatory footer string."""
    s = shop or rec.chosen_shop
    if s is None:
        return "Prices as of N/A, from N/A. Availability is not checked."
    date_str = rec.price_dates.get(s, "unknown date")
    return f"Prices as of {date_str}, from {_shop_display(s)}. Availability is not checked."


def dataset_attributions() -> list[str]:
    """Required dataset attributions and limitations (Sections 7.1, 14, 19)."""
    return [
        "Tiers and percentiles are relative to the parts stocked by these two shops, not every part ever made.",
        "TechFuelHQ PC Builder Parts Dataset (CC BY 4.0) — https://techfuelhq.com/tools/pc-builder/.",
        "Specification lookup data from docyx/pc-part-dataset (MIT; originates from PCPartPicker) and Jr23xd23/gpu-database (Apache 2.0).",
        "Benchmark scores from FPSHQ Open Data (gaming metrics; GPU score is modelled) and Blender Open Data (CC0; Cycles render throughput).",
        "SmartBuildLK is an academic decision-support prototype; it does not guarantee FPS, stock, or full physical clearance.",
    ]


def _active_build(rec: Recommendation) -> tuple[ShopId, Build]:
    if rec.chosen_shop is None or rec.chosen_shop not in rec.results_by_shop:
        raise ValueError("Cannot export recommendation with no feasible chosen build.")
    res = rec.results_by_shop[rec.chosen_shop]
    if res.build is None:
        raise ValueError("Cannot export recommendation: chosen shop has no build.")
    return rec.chosen_shop, res.build


def _storage_mode_label(build: Build) -> str:
    if "ssd" not in build.parts and "hdd" in build.parts:
        return "HDD only (Manual Build)"
    return config.STORAGE_MODE_LABELS[build.storage_mode]


def _ordered_part_rows(rec: Recommendation, shop: ShopId, build: Build) -> list[dict[str, str]]:
    budget = max(1, rec.request.budget_lkr)
    price_date = rec.price_dates.get(shop, "")
    shop_lbl = _shop_display(shop)
    rows: list[dict[str, str]] = []
    for slot in SLOT_DISPLAY_ORDER:
        if slot == "hdd" and build.storage_mode != "ssd_hdd":
            continue
        if slot not in build.parts:
            continue
        part = build.parts[slot]
        share = round(100.0 * part.price_lkr / budget, 1)
        rows.append({
            "slot": slot,
            "part_name": part.name,
            "shop": shop_lbl,
            "price_lkr": str(part.price_lkr),
            "budget_share": f"{share:.1f}%",
            "price_date": price_date or part.price_date,
        })
    return rows


def to_csv_bytes(rec: Recommendation) -> bytes:
    """Serialize ``rec`` to UTF-8 CSV bytes (Section 15)."""
    shop, build = _active_build(rec)
    res = rec.results_by_shop[shop]
    total = build.total_price()
    money_left = rec.request.budget_lkr - total
    storage_lbl = _storage_mode_label(build)
    suit_str = f"{res.suitability:.4f}" if res.suitability is not None else ""

    buf = io.StringIO()
    fieldnames = ["slot", "part_name", "shop", "price_lkr", "budget_share", "price_date"]
    writer = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for row in _ordered_part_rows(rec, shop, build):
        writer.writerow(row)

    # Summary & mandatory footer rows
    writer.writerow({"slot": "SUMMARY", "part_name": "storage_mode", "shop": storage_lbl, "price_lkr": "", "budget_share": "", "price_date": ""})
    writer.writerow({"slot": "SUMMARY", "part_name": "total_price_lkr", "shop": _shop_display(shop), "price_lkr": str(total), "budget_share": f"{round(100.0 * total / max(1, rec.request.budget_lkr), 1):.1f}%", "price_date": rec.price_dates.get(shop, "")})
    writer.writerow({"slot": "SUMMARY", "part_name": "money_left_lkr", "shop": "", "price_lkr": str(money_left), "budget_share": "", "price_date": ""})
    writer.writerow({"slot": "SUMMARY", "part_name": "suitability", "shop": suit_str, "price_lkr": "", "budget_share": "", "price_date": ""})
    writer.writerow({"slot": "FOOTER", "part_name": mandatory_footer(rec, shop), "shop": "", "price_lkr": "", "budget_share": "", "price_date": ""})
    return buf.getvalue().encode("utf-8")


def to_csv(rec: Recommendation, path: str) -> None:
    """Write ``rec`` to a CSV file at ``path`` (Section 22.3)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(to_csv_bytes(rec))


def _esc(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def to_pdf_bytes(rec: Recommendation) -> bytes:
    """Render a complete multi-section ReportLab PDF report as bytes (Section 15 & 19)."""
    shop, build = _active_build(rec)
    res = rec.results_by_shop[shop]
    req = rec.request
    total = build.total_price()
    money_left = req.budget_lkr - total

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        pageCompression=0,
    )
    styles = getSampleStyleSheet()
    title_style = styles["Title"]
    h2 = styles["Heading2"]
    body = ParagraphStyle("BodySmall", parent=styles["Normal"], fontSize=9, leading=12)
    small = ParagraphStyle("SmallNote", parent=styles["Normal"], fontSize=7.8, leading=10, textColor=colors.HexColor("#444444"))

    story = []
    story.append(Paragraph(_esc(config.app_header(config.DATA_SOURCE)), title_style))
    if config.DATA_SOURCE == "sample":
        story.append(Paragraph(f"<b>{_esc(config.SYNTHETIC_BANNER_TEXT)}</b>", body))
        story.append(Spacer(1, 3 * mm))

    # 1. Selections summary
    story.append(Paragraph("User Selections & Build Summary", h2))
    uses_lbl = ", ".join(config.USE_PROFILES[u]["label"] for u in req.uses)
    sel_lines = [
        f"<b>Uses:</b> {_esc(uses_lbl)}" + (f" ({req.resolution})" if "gaming" in req.uses and req.resolution else ""),
        f"<b>Storage mode:</b> {_esc(_storage_mode_label(build))} | <b>Build style:</b> {_esc(req.style.replace('_', ' ').title())}",
        f"<b>Budget:</b> LKR {req.budget_lkr:,} | <b>Total:</b> LKR {total:,} | <b>Money left:</b> LKR {money_left:,}",
        f"<b>Chosen shop:</b> {_esc(_shop_display(shop))} | <b>Suitability:</b> {res.suitability:.3f}" if res.suitability is not None else f"<b>Chosen shop:</b> {_esc(_shop_display(shop))}",
    ]
    for ln in sel_lines:
        story.append(Paragraph(ln, body))
    story.append(Spacer(1, 3 * mm))

    # 2. Build parts table
    story.append(Paragraph("Recommended Parts", h2))
    part_rows = _ordered_part_rows(rec, shop, build)
    tbl_data = [["Slot", "Part Name", "Price (LKR)", "Budget Share"]]
    for r in part_rows:
        tbl_data.append([
            r["slot"].upper(),
            Paragraph(_esc(r["part_name"]), body),
            f"LKR {int(r['price_lkr']):,}",
            r["budget_share"],
        ])
    tbl_data.append(["TOTAL", Paragraph(f"<b>{_esc(_shop_display(shop))}</b>", body), f"LKR {total:,}", f"{round(100.0 * total / max(1, req.budget_lkr), 1):.1f}%"])
    tbl = Table(tbl_data, colWidths=[24 * mm, 96 * mm, 32 * mm, 24 * mm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f4e79")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cccccc")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#edf2f7")),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 3 * mm))

    # 3. Compatibility results (R1-R13)
    story.append(Paragraph("Compatibility Checks (R1-R13)", h2))
    rule_list = rec.rules_by_shop.get(shop, ())
    r_data = [["Rule", "Status", "Reason"]]
    for rr in rule_list:
        r_data.append([rr.rule_id, rr.status.upper(), Paragraph(_esc(rr.reason), body)])
    rtbl = Table(r_data, colWidths=[16 * mm, 24 * mm, 136 * mm], repeatRows=1)
    rtbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2d3748")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.2),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cccccc")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(rtbl)
    story.append(Spacer(1, 3 * mm))

    # 4. Power & Performance Balance
    story.append(Paragraph("Power Estimate & Performance Balance", h2))
    if shop in rec.peak_w_by_shop and shop in rec.psu_load_by_shop:
        peak_w = rec.peak_w_by_shop[shop]
        load_pct, band = rec.psu_load_by_shop[shop]
        rec_psu = rec.recommended_psu_w_by_shop.get(shop, "")
        psu_w = build.parts["psu"].specs.get("rated_wattage_w", "") if "psu" in build.parts else ""
        story.append(Paragraph(
            f"<b>Estimated peak power:</b> {peak_w} W | <b>PSU rated:</b> {psu_w} W | "
            f"<b>PSU load:</b> {load_pct:.1f}% ({band.upper()}) | <b>Recommended PSU:</b> {rec_psu} W",
            body,
        ))
        story.append(Paragraph(_esc(power.POWER_DISCLAIMER), small))
    if shop in rec.balance_by_shop:
        bal_lbl, gap = rec.balance_by_shop[shop]
        story.append(Paragraph(f"<b>Performance balance:</b> {_esc(bal_lbl)} (GPU - CPU percentile gap: {gap:+d} pts)", body))
    story.append(Spacer(1, 3 * mm))

    # 5. Explanations
    story.append(Paragraph("Build Explanations", h2))
    for line in explain.explain(rec):
        story.append(Paragraph(f"&bull; {_esc(line)}", body))
    story.append(Spacer(1, 4 * mm))

    # 6. Mandatory Footer & Attributions (Section 15 & 19)
    story.append(Paragraph(f"<b>{_esc(mandatory_footer(rec, shop))}</b>", body))
    for attr in dataset_attributions():
        story.append(Paragraph(_esc(attr), small))

    doc.build(story)
    return buf.getvalue()


def to_pdf(rec: Recommendation, path: str) -> None:
    """Write a ReportLab PDF summary of ``rec`` to ``path`` (Section 22.3)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(to_pdf_bytes(rec))
