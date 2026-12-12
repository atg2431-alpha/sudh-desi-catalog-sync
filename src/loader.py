"""Resilient Excel workbook ingestion, format detection, and data validation."""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any, Optional

import openpyxl

from src.models import CatalogItem, DataIssue, FarmerItem
from src.normalizer import (
    canonicalize_unit_value,
    extract_size_from_text,
    normalize_name_variants,
)


OOXML_MAGIC = b"PK\x03\x04"
OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_CURRENCY_RE = re.compile(r"[₹$,\s]")


def detect_excel_format(file_path: Path) -> str:
    """Inspect binary file signature instead of trusting the filename extension."""
    with open(file_path, "rb") as f:
        header = f.read(8)
    if header.startswith(OOXML_MAGIC):
        return "ooxml_xlsx"
    if header.startswith(OLE2_MAGIC):
        return "ole2_xls"
    return "unknown"


def load_openpyxl_workbook(file_path: Path, data_only: bool = True) -> tuple[openpyxl.Workbook, str]:
    """Load an Excel workbook cleanly even when an OOXML file carries a .xls extension."""
    fmt = detect_excel_format(file_path)
    if fmt == "ole2_xls":
        raise ValueError(
            f"'{file_path.name}' is a legacy binary BIFF .xls file. "
            "Please convert it to .xlsx or install xlrd to convert before cell-preserving updates."
        )
    if fmt != "ooxml_xlsx":
        raise ValueError(f"Unsupported or corrupt Excel file signature for '{file_path.name}'.")

    with open(file_path, "rb") as f:
        raw_bytes = f.read()
    # Loading from BytesIO bypasses openpyxl's extension check on disguised .xls files
    wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=data_only)
    return wb, fmt


def parse_numeric(
    val: Any,
    source_file: str,
    row_idx: int,
    field_name: str,
    issues: list[DataIssue],
    required: bool = False,
) -> Optional[float]:
    """Safely parse numeric cells, handling currency symbols, strings, and blanks."""
    if val is None:
        if required:
            issues.append(
                DataIssue(
                    source_file=source_file,
                    row_idx=row_idx,
                    severity="WARNING",
                    issue_type="missing_value",
                    details=f"Missing required numeric value for '{field_name}'.",
                )
            )
        return None

    if isinstance(val, bool):
        issues.append(
            DataIssue(
                source_file=source_file,
                row_idx=row_idx,
                severity="ERROR",
                issue_type="invalid_type",
                details=f"Boolean value '{val}' found in numeric column '{field_name}'.",
            )
        )
        return None

    if isinstance(val, (int, float)):
        return float(val)

    text = str(val).strip()
    if text == "" or text.lower() in {"na", "n/a", "null", "none", "-"}:
        if required:
            issues.append(
                DataIssue(
                    source_file=source_file,
                    row_idx=row_idx,
                    severity="WARNING",
                    issue_type="missing_value",
                    details=f"Blank/placeholder value '{val}' for '{field_name}'.",
                )
            )
        return None

    if text.startswith("="):
        # Uncached Excel formula; caller may apply arithmetic fallback
        return None

    cleaned = _CURRENCY_RE.sub("", text)
    try:
        return float(cleaned)
    except ValueError:
        issues.append(
            DataIssue(
                source_file=source_file,
                row_idx=row_idx,
                severity="WARNING",
                issue_type="unparseable_number",
                details=f"Could not parse '{val}' as number in column '{field_name}'.",
            )
        )
        return None


def _get_sheet_and_col_map(
    wb: openpyxl.Workbook,
    preferred_sheet: str,
    expected_cols: dict[str, str],
    file_label: str,
) -> tuple[Any, dict[str, int]]:
    """Select target worksheet and map configured column names to 0-based indices."""
    ws = wb[preferred_sheet] if preferred_sheet in wb.sheetnames else wb.active
    header_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), None)
    if not header_row:
        raise ValueError(f"Workbook '{file_label}' sheet '{ws.title}' has no header row.")

    col_index_by_name = {
        str(col).strip(): idx for idx, col in enumerate(header_row) if col is not None
    }
    col_map: dict[str, int] = {}
    missing = []
    for key, col_name in expected_cols.items():
        if key == "sheet_name":
            continue
        if col_name in col_index_by_name:
            col_map[key] = col_index_by_name[col_name]
        else:
            missing.append(col_name)

    if missing:
        raise ValueError(
            f"Missing expected columns in '{file_label}' ({ws.title}): {missing}. "
            f"Found: {list(col_index_by_name.keys())}"
        )
    return ws, col_map


def _cell(row: tuple[Any, ...], col_map: dict[str, int], key: str) -> Any:
    idx = col_map[key]
    return row[idx] if idx < len(row) else None


def load_catalog(
    file_path: Path, config: dict[str, Any], issues: list[DataIssue]
) -> tuple[list[CatalogItem], str]:
    """Load and normalize the Product Details catalog workbook."""
    wb, fmt = load_openpyxl_workbook(file_path, data_only=True)
    col_cfg = config["columns"]["catalog"]
    ws, col_map = _get_sheet_and_col_map(wb, col_cfg["sheet_name"], col_cfg, file_path.name)

    noise_tokens = config["guardrails"]["noise_tokens"]
    synonyms = config["synonyms"]
    items: list[CatalogItem] = []

    for row_idx, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if all(v is None or str(v).strip() == "" for v in row):
            issues.append(
                DataIssue(
                    source_file=file_path.name,
                    row_idx=row_idx,
                    severity="INFO",
                    issue_type="empty_row_skipped",
                    details="Skipped completely blank row in Product Details sheet.",
                )
            )
            continue

        parent_name = str(_cell(row, col_map, "parent_name") or "").strip()
        child_name = str(_cell(row, col_map, "child_name") or "").strip()
        product_id = str(_cell(row, col_map, "product_id") or "").strip()

        if not parent_name:
            issues.append(
                DataIssue(
                    source_file=file_path.name,
                    row_idx=row_idx,
                    severity="WARNING",
                    issue_type="missing_product_name",
                    details="Row skipped because parent_product_name is empty.",
                )
            )
            continue

        price = parse_numeric(_cell(row, col_map, "price"), file_path.name, row_idx, "price", issues)
        mrp = parse_numeric(
            _cell(row, col_map, "mrp_price"), file_path.name, row_idx, "mrp_price", issues
        )
        stock = parse_numeric(_cell(row, col_map, "stock"), file_path.name, row_idx, "stock", issues)
        qty = parse_numeric(
            _cell(row, col_map, "quantity"), file_path.name, row_idx, "quantity", issues
        )
        unit = str(_cell(row, col_map, "unit") or "").strip()

        if stock is not None and stock < 0:
            issues.append(
                DataIssue(
                    source_file=file_path.name,
                    row_idx=row_idx,
                    severity="WARNING",
                    issue_type="negative_stock",
                    details=f"Existing stock is negative ({stock}) for '{parent_name}'.",
                )
            )

        clean_name, aliases, core_tokens = normalize_name_variants(
            parent_name, noise_tokens=noise_tokens, synonyms=synonyms
        )
        canonical_qty, canonical_unit = canonicalize_unit_value(qty, unit)
        size_source = "quantity_unit"

        # Parse child_product_name for weight hints (e.g., Papaya '950 - 1050 gm' or Hindi sizes)
        child_alt_qty, child_alt_unit = extract_size_from_text(child_name)
        if canonical_qty is None and child_alt_qty is not None:
            canonical_qty, canonical_unit = child_alt_qty, child_alt_unit
            size_source = "child_product_name"

        items.append(
            CatalogItem(
                row_idx=row_idx,
                product_id=product_id,
                parent_name=parent_name,
                child_name=child_name,
                item_code=str(_cell(row, col_map, "item_code") or "").strip(),
                price=price,
                mrp_price=mrp,
                stock=stock,
                quantity=qty,
                unit=unit,
                product_type=str(_cell(row, col_map, "type") or "").strip(),
                category=str(_cell(row, col_map, "category") or "").strip(),
                subcategory=str(_cell(row, col_map, "subcategory") or "").strip(),
                brand=str(_cell(row, col_map, "brand") or "").strip(),
                status=str(_cell(row, col_map, "status") or "").strip(),
                clean_name=clean_name,
                aliases=aliases,
                core_tokens=core_tokens,
                canonical_qty=canonical_qty,
                canonical_unit=canonical_unit,
                child_alt_qty=child_alt_qty,
                child_alt_unit=child_alt_unit,
                size_source=size_source,
            )
        )

    return items, fmt


def load_farmer_extract(
    file_path: Path, config: dict[str, Any], issues: list[DataIssue]
) -> tuple[list[FarmerItem], str]:
    """Load, validate, and optionally aggregate rows from Farmer Extract Excel."""
    wb, fmt = load_openpyxl_workbook(file_path, data_only=True)
    col_cfg = config["columns"]["farmer"]
    ws, col_map = _get_sheet_and_col_map(wb, col_cfg["sheet_name"], col_cfg, file_path.name)

    noise_tokens = config["guardrails"]["noise_tokens"]
    synonyms = config["synonyms"]
    stock_cfg = config["stock_update"]
    stock_mode = stock_cfg.get("mode", "count_of_pack")
    fallback_div = stock_cfg.get("fallback_divide_by_pack_size", True)
    dup_policy = stock_cfg.get("duplicate_farmer_policy", "aggregate_sum")

    raw_items: list[FarmerItem] = []

    for row_idx, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if all(v is None or str(v).strip() == "" for v in row):
            issues.append(
                DataIssue(
                    source_file=file_path.name,
                    row_idx=row_idx,
                    severity="INFO",
                    issue_type="empty_row_skipped",
                    details="Skipped blank row in Farmer Extract sheet.",
                )
            )
            continue

        name = str(_cell(row, col_map, "product_name") or "").strip()
        if not name:
            issues.append(
                DataIssue(
                    source_file=file_path.name,
                    row_idx=row_idx,
                    severity="WARNING",
                    issue_type="missing_product_name",
                    details="Farmer row skipped because Product name is empty.",
                )
            )
            continue

        category = str(_cell(row, col_map, "category") or "").strip()
        unit = str(_cell(row, col_map, "unit") or "").strip()
        ordered = parse_numeric(
            _cell(row, col_map, "ordered_qty"), file_path.name, row_idx, "Ordered Quantity", issues
        )
        delivered = parse_numeric(
            _cell(row, col_map, "delivered_qty"),
            file_path.name,
            row_idx,
            "Delivered Qnty",
            issues,
            required=True,
        )
        cost_price = parse_numeric(
            _cell(row, col_map, "cost_price"), file_path.name, row_idx, "Cost Price", issues
        )
        pack_size = parse_numeric(
            _cell(row, col_map, "pack_size"), file_path.name, row_idx, "Pack Size", issues
        )
        count_of_pack = parse_numeric(
            _cell(row, col_map, "count_of_pack"), file_path.name, row_idx, "Count of Pack", issues
        )
        sale_price = parse_numeric(
            _cell(row, col_map, "sale_price"),
            file_path.name,
            row_idx,
            "Sale Price",
            issues,
            required=True,
        )
        mrp = parse_numeric(
            _cell(row, col_map, "mrp"), file_path.name, row_idx, "MRP", issues, required=True
        )

        # Arithmetic fallback if Count of Pack formula wasn't cached in XML
        if count_of_pack is None and fallback_div and delivered is not None:
            if pack_size is not None and pack_size > 0:
                count_of_pack = delivered / pack_size
                issues.append(
                    DataIssue(
                        source_file=file_path.name,
                        row_idx=row_idx,
                        severity="INFO",
                        issue_type="formula_fallback",
                        details=(
                            f"Computed Count of Pack = {delivered}/{pack_size} = {count_of_pack:g} "
                            "for uncached formula."
                        ),
                    )
                )
            else:
                count_of_pack = delivered

        if delivered is not None and delivered < 0:
            issues.append(
                DataIssue(
                    source_file=file_path.name,
                    row_idx=row_idx,
                    severity="WARNING",
                    issue_type="negative_delivered_qty",
                    details=f"Negative Delivered Qnty ({delivered}) for '{name}'.",
                )
            )
        if sale_price is not None and mrp is not None and sale_price > mrp:
            issues.append(
                DataIssue(
                    source_file=file_path.name,
                    row_idx=row_idx,
                    severity="WARNING",
                    issue_type="sale_exceeds_mrp",
                    details=f"Sale Price ({sale_price}) exceeds MRP ({mrp}) for '{name}'.",
                )
            )

        clean_name, aliases, core_tokens = normalize_name_variants(
            name, noise_tokens=noise_tokens, synonyms=synonyms
        )
        # Canonical SKU size for a farmer row comes from Pack Size + Unit (or embedded text)
        size_val = pack_size if pack_size is not None else None
        canonical_qty, canonical_unit = canonicalize_unit_value(size_val, unit)
        if canonical_qty is None:
            canonical_qty, canonical_unit = extract_size_from_text(name)

        stock_increment = count_of_pack if stock_mode == "count_of_pack" else delivered

        raw_items.append(
            FarmerItem(
                row_indices=[row_idx],
                product_name=name,
                category=category,
                ordered_qty=ordered,
                delivered_qty=delivered,
                unit=unit,
                cost_price=cost_price,
                pack_size=pack_size,
                count_of_pack=count_of_pack,
                sale_price=sale_price,
                mrp=mrp,
                clean_name=clean_name,
                aliases=aliases,
                core_tokens=core_tokens,
                canonical_qty=canonical_qty,
                canonical_unit=canonical_unit,
                stock_increment=stock_increment,
            )
        )

    if dup_policy != "aggregate_sum":
        return raw_items, fmt

    # Aggregate duplicate farmer rows sharing normalized token set + canonical pack size
    grouped: dict[tuple[tuple[str, ...], Optional[float], str], FarmerItem] = {}
    for item in raw_items:
        token_key = tuple(sorted(item.core_tokens)) if item.core_tokens else (item.clean_name,)
        key = (token_key, item.canonical_qty, item.canonical_unit)
        if key not in grouped:
            grouped[key] = item
            continue

        existing = grouped[key]
        existing.row_indices.extend(item.row_indices)
        if item.delivered_qty is not None:
            existing.delivered_qty = (existing.delivered_qty or 0.0) + item.delivered_qty
        if item.ordered_qty is not None:
            existing.ordered_qty = (existing.ordered_qty or 0.0) + item.ordered_qty
        if item.count_of_pack is not None:
            existing.count_of_pack = (existing.count_of_pack or 0.0) + item.count_of_pack
        if item.stock_increment is not None:
            existing.stock_increment = (existing.stock_increment or 0.0) + item.stock_increment

        # Flag if duplicate batches report conflicting Sale Price or MRP
        if (
            (item.sale_price is not None and existing.sale_price is not None and item.sale_price != existing.sale_price)
            or (item.mrp is not None and existing.mrp is not None and item.mrp != existing.mrp)
        ):
            existing.price_conflict = True
            issues.append(
                DataIssue(
                    source_file=file_path.name,
                    row_idx=item.row_indices[0],
                    severity="WARNING",
                    issue_type="duplicate_price_conflict",
                    details=(
                        f"Duplicate farmer rows for '{item.product_name}' have conflicting prices "
                        f"({existing.sale_price}/{existing.mrp} vs {item.sale_price}/{item.mrp})."
                    ),
                )
            )
        else:
            existing.sale_price = existing.sale_price if existing.sale_price is not None else item.sale_price
            existing.mrp = existing.mrp if existing.mrp is not None else item.mrp

        issues.append(
            DataIssue(
                source_file=file_path.name,
                row_idx=item.row_indices[0],
                severity="INFO",
                issue_type="duplicate_farmer_aggregated",
                details=(
                    f"Aggregated duplicate farmer row {item.row_indices[0]} into rows "
                    f"{existing.row_indices} for '{item.product_name}'."
                ),
            )
        )

    return list(grouped.values()), fmt
