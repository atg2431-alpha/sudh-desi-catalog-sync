"""In-place Excel catalog updater and multi-tab reconciliation report exporter."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from src.loader import _get_sheet_and_col_map, load_openpyxl_workbook
from src.models import CatalogItem, MatchResult, SyncSummary


_HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
_HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
_AUTO_FILL = PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid")
_WARN_FILL = PatternFill(start_color="FFF8E1", end_color="FFF8E1", fill_type="solid")
_ERR_FILL = PatternFill(start_color="FFEBEE", end_color="FFEBEE", fill_type="solid")


def _clean_excel_num(val: Optional[float]) -> Optional[int | float]:
    """Preserve integer Excel numbers when a float represents a whole number."""
    if val is None:
        return None
    rounded = round(val, 6)
    if float(rounded).is_integer():
        return int(rounded)
    return round(val, 4)


def _format_sheet_table(ws: Any, headers: list[str], status_col: Optional[int] = None) -> None:
    """Apply clean readable header styles, freeze panes, and bounded column widths."""
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"

    for col_idx in range(1, len(headers) + 1):
        max_len = len(str(headers[col_idx - 1]))
        for row_idx in range(2, ws.max_row + 1):
            val = ws.cell(row=row_idx, column=col_idx).value
            if val is not None:
                max_len = max(max_len, min(len(str(val)), 55))
            ws.cell(row=row_idx, column=col_idx).alignment = Alignment(
                vertical="top", wrap_text=True
            )
            if status_col and col_idx == status_col:
                txt = str(val or "").upper()
                if txt in {"AUTO_MATCHED", "INFO"}:
                    ws.cell(row=row_idx, column=col_idx).fill = _AUTO_FILL
                elif txt in {"AMBIGUOUS_REVIEW", "WARNING"}:
                    ws.cell(row=row_idx, column=col_idx).fill = _WARN_FILL
                elif txt in {"UNMATCHED", "ERROR"}:
                    ws.cell(row=row_idx, column=col_idx).fill = _ERR_FILL

        ws.column_dimensions[get_column_letter(col_idx)].width = max(max_len + 4, 14)


def apply_manual_overrides(
    summary: SyncSummary,
    manual_selections: dict[str, Optional[CatalogItem]],
    matcher: Any,
) -> None:
    """
    Apply human-in-the-loop selections (keyed by farmer product_name) onto SyncSummary.
    Passing None keeps an item unmatched.
    """
    for res in summary.results:
        fname = res.farmer_item.product_name
        if fname not in manual_selections:
            continue
        chosen = manual_selections[fname]
        if chosen is None:
            res.decision = "UNMATCHED"
            res.matched_item = None
            res.match_method = "manual_review"
            res.reason = "Marked unmatched during manual review."
            res.new_price = res.new_mrp = res.stock_delta = res.new_stock = None
            continue

        new_price, new_mrp, delta, new_stock, warnings = matcher._compute_updates(
            res.farmer_item, chosen
        )
        res.decision = "AUTO_MATCHED"
        res.matched_item = chosen
        res.match_method = "manual_review"
        res.reason = f"Manually approved match to '{chosen.display_label}'."
        res.new_price = new_price
        res.new_mrp = new_mrp
        res.stock_delta = delta
        res.new_stock = new_stock
        res.warnings = warnings


def write_updated_product_excel(
    source_product_path: Path,
    output_product_path: Path,
    results: list[MatchResult],
    config: dict[str, Any],
) -> Path:
    """
    Create an updated Product Excel preserving all original sheets, rows, and untouched fields.
    Only price, mrp_price, and stock are modified for matched products.
    """
    wb, _ = load_openpyxl_workbook(source_product_path, data_only=False)
    col_cfg = config["columns"]["catalog"]
    ws, col_map = _get_sheet_and_col_map(
        wb, col_cfg["sheet_name"], col_cfg, source_product_path.name
    )

    price_col = col_map["price"] + 1
    mrp_col = col_map["mrp_price"] + 1
    stock_col = col_map["stock"] + 1

    # Aggregate multiple farmer batches targeting the same catalog row cleanly
    updates_by_row: dict[int, tuple[Optional[float], Optional[float], float]] = {}
    for res in results:
        if res.decision != "AUTO_MATCHED" or res.matched_item is None:
            continue
        row_idx = res.matched_item.row_idx
        prev_base_stock = res.matched_item.stock if res.matched_item.stock is not None else 0.0
        if row_idx not in updates_by_row:
            updates_by_row[row_idx] = (
                res.new_price,
                res.new_mrp,
                res.new_stock if res.new_stock is not None else prev_base_stock,
            )
        else:
            _, _, accum_stock = updates_by_row[row_idx]
            delta = res.stock_delta or 0.0
            updates_by_row[row_idx] = (
                res.new_price if res.new_price is not None else updates_by_row[row_idx][0],
                res.new_mrp if res.new_mrp is not None else updates_by_row[row_idx][1],
                accum_stock + delta,
            )

    for row_idx, (new_price, new_mrp, new_stock) in updates_by_row.items():
        if new_price is not None:
            ws.cell(row=row_idx, column=price_col).value = _clean_excel_num(new_price)
        if new_mrp is not None:
            ws.cell(row=row_idx, column=mrp_col).value = _clean_excel_num(new_mrp)
        if new_stock is not None:
            ws.cell(row=row_idx, column=stock_col).value = _clean_excel_num(new_stock)

    output_product_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_product_path)
    return output_product_path


def write_reconciliation_report(
    output_report_path: Path,
    summary: SyncSummary,
    config: dict[str, Any],
) -> Path:
    """Export a structured 5-tab reconciliation, review, unmatched, and audit workbook."""
    wb = openpyxl.Workbook()

    auto_rows = [r for r in summary.results if r.decision == "AUTO_MATCHED"]
    review_rows = [r for r in summary.results if r.decision == "AMBIGUOUS_REVIEW"]
    unmatched_rows = [r for r in summary.results if r.decision == "UNMATCHED"]

    # 1. Summary tab
    ws_sum = wb.active
    ws_sum.title = "Summary"
    sum_headers = ["Metric", "Value"]
    sum_data = [
        ("Catalog Products Loaded", len(summary.catalog_items)),
        ("Farmer Extract Items Processed", len(summary.farmer_items)),
        ("Auto-Matched & Updated", len(auto_rows)),
        ("Flagged for Manual Review (Ambiguous)", len(review_rows)),
        ("Unmatched / New Products", len(unmatched_rows)),
        ("Data Quality Issues Logged", len(summary.issues)),
        ("Stock Update Mode", config["stock_update"]["mode"]),
        ("Embeddings Enabled", config["matching"]["use_embeddings"]),
        ("LLM Cascade Enabled", config["llm_cascade"]["enabled"]),
        ("Detected File Formats", str(summary.detected_formats)),
    ]
    _format_sheet_table(ws_sum, sum_headers)
    for k, v in sum_data:
        ws_sum.append([k, v])
    _restyle_rows(ws_sum, 2)

    # 2. Auto_Updated tab
    ws_auto = wb.create_sheet("Auto_Updated")
    auto_headers = [
        "Farmer Row(s)",
        "Farmer Product",
        "Farmer Category",
        "Catalog Row",
        "Product ID",
        "Catalog Product",
        "Old Sale Price",
        "New Sale Price",
        "Old MRP",
        "New MRP",
        "Old Stock",
        "Stock Added",
        "New Stock",
        "Confidence",
        "Method",
        "Explanation",
        "Warnings",
    ]
    _format_sheet_table(ws_auto, auto_headers)
    for r in auto_rows:
        f = r.farmer_item
        m = r.matched_item
        assert m is not None
        ws_auto.append(
            [
                ",".join(str(i) for i in f.row_indices),
                f.product_name,
                f.category,
                m.row_idx,
                m.product_id,
                m.display_label,
                _clean_excel_num(m.price),
                _clean_excel_num(r.new_price),
                _clean_excel_num(m.mrp_price),
                _clean_excel_num(r.new_mrp),
                _clean_excel_num(m.stock),
                _clean_excel_num(r.stock_delta),
                _clean_excel_num(r.new_stock),
                round(r.confidence, 3),
                r.match_method,
                r.reason,
                "; ".join(r.warnings),
            ]
        )
    _restyle_rows(ws_auto, 2)

    # 3. Flagged_For_Review tab
    ws_rev = wb.create_sheet("Flagged_For_Review")
    rev_headers = [
        "Farmer Row(s)",
        "Farmer Product",
        "Farmer Category",
        "Pack Size & Unit",
        "Count of Pack",
        "Delivered Qnty",
        "Farmer Sale Price",
        "Farmer MRP",
        "Status",
        "Flag Reason",
        "Candidate 1",
        "Candidate 2",
        "Candidate 3",
    ]
    _format_sheet_table(ws_rev, rev_headers, status_col=9)
    for r in review_rows:
        f = r.farmer_item
        cand_strs = []
        for c in r.candidates[:3]:
            it = c.catalog_item
            cand_strs.append(
                f"Row {it.row_idx} ({it.product_id}): {it.display_label} | "
                f"Price=₹{it.price}/₹{it.mrp_price} | Stock={it.stock} | "
                f"Score={c.final_score:.2f} | Pack={c.pack_compatibility}"
            )
        while len(cand_strs) < 3:
            cand_strs.append("")
        ws_rev.append(
            [
                ",".join(str(i) for i in f.row_indices),
                f.product_name,
                f.category,
                f"{f.pack_size} {f.unit}".strip(),
                _clean_excel_num(f.count_of_pack),
                _clean_excel_num(f.delivered_qty),
                _clean_excel_num(f.sale_price),
                _clean_excel_num(f.mrp),
                r.decision,
                r.reason,
                cand_strs[0],
                cand_strs[1],
                cand_strs[2],
            ]
        )
    _restyle_rows(ws_rev, 2, status_col=9)

    # 4. Unmatched_Products tab
    ws_unm = wb.create_sheet("Unmatched_Products")
    unm_headers = [
        "Farmer Row(s)",
        "Farmer Product",
        "Product Category",
        "Ordered Qty",
        "Delivered Qnty",
        "Unit",
        "Pack Size",
        "Count of Pack",
        "Sale Price",
        "MRP",
        "Status",
        "Closest Candidate",
        "Reason",
    ]
    _format_sheet_table(ws_unm, unm_headers, status_col=11)
    for r in unmatched_rows:
        f = r.farmer_item
        closest = ""
        if r.candidates:
            c0 = r.candidates[0]
            closest = f"{c0.catalog_item.display_label} (score={c0.final_score:.2f})"
        ws_unm.append(
            [
                ",".join(str(i) for i in f.row_indices),
                f.product_name,
                f.category,
                _clean_excel_num(f.ordered_qty),
                _clean_excel_num(f.delivered_qty),
                f.unit,
                _clean_excel_num(f.pack_size),
                _clean_excel_num(f.count_of_pack),
                _clean_excel_num(f.sale_price),
                _clean_excel_num(f.mrp),
                r.decision,
                closest,
                r.reason,
            ]
        )
    _restyle_rows(ws_unm, 2, status_col=11)

    # 5. Data_Quality_Issues tab
    ws_iss = wb.create_sheet("Data_Quality_Issues")
    iss_headers = ["Source File", "Row", "Severity", "Issue Type", "Details"]
    _format_sheet_table(ws_iss, iss_headers, status_col=3)
    for iss in summary.issues:
        ws_iss.append(
            [iss.source_file, iss.row_idx, iss.severity, iss.issue_type, iss.details]
        )
    _restyle_rows(ws_iss, 2, status_col=3)

    output_report_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_report_path)
    return output_report_path


def _restyle_rows(ws: Any, start_row: int, status_col: Optional[int] = None) -> None:
    """Re-apply column widths and row styles after appending rows."""
    for col_idx in range(1, ws.max_column + 1):
        max_len = len(str(ws.cell(row=1, column=col_idx).value or ""))
        for row_idx in range(start_row, ws.max_row + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            if cell.value is not None:
                max_len = max(max_len, min(len(str(cell.value)), 55))
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if status_col and col_idx == status_col:
                txt = str(cell.value or "").upper()
                if txt in {"AUTO_MATCHED", "INFO"}:
                    cell.fill = _AUTO_FILL
                elif txt in {"AMBIGUOUS_REVIEW", "WARNING"}:
                    cell.fill = _WARN_FILL
                elif txt in {"UNMATCHED", "ERROR"}:
                    cell.fill = _ERR_FILL
        ws.column_dimensions[get_column_letter(col_idx)].width = max(max_len + 4, 14)
